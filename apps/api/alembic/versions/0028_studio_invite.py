# SPDX-License-Identifier: AGPL-3.0-or-later
"""La lista de invitados de las pruebas cerradas, en la base de datos.

Nació como `STUDIO_ALLOWED_EMAILS`, una variable de entorno, copiando el patrón
de `BACKOFFICE_ALLOWED_EMAILS`. Funcionaba, pero invitar a alguien costaba editar
el overlay, esperar a ArgoCD y —lo que de verdad dolía— reiniciar la web a mano,
porque el overlay lleva `disableNameSuffixHash` y el ConfigMap no cambia de
nombre. El síntoma era el peor posible: ArgoCD decía `Synced`, la lista nueva
estaba puesta, y el invitado seguía sin poder entrar.

## Por qué aquí sí, y en el back office no

El argumento para tener la del back office en configuración es que una fila es
dato, y el dato lo escribe cualquiera que consiga un primitivo de escritura.
Detrás de aquella puerta están los números de todos los tenants, así que la
diferencia importa.

Detrás de ÉSTA está poder crearse una cuenta gratis en un producto en beta,
aislada por RLS como cualquier otra. Y sobre todo: la web ya conecta como el rol
`owner` (`AUTH_DATABASE_URL`), porque Better Auth necesita escribir `user`,
`session` y `organization`. Quien tenga un primitivo de escritura ahí YA puede
fabricarse una sesión y ser quien quiera. Esta tabla no añade nada a esa
superficie.

Lo que sí se conserva es la capa de arriba: la ÚNICA que escribe aquí es el back
office, y a él se entra por `BACKOFFICE_ALLOWED_EMAILS`, que sigue en
configuración. La config guarda quién gestiona la lista; la base de datos guarda
la lista.

## Dato de referencia, no dato de tenant

Sin `tenant_id` y sin RLS, misma figura que `permit_rules` o `protected_areas`:
una sola copia compartida, el rol dueño escribe y `aerset_app` solo lee. Un
GRANT de solo lectura es más fuerte que una política, porque no hay nada que
puentear.

## Se revoca marcando, no borrando

`revoked_at` en vez de un DELETE: a quién invitaste y cuándo es justamente lo que
querrás mirar dentro de tres meses para decidir a quién preguntar por su opinión.
Un DELETE tira esa información y no devuelve nada a cambio.

## El correo se guarda ya en minúsculas

Y la clave primaria es esa forma normalizada. Guardar `Pepe@Example.com` y
`pepe@example.com` como dos filas distintas convierte la lista en algo que falla
por capitalización, que es la clase de fallo que se acaba «arreglando» abriendo
la puerta a las dos de la mañana.
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "studio_invite",
        sa.Column("email", sa.Text(), primary_key=True),
        # Quién invitó. Texto y no una FK a `user`: quien invita es un admin del
        # panel, y su dirección vive en configuración, no necesariamente como
        # fila en `user`. Una FK habría hecho imposible invitar desde una cuenta
        # que todavía no se ha registrado.
        sa.Column("invited_by", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # NULL = invitación vigente. Ver la cabecera: revocar es marcar.
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    # La consulta caliente es «¿está esta dirección invitada y sin revocar?», y
    # corre en CADA petición a /studio. La clave primaria ya resuelve el email;
    # este índice parcial deja el conjunto vigente en una hoja pequeña.
    op.execute(
        "CREATE INDEX ix_studio_invite_activas ON studio_invite (email) WHERE revoked_at IS NULL"
    )
    # La API de tenant LEE y no escribe nunca — y hay que decirlo explícitamente,
    # porque un GRANT aquí no bastaba: la 0026 dejó puesto un
    # `ALTER DEFAULT PRIVILEGES ... GRANT SELECT, INSERT, UPDATE, DELETE`, así
    # que toda tabla nueva nace con DML completo para `aerset_app`. Sin este
    # REVOKE, un primitivo de escritura en la API de tenant permitiría
    # autoinvitarse, que es justo lo que esta tabla no debe permitir.
    #
    # Mismo recurso que usan las columnas de plan y Stripe, por el mismo motivo:
    # el permiso es la barrera, no la buena intención del código que llama.
    op.execute("GRANT SELECT ON studio_invite TO aerset_app")
    op.execute("REVOKE INSERT, UPDATE, DELETE ON studio_invite FROM aerset_app")


def downgrade() -> None:
    op.drop_table("studio_invite")
