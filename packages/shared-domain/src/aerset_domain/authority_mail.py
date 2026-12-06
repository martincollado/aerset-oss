# SPDX-License-Identifier: AGPL-3.0-or-later
"""The letter a filing needs, already written (issue #313).

## Why

On 2026-09-28 the owner, planning a real shoot at Ucieda (Parque Natural
Saja-Besaya), had to ask the assistant to draft the mail to Cantabria's
biodiversity directorate — and then type his own name, AESA number, phone and
aircraft into it, although every one of them was already in Aerset. A filing
the product KNOWS is needed, whose recipient it can name and whose facts it
holds, should arrive written.

## What it is, and what it is NOT (#223)

A REQUEST, never a statement that the flight may go ahead. The letter asks the
competent body for authorisation or coordination, lays out the operation, and
offers the rest of the paperwork. It does not say the operation complies, and it
does not quote a legal deadline: those are the body's to decide.

Pure: every fact comes in as an argument, nothing is read from a clock or a
database. The letter is in SPANISH whatever the reader's interface language —
it goes to a Spanish public body, the same reason the consent sentence of the
waitlist is frozen in the language it was signed in.

## The three channels, as ENAIRE publishes them (measured 2026-09-29)

- A protected natural space: a mail to the REGIONAL managing body
  (`protected_area_contacts.py`, read on each body's own site).
- An aerodrome zone: ENAIRE's zone carries the aerodrome's coordination address in
  its structured `email` field (Santander: the airport's operational-safety mail).
- A CTR/ATZ: ENAIRE's message sends the operator to its PLANEA portal. That is not
  a mail, so the «draft» is the text to paste there, with the link.

## A missing fact is SAID, never guessed

Each field the studio does not hold becomes a visible «[falta: …]» in the text
and a key in `missing`, so the screen can send the owner to where it is filled.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from enum import StrEnum


class Channel(StrEnum):
    EMAIL = "email"
    PORTAL = "portal"


#: What each missing key is called inside the letter.
MISSING_LABELS: dict[str, str] = {
    "operator_name": "nombre o razón social del operador",
    "aesa_number": "número de registro de operador de AESA",
    "phone": "teléfono de contacto",
    "email": "correo de contacto",
    "pilot_name": "nombre del piloto a distancia",
    "aircraft": "aeronave asignada al rodaje",
    "place": "coordenadas de la localización",
    "schedule": "horario previsto",
    "max_height": "altura máxima",
    "recipient": "dirección del destinatario",
    "aerodrome": "aeródromo afectado",
    "airspace": "espacio aéreo controlado afectado",
}

#: Keys that are not the studio's data but the SITUATION: who to write to and
#: about what. The screen says them apart from the MIR notice.
SITUATION_KEYS = frozenset({"recipient", "aerodrome", "airspace"})


@dataclass(frozen=True)
class Aircraft:
    name: str
    weight_g: int | None = None
    eas_class: str | None = None
    serial: str | None = None


@dataclass(frozen=True)
class Party:
    """Who flies and who answers for the flight: the MIR block of the studio."""

    operator_name: str | None = None
    aesa_number: str | None = None
    phone: str | None = None
    email: str | None = None
    city: str | None = None
    pilot_name: str | None = None
    pilot_certificate: str | None = None
    insurer: str | None = None
    insurance_policy: str | None = None
    insurance_valid_until: date | None = None


@dataclass(frozen=True)
class Operation:
    project_title: str
    scheduled_date: date
    place_name: str
    lat: float | None = None
    lon: float | None = None
    start_time: time | None = None
    end_time: time | None = None
    max_height_m: int | None = None
    is_night: bool = False
    aircraft: tuple[Aircraft, ...] = ()


@dataclass(frozen=True)
class Source:
    label: str
    url: str


@dataclass(frozen=True)
class Draft:
    channel: Channel
    subject: str
    body: str
    to: str | None = None
    to_name: str | None = None
    portal_url: str | None = None
    missing: tuple[str, ...] = ()
    sources: tuple[Source, ...] = field(default_factory=tuple)


# ---------------------------------------------------------------------------
# The pieces every letter shares
# ---------------------------------------------------------------------------


class _Gaps:
    """Collects what is missing while the text is being written."""

    def __init__(self) -> None:
        self.keys: list[str] = []

    def fill(self, value: str | None, key: str) -> str:
        if value is not None and str(value).strip():
            return str(value).strip()
        if key not in self.keys:
            self.keys.append(key)
        return f"[falta: {MISSING_LABELS[key]}]"


def _date(value: date) -> str:
    return value.strftime("%d/%m/%Y")


def _hhmm(value: time) -> str:
    return value.strftime("%H:%M")


def _coords(op: Operation) -> str | None:
    if op.lat is None or op.lon is None:
        return None
    return f"{op.lat:.6f}, {op.lon:.6f}"


def _aircraft_line(craft: Aircraft) -> str:
    details: list[str] = []
    if craft.weight_g is not None:
        details.append(f"{craft.weight_g} g")
    if craft.eas_class and craft.eas_class not in ("LEGACY", "UNKNOWN"):
        details.append(f"clase {craft.eas_class}")
    elif craft.eas_class == "LEGACY":
        details.append("sin marcado de clase")
    if craft.serial:
        details.append(f"n.º de serie {craft.serial}")
    return f"{craft.name} ({', '.join(details)})" if details else craft.name


def _operation_block(op: Operation, gaps: _Gaps) -> list[str]:
    schedule = (
        f"de {_hhmm(op.start_time)} a {_hhmm(op.end_time)} h"
        if op.start_time and op.end_time
        else (f"a partir de las {_hhmm(op.start_time)} h" if op.start_time else None)
    )
    lines = [
        f"- Proyecto / actividad: {op.project_title}",
        f"- Fecha: {_date(op.scheduled_date)}",
        f"- Horario previsto: {gaps.fill(schedule, 'schedule')}",
        f"- Lugar: {op.place_name} (coordenadas {gaps.fill(_coords(op), 'place')})",
        "- Altura máxima sobre el terreno: "
        + gaps.fill(f"{op.max_height_m} m" if op.max_height_m else None, "max_height"),
        f"- Operación {'nocturna' if op.is_night else 'diurna'}",
    ]
    if op.aircraft:
        if len(op.aircraft) == 1:
            lines.append(f"- Aeronave: {_aircraft_line(op.aircraft[0])}")
        else:
            lines.append("- Aeronaves:")
            lines.extend(f"  - {_aircraft_line(a)}" for a in op.aircraft)
    else:
        lines.append(f"- Aeronave: {gaps.fill(None, 'aircraft')}")
    return lines


def _party_block(party: Party, gaps: _Gaps) -> list[str]:
    lines = [
        f"- Operador: {gaps.fill(party.operator_name, 'operator_name')}",
        f"- Número de registro de operador (AESA): {gaps.fill(party.aesa_number, 'aesa_number')}",
        f"- Piloto a distancia: {gaps.fill(party.pilot_name, 'pilot_name')}",
    ]
    if party.pilot_certificate:
        lines.append(f"- Certificado del piloto: {party.pilot_certificate}")
    if party.insurer or party.insurance_policy:
        insurance = ", ".join(
            p
            for p in (
                party.insurer,
                f"póliza {party.insurance_policy}" if party.insurance_policy else None,
                (
                    f"vigente hasta el {_date(party.insurance_valid_until)}"
                    if party.insurance_valid_until
                    else None
                ),
            )
            if p
        )
        lines.append(f"- Seguro de responsabilidad civil: {insurance}")
    lines.append(
        f"- Contacto: {gaps.fill(party.phone, 'phone')} · {gaps.fill(party.email, 'email')}"
    )
    return lines


def _signature(party: Party, gaps: _Gaps) -> list[str]:
    return [
        "Atentamente,",
        "",
        gaps.fill(party.operator_name, "operator_name"),
        gaps.fill(party.phone, "phone"),
        gaps.fill(party.email, "email"),
    ]


def _names(items: list[str]) -> str:
    unique = list(dict.fromkeys(i for i in items if i))
    if len(unique) <= 1:
        return unique[0] if unique else ""
    return ", ".join(unique[:-1]) + " y " + unique[-1]


# ---------------------------------------------------------------------------
# The three letters
# ---------------------------------------------------------------------------


def protected_area(
    op: Operation,
    party: Party,
    *,
    spaces: list[str],
    manager: str | None,
    recipient: str | None,
    recipient_name: str | None,
    sources: tuple[Source, ...] = (),
) -> Draft:
    """A CONSULTATION to the body that manages the protected natural space(s).

    Since 2026-10-19 (owner's decision, migration 0163) ENAIRE publishes these spaces
    as an informative zone that «no implica la restricción o autorización para el
    sobrevuelo conforme a la normativa aeronáutica», so the letter no longer opens by
    asking for an authorisation nobody has said is needed: it asks whether the
    operation needs one or is subject to conditions, and asks for it in that case.
    """
    gaps = _Gaps()
    names = _names(spaces) or op.place_name
    to = recipient if recipient else None
    if to is None:
        gaps.fill(None, "recipient")
    body = [
        "Estimados/as señores/as:",
        "",
        f"{gaps.fill(party.operator_name, 'operator_name')}, operador de UAS con número de "
        f"registro {gaps.fill(party.aesa_number, 'aesa_number')}, consulta si un vuelo con "
        f"aeronave no tripulada (dron) dentro del espacio natural protegido {names}"
        + (f" (órgano gestor: {manager})" if manager else "")
        + " requiere autorización o está sujeto a condiciones y, en su caso, "
        "solicita la autorización correspondiente.",
        "",
        "Datos de la operación:",
        *_operation_block(op, gaps),
        "",
        "Operador y piloto:",
        *_party_block(party, gaps),
        "",
        "Quedamos a su disposición para aportar la documentación adicional que "
        "necesiten (plan de vuelo, acreditaciones o póliza) y para ajustar la "
        "operación a las condiciones que el órgano gestor determine.",
        "",
        *_signature(party, gaps),
    ]
    subject = (
        f"Consulta sobre vuelo con dron en {names} · "
        f"{_date(op.scheduled_date)} · {op.project_title}"
    )
    return Draft(
        channel=Channel.EMAIL,
        subject=subject,
        body="\n".join(body),
        to=to,
        to_name=recipient_name or manager,
        missing=tuple(gaps.keys),
        sources=sources,
    )


def aerodrome(
    op: Operation,
    party: Party,
    *,
    aerodrome_name: str | None,
    recipient: str | None,
    sources: tuple[Source, ...] = (),
) -> Draft:
    """A coordination request to the aerodrome, at the address ENAIRE publishes."""
    gaps = _Gaps()
    aerodrome = gaps.fill(aerodrome_name, "aerodrome")
    if not recipient:
        gaps.fill(None, "recipient")
    body = [
        "Estimados/as señores/as:",
        "",
        f"{gaps.fill(party.operator_name, 'operator_name')}, operador de UAS con número de "
        f"registro {gaps.fill(party.aesa_number, 'aesa_number')}, solicita la coordinación de "
        f"un vuelo con aeronave no tripulada (dron) en la zona geográfica del aeródromo "
        f"{aerodrome}.",
        "",
        "Datos de la operación:",
        *_operation_block(op, gaps),
        "",
        "Operador y piloto:",
        *_party_block(party, gaps),
        "",
        "Quedamos a su disposición para aportar la documentación adicional que "
        "necesiten y para ajustar la operación a las condiciones que nos indiquen.",
        "",
        *_signature(party, gaps),
    ]
    return Draft(
        channel=Channel.EMAIL,
        subject=(
            f"Solicitud de coordinación de vuelo UAS · {aerodrome_name or op.place_name} · "
            f"{_date(op.scheduled_date)}"
        ),
        body="\n".join(body),
        to=recipient or None,
        to_name=aerodrome_name,
        missing=tuple(gaps.keys),
        sources=sources,
    )


def controlled_airspace(
    op: Operation,
    party: Party,
    *,
    zones: list[str],
    portal_url: str | None,
    sources: tuple[Source, ...] = (),
) -> Draft:
    """The text to paste into ENAIRE's portal for a CTR/ATZ coordination."""
    gaps = _Gaps()
    names = _names(zones) or gaps.fill(None, "airspace")
    body = [
        f"Solicitud de coordinación para vuelo UAS en {names}.",
        "",
        "Datos de la operación:",
        *_operation_block(op, gaps),
        "",
        "Operador y piloto:",
        *_party_block(party, gaps),
    ]
    return Draft(
        channel=Channel.PORTAL,
        subject=(
            f"Coordinación de vuelo UAS · {_names(zones) or op.place_name} · "
            f"{_date(op.scheduled_date)}"
        ),
        body="\n".join(body),
        to_name="ENAIRE",
        portal_url=portal_url,
        missing=tuple(gaps.keys),
        sources=sources,
    )


#: The rules whose filing is a letter or a portal request this module can write.
DRAFTABLE_RULES = frozenset({"PROTECTED_AREA_AUTH", "AERODROME_PROXIMITY", "CTR_COORDINATION"})
