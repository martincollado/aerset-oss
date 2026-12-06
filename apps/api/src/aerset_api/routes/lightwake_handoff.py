# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Pensar ideas en Lightwake»: a brief for a NEW Lightwake project (issue #615).

Two routes, and they are different kinds of door.

`POST /v1/lightwake/handoffs` — a member of the studio presses the button on a shoot
or a project. The brief is built HERE from an allow-list (`aerset_domain.
lightwake_handoff.build_brief`), stored frozen under a code of 256 bits (only its
SHA-256 is kept, migration 0168) and the answer is the address to send the browser
to. Never on render: pressing is the consent, and what leaves is exactly what the
confirmation screen in Lightwake then shows.

`GET /v1/public/lightwake-brief/{code}` — called by Lightwake's SERVER, never a
browser. No session: the code is the credential. Same rules as the shared replay
link, for the same reasons: the four ways of not resolving (invented, expired,
swept, deleted) answer the same 404, the limit is booked BEFORE the lookup and
counted against the code's hash, and the answer is `no-store`. It is readable again
until it expires, because the confirmation screen reloads; it carries no name of a
person, no client, no crew and no free text beyond the project's own title.

## Who can (issue #186 audit)

The POST: **any member** (a brief is what the member already sees on the shoot).
The GET: **whoever holds a live code**, nobody else.

## What the address is made of

`LIGHTWAKE_URL` of the settings (the product's host in each environment) + a fixed
path + the code. Lightwake redeems against ITS configured Aerset address, so a link
cannot point it anywhere.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import structlog
from fastapi import APIRouter, Response
from pydantic import BaseModel, model_validator
from sqlalchemy import delete, select, text

from aerset_api import ai_keys, lightwake_link, rule_titles
from aerset_api.auth import CurrentPrincipal, hash_token
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.ratelimit import RateExceeded, hit_limit, note_excess
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.routes.public_regulation import DISCLAIMER
from aerset_api.routes.shoots import SHOOT_LOAD, _detail
from aerset_domain import byok
from aerset_domain.errors import NotFoundError
from aerset_domain.lightwake_handoff import (
    HANDOFF_TTL,
    build_brief,
    new_code,
    restriction,
)
from aerset_domain.persistence.models import LightwakeHandoff, Project, Shoot
from aerset_domain.rate_limits import LIGHTWAKE_BRIEF_PER_CODE

log = structlog.get_logger(__name__)

router = APIRouter(tags=["lightwake-handoff"])

#: The page of Lightwake that receives the code. A fixed path on the configured host.
LIGHTWAKE_BRIEF_PATH = "/nuevo/brief"

_BY_CODE = "SELECT brief FROM app_lightwake_handoff_by_code(:h)"


class HandoffIn(BaseModel):
    """EXACTLY ONE of the two: a shoot, or a project (its next shoot, if it has one)."""

    shoot_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _one_of_them(self) -> HandoffIn:
        if (self.shoot_id is None) == (self.project_id is None):
            raise ValueError("send exactly one of shoot_id and project_id")
        return self


class HandoffOut(BaseModel):
    #: Where to send the browser. With `via == "form"` it carries the code and nothing else;
    #: with `via == "api"` it is the project already made in the studio's own Lightwake space.
    url: str
    expires_at: datetime | None = None
    via: str = "form"
    #: Why the API was not used although a connection exists (`rejected`, `busy`, `gone`,
    #: `unavailable`, `unreadable`); none when it was not tried or it worked.
    fallback: str | None = None


def _lightwake_base() -> str | None:
    """The product's host, or none: with none the button does not exist (404, no card).

    Off by default on purpose: a release of Aerset must not ship a button into a Lightwake
    that does not yet have the receiving page. Each environment turns it on by setting it."""
    return get_settings().lightwake_url.strip().rstrip("/") or None


def _brief_url(code: str) -> str:
    base = _lightwake_base()
    assert base is not None
    return f"{base}{LIGHTWAKE_BRIEF_PATH}?c={code}"


async def _shoot_brief(session: DbSession, principal: CurrentPrincipal, shoot: Shoot) -> dict:
    titles = await rule_titles.translations(session, principal.locale)
    detail = _detail(shoot, principal.locale, titles)
    drones = [
        (e.brand, e.model)
        for e in detail.equipment
        if str(getattr(e.category, "value", e.category)) in {"DRONE_FPV", "DRONE_STAB"}
    ]
    return build_brief(
        title=detail.project_title,
        place_name=detail.location_name,
        lat=detail.location_lat,
        lon=detail.location_lon,
        scheduled_date=detail.scheduled_date,
        is_night=detail.is_night,
        start_time=detail.start_time.strftime("%H:%M") if detail.start_time else None,
        end_time=detail.end_time.strftime("%H:%M") if detail.end_time else None,
        max_height_m=detail.max_height_m,
        drones=drones,
        requirements=[
            restriction(p.title, p.authority, p.status.value, p.deadline)
            for p in detail.permit_requests
        ],
        equipment_warnings=detail.equipment_warnings,
        checked_at=datetime.now(UTC),
        disclaimer=DISCLAIMER,
    )


async def _next_shoot(session: DbSession, tenant_id: str, project_id: uuid.UUID) -> Shoot | None:
    """The project's next shoot that is still on, else its latest one, else none."""
    today = datetime.now(UTC).date()
    rows = (
        (
            await session.execute(
                select(Shoot)
                .options(*SHOOT_LOAD)
                .where(
                    Shoot.project_id == project_id,
                    Shoot.tenant_id == tenant_id,
                    Shoot.status != "CANCELLED",
                )
                .order_by(Shoot.scheduled_date, Shoot.start_time, Shoot.id)
            )
        )
        .scalars()
        .all()
    )
    upcoming = [s for s in rows if s.scheduled_date >= today]
    return upcoming[0] if upcoming else (rows[-1] if rows else None)


class StatusOut(BaseModel):
    enabled: bool


async def _try_the_api(
    session: DbSession, principal: CurrentPrincipal, brief: dict, external_ref: str
) -> tuple[HandoffOut | None, str | None]:
    """Make the project through the studio's key, or say why not (#616).

    Anything short of a project made returns `(None, reason)` and the caller falls back to
    the form, so the button never ends in an error because of the key. A key Lightwake
    rejects is marked invalid (it is not retried on every click); the others are not.
    """
    row = await lightwake_link.get(session, principal.tenant_id)
    base = lightwake_link.api_base(get_settings())
    if row is None or base is None:
        return None, None
    if row.status == lightwake_link.STATUS_INVALID:
        return None, "rejected"
    try:
        key = lightwake_link.open_key(row, ai_keys.wrapper_for(get_settings()))
    except byok.NotConfigured:
        key = None
    if key is None:
        return None, "unreadable"
    payload = {**brief, "external_ref": external_ref, "locale": principal.locale}
    try:
        made = await lightwake_link.create_project(base, key, payload)
    except lightwake_link.LinkRejected:
        await lightwake_link.mark(session, row, valid=False)
        log.info("lightwake_key_rejected", tenant_id=principal.tenant_id)
        return None, "rejected"
    except lightwake_link.LinkGone:
        return None, "gone"
    except lightwake_link.LinkBusy:
        return None, "busy"
    except lightwake_link.LinkError:
        log.warning("lightwake_unreachable", tenant_id=principal.tenant_id)
        return None, "unavailable"
    log.info("lightwake_project_created", tenant_id=principal.tenant_id, again=not made.created)
    web = lightwake_link.web_base(get_settings())
    assert web is not None
    return HandoffOut(url=f"{web}{made.path}", via="api"), None


@router.get("/lightwake/status", response_model=StatusOut)
async def lightwake_status(principal: CurrentPrincipal) -> StatusOut:
    """Whether this environment sends briefs to Lightwake; the screens hide the card if not."""
    return StatusOut(enabled=_lightwake_base() is not None)


@router.post("/lightwake/handoffs", response_model=HandoffOut, status_code=201)
async def create_handoff(
    body: HandoffIn, session: DbSession, principal: CurrentPrincipal
) -> HandoffOut:
    """Freeze the brief of a shoot or a project and answer where to send the browser."""
    if _lightwake_base() is None:
        raise NotFoundError("LightwakeHandoff", "disabled")
    if body.shoot_id is not None:
        found = (
            await session.execute(
                select(Shoot)
                .options(*SHOOT_LOAD)
                .where(Shoot.id == body.shoot_id, Shoot.tenant_id == principal.tenant_id)
            )
        ).scalar_one_or_none()
        if found is None:
            raise NotFoundError("Shoot", body.shoot_id)
        brief = await _shoot_brief(session, principal, found)
    else:
        assert body.project_id is not None
        project = await get_tenant_owned_or_404(
            session, Project, principal.tenant_id, body.project_id
        )
        shoot = await _next_shoot(session, principal.tenant_id, project.id)
        if shoot is None:
            brief = build_brief(
                title=project.title, checked_at=datetime.now(UTC), disclaimer=DISCLAIMER
            )
        else:
            brief = await _shoot_brief(session, principal, shoot)
            brief["title"] = build_brief(
                title=project.title, checked_at=datetime.now(UTC), disclaimer=""
            )["title"]

    external_ref = str(body.shoot_id if body.shoot_id is not None else body.project_id)
    made, fallback = await _try_the_api(session, principal, brief, external_ref)
    if made is not None:
        return made

    now = datetime.now(UTC)
    # The sweep: this studio's expired rows. A brief is a place and a date; it does
    # not stay around once nobody can redeem it.
    await session.execute(
        delete(LightwakeHandoff).where(
            LightwakeHandoff.tenant_id == principal.tenant_id, LightwakeHandoff.expires_at < now
        )
    )
    code = new_code()
    expires_at = now + HANDOFF_TTL
    session.add(
        LightwakeHandoff(
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            code_hash=hash_token(code),
            brief=brief,
            expires_at=expires_at,
        )
    )
    await session.flush()
    log.info("lightwake_handoff_created", has_date=brief.get("date") is not None)
    return HandoffOut(url=_brief_url(code), expires_at=expires_at, fallback=fallback)


def _fingerprint(code: str) -> str:
    """Eight characters of the code's hash: enough to correlate, never a key."""
    return hash_token(code)[:8]


@router.get("/public/lightwake-brief/{code}")
async def redeem_brief(code: str, session: DbSession) -> Response:
    """The frozen brief of a live code, for Lightwake's server. No session.

    The limit is booked BEFORE the lookup, against the code's HASH (a bucket name
    reaches the log), so somebody trying codes is counted as much as somebody
    using one. Every way of not resolving answers the same 404 with a noun and
    no sentence: a 410 would confirm that a code once existed.
    """
    mark = await hit_limit(session, LIGHTWAKE_BRIEF_PER_CODE, hash_token(code))
    if mark.exceeded:
        note_excess(mark)
        raise RateExceeded(
            "Demasiadas aperturas seguidas de este código. Espera un momento.",
            retry_after=mark.reset_seconds,
            limit=LIGHTWAKE_BRIEF_PER_CODE.limit,
        )
    row = (await session.execute(text(_BY_CODE), {"h": hash_token(code)})).mappings().first()
    if row is None:
        raise NotFoundError("LightwakeHandoff", _fingerprint(code))
    return Response(
        content=json.dumps(row["brief"], ensure_ascii=False),
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )
