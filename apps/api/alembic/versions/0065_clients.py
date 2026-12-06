# SPDX-License-Identifier: AGPL-3.0-or-later
"""Para quién se hace cada cosa: el cliente deja de ser una cadena (issue #46).

`projects.client` es un `String(200)` libre desde la 0001, así que «Ayuntamiento
de Santander», «Ayto. Santander» y «ayuntamiento santander» son tres clientes.
No se puede listar el trabajo hecho para uno, ni reutilizar sus datos de
facturación, ni saber a quién se le ha facturado qué.

## Qué clase de dato es un cliente

**Del tenant**, con `tenant_id`, `ENABLE` **y** `FORCE ROW LEVEL SECURITY` y la
política `tenant_id = app_current_tenant()` en sus dos direcciones. En este
repositorio hay tres clases de dato y elegir mal es el fallo más caro que se
puede cometer, así que la pregunta se contesta y no se hereda:

  - **No es referencia global** (`permit_rules`, `protected_areas`,
    `equipment_models`): no hay un catálogo de clientes que mantengamos
    nosotros y del que todos lean. La cartera de una productora es suya.
  - **No es de la tercera clase, la del AUTOR** (`spots`, `community_profile`,
    `catalog_proposals`, `support_tickets`, sin `tenant_id` y keyed off
    `app_current_user()`). Ahí la frontera es la persona porque lo que escribe
    es suyo aunque cambie de organización. Aquí es al revés: quien contrata es
    la productora, la deuda es de la productora y el CIF/NIF que se guarda es
    un dato de tercero tratado por la productora, no por el operador que lo
    tecleó. Un cliente tiene que seguir estando cuando el becario se va.
  - Y **el CIF/NIF, el correo y el teléfono de un tercero son lo más sensible
    que va a haber en esta tabla**, así que la frontera tiene que ser la más
    dura que el producto sabe poner.

## La relación con `projects`, y por qué es 1:N y opcional

`projects.client_id` **nullable**. Hay proyectos propios, pruebas y trabajo
especulativo sin cliente, y obligar a rellenarlo es la forma segura de llenar la
base de clientes basura («varios», «-», «yo»).

Uno a muchos y no muchos a muchos: un proyecto se factura a UNA entidad. La
coproducción existe, pero se anota en `notes` — una tabla de cruce convertiría
«¿quién paga esto?» en una pregunta con varias respuestas, que es exactamente el
problema del que venimos.

**La clave foránea es COMPUESTA — `(client_id, tenant_id)` → `(id, tenant_id)` —
y eso no es adorno.** Una FK simple contra `clients.id` deja escribible un
proyecto del tenant A colgando del cliente del tenant B: la RLS no mira las
acciones referenciales. Es la misma corrección que la 0061 le hizo a
`agent_messages`, y aquí importa más porque lo que colgaría del otro lado es el
nombre de un cliente. Con `MATCH SIMPLE` (el de por defecto) un `client_id`
nulo no comprueba nada, que es justo lo que hace falta para que la asociación
siga siendo opcional.

## `ON DELETE NO ACTION`, y la diferencia con `RESTRICT` es la que importa

Un cliente con proyectos colgando **no se borra sin decidir qué pasa con
ellos**, así que la base lo impide y la API contesta 409 con la cuenta y ofrece
desasociarlos. Lo que no puede pasar es que ese freno se lleve por delante el
borrado de una cuenta: `app_delete_account()` (0039) borra la organización, y
la cascada se lleva `projects` y `clients` a la vez en un orden que PostgreSQL
no garantiza. `RESTRICT` se comprueba **de inmediato**, así que puede saltar
antes de que los proyectos hayan desaparecido; `NO ACTION` se comprueba al final
de la sentencia, cuando ya no queda nadie apuntando. Los dos frenan un `DELETE`
suelto igual de bien. Lo fija `apps/api/tests/test_clients.py`.

## Dos índices únicos, que son la mitad del valor de la issue

  - `(tenant_id, lower(btrim(name)))` — un cliente, una fila. Es lo que impide
    «Ayuntamiento de Santander» dos veces con distinta caja. No pretende
    resolver las variantes de escritura («Ayto.»): para eso hace falta que
    alguien decida, y decidir no es trabajo de un índice.
  - `(tenant_id, upper(...tax_id...))` **parcial**, solo cuando hay CIF/NIF. Dos
    filas con el mismo identificador fiscal son la misma entidad jurídica, y ese
    sí es un duplicado que se puede afirmar sin adivinar nada.

Los espacios y la caja se pliegan en el ÍNDICE y no en la aplicación: una
comprobación en Python la salta cualquier camino nuevo, y este dato va a
entrar algún día por una importación.

## El texto viejo NO se tira y NO se convierte en filas

Medido el 2026-08-12 antes de escribir una línea, en los tres entornos:
**producción 1 proyecto y CERO con texto de cliente; stg 0 proyectos; local 2 y
cero con texto.** O sea que la migración delicada que temía la issue no existe
todavía, y fabricar un cliente por cada valor distinto no migraría nada — solo
dejaría escrito un mecanismo que nadie ha visto correr.

Así que la columna `projects.client` **se queda intacta** y deja de aceptarse en
`ProjectIn` (pasa a ser solo de salida). Lo que se teclee entre este despliegue
y el anterior no se pierde ni se adivina: el estudio lo enseña en la ficha del
proyecto con el botón que lo convierte en ficha de cliente
(`POST /v1/projects/{id}/adopt-client`), que es una persona decidiendo. Cuando
adopta, el texto se pone a `NULL`: dos sitios diciendo quién es el cliente son
dos verdades. El día que ese contador llegue a cero en todas partes, la columna
se puede retirar en una migración que ya no descarta nada.

## El portfolio público es OPT-IN por partida doble

El nombre de un cliente puede ser información confidencial de la productora, así
que a `/p/<slug>` no sale nada por defecto. Dos interruptores, los dos a `false`,
y el nombre aparece solo si los dos lo permiten:

  - `clients.show_in_portfolio` — «a este cliente se le puede nombrar». Es del
    cliente porque la confidencialidad es de la relación, y decidirlo una vez
    evita volver a decidirlo en cada proyecto.
  - `projects.client_confidential` — «este trabajo concreto va bajo NDA». Es del
    proyecto porque el NDA lo es: se puede tener un cliente que se puede nombrar
    y una pieza suya que no.

Los dos fallan cerrados, que es lo contrario de una sola casilla que alguien
olvide: aquí olvidarse deja el nombre fuera.

## Permisos

Nada de `GRANT`. `infra/db/init/01-app-role.sql` da los privilegios con
`ALTER DEFAULT PRIVILEGES`, así que una tabla creada por Alembic los hereda. El
patrón por columna de `tenant_settings` (0001 y 0006) es la excepción y no se
imita aquí.

Revision ID: 0065
Revises: 0064
Create Date: 2026-08-12
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "clients",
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
        sa.Column("name", sa.String(200), nullable=False),
        # CIF/NIF. Se guarda tal y como lo escribió quien lo tiene delante: este
        # producto no rechaza un documento de identidad por un dígito de control
        # (ver `aerset_domain/identity.py`), así que tampoco lo normaliza — lo
        # que se pliega para comparar se pliega en el índice.
        sa.Column("tax_id", sa.String(30)),
        sa.Column("contact_name", sa.String(200)),
        sa.Column("contact_email", sa.String(255)),
        sa.Column("contact_phone", sa.String(30)),
        sa.Column("address", sa.Text()),
        sa.Column("notes", sa.Text()),
        # Opt-in explícito para nombrarlo en `/p/<slug>`. Ver la cabecera.
        sa.Column(
            "show_in_portfolio", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("created_by", sa.Text()),
        # El destino de la FK compuesta de `projects`. `(id)` ya es única por ser
        # la primaria; lo que hace falta es que `(id, tenant_id)` lo sea, que es
        # lo que permite que otra tabla exija que los dos casen a la vez.
        sa.UniqueConstraint("id", "tenant_id", name="uq_clients_id_tenant"),
        # Un nombre en blanco no es un cliente. `NOT NULL` no lo cubre: la cadena
        # vacía y tres espacios pasan por delante de él.
        sa.CheckConstraint("btrim(name) <> ''", name="clients_nombre_no_vacio"),
    )

    # Un cliente, una fila. Ver la cabecera para lo que este índice NO resuelve.
    op.execute(
        "CREATE UNIQUE INDEX ux_clients_tenant_nombre ON clients (tenant_id, lower(btrim(name)))"
    )
    # El identificador fiscal es la única igualdad que se puede AFIRMAR, así que
    # es el único duplicado que se rechaza sin adivinar. Parcial, porque la
    # mayoría de las fichas no lo van a llevar y `NULL` no colisiona con nada
    # pero la cadena vacía sí.
    op.execute(
        "CREATE UNIQUE INDEX ux_clients_tenant_nif "
        "ON clients (tenant_id, upper(replace(replace(replace(btrim(tax_id), ' ', ''), "
        "'-', ''), '.', ''))) "
        "WHERE tax_id IS NOT NULL AND btrim(tax_id) <> ''"
    )

    op.execute('ALTER TABLE "clients" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "clients" FORCE ROW LEVEL SECURITY')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "clients"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )

    op.add_column("projects", sa.Column("client_id", UUID(as_uuid=True)))
    op.add_column(
        "projects",
        sa.Column(
            "client_confidential", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    # Compuesta a propósito: sin el `tenant_id` dentro, un proyecto de A podría
    # apuntar al cliente de B y ninguna política lo miraría. Ver la cabecera.
    #
    # `NO ACTION` y no `RESTRICT`: los dos frenan el borrado de un cliente con
    # proyectos, pero `RESTRICT` se comprueba de inmediato y puede saltar en
    # medio de la cascada de `app_delete_account()`.
    op.create_foreign_key(
        "fk_projects_client",
        "projects",
        "clients",
        ["client_id", "tenant_id"],
        ["id", "tenant_id"],
        ondelete="NO ACTION",
    )
    # «Qué he hecho para este cliente» es la consulta que justifica la issue.
    op.create_index("ix_projects_client", "projects", ["tenant_id", "client_id"])


def downgrade() -> None:
    op.drop_index("ix_projects_client", table_name="projects")
    op.drop_constraint("fk_projects_client", "projects", type_="foreignkey")
    op.drop_column("projects", "client_confidential")
    op.drop_column("projects", "client_id")
    op.drop_table("clients")
