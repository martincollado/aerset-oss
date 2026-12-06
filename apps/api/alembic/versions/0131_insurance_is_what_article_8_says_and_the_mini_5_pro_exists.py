# SPDX-License-Identifier: AGPL-3.0-or-later
"""INSURANCE_RC says what RD 517/2024 art. 8 says, and the DJI Mini 5 Pro joins the catalogue.

## The two facts, measured on 2026-09-17 from the owner's own screenshot

The assistant told a pilot that a **DJI Mini 5 Pro** flying over the Casino de
Santander needed a civil-liability policy and a direct remote identification.
Neither is what the regulation says, and the second was not even what the engine
decided: it was what the engine decides when it does NOT know the aircraft.

1. **`INSURANCE_RC` had `conditions: {}` and «obligatorio para operación
   comercial» in its text since the catalogue was seeded.** It fired on every
   flight of every aircraft. Article 8 of RD 517/2024 («Obligaciones de seguro
   mínimo») does not say that — it names A2, the specific and the certified
   categories, and any aircraft of 20 kg or more, and then EXEMPTS «el resto de
   las operaciones con UAS con una MTOM inferior a 20 kilogramos». The quote is
   in the rule's own description below, read off the consolidated text.

2. **The Mini 5 Pro was not in `equipment_models`**, so the tool passed no
   weight and no class, `min_weight_g` failed closed — correctly — and the two
   urban rules that key on 250 g (`DRI_REMOTE_ID`, `SPECIFIC_CATEGORY_DECL`) fired
   for a 249,9 g C0 without the answer saying that they fired on an assumption.

The first is a catalogue row and rows are not code: `seed.py` only writes what
the seed writes, so stg and pro need this migration. The second is a catalogue
row too. Both are written here, and `seed.py` carries the same rule so a laptop
and a cluster agree (`test_verified_lead_times.py` crosses the two copies).

## What the rule becomes, and the engine key it rests on

`conditions: {"subcategory": ["A2", "SPECIFIC", "CERTIFIED"]}`. `subcategory` is
the engine's new key (wave 92): the subcategories the OPERATION may fall under,
derived by the caller from weight, class marking and environment
(`open_category.operation_subcategories`), matched on intersection, and `None`
— unknown aircraft — applies the rule. So the rule still fires for an unknown
aircraft, exactly as before; what changes is that a KNOWN 249 g C0 in A1 no
longer gets a policy it does not owe.

**The rollout window is survivable by construction.** This Job is ArgoCD's
PreSync hook: for the minute between this row and the pods rolling, a pod on the
previous image reads a key it does not know. Until wave 92 `rule_applies` RAISED
on that, i.e. a 500 on every shoot and every public requirements call for that
minute; since wave 92 it applies the rule and logs `permit_rule_unknown_condition_key`
at ERROR. That change ships in the SAME image as this migration, which is why
the order (migrate, then roll) is safe in both directions: the old image fires
the rule for everybody (what it did yesterday) and the new image reads the key.

## The catalogue row, and its one rounding

DJI's spec sheet for the Mini 5 Pro (read on 2026-09-17; `dji.com` serves the
Spanish sheet to a request from Spain, the geography trap #134 documents)
publishes **«Peso de despegue 249.9 g»** and **«Clase C0/C1 (UE)»** with the
sentence that decides it: «El dron del pack Vuela Más cuenta con certificación C0,
mientras que el dron del pack Vuela Más Plus cuenta con certificación C1. Ten en
cuenta que, si el dron con certificación C0 está equipado con la batería de vuelo
inteligente Plus, supera el límite de MTOM C0». Also 36 min of flight (standard
battery), 12 m/s of wind, 18 m/s in S mode with the standard battery, -10 °C to
40 °C.

`weight_g` is an INTEGER column. 249,9 rounds to 250, and 250 is the threshold
`min_weight_g` fails on and the ceiling the C0 certification on that same page
denies. Rounding UP would make the catalogue contradict its own source on the one
figure the engine reads. So the row carries **249**, floored, which is also what
the Mini 3 Pro and Mini 4 Pro rows already carry for their «< 249 g» sheets. The
row is the STANDARD battery configuration (C0); the Plus battery is a C1 and over
250 g, and the notes say so, because a pilot who fitted the Plus battery is
flying a different regime than the row describes.

## The belts

Both writes are read back: the rule's conditions from the catalog after the
`UPDATE` (a `FORCE`d table would answer zero rows and no error — `permit_rules`
is `ENABLE`d only, and this asserts it), and the catalogue row after the
`INSERT … ON CONFLICT DO NOTHING`, so a row that already existed with another
weight is a loud stop and not a silent skip. Down/up cycled twice with a single
head.

Revision ID: 0131
Revises: 0130
"""

import json
from collections.abc import Sequence
from datetime import date

import sqlalchemy as sa
from alembic import op

revision = "0131"
down_revision = "0130"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The consolidated RD 517/2024 on the BOE — the same address 0064 gave the three
#: lead times it verified there.
BOE_RD_517 = "https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377"

REVIEWED_AT = date(2026, 9, 17)

#: The rule, field for field what `seed.py::GLOBAL_RULES` carries. A migration
#: cannot import the seed (the seed imports the ORM, and a migration that imported
#: models would freeze on whatever the models say the day it runs), so this is a
#: copy — and `apps/api/tests/test_verified_lead_times.py` compares the two.
INSURANCE_RC: dict = {
    "title": "Seguro de responsabilidad civil (A2, específica o certificada)",
    "authority": "AESA",
    "description_md": (
        "El artículo 8 del RD 517/2024 («Obligaciones de seguro mínimo») exige "
        "seguro de responsabilidad civil en tres casos, y solo en tres:\n\n"
        "> 2. Para la ejecución de operaciones de UAS con aeronaves no tripuladas "
        "con una MTOM inferior a 20 kilogramos: a) En la categoría «abierta», "
        "dentro de subcategoría A2; b) En la categoría «específica», en cualquier "
        "modalidad; o c) En la categoría «certificada»; los operadores de UAS "
        "deberán disponer de una póliza de seguro o de cualquier otra garantía "
        "financiera […]. El resto de las operaciones con UAS con una MTOM inferior "
        "a 20 kilogramos, quedan excepcionadas del cumplimiento de las obligaciones "
        "de aseguramiento previstas en la Ley 48/1960, de 21 de julio.\n\n"
        "Y en el apartado 1, para las aeronaves de **20 kg o más**, el seguro del "
        "Reglamento (CE) n.º 785/2004.\n\n"
        "Por eso esta regla NO aplica a una aeronave de menos de 250 g ni a una C1 "
        "que vuele en A1: el artículo las exceptúa expresamente. Aplica cuando la "
        "operación cae en **A2** (una C2 cerca de personas), en **categoría "
        "específica** (una aeronave sin marcado o C3/C4 en entorno urbano, o "
        "cualquier vuelo con declaración operacional o autorización) o en la "
        "**certificada**. Si no consta el peso ni la clase de la aeronave, el motor "
        "la exige por precaución y lo dice. Comprueba cobertura, importe asegurado "
        "(RD 37/2001) y vigencia. **Esto no es asesoramiento legal.**"
    ),
    "conditions": {"subcategory": ["A2", "SPECIFIC", "CERTIFIED"]},
    "source_url": BOE_RD_517,
    "lead_time_verified": True,
    "lead_time_note": (
        "Verificado el 17/09/2026 contra el artículo 8 del RD 517/2024: la "
        "obligación es DISPONER de la póliza o garantía; no hay trámite que "
        "presentar ante nadie, así que no hay plazo de preaviso. Lo que sí "
        "fija el artículo es a QUIÉN alcanza: A2, específica, certificada y "
        "toda aeronave de 20 kg o más."
    ),
}

#: The catalogue row. Every figure is on the page its `source_url` names, and the
#: weight is FLOORED for the reason the header gives.
MINI_5_PRO: dict = {
    "brand": "DJI",
    "model": "Mini 5 Pro",
    "category": "DRONE_STAB",
    "weight_g": 249,
    "eas_class": "C0",
    "has_camera": True,
    "max_wind_ms": 12.0,
    "flight_time_min": 36,
    "max_speed_ms": 18,
    "temp_min_c": -10,
    "temp_max_c": 40,
    "notes": (
        "DJI publica «Peso de despegue 249.9 g» (± 4 g) y «Clase C0/C1 (UE)»: el "
        "dron del pack Vuela Más es C0 y el del Vuela Más Plus es C1. Esta fila es "
        "la configuración con batería estándar, C0. Con la batería de vuelo "
        "inteligente Plus «supera el límite de MTOM C0 y ya no puede operarse como "
        "un UAS C0 dentro de la UE», según la misma ficha. El peso se guarda "
        "redondeado hacia abajo porque la columna es entera y 250 cruzaría el "
        "umbral que la propia certificación C0 de la ficha niega. 36 min con la "
        "batería estándar (52 con la Plus); 18 m/s en modo S con la estándar."
    ),
    "source_url": "https://www.dji.com/global/mini-5-pro/specs",
    # After the Mini 4 Pro (16) and before the Air 2S (20).
    "sort": 17,
}


def _permit_rules_are_not_forced(conn) -> None:
    """`permit_rules` is `ENABLE`d and deliberately not `FORCE`d (the owner
    maintains the global rows). If somebody ever forces it, the `UPDATE` below
    matches zero rows with no error — so this asserts it before writing."""
    forced = conn.execute(
        sa.text(
            "SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.permit_rules'::regclass"
        )
    ).scalar_one()
    if forced:
        raise RuntimeError(
            "0131: permit_rules is FORCE ROW LEVEL SECURITY now; this migration's UPDATE "
            "would silently match nothing. Turn the platform switch on first."
        )


def _rewrite_the_insurance_rule(conn) -> None:
    updated = conn.execute(
        sa.text(
            """
            UPDATE permit_rules
               SET title              = :title,
                   authority          = :authority,
                   description_md     = :description_md,
                   conditions         = CAST(:conditions AS jsonb),
                   source_url         = :source_url,
                   lead_time_verified = :lead_time_verified,
                   lead_time_note     = :lead_time_note,
                   reviewed_at        = :reviewed_at
             WHERE tenant_id IS NULL
               AND code = 'INSURANCE_RC'
            """
        ),
        {
            **{k: v for k, v in INSURANCE_RC.items() if k != "conditions"},
            "conditions": json.dumps(INSURANCE_RC["conditions"]),
            "reviewed_at": REVIEWED_AT,
        },
    ).rowcount
    # Read BACK, never trust the rowcount alone: a fresh database (CI, a new
    # environment) has no row yet — the seed writes it — and that is not an
    # error; a row that is there and did not take the conditions IS.
    row = conn.execute(
        sa.text(
            "SELECT conditions::text, lead_time_verified FROM permit_rules "
            "WHERE tenant_id IS NULL AND code = 'INSURANCE_RC'"
        )
    ).first()
    if row is None:
        print("0131: no global INSURANCE_RC row yet (fresh database) — the seed writes it.")
        return
    conditions, verified = row
    if "subcategory" not in conditions or not verified:
        raise RuntimeError(f"0131: INSURANCE_RC did not take the new conditions: {conditions!r}")
    print(f"0131: INSURANCE_RC rewritten ({updated} row): conditions={conditions}")


def _add_the_mini_5_pro(conn) -> None:
    conn.execute(
        sa.text(
            """
            INSERT INTO equipment_models
                (brand, model, category, weight_g, eas_class, has_camera,
                 max_wind_ms, flight_time_min, max_speed_ms, temp_min_c, temp_max_c,
                 notes, source_url, reviewed_at, sort)
            VALUES
                (:brand, :model, :category, :weight_g, :eas_class, :has_camera,
                 :max_wind_ms, :flight_time_min, :max_speed_ms, :temp_min_c, :temp_max_c,
                 :notes, :source_url, :reviewed_at, :sort)
            ON CONFLICT (brand, model) DO NOTHING
            """
        ),
        {**MINI_5_PRO, "reviewed_at": REVIEWED_AT},
    )
    weight, eas_class = conn.execute(
        sa.text("SELECT weight_g, eas_class FROM equipment_models WHERE brand = :b AND model = :m"),
        {"b": MINI_5_PRO["brand"], "m": MINI_5_PRO["model"]},
    ).one()
    if weight != MINI_5_PRO["weight_g"] or (eas_class or "").upper() != "C0":
        # A row that was already there with other numbers: somebody typed it by
        # hand from the panel. Stop and say so instead of leaving two truths.
        raise RuntimeError(
            f"0131: the DJI Mini 5 Pro row exists with weight_g={weight} eas_class={eas_class!r}, "
            "not the 249 g C0 DJI publishes. Reconcile it by hand."
        )
    print(f"0131: DJI Mini 5 Pro in the catalogue: {weight} g, {eas_class}.")


def upgrade() -> None:
    conn = op.get_bind()
    _permit_rules_are_not_forced(conn)
    _rewrite_the_insurance_rule(conn)
    _add_the_mini_5_pro(conn)


def downgrade() -> None:
    """The row goes; the rule does NOT go back to firing on everybody.

    Restoring `conditions: {}` would put back a claim the BOE contradicts, on
    purpose; and a downgrade of the code that reads `subcategory` fails CLOSED
    on the key anyway (wave 92's `rule_applies`), so the rule keeps firing
    everywhere on an older image exactly as it did before this migration. The
    catalogue row is removed: `equipment.catalog_model_id` is `ON DELETE SET
    NULL`, so an inventory unit keeps its weight and drops to `USER`.
    """
    conn = op.get_bind()
    conn.execute(
        sa.text("DELETE FROM equipment_models WHERE brand = :b AND model = :m"),
        {"b": MINI_5_PRO["brand"], "m": MINI_5_PRO["model"]},
    )
