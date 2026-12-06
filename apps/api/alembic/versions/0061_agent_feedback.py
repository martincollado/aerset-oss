# SPDX-License-Identifier: AGPL-3.0-or-later
"""El pulgar de cada respuesta, y la cascada que borra una conversación (#103, #139).

## Renombrar no está aquí, y eso es la mitad de la issue #139

`agent_sessions.title` **ya existe** desde la 0023 y `aerset_app` ya tiene
`UPDATE` sobre la tabla. Renombrar no necesitaba ni una columna ni un permiso:
necesitaba un endpoint. Esta migración no la toca.

## Lo que sí necesitaba base: dónde vive el feedback

`agent_messages` gana cuatro columnas y ninguna es telemetría. La decisión —
escrita entera en `CLAUDE.md` — es que **el feedback vive AQUÍ y además se manda
a LangSmith**, no al revés, por tres motivos que se leen mejor juntos:

  1. **LangSmith es opcional y está apagado en local.** Un pulgar que solo
     existe cuando hay un tercero configurado es un botón que no hace nada en
     un entorno entero, sin dar ningún error. Misma familia que el correo
     degradando a consola: la capacidad no puede depender del proveedor.
  2. **Una traza lleva el correo del operador** (ADR-017, decidido el
     2026-08-07). Revisar los pulgares abajo no puede exigir entrar en el sitio
     donde están las direcciones: en nuestra base el feedback se puede leer
     agregado, por tenant, sin abrir un fichero de datos personales.
  3. **Borrar una conversación tiene que llevarse su feedback**, y eso solo pasa
     si el feedback cuelga de la fila del mensaje. En LangSmith no hay forma de
     llevárselo: el SDK **no tiene `delete_run`** (comprobado en langsmith
     0.10.16: hay `delete_project`, `delete_feedback`, `delete_example`, y
     ningún borrado de una ejecución suelta).

`trace_run_id` es lo que une las dos mitades: el identificador de la ejecución
raíz que abrimos por turno, que es a lo que se engancha la puntuación en
LangSmith y lo que permite abrir la traza entera desde un pulgar abajo. Es
`NULL` cuando el turno no se trazó —local, o el proveedor caído—, y eso NO
impide votar: se guarda igual y no se manda a ninguna parte.

`feedback_user_id` no es adorno: una conversación es del TENANT y `GET
/sessions` la enseña a todos sus miembros, así que dos personas pueden votar la
misma respuesta. **Un voto por respuesta, gana el último**, y queda escrito
quién y cuándo para que un cambio de voto se vea en vez de ser un misterio. Una
tabla aparte con un voto por persona se descartó: el pulgar dice si NUESTRA
respuesta sirvió, no qué opina cada miembro, y una tabla nueva es una superficie
de RLS más que mantener por un dato que se lee agregado.

El `CHECK` deja fuera lo que no tiene sentido: solo se vota una respuesta del
modelo. Una pregunta del operador no se puntúa.

## Y la cascada, que es de la #139

Borrar una conversación es un **borrado duro** y sus mensajes se van por
`ON DELETE CASCADE`. La issue avisa de la trampa correcta: **una cascada IGNORA
la RLS** (medido en la 0039). Aquí la frontera la pone la consulta —
`DELETE ... WHERE id = :id AND tenant_id = :t`—, así que quien borra solo puede
alcanzar su propia sesión.

Lo que esa frontera NO cubría era el estado imposible: la clave foránea iba
`session_id → agent_sessions.id` **a secas**, así que un mensaje con el
`tenant_id` de A colgando de la sesión de B era representable, y borrar la
sesión de B se habría llevado por delante la fila de A sin pasar por ninguna
política. Hoy no ocurre —la ruta resuelve la sesión bajo RLS antes de insertar—
pero eso es una propiedad del código de Python, no de la base. Con la clave
compuesta `(session_id, tenant_id)` el estado deja de ser representable, y la
cascada no puede cruzar la frontera aunque alguien se equivoque arriba.

## Permisos

`agent_messages` tiene `SELECT, INSERT, UPDATE, DELETE` de TABLA para
`aerset_app` desde la 0023, así que las columnas nuevas heredan el permiso y
no hace falta un `GRANT` por columna como en la 0053 — ahí el permiso era por
columna y una columna nueva no hereda de una lista cerrada. Comprobado con
`information_schema.column_privileges` después de aplicarla.

## Dónde se leen los pulgares abajo, y por qué la puerta es tan estrecha

«Feedback que nadie lee es peor que no pedirlo» (issue #103), así que hay una
pantalla en el panel de negocio. Eso significa una lectura ENTRE TENANTS de la
tabla más sensible del producto, y aquí es donde la 0052 manda: el dueño está
atado por `FORCE`, así que sin una política suya la consulta devolvería **cero
filas y ningún error**. Se añade la política `TO` el rol dueño y la función
`app_platform_agent_feedback()`, con el mismo molde que las diecisiete que ya
existen (interruptor que hay que encender, `search_path` vacío, `REVOKE ALL`
para que `aerset_app` no la pueda llamar).

**La función solo devuelve filas VOTADAS, y esa restricción es la puerta.** No
es un filtro por comodidad: es lo que impide que exista un camino para pasearse
por las conversaciones de un cliente. Alguien que pulsa un pulgar en una
respuesta nos está enseñando ESA respuesta; no nos ha dado el hilo. Por eso
devuelve el turno —la pregunta que lo provocó y la respuesta que se votó— y
nada más de la conversación: sin el resto de mensajes, sin poder listar
sesiones, y sin forma de llegar a un hilo que nadie ha votado.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0061"
# La 0060 la escribe otra oleada (issue #151). Esta va detrás.
down_revision = "0060"
branch_labels = None
depends_on = None


#: El molde de la 0052, copiado y no importado — igual que hizo la 0054, y por
#: el mismo motivo: una migración aplicada no se puede reescribir desde otra, así
#: que compartir el ayudante ataría el pasado al presente. El nombre del rol se
#: resuelve con `current_user` porque Alembic corre como el dueño por
#: construcción; un literal `aerset` se rompería en silencio en un entorno
#: donde el rol se llame de otra forma.
_POLITICA = """
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY agent_messages_platform_select ON public.agent_messages '
        'FOR SELECT TO %I USING (public.app_platform_read())',
        current_user
    );
END
$do$
"""

_FUNCION_FIRMA = "app_platform_agent_feedback()"

#: El turno votado y nada más. Ver la cabecera: `feedback_useful IS NOT NULL` no
#: es un filtro de conveniencia, es la anchura de la puerta.
#:
#: La pregunta se busca con un `LATERAL` hacia atrás y desempatando por `id`
#: además de por `created_at`, porque las dos filas de un turno se escriben en la
#: MISMA transacción y `now()` les da la misma marca al microsegundo — la trampa
#: de la issue #76, aquí otra vez. Sin el desempate, la «pregunta» de un turno
#: podría salir siendo la del turno siguiente.
_FUNCION = """
CREATE FUNCTION app_platform_agent_feedback()
RETURNS TABLE (
    message_id uuid,
    session_id uuid,
    tenant_id text,
    useful boolean,
    comment text,
    voted_by text,
    voted_at timestamptz,
    trace_run_id uuid,
    question text,
    answer text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT m.id, m.session_id, m.tenant_id,
               m.feedback_useful, m.feedback_comment,
               m.feedback_user_id, m.feedback_at, m.trace_run_id,
               p.content, m.content
          FROM public.agent_messages m
          LEFT JOIN LATERAL (
              SELECT q.content
                FROM public.agent_messages q
               WHERE q.session_id = m.session_id
                 AND q.role = 'user'
                 AND (q.created_at, q.id) < (m.created_at, m.id)
               ORDER BY q.created_at DESC, q.id DESC
               LIMIT 1
          ) p ON true
         WHERE m.feedback_useful IS NOT NULL;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


def upgrade() -> None:
    # --- El pulgar ----------------------------------------------------------
    op.add_column("agent_messages", sa.Column("feedback_useful", sa.Boolean()))
    op.add_column("agent_messages", sa.Column("feedback_comment", sa.Text()))
    op.add_column("agent_messages", sa.Column("feedback_user_id", sa.Text()))
    op.add_column("agent_messages", sa.Column("feedback_at", sa.DateTime(timezone=True)))
    # La ejecución raíz de LangSmith de ese turno. Ver la cabecera: es lo que
    # engancha el pulgar con la traza, y `NULL` significa «este turno no se
    # trazó», que no impide votar.
    op.add_column("agent_messages", sa.Column("trace_run_id", UUID(as_uuid=True)))

    op.create_check_constraint(
        "agent_messages_feedback_solo_del_modelo",
        "agent_messages",
        "feedback_useful IS NULL OR role = 'model'",
    )

    # El índice existe para UNA consulta: los pulgares abajo, los más recientes
    # primero. Parcial, porque la inmensa mayoría de las filas no llevan voto y
    # un índice sobre todas ellas sería pagar por lo que nadie consulta.
    op.execute(
        "CREATE INDEX idx_agent_messages_feedback ON agent_messages "
        "(feedback_at DESC) WHERE feedback_useful IS NOT NULL"
    )

    # --- La cascada, atada al tenant ---------------------------------------
    op.create_unique_constraint(
        "agent_sessions_id_tenant_key", "agent_sessions", ["id", "tenant_id"]
    )
    op.drop_constraint("agent_messages_session_id_fkey", "agent_messages", type_="foreignkey")
    op.create_foreign_key(
        "agent_messages_session_fkey",
        "agent_messages",
        "agent_sessions",
        ["session_id", "tenant_id"],
        ["id", "tenant_id"],
        ondelete="CASCADE",
    )

    # --- La puerta del panel ------------------------------------------------
    op.execute(_POLITICA)
    op.execute(_FUNCION)
    # Sin GRANT a nadie: solo el dueño de la función la ejecuta, que es el rol
    # con el que conectan el panel y el worker. `aerset_app` se queda fuera.
    op.execute(f"REVOKE ALL ON FUNCTION {_FUNCION_FIRMA} FROM PUBLIC")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_FUNCION_FIRMA}")
    op.execute("DROP POLICY IF EXISTS agent_messages_platform_select ON public.agent_messages")

    op.drop_constraint("agent_messages_session_fkey", "agent_messages", type_="foreignkey")
    op.create_foreign_key(
        "agent_messages_session_id_fkey",
        "agent_messages",
        "agent_sessions",
        ["session_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint("agent_sessions_id_tenant_key", "agent_sessions", type_="unique")

    op.execute("DROP INDEX IF EXISTS idx_agent_messages_feedback")
    op.drop_constraint("agent_messages_feedback_solo_del_modelo", "agent_messages", type_="check")
    for columna in (
        "trace_run_id",
        "feedback_at",
        "feedback_user_id",
        "feedback_comment",
        "feedback_useful",
    ):
        op.drop_column("agent_messages", columna)
