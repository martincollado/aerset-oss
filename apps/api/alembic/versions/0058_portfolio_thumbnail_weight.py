# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lo que pesa la miniatura de una pieza, y cuándo se pesó (issue #140).

## Por qué hay una columna y no un cálculo

La miniatura de una pieza es una **URL de un tercero**: no pasa por nosotros, así
que no hay ningún sitio del que deducir su peso. O se pregunta por la red, o no
se sabe. Preguntar en cada carga de la página pública está descartado —es
exactamente el salto que la issue prohíbe añadir al caso bueno—, así que se
pregunta al guardar y **el resultado se guarda**.

## Las dos columnas son una sola decisión

`thumbnail_bytes` sin `thumbnail_checked_at` sería una cifra sin caducidad, y una
cifra sin fecha es una afirmación: la imagen vive en casa de otro y puede cambiar
mañana. Misma disciplina que los plazos VERIFY del catálogo normativo y que los
precios de `costs.py` — un dato que no controlamos se guarda con su vintage o no
se guarda.

## Y las dos admiten NULL, que es el tercer estado

`NULL` significa **no medida**, y NO significa «está bien». Hay servidores que no
dan `Content-Length` y no admiten `Range`; hay terceros que no responden. En esos
casos la pieza se guarda igual y la columna se queda vacía, porque escribir un
cero convertiría «no lo sé» en «pesa nada». Es la misma lectura que
`image_missing: null` en la ficha del catálogo: null = no se ha podido preguntar.

Todas las filas que ya existen nacen a `NULL` a propósito. Una regla nueva se
aplica a lo que entra, nunca a lo que ya está publicado; lo de antes se mide
cuando su dueño lo pide (`POST /v1/studio/thumbnails/weigh`), y hasta entonces el
estudio dice «sin medir» en vez de dar por bueno lo que no ha mirado.

## Permisos

`portfolio_pieces` sí tiene UPDATE de TABLA para `aerset_app` (migración 0001
solo lo revocó en `tenant_settings`), así que estas dos columnas heredan el
permiso y no hace falta un `GRANT` por columna como en 0053. Comprobado con
`information_schema.column_privileges` después de aplicarla.
"""

import sqlalchemy as sa
from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # `Integer` y no `BigInteger`: el tope que la API acepta son 500 KB, y lo que
    # se guarda cuando se corta la lectura es ese tope más uno. Un entero de 32
    # bits sobra por cuatro órdenes de magnitud.
    op.add_column("portfolio_pieces", sa.Column("thumbnail_bytes", sa.Integer()))
    op.add_column("portfolio_pieces", sa.Column("thumbnail_checked_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("portfolio_pieces", "thumbnail_checked_at")
    op.drop_column("portfolio_pieces", "thumbnail_bytes")
