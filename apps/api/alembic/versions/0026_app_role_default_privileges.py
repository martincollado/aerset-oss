# SPDX-License-Identifier: AGPL-3.0-or-later
"""El rol de aplicación se quedaba sin privilegios en cada tabla nueva.

## El síntoma

    permission denied for table documents   (stg)
    permission denied for table flights     (pro)

Un 500 en el almacén de documentos y en el libro de vuelo, en los dos entornos a
la vez. Once tablas estaban sin un solo privilegio para `aerset_app`.

## La causa

`0001_initial_schema` hace `GRANT ... ON ALL TABLES IN SCHEMA public`, y eso es
una FOTO del momento: concede sobre las tablas que existían entonces y nada más.
No hay ningún `ALTER DEFAULT PRIVILEGES`, así que cada migración posterior crea
tablas que el rol de aplicación no puede tocar.

Y no falla al migrar ni al arrancar: falla la primera vez que un usuario abre esa
pantalla concreta, semanas después, con un 500 que no menciona privilegios hasta
que se lee la traza entera. `documents` (0020) y `flights` (0016) llevaban así
desde que se crearon; nadie las había abierto en un clúster con el rol correcto,
porque en local el dueño ES superusuario y los privilegios no se comprueban.

## El arreglo, y lo que deliberadamente NO se toca

`ALTER DEFAULT PRIVILEGES` es lo que corta la recurrencia: a partir de aquí, toda
tabla que cree el dueño nace con los privilegios puestos. Lo demás es reparar lo
que ya existe.

NO se usa `GRANT ON ALL TABLES` para eso, aunque sea una línea, por tres motivos
concretos:

  · `tenant_settings` tiene el UPDATE revocado a nivel de TABLA y concedido
    columna por columna, para que un bug en ajustes no pueda regalarse un plan de
    pago. Un `GRANT ON ALL TABLES` devuelve el UPDATE completo y desarma eso sin
    que nada lo señale.
  · `job_runs` y `worker_heartbeat` están cerradas a propósito (0025): las lee el
    back office como dueño, y darle acceso al rol de aplicación sería la exención
    entre tenants que CLAUDE.md prohíbe.
  · Las vistas de PostGIS (`geometry_columns`, `geography_columns`,
    `spatial_ref_sys`) son del sistema y no las gestiona este esquema.

Así que se enumeran las seis tablas que la aplicación sí necesita. Una lista
explícita obliga a pensar cuando se añada la séptima; el comodín no.
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

#: Tablas de tenant que la API lee y escribe con el rol `aerset_app`, y que se
#: quedaron sin privilegios porque nacieron después de la foto de 0001.
APP_TABLES = (
    "documents",
    "flights",
    "maintenance_logs",
    "notifications",
    "usage_events",
    "extension_tokens",
)


def upgrade() -> None:
    # Lo primero, porque es lo que evita el siguiente incidente: cualquier tabla
    # o secuencia que cree el dueño a partir de ahora nace con privilegios.
    #
    # `FOR ROLE aerset` y no a secas: los privilegios por defecto se aplican
    # según QUIÉN crea el objeto, y Alembic corre como el dueño. Sin el `FOR
    # ROLE`, esto solo cubriría lo que creara el rol que ejecuta la migración
    # ahora mismo, que es el mismo por casualidad y no por diseño.
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE aerset IN SCHEMA public "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aerset_app"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE aerset IN SCHEMA public "
        "GRANT USAGE, SELECT ON SEQUENCES TO aerset_app"
    )

    # Y ahora lo que ya existe. Idempotente: un GRANT repetido no es un error.
    for table in APP_TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO aerset_app")

    # Las secuencias de esas tablas, para que los INSERT con id serial funcionen.
    # `ON ALL SEQUENCES` es seguro aquí: una secuencia no lleva datos de tenant y
    # no hay ninguna con acceso restringido a propósito.
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO aerset_app")


def downgrade() -> None:
    for table in APP_TABLES:
        op.execute(f"REVOKE SELECT, INSERT, UPDATE, DELETE ON {table} FROM aerset_app")
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE aerset IN SCHEMA public "
        "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM aerset_app"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE aerset IN SCHEMA public "
        "REVOKE USAGE, SELECT ON SEQUENCES FROM aerset_app"
    )
