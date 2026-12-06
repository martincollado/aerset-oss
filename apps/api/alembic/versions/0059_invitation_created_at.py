# SPDX-License-Identifier: AGPL-3.0-or-later
"""La columna que faltaba para que una invitación se pueda crear (issue #142).

## Qué estaba roto

`POST /api/auth/organization/invite-member` respondía **500** a todo el mundo:

    ERROR [Better Auth]: column "createdAt" of relation "invitation" does not exist

La migración 0001 creó `invitation` sin `createdAt`, y el plugin `organization`
de Better Auth SÍ declara ese campo en su esquema (`organization.mjs`, modelo
`invitation`), así que el adaptador lo mete en el INSERT siempre. `member` y
`organization` sí la tienen; a esta se le olvidó. No lo notaba nadie porque el
estudio todavía no tiene pantalla de invitaciones —los ajustes dicen «llegan en
la próxima fase»— y la única forma de llegar al endpoint es a mano.

Sale aquí, en la issue del tope de miembros, porque **un tope sobre un camino
que devuelve 500 no se puede comprobar**: sin esto no hay caso bueno contra el
que contrastar el caso malo, y «no se puede pasar del tope» sería cierto solo
porque no se puede invitar a nadie.

## Por qué NOT NULL con `now()` por defecto

Es lo mismo que hacen `member` y `organization` en 0001, y así el valor lo pone
la base y no el llamante. Las filas que ya existan —que en la práctica no las
hay, porque ninguna se pudo escribir nunca— nacen con el instante de la
migración; una invitación caduca por `expiresAt`, que sí es un dato real, así
que `createdAt` aquí no decide nada, solo acompaña.

`aerset_app` no toca esta tabla: la escribe Better Auth con el rol DUEÑO
(`AUTH_DATABASE_URL`), así que no hace falta ningún GRANT nuevo.
"""

import sqlalchemy as sa
from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "invitation",
        sa.Column(
            "createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )


def downgrade() -> None:
    op.drop_column("invitation", "createdAt")
