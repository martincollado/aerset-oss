# SPDX-License-Identifier: AGPL-3.0-or-later
"""En qué estudio estabas la última vez: una columna en `user` (issue #185).

## Por qué no cabía en ninguna tabla que ya existiera

`session."activeOrganizationId"` ya guarda con qué organización actúa una
sesión, y es lo que mueve el selector. Lo que NO puede hacer es recordar la
elección: `auth.api.signOut` **borra la fila de `session`** (ver
`apps/web/src/pages/salir.ts`, que existe para reenviar el `Set-Cookie` de ese
borrado), así que al cerrar sesión desaparece el único sitio donde estaba
escrita la preferencia. Y sin preferencia, el siguiente inicio de sesión vuelve
a `firstOrganizationOf`, que devuelve la organización **más antigua** — que para
casi todo el mundo es su estudio personal, creado al darse de alta. Ese es
literalmente el fallo de la issue: quien pertenece a dos estudios cambia de
estudio «solo», sin error y sin control.

Leer la última sesión anterior en vez de una columna se descartó por eso mismo:
funcionaría mientras nadie pulse «Salir», que es exactamente el caso que el
criterio de aceptación nombra («la elección sobrevive al cierre de sesión»).

## Es dato de Better Auth, y por eso vive en `user`

`user`, `session`, `organization` y `member` son del plugin de organizaciones;
Alembic las posee porque en este repositorio **una migración es el único camino
al esquema**, pero quien las escribe es el proceso de Node. Esta columna sigue
la misma regla y la sigue en el sentido más duro: **ninguna línea de Python la
escribe ni la lee**, y el único escritor es
`apps/web/src/lib/organizaciones.ts::rememberActiveOrganization`. Una preferencia
de sesión escrita desde la API sería un segundo escritor de la mitad del estado
que decide en qué tenant actúa una petición.

## Sin clave foránea, y no es un olvido

`session."activeOrganizationId"` tampoco la lleva (migración 0001) y aquí el
argumento es más fuerte: **este valor no se cree nunca**. Quien lo lee
(`lastActiveOrganizationOf`) lo cruza con `member` en la misma consulta, porque
entre dos inicios de sesión a esa persona la pueden haber sacado del estudio —
que es justo lo que la #184 construyó. Una FK haría creer que la columna es una
pertenencia; es un recuerdo, y un recuerdo que se comprueba.

Consecuencia aceptada y escrita: al borrar una organización (`app_delete_account`,
0039/0069) la columna se queda apuntando a una fila que ya no existe. No estorba
—la lectura la descarta— y el `DELETE` no falla, porque no hay restricción que
violar. Si algún día hiciera falta limpiarlas, es un `UPDATE` de mantenimiento,
no una restricción.

## Ni índice ni `NOT NULL`

Se lee siempre por la clave primaria de `user`, una fila, en el momento de crear
la sesión: un índice sobre esta columna no lo usaría nadie. Y `NULL` es el estado
normal de toda cuenta que todavía no ha elegido —o sea, hoy, todas—, así que la
migración no escribe ni una fila y es un no-op medido: `ALTER TABLE ... ADD
COLUMN` de una columna anulable y sin valor por defecto no reescribe la tabla en
PostgreSQL 11+, solo toma un `ACCESS EXCLUSIVE` durante el catálogo.

El `GRANT` no hay que tocarlo: los privilegios de `user` son de TABLA (0026), así
que una columna nueva entra con ellos. La API de Python ya lee `user` para pintar
la lista de miembros; lo que lea de más es una columna que no le importa.
"""

import sqlalchemy as sa
from alembic import op

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user", sa.Column("lastActiveOrganizationId", sa.Text))


def downgrade() -> None:
    # Bajar solo pierde la preferencia: el aterrizaje vuelve a `firstOrganizationOf`
    # por su propio respaldo, así que nadie se queda fuera de su estudio. Ruidoso
    # en la dirección buena — se nota como «he vuelto a aterrizar en el mío».
    op.drop_column("user", "lastActiveOrganizationId")
