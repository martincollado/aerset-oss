# SPDX-License-Identifier: AGPL-3.0-or-later
"""PROTECTED_AREA_AUTH becomes a CONSULTATION; CTR_COORDINATION states its 60 m / VLOS exemption.

Revision ID: 0163
Revises: 0162
Create Date: 2026-10-19

## Why: ENAIRE relabelled every natural space on 2026-10-19

Measured against servAIS that day: all 1.814 natural spaces
(`ENP/ENP_APP_Local_V4/MapServer/0`) and all 1.321 ZEPA (`/1`) carry the same
`REMARKS_TXT`: «Zona informativa … Datos NO AIP. No implica la restricción o
autorización para el sobrevuelo conforme a la normativa aeronáutica. No obstante,
está prohibido dar muerte, dañar, molestar o inquietar intencionadamente a los
animales silvestres … conforme al artículo 54.5 de la Ley 42/2007 …». The global rule
said the opposite — «exigen autorización del órgano gestor» — so on every protected
point the product asserted more than its own source does.

The owner chose **option A** (2026-10-19): the rule STAYS (it still fires on
`in_protected_area`) but as a consultation to the space's manager. What it says now is
written in `description_md` below, with the literal text of art. 54.5 cut from the
consolidated BOE with `curl` (never summarised: CLAUDE.md records a summariser that
invented a whole article). `source_url` moves to Ley 42/2007 because that is the norm
that always rules there; RD 517/2024 art. 37 is cited in the text.

## What the 30 days are now

Kept, unverified, and the note says what they are: a planning cushion to consult in
time to ask for an authorisation IF the manager says one is needed — not a legal term.
Removing them would claim an ABSENCE nobody verified (every space may have its own
procedure: rule 3 of «Mental model» forbids marking an unchecked absence as verified),
so `lead_time_verified` stays false and the note carries «SIN VERIFICAR».

## And the 60 m exemption of the CTR rule

RD 517/2024 art. 42.2.a lets a VLOS operation in controlled airspace and FIZ go ahead
«a una altura máxima de 60 metros» outside the art. 41 aerodrome zones, and 42.3
exempts it from the flight plan and from ATC authorisation. Same migration because it
is the same kind of change (a rule's text catching up with the norm) and the same
table; the engine side (`zone_applies_at_height` now uses `>`) ships in the same PR.
The description also says what the product does NOT know: whether the flight is VLOS.
`lead_time_days`, `lead_time_verified` and its note are NOT touched.

## Rows already instantiated: deliberately not touched

`permit_requests.title` and the engine rows of `checklist_items` hold the old title and
label frozen on each shoot. They are tenant tables under `FORCE` and the owner role
sees zero of their rows without the switch, so a plain `UPDATE` here would match
nothing and say nothing (CLAUDE.md, «Tenancy»). Precedent: 0064 and 0131 rewrote
global rules the same way and left them. They heal by themselves:
`services.evaluate_shoot` rewrites `title`/`authority` of every request that is not
SUBMITTED/APPROVED and regenerates the engine checklist on the next create / edit /
re-evaluate of the shoot. Two consequences, written so nobody finds them in a report:
(1) a line already ticked as «Autorización del espacio natural obtenida» comes back as
«Consultado el gestor del espacio» **unticked** on re-evaluation (the state is carried
by (section, label), and the label changed on purpose: a tick that meant «authorised»
does not prove «consulted»); (2) a request already SUBMITTED/APPROVED keeps its old
title as the record of what was filed.

## The probe

`permit_rules` is `ENABLE`d and not `FORCE`d, asserted first as 0131 does. Each
`UPDATE` is read back by column and a mismatch aborts the deployment. A fresh database
(CI) has no global rows yet — the seed writes them — and that is not an error.
`test_verified_lead_times.py` crosses these constants with `seed.py` and the README.

Down: a no-op, like 0064 and 0131. Putting back «exigen autorización» would restore a
claim the source contradicts, on purpose.
"""

from collections.abc import Sequence
from datetime import date

import sqlalchemy as sa
from alembic import op

revision = "0163"
down_revision = "0162"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REVIEWED_AT = date(2026, 10, 19)

#: Field for field what `seed.py::GLOBAL_RULES` carries (a migration cannot import the
#: seed: it imports the ORM). `apps/api/tests/test_verified_lead_times.py` compares them.
PA_TITLE = "Consulta al gestor del espacio natural protegido"
PA_LABEL = "Consultado el gestor del espacio"
PA_SOURCE = "https://www.boe.es/buscar/act.php?id=BOE-A-2007-21490"
PA_DESCRIPTION = (
    "ENAIRE publica los espacios naturales protegidos y las ZEPA como **zona "
    "informativa («Datos NO AIP»)** que, según su propio texto, «no implica la "
    "restricción o autorización para el sobrevuelo conforme a la normativa "
    "aeronáutica»: en esa publicación no consta restricción ni autorización "
    "aeronáutica.\n\n"
    "Lo que sí rige siempre es el artículo 54.5 de la Ley 42/2007 del Patrimonio "
    "Natural y de la Biodiversidad: «Queda prohibido dar muerte, dañar, molestar o "
    "inquietar intencionadamente a los animales silvestres, sea cual fuere el "
    "método empleado o la fase de su ciclo biológico.»\n\n"
    "Cada espacio puede tener además su propia norma (plan rector de uso y gestión,"
    " PRUG, decreto autonómico) que limite el vuelo de drones o exija autorización,"
    " y eso lo dice el órgano gestor del espacio concreto, no ENAIRE. El artículo "
    "37 del RD 517/2024 prevé zonas geográficas de UAS restringidas para la "
    "protección medioambiental (artículo 19 del RD 1180/2018); en nuestras fuentes "
    "(ENAIRE servAIS) no constan todavía publicadas.\n\n"
    "**Consulta al órgano gestor antes de volar; esto no es asesoramiento legal.**"
)
PA_NOTE = (
    "SIN VERIFICAR, y no hay una cifra que verificar: ninguna norma fija un plazo "
    "para consultar al gestor de un espacio natural. ENAIRE publica estos espacios "
    "como zona informativa (Datos NO AIP) sin restricción ni autorización "
    "aeronáutica, y el artículo 54.5 de la Ley 42/2007 no prevé trámite alguno. Si "
    "el gestor responde que su plan rector o su decreto autonómico exige "
    "autorización, ese trámite y su plazo son del espacio concreto. Los 30 días son"
    " un colchón nuestro para consultar con tiempo de pedirla, no un plazo legal."
)
CTR_DESCRIPTION = (
    "Operación dentro de CTR: coordinación previa con ENAIRE o el proveedor de "
    "servicios de tránsito aéreo correspondiente.\n\n"
    "**Sin respuesta afirmativa expresa no se puede volar** (artículo 43.1 del RD "
    "517/2024), y el proveedor tiene **un mes** para contestar: si pasa sin "
    "acuerdo, la solicitud se entiende **denegada tácitamente** (artículo 43.9). De"
    " ahí los 30 días, que son un **mínimo**: si te piden cambios o más "
    "información, el mes vuelve a empezar. Cuanto antes, mejor.\n\n"
    "El plazo concreto de cada zona lo indica ENAIRE Drones junto al contacto con "
    "quien coordinar; este es el suelo que fija la norma, no el de tu zona.\n\n"
    "**Hasta 60 m de altura, en VLOS y fuera de las zonas de aeródromo o helipuerto"
    " del artículo 41, la norma exime de coordinar.** El artículo 42.2.a) del RD "
    "517/2024 admite en espacio aéreo controlado y FIZ las operaciones «con UAS "
    "dentro del alcance visual del piloto («VLOS» por sus siglas en inglés de "
    "«Visual Line Of Sight»), a una altura máxima de 60 metros y fuera de las zonas"
    " geográficas de UAS generales por razón de la seguridad operacional en el "
    "entorno de los aeródromos o helipuertos, civiles o militares, establecidas en "
    "el artículo 41», y el 42.3 las declara «exentas de la presentación de un plan "
    "de vuelo (FPL) y de la previa autorización del control de tránsito aéreo». Por"
    " eso, mientras la zona se publique desde 60 m AGL (como el CTR de Santander), "
    "una altura planificada de 60 m no activa esta regla y una de 61 m sí. **Aerset"
    " no sabe si tu vuelo es VLOS**: un vuelo fuera del alcance visual (BVLOS) "
    "dentro del CTR necesita coordinación aunque vaya por debajo de 60 m."
)


def _permit_rules_are_not_forced(conn) -> None:
    """If somebody ever FORCEs `permit_rules`, the UPDATEs below match zero rows with no
    error — so this asserts it before writing (the same belt as 0131)."""
    forced = conn.execute(
        sa.text(
            "SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.permit_rules'::regclass"
        )
    ).scalar_one()
    if forced:
        raise RuntimeError(
            "0163: permit_rules is FORCE ROW LEVEL SECURITY now; this migration's UPDATE "
            "would silently match nothing. Turn the platform switch on first."
        )


def _rewrite(conn) -> None:
    conn.execute(
        sa.text(
            """
            UPDATE permit_rules
               SET title              = :title,
                   description_md     = :description_md,
                   checklist_label    = :checklist_label,
                   source_url         = :source_url,
                   lead_time_verified = false,
                   lead_time_note     = :lead_time_note,
                   reviewed_at        = :reviewed_at
             WHERE tenant_id IS NULL
               AND code = 'PROTECTED_AREA_AUTH'
            """
        ),
        {
            "title": PA_TITLE,
            "description_md": PA_DESCRIPTION,
            "checklist_label": PA_LABEL,
            "source_url": PA_SOURCE,
            "lead_time_note": PA_NOTE,
            "reviewed_at": REVIEWED_AT,
        },
    )
    conn.execute(
        sa.text(
            """
            UPDATE permit_rules
               SET description_md = :description_md,
                   reviewed_at    = :reviewed_at
             WHERE tenant_id IS NULL
               AND code = 'CTR_COORDINATION'
            """
        ),
        {"description_md": CTR_DESCRIPTION, "reviewed_at": REVIEWED_AT},
    )


def _read_back(conn) -> None:
    """Never trust a rowcount alone: read the columns back and compare."""
    rows = {
        row[0]: row[1:]
        for row in conn.execute(
            sa.text(
                "SELECT code, title, checklist_label, source_url, description_md, "
                "lead_time_verified, lead_time_note, lead_time_days "
                "FROM permit_rules WHERE tenant_id IS NULL "
                "AND code IN ('PROTECTED_AREA_AUTH', 'CTR_COORDINATION')"
            )
        ).all()
    }
    if not rows:
        print("0163: no global rows yet (fresh database); the seed writes them.")
        return
    if set(rows) != {"PROTECTED_AREA_AUTH", "CTR_COORDINATION"}:
        raise RuntimeError(f"0163: only {sorted(rows)} found among the two global rules")
    title, label, source, description, verified, note, days = rows["PROTECTED_AREA_AUTH"]
    wanted = (PA_TITLE, PA_LABEL, PA_SOURCE, PA_DESCRIPTION, PA_NOTE)
    got = (title, label, source, description, note)
    if got != wanted or verified:
        raise RuntimeError(
            "0163: PROTECTED_AREA_AUTH did not take the new text "
            f"(title={title!r}, checklist_label={label!r}, verified={verified!r})"
        )
    if rows["CTR_COORDINATION"][3] != CTR_DESCRIPTION:
        raise RuntimeError("0163: CTR_COORDINATION did not take the 60 m / VLOS paragraph")
    print(
        "0163: PROTECTED_AREA_AUTH is now a consultation "
        f"(lead_time_days={days}, unverified) and CTR_COORDINATION states art. 42.2.a/42.3."
    )


def upgrade() -> None:
    conn = op.get_bind()
    _permit_rules_are_not_forced(conn)
    _rewrite(conn)
    _read_back(conn)


def downgrade() -> None:
    """A no-op, on purpose: see the docstring."""
