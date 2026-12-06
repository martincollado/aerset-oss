# SPDX-License-Identifier: AGPL-3.0-or-later
"""The crew talks from Rodando: «la torre» — alerts, chat and voice notes of a session (#372).

Revision ID: 0158
Revises: 0157
Create Date: 2026-10-01

## Why

The owner (2026-10-01): «un canal de comunicaciones en tiempo real […] por si hay más
de un participante en rodaje […] algo así como un tts de walkie pero online. Crear en
esta app como una torre de control. Por ejemplo que el operador pueda decir que hay
una alerta y les llegue por la voz». So a session of a shoot (0150) grows a channel:
every member of the studio with Rodando open on it can send a CREW ALERT from a
closed list, a chat line or a push-to-talk VOICE NOTE, and the others get it at once
— the alert spoken by the product's voice, the note played.

## Two tables

- **`shoot_session_messages`** — the channel's log, append-only like the session's
  events: one row per alert, line or note, ordered by `(created_at, id)` (the tie
  rule: `now()` is the transaction's instant). It carries the sender's CREW ROLE at
  the moment of sending (`pilot` / `observer` / `crew`), never their name — the name
  is read from `"user"` when the log is read, so a deleted account stops being named
  (#184). A voice note's object lives in the documents bucket under
  `{tenant}/session-voice/…`; the row keeps its key, its size, its length and its
  transcript.
- **`shoot_session_presence`** — who has the channel open NOW: one row per person
  and session, refreshed by their stream every few seconds (`seen_at`). «Here» is
  `seen_at` within `session_channel.PRESENCE_TTL_S` and no `left_at`. It is a table
  and not a process's memory because the API runs on more than one replica: the
  person on replica A must see the person on replica B.

## Whose data: the STUDIO's

A session is the studio's (0150), so both tables are the ordinary tenant class:
`tenant_id` + `ENABLE` + `FORCE` + `tenant_isolation` both ways. Every member of the
studio reads the channel of its sessions — the frontier the live view already has
(#186: any member with the switch on runs a session). The person is a trace:
`created_by` is `SET NULL` (the studio keeps the log of the day), and a presence
row is the person's own state, so it goes with them (`CASCADE`).

## The keys are COMPOSITE

`(session_id, tenant_id)` → `shoot_sessions (id, tenant_id)` (the target 0150
created), for both tables. With simple keys a row of tenant A could hang off B's
session and no policy would look (0039, 0061, 0065, 0068, 0072, 0142, 0150).

## Deletion and retention

- **The AUDIO lives 30 days** (`session_channel.VOICE_NOTE_RETENTION_DAYS`, the
  owner's term): the worker's `voice_note_sweep` clears `audio_key` and stamps
  `audio_expired_at`, commits, and only then deletes the object (rows → COMMIT →
  bucket). The row and its TRANSCRIPT stay with the session: what was said is part
  of the day's record; the voice that said it is not kept for ever.
- **Deleting the shoot** (or its project) takes the session and both tables by
  `CASCADE`; the routes collect the notes' keys first and delete the objects after
  the commit. **Deleting the studio** goes through `app_delete_account()`, which now
  hands back those keys too (below).
- No route deletes a message: the log is append-only (`aerset_app` has no
  `DELETE`, read back below).

## Grants, narrowed and READ BACK

- `shoot_session_messages`: `SELECT, INSERT`, and `UPDATE` on the three columns
  the transcription writes after the note is delivered (`transcript`,
  `transcript_status`, `transcribed_at`) — a message is never edited, and the AUDIO
  key is cleared by the worker as the owner, never by the app.
- `shoot_session_presence`: `SELECT, INSERT` and `UPDATE (connected_at, seen_at,
  left_at)` — the upsert of a heartbeat. No `DELETE`: a row says when somebody was
  last here, and it goes with the session or the person.
- The agent's role: nothing on either (its tables are a written list, 0129).
- `pg_notify` — the doorbell of the stream — needs no grant at all.

## The two platform readers, and their door

The orphan sweep reads `stored_objects` (now with this table's `audio_key`) through
`app_platform_stored_objects()`, and the expiry sweep counts the due notes across
studios: both as the OWNER with `app.platform` on, so the table gets the 0105-shape
`platform_select` policy aimed at the owner. The expiry then UPDATEs as each STUDIO
(`tenant_isolation`), one statement per studio with due notes — the shape of
`history_export_sweep`: the widest thing it can touch is one studio's rows.

Probes as a TENANT where they insert (the cluster's migration role is `NOSUPERUSER
NOBYPASSRLS`): none here, both tables are born empty.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0158"
down_revision = "0157"
branch_labels = None
depends_on = None

_MESSAGES = "shoot_session_messages"
_PRESENCE = "shoot_session_presence"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

#: The vocabularies, as literals — THE SAME LISTS as `aerset_domain/session_channel.py`
#: (`KINDS`, `ALERT_TYPES`, `ROLES`, `SECTORS`, `TRANSCRIPT_STATES`), crossed by
#: `test_session_channel.py`. A migration imports from neither.
_KINDS = ("alert", "text", "voice")
_ALERT_TYPES = ("stop", "land", "hold", "traffic", "people", "battery", "custom")
_ROLES = ("pilot", "observer", "crew")
_SECTORS = ("n", "ne", "e", "se", "s", "sw", "w", "nw")
_TRANSCRIPT_STATES = ("pending", "done", "none", "failed")
#: The ceilings the `CHECK`s hold, = `session_channel.MAX_*` (crossed by the same test).
_MAX_TEXT_CHARS = 500
_MAX_CUSTOM_ALERT_CHARS = 80
_MAX_VOICE_NOTE_MS = 20_000
_MAX_VOICE_NOTE_BYTES = 1_048_576

_VIEW_0158 = r"""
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
UNION ALL
 SELECT sm.tenant_id,
    'session_voice'::text AS kind,
    sm.audio_key AS storage_key,
    sm.audio_bytes AS size_bytes,
    sm.created_at
   FROM shoot_session_messages sm
  WHERE sm.audio_key IS NOT NULL
"""

#: The definition this migration revises (the previous one's), for the way down.
_VIEW_PREVIOUS = r"""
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

#: `app_delete_account()` with ONE block added (the crew's voice notes), the rest
#: transcribed from the previous migration verbatim — a migration cannot import another, and the only
#: difference between the two bodies must be the block this file is about.
_DELETE_ACCOUNT_0158 = """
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

    -- THE CREW'S VOICE NOTES (migration 0158, issue #372). A push-to-talk note
    -- from Rodando's tower is a person's VOICE, which is more personal than any
    -- position above, and it lives 30 days on its own clock. Its row goes with the
    -- organisation by cascade; its bytes would stay until that clock ran out. Same
    -- three properties: inside the switch (`shoot_session_messages` is FORCE),
    -- before the DELETE, accumulated onto `v_claves` because the signature does
    -- not move.
    SELECT v_claves || coalesce(array_agg(sm.audio_key::text), '{}') INTO v_claves
    FROM public.shoot_session_messages sm
    WHERE sm.tenant_id = ANY(v_orgs) AND sm.audio_key IS NOT NULL;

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

#: The body this migration revises (the previous one's), for the way down.
_DELETE_ACCOUNT_PREVIOUS = """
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


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _held(conn: sa.Connection, role: str, table: str) -> set[str]:
    return {
        privilege
        for privilege in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": f"public.{table}", "priv": privilege},
        ).scalar_one()
    }


def _column_update(conn: sa.Connection, role: str, table: str) -> set[str]:
    """The columns `role` may UPDATE: column grants are invisible to the table check."""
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
            sa.text("SELECT has_column_privilege(:role, :tbl, :col, 'UPDATE')"),
            {"role": role, "tbl": f"public.{table}", "col": column},
        ).scalar_one()
    }


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def _isolate(table: str) -> None:
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON "{table}"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )


def _platform_select_policy(table: str) -> str:
    """The platform read, aimed at the OWNER and behind the switch (0105's shape)."""
    return f"""
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY {table}_platform_select ON public.{table} '
        'FOR SELECT TO %I USING (public.app_platform_read())',
        current_user
    );
END
$do$
"""


def upgrade() -> None:
    conn = op.get_bind()

    op.create_table(
        _MESSAGES,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        # The sender's role ON THIS SHOOT when they sent it — what the voice names.
        sa.Column("crew_role", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        # An alert.
        sa.Column("alert_type", sa.Text()),
        sa.Column("sector", sa.Text()),
        # The text of a chat line, or of a custom alert.
        sa.Column("body", sa.Text()),
        # A voice note: the object, and what it is.
        sa.Column("audio_key", sa.String(300)),
        sa.Column("audio_bytes", sa.Integer()),
        sa.Column("audio_ms", sa.Integer()),
        sa.Column("audio_mime", sa.String(60)),
        # When the worker let the audio go (30 days); the row and transcript stay.
        sa.Column("audio_expired_at", sa.DateTime(timezone=True)),
        sa.Column("transcript", sa.Text()),
        sa.Column("transcript_status", sa.Text()),
        sa.Column("transcribed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["session_id", "tenant_id"],
            ["shoot_sessions.id", "shoot_sessions.tenant_id"],
            name="fk_shoot_session_messages_session",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(f"kind IN ({_in(_KINDS)})", name="ck_shoot_session_messages_kind"),
        sa.CheckConstraint(f"crew_role IN ({_in(_ROLES)})", name="ck_shoot_session_messages_role"),
        sa.CheckConstraint(
            f"alert_type IS NULL OR alert_type IN ({_in(_ALERT_TYPES)})",
            name="ck_shoot_session_messages_alert_type",
        ),
        sa.CheckConstraint(
            f"sector IS NULL OR sector IN ({_in(_SECTORS)})",
            name="ck_shoot_session_messages_sector",
        ),
        sa.CheckConstraint(
            f"transcript_status IS NULL OR transcript_status IN ({_in(_TRANSCRIPT_STATES)})",
            name="ck_shoot_session_messages_transcript_status",
        ),
        sa.CheckConstraint(
            f"body IS NULL OR (char_length(body) BETWEEN 1 AND {_MAX_TEXT_CHARS} "
            f"AND (kind <> 'alert' OR char_length(body) <= {_MAX_CUSTOM_ALERT_CHARS}))",
            name="ck_shoot_session_messages_body_length",
        ),
        sa.CheckConstraint(
            "(audio_key IS NULL) = (audio_bytes IS NULL) "
            f"AND (audio_bytes IS NULL OR audio_bytes BETWEEN 1 AND {_MAX_VOICE_NOTE_BYTES})",
            name="ck_shoot_session_messages_audio_is_small",
        ),
        sa.CheckConstraint(
            f"audio_ms IS NULL OR audio_ms BETWEEN 1 AND {_MAX_VOICE_NOTE_MS}",
            name="ck_shoot_session_messages_audio_is_short",
        ),
        sa.CheckConstraint(
            "transcript IS NULL OR transcript_status = 'done'",
            name="ck_shoot_session_messages_transcript_is_done",
        ),
        # The shape, per kind, so a half-written row cannot exist whoever writes it.
        # `IS NOT NULL` on every side: in three-valued logic a NULL makes the whole
        # predicate NULL, which a `CHECK` lets through (the 0094 lesson).
        sa.CheckConstraint(
            "(kind = 'alert' AND alert_type IS NOT NULL "
            " AND (alert_type = 'custom') = (body IS NOT NULL) "
            " AND (sector IS NULL OR alert_type = 'traffic') "
            " AND audio_key IS NULL AND audio_ms IS NULL AND audio_mime IS NULL "
            " AND audio_expired_at IS NULL AND transcript_status IS NULL) "
            "OR (kind = 'text' AND body IS NOT NULL AND alert_type IS NULL AND sector IS NULL "
            " AND audio_key IS NULL AND audio_ms IS NULL AND audio_mime IS NULL "
            " AND audio_expired_at IS NULL AND transcript_status IS NULL) "
            "OR (kind = 'voice' AND audio_ms IS NOT NULL AND audio_mime IS NOT NULL "
            " AND transcript_status IS NOT NULL AND body IS NULL AND alert_type IS NULL "
            " AND sector IS NULL AND (audio_key IS NOT NULL OR audio_expired_at IS NOT NULL))",
            name="ck_shoot_session_messages_shape",
        ),
    )
    op.create_index(
        "ix_shoot_session_messages_session", _MESSAGES, ["session_id", "created_at", "id"]
    )
    op.create_index("ix_shoot_session_messages_tenant", _MESSAGES, ["tenant_id"])
    op.create_index(
        "ix_shoot_session_messages_audio_due",
        _MESSAGES,
        ["created_at"],
        postgresql_where=sa.text("audio_key IS NOT NULL"),
    )

    op.create_table(
        _PRESENCE,
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "connected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("left_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("session_id", "user_id", name="pk_shoot_session_presence"),
        sa.ForeignKeyConstraint(
            ["session_id", "tenant_id"],
            ["shoot_sessions.id", "shoot_sessions.tenant_id"],
            name="fk_shoot_session_presence_session",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_shoot_session_presence_tenant", _PRESENCE, ["tenant_id"])

    _isolate(_MESSAGES)
    _isolate(_PRESENCE)
    op.execute(_platform_select_policy(_MESSAGES))

    # --- the grants, narrowed and read back ------------------------------------
    op.execute(f'REVOKE ALL ON "{_MESSAGES}" FROM {_APP_ROLE}')
    op.execute(f'GRANT SELECT, INSERT ON "{_MESSAGES}" TO {_APP_ROLE}')
    op.execute(
        f'GRANT UPDATE (transcript, transcript_status, transcribed_at) ON "{_MESSAGES}" '
        f"TO {_APP_ROLE}"
    )
    op.execute(f'REVOKE ALL ON "{_PRESENCE}" FROM {_APP_ROLE}')
    op.execute(f'GRANT SELECT, INSERT ON "{_PRESENCE}" TO {_APP_ROLE}')
    op.execute(f'GRANT UPDATE (connected_at, seen_at, left_at) ON "{_PRESENCE}" TO {_APP_ROLE}')

    expected = {
        _MESSAGES: {"transcript", "transcript_status", "transcribed_at"},
        _PRESENCE: {"connected_at", "seen_at", "left_at"},
    }
    held_by_app: dict[str, set[str]] = {}
    for table, columns in expected.items():
        held = _held(conn, _APP_ROLE, table)
        update = _column_update(conn, _APP_ROLE, table)
        held_by_app[table] = held
        if held != {"SELECT", "INSERT"} or update != columns:
            raise RuntimeError(
                f"0158: {_APP_ROLE} holds {sorted(held)} and UPDATE on {sorted(update)} of "
                f"{table}; expected SELECT, INSERT and UPDATE on {sorted(columns)} only."
            )

    if _role_exists(conn, _AGENT_ROLE):
        for table in (_MESSAGES, _PRESENCE):
            op.execute(f'REVOKE ALL ON "{table}" FROM {_AGENT_ROLE}')
            agent = _held(conn, _AGENT_ROLE, table)
            if agent:
                raise RuntimeError(
                    f"0158: {_AGENT_ROLE} can {sorted(agent)} on {table}; the agent's "
                    "tables are a written list (0129) and this is not on it."
                )

    op.execute(_VIEW_0158)
    op.execute(f"GRANT SELECT ON stored_objects TO {_APP_ROLE}")
    op.execute(_DELETE_ACCOUNT_0158)

    # --- Read back: a view that lost its option, or a function that does not read
    # the new table, is not an error in PostgreSQL. Both have happened here.
    options = conn.execute(
        sa.text("SELECT reloptions::text FROM pg_class WHERE relname = 'stored_objects'")
    ).scalar()
    if "security_invoker=true" not in (options or ""):
        raise RuntimeError(f"stored_objects came out WITHOUT security_invoker ({options!r})")
    if not conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_views WHERE viewname = 'stored_objects' "
            f"AND definition ILIKE '%{_MESSAGES}%' AND definition ILIKE '%audio_key%'"
        )
    ).scalar():
        raise RuntimeError(f"stored_objects does not read {_MESSAGES}.audio_key")
    reads = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_proc WHERE proname = 'app_delete_account' "
            f"AND prosrc ILIKE '%{_MESSAGES}%'"
        )
    ).scalar()
    if reads != 1:
        raise RuntimeError("app_delete_account does not hand back the crew's voice notes")
    print(
        f"0158 · {_MESSAGES} + {_PRESENCE}: FORCE RLS, composite keys ON DELETE CASCADE; "
        f"{_APP_ROLE}: {sorted(held_by_app[_MESSAGES])} + UPDATE (transcript…) / "
        f"{sorted(held_by_app[_PRESENCE])} + UPDATE (seen…); {_AGENT_ROLE}: nothing; "
        "the notes swept and deleted with the account."
    )


def downgrade() -> None:
    op.execute(_DELETE_ACCOUNT_PREVIOUS)
    op.execute(_VIEW_PREVIOUS)
    op.execute(f"GRANT SELECT ON stored_objects TO {_APP_ROLE}")
    # The channel's log goes with the tables — the trade every `drop_table` downgrade
    # here makes. The voice notes' OBJECTS stay in the bucket: the orphan sweep
    # denounces them.
    op.drop_table(_PRESENCE)
    op.drop_table(_MESSAGES)
