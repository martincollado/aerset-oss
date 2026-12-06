# SPDX-License-Identifier: AGPL-3.0-or-later
"""El back office y el worker vuelven a ver la plataforma entera.

## El fallo, y por qué no dio la cara

`tenant_settings` y otras 25 tablas llevan **FORCE** ROW LEVEL SECURITY. `FORCE`
aplica la política *también al dueño de la tabla*, y el rol dueño `aerset` no
es superusuario ni tiene `BYPASSRLS` en stg ni en pro. Sin `app.tenant_id`
puesto, `app_current_tenant()` devuelve NULL, la política no casa con ninguna
fila y la consulta devuelve **cero sin error**.

Medido: como dueño sin contexto `SELECT count(*) FROM tenant_settings` = 0,
mientras `organization` —que no lleva RLS— devuelve 1 en stg y 2 en pro.

**En local no se ve.** La imagen de Postgres crea `aerset` como superusuario
(`rolsuper`/`rolbypassrls` a true), y un superusuario ignora la RLS entera. Es
exactamente la trampa que ya documentó la 0021, con otra víctima: allí era un
UPDATE de facturación que no cambiaba nada, aquí son pantallas y trabajos que
informan de cero.

Esto choca de frente con el ADR-016: el back office existe **para** leer entre
tenants como rol dueño. Y con la regla del repo que dice que al encender RLS hay
que enumerar todos los caminos que leen esa tabla. Esta migración es esa deuda.

## Qué se rompía, en una lista

| Camino | Síntoma |
|---|---|
| `/v1/overview` → planes, MRR, consumo, tenants activos | ceros que parecen datos |
| `/v1/tenants` (economía por tenant) | tabla vacía, ingresos y margen a cero |
| `/v1/users` (listado y ficha) | plan siempre vacío, inventario todo a cero |
| conciliación con Stripe | «0 divergencias» sin haber mirado nada |
| `/v1/spots` (moderación) | solo spots `published`; ocultar uno lo hace desaparecer del panel |
| denuncias de la comunidad | la cola SIEMPRE vacía |
| propuestas de catálogo | la cola SIEMPRE vacía |
| verificar / ocultar un spot, resolver una denuncia | `UPDATE` de 0 filas: el botón no hace nada |
| pagar puntos (`app_award_points`) | **error** de RLS: `point_events` no tiene ninguna política de INSERT |
| worker `margin.py` | margen del mes: sin filas, ingreso 0 € |
| worker `map_budget` | vigila el tramo gratuito de mapas contando siempre 0 |
| worker `storage_sweep` | la base parece vacía: **todo fichero del bucket sale como huérfano** |

El único camino que ya funcionaba es `document_expiry`, porque hace
`set_config('app.tenant_id', …)` por tenant antes de consultar. Se queda como
está: es la prueba de que el diagnóstico es correcto.

## El arreglo: una puerta explícita, no una llave maestra

Se descartaron dos caminos:

- **`BYPASSRLS` al rol dueño.** Desharía justo lo que la 0021 fue a poner: la
  RLS volvería a ser inerte para el dueño en TODAS las tablas, presentes y
  futuras, y el fallo de mañana volvería a ser silencioso.
- **Una política del tipo «si no hay contexto, que lo vea todo».** Convierte un
  olvido de contexto en una fuga entre tenants. La regla del proyecto lo prohíbe
  por escrito.

Lo que se hace es lo contrario de las dos, y en tres piezas que se necesitan
entre sí:

1. **`app_platform_read()`** — un interruptor que hay que ENCENDER. Vale
   `false` mientras nadie ponga `app.platform` a `'on'`, así que la ausencia de
   contexto sigue siendo cero filas. Falla cerrado.
2. **Políticas `TO <rol dueño>`**, no a PUBLIC. `aerset_app` no es miembro del
   rol dueño, así que estas políticas **no existen para él**: puede poner
   `app.platform` a lo que quiera y no cambia nada. Medido antes de escribir
   esto. El aislamiento entre tenants que se le vende al cliente no se toca.
3. **Funciones `SECURITY DEFINER`** que encienden el interruptor, hacen la
   consulta y lo dejan como estaba. Son la única puerta, están revocadas de
   PUBLIC, y el panel y el worker las llaman en vez de consultar la tabla. Mismo
   patrón que `app_apply_subscription()` (0021).

La tercera pieza es la que convierte «el dueño lo ve todo» en «el dueño ve lo
que estas funciones dejan ver». Una consulta nueva que se salte la función sigue
devolviendo cero — molesto a propósito: obliga a enumerar el camino aquí, que es
la regla que este fallo demuestra que hacía falta.

## `RETURNS SETOF <tabla>` y no una lista de columnas

Las funciones de lectura devuelven el tipo de la tabla entera. Así el proyecto
de columnas se queda donde estaba —en el servicio que pinta la pantalla— y
añadir un campo al panel no obliga a escribir una migración. Una migración que
tuviera dentro el SQL de una pantalla sería una migración por cada rediseño.

Las de volumen (`usage_events` y el inventario por tenant) sí agregan: pasar
millones de filas por un tuplestore para contarlas no.

## `app_award_points` se arregla de paso, y no es un extra

`point_events` tiene política de SELECT y NINGUNA de INSERT. Con `FORCE`, «sin
política» es denegar — también al dueño, que es quien corre la función. O sea:
**repartir puntos falla en producción para todo el mundo**, no solo desde el
panel, y lo hace con un error, no en silencio. Verificar un spot desde el back
office llama a esa función, así que sin esto la pantalla seguiría rota después
de arreglarle la lectura. Se abre el INSERT **solo** al dueño y **solo** con el
interruptor encendido, que la función pone y quita: `aerset_app` sigue sin
poder escribir una sola fila del libro mayor a mano.
"""

from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


#: Tablas que el panel o el worker LEEN entre tenants, con el camino que las usa.
#: La lista es la enumeración que pide la regla del repo; si aparece un camino
#: nuevo, se añade aquí y no se resuelve con una excepción en el servicio.
_READ = (
    "tenant_settings",  # overview, tenants, usuarios, conciliación, margen
    "usage_events",  # consumo, margen, presupuesto de mapas, ficha de usuario
    "shoots",  # actividad, inventario
    "flights",  # actividad, inventario
    "documents",  # actividad, inventario, barrido de almacén
    "projects",  # inventario
    "equipment",  # inventario
    "storyboard_frames",  # barrido de almacén
    "spots",  # moderación (todos los estados, no solo `published`)
    "spot_reports",  # cola de denuncias
    "catalog_proposals",  # cola de propuestas de catálogo
    "point_events",  # libro mayor: se lee para no pagar dos veces
)

#: Tablas que el panel ESCRIBE. Moderar es escribir: verificar, ocultar, cerrar
#: una denuncia, aprobar una propuesta y pagar por ella.
_WRITE_UPDATE = ("spots", "spot_reports", "catalog_proposals", "community_profile")
_WRITE_INSERT = ("point_events", "community_profile")


def _policy(table: str, cmd: str) -> str:
    """Una política por tabla y comando, atada al rol dueño de esta migración.

    El nombre del rol se resuelve con `current_user` en vez de escribirse:
    Alembic corre con `ADMIN_DATABASE_URL`, así que es el dueño por
    construcción, y un literal `aerset` se rompería el día que el rol se
    llamara de otra forma en un entorno nuevo — en silencio, otra vez.
    """
    suffix = cmd.lower()
    check = (
        "WITH CHECK (public.app_platform_read())"
        if cmd == "INSERT"
        else "USING (public.app_platform_read())"
        + (" WITH CHECK (public.app_platform_read())" if cmd == "UPDATE" else "")
    )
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


def _drop_policy(table: str, cmd: str) -> str:
    return f"DROP POLICY IF EXISTS {table}_platform_{cmd.lower()} ON public.{table}"


# --- El interruptor ---------------------------------------------------------
_GATE = """
CREATE FUNCTION app_platform_read() RETURNS boolean
LANGUAGE sql
STABLE
SET search_path = ''
AS $$
    -- `true` como tercer argumento: sin la variable puesta devuelve NULL en vez
    -- de reventar, y `coalesce` la lee como apagada. Falla cerrado.
    SELECT coalesce(current_setting('app.platform', true), '') = 'on'
$$
"""

# --- Lecturas ---------------------------------------------------------------
#
# Cada una abre el ámbito, consulta y lo devuelve a como estaba. `set_config`
# con `true` es local a la transacción, así que no puede quedarse encendido en
# una conexión del pool; restaurarlo además evita que la SIGUIENTE consulta de
# la misma transacción vea de más por haber llamado antes a una de estas.
_FUNCTIONS = [
    # Un tenant, su plan y su estado de suscripción. Alimenta el overview, la
    # economía por tenant, la ficha de usuario y la conciliación con Stripe.
    (
        "app_platform_tenant_settings()",
        """
CREATE FUNCTION app_platform_tenant_settings()
RETURNS SETOF public.tenant_settings
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.tenant_settings;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    # El consumo medido, AGREGADO por (tenant, fuente). Agregado y no en crudo
    # porque `usage_events` crece sin techo y todos los consumidores lo suman:
    # devolver la fila entera sería pasear un mes de eventos para contarlos.
    (
        "app_platform_usage(timestamptz)",
        """
CREATE FUNCTION app_platform_usage(p_since timestamptz)
RETURNS TABLE (tenant_id text, kind varchar, calls bigint, cost bigint)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT u.tenant_id, u.kind, count(*)::bigint,
               coalesce(sum(u.cost_nanoeuros), 0)::bigint
        FROM public.usage_events u
        WHERE u.created_at >= p_since
        GROUP BY u.tenant_id, u.kind;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    # Qué ha creado cada tenant y cuándo lo tocó por última vez.
    #
    # `last_activity` cuenta rodajes y vuelos —lo que hace un operador— y
    # `last_touch` añade documentos, que es lo que el overview llama «activo».
    # Son dos preguntas distintas y se responden por separado en vez de
    # aproximar una con la otra.
    (
        "app_platform_inventory()",
        """
CREATE FUNCTION app_platform_inventory()
RETURNS TABLE (
    tenant_id text,
    projects bigint,
    shoots bigint,
    equipment bigint,
    flights bigint,
    documents bigint,
    last_activity timestamptz,
    last_touch timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        WITH filas AS (
            SELECT s.tenant_id, 'shoot' AS que, s.updated_at FROM public.shoots s
            UNION ALL
            SELECT f.tenant_id, 'flight', f.updated_at FROM public.flights f
            UNION ALL
            SELECT d.tenant_id, 'document', d.updated_at FROM public.documents d
            UNION ALL
            SELECT p.tenant_id, 'project', p.updated_at FROM public.projects p
            UNION ALL
            SELECT e.tenant_id, 'equipment', e.updated_at FROM public.equipment e
        )
        SELECT r.tenant_id,
               count(*) FILTER (WHERE r.que = 'project')::bigint,
               count(*) FILTER (WHERE r.que = 'shoot')::bigint,
               count(*) FILTER (WHERE r.que = 'equipment')::bigint,
               count(*) FILTER (WHERE r.que = 'flight')::bigint,
               count(*) FILTER (WHERE r.que = 'document')::bigint,
               max(r.updated_at) FILTER (WHERE r.que IN ('shoot', 'flight')),
               max(r.updated_at) FILTER (WHERE r.que IN ('shoot', 'flight', 'document'))
        FROM filas r
        GROUP BY r.tenant_id;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    # Lo que hay guardado, de todos los tenants y de la comunidad.
    #
    # La vista `stored_objects` es `security_invoker`, así que hereda las
    # políticas de quien consulta: dentro de esta función el que consulta es el
    # dueño con el interruptor puesto, y ahí sí se ve entero. Sin esto el
    # barrido leía cero filas y denunciaba como huérfano todo lo que hay en el
    # bucket.
    (
        "app_platform_stored_objects()",
        """
CREATE FUNCTION app_platform_stored_objects()
RETURNS TABLE (
    tenant_id text,
    kind text,
    storage_key varchar,
    size_bytes integer,
    created_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT o.tenant_id, o.kind, o.storage_key, o.size_bytes, o.created_at
                 FROM public.stored_objects o;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    # La comunidad, para moderarla. TODOS los estados: `spots_lectura` solo
    # deja ver `published`, así que ocultar un spot lo borraba de la pantalla
    # desde la que se ocultó y no había forma de deshacerlo.
    (
        "app_platform_spots()",
        """
CREATE FUNCTION app_platform_spots()
RETURNS SETOF public.spots
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.spots;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    # Las denuncias. `spot_reports_propias` las limita a las tuyas, que es lo
    # correcto para el estudio —quien denuncia no queda expuesto ante el autor—
    # y deja la cola de moderación permanentemente vacía.
    (
        "app_platform_spot_reports()",
        """
CREATE FUNCTION app_platform_spot_reports()
RETURNS SETOF public.spot_reports
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.spot_reports;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    (
        "app_platform_catalog_proposals()",
        """
CREATE FUNCTION app_platform_catalog_proposals()
RETURNS SETOF public.catalog_proposals
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.catalog_proposals;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    # --- Escrituras del panel ------------------------------------------------
    #
    # Devuelven cuántas filas tocaron, o el autor, en vez de nada: una moderación
    # que no encuentra su fila tiene que poder contarlo. Es la misma lección que
    # la 0021 — un write que casa con cero filas y responde «hecho» es el fallo,
    # no el efecto secundario.
    (
        "app_platform_set_spot_verification(uuid, text)",
        """
CREATE FUNCTION app_platform_set_spot_verification(p_id uuid, p_verification text)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    autor text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    UPDATE public.spots SET verification = p_verification, updated_at = now()
     WHERE id = p_id
     RETURNING created_by INTO autor;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN autor;
END
$$
""",
    ),
    (
        "app_platform_set_spot_status(uuid, text)",
        """
CREATE FUNCTION app_platform_set_spot_status(p_id uuid, p_status text)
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
    UPDATE public.spots SET status = p_status, updated_at = now() WHERE id = p_id;
    GET DIAGNOSTICS tocadas = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN tocadas;
END
$$
""",
    ),
    (
        "app_platform_resolve_report(uuid, text)",
        """
CREATE FUNCTION app_platform_resolve_report(p_id uuid, p_status text)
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
    UPDATE public.spot_reports SET status = p_status WHERE id = p_id;
    GET DIAGNOSTICS tocadas = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN tocadas;
END
$$
""",
    ),
    # Resolver una propuesta de catálogo. `p_only_pending` existe porque
    # rechazar solo debe morder una propuesta que siga en la cola, y aprobar ya
    # ha comprobado el estado antes de crear el modelo.
    (
        "app_platform_mark_proposal(uuid, text, uuid, text, boolean)",
        """
CREATE FUNCTION app_platform_mark_proposal(
    p_id uuid,
    p_status text,
    p_model uuid DEFAULT NULL,
    p_note text DEFAULT NULL,
    p_only_pending boolean DEFAULT false
)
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
    UPDATE public.catalog_proposals
       SET status = p_status,
           model_id = coalesce(p_model, model_id),
           review_note = coalesce(p_note, review_note),
           reviewed_at = now(),
           updated_at = now()
     WHERE id = p_id
       AND (NOT p_only_pending OR status = 'pending');
    GET DIAGNOSTICS tocadas = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN tocadas;
END
$$
""",
    ),
    # Alta del perfil de comunidad antes de pagarle a alguien. El INSERT directo
    # del panel chocaba con `community_profile_alta`, que pide
    # `user_id = app_current_user()`: desde el back office no hay usuario en el
    # contexto, así que la fila NUEVA reventaba (la existente no, por el
    # ON CONFLICT — o sea que fallaba solo con quien todavía no tenía perfil).
    (
        "app_platform_ensure_profile(text)",
        """
CREATE FUNCTION app_platform_ensure_profile(p_user text)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    creadas integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    INSERT INTO public.community_profile (user_id) VALUES (p_user)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS creadas = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN creadas;
END
$$
""",
    ),
]

#: `app_award_points` ya existía (0029) y ya era SECURITY DEFINER. Lo que le
#: faltaba es abrir el ámbito: escribe en `point_events`, que con `FORCE` y sin
#: ninguna política de INSERT deniega a todo el mundo, dueño incluido. El cuerpo
#: es el mismo salvo el interruptor y el `search_path` vacío.
_AWARD_ARGS = "text, text, integer, integer, uuid, text, uuid"
_AWARD = """
CREATE FUNCTION app_award_points(
    p_user_id text,
    p_kind text,
    p_points integer,
    p_credits integer DEFAULT 0,
    p_spot_id uuid DEFAULT NULL,
    p_note text DEFAULT NULL,
    p_proposal_id uuid DEFAULT NULL
) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    v_insertadas integer;
BEGIN
    -- El libro mayor lo escribe esta función y solo esta función: `aerset_app`
    -- no tiene INSERT sobre `point_events` ni UPDATE sobre `community_profile`,
    -- y las políticas nuevas son del rol dueño. Encender el interruptor aquí no
    -- le abre nada a la aplicación; le devuelve a la función el permiso que la
    -- RLS le estaba quitando a su propio dueño.
    PERFORM set_config('app.platform', 'on', true);

    INSERT INTO public.point_events (user_id, kind, points, credits, spot_id, note, proposal_id)
    VALUES (p_user_id, p_kind, p_points, p_credits, p_spot_id, p_note, p_proposal_id)
    ON CONFLICT DO NOTHING;

    GET DIAGNOSTICS v_insertadas = ROW_COUNT;
    IF v_insertadas = 0 THEN
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
        RETURN 0;
    END IF;

    INSERT INTO public.community_profile AS cp (user_id, points_total, credits_balance)
    VALUES (p_user_id, p_points, p_credits)
    ON CONFLICT (user_id) DO UPDATE SET
        points_total = cp.points_total + EXCLUDED.points_total,
        credits_balance = cp.credits_balance + EXCLUDED.credits_balance,
        updated_at = now();

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN v_insertadas;
END
$$
"""

_AWARD_OLD = """
CREATE FUNCTION app_award_points(
    p_user_id text,
    p_kind text,
    p_points integer,
    p_credits integer DEFAULT 0,
    p_spot_id uuid DEFAULT NULL,
    p_note text DEFAULT NULL,
    p_proposal_id uuid DEFAULT NULL
) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_insertadas integer;
BEGIN
    INSERT INTO point_events (user_id, kind, points, credits, spot_id, note, proposal_id)
    VALUES (p_user_id, p_kind, p_points, p_credits, p_spot_id, p_note, p_proposal_id)
    ON CONFLICT DO NOTHING;

    GET DIAGNOSTICS v_insertadas = ROW_COUNT;
    IF v_insertadas = 0 THEN
        RETURN 0;
    END IF;

    INSERT INTO community_profile (user_id, points_total, credits_balance)
    VALUES (p_user_id, p_points, p_credits)
    ON CONFLICT (user_id) DO UPDATE SET
        points_total = community_profile.points_total + EXCLUDED.points_total,
        credits_balance = community_profile.credits_balance + EXCLUDED.credits_balance,
        updated_at = now();

    RETURN v_insertadas;
END;
$$
"""

#: `app_award_points` es la ÚNICA de estas que `aerset_app` puede llamar, y ya
#: podía: el estudio reparte puntos al publicar. Se rehace el grant porque
#: recrear la función se lleva por delante el ACL.
_AWARD_GRANT = f"""
DO $do$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
        GRANT EXECUTE ON FUNCTION app_award_points({_AWARD_ARGS}) TO aerset_app;
    END IF;
END
$do$
"""

#: Y su gemela: gastar un crédito escribe el asiento negativo en `point_events`,
#: así que estaba rota por lo mismo. No la encontró el encargo —que era auditar
#: el panel y el worker— sino la política que había que arreglar para el panel:
#: si se deja fuera, esta migración habría dejado media tabla arreglada.
_SPEND_ARGS = "text"
_SPEND = """
CREATE FUNCTION app_spend_credit(p_user_id text) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    v_gastados integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    UPDATE public.community_profile
       SET credits_balance = credits_balance - 1,
           updated_at = now()
     WHERE user_id = p_user_id
       AND credits_balance > 0;

    GET DIAGNOSTICS v_gastados = ROW_COUNT;
    IF v_gastados = 0 THEN
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
        RETURN false;
    END IF;

    -- El asiento negativo. `points` se queda a 0: gastar un credito no
    -- quita reputacion, que es justo la diferencia entre las dos
    -- monedas — los puntos son lo que hiciste, los creditos lo que te
    -- queda por gastar.
    INSERT INTO public.point_events (user_id, kind, points, credits, note)
    VALUES (p_user_id, 'agent_query', 0, -1, 'Consulta al asistente');

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN true;
END
$$
"""

_SPEND_OLD = """
CREATE FUNCTION app_spend_credit(p_user_id text) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_gastados integer;
BEGIN
    UPDATE community_profile
       SET credits_balance = credits_balance - 1,
           updated_at = now()
     WHERE user_id = p_user_id
       AND credits_balance > 0;

    GET DIAGNOSTICS v_gastados = ROW_COUNT;
    IF v_gastados = 0 THEN
        RETURN false;
    END IF;

    INSERT INTO point_events (user_id, kind, points, credits, note)
    VALUES (p_user_id, 'agent_query', 0, -1, 'Consulta al asistente');

    RETURN true;
END;
$$
"""

#: La original la dejó abierta a PUBLIC (`=X/aerset` en su ACL). Se cierra de
#: paso: solo la llama el estudio.
_SPEND_GRANT = f"""
DO $do$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
        GRANT EXECUTE ON FUNCTION app_spend_credit({_SPEND_ARGS}) TO aerset_app;
    END IF;
END
$do$
"""


def upgrade() -> None:
    op.execute(_GATE)

    for table in _READ:
        op.execute(_policy(table, "SELECT"))
    for table in _WRITE_UPDATE:
        op.execute(_policy(table, "UPDATE"))
    for table in _WRITE_INSERT:
        op.execute(_policy(table, "INSERT"))

    for signature, body in _FUNCTIONS:
        op.execute(body)
        # Sin esto cualquiera podría llamarlas: PostgreSQL da EXECUTE a PUBLIC
        # por defecto, y una SECURITY DEFINER abierta a PUBLIC es exactamente el
        # agujero entre tenants que esta migración existe para no abrir.
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")

    op.execute(f"DROP FUNCTION IF EXISTS app_award_points({_AWARD_ARGS})")
    op.execute(_AWARD)
    op.execute(f"REVOKE ALL ON FUNCTION app_award_points({_AWARD_ARGS}) FROM PUBLIC")
    op.execute(_AWARD_GRANT)

    op.execute(f"DROP FUNCTION IF EXISTS app_spend_credit({_SPEND_ARGS})")
    op.execute(_SPEND)
    op.execute(f"REVOKE ALL ON FUNCTION app_spend_credit({_SPEND_ARGS}) FROM PUBLIC")
    op.execute(_SPEND_GRANT)


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS app_spend_credit({_SPEND_ARGS})")
    op.execute(_SPEND_OLD)
    op.execute(_SPEND_GRANT)

    op.execute(f"DROP FUNCTION IF EXISTS app_award_points({_AWARD_ARGS})")
    op.execute(_AWARD_OLD)
    op.execute(f"REVOKE ALL ON FUNCTION app_award_points({_AWARD_ARGS}) FROM PUBLIC")
    op.execute(_AWARD_GRANT)

    for signature, _ in reversed(_FUNCTIONS):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")

    for table in _WRITE_INSERT:
        op.execute(_drop_policy(table, "INSERT"))
    for table in _WRITE_UPDATE:
        op.execute(_drop_policy(table, "UPDATE"))
    for table in _READ:
        op.execute(_drop_policy(table, "SELECT"))

    op.execute("DROP FUNCTION IF EXISTS app_platform_read()")
