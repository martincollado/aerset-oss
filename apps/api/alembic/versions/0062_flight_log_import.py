# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lo que un log de vuelo deja en el libro que YA existe (issue #133).

## No hay tabla nueva, y esa es la decisión

`flights` existe desde la 0010 y hoy se teclea a mano: fecha, horas, duración,
lugar, piloto. Un CSV de Litchi o de Airdata trae eso ya medido, así que esto no
añade una pantalla — **rellena la que hay**. Una tabla de «importaciones»
habría sido una superficie de RLS más, un borrado más que acordarse de encadenar
en `app_delete_account()` y una segunda verdad sobre las horas que decide el
mantenimiento de una aeronave.

Cinco columnas sobre `flights`, y ninguna cambia lo que ya se escribía:

- `log_source` — `LITCHI` o `AIRDATA`, con `CHECK`. `NULL` es «esto se tecleó»,
  que es el 100% de las filas que ya hay y sigue siendo un estado legítimo.
- `log_filename` — el nombre del fichero que lo trajo, para que dentro de un año
  se pueda cruzar con lo que el piloto tenga guardado.
- `track_polyline` + `track_points` — la traza y **cuántas muestras se
  resumieron**. Ver abajo.
- `max_altitude_m` y `max_distance_m` — sobre el punto de despegue y desde el
  primer enganche de GPS. NO son altitud sobre el nivel del mar: una cifra que
  parece aeronáutica sin serlo es peor que no tenerla.

## El tamaño de la traza, con el número delante

La issue avisa: «un log de una batería son miles de puntos, guardar la traza
entera crece rápido — decidir qué se guarda y qué se resume, con el número
delante». Medido sobre las muestras de `packages/shared-domain/tests/`:

  - un vuelo de 6 minutos a 15 s por muestra son 24 filas y **3,2 KB de CSV**;
  - a 10 Hz, que es como muestrean de verdad, esos 6 minutos son 3.600 filas y
    del orden de **1,3 MB**;
  - la polilínea codificada que se guarda aquí ocupa **82 caracteres** para ese
    vuelo, y por construcción nunca pasa de ~1 KB: el simplificador corta en 120
    vértices (`geotrack.MAX_RENDER_POINTS`).

O sea que se guarda **el 0,006%** de lo que pesa el fichero, y el fichero no se
guarda en ninguna parte: ni bucket, ni fila, ni copia. Un log es un dato personal
con posición —dice dónde estuvo alguien y a qué hora—, así que lo que no hace
falta guardar es lo que mejor se protege. Y lo que se guarda cae con la cuenta
sin escribir una línea: `flights.tenant_id` referencia `organization` con
`ON DELETE CASCADE`, que es lo que ejecuta `app_delete_account()` (0039).

`track_points` guarda cuántas muestras había ANTES de resumir, porque «122
vértices» sin eso al lado se lee como si el vuelo hubiera tenido 122 muestras.

## Permisos

`flights` tiene los cuatro permisos de TABLA para `aerset_app` (comprobado con
`information_schema.table_privileges`: INSERT/SELECT/UPDATE/DELETE), así que las
columnas nuevas heredan y no hace falta un `GRANT` por columna como en la 0053 —
allí el permiso era por columna y una lista cerrada no hereda nada. La RLS de la
tabla no se toca: sigue con su `ENABLE` + `FORCE` + `tenant_isolation` de la
0010, y estas columnas viven dentro de esa frontera por estar donde están.

Revision ID: 0062
Revises: 0061
Create Date: 2026-08-12
"""

import sqlalchemy as sa
from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None

_FUENTES = ("LITCHI", "AIRDATA")


def upgrade() -> None:
    op.add_column("flights", sa.Column("log_source", sa.String(20)))
    op.add_column("flights", sa.Column("log_filename", sa.String(255)))
    op.add_column("flights", sa.Column("track_polyline", sa.Text()))
    op.add_column("flights", sa.Column("track_points", sa.Integer()))
    op.add_column("flights", sa.Column("max_altitude_m", sa.Integer()))
    op.add_column("flights", sa.Column("max_distance_m", sa.Integer()))

    # `NULL` = tecleado a mano, que es lo que son todas las filas anteriores y un
    # estado perfectamente válido. Lo que el CHECK impide es un tercer valor
    # inventado: la columna dice de qué formato salió el dato, y eso solo puede
    # ser uno de los dos que este producto sabe leer.
    op.create_check_constraint(
        "flights_log_source_conocida",
        "flights",
        "log_source IS NULL OR log_source IN ('LITCHI', 'AIRDATA')",
    )
    # Cuántas muestras traía el fichero. Cero o negativo no significa nada, y
    # una traza sin puntos tampoco: si hay polilínea, hay muestras detrás.
    op.create_check_constraint(
        "flights_track_points_positivo",
        "flights",
        "track_points IS NULL OR track_points > 0",
    )


def downgrade() -> None:
    op.drop_constraint("flights_track_points_positivo", "flights", type_="check")
    op.drop_constraint("flights_log_source_conocida", "flights", type_="check")
    for columna in (
        "max_distance_m",
        "max_altitude_m",
        "track_points",
        "track_polyline",
        "log_filename",
        "log_source",
    ):
        op.drop_column("flights", columna)
