# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tenant self-service: plan usage, public portfolio settings, members.

## Who can (issue #186 audit)

Split, and each half for its own reason:

- **Administration** for what changes what the studio IS: the public page
  (`PUT /public`) and the Ministerio del Interior record (`PUT /operator`), which
  is the identity a flight is communicated under. They already were.
- **Any member** for the READS. `GET /tenant` is what paints the plan and the
  counters on every studio screen, so closing it would switch off half the
  product for a member; and `GET /members` shows the colleagues, which is who
  works here. Showing consumption is not being able to change it: the plan is
  written only by the Stripe webhook, through `app_apply_subscription()`.
- **Any member** for `POST /usage/map-load`, which is a platform counter fired by
  `navigator.sendBeacon` and costs the tenant nothing.

**The `member` table is not written from here and cannot be**: Better Auth writes
it and only Better Auth. Removing somebody lives in
`apps/web/src/lib/miembros.ts` (issue #184), where the brake on the last
administrator also is.
"""

from datetime import UTC, date, datetime

import structlog
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, text

from aerset_api import live_voice
from aerset_api.auth import CurrentPrincipal, RequireAdmin
from aerset_api.deps import DbSession
from aerset_api.tenancy import (
    AGENT_QUERY,
    COUNTED,
    DOCUMENT_OCR,
    DRONE_BRIEFING,
    MAP_LOAD,
    STORYBOARD,
    get_settings_row,
    media_downloads_used,
    media_library_on,
    media_storage_usage,
    monthly_usage,
    record_usage,
)
from aerset_domain.entitlements import PLAN_INFO, limits_for
from aerset_domain.enums import MemberRole, Plan, SubscriptionStatus
from aerset_domain.identity import check_operator
from aerset_domain.persistence.models import Shoot

router = APIRouter(prefix="/tenant", tags=["tenant"])
log = structlog.get_logger()


def _subscription_status_of(raw: str | None) -> SubscriptionStatus:
    """The subscription status, with a fallback. **Review #167, finding M9.**

    This used to be a bare `SubscriptionStatus(settings.subscription_status)`, and
    that call **took down the WHOLE studio**: `GET /v1/tenant` is what paints the
    plan and the counters on each of the 33 screens, so a single unknown value in
    that column left a tenant with no product at all — a 500 and a `ValueError` in
    the log. Reproduced by writing `'active'` in lower case through
    `app_apply_subscription()`.

    The real frontier is the DATABASE and it is migration 0087, which is what
    stops that value being written at all — exactly as
    `tenant_settings_plan_valid` has been doing for `plan` since 0015. This is
    the belt on this side, and both are needed: the column already has rows
    written, and a `NOT VALID` constraint does not look at those.

    **It degrades to `NONE` and logs at ERROR.** `NONE` is the column's own
    default and means «there is no subscription», which is exactly what can be
    affirmed about a value nobody can read; and it is the safe direction, because
    all this field carries on screen is a label — the plan, which is what opens
    doors, comes from `plan` and not from here. What must NOT happen is silence:
    an unreadable status is a hand-written row somebody has to look at.
    """
    try:
        return SubscriptionStatus(raw)
    except ValueError:
        log.error(
            "subscription_status_desconocido",
            valor=str(raw)[:40],
            hint="mira quién escribió esa fila; el vocabulario está en la migración 0087",
        )
        return SubscriptionStatus.NONE


class UsageItem(BaseModel):
    used: int
    limit: int | None


class PublicSettingsIn(BaseModel):
    public_enabled: bool = False
    headline: str | None = None
    bio_md: str | None = None
    contact_email: str | None = None
    location_label: str | None = None


class OperatorSettingsIn(BaseModel):
    """Operator identity + default pilot for the MIR communication."""

    model_config = ConfigDict(from_attributes=True)

    op_doc_type: str | None = None
    op_doc_number: str | None = None
    op_legal_name: str | None = None
    op_first_surname: str | None = None
    op_second_surname: str | None = None
    op_address: str | None = None
    op_province: str | None = None
    op_city: str | None = None
    op_postal_code: str | None = None
    op_phone: str | None = None
    op_registration_number: str | None = None
    pil_doc_type: str | None = None
    pil_doc_number: str | None = None
    pil_first_name: str | None = None
    pil_first_surname: str | None = None
    pil_second_surname: str | None = None
    pil_province: str | None = None
    pil_phone: str | None = None
    pil_email: str | None = None
    pil_competency_cert: str | None = None
    pil_training_accreditation: str | None = None
    pil_insurance_policy: str | None = None
    pil_insurer: str | None = None
    pil_insurance_valid_until: date | None = None


class OperatorWarningOut(BaseModel):
    """A datum of the MIR record that looks wrong, and what to look at.

    **It is not a validation error and it never travels as one.** It comes out in
    the 200 of the `GET` and in that of the `PUT` that has just stored that very
    datum: saving always works, and this is what is shown beside the field
    afterwards.

    A 422 here would be exactly the opposite of what was decided — see
    `identity.py`.
    """

    #: The column's name, which is also the field's `id` on `/studio/mir`.
    campo: str
    mensaje: str


class TenantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tenant_id: str
    name: str
    slug: str
    role: MemberRole
    plan: Plan
    plan_name: str
    subscription_status: SubscriptionStatus
    public_enabled: bool
    #: `custom_domain` used to travel here and left on 2026-08-12 with the offer
    #: (issue #157): the form on `/studio/ajustes`, which no longer exists, read
    #: it. The column is still in the database and the platform panel still shows
    #: it, which is where it makes sense while it can only be set out of band.
    headline: str | None
    bio_md: str | None
    contact_email: str | None
    location_label: str | None
    operator: OperatorSettingsIn
    #: At most one per field. Empty when there is nothing to object to.
    operator_warnings: list[OperatorWarningOut]
    usage: dict[str, UsageItem]
    members: int


async def _build(session: DbSession, principal: CurrentPrincipal) -> TenantOut:
    settings = await get_settings_row(session, principal.tenant_id)
    plan = Plan(settings.plan)
    limits = limits_for(plan)

    org = (
        await session.execute(
            text('SELECT name, slug FROM "organization" WHERE id = :id'),
            {"id": principal.tenant_id},
        )
    ).first()

    usage: dict[str, UsageItem] = {}
    for resource, model in COUNTED.items():
        used = (
            await session.execute(
                select(func.count())
                .select_from(model)
                .where(model.tenant_id == principal.tenant_id)
            )
        ).scalar_one()
        usage[resource] = UsageItem(used=used, limit=getattr(limits, resource))

    now = datetime.now(tz=UTC)
    month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
    shoots_this_month = (
        await session.execute(
            select(func.count())
            .select_from(Shoot)
            .where(Shoot.tenant_id == principal.tenant_id, Shoot.created_at >= month_start)
        )
    ).scalar_one()
    usage["shoots_per_month"] = UsageItem(used=shoots_this_month, limit=limits.shoots_per_month)

    # **The monthly AI quotas, which did not travel here until issue #118.**
    #
    # Without them, the product's three paid capabilities were the only ones
    # whose consumption could not be seen on any screen: one met the 402 without
    # ever having had a counter in front of one. A cap that is only known by
    # bumping into it reads as a product bug, not as a plan's limit — and that
    # holds for FREE's ten-query quota just as much as for the EXPERT ceiling
    # this same issue adds.
    #
    # They are counted with `monthly_usage`, which is the SAME function the gates
    # use (`enforce_agent_query`, `enforce_storyboard`, `document_ocr_allowed`).
    # Counting here on our own is how one ends up showing «120/5000» to somebody
    # who has just received a 402.
    for recurso, kind, cap in (
        ("agent_queries_per_month", AGENT_QUERY, limits.agent_queries_per_month),
        ("document_ocr_per_month", DOCUMENT_OCR, limits.document_ocr_per_month),
        (
            "storyboard_generations_per_month",
            STORYBOARD,
            limits.storyboard_generations_per_month,
        ),
        (
            "drone_briefings_per_month",
            DRONE_BRIEFING,
            limits.drone_briefings_per_month,
        ),
    ):
        usage[recurso] = UsageItem(
            used=await monthly_usage(session, principal.tenant_id, kind, now),
            limit=cap,
        )

    # The premium voice of «Rodando» (#341, wave D), in MINUTES and counted by the
    # same function the voice routes refuse with (`live_voice.voice_ms_used`).
    usage["premium_voice_minutes_per_month"] = UsageItem(
        used=live_voice.minutes_used(
            await live_voice.voice_ms_used(session, principal.tenant_id, now)
        ),
        limit=limits.premium_voice_minutes_per_month,
    )

    # The media library's capacity and its downloads (ADR-060, issue #383), only
    # while the feature is on: a counter of a screen the studio cannot open would
    # be a promise. Read with the SAME two functions the upload and the download
    # refuse with, in BYTES (the screen formats them): «38,2 GB de 50 GB» shown to
    # somebody who just got a 402 at 37 is the bug #118 named.
    if media_library_on():
        storage = await media_storage_usage(session, principal.tenant_id)
        usage["media_storage_bytes"] = UsageItem(used=storage.used, limit=storage.capacity)
        usage["media_download_bytes_per_month"] = UsageItem(
            used=await media_downloads_used(session, principal.tenant_id, now),
            limit=limits.media_download_bytes_per_month,
        )

    members = (
        await session.execute(
            text('SELECT count(*) FROM "member" WHERE "organizationId" = :id'),
            {"id": principal.tenant_id},
        )
    ).scalar_one()
    # The member cap travels with the rest of the consumption even though this
    # API does not write that table —Better Auth does (issue #142)—, because the
    # screen that shows it has to read the number from the SERVER and not carry
    # it written down: a copied number drifts from the one that really refuses,
    # and then the screen lies. Same rule as the thumbnail weight cap.
    usage["members"] = UsageItem(used=members, limit=limits.members)

    # The warnings are recomputed on every read instead of being stored. They
    # are a pure function of the data itself, so a stored copy could only ever be
    # stale — and it would be enough to fine-tune a message for somebody's record
    # to spend months showing the old text.
    operator = OperatorSettingsIn.model_validate(settings)

    return TenantOut(
        tenant_id=principal.tenant_id,
        name=org[0] if org else "—",
        slug=org[1] if org else "—",
        role=principal.role,
        plan=plan,
        plan_name=PLAN_INFO[plan]["name"],
        subscription_status=_subscription_status_of(settings.subscription_status),
        public_enabled=settings.public_enabled,
        headline=settings.headline,
        bio_md=settings.bio_md,
        contact_email=settings.contact_email,
        location_label=settings.location_label,
        operator=operator,
        operator_warnings=[
            # `campo`/`mensaje` are the WIRE keys `apps/web/src/lib/api.ts` reads;
            # `field`/`message` are the domain's. The two are spelled apart on
            # purpose — the payload is copy for a screen and cannot move without
            # the screen moving with it.
            OperatorWarningOut(campo=advisory.field, mensaje=advisory.message)
            for advisory in check_operator(operator.model_dump())
        ],
        usage=usage,
        members=members,
    )


@router.get("", response_model=TenantOut)
async def get_tenant(session: DbSession, principal: CurrentPrincipal) -> TenantOut:
    return await _build(session, principal)


@router.put("/public", response_model=TenantOut)
async def update_public_settings(
    body: PublicSettingsIn, session: DbSession, principal: RequireAdmin
) -> TenantOut:
    settings = await get_settings_row(session, principal.tenant_id)
    for key, value in body.model_dump().items():
        setattr(settings, key, value)
    await session.flush()
    return await _build(session, principal)


@router.put("/operator", response_model=TenantOut)
async def update_operator_settings(
    body: OperatorSettingsIn, session: DbSession, principal: RequireAdmin
) -> TenantOut:
    """Stores the MIR record. **Saving always works.**

    No identity check gets in the way here: the 200 carries the warnings inside
    (`operator_warnings`) about the data already written. A check digit says that
    something does not add up, not WHAT does not add up, and whoever has their
    document in front of them decides. If one day this starts returning a 422
    over a NIE, what breaks is the whole premise — see
    `aerset_domain/identity.py`.
    """
    settings = await get_settings_row(session, principal.tenant_id)
    for key, value in body.model_dump().items():
        setattr(settings, key, value)
    await session.flush()
    return await _build(session, principal)


# ────────────────────────────────────────────── the custom domain, withdrawn ──
#
# **`PUT /tenant/domain` lived here, and it was withdrawn on 2026-08-12 (issue
# #157, out of #102) along with the whole offer.** What was measured against
# production is not a code failure: the application works end to end and the
# client's request DOES NOT ARRIVE — the TLS handshake is cut off with an SNI we
# do not know, and behind it an empty 404 from Envoy would be waiting. Setting up
# a domain is today two manual interventions of ours per client, one of them with
# a deployment.
#
# **The route is withdrawn and not just the screen, and the reason is that the
# gate went with it.** The door was `enforce_feature(…, "custom_domain")`, and
# that column leaves `entitlements.Limits` in this same change: a route that
# outlives its own door is left open to all four plans, FREE included. And all it
# did was write a row that never serves anything, whereas the risk it already
# carried is real and is enumerated in the panel's «Dominio propio» chapter:
# **there is no ownership verification**, so anybody could claim somebody else's
# domain and, through the unique index of 0001, leave it blocked for them. With
# the offer withdrawn that risk has nothing left on the other side of the scale.
#
# **What is NOT touched, and it has to be said here because this is where one
# would look:** the `tenant_settings.custom_domain` column and its unique index
# stay (see `persistence/models.py`), `app_tenant_by_domain()` and the 0063 fix
# stay, and `classifyHost()` still tells the three cases apart. The
# `<slug>.lowlevel.studio` subdomain is free for everybody (ADR-011) and shares
# that whole machinery. A domain can still be set out of band, by the owner role,
# which is exactly the same scope as issuing its certificate.
#
# **The lesson of #156 does not go with the route**, because it was never about
# this route: a `tenant_id <>` —or any condition about ANOTHER tenant— inside a
# query running under RLS is always dead code, because the policy adds
# `tenant_id = app_current_tenant()` on the left and the half that contradicts it
# is not written in the SQL one reads. It is in CLAUDE.md and it is what applies
# to the next place it shows up.


class MemberOut(BaseModel):
    #: The id of the `member` ROW, which is what identifies a membership.
    #:
    #: It travels since issue #184 because it is what `removeMember` asks for in
    #: order to remove somebody, and not the account's: one same account can be
    #: in two organizations, and what is removed is one concrete membership. The
    #: plugin's route also accepts the email, and using it would force the screen
    #: to normalise it the way Better Auth normalises it — two copies of an
    #: identity rule, which is the family of bugs this repository already pays
    #: for.
    member_id: str
    user_id: str
    email: str
    name: str
    role: str


@router.get("/members", response_model=list[MemberOut])
async def list_members(session: DbSession, principal: CurrentPrincipal) -> list[MemberOut]:
    rows = (
        await session.execute(
            text(
                'SELECT m.id, m."userId", u.email, u.name, m.role FROM "member" m '
                'JOIN "user" u ON u.id = m."userId" '
                'WHERE m."organizationId" = :id ORDER BY m."createdAt"'
            ),
            {"id": principal.tenant_id},
        )
    ).all()
    return [MemberOut(member_id=r[0], user_id=r[1], email=r[2], name=r[3], role=r[4]) for r in rows]


@router.post("/usage/map-load", status_code=204)
async def record_map_load(session: DbSession, principal: CurrentPrincipal) -> None:
    """A map was instantiated in the browser. Count it.

    **Deliberately not gated and deliberately not capped.** No plan restricts
    maps and none should — the map is how an operator sees whether their point
    sits in a UAS zone, and metering that would meter the safety feature. This
    exists only so the platform knows how close it is to Google's free
    allowance, which is a cliff worth seeing coming.

    204 and no body: the caller is `navigator.sendBeacon`, which cannot read a
    response and must not be made to wait for one.

    Costs nothing to record and is never billed to the tenant — the price is
    attached at analysis time from `costs.METERED_PRICES`, because whether a
    given load fell inside the free allowance is a platform-wide question that
    a single request cannot answer.
    """
    await record_usage(session, principal.tenant_id, MAP_LOAD)
