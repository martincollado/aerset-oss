# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qué se ha roto, quién lo arregló y qué se cambió (issue #113).

El libro de MANTENIMIENTO ya existe (0010): es el plan preventivo, lo que toca
hacer cada tantas horas o cada tantos meses. Lo que no existe es el registro de
lo que **se rompió de verdad**. Son dos cosas distintas y hasta hoy estaban
confundidas en la misma tabla: el mantenimiento se planifica; una reparación
ocurre, casi siempre en mal momento, y lo que importa de ella es otra cosa —qué
falló, qué pieza entró, quién la puso, cuánto costó y desde cuándo el aparato
volvió a poder volar. Ver ADR-034.

## La relación con los umbrales que YA existen, que es el fondo del asunto

`GET /equipment/{id}/hours` decide `service_due` leyendo la ÚLTIMA fila de
`maintenance_logs` (`next_due_date`, `next_due_minutes`) contra los minutos que
suma el libro de vuelo. Esa es la única fuente del umbral y **esta migración no
le añade una segunda**. Las tres salidas posibles se miraron:

  - **Que una reparación reinicie el contador.** Descartada, y no por prudencia:
    cambiar una hélice partida NO es la revisión de las 100 horas. Un contador
    que se reinicia con cualquier reparación silencia una revisión que sí toca, y
    el fallo es del lado que no se ve — el panel deja de pedir algo y nadie echa
    de menos un aviso que no llega.
  - **Que no tenga ninguna relación.** También descartada, porque el caso que sí
    existe se queda sin sitio: el taller que aprovecha la avería para hacer la
    revisión programada. Sin nada que lo recoja, el panel sigue pidiendo un
    mantenimiento que ya se hizo.
  - **Que la reparación pueda dar ORIGEN a una revisión, y que la revisión siga
    siendo quien mueve el umbral.** Elegida. `maintenance_logs.repair_id` dice de
    qué avería salió esa revisión. Quien mueve el umbral sigue siendo la fila de
    `maintenance_logs`, escrita por la misma ruta de siempre, así que no hay dos
    escritores del mismo número — que es la trampa que este repositorio lleva
    escrita desde `projects.client`.

Y lo que no hay que confundir: **las horas son de la AERONAVE, no de la pieza.**
Los vuelos cuelgan del dron, así que sustituir una batería no reinicia ningún
número acumulado — no hay ninguno que le pertenezca. El único número que una
reparación puede mover legítimamente es el umbral de la próxima revisión, y por
eso ese enlace es el único que existe.

## Sobre QUÉ aplica: cualquier equipo, no solo aeronaves

`repairs.equipment_id` apunta a `equipment` entera. Una batería hinchada, un
mando con un stick roto o unas gafas con la pantalla partida son exactamente lo
que hay que poder anotar, y las tres son `equipment` por derecho propio en este
producto (`EquipmentCategory.BATTERY`, `REMOTE`, `ACCESSORY`). Restringirlo a
`DRONE_*` habría dejado fuera el caso que la issue nombra primero.

## Quién la hizo: tres respuestas, y la de la persona ENLAZA en vez de copiar

`repaired_by` es un vocabulario cerrado de tres valores con su `CHECK`:

  - `OPERATOR` — el propio operador. Ni ficha ni taller.
  - `CREW` — una persona del reparto (`crew_members`, 0068), por clave foránea
    COMPUESTA. **No se copia el nombre a una columna de texto**, y esa es la
    decisión: `maintenance_logs.performed_by` ya es texto libre y con él «Juan»,
    «Juan G.» y «Juan García» son tres personas. Peor todavía, una copia del
    nombre SOBREVIVE al borrado de la ficha, y suprimir a alguien tiene que
    llevarse lo que dice quién es — no dejar su nombre escrito en otra tabla.
  - `WORKSHOP` — un taller externo, que no es una persona y por eso sí es texto.

`ON DELETE NO ACTION` desde `crew_members`, igual que `documents` y `shoot_crew`,
y con la misma consecuencia: borrar a alguien con reparaciones a su nombre se
rechaza contándolas, y forzarlo (`?unlink=true`) las DESATA —pone `repaired_by` a
`OPERATOR` y la referencia a NULL— en vez de borrar la reparación. La avería
ocurrió; lo que se suprime es de quién era el nombre.

## Lo que NO escribe: el peso y el marcado de clase

`affects_specs` es una CASILLA, no un dato. Una reparación que cambia el peso o
el marcado de clase cambia lo que el motor de permisos lee, y esas dos columnas
tienen un único escritor —`routes/equipment.py`, que además DERIVA `specs_source`
y no lo acepta nunca de un cuerpo—. Una reparación que las escribiera sería un
segundo camino hacia un veredicto legal, con la procedencia calculada por quien
no la calcula. Así que la reparación deja escrito que hubo cambio, la ficha del
equipo lo enseña, y corregir el número sigue siendo un acto en el formulario del
inventario, que es donde `specs_source` cae a `USER`.

## Fuera de servicio: `closed_on IS NULL`

No hay columna de estado. Una reparación está abierta mientras no tenga fecha de
cierre, y eso es lo que hace que un equipo avise antes de entrar en un rodaje.
**No se toca `equipment.status`**, que es la declaración del operador y se pone a
mano: derivarlo desde aquí crearía dos verdades sobre lo mismo y ninguna de las
dos ganaría siempre —un aparato puede estar en el taller por la revisión
programada, sin ninguna avería—. El aviso del rodaje mira las dos.

## Las piezas: una tabla, y el coste vive en UN sitio

`repair_parts` describe la pieza y, cuando esa pieza es a su vez inventario con
número de serie, la ENLAZA (`part_equipment_id`, compuesta, `NO ACTION`). Es el
cuarto punto del «hecho cuando» de la issue: una batería sustituida no se
describe en texto, se apunta.

**El coste está solo en `repairs`, no en las piezas.** Dos columnas de dinero
obligarían a contestar «¿el total incluye las piezas?» en cada pantalla y en cada
suma, y ese es exactamente el sitio donde dos verdades se separan. Lo que se
guarda es lo que costó la reparación.

## Permisos

Nada de `GRANT`. `infra/db/init/01-app-role.sql` los da con
`ALTER DEFAULT PRIVILEGES`, así que una tabla creada por Alembic los hereda. El
patrón por columna de `tenant_settings` es la excepción y no se imita.

Revision ID: 0072
Revises: 0071
Create Date: 2026-08-12
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0072"
# La 0071 la escribe OTRO agente de esta misma oleada y puede que todavía no
# exista en el árbol. La cadena se declara igual: `alembic upgrade head` falla con
# un «revision not found» ruidoso si falta, que es infinitamente mejor que dos
# cabezas paralelas descubiertas en producción. Misma decisión que tomó la 0068.
down_revision = "0071"
branch_labels = None
depends_on = None

#: Quién hizo la reparación, escrito aquí A MANO a propósito. Una migración es una
#: foto del esquema en una fecha: si leyera `aerset_domain.enums`, retirar un
#: valor mañana reescribiría lo que esta migración dijo ayer. Misma regla que la
#: 0066 con `DocumentKind` y la 0068 con `CrewRole`; `test_repairs_vocabulary.py`
#: cruza las tres copias (el enum, el `CHECK` y `forms.ts`).
QUIEN = ("OPERATOR", "CREW", "WORKSHOP")


def upgrade() -> None:
    # --- El destino de las claves compuestas que apuntan a un equipo ---------
    # `equipment` no lo tenía: es el destino, no un índice de consulta.
    op.create_unique_constraint("uq_equipment_id_tenant", "equipment", ["id", "tenant_id"])

    valores = ", ".join(f"'{v}'" for v in QUIEN)
    op.create_table(
        "repairs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("equipment_id", UUID(as_uuid=True), nullable=False),
        # Cuándo se detectó la avería y cuándo volvió a poder volar. `closed_on`
        # NULO es «abierta», que es el único estado que este registro necesita:
        # una columna de estado sería la misma información dos veces, y con dos
        # formas de quedarse a medias.
        sa.Column("reported_on", sa.Date(), nullable=False),
        sa.Column("closed_on", sa.Date()),
        # Qué falló. Obligatorio, porque es literalmente el motivo de la tabla:
        # una fila sin esto es una anotación de mantenimiento mal archivada.
        sa.Column("failure", sa.Text(), nullable=False),
        sa.Column("work_done", sa.Text()),
        sa.Column("repaired_by", sa.String(20), nullable=False),
        sa.Column("crew_member_id", UUID(as_uuid=True)),
        sa.Column("workshop", sa.String(200)),
        # En CÉNTIMOS de euro, enteros. Aquí no vale el nanoeuro de `costs.py`:
        # eso mide lo que nos cuesta a nosotros una llamada a un modelo, que en
        # céntimos es cero. Esto es una factura de taller que alguien escribe.
        sa.Column("cost_cents", sa.Integer()),
        # La referencia del parte o de la factura del taller. Se guarda el
        # NÚMERO, no el fichero — ver el docstring de `routes/repairs.py` para
        # por qué el adjunto se queda fuera de esta issue.
        sa.Column("invoice_ref", sa.String(120)),
        # «Esta reparación cambió el peso o el marcado de clase declarados.» No
        # los escribe: los dos los lee el motor de permisos y tienen un único
        # escritor, que además deriva `specs_source`. Ver la cabecera.
        sa.Column("affects_specs", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("notes", sa.Text()),
        sa.Column("created_by", sa.Text()),
        # Compuesta. Una FK simple contra `equipment.id` deja perfectamente
        # escribible una reparación de A colgando del aparato de B, porque las
        # acciones referenciales NO pasan por la RLS (medido en la 0039, repetido
        # en la 0061, la 0065 y la 0068).
        #
        # `CASCADE` como `maintenance_logs`: el historial de averías de un aparato
        # no significa nada sin el aparato. Y con la clave compuesta la cascada ya
        # no es la trampa de la 0039 — no puede alcanzar la fila de otro tenant
        # porque el `tenant_id` viaja dentro de la propia clave.
        sa.ForeignKeyConstraint(
            ["equipment_id", "tenant_id"],
            ["equipment.id", "equipment.tenant_id"],
            name="fk_repairs_equipment",
            ondelete="CASCADE",
        ),
        # `NO ACTION`, igual que `documents` y `shoot_crew`: borrar a una persona
        # no puede llevarse por delante, sin avisar, la constancia de quién
        # arregló qué. La API contesta 409 con la cuenta y ofrece la salida.
        sa.ForeignKeyConstraint(
            ["crew_member_id", "tenant_id"],
            ["crew_members.id", "crew_members.tenant_id"],
            name="fk_repairs_crew_member",
            ondelete="NO ACTION",
        ),
        # El destino de la FK compuesta de `repair_parts` y de `maintenance_logs`.
        sa.UniqueConstraint("id", "tenant_id", name="uq_repairs_id_tenant"),
        sa.CheckConstraint(f"repaired_by IN ({valores})", name="ck_repairs_repaired_by"),
        sa.CheckConstraint("btrim(failure) <> ''", name="ck_repairs_fallo_no_vacio"),
        # Las dos mitades del vocabulario, en las DOS direcciones. Sin el «solo
        # si», una reparación marcada como del operador podría llevar una persona
        # enlazada que ninguna pantalla enseñaría: un dato personal invisible.
        sa.CheckConstraint(
            "(repaired_by = 'CREW') = (crew_member_id IS NOT NULL)",
            name="ck_repairs_persona_solo_si_crew",
        ),
        sa.CheckConstraint(
            "(repaired_by = 'WORKSHOP') = (workshop IS NOT NULL AND btrim(workshop) <> '')",
            name="ck_repairs_taller_solo_si_workshop",
        ),
        # Volver a estar operativo antes de romperse no es una reparación.
        sa.CheckConstraint(
            "closed_on IS NULL OR closed_on >= reported_on", name="ck_repairs_cierre_posterior"
        ),
        sa.CheckConstraint("cost_cents IS NULL OR cost_cents >= 0", name="ck_repairs_coste"),
    )
    op.create_index("ix_repairs_equipment", "repairs", ["tenant_id", "equipment_id", "reported_on"])
    op.create_index("ix_repairs_crew_member", "repairs", ["tenant_id", "crew_member_id"])
    # Las abiertas son las que se preguntan en cada rodaje y en cada carga del
    # inventario, y son casi siempre ninguna. Índice PARCIAL: pesa lo que pesa lo
    # que está roto hoy, no lo que se ha roto nunca.
    op.execute(
        "CREATE INDEX ix_repairs_abiertas ON repairs (tenant_id, equipment_id) "
        "WHERE closed_on IS NULL"
    )

    op.execute('ALTER TABLE "repairs" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "repairs" FORCE ROW LEVEL SECURITY')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "repairs"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )

    # --- Las piezas que entraron --------------------------------------------
    op.create_table(
        "repair_parts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("repair_id", UUID(as_uuid=True), nullable=False),
        sa.Column("description", sa.String(200), nullable=False),
        # La pieza, cuando es inventario con ficha propia. NULO es lo normal —un
        # brazo o una hélice no son `equipment`—, y con él `serial` es el único
        # sitio donde queda escrito el número.
        sa.Column("part_equipment_id", UUID(as_uuid=True)),
        sa.Column("serial", sa.String(100)),
        sa.ForeignKeyConstraint(
            ["repair_id", "tenant_id"],
            ["repairs.id", "repairs.tenant_id"],
            name="fk_repair_parts_repair",
            ondelete="CASCADE",
        ),
        # `NO ACTION`: borrar del inventario una batería que consta como pieza
        # sustituida en la reparación de otro aparato se rechaza contándolo, en
        # vez de dejar la línea apuntando a nada. `SET NULL` no está disponible en
        # una clave compuesta cuyo `tenant_id` es `NOT NULL`, y tampoco sería lo
        # que se quiere: la línea perdería justo lo que la hace útil.
        sa.ForeignKeyConstraint(
            ["part_equipment_id", "tenant_id"],
            ["equipment.id", "equipment.tenant_id"],
            name="fk_repair_parts_equipment",
            ondelete="NO ACTION",
        ),
        sa.CheckConstraint("btrim(description) <> ''", name="ck_repair_parts_descripcion"),
    )
    op.create_index("ix_repair_parts_repair", "repair_parts", ["tenant_id", "repair_id"])
    op.create_index("ix_repair_parts_equipment", "repair_parts", ["tenant_id", "part_equipment_id"])

    op.execute('ALTER TABLE "repair_parts" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "repair_parts" FORCE ROW LEVEL SECURITY')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "repair_parts"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )

    # --- De qué avería salió esta revisión -----------------------------------
    # El único puente entre las dos tablas, y va en esta dirección a propósito:
    # quien mueve el umbral sigue siendo `maintenance_logs`. `NO ACTION` porque
    # borrar el parte de la avería no deshace la revisión que se hizo; la ruta la
    # DESATA antes de borrar (ver `routes/repairs.py::delete_repair`).
    op.add_column("maintenance_logs", sa.Column("repair_id", UUID(as_uuid=True)))
    op.create_foreign_key(
        "fk_maintenance_repair",
        "maintenance_logs",
        "repairs",
        ["repair_id", "tenant_id"],
        ["id", "tenant_id"],
        ondelete="NO ACTION",
    )
    op.create_index("ix_maintenance_repair", "maintenance_logs", ["tenant_id", "repair_id"])


def downgrade() -> None:
    op.drop_index("ix_maintenance_repair", table_name="maintenance_logs")
    op.drop_constraint("fk_maintenance_repair", "maintenance_logs", type_="foreignkey")
    op.drop_column("maintenance_logs", "repair_id")

    op.drop_table("repair_parts")
    op.drop_table("repairs")
    op.drop_constraint("uq_equipment_id_tenant", "equipment", type_="unique")
