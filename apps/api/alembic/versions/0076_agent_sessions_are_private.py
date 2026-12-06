# SPDX-License-Identifier: AGPL-3.0-or-later
"""Una conversación es de QUIEN la tuvo, y se puede compartir con el estudio (#197).

`agent_sessions` nació sin columna de autor, así que su única frontera era
`tenant_id`. Mientras un tenant fue una persona, esa frontera y la del autor
eran la misma línea; **desde las invitaciones (#60) dejaron de serlo**, y
cualquier miembro podía listar, leer, renombrar y BORRAR las conversaciones de
sus compañeros. La cabecera de la 0023 dice lo que hay dentro: lo que alguien
preguntó sobre sus licencias, sus caducidades y sus huecos — o sea justo lo que
se le pregunta a un asistente **porque no se le quiere preguntar al jefe**.

Esto no era una puerta mal puesta y `RequireAdmin` no lo arreglaba: era una
frontera que no existía. Lo que se añade es la TERCERA CLASE DE DATO que este
repositorio ya tiene declarada — la del AUTOR, con `app.user_id` y
`app_current_user()` — la misma de los spots (0029), el perfil de comunidad,
las propuestas de catálogo (0044) y los tickets de soporte (0054).

## Las dos decisiones de producto, tomadas antes del SQL

**1. Privadas por defecto, con la opción de COMPARTIR una.** No «de la persona»
a secas —el cupo lo paga el estudio y un histórico de cómo se resolvió un
papeleo vale para el equipo— y no «del estudio» a secas —el dato es de los que
uno no enseña—. Las dos, con el defecto en privado: `shared_at IS NULL` es
privada, y compartir es un acto explícito de su autor, reversible poniéndola de
nuevo a `NULL`. Falla cerrado: olvidarse deja la conversación DENTRO.

**Compartir abre la LECTURA, nunca la escritura.** Un compañero lee el hilo
compartido, y puede puntuar una respuesta (el pulgar dice si NUESTRA respuesta
sirvió, que es de la casa); lo que no puede es continuarlo, renombrarlo ni
borrarlo. Continuar el hilo de otro metería sus preguntas dentro de una
conversación que no es suya y que él seguiría viendo como propia.

**2. Se borran TODAS las conversaciones de TODOS los entornos.** Las filas
anteriores no tienen autor y no se puede adivinar: atribuírselas al `owner`
sería inventar un dato, y dejarlas sin autor obligaría a una política con un
`created_by IS NULL OR …` que es exactamente el agujero que se está cerrando.
Se empieza de cero, que además es lo que permite que `created_by` nazca
`NOT NULL` sin default — ver más abajo, porque esa columna es el cinturón.

**Lo que NO se borra, y hay que decirlo en vez de dejarlo implícito: las trazas
de LangSmith.** El SDK no tiene borrado de una ejecución suelta (comprobado en
langsmith 0.10.16: hay `delete_project`, `delete_feedback`, `delete_dataset` y
`delete_example`, y ninguno de un run). Así que «empezamos de cero» es cierto
para NUESTRA base y no para el proveedor, donde lo que hay caduca con su
retención. Es la misma consecuencia que ya escribían `agent/tracing.py` y la
ruta de borrado, ahora con el borrado masivo delante.

## LA TRAMPA: `FORCE` ata al DUEÑO, y una migración corre como el dueño

Medido contra esta misma base el 2026-08-12, con un rol `NOSUPERUSER
NOBYPASSRLS` miembro del dueño (el local es superusuario y no sirve para ver
esto, igual que en `test_platform_cross_tenant.py`):

    select count(*) from agent_messages   →  0   (había 134)
    select count(*) from agent_sessions   →  0   (había 45)
    delete from agent_sessions            →  0 filas

O sea que **el `DELETE FROM agent_sessions` evidente se habría llevado CERO
filas y el despliegue habría salido en verde**, con el dueño creyendo que sus
conversaciones se borraron y las conversaciones intactas. `agent_sessions` no
tiene política de plataforma, así que encender `app.platform` tampoco ayuda.

Las cuatro salidas se midieron antes de elegir:

· **`TRUNCATE`**: la pista era buena y se comprobó en vez de darse por buena —
  la RLS se aplica a `SELECT`/`INSERT`/`UPDATE`/`DELETE` y `TRUNCATE` no es
  ninguna, así que vació las dos tablas bajo `FORCE` y sin contexto. **Pierde
  por una sola razón: no devuelve un recuento**, y lo que pide la issue es poder
  AFIRMAR cuántas filas se llevó. (De paso: `TRUNCATE agent_sessions` a secas
  falla por la clave foránea; habría que nombrar las dos o pedir `CASCADE`.)
· **`SET row_security = off`**: no vale y falla RUIDOSAMENTE, que es lo mejor
  que se puede decir de ella — `ERROR: query would be affected by row-level
  security policy for table "agent_sessions"`, con PostgreSQL apuntando él mismo
  a `ALTER TABLE NO FORCE`.
· **Añadir una política de plataforma a `agent_sessions`**: descartada, y no por
  pereza. Es exactamente la capacidad que la 0061 se negó a construir (ver el
  bloque siguiente): un camino para pasearse por las conversaciones de un
  cliente, creado para borrarlas una vez.
· **Levantar `FORCE` durante el borrado**: elegida. Es la que permite CONTAR la
  verdad y borrar con recuento, y su ventana es demostrablemente inobservable:
  `ALTER TABLE` toma un `ACCESS EXCLUSIVE` sobre la tabla, así que mientras dura
  nadie más puede ni leerla; `FORCE` solo ata al DUEÑO, y `aerset_app` no es
  el dueño ni miembro suyo, así que levantarlo no le abre nada a la aplicación
  ni un microsegundo; y todo va dentro de la transacción de Alembic, de modo que
  cualquier fallo devuelve `FORCE` a su sitio junto con lo demás.

**Y el cinturón no es ninguna de esas cuatro: es `created_by ... NOT NULL`.**
`ALTER TABLE` es DDL y no pasa por la RLS, así que ve las filas que el `SELECT`
esconde. Medido con el mismo rol que veía 0 filas:

    ALTER TABLE agent_sessions ADD COLUMN created_by text NOT NULL
    ERROR: column "created_by" of relation "agent_sessions" contains null values

O sea: **si el borrado se hubiera llevado cero filas por la trampa, esta
migración no puede terminar y el despliegue se pone rojo.** Eso es mejor que
«fallar si el recuento es cero», que es lo primero que se pensó y que habría
roto una base recién creada y el CI: ahí el cero es la verdad. La comprobación
correcta no es sobre el NÚMERO, es sobre el MECANISMO — se afirma que el guardia
estaba demostrablemente levantado al contar, y que después no queda ni una fila.

## Por qué `agent_sessions` sigue SIN camino de plataforma

Se miró si era un olvido de la 0061 y **no lo es**: es la decisión de aquella
migración, que nunca se escribió como tal. Recorrido el catálogo, la única
función `SECURITY DEFINER` que nombra estas dos tablas es
`app_platform_agent_feedback()`, y nombra **solo `agent_messages`**; ni el panel
ni el worker consultan `agent_sessions` en ninguna línea. Aquella función
devuelve exclusivamente turnos VOTADOS, y su propia cabecera dice por qué: quien
pulsa un pulgar nos enseña ESA respuesta, no el hilo — «sin poder listar
sesiones, y sin forma de llegar a un hilo que nadie ha votado».

Con las conversaciones ya privadas ese argumento se refuerza en vez de
debilitarse, así que la ausencia se queda y pasa a estar escrita. Lo que sí hay
que saber al leer las políticas nuevas: la de plataforma de `agent_messages`
sigue existiendo y las políticas permisivas se suman con OR, de modo que el
panel sigue leyendo lo votado exactamente igual que antes. Lo fija
`test_agent_privacy.py`, que además comprueba que no puede listar hilos.
"""

import sqlalchemy as sa
from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


TABLAS = ("agent_sessions", "agent_messages")

#: Una conversación es VISIBLE para su autor y, si se compartió, para todo el
#: estudio. Escrito una vez porque las dos tablas lo repiten y dos copias de una
#: frontera se separan.
_SESION_VISIBLE = "(s.created_by = app_current_user() OR s.shared_at IS NOT NULL)"

#: Y es ESCRIBIBLE solo por su autor. Compartir no cede la pluma.
_SESION_PROPIA = "s.created_by = app_current_user()"


def _mensajes_contra_la_sesion(condicion: str) -> str:
    """La visibilidad de un mensaje es la de su conversación, mirada de verdad.

    La condición se escribe ENTERA aquí en vez de apoyarse en que la RLS de
    `agent_sessions` ya filtre el `EXISTS`. Apoyarse en eso funcionaría hoy y
    ataría la seguridad de esta tabla a la política de la otra tal y como la vea
    QUIEN lea: el día que `agent_sessions` ganara un camino de plataforma, este
    también se abriría, sin que nadie lo hubiera pedido ni escrito.

    El `s.tenant_id = agent_messages.tenant_id` no sobra: es la mitad de la
    clave foránea compuesta de la 0061 repetida en la política, para que el
    emparejamiento sea el mismo que impide el estado imposible.
    """
    return (
        "tenant_id = app_current_tenant() AND EXISTS ("
        "  SELECT 1 FROM public.agent_sessions s"
        "   WHERE s.id = agent_messages.session_id"
        "     AND s.tenant_id = agent_messages.tenant_id"
        f"     AND {condicion})"
    )


def _borrado_total(conn) -> None:
    """El borrado de la decisión 2, con el guardia demostrablemente levantado.

    Lo que se imprime va a la salida del Job de migración, que es lo que queda
    en el registro del despliegue: sin esos tres números el borrado sería una
    suposición, y la suposición es justo lo que la trampa del `FORCE` premia.
    """
    # 1. La MENTIRA, tomada ANTES de tocar nada: esto es lo que habría contestado
    #    la consulta evidente. En producción vale 0 con filas delante; en un
    #    portátil coincide con la verdad, porque ahí el dueño es superusuario.
    aparentes = conn.execute(sa.text("SELECT count(*) FROM agent_sessions")).scalar_one()

    # 2. Levantar `FORCE`. ACCESS EXCLUSIVE, así que la ventana no la ve nadie.
    for tabla in TABLAS:
        op.execute(f"ALTER TABLE {tabla} NO FORCE ROW LEVEL SECURITY")

    # 3. Y COMPROBARLO. Un recuento «de verdad» tomado con el guardia todavía
    #    puesto sería otra mentira con mejor prosa.
    sigue_forzada = conn.execute(
        sa.text(
            "SELECT bool_or(relforcerowsecurity) FROM pg_class "
            "WHERE oid IN ('public.agent_sessions'::regclass, "
            "              'public.agent_messages'::regclass)"
        )
    ).scalar_one()
    if sigue_forzada:
        raise RuntimeError(
            "0076: no se pudo levantar FORCE ROW LEVEL SECURITY, así que cualquier "
            "recuento a partir de aquí sería el que la RLS deja ver y no el real. "
            "Se aborta antes de borrar nada."
        )

    sesiones = conn.execute(sa.text("SELECT count(*) FROM agent_sessions")).scalar_one()
    mensajes = conn.execute(sa.text("SELECT count(*) FROM agent_messages")).scalar_one()

    # 4. Borrar. Los mensajes se van por la cascada de la 0061 — una cascada
    #    ignora la RLS, pero solo llega a lo que el DELETE de arriba alcance, que
    #    es exactamente por lo que había que levantar el guardia.
    borradas = conn.execute(sa.text("DELETE FROM agent_sessions")).rowcount

    quedan_sesiones = conn.execute(sa.text("SELECT count(*) FROM agent_sessions")).scalar_one()
    quedan_mensajes = conn.execute(sa.text("SELECT count(*) FROM agent_messages")).scalar_one()

    # 5. Devolver el guardia a su sitio ANTES de afirmar nada, para que una
    #    afirmación que falle no deje la tabla sin `FORCE`. (La transacción de
    #    Alembic también lo devolvería, pero esto no depende de eso.)
    for tabla in TABLAS:
        op.execute(f"ALTER TABLE {tabla} FORCE ROW LEVEL SECURITY")

    print(
        f"0076: conversaciones borradas — la RLS dejaba ver {aparentes}, "
        f"había {sesiones} conversaciones y {mensajes} mensajes, "
        f"se llevó {borradas}."
    )

    if borradas != sesiones or quedan_sesiones or quedan_mensajes:
        raise RuntimeError(
            f"0076: el borrado no cuadra. Había {sesiones} conversaciones y "
            f"{mensajes} mensajes, se borraron {borradas} y quedan "
            f"{quedan_sesiones} conversaciones y {quedan_mensajes} mensajes."
        )


def upgrade() -> None:
    conn = op.get_bind()

    _borrado_total(conn)

    # --- El autor, que es el cinturón del borrado de arriba -----------------
    #
    # `NOT NULL` y sin default a propósito: `ALTER TABLE` no pasa por la RLS, así
    # que si el borrado se hubiera llevado cero filas por la trampa del `FORCE`,
    # esta línea revienta con «contains null values» y el despliegue se pone
    # rojo. Medido: el mismo rol que veía 0 filas se estrelló aquí contra 45.
    op.add_column("agent_sessions", sa.Column("created_by", sa.Text(), nullable=False))

    # **Y se va con la cuenta, en CASCADA**, que es lo contrario de lo que hacen
    # `documents.uploaded_by` o `feedback_user_id` (#184: el histórico del
    # estudio no se reescribe cuando alguien se va). La diferencia es de quién es
    # el dato: aquellos son la traza de un trabajo del que respondió el estudio;
    # esto es lo que una persona preguntó sobre sí misma. Y sin la cascada la
    # fila quedaría en un estado peor que cualquiera de los dos: `created_by` ya
    # no emparejaría con nadie, así que sería una transcripción que **nadie puede
    # leer y nadie puede borrar** — un borrado blando por accidente, en la única
    # tabla donde este producto se ha negado a tenerlo. Se lleva también las
    # compartidas: compartir es dar de leer, no ceder la propiedad.
    op.create_foreign_key(
        "agent_sessions_created_by_fkey",
        "agent_sessions",
        "user",
        ["created_by"],
        ["id"],
        ondelete="CASCADE",
    )

    # Compartida = tiene fecha. Un booleano al lado de un `shared_at` serían dos
    # verdades sobre lo mismo; la fecha contesta además «¿desde cuándo?», que es
    # lo que hace legible un hilo que apareció en la lista de todos. Reversible
    # es volver a ponerlo a NULL, y no hay `shared_by` porque solo el autor puede
    # compartir: sería una copia de `created_by`.
    op.add_column("agent_sessions", sa.Column("shared_at", sa.DateTime(timezone=True)))

    # La consulta del historial pasa a ser «las mías, y las compartidas», así que
    # el índice de la 0023 (`tenant_id, updated_at`) ya no la cubre entera.
    #
    # **`created_by` va DELANTE de `tenant_id` aunque la consulta conozca los
    # dos**, y no es indiferente: una clave foránea sin índice por su columna
    # obliga a recorrer la tabla entera cada vez que se borra la fila referida, y
    # con el `ON DELETE CASCADE` de arriba eso es cada baja de cuenta. Con este
    # orden un solo índice sirve a las dos cosas.
    op.execute(
        "CREATE INDEX idx_agent_sessions_autor ON agent_sessions "
        "(created_by, tenant_id, updated_at DESC)"
    )
    # Parcial: las compartidas son la excepción, no la norma, y un índice sobre
    # todas las filas sería pagar por lo que casi nunca se consulta.
    op.execute(
        "CREATE INDEX idx_agent_sessions_compartidas ON agent_sessions "
        "(tenant_id, updated_at DESC) WHERE shared_at IS NOT NULL"
    )

    # --- La frontera, en la BASE --------------------------------------------
    #
    # La política única `..._isolation` (ALL, `tenant_id = app_current_tenant()`)
    # se parte en cuatro porque leer y escribir dejan de ser la misma pregunta:
    # se LEE lo propio y lo compartido, se ESCRIBE solo lo propio.
    op.execute("DROP POLICY agent_sessions_isolation ON public.agent_sessions")
    op.execute(
        "CREATE POLICY agent_sessions_lectura ON public.agent_sessions FOR SELECT USING ("
        "  tenant_id = app_current_tenant()"
        "  AND (created_by = app_current_user() OR shared_at IS NOT NULL))"
    )
    # `created_by` sale del CONTEXTO y no del cuerpo de la petición, igual que
    # `spots_alta`: una conversación no puede nacer a nombre de otro.
    op.execute(
        "CREATE POLICY agent_sessions_alta ON public.agent_sessions FOR INSERT WITH CHECK ("
        "  tenant_id = app_current_tenant() AND created_by = app_current_user())"
    )
    # El `WITH CHECK` repite la condición, y eso es lo que impide que un UPDATE
    # regale la conversación a otra persona o la mude de tenant.
    op.execute(
        "CREATE POLICY agent_sessions_edicion ON public.agent_sessions FOR UPDATE"
        "  USING (tenant_id = app_current_tenant() AND created_by = app_current_user())"
        "  WITH CHECK (tenant_id = app_current_tenant() AND created_by = app_current_user())"
    )
    op.execute(
        "CREATE POLICY agent_sessions_borrado ON public.agent_sessions FOR DELETE"
        "  USING (tenant_id = app_current_tenant() AND created_by = app_current_user())"
    )

    # `agent_messages` cuelga de `agent_sessions` desde la 0061 por clave
    # compuesta, así que la frontera nueva TIENE que cubrir las dos tablas: una
    # transcripción privada cuya lista de mensajes fuera legible no sería privada.
    op.execute("DROP POLICY agent_messages_isolation ON public.agent_messages")
    op.execute(
        "CREATE POLICY agent_messages_lectura ON public.agent_messages FOR SELECT "
        f"USING ({_mensajes_contra_la_sesion(_SESION_VISIBLE)})"
    )
    op.execute(
        "CREATE POLICY agent_messages_alta ON public.agent_messages FOR INSERT "
        f"WITH CHECK ({_mensajes_contra_la_sesion(_SESION_PROPIA)})"
    )
    # UPDATE es el PULGAR y nada más — es la única escritura que la aplicación
    # hace sobre una fila ya escrita. Va contra lo VISIBLE y no contra lo propio a
    # propósito: el pulgar dice si NUESTRA respuesta sirvió, así que en un hilo
    # compartido lo puede pulsar quien lo lee, y `feedback_user_id` (0061) deja
    # escrito quién. Lo que no puede es reescribir el contenido: `aerset_app`
    # tiene UPDATE de tabla, así que ese límite lo pone la ruta, no la política.
    op.execute(
        "CREATE POLICY agent_messages_edicion ON public.agent_messages FOR UPDATE "
        f"USING ({_mensajes_contra_la_sesion(_SESION_VISIBLE)}) "
        f"WITH CHECK ({_mensajes_contra_la_sesion(_SESION_VISIBLE)})"
    )
    op.execute(
        "CREATE POLICY agent_messages_borrado ON public.agent_messages FOR DELETE "
        f"USING ({_mensajes_contra_la_sesion(_SESION_PROPIA)})"
    )


def downgrade() -> None:
    """Deshace la frontera. **Las conversaciones borradas no vuelven.**

    Escrito aquí y no solo en la cabecera porque es lo que hay que leer antes de
    ejecutarlo: el borrado de `upgrade()` es duro, como todo borrado en este
    producto, y bajar la migración devuelve el esquema anterior sobre una tabla
    vacía. Misma honestidad que el `downgrade` no-op de la 0070.
    """
    for politica in ("lectura", "alta", "edicion", "borrado"):
        op.execute(f"DROP POLICY IF EXISTS agent_messages_{politica} ON public.agent_messages")
        op.execute(f"DROP POLICY IF EXISTS agent_sessions_{politica} ON public.agent_sessions")

    op.execute(
        "CREATE POLICY agent_sessions_isolation ON public.agent_sessions "
        "USING (tenant_id = app_current_tenant()) "
        "WITH CHECK (tenant_id = app_current_tenant())"
    )
    op.execute(
        "CREATE POLICY agent_messages_isolation ON public.agent_messages "
        "USING (tenant_id = app_current_tenant()) "
        "WITH CHECK (tenant_id = app_current_tenant())"
    )

    op.execute("DROP INDEX IF EXISTS idx_agent_sessions_compartidas")
    op.execute("DROP INDEX IF EXISTS idx_agent_sessions_autor")
    op.execute(
        "ALTER TABLE agent_sessions DROP CONSTRAINT IF EXISTS agent_sessions_created_by_fkey"
    )
    op.drop_column("agent_sessions", "shared_at")
    op.drop_column("agent_sessions", "created_by")
