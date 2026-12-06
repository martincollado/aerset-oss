# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operational field checklists: preflight, postflight and preshoot.

Two kinds of checklist now coexist, and keeping them apart is the whole point of
this migration:

- The REGULATORY one is derived. `evaluate_shoot` deletes and rebuilds every row
  it owns on each evaluation, because which paperwork a flight needs changes
  with the flight.
- The OPERATIONAL one is the list the pilot actually runs in the field. It is
  instantiated from a template and personalised, and an evaluation must never
  touch it.

`checklist_items.origin` is the discriminator that makes that safe. It defaults
to ENGINE, with a server_default, so every pre-existing row is correct without a
backfill, and `evaluate_shoot` now scopes its delete to `origin = 'ENGINE'`.
Without it, re-evaluating a shoot silently destroys the pilot's work.

`checklist_items.section` also widens from 20 to 60 characters: engine rows carry
a ChecklistSection code, operational rows carry the template's own block name
("Revisiones de seguridad"), which does not fit in 20.

`checklist_templates` follows the `permit_rules` shape rather than the plain
tenant-table shape, because it has the same global-vs-tenant semantics:
`tenant_id IS NULL` is a platform template that every tenant reads and only the
owner role maintains, and a tenant row is that tenant's own. So RLS is ENABLEd
but deliberately NOT FORCEd (the owner maintains the global rows), with a read
policy for global + own and a write policy for own only — the same pair
`permit_rules` gets in 0001. A tenant can neither write nor delete a global
template.

Revision ID: 0011
Revises: 0010
Create Date: 2026-07-24
"""

import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _items(blocks: list[tuple[str, list[str]]]) -> list[dict]:
    """Flatten (section, labels) blocks into ordered template items."""
    out: list[dict] = []
    for section, labels in blocks:
        for label in labels:
            out.append({"section": section, "label": label, "sort": len(out)})
    return out


# The three templates Aerset ships, as global rows (tenant_id IS NULL). They
# are operational good practice and a starting point to personalise — not
# regulation, and not legal advice.
PREFLIGHT = _items(
    [
        (
            "Meteorología",
            [
                "Viento en superficie y en altura dentro del límite del fabricante",
                "Rachas previstas por debajo del límite de la aeronave",
                "Sin lluvia, nieve ni niebla en la ventana de vuelo",
                "Temperatura dentro del rango de trabajo de las baterías",
                "Índice Kp y actividad solar revisados (afectan al GPS)",
                "Hora de puesta de sol y luz disponible comprobadas",
            ],
        ),
        (
            "Preparativos",
            [
                "Baterías de aeronave, mando y gafas completas",
                "Tarjetas de memoria formateadas y con espacio libre",
                "Firmware de aeronave, mando y baterías al día",
                "Hélices revisadas y juego de repuesto en la mochila",
                "Filtros ND elegidos según la luz prevista",
                "Documentación a mano: registro de operador, seguro y autorizaciones",
            ],
        ),
        (
            "Revisiones de seguridad",
            [
                "Fuselaje, brazos y tren de aterrizaje sin daños",
                "Motores libres y sin ruido anómalo al girarlos a mano",
                "Brújula e IMU calibradas si se ha cambiado de zona",
                "Punto de despegue despejado, estable y con RTH configurado",
                "Altura y distancia máximas configuradas en el mando",
                "Enlace de vídeo y telemetría estables antes de despegar",
            ],
        ),
        (
            "Revisiones de filmación",
            [
                "Resolución, fps y perfil de color fijados",
                "Balance de blancos y exposición bloqueados",
                "Horizonte del gimbal calibrado",
                "Plan de planos y trayectorias repasado",
            ],
        ),
        (
            "Entorno",
            [
                "Espacio aéreo consultado el mismo día del vuelo",
                "Personas ajenas, animales y obstáculos localizados",
                "Zona de aterrizaje alternativa definida",
                "Observador informado del plan y de la señal de aborto",
            ],
        ),
    ]
)

POSTFLIGHT = _items(
    [
        (
            "Aeronave",
            [
                "Apagado en orden: primero la aeronave, después el mando",
                "Hélices desmontadas y revisadas en busca de golpes",
                "Fuselaje, sensores y lente limpios de polvo y salitre",
                "Baterías enfriadas antes de guardarlas",
                "Baterías en carga de almacenamiento si no vuelves a volar en días",
            ],
        ),
        (
            "Material",
            [
                "Tarjetas descargadas y con dos copias del metraje",
                "Metraje revisado antes de abandonar la localización",
                "Filtros y ópticas limpios y guardados",
            ],
        ),
        (
            "Registro",
            [
                "Vuelo anotado en el libro de vuelo (hora, duración y piloto)",
                "Incidencias anotadas para revisarlas antes del próximo vuelo",
                "Horas acumuladas contrastadas con el próximo mantenimiento",
            ],
        ),
    ]
)

PRESHOOT = _items(
    [
        (
            "Cliente",
            [
                "Briefing y referencias confirmados con el cliente",
                "Entregables y fechas acordados por escrito",
                "Usos de imagen y marca acordados",
            ],
        ),
        (
            "Localización",
            [
                "Visita previa o estudio de la localización hecho",
                "Accesos, aparcamiento y punto de despegue definidos",
                "Permiso del titular del terreno o del recinto gestionado",
                "Espacio aéreo y limitaciones de la zona revisados",
            ],
        ),
        (
            "Producción",
            [
                "Horario del día y ventana de luz planificados",
                "Contactos del equipo y del cliente compartidos",
                "Guion técnico o lista de planos preparada",
            ],
        ),
        (
            "Equipo",
            [
                "Inventario de material cargado y revisado",
                "Baterías suficientes para toda la jornada",
                "Segundo operador u observador confirmado si hace falta",
            ],
        ),
        (
            "Contingencias",
            [
                "Fecha alternativa acordada por meteorología",
                "Punto de reunión y hospital más cercano localizados",
                "Seguro y documentación del operador a mano",
            ],
        ),
    ]
)

DEFAULT_TEMPLATES = [
    (
        "PREFLIGHT",
        "Antes de despegar",
        "Repaso en la localización, justo antes del vuelo.",
        10,
        PREFLIGHT,
    ),
    (
        "POSTFLIGHT",
        "Después de volar",
        "Cierre del vuelo: aeronave, material y registro.",
        20,
        POSTFLIGHT,
    ),
    ("PRESHOOT", "Antes de un rodaje", "Preparación de la jornada, días antes.", 30, PRESHOOT),
]


def upgrade() -> None:
    # The discriminator. ENGINE by default, and with a server_default, so every
    # row already in the table is correctly claimed by the permit engine.
    op.add_column(
        "checklist_items",
        sa.Column("origin", sa.String(20), nullable=False, server_default=sa.text("'ENGINE'")),
    )
    op.alter_column("checklist_items", "section", type_=sa.String(60), existing_type=sa.String(20))
    # Reading one shoot's operational list is the query the field page makes.
    op.create_index("ix_checklist_items_origin", "checklist_items", ["shoot_id", "origin", "sort"])

    op.create_table(
        "checklist_templates",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # NULL = platform template, same convention as permit_rules.
        sa.Column("tenant_id", sa.Text(), sa.ForeignKey("organization.id", ondelete="CASCADE")),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("items", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("idx_checklist_templates_tenant", "checklist_templates", ["tenant_id"])
    # NULLs are distinct in a unique constraint, so this partial index is what
    # keeps the platform from shipping two templates of the same kind.
    op.execute(
        "CREATE UNIQUE INDEX uq_checklist_templates_global_kind "
        "ON checklist_templates (kind) WHERE tenant_id IS NULL"
    )

    # RLS, exactly as permit_rules: ENABLEd, deliberately NOT FORCEd, because the
    # owner role maintains the global rows. The app role sees global + its own,
    # and can only write its own.
    op.execute("ALTER TABLE checklist_templates ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY checklist_templates_read ON checklist_templates FOR SELECT
        USING (tenant_id IS NULL OR tenant_id = app_current_tenant())
        """
    )
    op.execute(
        """
        CREATE POLICY checklist_templates_write ON checklist_templates FOR ALL
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON checklist_templates TO aerset_app;
            END IF;
        END
        $$;
        """
    )

    # The platform catalog itself. Seeded here rather than in scripts/seed.py so
    # that every environment has the three templates the moment it is migrated.
    for kind, title, description, sort, items in DEFAULT_TEMPLATES:
        op.execute(
            sa.text(
                "INSERT INTO checklist_templates (tenant_id, kind, title, description, items, sort) "
                "VALUES (NULL, :kind, :title, :description, CAST(:items AS jsonb), :sort) "
                "ON CONFLICT DO NOTHING"
            ).bindparams(
                kind=kind,
                title=title,
                description=description,
                items=json.dumps(items, ensure_ascii=False),
                sort=sort,
            )
        )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS checklist_templates_write ON checklist_templates")
    op.execute("DROP POLICY IF EXISTS checklist_templates_read ON checklist_templates")
    op.execute("ALTER TABLE checklist_templates DISABLE ROW LEVEL SECURITY")
    op.drop_table("checklist_templates")
    op.drop_index("ix_checklist_items_origin", table_name="checklist_items")
    # Operational rows only exist because of this migration: dropping the column
    # would leave them indistinguishable from engine rows, so they go with it.
    op.execute("DELETE FROM checklist_items WHERE origin <> 'ENGINE'")
    op.alter_column("checklist_items", "section", type_=sa.String(20), existing_type=sa.String(60))
    op.drop_column("checklist_items", "origin")
