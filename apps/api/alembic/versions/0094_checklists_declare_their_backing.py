# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every operational checklist line declares WHAT BACKS IT, and the tenant can
switch off a house line one at a time.

Issue #229. Three things, and they are one decision seen from three sides.

## 1 · The backing class, as an explicit column

`checklist_items` gains `backing` (`OPERATIONAL` | `SOURCED`), `source_url` and
`reviewed_at`, and `checklist_templates.items` gains the same three keys per
element. The discipline is `permit_rules`': a line anchored on a published text
carries the text and the date it was read, and a line that is our operating
criterion says so. The failure this prevents is the one migration 0064 already
paid for — a claim with a source and a claim nobody had ever checked looking
identical on screen.

**`backing` is NULL for `origin = 'ENGINE'` rows on purpose, and that is not a
hole.** An engine row is derived from a permit rule, and that rule already carries
`source_url`, `reviewed_at` and `lead_time_verified` one table over: writing
`OPERATIONAL` on it would be claiming it is OUR criterion when it is a rule with a
source, and writing `SOURCED` would duplicate a provenance that already has one
authoritative home. So the column speaks only where it is the only thing that can.

## 2 · The three house checklists are REPLACED by the owner's

Migration 0011 shipped three templates whose content we wrote ourselves. The
owner's own preflight / postflight / day-before lists arrived with issue #229 and
they are what ships now, seeded here so every environment has them the moment it
is migrated. Two lines were widened out of one manufacturer's vocabulary («modo
N» → «el modo de vuelo normal del fabricante», «Airdata» → «analizar el LOG»);
the reasoning is in `aerset_domain/checklists.py` and nothing else was edited.

**Checklists ALREADY instantiated into a shoot are not touched**, and that is the
rule this feature was built on, not an omission: instantiating copies, it does not
link, precisely so that editing a template cannot rewrite a list somebody already
ran in the field.

## 3 · A tenant can disable a house line, item by item

`tenant_checklist_item_overrides` is `tenant_rule_overrides` for checklist items:
keyed on the item's stable `key`, never on a row id, exactly like the rule toggle
is keyed on `permit_rules.code`. That is what lets a house line be re-worded
without silently re-enabling itself for everybody who had switched it off.

## RLS, and which trap applies where

- `checklist_templates` is `ENABLE` and deliberately NOT `FORCE` (0011, the
  `permit_rules` shape, and for the same reason: the owner role maintains the
  global rows). So the owner is NOT bound by its policies and the rewrite in this
  migration reaches the rows. Written down because this repository's default
  assumption now has to be the opposite.
- `checklist_items` IS `FORCE`d, so the backfill of `backing` on existing
  OPERATIONAL rows is the trap this file has documented nine times: as an ordinary
  owner the `UPDATE` matches nothing, raises nothing and the deploy goes green.
  `FORCE` is lifted for the repair, as in 0076, 0086, 0088 and 0090, inside
  Alembic's own transaction and under the `ACCESS EXCLUSIVE` that `ALTER TABLE`
  takes.
- **The belt is the VALIDATED `CHECK`, not the count.** `VALIDATE CONSTRAINT` is
  DDL, so it does not go through RLS and it sees the rows a `SELECT` could have
  hidden: a repair that repaired nothing cannot finish this migration. The three
  numbers are printed where it runs, and it does NOT fail on a zero — it fails on
  a remainder. Measured locally 2026-08-20 before writing a line: 26 ENGINE rows,
  **0 OPERATIONAL rows**, 3 global templates, 0 tenant templates. stg and pro
  cannot be read from here and are not guessed; their numbers appear in the Job's
  log.

`NOT_VALIDATED_WITH_REASON` (issue #174) stays EMPTY: both constraints are added
and validated here.

## `backing IS NOT NULL` is not belt and braces, it is the constraint

Caught by a probe that refused to go red. `origin <> 'ENGINE' AND backing IN
('OPERATIONAL','SOURCED')` with a NULL `backing` evaluates to UNKNOWN, not FALSE,
and a `CHECK` only rejects FALSE — so an operational row with no backing went in
happily and the column would have quietly gone back to meaning nothing. The
explicit `IS NOT NULL` is what makes the disjunct FALSE. Same three-valued trap as
the jsonpath below, in plain SQL.

## The JSONB constraint is a jsonpath and NOT a subquery

A `CHECK` may not contain a subquery, so "no element of this array is a sourced
item without its source" is written with `@?` (`jsonb_path_exists`, immutable).
The three predicates are negative on purpose — they match the BAD element — and
each was run against this database before being written, including the cases that
three-valued logic gets wrong: an absent `backing` and an absent `source_url` are
caught by `!exists(@.x ? (...))` and would NOT be caught by `@.x != 'y'`.

Revision ID: 0094
Revises: 0092
Create Date: 2026-08-20

Chained to 0093 at wave-40 consolidation (both waves landed together). Migration 0093
belongs to another agent flying in the same wave; whoever consolidates chains this
one after it. Running `downgrade`/`upgrade` from here only moves this revision.
"""

import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0094"
down_revision = "0093"
branch_labels = None
depends_on = None


# ---------------------------------------------------------------------------
# The house catalogue.
#
# A migration may not import from the domain (the rule this repository already
# applies in 0084), so this is a SECOND copy of
# `aerset_domain/checklists.py::HOUSE_TEMPLATES` — and
# `packages/shared-domain/tests/test_house_checklists.py` reads THIS module with
# `ast` and crosses the two in both directions, so the copies cannot drift.
# ---------------------------------------------------------------------------

_PRESHOOT = [
    (
        "Preparación de la jornada",
        [
            (
                "preshoot.aircraft",
                "Revisar el dron, encenderlo y configurar los parámetros de vuelo: "
                "FPS, formato, calidad y sensores",
            ),
            ("preshoot.batteries", "Revisar y cargar por completo las baterías y el mando"),
            ("preshoot.cards", "Tarjetas formateadas, insertadas y con repuestos encima"),
            (
                "preshoot.accessories",
                "Comprobar los accesorios: hélices, cables, filtros, landing pad y cargadores",
            ),
            (
                "preshoot.device",
                "Preparar el dispositivo con las apps necesarias, cargado al 100%, "
                "y llevar uno de emergencia si es posible",
            ),
            (
                "preshoot.copies",
                "Si el rodaje es largo, llevar portátil y almacenamiento externo "
                "para copiar el material",
            ),
            (
                "preshoot.paperwork",
                "Llevar la documentación: permisos, titulación, seguro y manual de operaciones",
            ),
            ("preshoot.spare", "Tener un dron de reserva con las baterías cargadas"),
        ],
    )
]

_PREFLIGHT = [
    (
        "Meteorología",
        [
            (
                "preflight.weather.on-site",
                "Comprobar que la meteorología in situ es la adecuada para el vuelo: "
                "vientos, posibles tormentas y visibilidad",
            )
        ],
    ),
    (
        "Preparativos",
        [
            ("preflight.setup.pad", "Preparar el landing pad o la zona de despegue"),
            ("preflight.setup.gimbal", "Quitar el protector del gimbal y desplegar el dron"),
            ("preflight.setup.props", "Revisar el estado y la colocación de las hélices"),
            ("preflight.setup.airframe", "Revisar el estado general del dron"),
            (
                "preflight.setup.controller",
                "Preparar el mando: colocar joysticks, antenas y el dispositivo de monitorización",
            ),
            ("preflight.setup.controller-on", "Encender el mando"),
            ("preflight.setup.aircraft-on", "Encender el dron"),
        ],
    ),
    (
        "Revisiones de seguridad",
        [
            ("preflight.safety.alerts", "Leer los avisos o alertas de la app y darles solución"),
            (
                "preflight.safety.battery",
                "Comprobar la carga de la batería del dron y la del mando",
            ),
            (
                "preflight.safety.satellites",
                "Comprobar la señal de satélites: 8 como mínimo, 14 o más es lo deseable",
            ),
            ("preflight.safety.link", "Comprobar la calidad de la señal de transmisión"),
            ("preflight.safety.limits", "Configurar las distancias y alturas máximas de vuelo"),
            ("preflight.safety.rth", "Configurar la acción y la altura de RTH según el entorno"),
            (
                "preflight.safety.flight-mode",
                "Comprobar que el mando está en el modo de vuelo normal del fabricante",
            ),
            (
                "preflight.safety.sensors",
                "Comprobar que los sensores de obstáculos están activados, si los tiene",
            ),
        ],
    ),
    (
        "Revisiones de filmación",
        [
            (
                "preflight.camera.gimbal",
                "Comprobar que el gimbal está libre y funciona correctamente",
            ),
            (
                "preflight.camera.recording",
                "Comprobar el modo de grabación deseado: resolución, FPS y modos",
            ),
            ("preflight.camera.storage", "Comprobar que queda espacio de almacenamiento"),
        ],
    ),
    (
        "Entorno",
        [
            (
                "preflight.around.ground",
                "Asegurarse de que los alrededores de la zona de despegue y aterrizaje "
                "están libres de personas y animales",
            ),
            ("preflight.around.air", "Observar posibles aves u otros peligros en el aire"),
            (
                "preflight.around.hazards",
                "Buscar y localizar los peligros en tierra: cables, torres eléctricas, "
                "obstáculos y ramas",
            ),
        ],
    ),
]

_POSTFLIGHT = [
    (
        "En campo",
        [
            (
                "postflight.field.power-down",
                "Apagar el dron y después el mando; retirar la batería y dejarla enfriar "
                "antes de cargarla",
            ),
            (
                "postflight.field.inspection",
                "Inspección general del dron: limpieza y firmeza, con atención a hélices, "
                "gimbal y cámara",
            ),
            (
                "postflight.field.motors",
                "Comprobar la temperatura de los motores y girarlos; limpiar con soplador si rozan",
            ),
            (
                "postflight.field.stow",
                "Colocar seguros y protector del gimbal y guardar todo el equipo",
            ),
        ],
    ),
    (
        "A la vuelta a casa",
        [
            ("postflight.home.batteries", "Almacenar las baterías a media carga y en lugar fresco"),
            ("postflight.home.card", "Retirar la tarjeta de memoria, hacer copia y formatear"),
            ("postflight.home.log", "Si hubo anomalías, extraer el LOG del vuelo y analizarlo"),
            (
                "postflight.home.logbook",
                "Si es una operación profesional, registrar los datos en el libro de vuelo",
            ),
        ],
    ),
]

HOUSE_TEMPLATES = [
    (
        "PRESHOOT",
        "El día antes",
        "Lo que se prepara en casa, la víspera del rodaje.",
        10,
        _PRESHOOT,
    ),
    (
        "PREFLIGHT",
        "Antes de despegar",
        "El repaso en la localización, con el dron delante.",
        20,
        _PREFLIGHT,
    ),
    (
        "POSTFLIGHT",
        "Después de volar",
        "El cierre del vuelo: en campo y a la vuelta a casa.",
        30,
        _POSTFLIGHT,
    ),
]


def _items(blocks) -> list[dict]:
    """Flatten the blocks into template items. Every one of them is
    `OPERATIONAL`: these are the owner's operating criteria, and not one of them
    is presented as a legal requirement."""
    out: list[dict] = []
    for section, lines in blocks:
        for key, label in lines:
            out.append(
                {
                    "key": key,
                    "section": section,
                    "label": label,
                    "sort": len(out),
                    "backing": "OPERATIONAL",
                }
            )
    return out


# The three jsonpath predicates. Each matches a BAD element, so the constraint is
# `NOT (items @? ...)`. Run against PostgreSQL 18 before being written here,
# including the absent-key cases that a plain `!=` gets wrong.
_NO_KEY = '$[*] ? (!exists(@.key ? (@.type() == "string")))'
_BAD_BACKING = '$[*] ? (!exists(@.backing ? (@ == "OPERATIONAL" || @ == "SOURCED")))'
_SOURCED_WITHOUT_ITS_SOURCE = (
    '$[*] ? (exists(@.backing ? (@ == "SOURCED")) && ('
    '!exists(@.source_url ? (@.type() == "string")) || '
    '!exists(@.reviewed_at ? (@.type() == "string"))))'
)


def upgrade() -> None:
    conn = op.get_bind()

    # ── checklist_items: the three columns plus the key of the line it copied ──
    op.add_column("checklist_items", sa.Column("backing", sa.String(20)))
    op.add_column("checklist_items", sa.Column("source_url", sa.Text()))
    op.add_column("checklist_items", sa.Column("reviewed_at", sa.Date()))
    # NULL for a line typed by hand into this shoot. It is the template item's
    # stable key, which is also how the shoot screen knows which of the three
    # moments a line came from without storing the kind on the row.
    op.add_column("checklist_items", sa.Column("item_key", sa.String(80)))

    # The FORCE trap. `checklist_items` is FORCEd, so as an ordinary owner —
    # which is what production is — the repair below matches zero rows, raises
    # nothing and the deploy goes green. Lifted for the repair and restored.
    forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'checklist_items'")
    ).scalar()
    if forced:
        op.execute("ALTER TABLE checklist_items NO FORCE ROW LEVEL SECURITY")
    try:
        total = conn.execute(sa.text("SELECT count(*) FROM checklist_items")).scalar()
        operational = conn.execute(
            sa.text("SELECT count(*) FROM checklist_items WHERE origin <> 'ENGINE'")
        ).scalar()
        repaired = conn.execute(
            sa.text(
                "UPDATE checklist_items SET backing = 'OPERATIONAL' "
                "WHERE origin <> 'ENGINE' AND backing IS NULL"
            )
        ).rowcount
        print(
            f"[0094] checklist_items: {total} filas, {operational} operativas, "
            f"{repaired} clasificadas como OPERATIONAL"
        )
    finally:
        if forced:
            op.execute("ALTER TABLE checklist_items FORCE ROW LEVEL SECURITY")

    # The belt: DDL, so it does not go through RLS. A repair that repaired
    # nothing cannot finish this migration.
    op.execute(
        """
        ALTER TABLE checklist_items
        ADD CONSTRAINT ck_checklist_items_backing CHECK (
            (origin = 'ENGINE' AND backing IS NULL)
            OR (
                origin <> 'ENGINE'
                AND backing IS NOT NULL
                AND backing IN ('OPERATIONAL', 'SOURCED')
            )
        ) NOT VALID
        """
    )
    op.execute(
        """
        ALTER TABLE checklist_items
        ADD CONSTRAINT ck_checklist_items_sourced_is_backed CHECK (
            backing IS DISTINCT FROM 'SOURCED'
            OR (source_url IS NOT NULL AND reviewed_at IS NOT NULL)
        ) NOT VALID
        """
    )
    op.execute("ALTER TABLE checklist_items VALIDATE CONSTRAINT ck_checklist_items_backing")
    op.execute(
        "ALTER TABLE checklist_items VALIDATE CONSTRAINT ck_checklist_items_sourced_is_backed"
    )

    # ── checklist_templates: the tenants' own items get a key and a backing ───
    # No FORCE here (see this module's header), so the owner reaches these rows.
    own = conn.execute(
        sa.text("SELECT count(*) FROM checklist_templates WHERE tenant_id IS NOT NULL")
    ).scalar()
    conn.execute(
        sa.text(
            """
            UPDATE checklist_templates SET items = (
                SELECT coalesce(
                    jsonb_agg(
                        e || jsonb_build_object(
                            'key', coalesce(e ->> 'key', 'own.' || (ord - 1)::text),
                            'backing', 'OPERATIONAL'
                        )
                        ORDER BY ord
                    ),
                    '[]'::jsonb
                )
                FROM jsonb_array_elements(items) WITH ORDINALITY AS t(e, ord)
            )
            WHERE tenant_id IS NOT NULL
            """
        )
    )
    print(f"[0094] checklist_templates: {own} plantillas de tenant clasificadas")

    # ── The house catalogue, rewritten from the owner's own checklists ────────
    for kind, title, description, sort, blocks in HOUSE_TEMPLATES:
        conn.execute(
            sa.text(
                """
                INSERT INTO checklist_templates
                    (tenant_id, kind, title, description, items, sort)
                VALUES (NULL, :kind, :title, :description, CAST(:items AS jsonb), :sort)
                ON CONFLICT (kind) WHERE tenant_id IS NULL
                DO UPDATE SET
                    title = EXCLUDED.title,
                    description = EXCLUDED.description,
                    items = EXCLUDED.items,
                    sort = EXCLUDED.sort,
                    updated_at = now()
                """
            ).bindparams(
                kind=kind,
                title=title,
                description=description,
                items=json.dumps(_items(blocks), ensure_ascii=False),
                sort=sort,
            )
        )

    # Only now can the constraint hold: every row above was just given its keys.
    op.execute(
        f"""
        ALTER TABLE checklist_templates
        ADD CONSTRAINT ck_checklist_template_items_backed CHECK (
            NOT (items @? '{_NO_KEY}')
            AND NOT (items @? '{_BAD_BACKING}')
            AND NOT (items @? '{_SOURCED_WITHOUT_ITS_SOURCE}')
        )
        """
    )

    # ── The per-item switch: tenant_rule_overrides, for checklist lines ───────
    op.create_table(
        "tenant_checklist_item_overrides",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # The item's stable key, never a row id — the same choice as
        # `permit_rules.code`, and what lets a house line be re-worded without
        # silently switching itself back on for everybody who turned it off.
        sa.Column("item_key", sa.String(80), nullable=False),
        sa.Column("disabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "item_key", name="uq_checklist_item_overrides"),
    )
    op.create_index(
        "idx_checklist_item_overrides_tenant", "tenant_checklist_item_overrides", ["tenant_id"]
    )
    # Pure tenant data — no global rows, no owner-side reader — so FORCE, exactly
    # like `tenant_rule_overrides`.
    op.execute("ALTER TABLE tenant_checklist_item_overrides ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenant_checklist_item_overrides FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON tenant_checklist_item_overrides FOR ALL
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE
                    ON tenant_checklist_item_overrides TO aerset_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON tenant_checklist_item_overrides")
    op.drop_index(
        "idx_checklist_item_overrides_tenant", table_name="tenant_checklist_item_overrides"
    )
    op.drop_table("tenant_checklist_item_overrides")
    op.execute(
        "ALTER TABLE checklist_templates DROP CONSTRAINT IF EXISTS "
        "ck_checklist_template_items_backed"
    )
    op.execute(
        "ALTER TABLE checklist_items DROP CONSTRAINT IF EXISTS ck_checklist_items_sourced_is_backed"
    )
    op.execute("ALTER TABLE checklist_items DROP CONSTRAINT IF EXISTS ck_checklist_items_backing")
    op.drop_column("checklist_items", "item_key")
    op.drop_column("checklist_items", "reviewed_at")
    op.drop_column("checklist_items", "source_url")
    op.drop_column("checklist_items", "backing")
    # The house catalogue's CONTENT is not rolled back to 0011's invented one:
    # that text was never anybody's checklist, and restoring it would put words
    # into the templates a tenant may have copied from. The keys go with the
    # columns; the lines stay.
