# SPDX-License-Identifier: AGPL-3.0-or-later
"""The site is FILMED before take-off: the pre-flight video of «Rodando» (#370).

Revision ID: 0156
Revises: 0155
Create Date: 2026-10-01

## What

Before flying, the crew records up to 30 seconds turning around the take-off
point (the owner: trees, power lines, the landing pad, the aircraft's state, the
sun, stones, the kind of ground). The API stores the clip and up to four small
keyframes the client drew, and rings the worker; the WORKER asks Gemini to read
the clip and writes back a structured reading — what is seen, where, when in the
clip, how sure — plus checklist lines it PROPOSES. The pilot ticks them by hand,
through the session's existing event route. The rules of what may be written live
in `aerset_domain/preflight_video.py`.

## Two tables, the STUDIO's

`preflight_videos` (one row per clip) and `preflight_video_frames` (its
keyframes). Tenant class, the 0150 shape: `tenant_id` + `ENABLE` + `FORCE` +
`tenant_isolation` both ways, and every key COMPOSITE — `(session_id, tenant_id)`
→ `shoot_sessions`, `(flight_id, tenant_id)` → `flights`, `(video_id, tenant_id)`
→ `preflight_videos` — because referential actions do not go through RLS.

- **The session owns the clip** (`CASCADE`): deleting the shoot takes its
  sessions and their videos.
- **The flight only POINTS at it** (`ON DELETE SET NULL (flight_id)`, PG15+'s
  column list, so `tenant_id` is not nulled with it): the logbook proposal of a
  session names its videos and the flight created from it carries them; deleting
  the flight unlinks, it does not destroy the record of the site.

## Retention: the VIDEO goes after 30 days, the reading and the frames stay

`video_expires_at` is written at insert (`created_at` + the domain's
`VIDEO_RETENTION_DAYS`, so the screen can say the date). The worker's daily sweep
calls `app_platform_expire_preflight_videos()`, which blanks `video_key` and stamps
`video_deleted_at` in ONE statement and hands the keys back, and deletes the
objects after the commit — rows, COMMIT, bucket, the house order. A row whose
clip expired before it was read is closed `failed` with
`preflight_video.video_gone`, never left queued for ever.

## The queue

Claimed across every studio, so it is the one thing that cannot be done by
setting `app.tenant_id`: `app_platform_claim_preflight_video()` and
`app_platform_finish_preflight_video(...)` behind 0052's switch, granted to
nobody (the worker is the owner) — the 0110 shape. A row left `running` by a
worker that died is claimed again after 15 minutes, three attempts at most.
Everything the job reads after the claim (the session, the checklist, the
quota's `usage_events`) it reads and writes as the TENANT, because the row
names its studio.

## Grants, narrowed and READ BACK

- `aerset_app` on `preflight_videos`: `SELECT`, `INSERT` on the columns the API
  writes, `UPDATE (flight_id)` (the flight created from the proposal) and
  `DELETE` (a person removes a clip that shows somebody who did not want to be
  in it). The status, the reading and the expiry are the worker's.
- `aerset_app` on `preflight_video_frames`: `SELECT, INSERT, DELETE`.
- `aerset_agent`: nothing on either (its tables are a written list, 0129).

## Also here, because they move with the table

- `stored_objects` gains the clip and the frames (the orphan/ghost sweep).
- `app_delete_account()` hands back both families of keys.
- `model_choices` gains the `preflight_video` surface (the reading's model is
  chosen per plan from the panel like the others).

Probes write as a TENANT (the cluster's migration role is `NOSUPERUSER
NOBYPASSRLS`; CLAUDE.md «Las sondas de una migración escriben como un TENANT»).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0156"
down_revision = "0155"
branch_labels = None
depends_on = None

_VIDEOS = "preflight_videos"
_FRAMES = "preflight_video_frames"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

#: THE SAME LISTS as `aerset_domain/preflight_video.py` (`STATUSES`, the keys of
#: `CONTAINERS`, `MAX_VIDEO_BYTES`, `MAX_DURATION_MS + DURATION_TOLERANCE_MS`,
#: `FRAME_MAX_BYTES`), crossed by `test_preflight_video.py`. A migration imports
#: from neither.
_STATUSES = ("queued", "running", "done", "failed")
_CONTAINERS = ("video/mp4", "video/quicktime", "video/webm")
_MAX_VIDEO_BYTES = 48 * 1024 * 1024
_MAX_DURATION_MS = 31_500
_FRAME_MAX_BYTES = 160 * 1024
_LOCALES = ("es", "en")
_COLUMNS_THE_API_WRITES = (
    "tenant_id",
    "session_id",
    "created_by",
    "locale",
    "model",
    "video_key",
    "video_bytes",
    "content_type",
    "duration_ms",
    "video_expires_at",
)

_SURFACES_BEFORE = ("asistente", "ocr", "storyboard", "voice_alerts", "voice_answers")
_SURFACES = (
    "asistente",
    "ocr",
    "storyboard",
    "voice_alerts",
    "voice_answers",
    "preflight_video",
)

#: A row left `running` this long by a worker that died is claimed again.
_STALE = "15 minutes"
_MAX_ATTEMPTS = 3


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


_CLAIM = f"""
CREATE FUNCTION app_platform_claim_preflight_video()
RETURNS SETOF public.{_VIDEOS}
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        UPDATE public.{_VIDEOS}
           SET status = 'running', attempts = attempts + 1, updated_at = now()
         WHERE id = (
                 SELECT v.id
                   FROM public.{_VIDEOS} v
                  WHERE v.video_key IS NOT NULL
                    AND v.attempts < {_MAX_ATTEMPTS}
                    AND (v.status = 'queued'
                         OR (v.status = 'running'
                             AND v.updated_at < now() - interval '{_STALE}'))
                  ORDER BY v.created_at, v.id
                  FOR UPDATE SKIP LOCKED
                  LIMIT 1
               )
        RETURNING *;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""
_CLAIM_SIGNATURE = "app_platform_claim_preflight_video()"

#: Argument order is the worker's `_FINISH` literally: (:id, :status, :error_code, :reading).
_FINISH = f"""
CREATE FUNCTION app_platform_finish_preflight_video(
    p_video_id uuid,
    p_status text,
    p_error_code text,
    p_reading jsonb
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
    UPDATE public.{_VIDEOS}
       SET status = p_status,
           error_code = p_error_code,
           reading = p_reading,
           read_at = CASE WHEN p_status = 'done' THEN now() ELSE read_at END,
           updated_at = now()
     WHERE id = p_video_id;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""
_FINISH_SIGNATURE = "app_platform_finish_preflight_video(uuid, text, text, jsonb)"

#: The retention, in ONE door: closes what can never be read any more, blanks the
#: expired keys and hands them back for the worker to delete AFTER its commit.
_EXPIRE = f"""
CREATE FUNCTION app_platform_expire_preflight_videos()
RETURNS TABLE (tenant_id text, video_id uuid, video_key text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    -- A clip that ran out of attempts is closed: «running» for ever is a screen
    -- that says «Analizando…» for ever.
    UPDATE public.{_VIDEOS} v
       SET status = 'failed', error_code = 'preflight_video.reading_failed',
           updated_at = now()
     WHERE v.status = 'running' AND v.attempts >= {_MAX_ATTEMPTS}
       AND v.updated_at < now() - interval '{_STALE}';

    -- A clip that expired before anybody read it can never be read now.
    UPDATE public.{_VIDEOS} v
       SET status = 'failed', error_code = 'preflight_video.video_gone',
           updated_at = now()
     WHERE v.status IN ('queued', 'running') AND v.video_key IS NOT NULL
       AND v.video_expires_at <= now();

    RETURN QUERY
        WITH gone AS (
            SELECT v.id, v.video_key AS old_key
              FROM public.{_VIDEOS} v
             WHERE v.video_key IS NOT NULL AND v.video_expires_at <= now()
             FOR UPDATE
        )
        UPDATE public.{_VIDEOS} v
           SET video_key = NULL, video_deleted_at = now(), updated_at = now()
          FROM gone
         WHERE v.id = gone.id
        RETURNING v.tenant_id::text, v.id, gone.old_key::text;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""
_EXPIRE_SIGNATURE = "app_platform_expire_preflight_videos()"

_VIEW = r"""
CREATE OR REPLACE VIEW stored_objects WITH (security_invoker = true) AS
 SELECT d.tenant_id,
    'documentos'::text AS kind,
    d.storage_key,
    d.size_bytes,
    d.created_at
   FROM documents d
  WHERE d.storage_key IS NOT NULL
UNION ALL
 SELECT f.tenant_id,
    'storyboard'::text AS kind,
    f.sketch_storage_key AS storage_key,
    f.sketch_size_bytes AS size_bytes,
    f.sketch_generated_at AS created_at
   FROM storyboard_frames f
  WHERE f.sketch_storage_key IS NOT NULL
UNION ALL
 SELECT NULL::text AS tenant_id,
    'spot_photos'::text AS kind,
    p.storage_key,
    p.size_bytes,
    p.created_at
   FROM spot_photos p
  WHERE p.storage_key IS NOT NULL
UNION ALL
 SELECT NULL::text AS tenant_id,
    'spot_photos'::text AS kind,
    p.display_key AS storage_key,
    p.display_bytes AS size_bytes,
    p.created_at
   FROM spot_photos p
  WHERE p.display_key IS NOT NULL
UNION ALL
 SELECT NULL::text AS tenant_id,
    'spot_tracks'::text AS kind,
    t.storage_key,
    t.size_bytes,
    t.created_at
   FROM spot_tracks t
  WHERE t.storage_key IS NOT NULL
UNION ALL
 SELECT fp.tenant_id,
    'flight_photos'::text AS kind,
    fp.storage_key,
    fp.size_bytes,
    fp.created_at
   FROM flight_photos fp
  WHERE fp.storage_key IS NOT NULL
UNION ALL
 SELECT a.tenant_id,
    'documentos'::text AS kind,
    a.storage_key,
    a.size_bytes,
    a.created_at
   FROM occurrence_attachments a
UNION ALL
 SELECT pr.tenant_id,
    'storyboard'::text AS kind,
    pr.banner_storage_key AS storage_key,
    pr.banner_size_bytes AS size_bytes,
    pr.banner_generated_at AS created_at
   FROM projects pr
  WHERE pr.banner_storage_key IS NOT NULL
UNION ALL
 SELECT fm.tenant_id,
    'flight_media'::text AS kind,
    fm.thumb_key AS storage_key,
    fm.thumb_bytes AS size_bytes,
    fm.created_at
   FROM flight_media fm
  WHERE fm.thumb_key IS NOT NULL
UNION ALL
 SELECT pv.tenant_id,
    'preflight_video'::text AS kind,
    pv.video_key AS storage_key,
    pv.video_bytes::integer AS size_bytes,
    pv.created_at
   FROM preflight_videos pv
  WHERE pv.video_key IS NOT NULL
UNION ALL
 SELECT pf.tenant_id,
    'preflight_frame'::text AS kind,
    pf.storage_key,
    pf.size_bytes,
    pf.created_at
   FROM preflight_video_frames pf
"""

#: 0155's definition for the way down: this one without its last two branches.
_VIEW_0155 = _VIEW[: _VIEW.index("UNION ALL\n SELECT pv.tenant_id")]

#: `app_delete_account()` with ONE block added (the pre-flight videos and their
#: frames), the rest transcribed from 0155 verbatim — a migration cannot import
#: another, and the only difference between the two bodies must be this block.
_DELETE_ACCOUNT_0156 = """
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

    -- THE HISTORY EXPORT'S ARCHIVE (migration 0117, wave 64b, issue #248). The
    -- densest single object this product ever builds about a person: the whole
    -- logbook with its telemetry, as one ZIP or one PDF. Its ROW went with the
    -- account already, by cascade; its BYTES stayed in the bucket until the
    -- ephemeral sweep reached them, which for `KIND_HISTORY_EXPORT` is seven
    -- days. `flight_import_jobs.object_key` right above is ephemeral too and IS
    -- handed back, and the two had to agree.
    --
    -- Same three properties as every SELECT above it: inside the platform switch
    -- (`history_export_jobs` is FORCE, so without it this is zero rows and no
    -- error), before the DELETE (afterwards there is nothing left to recognise
    -- them by), and ACCUMULATED onto `v_claves` rather than returned apart,
    -- because the signature does not move and the caller does the same thing
    -- with every key in it — delete it from the store.
    SELECT v_claves || coalesce(array_agg(h.object_key::text), '{}') INTO v_claves
    FROM public.history_export_jobs h
    WHERE h.tenant_id = ANY(v_orgs) AND h.object_key IS NOT NULL;

    -- THE MATCHED THUMBNAILS (migration 0155). The small WebP the browser made of
    -- each photo and video of the card a person matched to a flight: it carries
    -- the second and the place a picture was taken, so it is a position of a
    -- person like the two families above. Same three properties: inside the
    -- switch (`flight_media` is FORCE), before the DELETE, accumulated onto
    -- `v_claves` because the signature does not move.
    SELECT v_claves || coalesce(array_agg(m.thumb_key::text), '{}') INTO v_claves
    FROM public.flight_media m
    WHERE m.tenant_id = ANY(v_orgs) AND m.thumb_key IS NOT NULL;

    -- THE PRE-FLIGHT VIDEO OF «RODANDO» (migration 0156, issue #370). The clip
    -- recorded around the take-off point — a place and, by accident, whoever
    -- walked through it — and its keyframes. Same three properties as the
    -- families above: inside the switch (both tables are FORCE), before the
    -- DELETE (the cascade takes the rows and nothing would name the objects
    -- afterwards), and accumulated onto `v_claves` because the signature does
    -- not move.
    SELECT v_claves || coalesce(array_agg(v.video_key::text), '{}') INTO v_claves
    FROM public.preflight_videos v
    WHERE v.tenant_id = ANY(v_orgs) AND v.video_key IS NOT NULL;

    SELECT v_claves || coalesce(array_agg(f.storage_key::text), '{}') INTO v_claves
    FROM public.preflight_video_frames f
    WHERE f.tenant_id = ANY(v_orgs);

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

#: 0155's body, for the way down.
_DELETE_ACCOUNT_0155 = """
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

    -- THE HISTORY EXPORT'S ARCHIVE (migration 0117, wave 64b, issue #248). The
    -- densest single object this product ever builds about a person: the whole
    -- logbook with its telemetry, as one ZIP or one PDF. Its ROW went with the
    -- account already, by cascade; its BYTES stayed in the bucket until the
    -- ephemeral sweep reached them, which for `KIND_HISTORY_EXPORT` is seven
    -- days. `flight_import_jobs.object_key` right above is ephemeral too and IS
    -- handed back, and the two had to agree.
    --
    -- Same three properties as every SELECT above it: inside the platform switch
    -- (`history_export_jobs` is FORCE, so without it this is zero rows and no
    -- error), before the DELETE (afterwards there is nothing left to recognise
    -- them by), and ACCUMULATED onto `v_claves` rather than returned apart,
    -- because the signature does not move and the caller does the same thing
    -- with every key in it — delete it from the store.
    SELECT v_claves || coalesce(array_agg(h.object_key::text), '{}') INTO v_claves
    FROM public.history_export_jobs h
    WHERE h.tenant_id = ANY(v_orgs) AND h.object_key IS NOT NULL;

    -- THE MATCHED THUMBNAILS (migration 0155). The small WebP the browser made of
    -- each photo and video of the card a person matched to a flight: it carries
    -- the second and the place a picture was taken, so it is a position of a
    -- person like the two families above. Same three properties: inside the
    -- switch (`flight_media` is FORCE), before the DELETE, accumulated onto
    -- `v_claves` because the signature does not move.
    SELECT v_claves || coalesce(array_agg(m.thumb_key::text), '{}') INTO v_claves
    FROM public.flight_media m
    WHERE m.tenant_id = ANY(v_orgs) AND m.thumb_key IS NOT NULL;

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


def _platform_policy(table: str, cmd: str) -> str:
    """0105's platform policy: TO the owner and behind the switch."""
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


def _held(conn: sa.Connection, role: str, table: str) -> set[str]:
    return {
        privilege
        for privilege in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": f"public.{table}", "priv": privilege},
        ).scalar_one()
    }


def _columns_with(conn: sa.Connection, role: str, table: str, privilege: str) -> set[str]:
    """The columns `role` may `privilege`: column grants are invisible to the table check."""
    rows = conn.execute(
        sa.text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": table},
    ).scalars()
    return {
        column
        for column in rows
        if conn.execute(
            sa.text("SELECT has_column_privilege(:role, :tbl, :col, :priv)"),
            {"role": role, "tbl": f"public.{table}", "col": column, "priv": privilege},
        ).scalar_one()
    }


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def upgrade() -> None:
    conn = op.get_bind()

    op.execute(
        f"""
        CREATE TABLE {_VIDEOS} (
            id               uuid PRIMARY KEY DEFAULT uuidv7(),
            tenant_id        text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,
            session_id       uuid NOT NULL,
            flight_id        uuid,
            created_by       text REFERENCES "user"(id) ON DELETE SET NULL,
            status           varchar(12) NOT NULL DEFAULT 'queued',
            attempts         smallint NOT NULL DEFAULT 0,
            error_code       varchar(60),
            locale           varchar(5) NOT NULL DEFAULT 'es',
            model            varchar(80) NOT NULL,
            video_key        varchar(300),
            video_bytes      bigint NOT NULL,
            content_type     varchar(40) NOT NULL,
            duration_ms      integer NOT NULL,
            video_expires_at timestamptz NOT NULL,
            video_deleted_at timestamptz,
            reading          jsonb,
            read_at          timestamptz,
            created_at       timestamptz NOT NULL DEFAULT now(),
            updated_at       timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_{_VIDEOS}_id_tenant UNIQUE (id, tenant_id),
            CONSTRAINT fk_{_VIDEOS}_session FOREIGN KEY (session_id, tenant_id)
                REFERENCES shoot_sessions (id, tenant_id) ON DELETE CASCADE,
            CONSTRAINT fk_{_VIDEOS}_flight FOREIGN KEY (flight_id, tenant_id)
                REFERENCES flights (id, tenant_id) ON DELETE SET NULL (flight_id),
            CONSTRAINT ck_{_VIDEOS}_status CHECK (status IN ({_in(_STATUSES)})),
            CONSTRAINT ck_{_VIDEOS}_failure_is_keyed
                CHECK (status <> 'failed' OR error_code IS NOT NULL),
            CONSTRAINT ck_{_VIDEOS}_done_has_a_reading
                CHECK ((status = 'done') = (reading IS NOT NULL)),
            CONSTRAINT ck_{_VIDEOS}_locale CHECK (locale IN ({_in(_LOCALES)})),
            CONSTRAINT ck_{_VIDEOS}_container CHECK (content_type IN ({_in(_CONTAINERS)})),
            CONSTRAINT ck_{_VIDEOS}_size CHECK (video_bytes BETWEEN 1 AND {_MAX_VIDEO_BYTES}),
            CONSTRAINT ck_{_VIDEOS}_duration
                CHECK (duration_ms BETWEEN 1 AND {_MAX_DURATION_MS}),
            CONSTRAINT ck_{_VIDEOS}_key_or_deleted
                CHECK ((video_key IS NULL) = (video_deleted_at IS NOT NULL)),
            CONSTRAINT ck_{_VIDEOS}_attempts CHECK (attempts BETWEEN 0 AND 10)
        )
        """
    )
    # The claim walks the queue oldest first; the sweep walks the expiries.
    op.execute(f"CREATE INDEX ix_{_VIDEOS}_queue ON {_VIDEOS} (status, created_at, id)")
    op.execute(
        f"CREATE INDEX ix_{_VIDEOS}_session ON {_VIDEOS} (tenant_id, session_id, created_at)"
    )
    op.execute(
        f"CREATE INDEX ix_{_VIDEOS}_flight ON {_VIDEOS} (flight_id) WHERE flight_id IS NOT NULL"
    )
    op.execute(
        f"CREATE INDEX ix_{_VIDEOS}_expiry ON {_VIDEOS} (video_expires_at) "
        "WHERE video_key IS NOT NULL"
    )

    op.execute(
        f"""
        CREATE TABLE {_FRAMES} (
            id          uuid PRIMARY KEY DEFAULT uuidv7(),
            tenant_id   text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,
            video_id    uuid NOT NULL,
            t_ms        integer NOT NULL,
            storage_key varchar(300) NOT NULL,
            size_bytes  integer NOT NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT fk_{_FRAMES}_video FOREIGN KEY (video_id, tenant_id)
                REFERENCES {_VIDEOS} (id, tenant_id) ON DELETE CASCADE,
            CONSTRAINT uq_{_FRAMES}_moment UNIQUE (video_id, t_ms),
            CONSTRAINT ck_{_FRAMES}_t_ms CHECK (t_ms BETWEEN 0 AND {_MAX_DURATION_MS}),
            CONSTRAINT ck_{_FRAMES}_size CHECK (size_bytes BETWEEN 1 AND {_FRAME_MAX_BYTES})
        )
        """
    )
    op.execute(f"CREATE INDEX ix_{_FRAMES}_tenant ON {_FRAMES} (tenant_id)")

    for table in (_VIDEOS, _FRAMES):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} FOR ALL "
            "USING (tenant_id = app_current_tenant()) "
            "WITH CHECK (tenant_id = app_current_tenant())"
        )
        op.execute(_platform_policy(table, "SELECT"))
    op.execute(_platform_policy(_VIDEOS, "UPDATE"))

    # --- the grants, narrowed and read back ------------------------------------
    op.execute(f"REVOKE ALL ON {_VIDEOS} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, DELETE ON {_VIDEOS} TO {_APP_ROLE}")
    op.execute(f"GRANT INSERT ({', '.join(_COLUMNS_THE_API_WRITES)}) ON {_VIDEOS} TO {_APP_ROLE}")
    op.execute(f"GRANT UPDATE (flight_id) ON {_VIDEOS} TO {_APP_ROLE}")
    op.execute(f"REVOKE ALL ON {_FRAMES} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {_FRAMES} TO {_APP_ROLE}")

    videos_held = _held(conn, _APP_ROLE, _VIDEOS)
    videos_insert = _columns_with(conn, _APP_ROLE, _VIDEOS, "INSERT")
    videos_update = _columns_with(conn, _APP_ROLE, _VIDEOS, "UPDATE")
    frames_held = _held(conn, _APP_ROLE, _FRAMES)
    if (
        videos_held != {"SELECT", "DELETE"}
        or videos_insert != set(_COLUMNS_THE_API_WRITES)
        or videos_update != {"flight_id"}
    ):
        raise RuntimeError(
            f"0156: {_APP_ROLE} holds {sorted(videos_held)}, INSERT on "
            f"{sorted(videos_insert)} and UPDATE on {sorted(videos_update)} of {_VIDEOS}."
        )
    if frames_held != {"SELECT", "INSERT", "DELETE"}:
        raise RuntimeError(f"0156: {_APP_ROLE} holds {sorted(frames_held)} on {_FRAMES}.")

    if _role_exists(conn, _AGENT_ROLE):
        for table in (_VIDEOS, _FRAMES):
            op.execute(f"REVOKE ALL ON {table} FROM {_AGENT_ROLE}")
            if _held(conn, _AGENT_ROLE, table):
                raise RuntimeError(
                    f"0156: {_AGENT_ROLE} can reach {table}; the agent's tables are a "
                    "written list (0129) and this is not on it."
                )

    # --- the queue's three doors ------------------------------------------------
    for body in (_CLAIM, _FINISH, _EXPIRE):
        op.execute(body)
    for signature in (_CLAIM_SIGNATURE, _FINISH_SIGNATURE, _EXPIRE_SIGNATURE):
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    # No GRANT EXECUTE: the worker is the owner, and the application role must
    # not be able to claim a queue that spans every studio.

    # --- the sweep, the account deletion and the model registry -----------------
    op.execute(_VIEW)
    op.execute(f"GRANT SELECT ON stored_objects TO {_APP_ROLE}")
    op.execute(_DELETE_ACCOUNT_0156)
    op.drop_constraint("ck_model_choices_surface", "model_choices", type_="check")
    op.create_check_constraint(
        "ck_model_choices_surface", "model_choices", f"surface IN ({_in(_SURFACES)})"
    )

    # --- read back what PostgreSQL would not complain about ----------------------
    options = conn.execute(
        sa.text("SELECT reloptions::text FROM pg_class WHERE relname = 'stored_objects'")
    ).scalar()
    if "security_invoker=true" not in (options or ""):
        raise RuntimeError(f"stored_objects came out WITHOUT security_invoker ({options!r})")
    for needle in ("preflight_videos", "preflight_video_frames"):
        if not conn.execute(
            sa.text(
                "SELECT count(*) FROM pg_views WHERE viewname = 'stored_objects' "
                "AND definition ILIKE :n"
            ),
            {"n": f"%{needle}%"},
        ).scalar():
            raise RuntimeError(f"stored_objects does not read {needle}")
    if (
        conn.execute(
            sa.text(
                "SELECT count(*) FROM pg_proc WHERE proname = 'app_delete_account' "
                "AND prosrc ILIKE '%preflight_videos%' AND prosrc ILIKE '%preflight_video_frames%'"
            )
        ).scalar()
        != 1
    ):
        raise RuntimeError("app_delete_account does not hand back the pre-flight videos")
    granted = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_proc WHERE proname LIKE 'app_platform_%preflight_video%' "
            "AND has_function_privilege(:r, oid, 'EXECUTE')"
        ),
        {"r": _APP_ROLE},
    ).scalar()
    if granted:
        raise RuntimeError(f"0156: {_APP_ROLE} can execute a door of the pre-flight queue")

    # --- the probes, as a TENANT ---------------------------------------------------
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'sonda-0156', true)"))
    for column, value, expected in (
        ("status", "'weird'", f"ck_{_VIDEOS}_status"),
        ("content_type", "'video/x-msvideo'", f"ck_{_VIDEOS}_container"),
        ("duration_ms", "60000", f"ck_{_VIDEOS}_duration"),
    ):
        values = {
            "status": "'queued'",
            "content_type": "'video/mp4'",
            "duration_ms": "30000",
        } | {column: value}
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        f"INSERT INTO {_VIDEOS} (tenant_id, session_id, status, model, "
                        "video_bytes, content_type, duration_ms, video_expires_at, video_key) "
                        f"VALUES ('sonda-0156', uuidv7(), {values['status']}, 'm', 1, "
                        f"{values['content_type']}, {values['duration_ms']}, now(), 'k')"
                    )
                )
        except sa.exc.ProgrammingError as exc:
            raise RuntimeError(
                f"the probe for {column} never reached the CHECK: {str(exc)[:160]}. If that "
                "is «row-level security policy», the tenant context set above is missing."
            ) from exc
        except sa.exc.IntegrityError as exc:
            if expected not in str(exc):
                raise RuntimeError(
                    f"{column} was refused, but NOT by {expected}: {str(exc)[:200]}"
                ) from exc
            continue
        raise RuntimeError(f"a bad {column} got into {_VIDEOS}: the CHECK does not bite.")

    print(
        f"0156 · {_VIDEOS} + {_FRAMES}: FORCE RLS, composite keys, three owner-only "
        "doors, app role narrowed and read back, agent nothing; swept; deleted with the "
        "account; model_choices +preflight_video."
    )


def downgrade() -> None:
    op.execute("DELETE FROM model_choices WHERE surface = 'preflight_video'")
    op.drop_constraint("ck_model_choices_surface", "model_choices", type_="check")
    op.create_check_constraint(
        "ck_model_choices_surface", "model_choices", f"surface IN ({_in(_SURFACES_BEFORE)})"
    )
    op.execute(_DELETE_ACCOUNT_0155)
    op.execute(_VIEW_0155)
    op.execute(f"GRANT SELECT ON stored_objects TO {_APP_ROLE}")
    for signature in (_EXPIRE_SIGNATURE, _FINISH_SIGNATURE, _CLAIM_SIGNATURE):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.execute(f"DROP TABLE IF EXISTS {_FRAMES}")
    op.execute(f"DROP TABLE IF EXISTS {_VIDEOS}")
