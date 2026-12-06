# SPDX-License-Identifier: AGPL-3.0-or-later
"""La caja negra: la telemetría densa de un vuelo, sus sucesos y sus fotos (#242, #243).

La 0062 dejó en `flights` lo que un CSV podía dar —fecha, duración, distancias y
una polilínea de 120 vértices— y escribió por qué no había tabla nueva: «una
tabla de importaciones habría sido una superficie de RLS más». Eso era cierto de
un CSV. Un registro de DJI trae **4.323 puntos por 34 series**, hasta cuatro JPEG
incrustadas y la posición del mando, y eso no cabe en una fila de `flights` de
ninguna manera razonable.

## Lo que se guarda, y dónde (decisión cerrada por el dueño el 2026-09-08, #243)

- **`flight_telemetry`, UNA fila por vuelo.** El patrón es «escribir una vez,
  leer entero por vuelo», así que no hay serie temporal que consultar: hay un
  blob. Medido — 4.323 puntos son 1,6 MB en JSON y **38 KB** como arrays
  tipados + gzip (el encoder de `aerset_domain.djilog` sale a 34 KB sobre una
  reproducción sintética de esa misma forma). Diez mil vuelos ≈ 0,4 GB contra
  una base de producción que ocupa 7,8 MB en 20 Gi.
- **Timescale NO**, y por tres motivos que no son de gusto: la imagen
  `18-system-trixie` no lo trae y una propia rompe el ensayo de recuperación,
  un segundo clúster rompe la cascada de `app_delete_account()`, y el acceso no
  es el que una serie temporal optimiza.
- **`flight_events`, una fila por suceso**, porque eso SÍ se consulta: la línea
  de tiempo de la pantalla se pinta filtrando por gravedad y saltando de uno en
  uno.
- **`flight_photos`**, con los bytes en el bucket como los documentos y la fila
  aquí. Una miniatura de 4 en la base sería un `bytea` que nadie sabe barrer.
- **`flight_import_jobs`**, que es la otra mitad y la que este fichero explica
  más abajo.

## `blob` es `STORAGE EXTERNAL`, y eso es una decisión medida

TOAST comprime por defecto, y lo que hay dentro ya está en gzip: comprimir un
gzip cuesta CPU en cada escritura y no gana un byte. `EXTERNAL` guarda fuera de
línea **sin** intentar comprimir. Se aplica a las tres columnas de blob.

## `pilot_blob` es una COLUMNA APARTE, y la separación es el diseño

La posición del piloto (RCGPS/AppGPS) se guarda por decisión del dueño y **a
cambio da la distancia real dron-piloto en cada instante, o sea VLOS medido**.
Pero es dónde estaba una PERSONA, no dónde estaba una máquina, así que tiene que
poder borrarse sola: `UPDATE flight_telemetry SET pilot_blob = NULL` es todo lo
que hace falta, y no hay que rescribir el vuelo para conseguirlo. Metida dentro
del mismo blob, «borrar solo la serie del piloto» habría sido descomprimir,
reescribir y volver a comprimir 38 KB — o sea una operación que nadie escribe y
que por tanto no ocurre nunca.

## `flight_import_jobs`: propone y no crea, y el trabajo de DJI no se paga dos veces

ADR-026 lo dejó escrito: **el importador propone; la fila la crea una persona.**
El log sabe cuándo y dónde; no sabe con qué aeronave ni para qué rodaje. Con un
CSV eso salía gratis, porque parsear es `csv` de la biblioteca estándar. Con DJI
**no**: descifrar exige pedirle a DJI un llavero por cada registro, y esa cuota
no está documentada en ninguna parte (issue #242, F0: 34 peticiones medidas, 0,88 s
de media, ningún 429, y «no lo dicen» no es «no hay»).

Así que entre las dos salidas —parsear dos veces, o parsear una y GUARDAR el
trabajo hasta que el piloto confirme— se elige la segunda, y las columnas
`proposal`, `telemetry`, `pilot_telemetry`, `events` y `photos` son ese
guardado. Lo que se compra:

1. **Un reintento no vuelve a pegar a DJI.** Confirmar es copiar filas.
2. **La confirmación no puede fallar por culpa del proveedor.** Parsear dos veces
   pone una llamada a un tercero en el único momento en que el producto no se
   puede romper: cuando alguien ya ha visto la propuesta y ha dicho que sí.

Lo que cuesta, dicho entero: **telemetría personal de un vuelo que quizá nunca
llegue a existir, viva N días**. Lo acota el barrido (`app_platform_purge_flight_imports`,
con el plazo como PARÁMETRO, la disciplina de `contact_sweep` y de
`job_board_sweep`) y cae con la cuenta por la cascada de abajo.

**Y el `.txt` original NO se guarda**, igual que no se guarda el CSV (0062):
`object_key` apunta a un objeto TEMPORAL del bucket que el trabajo borra al
terminar, pase lo que pase, y la columna se pone a `NULL` en la misma sentencia
que lo dice.

## NO hay tabla `dji_keychains`, y la ausencia es una MEDIDA

El encargo pedía cachear el llavero por hash del log. **La CLI `dji-log` 0.5.7 no
puede ni emitirlo ni aceptarlo**: leído su `main.rs`, pide el llavero, descifra y
tira; no hay opción de volcarlo ni de suministrarlo. Pedírselo nosotros a DJI
sería reimplementar la petición, que es justo lo que la issue prohíbe. Así que
una tabla `dji_keychains` solo podría existir VACÍA, y una tabla que nada escribe
es la decoración que `CLAUDE.md` prohíbe («un campo que siempre vale cero es
decoración»). **Lo que la caché tenía que comprar —que reintentar no vuelva a
pegar a DJI— lo compran las columnas de arriba**, que guardan el resultado del
descifrado en vez de la llave. El día que la CLI acepte un llavero, la tabla es
una migración de diez líneas y esta decisión se reabre con eso delante.

## QUIÉN LEE CADA TABLA, enumerado antes de encender la RLS

| Tabla | Quién | Rol | Por dónde |
|---|---|---|---|
| `flight_telemetry` | el estudio, al reproducir un vuelo | app | política de tenant, `SELECT` ordinario |
| `flight_telemetry` | el estudio, al confirmar una importación | app | política de tenant, `INSERT` |
| `flight_telemetry` | el estudio, al retirar la serie del piloto | app | política de tenant, `UPDATE` |
| `flight_events` | el estudio, la línea de tiempo | app | política de tenant |
| `flight_photos` | el estudio, los marcadores del mapa | app | política de tenant |
| `flight_photos` | el barrido de huérfanos del worker | dueño | `stored_objects` → `app_platform_stored_objects()`, con política de plataforma |
| `flight_photos` | el borrado de cuenta | dueño | `app_delete_account()`, con el interruptor |
| `flight_import_jobs` | el estudio, al subir y al mirar el estado | app | política de tenant, `SELECT`/`INSERT` |
| `flight_import_jobs` | el estudio, al confirmar | app | `app_confirm_flight_import()`, definidora con `GRANT EXECUTE` |
| `flight_import_jobs` | el worker, al tomar un trabajo | dueño | `app_platform_claim_flight_import()` |
| `flight_import_jobs` | el worker, al cerrarlo | dueño | `app_platform_finish_flight_import()` |
| `flight_import_jobs` | el worker, al barrer lo no confirmado | dueño | `app_platform_purge_flight_imports()` |
| `flight_import_jobs` | el borrado de cuenta | dueño | `app_delete_account()`, con el interruptor |

**Ninguna de las cuatro tiene camino de plataforma que no esté en esa tabla**, y
`flight_telemetry` y `flight_events` no tienen NINGUNO: el panel no mira la
telemetría de nadie y el worker no la necesita. Eso es una decisión, no un olvido
— la forma de la ausencia de `app_platform_agent_sessions` (0076).

## LA TRAMPA DEL `FORCE`, decimocuarta vez, y aquí muerde a un TRABAJO

Las cuatro tablas son `FORCE`, y el worker se conecta como el DUEÑO. Un
`SELECT ... FROM flight_import_jobs` ahí devuelve **cero filas y ningún error**,
así que el importador se quedaría en verde sin importar nunca nada y sin una
línea roja en ninguna parte — el peor fallo posible para una cola. Por eso los
tres caminos del worker son definidoras que encienden el interruptor de la 0052 y
lo restauran, y por eso hay políticas de plataforma `TO` el dueño: sin ellas el
interruptor no enciende nada.

**El `INSERT` de plataforma NO se escribe con `TO %I`** (lección de la 0099): un
`WITH CHECK` dirigido al dueño no alcanza a un rol que sea MIEMBRO del dueño,
que es la forma de la sonda, y eso deja la trampa inverificable. Aquí no hace
falta ninguna: el worker no INSERTA en estas tablas, solo actualiza y borra.

## La escritura de la PROPUESTA es del worker, y lo impone el `GRANT` por COLUMNA

`REVOKE INSERT` de tabla y `GRANT INSERT` sobre las seis columnas que la API sí
escribe. Sin eso, el rol de la aplicación podría crear una fila con una
`proposal` fabricada y una `telemetry` a su gusto, y el producto no tendría forma
de distinguirla de una que salió del descifrado. `UPDATE` y `DELETE` se revocan
enteros: el estado lo mueve el worker y confirmar es una definidora.

## La cascada, en las dos direcciones y comprobada

`flights` gana `UNIQUE (id, tenant_id)` para que las tres tablas cuelguen por
clave **compuesta** — la corrección que la 0061 le hizo a `agent_messages`: con
una FK simple es escribible una telemetría del tenant A colgando del vuelo de B,
y borrar el vuelo de B se la llevaría **sin pasar por ninguna política**, porque
una acción referencial no pasa por la RLS (medido en la 0039).

Y desde la cuenta: `flights.tenant_id` → `organization` con `ON DELETE CASCADE`,
que es lo que ejecuta `app_delete_account()`. Lo que la cascada NO puede hacer
son los BYTES, así que esta migración amplía esa función para que devuelva
también las claves de `flight_photos` y el `.txt` temporal que quede en vuelo.
Sin eso, borrar una cuenta dejaría en el bucket fotos con coordenadas de una
persona que acaba de pedir que no quede nada suyo.

Revision ID: 0105
Revises: 0104
Create Date: 2026-09-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0105"
down_revision = "0104"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: El rol de la aplicación, escrito y no leído de un ajuste: una migración es la
#: foto del esquema en una fecha, y derivarlo haría que lo que hizo dependa de lo
#: que diga el entorno hoy. Igual que 0098, 0100, 0102 y 0104.
_APP_ROLE = "aerset_app"

_TELEMETRY = "flight_telemetry"
_EVENTS = "flight_events"
_PHOTOS = "flight_photos"
_JOBS = "flight_import_jobs"

#: Las cuatro tablas nuevas, en orden de creación (las FK mandan).
_TABLES = (_TELEMETRY, _EVENTS, _PHOTOS, _JOBS)

#: El vocabulario de sucesos, transcrito de `aerset_domain.djilog.EVENT_KINDS`
#: **a propósito**: una migración no importa del dominio, porque el dominio se
#: mueve y esto tiene que seguir aplicándose igual a una base que ya lo corrió.
#: Lo cruza `packages/shared-domain/tests/test_djilog.py`, la disciplina de la
#: 0093 con las diecinueve comunidades.
_EVENT_KINDS = (
    "flight_mode",
    "flight_action",
    "app_tip",
    "app_warn",
    "app_serious_warn",
    "photo",
    "video_start",
    "video_stop",
    "rth",
    "link_loss",
    "link_restored",
    "limit_reached",
    "imu",
    "compass",
)

#: Tres niveles y ninguno más. Un cuarto sería este esquema opinando sobre el
#: vuelo de otro.
_SEVERITIES = ("info", "warning", "serious")

#: El ciclo de una importación. `confirmed` NO estaba en el encargo y se añade
#: con su motivo: sin él, «propuesta lista» y «propuesta aceptada» son el mismo
#: estado, así que el barrido no puede distinguir lo que hay que tirar de lo que
#: ya se convirtió en un vuelo — y borraría la traza de las dos.
_JOB_STATUS = ("queued", "running", "done", "failed", "confirmed")

#: Las fuentes que `flights.log_source` admite. La 0062 escribió dos; esta
#: añade la tercera, que es la que de verdad usa la gente (ADR-026, enmienda del
#: 2026-09-08: «Litchi es para misiones programadas, Airdata es de pago, y quien
#: vuela abre DJI Fly»).
_LOG_SOURCES = ("LITCHI", "AIRDATA", "DJI")

#: Las seis columnas que la API escribe al crear una importación. Todo lo demás
#: —el estado, la propuesta, la telemetría, los sucesos, las fotos y el código de
#: error— lo escribe el worker, y el `GRANT` por columna es lo que lo convierte en
#: una propiedad de la base en vez de en una costumbre.
_JOB_COLUMNS_THE_API_WRITES = (
    "tenant_id",
    "user_id",
    "object_key",
    "original_filename",
    "consented_at",
    "log_sha256",
)


def _quoted(values: Sequence[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def _platform_policy(table: str, cmd: str) -> str:
    """La política de plataforma, dirigida al DUEÑO y detrás del interruptor.

    Copiada de la 0093 palabra por palabra. Las políticas permisivas se suman con
    `OR`, así que una fila es visible cuando es de su tenant **o** cuando el
    interruptor está encendido; y como va `TO` el dueño, el rol de la aplicación
    no la puede casar aunque pusiera `app.platform` por su cuenta.
    """
    suffix = cmd.lower()
    if cmd == "UPDATE":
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


# ---------------------------------------------------------------------------
# La vista del almacén, con las fotos de la caja negra dentro
# ---------------------------------------------------------------------------
#
# `stored_objects` (0043) es lo que el barrido de huérfanos del worker cruza
# contra el bucket. Una clase de objeto que no esté aquí se denuncia **cada
# noche, a nivel ERROR y con su clave**, que es exactamente el ruido propio que
# la 0052 tuvo que quitar. Se recrea entera —una vista no se puede ampliar— con
# las cuatro uniones de la 0043 transcritas y la quinta añadida.

_STORED_OBJECTS_0105 = """
CREATE VIEW stored_objects
WITH (security_invoker = true) AS
    SELECT d.tenant_id, 'documentos' AS kind, d.storage_key,
           d.size_bytes, d.created_at
    FROM documents d
    WHERE d.storage_key IS NOT NULL
UNION ALL
    SELECT f.tenant_id, 'storyboard', f.sketch_storage_key,
           f.sketch_size_bytes, f.sketch_generated_at
    FROM storyboard_frames f
    WHERE f.sketch_storage_key IS NOT NULL
UNION ALL
    -- Sin tenant a propósito: es de la comunidad, pero lo paga la plataforma.
    SELECT NULL, 'spot_photos', p.storage_key, p.size_bytes, p.created_at
    FROM spot_photos p
    WHERE p.storage_key IS NOT NULL
UNION ALL
    SELECT NULL, 'spot_tracks', t.storage_key, t.size_bytes, t.created_at
    FROM spot_tracks t
    WHERE t.storage_key IS NOT NULL
UNION ALL
    -- Las miniaturas que traía dentro un registro de DJI (0105). SÍ llevan
    -- tenant: son del estudio que importó el vuelo, al revés que un spot.
    SELECT fp.tenant_id, 'flight_photos', fp.storage_key, fp.size_bytes, fp.created_at
    FROM flight_photos fp
    WHERE fp.storage_key IS NOT NULL
"""

_STORED_OBJECTS_0043 = """
CREATE VIEW stored_objects
WITH (security_invoker = true) AS
    SELECT d.tenant_id, 'documentos' AS kind, d.storage_key,
           d.size_bytes, d.created_at
    FROM documents d
    WHERE d.storage_key IS NOT NULL
UNION ALL
    SELECT f.tenant_id, 'storyboard', f.sketch_storage_key,
           f.sketch_size_bytes, f.sketch_generated_at
    FROM storyboard_frames f
    WHERE f.sketch_storage_key IS NOT NULL
UNION ALL
    SELECT NULL, 'spot_photos', p.storage_key, p.size_bytes, p.created_at
    FROM spot_photos p
    WHERE p.storage_key IS NOT NULL
UNION ALL
    SELECT NULL, 'spot_tracks', t.storage_key, t.size_bytes, t.created_at
    FROM spot_tracks t
    WHERE t.storage_key IS NOT NULL
"""


# ---------------------------------------------------------------------------
# Las tres puertas del WORKER
# ---------------------------------------------------------------------------

#: Tomar UN trabajo. `FOR UPDATE SKIP LOCKED` para que dos réplicas no se peleen
#: —hoy el worker es singleton (`replicas: 1`), y escribirlo así cuesta nada y
#: quita una mina para el día que deje de serlo— y `ORDER BY created_at, id`
#: porque `now()` es la marca de la TRANSACCIÓN y dos filas escritas juntas
#: empatan al microsegundo (la trampa que se cobró el historial del asistente).
_CLAIM = """
CREATE FUNCTION app_platform_claim_flight_import()
RETURNS SETOF public.flight_import_jobs
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        UPDATE public.flight_import_jobs
           SET status = 'running', started_at = now()
         WHERE id = (
                 SELECT j.id
                   FROM public.flight_import_jobs j
                  WHERE j.status = 'queued'
                  ORDER BY j.created_at, j.id
                  FOR UPDATE SKIP LOCKED
                  LIMIT 1
               )
        RETURNING *;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""
_CLAIM_SIGNATURE = "app_platform_claim_flight_import()"

#: Cerrar el trabajo. Devuelve el número de filas, como `app_apply_subscription()`,
#: para que una escritura que no acertó se registre en vez de contestarse con un
#: silencio.
_FINISH = """
CREATE FUNCTION app_platform_finish_flight_import(
    p_job_id uuid,
    p_status text,
    p_error_code text,
    p_proposal jsonb,
    p_events jsonb,
    p_photos jsonb,
    p_telemetry bytea,
    p_pilot bytea
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    n integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    UPDATE public.flight_import_jobs
       SET status = p_status,
           error_code = p_error_code,
           proposal = p_proposal,
           events = p_events,
           photos = p_photos,
           telemetry = p_telemetry,
           pilot_telemetry = p_pilot,
           -- El `.txt` temporal se borra del bucket al terminar, pase lo que
           -- pase, así que la clave deja de apuntar a nada y decirlo es la
           -- diferencia entre «ya no está» y «nadie lo ha barrido».
           object_key = NULL,
           finished_at = now()
     WHERE id = p_job_id;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""
_FINISH_SIGNATURE = (
    "app_platform_finish_flight_import(uuid, text, text, jsonb, jsonb, jsonb, bytea, bytea)"
)

#: El barrido de lo que nadie confirmó. Devuelve LAS CLAVES antes de borrar,
#: porque después no queda por dónde reconocer los objetos — el orden de la 0069
#: y de `delete_account`. El plazo viaja como PARÁMETRO: cocido aquí, cambiarlo
#: en el dominio dejaría de cambiar nada.
_PURGE = """
CREATE FUNCTION app_platform_purge_flight_imports(p_days integer)
RETURNS TABLE (borrados integer, claves text[])
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    WITH vencidos AS (
        SELECT j.id, j.object_key, j.photos
          FROM public.flight_import_jobs j
         WHERE j.created_at < now() - make_interval(days => p_days)
    ), borradas AS (
        DELETE FROM public.flight_import_jobs
         WHERE id IN (SELECT id FROM vencidos)
        RETURNING id
    )
    SELECT (SELECT count(*) FROM borradas)::int,
           coalesce(
               array_agg(k) FILTER (WHERE k IS NOT NULL),
               '{}'
           )
      INTO borrados, claves
      FROM vencidos v
      LEFT JOIN LATERAL (
          SELECT v.object_key AS k
          UNION ALL
          SELECT foto->>'storage_key'
            FROM jsonb_array_elements(coalesce(v.photos, '[]'::jsonb)) AS foto
      ) AS claves_de_esta ON true;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN NEXT;
END
$$
"""
_PURGE_SIGNATURE = "app_platform_purge_flight_imports(integer)"

#: La ÚNICA definidora que el rol de la aplicación puede ejecutar, y la puerta
#: por la que una propuesta pasa a ser un vuelo. Comprueba el tenant a mano —el
#: interruptor la deja ver todas las filas, así que la frontera tiene que estar
#: escrita— igual que `app_use_extension_token` (0060).
#:
#: Suelta las columnas pesadas en la misma sentencia: el trabajo de DJI ya está
#: copiado en `flight_telemetry`, así que conservarlo aquí sería una segunda
#: copia de la posición de alguien esperando a que un barrido se acuerde.
_CONFIRM = """
CREATE FUNCTION app_confirm_flight_import(p_job_id uuid)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    n integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    UPDATE public.flight_import_jobs
       SET status = 'confirmed',
           confirmed_at = now(),
           proposal = NULL,
           events = NULL,
           photos = NULL,
           telemetry = NULL,
           pilot_telemetry = NULL
     WHERE id = p_job_id
       AND tenant_id = public.app_current_tenant()
       AND status = 'done';
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""
_CONFIRM_SIGNATURE = "app_confirm_flight_import(uuid)"


# ---------------------------------------------------------------------------
# `app_delete_account`: el cuerpo de la 0093 más las dos claves de la caja negra
# ---------------------------------------------------------------------------
#
# Transcrito de la 0093 con UNA adición —una migración no importa de otra— y la
# FIRMA NO SE TOCA: `CREATE OR REPLACE` no puede cambiar las columnas de salida,
# así que devolver las claves nuevas en una columna propia costaría un `DROP` más
# un `CREATE`, o sea una ventana sin función, una ACL perdida y cada llamador de
# las cuatro columnas reescrito. Se ACUMULAN sobre `claves_de_fichero`, que es lo
# que el llamador hace ya con todas: borrarlas del almacén.

_DELETE_ACCOUNT_0105 = """
CREATE OR REPLACE FUNCTION app_delete_account(p_user_id text)
RETURNS TABLE (
    orgs_borradas int,
    spots_recalculados int,
    suscripciones text[],
    claves_de_fichero text[]
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_bloqueada text;
    v_orgs text[];
    v_spots uuid[];
    v_spot uuid;
    v_subs text[];
    v_claves text[];
    prev text;
BEGIN
    -- El freno, antes de tocar nada. Organizaciones donde esta persona
    -- es propietaria, hay más miembros y no hay otro propietario.
    -- `member` y `organization` son de Better Auth y no llevan RLS.
    SELECT o.id INTO v_bloqueada
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id AND m.role = 'owner'
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) > 1
      AND NOT EXISTS (
            SELECT 1 FROM public.member x
            WHERE x."organizationId" = o.id AND x.role = 'owner'
              AND x."userId" <> p_user_id
      )
    LIMIT 1;

    IF v_bloqueada IS NOT NULL THEN
        RAISE EXCEPTION 'sole_owner_with_members'
            USING DETAIL = v_bloqueada;
    END IF;

    -- Las organizaciones que se van con la persona: aquellas en las que
    -- está sola. Donde hay más gente, solo se marcha ella (su fila de
    -- `member` cae por CASCADE al borrar el usuario).
    SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) = 1;

    -- Qué spots ha votado. Se anota AHORA porque el borrado del usuario
    -- se lleva sus votos por CASCADE, y después ya no habría forma de
    -- saber a cuáles hay que recalcularles la media.
    --
    -- Esta lectura NO necesita el interruptor: `spot_ratings_lectura` es
    -- `USING (true)`. Si esa política se aprieta algún día, esto vuelve a salir
    -- vacío en silencio — y `spot_ratings` no tiene política de plataforma que
    -- encender, así que haría falta escribirla.
    SELECT coalesce(array_agg(DISTINCT spot_id), '{}') INTO v_spots
    FROM public.spot_ratings WHERE user_id = p_user_id;

    -- Lo que hay que cancelar y lo que hay que borrar del bucket, anotado
    -- mientras las filas existen y por la MISMA función que las borra (#158).
    -- Las dos tablas llevan `FORCE`, así que sin el interruptor esto devuelve
    -- cero filas y ningún error donde el dueño es un rol ordinario. Cuando lo
    -- preguntaba la ruta —bajo la sesión de la petición, con el contexto puesto
    -- en una sola organización— devolvía la activa y ninguna más.
    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    SELECT coalesce(array_agg(ts.stripe_subscription_id::text), '{}') INTO v_subs
    FROM public.tenant_settings ts
    WHERE ts.tenant_id = ANY(v_orgs)
      AND ts.stripe_subscription_id IS NOT NULL;

    SELECT coalesce(array_agg(d.storage_key::text), '{}') INTO v_claves
    FROM public.documents d
    WHERE d.tenant_id = ANY(v_orgs);

    -- LOS DATOS DE LA CAJA NEGRA (migración 0105). Dos clases de objeto más en
    -- el mismo bucket, y las dos son POSICIÓN de una persona: las miniaturas
    -- que traía el registro de DJI y el `.txt` temporal de una importación que
    -- se quedó a medias. Van DENTRO del interruptor por lo de siempre —las dos
    -- tablas llevan `FORCE`, así que sin él esto devuelve cero filas y ningún
    -- error— y se anotan ANTES de borrar, porque después no queda por dónde
    -- reconocerlas.
    --
    -- Se ACUMULAN sobre `v_claves` en vez de devolverse aparte: la firma de esta
    -- función no se mueve (`CREATE OR REPLACE` no puede cambiar las columnas de
    -- salida sin un `DROP`, o sea una ventana sin función y una ACL perdida), y
    -- quien las consume hace lo mismo con todas — borrarlas del almacén.
    SELECT v_claves || coalesce(array_agg(p.storage_key::text), '{}') INTO v_claves
    FROM public.flight_photos p
    WHERE p.tenant_id = ANY(v_orgs);

    SELECT v_claves || coalesce(array_agg(j.object_key::text), '{}') INTO v_claves
    FROM public.flight_import_jobs j
    WHERE j.tenant_id = ANY(v_orgs) AND j.object_key IS NOT NULL;

    -- LA BOLSA DE EMPLEO (issue #231, decisión 5 del dueño): el autor se va a
    -- NULL por la clave foránea, y en la MISMA transacción sus anuncios vivos se
    -- CIERRAN. Un anuncio sin nadie detrás no puede seguir recibiendo
    -- candidaturas, y dejarlo para el barrido de la noche abre una ventana en la
    -- que alguien se postula a algo que ya no puede contestarle.
    --
    -- Va DENTRO del interruptor y antes de borrar el usuario: `job_postings` es
    -- `FORCE`, así que sin encenderlo este UPDATE se lleva cero filas y no da
    -- ningún error — la trampa que este repositorio lleva once veces documentada
    -- —, y después del borrado no quedaría por dónde reconocerlos.
    UPDATE public.job_postings
       SET status = 'closed', closed_at = now(), updated_at = now()
     WHERE created_by = p_user_id
       AND status IN ('draft', 'published');

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    DELETE FROM public.organization WHERE id = ANY(v_orgs);
    DELETE FROM public."user" WHERE id = p_user_id;

    -- A partir de aquí se tocan spots DE OTRAS PERSONAS, que es el punto de esta
    -- función: `spots_edicion` pide `created_by = app_current_user()` y ninguno
    -- de estos lo cumple.
    --
    -- Desde la 0088 el recálculo NO se escribe aquí: lo hace
    -- `app_refresh_spot_rating`, que es el único escritor de esas dos columnas
    -- en todo el producto. Antes había dos copias de la misma regla —ésta y la
    -- de la ruta de valorar— y la de la ruta llevaba desde la 0029 sin escribir
    -- nada. Una regla con dos copias se separa, y la que se separó aquí es la
    -- que decide qué media enseña el mapa.
    --
    -- La función enciende y restaura `app.platform` por su cuenta, así que este
    -- bucle no necesita envolverse en nada.
    FOREACH v_spot IN ARRAY v_spots LOOP
        PERFORM public.app_refresh_spot_rating(v_spot);
    END LOOP;

    orgs_borradas := coalesce(array_length(v_orgs, 1), 0);
    spots_recalculados := coalesce(array_length(v_spots, 1), 0);
    suscripciones := v_subs;
    claves_de_fichero := v_claves;
    RETURN NEXT;
END
$$
"""

#: El cuerpo de la 0093, para el `downgrade`. Una transcripción, y no puede ser
#: otra cosa.
_DELETE_ACCOUNT_0093 = """
CREATE OR REPLACE FUNCTION app_delete_account(p_user_id text)
RETURNS TABLE (
    orgs_borradas int,
    spots_recalculados int,
    suscripciones text[],
    claves_de_fichero text[]
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_bloqueada text;
    v_orgs text[];
    v_spots uuid[];
    v_spot uuid;
    v_subs text[];
    v_claves text[];
    prev text;
BEGIN
    -- El freno, antes de tocar nada. Organizaciones donde esta persona
    -- es propietaria, hay más miembros y no hay otro propietario.
    -- `member` y `organization` son de Better Auth y no llevan RLS.
    SELECT o.id INTO v_bloqueada
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id AND m.role = 'owner'
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) > 1
      AND NOT EXISTS (
            SELECT 1 FROM public.member x
            WHERE x."organizationId" = o.id AND x.role = 'owner'
              AND x."userId" <> p_user_id
      )
    LIMIT 1;

    IF v_bloqueada IS NOT NULL THEN
        RAISE EXCEPTION 'sole_owner_with_members'
            USING DETAIL = v_bloqueada;
    END IF;

    -- Las organizaciones que se van con la persona: aquellas en las que
    -- está sola. Donde hay más gente, solo se marcha ella (su fila de
    -- `member` cae por CASCADE al borrar el usuario).
    SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) = 1;

    -- Qué spots ha votado. Se anota AHORA porque el borrado del usuario
    -- se lleva sus votos por CASCADE, y después ya no habría forma de
    -- saber a cuáles hay que recalcularles la media.
    --
    -- Esta lectura NO necesita el interruptor: `spot_ratings_lectura` es
    -- `USING (true)`. Si esa política se aprieta algún día, esto vuelve a salir
    -- vacío en silencio — y `spot_ratings` no tiene política de plataforma que
    -- encender, así que haría falta escribirla.
    SELECT coalesce(array_agg(DISTINCT spot_id), '{}') INTO v_spots
    FROM public.spot_ratings WHERE user_id = p_user_id;

    -- Lo que hay que cancelar y lo que hay que borrar del bucket, anotado
    -- mientras las filas existen y por la MISMA función que las borra (#158).
    -- Las dos tablas llevan `FORCE`, así que sin el interruptor esto devuelve
    -- cero filas y ningún error donde el dueño es un rol ordinario. Cuando lo
    -- preguntaba la ruta —bajo la sesión de la petición, con el contexto puesto
    -- en una sola organización— devolvía la activa y ninguna más.
    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    SELECT coalesce(array_agg(ts.stripe_subscription_id::text), '{}') INTO v_subs
    FROM public.tenant_settings ts
    WHERE ts.tenant_id = ANY(v_orgs)
      AND ts.stripe_subscription_id IS NOT NULL;

    SELECT coalesce(array_agg(d.storage_key::text), '{}') INTO v_claves
    FROM public.documents d
    WHERE d.tenant_id = ANY(v_orgs);

    -- LA BOLSA DE EMPLEO (issue #231, decisión 5 del dueño): el autor se va a
    -- NULL por la clave foránea, y en la MISMA transacción sus anuncios vivos se
    -- CIERRAN. Un anuncio sin nadie detrás no puede seguir recibiendo
    -- candidaturas, y dejarlo para el barrido de la noche abre una ventana en la
    -- que alguien se postula a algo que ya no puede contestarle.
    --
    -- Va DENTRO del interruptor y antes de borrar el usuario: `job_postings` es
    -- `FORCE`, así que sin encenderlo este UPDATE se lleva cero filas y no da
    -- ningún error — la trampa que este repositorio lleva once veces documentada
    -- —, y después del borrado no quedaría por dónde reconocerlos.
    UPDATE public.job_postings
       SET status = 'closed', closed_at = now(), updated_at = now()
     WHERE created_by = p_user_id
       AND status IN ('draft', 'published');

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    DELETE FROM public.organization WHERE id = ANY(v_orgs);
    DELETE FROM public."user" WHERE id = p_user_id;

    -- A partir de aquí se tocan spots DE OTRAS PERSONAS, que es el punto de esta
    -- función: `spots_edicion` pide `created_by = app_current_user()` y ninguno
    -- de estos lo cumple.
    --
    -- Desde la 0088 el recálculo NO se escribe aquí: lo hace
    -- `app_refresh_spot_rating`, que es el único escritor de esas dos columnas
    -- en todo el producto. Antes había dos copias de la misma regla —ésta y la
    -- de la ruta de valorar— y la de la ruta llevaba desde la 0029 sin escribir
    -- nada. Una regla con dos copias se separa, y la que se separó aquí es la
    -- que decide qué media enseña el mapa.
    --
    -- La función enciende y restaura `app.platform` por su cuenta, así que este
    -- bucle no necesita envolverse en nada.
    FOREACH v_spot IN ARRAY v_spots LOOP
        PERFORM public.app_refresh_spot_rating(v_spot);
    END LOOP;

    orgs_borradas := coalesce(array_length(v_orgs, 1), 0);
    spots_recalculados := coalesce(array_length(v_spots, 1), 0);
    suscripciones := v_subs;
    claves_de_fichero := v_claves;
    RETURN NEXT;
END
$$
"""


def upgrade() -> None:
    conn = op.get_bind()

    # --- `flights`: la tercera fuente y lo que solo trae DJI -----------------
    #
    # `NULL` en todo el bloque sigue significando «esta fila se tecleó», que es
    # el 100% de lo que hay y un estado legítimo (0062).
    op.execute("ALTER TABLE flights DROP CONSTRAINT flights_log_source_conocida")
    op.create_check_constraint(
        "flights_log_source_conocida",
        "flights",
        f"log_source IS NULL OR log_source IN ({_quoted(_LOG_SOURCES)})",
    )

    for column, kind in (
        ("aircraft_name", sa.String(60)),
        ("aircraft_sn", sa.String(32)),
        ("battery_sn", sa.String(32)),
        ("camera_sn", sa.String(32)),
        ("rc_sn", sa.String(32)),
        ("app_version", sa.String(20)),
        ("firmware", sa.String(20)),
        ("photo_count", sa.Integer()),
        ("video_seconds", sa.Integer()),
    ):
        op.add_column("flights", sa.Column(column, kind))

    op.create_check_constraint(
        "ck_flights_photo_count",
        "flights",
        "photo_count IS NULL OR photo_count >= 0",
    )
    op.create_check_constraint(
        "ck_flights_video_seconds",
        "flights",
        "video_seconds IS NULL OR video_seconds >= 0",
    )

    # El destino de las claves foráneas COMPUESTAS de abajo. Sin él, una
    # telemetría del tenant A colgando del vuelo de B es escribible, y la
    # cascada se la llevaría sin pasar por ninguna política (0061).
    op.create_unique_constraint("uq_flights_id_tenant", "flights", ["id", "tenant_id"])

    # --- `flight_telemetry` --------------------------------------------------
    op.create_table(
        _TELEMETRY,
        sa.Column("flight_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        # Frecuencia REAL de muestreo, calculada sobre el propio registro. No es
        # un ajuste: es lo que hace legible el eje de tiempo de la pantalla.
        sa.Column("sample_hz", sa.Numeric(6, 3)),
        sa.Column("point_count", sa.Integer(), nullable=False),
        # `replay.v1`: cabecera JSON + arrays tipados, todo en gzip. El formato
        # lo escriben y lo leen `aerset_domain.djilog.encode_replay` y
        # `decode_replay`, que viven juntos a propósito.
        sa.Column("blob", sa.LargeBinary(), nullable=False),
        # La serie del PILOTO, aparte para poder borrarse sola. Ver la cabecera.
        sa.Column("pilot_blob", sa.LargeBinary()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
            name="fk_flight_telemetry_flight",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organization.id"],
            ondelete="CASCADE",
            name="fk_flight_telemetry_tenant",
        ),
        sa.CheckConstraint("point_count > 0", name="ck_flight_telemetry_point_count"),
        sa.CheckConstraint(
            "sample_hz IS NULL OR sample_hz > 0", name="ck_flight_telemetry_sample_hz"
        ),
    )
    op.create_index("ix_flight_telemetry_tenant", _TELEMETRY, ["tenant_id"])

    # TOAST comprime por defecto y lo que hay dentro ya es gzip: `EXTERNAL`
    # guarda fuera de línea SIN intentar comprimir.
    op.execute(f"ALTER TABLE {_TELEMETRY} ALTER COLUMN blob SET STORAGE EXTERNAL")
    op.execute(f"ALTER TABLE {_TELEMETRY} ALTER COLUMN pilot_blob SET STORAGE EXTERNAL")

    # --- `flight_events` -----------------------------------------------------
    op.create_table(
        _EVENTS,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("flight_id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        # Milisegundos desde el primer fotograma, que es el mismo origen que el
        # `t_ms[]` del blob. Dos relojes para una línea de tiempo se separan.
        sa.Column("t_ms", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        # El identificador estable (el nombre del modo, `link_loss`…). Se separa
        # del mensaje por lo mismo que `errors.Coded`: una clave derivada de una
        # frase deja de ser estable en cuanto alguien corrige una errata.
        sa.Column("code", sa.String(60), nullable=False),
        sa.Column("message", sa.Text()),
        sa.ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
            name="fk_flight_events_flight",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organization.id"],
            ondelete="CASCADE",
            name="fk_flight_events_tenant",
        ),
        sa.CheckConstraint(f"kind IN ({_quoted(_EVENT_KINDS)})", name="ck_flight_events_kind"),
        sa.CheckConstraint(
            f"severity IN ({_quoted(_SEVERITIES)})", name="ck_flight_events_severity"
        ),
        sa.CheckConstraint("t_ms >= 0", name="ck_flight_events_t_ms"),
    )
    op.create_index("ix_flight_events_flight", _EVENTS, ["flight_id", "t_ms"])
    op.create_index("ix_flight_events_tenant", _EVENTS, ["tenant_id"])

    # --- `flight_photos` -----------------------------------------------------
    op.create_table(
        _PHOTOS,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("flight_id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        # El formato guarda hasta cuatro «moment pictures» y su índice es lo
        # único que las ordena.
        sa.Column("slot", sa.SmallInteger(), nullable=False),
        # `NULL` a propósito y no un cero: el formato NO fecha cada foto, así
        # que el instante no se inventa. La pantalla la sitúa por el pulso de
        # `isPhoto` de la serie.
        sa.Column("t_ms", sa.Integer()),
        sa.Column("lat", sa.Float()),
        sa.Column("lon", sa.Float()),
        sa.Column("storage_key", sa.String(300), nullable=False),
        sa.Column("size_bytes", sa.Integer()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
            name="fk_flight_photos_flight",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organization.id"],
            ondelete="CASCADE",
            name="fk_flight_photos_tenant",
        ),
        sa.CheckConstraint("slot BETWEEN 1 AND 4", name="ck_flight_photos_slot"),
        sa.CheckConstraint("t_ms IS NULL OR t_ms >= 0", name="ck_flight_photos_t_ms"),
        sa.CheckConstraint(
            "(lat IS NULL) = (lon IS NULL)", name="ck_flight_photos_coordinates_travel_together"
        ),
        sa.CheckConstraint(
            "lat IS NULL OR (lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180)",
            name="ck_flight_photos_coordinates_in_range",
        ),
        sa.UniqueConstraint("flight_id", "slot", name="uq_flight_photos_slot"),
    )
    op.create_index("ix_flight_photos_tenant", _PHOTOS, ["tenant_id"])

    # --- `flight_import_jobs` ------------------------------------------------
    op.create_table(
        _JOBS,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Quién lo pidió. `SET NULL` como `job_postings.created_by`: la fila
        # sobrevive como traza sin autor, y el derecho de alguien a borrarse no
        # lo bloquea haber subido un registro.
        sa.Column(
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("status", sa.String(12), nullable=False, server_default="queued"),
        # El `.txt` TEMPORAL en el bucket. Se pone a NULL en la misma sentencia
        # que dice que el trabajo terminó, porque para entonces ya no está.
        sa.Column("object_key", sa.String(300)),
        sa.Column("original_filename", sa.String(255)),
        # sha256 del fichero. No es una caché de llavero (ver la cabecera): es lo
        # que permite reconocer que dos importaciones son del mismo vuelo sin
        # guardar el fichero.
        sa.Column("log_sha256", sa.String(64)),
        # El consentimiento: se pide a DJI la clave para descifrar EN NUESTRO
        # servidor. Es contractual (acuerdo de la API de DJI, #242) y por eso es
        # una columna y no un booleano en una pantalla.
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=False),
        # Lo que ve el piloto antes de decidir.
        sa.Column("proposal", JSONB),
        # El trabajo de DJI, guardado hasta que confirme. Ver la cabecera.
        sa.Column("events", JSONB),
        sa.Column("photos", JSONB),
        sa.Column("telemetry", sa.LargeBinary()),
        sa.Column("pilot_telemetry", sa.LargeBinary()),
        # La clave del catálogo de negativas (`dji.unavailable`,
        # `dji.unsupported_version`…), nunca una frase: la frase la compone
        # `refusal()` en el idioma de quien lee.
        sa.Column("error_code", sa.String(60)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            f"status IN ({_quoted(_JOB_STATUS)})", name="ck_flight_import_jobs_status"
        ),
        sa.CheckConstraint(
            "log_sha256 IS NULL OR log_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_flight_import_jobs_sha256",
        ),
        # Un fallo sin clave es un fallo que nadie puede contar ni traducir.
        sa.CheckConstraint(
            "status <> 'failed' OR error_code IS NOT NULL",
            name="ck_flight_import_jobs_failure_is_keyed",
        ),
    )
    op.create_index("ix_flight_import_jobs_tenant", _JOBS, ["tenant_id", "created_at"])
    # La consulta del worker: la cola. Parcial, porque `done` y `confirmed` son
    # casi todas las filas y no se toman nunca.
    op.create_index(
        "ix_flight_import_jobs_queue",
        _JOBS,
        ["created_at"],
        postgresql_where=sa.text("status = 'queued'"),
    )

    op.execute(f"ALTER TABLE {_JOBS} ALTER COLUMN telemetry SET STORAGE EXTERNAL")
    op.execute(f"ALTER TABLE {_JOBS} ALTER COLUMN pilot_telemetry SET STORAGE EXTERNAL")

    # --- La frontera ---------------------------------------------------------
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    # Tenant, en las DOS direcciones. `FOR ALL` con `USING` y `WITH CHECK`, que
    # es la forma de `flights` (0010): sin el `WITH CHECK` un `UPDATE` podría
    # mover una fila al tenant de otro y no daría ningún error.
    for table in (_TELEMETRY, _EVENTS, _PHOTOS, _JOBS):
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} FOR ALL "
            "USING (tenant_id = app_current_tenant()) "
            "WITH CHECK (tenant_id = app_current_tenant())"
        )

    # Plataforma, SOLO donde alguien lee de verdad (ver la tabla de la cabecera).
    op.execute(_platform_policy(_PHOTOS, "SELECT"))
    for cmd in ("SELECT", "UPDATE", "DELETE"):
        op.execute(_platform_policy(_JOBS, cmd))

    # --- Los REVOKE, explícitos ---------------------------------------------
    #
    # La 0026 reparte los cuatro permisos a toda tabla nueva, así que lo que no
    # se revoca aquí está concedido — y un `REVOKE` de columna sobre un `GRANT`
    # de tabla no quita nada, hay que revocar la tabla y conceder las columnas.
    op.execute(f"REVOKE UPDATE, DELETE ON {_JOBS} FROM {_APP_ROLE}")
    op.execute(f"REVOKE INSERT ON {_JOBS} FROM {_APP_ROLE}")
    op.execute(f"GRANT INSERT ({', '.join(_JOB_COLUMNS_THE_API_WRITES)}) ON {_JOBS} TO {_APP_ROLE}")

    # --- La vista del almacén ------------------------------------------------
    op.execute("DROP VIEW IF EXISTS stored_objects")
    op.execute(_STORED_OBJECTS_0105)
    op.execute(f"GRANT SELECT ON stored_objects TO {_APP_ROLE}")

    # --- Las cuatro definidoras ---------------------------------------------
    for body, signature in (
        (_CLAIM, _CLAIM_SIGNATURE),
        (_FINISH, _FINISH_SIGNATURE),
        (_PURGE, _PURGE_SIGNATURE),
        (_CONFIRM, _CONFIRM_SIGNATURE),
    ):
        op.execute(body)
        # Una definidora abierta a `PUBLIC` sobre estas tablas es la telemetría
        # de todo el mundo servida a quien tenga la conexión de la aplicación
        # (el agujero que la 0063 encontró en `app_tenant_by_domain`).
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")

    op.execute(f"GRANT EXECUTE ON FUNCTION {_CONFIRM_SIGNATURE} TO {_APP_ROLE}")

    op.execute(_DELETE_ACCOUNT_0105)

    # --- Lo que se lee DE VUELTA --------------------------------------------
    #
    # Tres comprobaciones porque contestan tres preguntas distintas, y una
    # migración que solo comprueba que no ha levantado no comprueba nada (0095,
    # 0098, 0104). Ninguna pasa por la RLS: son catálogos.
    forced = (
        conn.execute(
            sa.text(
                "SELECT relname FROM pg_class WHERE relname = ANY(:t) AND NOT relforcerowsecurity"
            ),
            {"t": list(_TABLES)},
        )
        .scalars()
        .all()
    )
    if forced:
        raise RuntimeError(f"estas tablas no salieron FORCE: {sorted(forced)}")

    open_to_public = (
        conn.execute(
            sa.text(
                "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public' AND p.proname = ANY(:names) "
                "AND (p.proacl IS NULL OR array_to_string(p.proacl, ',') LIKE '%=X/%' "
                "     AND array_to_string(p.proacl, ',') LIKE '%,=X/%')"
            ),
            {
                "names": [
                    "app_platform_claim_flight_import",
                    "app_platform_finish_flight_import",
                    "app_platform_purge_flight_imports",
                    "app_confirm_flight_import",
                ]
            },
        )
        .scalars()
        .all()
    )
    if open_to_public:
        raise RuntimeError(
            f"estas definidoras salieron ejecutables por PUBLIC: {sorted(open_to_public)}"
        )

    may_insert_proposal = conn.execute(
        sa.text("SELECT has_column_privilege(:r, :t, 'proposal', 'INSERT')"),
        {"r": _APP_ROLE, "t": _JOBS},
    ).scalar_one()
    if may_insert_proposal:
        raise RuntimeError(
            f"{_APP_ROLE} puede escribir {_JOBS}.proposal. La propuesta sale del "
            "descifrado y no de un cuerpo de petición; el GRANT por columna es lo "
            "que lo hace cierto."
        )

    photos_in_view = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_views WHERE viewname = 'stored_objects' "
            "AND definition LIKE '%flight_photos%'"
        )
    ).scalar_one()
    if not photos_in_view:
        raise RuntimeError(
            "`stored_objects` no nombra `flight_photos`: el barrido del worker "
            "denunciaría cada miniatura como huérfana, cada noche y a nivel ERROR."
        )

    print(
        f"0105 · {len(_TABLES)} tablas FORCE, 4 definidoras cerradas a PUBLIC, "
        f"{_APP_ROLE} sin INSERT sobre la propuesta, `stored_objects` con las fotos."
    )


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_CONFIRM_SIGNATURE}")
    op.execute(f"DROP FUNCTION IF EXISTS {_PURGE_SIGNATURE}")
    op.execute(f"DROP FUNCTION IF EXISTS {_FINISH_SIGNATURE}")
    op.execute(f"DROP FUNCTION IF EXISTS {_CLAIM_SIGNATURE}")

    # La vista antes que la tabla: es `security_invoker` sobre `flight_photos`.
    op.execute("DROP VIEW IF EXISTS stored_objects")
    op.execute(_STORED_OBJECTS_0043)
    op.execute(f"GRANT SELECT ON stored_objects TO {_APP_ROLE}")

    op.execute(_DELETE_ACCOUNT_0093)

    # Las políticas, los índices y los `CHECK` se van con las tablas.
    for table in reversed(_TABLES):
        op.drop_table(table)

    op.drop_constraint("uq_flights_id_tenant", "flights", type_="unique")
    op.drop_constraint("ck_flights_video_seconds", "flights", type_="check")
    op.drop_constraint("ck_flights_photo_count", "flights", type_="check")
    for column in (
        "video_seconds",
        "photo_count",
        "firmware",
        "app_version",
        "rc_sn",
        "camera_sn",
        "battery_sn",
        "aircraft_sn",
        "aircraft_name",
    ):
        op.drop_column("flights", column)

    op.drop_constraint("flights_log_source_conocida", "flights", type_="check")
    op.create_check_constraint(
        "flights_log_source_conocida",
        "flights",
        "log_source IS NULL OR log_source IN ('LITCHI', 'AIRDATA')",
    )
