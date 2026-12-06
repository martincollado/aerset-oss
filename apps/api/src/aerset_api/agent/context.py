# SPDX-License-Identifier: AGPL-3.0-or-later
"""Assemble the deterministic ground truth about a shoot, as text for the prompt.

This is what the engine already knows and the agent must not contradict: the
applicable permit requests (with their authority and deadline), the location's
flags, the heaviest drone assigned, and any protected areas MITECO reports for
the location. The agent explains and cites on top of this; it does not re-derive
it.
"""

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from aerset_api.services import build_context
from aerset_domain.enums import DRONE_CATEGORIES, PermitRequestStatus
from aerset_domain.errors import NotFoundError
from aerset_domain.permits.engine import describe_facts, unverified_facts
from aerset_domain.persistence.models import Shoot


async def build_shoot_context(
    session: AsyncSession, tenant_id: str, shoot_id: uuid.UUID
) -> tuple[str, dict]:
    """Return (human-readable context string, structured summary)."""
    shoot = (
        await session.execute(
            select(Shoot)
            .options(
                selectinload(Shoot.location),
                selectinload(Shoot.project),
                selectinload(Shoot.equipment),
                selectinload(Shoot.permit_requests),
            )
            .where(Shoot.id == shoot_id, Shoot.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if shoot is None:
        raise NotFoundError("Shoot", shoot_id)

    loc = shoot.location
    # environment is a String column typed as the enum; SQLAlchemy returns the
    # raw value, which may be a str or the enum depending on how it was loaded.
    environment = getattr(loc.environment, "value", loc.environment)
    drone_weights = [
        e.weight_g
        for e in shoot.equipment
        if e.category in DRONE_CATEGORIES and e.weight_g is not None
    ]
    max_weight = max(drone_weights) if drone_weights else None

    # Protected areas from MITECO for the location, if it has coordinates.
    protected: list[str] = []
    if loc.lat is not None and loc.lon is not None:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT designation_code, name, authority
                    FROM protected_areas
                    WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
                    ORDER BY source, name
                    """
                ),
                {"lat": loc.lat, "lon": loc.lon},
            )
        ).all()
        protected = [f"{r[0]} {r[1]} (autorización: {r[2]})" for r in rows]

    applicable = [p for p in shoot.permit_requests if p.status != PermitRequestStatus.NOT_REQUIRED]

    lines = [
        f"- Fecha de rodaje: {shoot.scheduled_date}" + (" (nocturno)" if shoot.is_night else ""),
        f"- Localización: {loc.name}, entorno {environment}"
        + (f", coords {loc.lat},{loc.lon}" if loc.lat is not None else ""),
        f"- Condiciones: CTR={loc.in_ctr}, aeródromo próximo={loc.near_aerodrome}, "
        f"espacio protegido (casilla)={loc.in_protected_area}",
        f"- Dron más pesado asignado: {max_weight} g"
        if max_weight is not None
        else "- Sin dron asignado todavía",
    ]
    # Where the weight and the class marking come from. It goes in the model's
    # context because the assistant EXPLAINS what the engine decides, and
    # explaining a 250 g threshold without saying that the weight was typed by
    # its owner lends that number an authority it does not have. Same rule as the
    # corpus citations.
    unverified = describe_facts(unverified_facts(build_context(shoot)))
    if unverified:
        lines.append(
            f"- ATENCIÓN: {unverified} son datos que aportó el operador y Aerset no ha "
            "verificado. Si una respuesta depende de ellos, dilo."
        )
    if applicable:
        lines.append("- Trámites que el motor considera aplicables:")
        for p in applicable:
            deadline = f", límite {p.deadline}" if p.deadline else ""
            lines.append(f"    · {p.rule_code}: {p.title} — {p.authority}{deadline}")
    else:
        lines.append("- El motor no encuentra trámites aplicables con esta configuración.")
    if protected:
        lines.append("- Espacios naturales protegidos (MITECO) en el punto:")
        lines.extend(f"    · {p}" for p in protected)

    summary = {
        "scheduled_date": str(shoot.scheduled_date),
        "is_night": shoot.is_night,
        "environment": environment,
        "max_drone_weight_g": max_weight,
        "unverified_specs": list(unverified_facts(build_context(shoot))),
        "applicable_permits": [p.rule_code for p in applicable],
        "protected_areas": protected,
    }
    return "\n".join(lines), summary
