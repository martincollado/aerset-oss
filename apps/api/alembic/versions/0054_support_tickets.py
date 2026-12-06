# SPDX-License-Identifier: AGPL-3.0-or-later
"""Soporte: que alguien pueda contarnos que algo no funciona.

Hoy no hay ninguna forma de que un usuario cuente un problema o pida una mejora.
En beta cerrada eso significa que el mejor material de producto que existe se
está perdiendo. Se monta propio —tabla nuestra, formulario en el estudio y
bandeja en el panel— en vez de un widget de terceros: el soporte es contexto de
producto y queda al lado del usuario que lo pide, sin otro proveedor y sin datos
de clientes fuera.

## Un ticket es de un USUARIO, no de un tenant

Es la TERCERA clase de dato que describe la 0029, la misma que los spots y
`community_profile`: sin `tenant_id`, con la frontera en el autor y
`app_current_user()` en vez de `app_current_tenant()`.

Y aquí es lo correcto por una razón concreta, no por parecido: quien escribe
«esto no me deja guardar» es una persona. Colgarlo del tenant haría que un
compañero de organización leyera lo que otro nos contó —incluido «creo que me
estáis cobrando de más»—, y haría que el ticket de alguien con tres
organizaciones apareciera o desapareciera según cuál tuviera activa al abrirlo.

**Por eso este esquema NO tiene una columna `tenant_id`.** En este repositorio
esa palabra significa «frontera de RLS», y una columna con ese nombre y sin
política detrás es exactamente la forma que tiene la trampa que ya mordió cuatro
veces. El plan sí se guarda —congelado, ver abajo— y quién es esa persona en qué
organización se resuelve desde el panel, que ya tiene la ficha de usuario.

## El contexto va CONGELADO, como el veredicto de un spot

`plan`, `path` y `environment` se escriben al abrir el ticket y no se vuelven a
tocar. Sirven para no tener que preguntar «¿qué plan tienes?» ni «¿desde dónde lo
hacías?», y sirven precisamente porque son lo que había ENTONCES: alguien que
escribe desde FREE y mejora de plan al día siguiente nos contó un problema de
FREE.

**Y no hay columna de versión, aunque la issue la pedía.** Este repositorio no
tiene hoy una versión que se mueva: `pyproject.toml` dice `0.1.0` desde el primer
commit y la etiqueta de la imagen no llega al proceso. Una constante repetida en
todas las filas no es contexto, es ruido con pinta de dato. Lo que sí distingue
dos tickets es el entorno —`local`, `stg`, `pro`, que la API ya lee del
ConfigMap— y eso es lo que se guarda. El día que una versión de release llegue al
proceso, tendrá su columna y su migración.

## Quién lee esta tabla, enumerado aquí porque es la regla

Encender RLS sin enumerar los caminos que leen la tabla es el fallo que no da
error: deja de aparecer algo, en silencio. Los caminos son cuatro y ninguno más:

| Camino | Cómo entra |
|---|---|
| Estudio: mis tickets y mi hilo | rol de la aplicación, `app.user_id` puesto |
| Estudio: abrir ticket / responder | idem, INSERT con la política de autoría |
| Panel: la bandeja y el detalle | rol dueño, por `app_platform_support_*()` |
| Panel: contestar y cerrar | rol dueño, por `app_platform_reply_ticket()` / `…_set_ticket_status()` |

El worker NO lee esta tabla. El aviso por correo lo manda el panel en el mismo
gesto de contestar, así que no hay un quinto camino que se pueda olvidar. Si
mañana un trabajo programado quiere avisar de tickets sin respuesta, tendrá que
añadir su función aquí — que es justo lo que se quiere que cueste.

## Lo que el rol de la aplicación NO puede hacer

Ni `UPDATE` ni `DELETE`, en ninguna de las dos tablas, y hace falta un REVOKE
EXPLÍCITO: la 0026 dejó un `ALTER DEFAULT PRIVILEGES … GRANT SELECT, INSERT,
UPDATE, DELETE ON TABLES`, así que toda tabla nueva nace con los cuatro puestos.
Enumerar lo que se quiere no quita lo que ya se tiene.

Las consecuencias son las que se buscan:

- **El estado lo mueve el panel y solo el panel.** Un fallo en cualquier endpoint
  del estudio no puede marcar como resuelto lo que no lo está.
- **La voz de soporte no se puede falsificar.** La política de INSERT de
  `support_messages` exige `sender = 'user'`, así que el rol de la aplicación no
  puede escribir un mensaje que en pantalla parezca nuestro.
- **Un hilo no se reescribe.** Sin UPDATE ni DELETE, lo que se dijo queda dicho.
  Un registro de soporte que se puede editar después no es un registro.

## `updated_at` no existe, y es a propósito

La tentación era bumpearlo cada vez que llega un mensaje. Eso obligaría a dar
UPDATE sobre `support_tickets` al rol de la aplicación —el permiso justo que esta
migración quita— para mantener una columna derivada. La actividad del hilo se
calcula donde se pinta, con un `max(created_at)` sobre los mensajes, que es un
dato que no puede mentir porque no se guarda dos veces.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def _policy(table: str, cmd: str) -> str:
    """Una política del PANEL: atada al rol dueño y tras el interruptor de 0052.

    Copiada de la 0052 en vez de importada. Una migración no importa de otra —
    la anterior puede reescribirse o retirarse y esta seguiría teniendo que
    aplicarse igual sobre una base que ya la ejecutó.

    El nombre del rol se resuelve con `current_user` y no se escribe: Alembic
    corre con `ADMIN_DATABASE_URL`, así que es el dueño por construcción, y un
    literal `aerset` se rompería en silencio el día que el rol se llame de
    otra forma.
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
        'CREATE POLICY {table}_platform_{suffix} ON public.{table} '
        'FOR {cmd} TO %I {check}',
        current_user
    );
END
$do$
"""


# --- Las funciones que son la ÚNICA puerta del panel -------------------------
#
# Mismo patrón que la 0052: encender el interruptor, consultar y dejarlo como
# estaba. `set_config(..., true)` es local a la transacción, así que no puede
# quedarse encendido en una conexión del pool; restaurarlo además evita que la
# SIGUIENTE consulta de la misma transacción vea de más por haber llamado antes
# a una de estas.
#
# `RETURNS SETOF <tabla>` en las lecturas por lo mismo que allí: la proyección de
# columnas se queda en el servicio que pinta la pantalla, y añadir un campo a la
# bandeja no obliga a escribir una migración.
_FUNCTIONS = [
    (
        "app_platform_support_tickets()",
        """
CREATE FUNCTION app_platform_support_tickets()
RETURNS SETOF public.support_tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.support_tickets;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    (
        "app_platform_support_messages()",
        """
CREATE FUNCTION app_platform_support_messages()
RETURNS SETOF public.support_messages
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.support_messages;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    # Contestar. Escribe el mensaje y mueve el estado en la MISMA transacción:
    # una respuesta que se guarda y deja el ticket en «nuevo» reaparece mañana
    # en la bandeja como si nadie la hubiera mirado.
    #
    # Devuelve el `user_id` del autor —como `app_platform_set_spot_verification`
    # devuelve `created_by`— porque quien llama necesita a quién avisar. Un NULL
    # significa «ese ticket no existe», y eso tiene que poder distinguirse de
    # «existe y su autor borró la cuenta»: por eso quien llama comprueba antes
    # con `app_platform_support_tickets()`, y esta función se limita a decir si
    # escribió.
    (
        "app_platform_reply_ticket(uuid, text, text, text)",
        """
CREATE FUNCTION app_platform_reply_ticket(
    p_ticket uuid,
    p_body text,
    p_author text,
    p_status text DEFAULT ''
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    escritos integer;
    destino text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    INSERT INTO public.support_messages (ticket_id, sender, body, author_email)
    SELECT t.id, 'staff', p_body, nullif(p_author, '')
      FROM public.support_tickets t
     WHERE t.id = p_ticket;
    GET DIAGNOSTICS escritos = ROW_COUNT;

    IF escritos > 0 THEN
        -- Sin estado explícito, contestar saca el ticket de la bandeja de
        -- entrada y lo pone en curso. Un `resolved` al que se le contesta NO
        -- se reabre solo: si soporte quiere reabrirlo, lo dice.
        destino := nullif(p_status, '');
        UPDATE public.support_tickets
           SET status = coalesce(
                   destino,
                   CASE WHEN status = 'new' THEN 'in_progress' ELSE status END
               )
         WHERE id = p_ticket;
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN escritos;
END
$$
""",
    ),
    # Cerrar o reabrir sin escribir nada. Devuelve las filas tocadas: un botón
    # que casa con cero filas y responde «hecho» es el fallo, no el efecto
    # secundario (misma lección que la 0021).
    (
        "app_platform_set_ticket_status(uuid, text)",
        """
CREATE FUNCTION app_platform_set_ticket_status(p_ticket uuid, p_status text)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    tocadas integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    UPDATE public.support_tickets SET status = p_status WHERE id = p_ticket;
    GET DIAGNOSTICS tocadas = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN tocadas;
END
$$
""",
    ),
]


def upgrade() -> None:
    # ---------------------------------------------------------------- tickets --
    op.create_table(
        "support_tickets",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # SET NULL y no CASCADE, igual que `catalog_proposals` (0044): lo que
        # alguien nos contó sigue valiendo cuando esa persona se va, y con el
        # autor a NULL la política `user_id = app_current_user()` no casa con
        # nadie — el ticket huérfano queda visible solo desde el panel, que es
        # donde tiene que quedar.
        sa.Column(
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("subject", sa.Text(), nullable=False),
        # problema · mejora · pregunta. Ver `aerset_domain.support`.
        sa.Column("kind", sa.String(16), nullable=False),
        # new · in_progress · resolved
        sa.Column("status", sa.String(16), nullable=False, server_default="new"),
        # --- El contexto congelado (ver la cabecera) -----------------------------
        sa.Column("plan", sa.String(16)),
        sa.Column("path", sa.Text()),
        sa.Column("environment", sa.String(16)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "status IN ('new', 'in_progress', 'resolved')", name="ck_support_tickets_estado"
        ),
        sa.CheckConstraint(
            "kind IN ('problema', 'mejora', 'pregunta')", name="ck_support_tickets_tipo"
        ),
    )
    # Lo que pide el estudio: los míos, los más nuevos primero.
    op.create_index("ix_support_tickets_autor", "support_tickets", ["user_id", "created_at"])
    # Lo que pide el panel: la cola por estado.
    op.create_index("ix_support_tickets_cola", "support_tickets", ["status", "created_at"])

    # Un doble clic no es un ticket nuevo.
    #
    # Acotado a `status = 'new'` a propósito: mientras nadie lo haya mirado, dos
    # tickets con el mismo asunto de la misma persona son el mismo ticket. En
    # cuanto pasa a `in_progress` o se resuelve, volver a escribir sobre lo mismo
    # es legítimo —normalmente es «sigue pasando»— y el índice deja de morder.
    op.execute("""
        CREATE UNIQUE INDEX ux_support_tickets_doble_envio
            ON support_tickets (user_id, lower(subject))
         WHERE status = 'new'
    """)

    # --------------------------------------------------------------- mensajes --
    op.create_table(
        "support_messages",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # CASCADE aquí sí: un mensaje fuera de su hilo no significa nada. Y el
        # hilo no se borra nunca (no hay DELETE para nadie salvo el dueño), así
        # que en la práctica esto solo se ejerce en las pruebas.
        sa.Column(
            "ticket_id",
            UUID(as_uuid=True),
            sa.ForeignKey("support_tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # user · staff. Ver la cabecera de `aerset_domain.support`: soporte no
        # firma con una cuenta del producto.
        sa.Column("sender", sa.String(8), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        # Quién contestó, cuando contestó soporte. NULL en los mensajes del
        # usuario, donde el autor ya lo dice el ticket.
        sa.Column("author_email", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("sender IN ('user', 'staff')", name="ck_support_messages_remitente"),
    )
    # `id` en el índice y en todo `ORDER BY` de este hilo, y no por gusto.
    #
    # `now()` es la marca de la TRANSACCIÓN: abrir un ticket escribe la fila y su
    # primer mensaje a la vez, así que empatan al microsegundo. Un empate no
    # tiene orden, y el que salga lo decide el plan de consulta — que es como el
    # asistente acabó leyendo «respuesta, pregunta» (ver CLAUDE.md). `uuidv7()`
    # se genera por fila, así que desempata por inserción real.
    op.create_index(
        "ix_support_messages_hilo", "support_messages", ["ticket_id", "created_at", "id"]
    )

    # ------------------------------------------------------------------- RLS ---
    #
    # La frontera es el AUTOR. Sin `app.user_id` puesto, `app_current_user()`
    # devuelve NULL, `NULL = NULL` es NULL y no casa ninguna fila: cero filas,
    # sin error. Falla cerrado, que es lo que se quiere en una tabla donde la
    # gente cuenta cosas que no le contaría a nadie más.
    op.execute("ALTER TABLE support_tickets ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE support_tickets FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY support_tickets_propios ON support_tickets FOR SELECT
        USING (user_id = app_current_user())
    """)
    op.execute("""
        CREATE POLICY support_tickets_alta ON support_tickets FOR INSERT
        WITH CHECK (user_id = app_current_user())
    """)

    op.execute("ALTER TABLE support_messages ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE support_messages FORCE ROW LEVEL SECURITY")
    # Los mensajes heredan la frontera de su hilo. El `EXISTS` se evalúa con los
    # permisos de quien consulta, así que la política del ticket también se
    # aplica dentro — la comprobación de autoría queda hecha dos veces, y las
    # dos dicen lo mismo.
    op.execute("""
        CREATE POLICY support_messages_propios ON support_messages FOR SELECT
        USING (EXISTS (
            SELECT 1 FROM support_tickets t
             WHERE t.id = support_messages.ticket_id
               AND t.user_id = app_current_user()
        ))
    """)
    # Y aquí está la propiedad que más importa de esta migración: se puede
    # escribir en el propio hilo, pero SOLO como `user`. Un fallo en el estudio
    # no puede fabricar un mensaje que en pantalla parezca de soporte.
    op.execute("""
        CREATE POLICY support_messages_alta ON support_messages FOR INSERT
        WITH CHECK (
            sender = 'user'
            AND EXISTS (
                SELECT 1 FROM support_tickets t
                 WHERE t.id = support_messages.ticket_id
                   AND t.user_id = app_current_user()
            )
        )
    """)

    # --------------------------------------------------- permisos del rol app --
    #
    # HACE FALTA EL REVOKE EXPLÍCITO: la 0026 dejó puesto un
    # `ALTER DEFAULT PRIVILEGES … GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES`,
    # así que estas dos tablas nacen con los cuatro concedidos. Un `GRANT SELECT,
    # INSERT` no resta nada — enumerar lo que se quiere no quita lo que ya se
    # tiene, y sin estas líneas todos los párrafos de arriba serían comentarios
    # describiendo algo que no pasa.
    #
    # Y NO se usa un revoke por columna en ninguna parte: sobre una tabla que
    # conserva el UPDATE de tabla, `REVOKE UPDATE (columna)` se ejecuta sin error
    # y sin efecto. Aquí se quita el UPDATE entero, que es la forma que funciona.
    for tabla in ("support_tickets", "support_messages"):
        op.execute(f"REVOKE UPDATE, DELETE ON {tabla} FROM aerset_app")
        op.execute(f"GRANT SELECT, INSERT ON {tabla} TO aerset_app")

    # ------------------------------------------------- la puerta del panel ----
    #
    # Con FORCE, el rol dueño también queda dentro de la política, y en stg y en
    # pro ese rol no es superusuario: sin esto la bandeja saldría vacía y sin dar
    # error. Es exactamente el fallo que la 0052 fue a arreglar en 26 tablas.
    for tabla in ("support_tickets", "support_messages"):
        op.execute(_policy(tabla, "SELECT"))
    op.execute(_policy("support_tickets", "UPDATE"))
    op.execute(_policy("support_messages", "INSERT"))

    for signature, body in _FUNCTIONS:
        op.execute(body)
        # PostgreSQL da EXECUTE a PUBLIC por defecto, y una SECURITY DEFINER
        # abierta a PUBLIC es una puerta al hilo de soporte de cualquiera.
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")


def downgrade() -> None:
    for signature, _ in reversed(_FUNCTIONS):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    # Las políticas y los índices se van con las tablas.
    op.drop_table("support_messages")
    op.drop_table("support_tickets")
