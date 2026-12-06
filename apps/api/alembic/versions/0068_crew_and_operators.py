# SPDX-License-Identifier: AGPL-3.0-or-later
"""Más de un piloto, observadores, y el operador que no eres tú (issue #114).

El producto asumía UNA persona: `tenant_settings` tiene un bloque `op_*` y un
bloque `pil_*`, uno de cada, y el comentario del modelo lo decía en voz alta
(«covers the solo-operator case; multi-pilot is future work»). Un rodaje
comercial rompe esa suposición de tres maneras distintas y cada una tiene
consecuencia en el papeleo. Ver ADR-030.

## Qué es un piloto aquí: una FICHA, y la cuenta es un atributo suyo

La pregunta se contesta, no se hereda. Las tres salidas posibles eran:

  - **Un miembro del tenant** (una fila de `member`, o sea una cuenta). Se
    descarta por lo que cuesta: un freelance que vuela una tarde no tiene cuenta
    y no la va a tener, y obligar a crearle una para poder anotarlo es cómo se
    acaba con cuentas falsas —y, peor, con asientos consumidos del tope de
    `members`, que es una capacidad que se COBRA—. Un observador de una tarde no
    puede costar 15 €.
  - **Una ficha suelta y nada más.** Se queda corta: un piloto que sí tiene
    cuenta tiene sus propios documentos, y sin forma de decir «esta ficha es esa
    persona» habría dos verdades sobre la misma.
  - **Las dos, con la ficha como la entidad direccionable.** Elegida.
    `crew_members` es la fila; `crew_members.user_id` es NULO casi siempre y
    apunta a la cuenta cuando la hay.

Lo que decide es que TODO lo que consume esto —el dossier, el pago del MIR, la
asignación al rodaje— necesita una sola cosa a la que apuntar. Con la unión
«miembro o ficha» cada consumidor tendría que resolverla, y esa es la clase de
bifurcación que acaba resuelta de dos maneras distintas en dos sitios.

**El ROL no va en la persona, va en la asignación.** La misma persona es piloto
en un rodaje y observador en el siguiente; un booleano `es_piloto` en la ficha
sería una afirmación sobre alguien que solo es cierta por operación. De ahí
`shoot_crew.role`.

## Son datos personales de un TERCERO, y eso decide la clase de dato

Dato de TENANT: `tenant_id` + `ENABLE` + `FORCE ROW LEVEL SECURITY` + política en
las dos direcciones, exactamente como `clients` (0065) y por el mismo argumento.
Quien contrata al piloto es la productora, el encargo es suyo y el DNI que se
guarda aquí es de un tercero tratado por ELLA. No es de la tercera clase —la del
AUTOR, `spots`/`support_tickets`, sin `tenant_id`—: ahí la frontera es la persona
porque lo que escribe es suyo; aquí la persona de la ficha **no es quien la
escribe** y normalmente ni siquiera tiene cuenta con la que mirarla.

Tres consecuencias que se escriben aquí porque no se ven en el SQL:

1. **Se guarda lo que un trámite pide y nada más.** El bloque de campos es el
   del piloto del MIR (`pil_*` de `tenant_settings`), campo por campo. No hay
   fecha de nacimiento, ni dirección postal, ni número de licencia de nada que no
   pida el formulario: un campo que no rellena ninguna casilla es un dato
   personal guardado sin motivo.
2. **Un observador rellena menos que un piloto y NO tiene tabla propia.** El MIR
   pide de un observador el nombre y el documento; los campos de titulación y
   seguro se quedan a NULL. Partirlo en dos tablas obligaría a mover la fila el
   día que esa persona pilote, que es el día en que menos apetece.
3. **Borrar es duro y con freno explícito** (`ON DELETE NO ACTION` desde
   `shoot_crew` y desde `documents`), igual que un cliente. Lo que cambia
   respecto a un cliente es lo que significa forzarlo: desasignar a alguien de
   los rodajes en los que estuvo **reescribe quién estuvo allí**. Es lo que pide
   quien ejerce su derecho de supresión y por eso existe la salida, pero es un
   acto, no un efecto colateral de un `CASCADE`. Y no alcanza a un dossier ya
   generado: eso es un PDF en manos de alguien y no se puede recuperar.

## El duplicado se rechaza por el DOCUMENTO, nunca por el nombre

`(tenant_id, upper(doc_number))` **parcial**, la misma forma que el CIF/NIF de
`clients`: dos fichas con el mismo documento son la misma persona y eso se puede
AFIRMAR.

Lo que NO se copia de la 0065 es el índice único por nombre plegado, y la
diferencia es el dato, no el gusto: el nombre de un cliente **es** la entidad
—«Ayuntamiento de Santander» solo hay uno—, mientras que dos personas distintas
se llaman «Juan García» todos los días. Un índice por nombre aquí rechazaría a la
segunda, que es un falso positivo sobre una persona real: exactamente lo que
`identity.py` lleva escrito que este producto no se puede permitir.

`(tenant_id, user_id)` parcial cierra la otra mitad: una cuenta, una ficha.

## Las claves foráneas son COMPUESTAS, las cuatro

`(shoot_id, tenant_id)`, `(crew_member_id, tenant_id)` desde `shoot_crew` y desde
`documents`, y `(operator_id, tenant_id)` desde `shoots`. Una FK simple deja
perfectamente escribible una fila de A colgando de otra de B, porque **las
acciones referenciales no pasan por la RLS** (medido en la 0039, corregido en la
0061 para `agent_messages` y en la 0065 para `projects`). Aquí lo que colgaría
del otro lado es el nombre y el documento de una persona.

Eso obliga a un `UNIQUE (id, tenant_id)` en `shoots`, que no lo tenía: es el
destino, no un índice de consulta.

`shoot_crew` → `shoots` sí es `ON DELETE CASCADE`, y con la clave compuesta eso
ya no es la trampa de la 0039: la cascada no puede alcanzar la fila de otro
tenant porque el `tenant_id` viaja dentro de la propia clave. Borrar un rodaje se
lleva su reparto, que es lo correcto — el reparto no existe fuera del rodaje.

## El operador que no eres tú

`flight_operators` es la lista de operadores AJENOS bajo cuyo número de registro
este tenant vuela a veces. `tenant_settings` **no se toca y sigue siendo el valor
por defecto**: `shoots.operator_id IS NULL` significa «el titular de la cuenta»,
que es el caso de la inmensa mayoría y el comportamiento de hoy.

Tabla propia y no un bloque de columnas en `shoots` por lo mismo que la 0065
sacó al cliente de `projects.client`: se repite entre rodajes —se trabaja para la
misma productora varias veces— y escrito a mano en cada uno vuelve a haber tres
formas de escribir el mismo nombre.

Y no se mete en `clients`: quien encarga y bajo quién se vuela son preguntas
distintas y se contestan con entidades distintas a menudo. Mezclarlas sería el
error de la columna de texto otra vez, con la agravante de que aquí lo que se
confundiría es **quién responde ante la autoridad**.

## Permisos

Nada de `GRANT`. `infra/db/init/01-app-role.sql` los da con
`ALTER DEFAULT PRIVILEGES`, así que una tabla creada por Alembic los hereda. El
patrón por columna de `tenant_settings` es la excepción y no se imita.

Revision ID: 0068
Revises: 0067
Create Date: 2026-08-12
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0068"
# La 0067 la escribe OTRO agente de esta misma oleada y puede que todavía no
# exista en el árbol. La cadena se declara igual: `alembic upgrade head` falla con
# un «revision not found» ruidoso si falta, que es infinitamente mejor que dos
# cabezas paralelas descubiertas en producción. Misma decisión que tomaron la
# 0063 y la 0066 en su día.
down_revision = "0067"
branch_labels = None
depends_on = None

#: El vocabulario de roles, escrito aquí A MANO a propósito. Una migración es una
#: foto del esquema en una fecha: si leyera `aerset_domain.enums`, retirar un
#: valor mañana reescribiría lo que esta migración dijo ayer. Misma regla que la
#: 0066 con `DocumentKind`, y `test_crew_roles.py` cruza las dos copias.
ROLES = ("PILOT", "OBSERVER")


def upgrade() -> None:
    # --- Las personas --------------------------------------------------------
    op.create_table(
        "crew_members",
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
        # Los mismos campos, uno a uno, que el bloque `pil_*` de `tenant_settings`.
        # No es simetría: es que ese bloque ES lo que el formulario del Ministerio
        # pide de un piloto, y esta tabla existe para poder tenerlo de varios.
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("first_surname", sa.String(100)),
        sa.Column("second_surname", sa.String(100)),
        sa.Column("doc_type", sa.String(8)),
        sa.Column("doc_number", sa.String(30)),
        sa.Column("province", sa.String(100)),
        sa.Column("phone", sa.String(30)),
        sa.Column("email", sa.String(255)),
        # De piloto. En un observador se quedan a NULL, y eso no es una ficha a
        # medias: es que a un observador no se le pide titulación.
        sa.Column("competency_cert", sa.String(120)),
        sa.Column("training_accreditation", sa.String(120)),
        sa.Column("insurance_policy", sa.String(120)),
        sa.Column("insurer", sa.String(120)),
        sa.Column("insurance_valid_until", sa.Date()),
        # La cuenta, cuando la hay. NULO es lo normal y no significa nada malo:
        # un freelance sin cuenta es una ficha completa. `SET NULL` porque
        # perder la cuenta no borra a la persona del reparto de un rodaje que ya
        # se hizo.
        sa.Column("user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        sa.Column("notes", sa.Text()),
        sa.Column("created_by", sa.Text()),
        # El destino de las FK compuestas de `shoot_crew` y de `documents`.
        sa.UniqueConstraint("id", "tenant_id", name="uq_crew_members_id_tenant"),
        # Una persona sin nombre no es una persona. `NOT NULL` no lo cubre: la
        # cadena vacía y tres espacios pasan por delante de él.
        sa.CheckConstraint("btrim(first_name) <> ''", name="crew_members_nombre_no_vacio"),
    )

    # El documento es la única igualdad que se puede AFIRMAR entre dos personas.
    # Parcial: la mayoría de los observadores se anotan sin él al principio, y
    # `NULL` no colisiona con nada mientras que la cadena vacía sí.
    op.execute(
        "CREATE UNIQUE INDEX ux_crew_members_tenant_doc "
        "ON crew_members (tenant_id, upper(replace(replace(replace(btrim(doc_number), ' ', ''), "
        "'-', ''), '.', ''))) "
        "WHERE doc_number IS NOT NULL AND btrim(doc_number) <> ''"
    )
    # Una cuenta, una ficha. Sin esto, dos fichas podrían reclamar los documentos
    # de la misma persona y el dossier tendría dos respuestas.
    op.execute(
        "CREATE UNIQUE INDEX ux_crew_members_tenant_user "
        "ON crew_members (tenant_id, user_id) WHERE user_id IS NOT NULL"
    )

    op.execute('ALTER TABLE "crew_members" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "crew_members" FORCE ROW LEVEL SECURITY')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "crew_members"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )

    # --- Los operadores ajenos ----------------------------------------------
    op.create_table(
        "flight_operators",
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
        sa.Column("legal_name", sa.String(200), nullable=False),
        sa.Column("doc_type", sa.String(8)),
        sa.Column("doc_number", sa.String(30)),
        # El motivo entero de que esta tabla exista: el número con el que AESA
        # identifica al operador bajo el que se vuela.
        sa.Column("registration_number", sa.String(60)),
        sa.Column("address", sa.String(255)),
        sa.Column("province", sa.String(100)),
        sa.Column("city", sa.String(100)),
        sa.Column("postal_code", sa.String(10)),
        sa.Column("phone", sa.String(30)),
        sa.Column("notes", sa.Text()),
        sa.Column("created_by", sa.Text()),
        sa.UniqueConstraint("id", "tenant_id", name="uq_flight_operators_id_tenant"),
        sa.CheckConstraint("btrim(legal_name) <> ''", name="flight_operators_nombre_no_vacio"),
    )
    # Aquí el nombre SÍ es la entidad —como en `clients` y al revés que en las
    # personas—, pero lo que identifica a un operador es su número de registro, y
    # es lo único que se puede afirmar igual sin adivinar variantes de escritura.
    op.execute(
        "CREATE UNIQUE INDEX ux_flight_operators_tenant_registro "
        "ON flight_operators (tenant_id, upper(btrim(registration_number))) "
        "WHERE registration_number IS NOT NULL AND btrim(registration_number) <> ''"
    )

    op.execute('ALTER TABLE "flight_operators" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "flight_operators" FORCE ROW LEVEL SECURITY')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "flight_operators"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )

    # --- El destino de las claves compuestas que apuntan a un rodaje ---------
    op.create_unique_constraint("uq_shoots_id_tenant", "shoots", ["id", "tenant_id"])

    # --- Quién hace qué en este rodaje --------------------------------------
    valores = ", ".join(f"'{r}'" for r in ROLES)
    op.create_table(
        "shoot_crew",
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
        sa.Column("shoot_id", UUID(as_uuid=True), nullable=False),
        sa.Column("crew_member_id", UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        # **Quién FIRMA la comunicación.** Un rodaje largo se reparte entre dos y
        # el que firma no siempre es el que vuela cada tramo, así que no se puede
        # deducir del orden ni del primero de la lista.
        sa.Column("signs", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("notes", sa.Text()),
        sa.ForeignKeyConstraint(
            ["shoot_id", "tenant_id"],
            ["shoots.id", "shoots.tenant_id"],
            name="fk_shoot_crew_shoot",
            ondelete="CASCADE",
        ),
        # `NO ACTION` y no `CASCADE`: borrar a una persona no puede llevarse por
        # delante, sin avisar, la constancia de quién estuvo en un rodaje. La API
        # contesta 409 con la cuenta y ofrece la salida explícita.
        sa.ForeignKeyConstraint(
            ["crew_member_id", "tenant_id"],
            ["crew_members.id", "crew_members.tenant_id"],
            name="fk_shoot_crew_member",
            ondelete="NO ACTION",
        ),
        # Una persona, un papel en un rodaje. Ser piloto y observador a la vez del
        # mismo vuelo no es una operación, es una errata.
        sa.UniqueConstraint("shoot_id", "crew_member_id", name="uq_shoot_crew_persona"),
        sa.CheckConstraint(f"role IN ({valores})", name="ck_shoot_crew_role"),
        # Firmar es de pilotos. Un observador no presenta la comunicación.
        sa.CheckConstraint("NOT signs OR role = 'PILOT'", name="ck_shoot_crew_firma_es_piloto"),
    )
    # Como mucho una firma por rodaje. Es una comunicación, no varias.
    op.execute("CREATE UNIQUE INDEX ux_shoot_crew_firma ON shoot_crew (shoot_id) WHERE signs")
    op.create_index("ix_shoot_crew_shoot", "shoot_crew", ["tenant_id", "shoot_id"])
    op.create_index("ix_shoot_crew_member", "shoot_crew", ["tenant_id", "crew_member_id"])

    op.execute('ALTER TABLE "shoot_crew" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "shoot_crew" FORCE ROW LEVEL SECURITY')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "shoot_crew"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )

    # --- Bajo qué operador vuela este rodaje --------------------------------
    op.add_column("shoots", sa.Column("operator_id", UUID(as_uuid=True)))
    # `NO ACTION`: un operador con rodajes colgando no se borra sin decidirlo,
    # por lo mismo que un cliente. Y `NO ACTION` en vez de `RESTRICT` por lo que
    # la 0065 midió: `RESTRICT` se comprueba de inmediato y puede saltar en medio
    # de la cascada de `app_delete_account()`, dejando a alguien sin poder darse
    # de baja con un error de clave foránea en una pantalla que no habla de esto.
    op.create_foreign_key(
        "fk_shoots_operator",
        "shoots",
        "flight_operators",
        ["operator_id", "tenant_id"],
        ["id", "tenant_id"],
        ondelete="NO ACTION",
    )

    # --- De quién es este papel ---------------------------------------------
    # Sin esto, «cada piloto con sus certificados» no se puede decir: la única
    # atadura de un documento era `equipment_id` (a una aeronave) y `holder`, que
    # es texto libre y no lo lee nadie.
    op.add_column("documents", sa.Column("crew_member_id", UUID(as_uuid=True)))
    # `NO ACTION` a propósito, y aquí es donde más se nota. `SET NULL` dejaría el
    # PDF del DNI de alguien archivado sin dueño después de haberle borrado la
    # ficha; `CASCADE` borraría la fila y dejaría el objeto en el bucket, que el
    # barrido del worker no toca (solo efímeros). Así que borrar a una persona
    # con papeles suyos se rechaza nombrándolos, y la supresión es un acto sobre
    # los ficheros — que es lo que significa suprimir un dato personal.
    op.create_foreign_key(
        "fk_documents_crew_member",
        "documents",
        "crew_members",
        ["crew_member_id", "tenant_id"],
        ["id", "tenant_id"],
        ondelete="NO ACTION",
    )
    op.create_index("ix_documents_crew_member", "documents", ["tenant_id", "crew_member_id"])


def downgrade() -> None:
    op.drop_index("ix_documents_crew_member", table_name="documents")
    op.drop_constraint("fk_documents_crew_member", "documents", type_="foreignkey")
    op.drop_column("documents", "crew_member_id")

    op.drop_constraint("fk_shoots_operator", "shoots", type_="foreignkey")
    op.drop_column("shoots", "operator_id")

    op.drop_table("shoot_crew")
    op.drop_constraint("uq_shoots_id_tenant", "shoots", type_="unique")
    op.drop_table("flight_operators")
    op.drop_table("crew_members")
