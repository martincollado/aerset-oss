# SPDX-License-Identifier: AGPL-3.0-or-later
"""Las dos preguntas de un clic dentro del producto (issue #177).

De la decisión de #63. Una tabla para las dos, porque son la misma forma: una
pregunta, una opción de una lista cerrada, un comentario opcional, **una vez por
persona**, y cerrar sin contestar cuenta como respuesta. La política y la copia
viven en `aerset_domain/preguntas.py`; aquí está la frontera.

## Tercera clase de dato: la frontera es el AUTOR, y NO hay `tenant_id`

La issue las pedía de TENANT. Se contestó mirando el dato en vez de heredarlo:
lo que se guarda es la opinión de una PERSONA sobre el precio y sobre el
producto, así que la frontera es `app_current_user()`, igual que
`support_tickets` (0054) y por el mismo motivo literal — «es caro para lo que lo
usaría» es exactamente lo que alguien no le cuenta a su jefe, y con la llave en
el tenant lo leería cualquier compañero desde que un estudio puede tener dos
personas (#60). Además «una vez por usuario» dejaría de poder escribirse: la
segunda persona del estudio no vería nunca la pregunta.

**Por eso esta tabla no tiene columna `tenant_id`**, y esa ausencia es
load-bearing: en este repositorio esa palabra significa «frontera de RLS», y una
columna con ese nombre sin política detrás es la forma de la trampa que este
fichero lleva ocho capítulos documentando. La variante de `agent_sessions`
(0076), con las dos fronteras a la vez, tampoco aplica: allí el tenant está
porque el CUPO lo paga el estudio, y contestar una pregunta no gasta nada suyo.

## Quién lee y escribe esta tabla, enumerado porque es la regla

Encender RLS sin enumerar los caminos es el fallo que no da error: deja de
aparecer algo, en silencio. Son tres y ninguno más:

| Camino | Puerta |
|---|---|
| Estudio: ¿me toca alguna pregunta? | rol de la aplicación, `app.user_id` puesto |
| Estudio: contestar o cerrar | idem, INSERT con la política de autoría |
| Panel: el recuento y los porqués | rol dueño, por `app_platform_user_survey()` |

El worker no la lee. Un camino nuevo necesita su función aquí, que es lo que
tiene que costar.

## La primera respuesta vale, y no se puede reescribir

`UNIQUE (user_id, question)` y el `INSERT` de la ruta lleva `ON CONFLICT DO
NOTHING`, como la encuesta Van Westendorp (0073). Y **el rol de la aplicación no
tiene `UPDATE` ni `DELETE`**: hace falta el REVOKE explícito porque la 0026 dejó
un `ALTER DEFAULT PRIVILEGES` que concede los cuatro comandos a toda tabla nueva.
Enumerar lo que se quiere no quita lo que ya se tiene. Una opinión que se puede
editar después no es una medida, es su última versión.

## `answer IS NULL` significa «lo cerró sin contestar», y es un dato

Es la mitad que decide la forma de la tabla. Sin fila, la pregunta volvería a
salir mañana y «aparece UNA vez en la vida del usuario» sería falso; con fila, el
panel puede además contar cuánta gente prefirió no decirlo, que es información y
no un hueco. Por eso `answer` es anulable y el `CHECK` lo admite en las dos
preguntas.

## Un `CHECK` por PAREJA, no dos listas sueltas

La restricción cruza pregunta y opción: `muy` es una respuesta válida de Sean
Ellis y no significa nada colgando de «¿qué te frenó?». Con dos `CHECK`
independientes —uno para `question` y otro para `answer`— esa fila entraría sin
que nada fallara, y el recuento del panel sumaría manzanas con peras. Es el
respaldo de `aerset_domain/preguntas.py`, que es la puerta de delante; un test
cruza los dos vocabularios más el de la pantalla.

## El comentario se acota en la base Y en la API

`char_length(comment) <= 1000` es el respaldo; quien rechaza de verdad es la ruta,
con un 422 que nombra el campo. Sin el tope en la base, el día que alguien escriba
otro camino de escritura una cadena de un megabyte entraría; sin el tope en la
ruta, la que hay hoy contestaría un 500 con vocabulario de restricción en un
formulario que es OPCIONAL.

## Y la fila sobrevive a la cuenta, con el autor a NULL

`ON DELETE SET NULL`, como `support_tickets` (0054) y `catalog_proposals` (0044),
y **al revés que la respuesta de la encuesta Van Westendorp**, que cae en CASCADE.
La diferencia no es de gusto: allí la fila cuelga de una DIRECCIÓN DE CORREO, así
que conservarla después de «borrar del todo» dejaría una llave hacia alguien que
pidió que no quedara nada. Aquí lo que hay son cuatro palabras y una opción, y lo
único que ata eso a una persona es la columna que el borrado pone a NULL. Lo que
alguien nos contó del precio sigue valiendo cuando esa persona se va — y con el
autor a NULL la política de autoría no casa con nadie, así que la fila huérfana
solo se ve desde el panel, que es donde tiene que quedar.

## Sin índice nuevo, y eso también se decidió

La lección de la 0083 es que un índice de sobra no solo ocupa, TAPA. El único
predicado que se consulta con esta tabla es `user_id = app_current_user()` —de la
política y de la propia consulta— y el índice único `(user_id, question)` lo
sostiene entero por prefijo. El panel la lee completa por la función de
plataforma: son decenas de filas y un `Seq Scan` es lo correcto ahí.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None


#: Las dos preguntas y sus opciones, para el `CHECK` por parejas.
#:
#: Escritas aquí a mano y NO importadas de `aerset_domain.preguntas`: una
#: migración no importa del dominio, porque el dominio cambia y esta migración
#: tiene que seguir aplicándose igual sobre una base que ya la ejecutó. Lo que
#: impide que las dos copias se separen es un test que las cruza leyendo este
#: fichero — la misma disciplina que `test_document_kinds.py`.
_VOCABULARIO = {
    "founders_declined": ("caro", "desconfianza", "falta_funcion", "pensandolo"),
    "sean_ellis": ("muy", "algo", "no_mucho"),
}


def _check_por_parejas() -> str:
    """`(pregunta, opción)` juntas: una opción suelta no significa nada."""
    ramas = []
    for pregunta, opciones in _VOCABULARIO.items():
        lista = ", ".join(f"'{o}'" for o in opciones)
        ramas.append(f"(question = '{pregunta}' AND (answer IS NULL OR answer IN ({lista})))")
    return " OR ".join(ramas)


def _policy(cmd: str) -> str:
    """Una política del PANEL: atada al rol dueño y tras el interruptor de 0052.

    Copiada de la 0054 en vez de importada, por lo mismo que allí. El nombre del
    rol se resuelve con `current_user` y no se escribe: Alembic corre con
    `ADMIN_DATABASE_URL`, así que es el dueño por construcción.
    """
    suffix = cmd.lower()
    if cmd == "INSERT":
        check = "WITH CHECK (public.app_platform_read())"
    elif cmd == "UPDATE":
        check = "USING (public.app_platform_read()) WITH CHECK (public.app_platform_read())"
    else:
        check = "USING (public.app_platform_read())"
    return f"""
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY user_survey_platform_{suffix} ON public.user_survey '
        'FOR {cmd} TO %I {check}',
        current_user
    );
END
$do$
"""


# La ÚNICA puerta del panel. Enciende el interruptor y lo deja como estaba: es
# `SECURITY DEFINER`, o sea que corre como el dueño, y `FORCE` ata al dueño —
# sin esa línea devolvería cero filas y ningún error, que es la trampa que este
# repositorio ha pagado siete veces (issue #154, migración 0063).
#
# `RETURNS SETOF` por lo mismo que la 0054: la proyección se queda en el módulo
# que pinta la pantalla, y añadir una columna al panel no pide una migración.
_PLATFORM_SIGNATURE = "app_platform_user_survey()"
_PLATFORM = """
CREATE FUNCTION app_platform_user_survey()
RETURNS SETOF public.user_survey
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.user_survey;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "user_survey",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # SET NULL y no CASCADE: ver la cabecera. Lo que alguien nos contó del
        # precio sigue valiendo cuando se va, y lo que ata la fila a una persona
        # es justo la columna que el borrado vacía.
        sa.Column(
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        # `founders_declined` · `sean_ellis`. Ver `aerset_domain/preguntas.py`.
        sa.Column("question", sa.String(32), nullable=False),
        # NULL = cerrada sin contestar, que ES una respuesta y por eso se guarda.
        sa.Column("answer", sa.String(32)),
        sa.Column("comment", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(_check_por_parejas(), name="ck_user_survey_vocabulario"),
        sa.CheckConstraint(
            "comment IS NULL OR char_length(comment) <= 1000",
            name="ck_user_survey_comentario",
        ),
    )
    # Una vez por persona y por pregunta. Es también el único índice de la tabla:
    # su prefijo `user_id` es lo que sostiene la política de RLS (ver la 0083).
    op.create_index(
        "ux_user_survey_una_por_persona",
        "user_survey",
        ["user_id", "question"],
        unique=True,
    )

    # ------------------------------------------------------------------- RLS ---
    #
    # Sin `app.user_id` puesto, `app_current_user()` devuelve NULL, `NULL = NULL`
    # es NULL y no casa ninguna fila: cero, sin error. Falla cerrado, que es lo
    # que se quiere en una tabla donde la gente dice lo que piensa del precio.
    op.execute("ALTER TABLE user_survey ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_survey FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY user_survey_propias ON user_survey FOR SELECT
        USING (user_id = app_current_user())
    """)
    op.execute("""
        CREATE POLICY user_survey_alta ON user_survey FOR INSERT
        WITH CHECK (user_id = app_current_user())
    """)
    for cmd in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        op.execute(_policy(cmd))

    # --------------------------------------------------- permisos del rol app --
    #
    # HACE FALTA EL REVOKE EXPLÍCITO: la 0026 dejó un `ALTER DEFAULT PRIVILEGES …
    # GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES`, así que esta tabla nace
    # con los cuatro puestos y sin estas dos líneas «la primera respuesta vale»
    # sería un comentario describiendo algo que no pasa: no hay política de
    # UPDATE para el rol de la aplicación, pero tampoco había por qué fiarlo a
    # eso solo.
    op.execute("REVOKE ALL ON user_survey FROM aerset_app")
    op.execute("GRANT SELECT, INSERT ON user_survey TO aerset_app")

    # ------------------------------------------------------------- la puerta --
    op.execute(_PLATFORM)
    # Concedida a nadie: solo la ejecuta el dueño, y el dueño la posee. Una
    # `SECURITY DEFINER` abierta a PUBLIC sobre esta tabla le serviría a quien
    # preguntara todo lo que ha contestado todo el mundo.
    op.execute(f"REVOKE ALL ON FUNCTION {_PLATFORM_SIGNATURE} FROM PUBLIC")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_PLATFORM_SIGNATURE}")
    # Políticas e índices se van con la tabla.
    op.drop_table("user_survey")
