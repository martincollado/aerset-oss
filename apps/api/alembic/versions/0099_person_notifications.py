# SPDX-License-Identifier: AGPL-3.0-or-later
"""Un aviso puede ser de una PERSONA, no solo de un estudio (#231, desbloqueo de F3).

`notifications` (0013) es, y sigue siendo, una tabla del ESTUDIO: sus tres tipos
—`DOCUMENT_EXPIRY` (un documento del estudio caduca), `TRIAL_ENDING` y
`PAYMENT_FAILED` (la suscripción y el pago del estudio)— son todos intrínsecos a
un tenant, su frontera es `tenant_id` y su columna es `NOT NULL`. Eso no es un
defecto que arreglar: es lo correcto para lo que hay dentro.

Lo que no cabe ahí es un aviso que es de una PERSONA. La bolsa de empleo (#231)
lo dejó medido y bloqueado: **una alerta de empleo (`job_alerts`, F3) va a un
piloto que quizá ni tiene el estudio activo**, así que no hay `tenant_id` natural
del que colgarla, y el índice único `(tenant_id, dedupe_key)` de la 0013 la
rechazaría de plano. El dossier §6.2 escribió la disyuntiva y dijo, con todas las
letras, «hay que resolverla antes de F3, no dentro de ella». Esto es esa
resolución.

## Las tres salidas, medidas antes de elegir (la disciplina de la casa)

**(a) `notifications.tenant_id` a NULLABLE + una segunda columna `user_id`** —la
variante de `agent_sessions` (0076) que lleva las dos fronteras—. Se descartó, y
no por el trabajo: fabrica una unión discriminada sobre una tabla donde el 100 %
de las filas existentes y los TRES tipos viven en el lado del tenant. Cuesta un
`CHECK` de exclusividad (uno de los dos, nunca los dos), PARTIR el índice único
en dos parciales —porque con `tenant_id` NULL dos avisos de persona con el mismo
`dedupe_key` NO deduplican, los NULL son distintos en un UNIQUE—, PARTIR la
política, y deja el `user_id` en la tabla más leída del producto con el riesgo de
que un lector viejo (`WHERE tenant_id = …`) tape o cruce fronteras. Es pagar
estructura por mezclar dos cosas que no comparten ni una fila.

**(b) Una tabla APARTE, elegida.** `user_notifications`, tercera clase de dato
—frontera del autor, `app_current_user()`, sin `tenant_id`—, exactamente
`support_tickets` (0054), `user_survey` (#177) y `community_profile`. Es ADITIVA:
no toca ni una línea de los lectores de `notifications`, ni el contador de
no-leídas, ni el correo. El aviso de estudio y el de persona son dos tablas y dos
contadores que la API suma, no una tabla con una bandera.

**(c) Colgar el aviso de persona de un tenant «de conveniencia».** Es lo que la
bolsa RECHAZÓ y lo que #195 rechazó para `usage_events`: inventa una pertenencia
(¿qué tenant, si tiene dos? ¿cuál, si no tiene ninguno activo?) y, peor, la
política de `notifications` enseña un aviso a CUALQUIER miembro del tenant, así
que «avísame de rodajes en Cantabria» —la búsqueda de empleo de una persona— la
leería su jefe. Cero migración y una fuga de privacidad.

## Quién lee y quién ESCRIBE esta tabla, enumerado aquí porque es la regla

Encender RLS sin enumerar los caminos es el fallo que no da error. Son tres y
ninguno más:

| Camino | Cómo entra |
|---|---|
| Estudio/panel del piloto: mis avisos y el contador | rol app, `app.user_id` puesto, política de autor |
| Marcar uno leído | idem, `UPDATE` con la misma política |
| El worker escribe un aviso (el barrido de F3) | rol dueño, por `app_platform_notify_user()` |

**El rol de la aplicación NO puede INSERT ni DELETE.** Una persona no se fabrica
sus propios avisos ni los borra: los escribe la plataforma EN SU NOMBRE (hoy solo
lo hará el barrido de alertas de empleo; mañana, quien añada su función aquí, que
es justo lo que se quiere que cueste). Hace falta el REVOKE explícito: la 0026
dejó un `ALTER DEFAULT PRIVILEGES … GRANT SELECT, INSERT, UPDATE, DELETE`, así
que la tabla nace con los cuatro. Se conservan `SELECT` (leer los míos) y
`UPDATE` (marcar leído), y se quitan `INSERT` y `DELETE`. Enumerar lo que se
quiere no quita lo que ya se tiene.

## La puerta del worker, y la TRAMPA DEL `FORCE` (decimotercera vez en el repo)

`user_notifications` es `FORCE`, y el worker se conecta como el rol DUEÑO (ver
`worker/settings.py`). `FORCE` ata al dueño, y en stg y en pro ese dueño no es
superusuario: un `INSERT` directo del worker casaría con la política de autor
—`user_id = app_current_user()`, y el worker no ES esa persona— y sería
rechazado. Así que el único camino de escritura es `app_platform_notify_user()`,
`SECURITY DEFINER` que ENCIENDE `app.platform` y cuya política de INSERT es
`WITH CHECK (app_platform_read())`, el interruptor de la 0052. Sin encenderlo,
`app_platform_read()` es `false`, el `WITH CHECK` falla y PostgreSQL contesta
`new row violates row-level security policy` —RUIDOSO, que es el lado bueno: un
`INSERT` no falla en silencio como sí lo hace un `SELECT` bajo `FORCE`—. Lo fija
`test_user_notifications_rls.py` con el rol dueño-ordinario, clonando la función
sin el interruptor para verla REVENTAR, que es lo único que demuestra que el
interruptor carga el peso.

## Cómo esto DESBLOQUEA F3 (el esqueleto, para la siguiente oleada)

`job_alert_sweep` (worker, forma de `document_expiry`) leerá `job_alerts` y los
anuncios nuevos y, por cada casamiento, llamará a
`app_platform_notify_user(user_id, 'JOB_ALERT', 'INFO', título, cuerpo, href,
'job:'||posting_id)`. La función devuelve **1 si escribió y 0 si el índice único
`(user_id, dedupe_key)` ya la tenía** (por qué un recuento y no el `id`, y por
qué el índice y no `ON CONFLICT`, abajo), y **solo el 1 gana correo** —a la
dirección de la PERSONA, no a la del dueño del tenant como `recipients.py`—,
misma regla que `document_expiry`. La API del piloto lee sus avisos con
`set_user_context(principal.user_id)` (no necesita tenant activo: la frontera es
`app.user_id`), y el contador de no-leídas de la campana suma dos consultas —los
de estudio de `notifications` y los suyos de `user_notifications`—, cada una
exacta en su tabla. Nada de eso entra aquí: aquí está el HUECO donde encaja.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0099"
down_revision = "0098"
branch_labels = None
depends_on = None


#: La puerta del worker: encender el interruptor, insertar idempotente, dejarlo
#: como estaba. Mismo patrón que las `app_platform_*` de la 0052/0054, y como
#: ellas cerrada a PUBLIC.
#:
#: **Devuelve un RECUENTO (0 o 1) y escribe con un INSERT PELADO — ni `RETURNING`
#: ni `ON CONFLICT`—, y las dos ausencias están MEDIDAS el 2026-08-24.** La tabla
#: es `FORCE` y su única política de SELECT es la del autor
#: (`user_id = app_current_user()`). Quien escribe es la plataforma, NO esa
#: persona, así que `app.user_id` no está puesto y la fila es INVISIBLE bajo esa
#: política. Las dos formas idiomáticas de la casa tropiezan con eso:
#:   · `RETURNING id` obliga a que la fila recién escrita sea visible → revienta.
#:   · `ON CONFLICT (user_id, dedupe_key) DO NOTHING` necesita LEER el árbitro del
#:     conflicto → también revienta con «new row violates row-level security
#:     policy», aunque el `WITH CHECK` pase.
#: La salida es que **el escritor de plataforma nunca LEE**: un INSERT pelado (que
#: sí pasa con solo el `WITH CHECK`) y la idempotencia por el ÍNDICE, capturando
#: `unique_violation` — el propio constraint dice «ya estaba» sin que nadie tenga
#: que mirar. Así `user_notifications` no necesita NINGUNA puerta de lectura de
#: plataforma: el panel no mira los avisos de una persona, y no haberla es una
#: fuga menos. El que llama manda correo cuando el recuento es 1, igual que
#: `document_expiry` con su `RETURNING`.
_NOTIFY_FUNCTION = """
CREATE FUNCTION app_platform_notify_user(
    p_user_id text,
    p_kind text,
    p_severity text,
    p_title text,
    p_body text,
    p_href text,
    p_dedupe_key text
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    escritas integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    BEGIN
        INSERT INTO public.user_notifications
            (user_id, kind, severity, title, body, href, dedupe_key)
        VALUES (
            p_user_id, p_kind, coalesce(nullif(p_severity, ''), 'INFO'),
            p_title, p_body, p_href, p_dedupe_key
        );
        escritas := 1;
    EXCEPTION WHEN unique_violation THEN
        -- Ya había un aviso para (persona, asunto): el índice lo dice sin que
        -- haya que leer la fila, que es justo lo que la RLS del autor no deja.
        escritas := 0;
    END;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN escritas;
END
$$
"""


#: La política de INSERT tras el interruptor de la 0052, pero SIN `TO <dueño>`, y
#: la diferencia con la 0054 está medida, no copiada.
#:
#: En la 0054 la política de plataforma va `TO %I` para separarla de la política
#: de INSERT del propio usuario (un `support_message` con `sender='user'`): sin el
#: rol, las dos se sumarían con OR y el rol de la aplicación podría colar un
#: mensaje «de soporte» encendiendo el interruptor. **Aquí no hay política de
#: INSERT del usuario que separar** —una persona no se fabrica sus avisos— así que
#: el único INSERT es este. Y quien excluye al rol de la aplicación NO es el rol
#: de la política sino el REVOKE de más abajo: sin privilegio de INSERT, PostgreSQL
#: le corta el paso ANTES de mirar ninguna política, encienda lo que encienda.
#:
#: Además, `TO <dueño>` haría este trampa INVERIFICABLE: medido el 2026-08-24, una
#: política `TO aerset` de INSERT/`WITH CHECK` **no alcanza a un rol MIEMBRO del
#: dueño** aunque sí lo haga la de SELECT (una asimetría real de PostgreSQL entre
#: `USING` y `WITH CHECK`), y el rol dueño-ordinario de la sonda es justo un
#: miembro. En producción el worker se conecta COMO el dueño, así que el punto es
#: discutible allí; aquí lo que importa es que el interruptor se pueda ver cargar
#: el peso, y con `TO <dueño>` no se podría. El guardia es el interruptor + el
#: REVOKE, no el rol de la política.
_PLATFORM_INSERT_POLICY = (
    "CREATE POLICY user_notifications_platform_insert ON public.user_notifications "
    "FOR INSERT WITH CHECK (public.app_platform_read())"
)


def upgrade() -> None:
    op.create_table(
        "user_notifications",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # CASCADE, al revés que `support_tickets.user_id` (SET NULL): un ticket
        # es material de producto que el panel conserva sin autor; un aviso es
        # de la persona y solo de ella, así que cuando la cuenta se va, se va.
        # `app_delete_account()` no necesita tocar nada por esto.
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # Mismos anchos y tipos que `notifications` (0013), porque un aviso es un
        # aviso: lo único que cambia es de quién es.
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False, server_default="INFO"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text()),
        sa.Column("href", sa.String(300)),
        sa.Column("dedupe_key", sa.String(200), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        # Un aviso por (persona, asunto): un barrido diario no puede apilar. Con
        # `user_id` NOT NULL este UNIQUE deduplica de verdad, que es justo lo que
        # NO haría un `(tenant_id, dedupe_key)` con `tenant_id` nullable.
        sa.UniqueConstraint("user_id", "dedupe_key", name="uq_user_notifications_dedupe"),
    )
    op.create_index("ix_user_notifications_unread", "user_notifications", ["user_id", "read_at"])

    # --- La frontera, en la BASE ---------------------------------------------
    #
    # Sin `app.user_id` puesto, `app_current_user()` es NULL, `NULL = NULL` es
    # NULL y no casa ninguna fila: cero filas, sin error. Falla cerrado.
    op.execute("ALTER TABLE user_notifications ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_notifications FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY user_notifications_propios ON user_notifications FOR SELECT "
        "USING (user_id = app_current_user())"
    )
    # El `WITH CHECK` repite la condición: impide que un `UPDATE` (marcar leído)
    # regale el aviso a otra persona cambiándole el `user_id`.
    op.execute(
        "CREATE POLICY user_notifications_marcar ON user_notifications FOR UPDATE "
        "USING (user_id = app_current_user()) "
        "WITH CHECK (user_id = app_current_user())"
    )

    # --- Permisos del rol de la aplicación -----------------------------------
    #
    # HACE FALTA EL REVOKE EXPLÍCITO (la 0026 concede los cuatro por defecto). La
    # persona LEE los suyos y MARCA leído; no INSERTA (los escribe la plataforma)
    # ni BORRA. Y no se usa revoke por columna: sobre una tabla que conserva el
    # UPDATE de tabla, `REVOKE UPDATE (col)` corre sin error y sin efecto (la
    # lección de la 0029). Se quitan los comandos enteros que no se quieren.
    op.execute("REVOKE INSERT, DELETE ON user_notifications FROM aerset_app")
    op.execute("GRANT SELECT, UPDATE ON user_notifications TO aerset_app")

    # --- La puerta del worker ------------------------------------------------
    #
    # Con FORCE el dueño queda dentro de la política, y en stg/pro no es
    # superusuario: el único INSERT que casa es el de la definidora con el
    # interruptor encendido. El rol de la aplicación no puede usarla porque no
    # tiene el privilegio de INSERT (REVOKE de arriba), no por el rol de la
    # política — ver la cabecera de `_PLATFORM_INSERT_POLICY`.
    op.execute(_PLATFORM_INSERT_POLICY)
    op.execute(_NOTIFY_FUNCTION)
    # PostgreSQL da EXECUTE a PUBLIC por defecto, y una SECURITY DEFINER abierta a
    # PUBLIC es una puerta para escribirle a cualquiera en su campana.
    op.execute(
        "REVOKE ALL ON FUNCTION app_platform_notify_user"
        "(text, text, text, text, text, text, text) FROM PUBLIC"
    )


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION IF EXISTS app_platform_notify_user(text, text, text, text, text, text, text)"
    )
    # Las políticas y el índice se van con la tabla.
    op.drop_table("user_notifications")
