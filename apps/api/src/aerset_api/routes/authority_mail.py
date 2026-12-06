# SPDX-License-Identifier: AGPL-3.0-or-later
"""The letter a filing needs, already written: `GET …/permits/{id}/draft` (#313).

## Who can (issue #186 audit)

**Any member.** It reads the studio's own shoot, the MIR block and public
sources, and writes NOTHING — nothing is sent from here, the owner copies the
text or opens it in their own mail client. Preparing a filing is the day's work
of whoever flies, like the permit list it hangs from.

The composition is `aerset_domain.authority_mail` (pure). This route only
gathers the facts:

- the shoot, its project, its location and the aircraft assigned to it;
- the operator and pilot from the studio's MIR block (`tenant_settings`);
- for a protected space, the spaces MITECO publishes at the point and the
  managing body's address from `protected_area_contacts`;
- for an aerodrome or a CTR, ENAIRE's own zones at the point: the aerodrome's
  coordination address is the zone's structured `email` field, and a CTR/ATZ
  points at the PLANEA portal in its message. One ArcGIS call, made only when the
  owner opens the draft of one of those two filings.
"""

from __future__ import annotations

import re
import uuid

import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select, text

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.routes.flight_context import _client, arcgis_query
from aerset_api.routes.geo import ENAIRE_ZONES_URL
from aerset_api.routes.shoots import _load_shoot
from aerset_domain import authority_mail as mail
from aerset_domain.enums import DRONE_CATEGORIES
from aerset_domain.errors import NotFoundError
from aerset_domain.persistence.models import PermitRequest, TenantSettings
from aerset_domain.protected_area_contacts import contact_for

log = structlog.get_logger()

router = APIRouter(tags=["shoots"])

#: Hosts whose links in an ENAIRE message are worth offering: the portal a CTR
#: coordination is filed on, and the aerodrome operator's own procedure page.
_OFFICIAL_HOSTS = ("enaire.es", "aena.es")
_URL = re.compile(r"https?://[^\s<>\"']+")


class SourceOut(BaseModel):
    label: str
    url: str


class DraftOut(BaseModel):
    request_id: uuid.UUID
    rule_code: str
    channel: str
    to: str | None
    to_name: str | None
    portal_url: str | None
    #: The body's e-office filing, when it publishes one (#313): the way in
    #: when there is no address, and the official route when there is.
    form_url: str | None
    subject: str
    body: str
    missing: list[str]
    missing_labels: list[str]
    sources: list[SourceOut]


def _party(row: TenantSettings | None) -> mail.Party:
    if row is None:
        return mail.Party()

    def name(*parts: str | None) -> str | None:
        joined = " ".join(p.strip() for p in parts if p and p.strip())
        return joined or None

    return mail.Party(
        operator_name=name(row.op_legal_name, row.op_first_surname, row.op_second_surname),
        aesa_number=row.op_registration_number,
        phone=row.op_phone or row.pil_phone,
        email=row.pil_email or row.contact_email,
        city=row.op_city,
        pilot_name=name(row.pil_first_name, row.pil_first_surname, row.pil_second_surname),
        pilot_certificate=row.pil_competency_cert,
        insurer=row.pil_insurer,
        insurance_policy=row.pil_insurance_policy,
        insurance_valid_until=row.pil_insurance_valid_until,
    )


def _operation(shoot) -> mail.Operation:
    location = shoot.location
    aircraft = tuple(
        mail.Aircraft(
            name=" ".join(p for p in (e.brand, e.model) if p),
            weight_g=e.weight_g,
            eas_class=e.eas_class,
            serial=e.serial,
        )
        for e in shoot.equipment
        if e.category in DRONE_CATEGORIES
    )
    return mail.Operation(
        project_title=shoot.project.title,
        scheduled_date=shoot.scheduled_date,
        place_name=location.name if location else "",
        lat=location.lat if location else None,
        lon=location.lon if location else None,
        start_time=shoot.start_time,
        end_time=shoot.end_time,
        max_height_m=shoot.max_height_m,
        is_night=shoot.is_night,
        aircraft=aircraft,
    )


async def _spaces_at(session, lat: float, lon: float) -> list[tuple[str, str | None]]:
    rows = (
        await session.execute(
            text(
                "SELECT name, authority FROM protected_areas "
                "WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)) "
                "ORDER BY source, name"
            ),
            {"lat": lat, "lon": lon},
        )
    ).all()
    return [(r[0], r[1]) for r in rows]


async def _zones_at(lat: float, lon: float) -> list[dict] | None:
    async with _client() as client:
        payload = await arcgis_query(
            client,
            ENAIRE_ZONES_URL,
            {
                "geometry": f"{lon},{lat}",
                "geometryType": "esriGeometryPoint",
                "inSR": "4326",
                "spatialRel": "esriSpatialRelIntersects",
                "outFields": "name,identifier,message,email",
                "returnGeometry": "false",
                "f": "json",
            },
        )
    if payload is None:
        return None
    return [f.get("attributes") or {} for f in payload.get("features") or []]


def _official_links(message: str | None) -> list[str]:
    links = []
    for url in _URL.findall(message or ""):
        url = url.rstrip(".,;)")
        host = url.split("/")[2] if url.count("/") >= 2 else ""
        if any(host == h or host.endswith("." + h) for h in _OFFICIAL_HOSTS):
            links.append(url)
    return list(dict.fromkeys(links))


_AERODROME_WORDS = ("ctr", "tma", "atz", "fiz", "cta")


@router.get("/shoots/{shoot_id}/permits/{request_id}/draft", response_model=DraftOut)
async def permit_draft(
    shoot_id: uuid.UUID,
    request_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> DraftOut:
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    request = next((p for p in shoot.permit_requests if p.id == request_id), None)
    if request is None or not isinstance(request, PermitRequest):
        raise NotFoundError("PermitRequest", request_id)
    if request.rule_code not in mail.DRAFTABLE_RULES:
        raise NotFoundError("PermitDraft", request_id)

    settings = (
        await session.execute(
            select(TenantSettings).where(TenantSettings.tenant_id == principal.tenant_id)
        )
    ).scalar_one_or_none()
    party = _party(settings)
    op = _operation(shoot)
    lat, lon = op.lat, op.lon

    if request.rule_code == "PROTECTED_AREA_AUTH":
        spaces = await _spaces_at(session, lat, lon) if lat is not None and lon is not None else []
        authorities = [a for _, a in spaces if a]
        manager = authorities[0] if authorities else None
        contact = contact_for(manager)
        sources = []
        form_url = contact.form_url if contact else None
        if contact is not None:
            sources.append(mail.Source(label=contact.body, url=contact.source_url))
        sources.append(
            mail.Source(
                label="Espacios protegidos: © MITECO (Banco de Datos de la Naturaleza)",
                url="https://www.miteco.gob.es/es/biodiversidad/servicios/banco-datos-naturaleza/",
            )
        )
        draft = mail.protected_area(
            op,
            party,
            spaces=[name for name, _ in spaces],
            manager=manager,
            recipient=contact.email if contact else None,
            recipient_name=contact.body if contact else manager,
            sources=tuple(sources),
        )
    else:
        form_url = None
        zones = await _zones_at(lat, lon) if lat is not None and lon is not None else None
        zones = zones or []
        if request.rule_code == "AERODROME_PROXIMITY":
            aerodromes = [
                z
                for z in zones
                if not any(w in (z.get("name") or "").lower().split() for w in _AERODROME_WORDS)
            ]
            chosen = next((z for z in aerodromes if (z.get("email") or "").strip()), None)
            chosen = chosen or (aerodromes[0] if aerodromes else None)
            links = _official_links(chosen.get("message") if chosen else None)
            draft = mail.aerodrome(
                op,
                party,
                aerodrome_name=(chosen or {}).get("name") or None,
                recipient=((chosen or {}).get("email") or "").strip() or None,
                sources=tuple(
                    [
                        mail.Source(
                            label="Zonas geográficas UAS: ENAIRE", url="https://drones.enaire.es/"
                        )
                    ]
                    + [mail.Source(label="Procedimiento del gestor", url=u) for u in links]
                ),
            )
        else:
            controlled = [
                z
                for z in zones
                if any(w in (z.get("name") or "").lower().split() for w in ("ctr", "atz", "fiz"))
            ]
            links = [u for z in controlled for u in _official_links(z.get("message"))]
            portal = next((u for u in links if "planea" in u), None)
            draft = mail.controlled_airspace(
                op,
                party,
                zones=[z.get("name") or "" for z in controlled],
                portal_url=portal,
                sources=(
                    mail.Source(
                        label="Zonas geográficas UAS: ENAIRE", url="https://drones.enaire.es/"
                    ),
                ),
            )

    log.info(
        "permit_draft_composed",
        rule=request.rule_code,
        channel=draft.channel.value,
        has_recipient=bool(draft.to),
        missing=len(draft.missing),
    )
    return DraftOut(
        request_id=request.id,
        rule_code=request.rule_code,
        channel=draft.channel.value,
        to=draft.to,
        to_name=draft.to_name,
        portal_url=draft.portal_url,
        form_url=form_url,
        subject=draft.subject,
        body=draft.body,
        missing=list(draft.missing),
        missing_labels=[mail.MISSING_LABELS[k] for k in draft.missing],
        sources=[SourceOut(label=s.label, url=s.url) for s in draft.sources],
    )
