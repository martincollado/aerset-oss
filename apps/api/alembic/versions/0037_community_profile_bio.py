# SPDX-License-Identifier: AGPL-3.0-or-later
"""La bio del perfil comunitario, y el permiso para escribirla.

La 0029 creó `community_profile` con `display_name` y el comentario de por qué
existe: «el nombre real de Google no tiene por qué acabar en un mapa público».
Lo que no llegó a existir nunca fue la forma de escribirlo — no hay endpoint, no
hay formulario, y el resultado es que ese campo lleva desde entonces vacío para
todo el mundo y la firma cae siempre al nombre de la cuenta. Esta migración es
la mitad de base de datos de arreglarlo.

## El permiso es lo importante de este fichero, no la columna

`community_profile` no se escribe con un `UPDATE` normal: la 0029 quitó el
UPDATE de la tabla entera y lo devolvió SOLO sobre `display_name` y
`updated_at`, para que un fallo en un endpoint no pueda regalarse saldo. Ese
diseño tiene una consecuencia que muerde justo aquí:

**una columna nueva NO hereda ese permiso.** `GRANT UPDATE (a, b)` es una lista
cerrada, no una regla. Añadir `bio` sin el GRANT de abajo da una columna que
existe, que acepta el ALTER sin queja, y sobre la que la app recibe un
`permission denied` en tiempo de ejecución — es decir, el fallo aparece en el
primer usuario que guarde su perfil y no en el despliegue.

## Y por qué hay CHECK si el dominio ya valida

Misma división que con RLS: la aplicación valida para poder explicar el error, y
la base de datos se niega para que un camino que nadie previó no pueda meter una
bio de un mega. Los números salen de `aerset_domain.spots`
(`MAX_DISPLAY_NAME`, `MAX_BIO`) y se comprueban ahí con sus mensajes; aquí solo
está el suelo duro.

`display_name` se comprueba también, aunque la columna sea de la 0029: hasta hoy
nadie podía escribirla, así que no hay filas largas que migrar y es el momento
más barato que va a haber de ponerle el tope.
"""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("community_profile", sa.Column("bio", sa.Text()))

    op.create_check_constraint(
        "ck_community_profile_display_name_largo",
        "community_profile",
        "display_name IS NULL OR char_length(display_name) <= 40",
    )
    op.create_check_constraint(
        "ck_community_profile_bio_largo",
        "community_profile",
        "bio IS NULL OR char_length(bio) <= 280",
    )

    # Ver la cabecera: sin esto la columna es de solo lectura para la app.
    op.execute("GRANT UPDATE (bio) ON community_profile TO aerset_app")

    # ------------------------------------------------------ y la otra mitad ---
    # La 0029 blindó el UPDATE de `points_total` y `credits_balance` y dejó el
    # INSERT intacto sobre todas las columnas. Hasta hoy daba igual: la fila la
    # crea siempre un `INSERT (user_id) ... ON CONFLICT DO NOTHING` y nadie más
    # escribía en esta tabla.
    #
    # Deja de dar igual con el endpoint del perfil, que es un upsert: a partir
    # de ahí existe un camino real que hace INSERT con columnas elegidas por
    # quien llama. Y los perfiles nacen vacíos —la comunidad es opt-in, se
    # entra aportando—, así que el caso «todavía no tengo fila» es el normal, no
    # el raro: un `INSERT ... (credits_balance) VALUES (999999)` habría dado
    # saldo sin pasar por el libro mayor, que es exactamente lo que el REVOKE
    # de la 0029 impedía por el otro lado.
    #
    # Verificado en local antes y después. Mismo patrón que allí: quitar el
    # permiso de tabla y devolverlo solo sobre las columnas inocentes. Las que
    # no se nombran (`created_at`, `updated_at`, los contadores) siguen
    # rellenándose con su DEFAULT: un INSERT solo necesita permiso sobre las
    # columnas que MENCIONA.
    op.execute("REVOKE INSERT ON community_profile FROM aerset_app")
    op.execute("GRANT INSERT (user_id, display_name, bio) ON community_profile TO aerset_app")


def downgrade() -> None:
    op.execute("REVOKE INSERT ON community_profile FROM aerset_app")
    op.execute("GRANT INSERT ON community_profile TO aerset_app")
    op.drop_constraint("ck_community_profile_bio_largo", "community_profile")
    op.drop_constraint("ck_community_profile_display_name_largo", "community_profile")
    op.drop_column("community_profile", "bio")
