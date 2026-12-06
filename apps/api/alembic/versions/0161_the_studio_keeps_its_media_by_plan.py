# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's MEDIA and its storage LEDGER: photo and video originals by plan (#383).

Revision ID: 0161
Revises: 0160
Create Date: 2026-10-02

## What (ADR-060, F1 of the epic #383)

A studio may hold photo and video ORIGINALS up to a capacity of its plan
(`entitlements.Limits.media_storage_bytes`) plus the bytes of the storage add-on.
This migration is the counting half; the upload and download routes are F2.

- **`media_items`** — one row per original in the MEDIA bucket (`{tenant}/media/…`),
  with its REAL size (read from GCS when the upload is finished, never the
  client's word) and its poster. Immutable: the app role has `SELECT`, column
  `INSERT` and `DELETE`, no `UPDATE`.
- **`media_uploads`** — the RESERVATIONS: opening an upload session reserves the
  declared bytes for `media.RESERVATION_TTL` so ten parallel uploads cannot step
  over the quota between them. Finishing turns one into a `media_items` row in
  the same transaction; an expired one is the worker's to delete, with its
  half-uploaded object (`app_platform_expire_media_uploads`).
- **`tenant_storage`** — the per-studio LEDGER: `media_bytes`/`media_items`, kept by
  a `SECURITY DEFINER` TRIGGER on `media_items` in the same transaction as the row,
  so the app role writes NOTHING here (`SELECT` and nothing else, read back);
  `extra_bytes`/`extra_blocks`, the add-on, which only the Stripe webhook writes
  through a definer (F3); and the nightly RECONCILIATION's last reading
  (`bucket_bytes`, `bucket_objects`, `drift_bytes`, `reconciled_at`), written by
  the worker through `app_platform_storage_reconciled`.
- **`usage_events.size_bytes`** — the unit of the monthly DOWNLOAD cap: every
  signed URL to an original writes one `media_download` row carrying the
  object's bytes.

## Three classes of FORCE, and the switch

The three tables are tenant data (`tenant_id` + `ENABLE` + `FORCE` + the
isolation policy both ways) and the worker reads them across studios through
four `app_platform_*` definers behind 0052's switch, granted to nobody. The
trigger runs as the owner, so `FORCE` binds it too: it turns the switch on for
its two statements, keyed on the ROW's tenant, and restores it — so the cascade
of an account deletion (which restores the switch before deleting the
organisation) still moves the ledger. Its `ON CONFLICT DO UPDATE` needs the
existing row VISIBLE, which the platform SELECT policy gives it.

## The account deletion

`app_delete_account()` hands back the media keys with every other key of the
organisations it takes (its signature does not move); `routes/account.py` sends
each to its bucket by `media.is_media_key`.

## Not in the sweep's view, on purpose

`stored_objects` is the view of the DOCUMENTS bucket; a media key there would be
denounced as a ghost by the documents half. The media half of `storage_sweep`
crosses the MEDIA bucket against `app_platform_media_objects()` instead, which
is also what `test_object_keys_are_swept.py` is told.
"""

import sqlalchemy as sa
from alembic import op

revision = "0161"
down_revision = "0160"
branch_labels = None
depends_on = None

_ITEMS = "media_items"
_UPLOADS = "media_uploads"
_LEDGER = "tenant_storage"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

#: Copied from `aerset_domain.media` (a migration cannot import the domain), and
#: crossed by `test_media_library.py`.
_KINDS = ("photo", "video")
_TYPES = (
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/heic",
    "image/heif",
    "image/x-adobe-dng",
    "image/dng",
    "video/mp4",
    "video/quicktime",
)
#: The largest file any plan uploads (4 GB, `MEDIA_FILE_LIMITS`).
_MAX_FILE_BYTES = 4_000_000_000
_POSTER_MAX_BYTES = 262_144  # 256 KiB
_ITEM_COLUMNS = (
    "id",
    "tenant_id",
    "kind",
    "object_key",
    "size_bytes",
    "content_type",
    "original_filename",
    "duration_ms",
    "codec",
    "width",
    "height",
    "poster_key",
    "poster_bytes",
    "created_by",
)
_UPLOAD_COLUMNS = (
    "id",
    "tenant_id",
    "kind",
    "object_key",
    "declared_bytes",
    "content_type",
    "original_filename",
    "created_by",
    "expires_at",
)


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


_LEDGER_TRIGGER = """
CREATE OR REPLACE FUNCTION app_media_ledger()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
BEGIN
    -- The ONE writer of `tenant_storage.media_bytes`, in the same transaction as
    -- the row it counts. It runs as the owner and `FORCE` binds the owner, so it
    -- turns 0052's switch on for its two statements — keyed on the ROW's tenant,
    -- never on the context — and restores it: without the switch, a delete that
    -- comes from a cascade (the account deletion, which restores the switch BEFORE
    -- deleting the organisation) would update zero rows and say nothing.
    -- GREATEST on the way down instead of a CHECK that raises: a drifted ledger
    -- must never block a DELETE; the nightly reconciliation names the drift.
    PERFORM set_config('app.platform', 'on', true);
    IF TG_OP = 'INSERT' THEN
        INSERT INTO public.tenant_storage AS ts (tenant_id, media_bytes, media_items)
        VALUES (NEW.tenant_id, NEW.size_bytes + NEW.poster_bytes, 1)
        ON CONFLICT (tenant_id) DO UPDATE
            SET media_bytes = ts.media_bytes + EXCLUDED.media_bytes,
                media_items = ts.media_items + 1,
                updated_at = now();
    ELSE
        UPDATE public.tenant_storage
           SET media_bytes = GREATEST(0, media_bytes - (OLD.size_bytes + OLD.poster_bytes)),
               media_items = GREATEST(0, media_items - 1),
               updated_at = now()
         WHERE tenant_id = OLD.tenant_id;
    END IF;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    IF TG_OP = 'INSERT' THEN
        RETURN NEW;
    END IF;
    RETURN OLD;
END
$$
"""

_OBJECTS = """
CREATE OR REPLACE FUNCTION app_platform_media_objects()
RETURNS TABLE (tenant_id text, kind text, object_key text, size_bytes bigint,
               expires_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
BEGIN
    -- Every key the MEDIA bucket should hold, for the sweep's media half. The
    -- three tables are FORCE: without the switch this answers nothing.
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT mi.tenant_id, 'media'::text, mi.object_key::text, mi.size_bytes,
               NULL::timestamptz
          FROM public.media_items mi
        UNION ALL
        SELECT mi.tenant_id, 'media_poster'::text, mi.poster_key::text,
               mi.poster_bytes::bigint, NULL::timestamptz
          FROM public.media_items mi WHERE mi.poster_key IS NOT NULL
        UNION ALL
        SELECT mu.tenant_id, 'media_upload'::text, mu.object_key::text,
               mu.declared_bytes, mu.expires_at
          FROM public.media_uploads mu;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

_TOTALS = """
CREATE OR REPLACE FUNCTION app_platform_storage_totals()
RETURNS TABLE (tenant_id text, ledger_bytes bigint, ledger_items int, rows_bytes bigint,
               rows_items int, reserved_bytes bigint, extra_bytes bigint)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
BEGIN
    -- The three numbers the reconciliation crosses, per studio: what the LEDGER
    -- says, what the ROWS add up to, and what is reserved by open uploads.
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        WITH tenants AS (
            SELECT ts.tenant_id FROM public.tenant_storage ts
            UNION SELECT mi.tenant_id FROM public.media_items mi
            UNION SELECT mu.tenant_id FROM public.media_uploads mu
        )
        SELECT t.tenant_id,
               coalesce(ts.media_bytes, 0)::bigint,
               coalesce(ts.media_items, 0)::int,
               coalesce((SELECT sum(mi.size_bytes + mi.poster_bytes)
                           FROM public.media_items mi WHERE mi.tenant_id = t.tenant_id), 0)::bigint,
               coalesce((SELECT count(*) FROM public.media_items mi
                          WHERE mi.tenant_id = t.tenant_id), 0)::int,
               coalesce((SELECT sum(mu.declared_bytes) FROM public.media_uploads mu
                          WHERE mu.tenant_id = t.tenant_id AND mu.expires_at > now()), 0)::bigint,
               coalesce(ts.extra_bytes, 0)::bigint
          FROM tenants t
          LEFT JOIN public.tenant_storage ts ON ts.tenant_id = t.tenant_id
         ORDER BY t.tenant_id;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

_RECONCILED = """
CREATE OR REPLACE FUNCTION app_platform_storage_reconciled(
    p_tenant text, p_bucket_bytes bigint, p_bucket_objects int, p_drift bigint)
RETURNS int
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    n int;
BEGIN
    -- The worker's last reading of the bucket, written beside the ledger. It
    -- REPORTS and never corrects: a drifted ledger is a fact for a person, not a
    -- number a job overwrites (the house rule for orphans and ghosts).
    PERFORM set_config('app.platform', 'on', true);
    UPDATE public.tenant_storage
       SET bucket_bytes = p_bucket_bytes, bucket_objects = p_bucket_objects,
           drift_bytes = p_drift, reconciled_at = now()
     WHERE tenant_id = p_tenant;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""

_EXPIRE = """
CREATE OR REPLACE FUNCTION app_platform_expire_media_uploads()
RETURNS TABLE (object_key text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
BEGIN
    -- Reservations past their window free their bytes here, and hand back the key
    -- of the object a client may have half-uploaded: rows first, the worker
    -- deletes the objects after the COMMIT (the house order).
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        DELETE FROM public.media_uploads mu WHERE mu.expires_at <= now()
        RETURNING mu.object_key::text;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

_DOORS = (
    (_OBJECTS, "app_platform_media_objects()"),
    (_TOTALS, "app_platform_storage_totals()"),
    (_RECONCILED, "app_platform_storage_reconciled(text, bigint, integer, bigint)"),
    (_EXPIRE, "app_platform_expire_media_uploads()"),
)

#: `app_delete_account()` with ONE block added (the studio's media), the rest
#: transcribed from 0158 verbatim — a migration cannot import another.
_DELETE_ACCOUNT_0161 = """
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

    -- THE STUDIO'S MEDIA (migration 0161, ADR-060, issue #383). Photo and video
    -- ORIGINALS, their posters and the half-uploaded objects of open reservations.
    -- They live in the MEDIA bucket, not the documents one, and the route tells
    -- the two apart by the key's second segment (`media.is_media_key`). Same three
    -- properties as the blocks above: inside the switch (both tables are FORCE),
    -- before the DELETE, accumulated onto `v_claves` because the signature does
    -- not move.
    SELECT v_claves || coalesce(array_agg(mi.object_key::text), '{}')
                    || coalesce(array_agg(mi.poster_key::text)
                                FILTER (WHERE mi.poster_key IS NOT NULL), '{}')
      INTO v_claves
    FROM public.media_items mi
    WHERE mi.tenant_id = ANY(v_orgs);

    SELECT v_claves || coalesce(array_agg(mu.object_key::text), '{}') INTO v_claves
    FROM public.media_uploads mu
    WHERE mu.tenant_id = ANY(v_orgs);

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

#: The body this migration revises (0158's), for the way down.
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


def _platform_policy(table: str, cmd: str) -> str:
    """0105's platform policy: TO the owner and behind the switch."""
    suffix = cmd.lower()
    if cmd == "UPDATE":
        check = "USING (public.app_platform_read()) WITH CHECK (public.app_platform_read())"
    elif cmd == "INSERT":
        check = "WITH CHECK (public.app_platform_read())"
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

    op.add_column("usage_events", sa.Column("size_bytes", sa.BigInteger(), nullable=True))
    op.create_check_constraint(
        "ck_usage_events_size_bytes", "usage_events", "size_bytes IS NULL OR size_bytes >= 0"
    )
    if not conn.execute(
        sa.text("SELECT has_column_privilege(:r, 'public.usage_events', 'size_bytes', 'INSERT')"),
        {"r": _APP_ROLE},
    ).scalar():
        raise RuntimeError(
            f"0161: {_APP_ROLE} cannot INSERT usage_events.size_bytes — every media "
            "download row would fail and the download cap would count nothing."
        )

    op.execute(
        f"""
        CREATE TABLE {_ITEMS} (
            id                uuid PRIMARY KEY DEFAULT uuidv7(),
            tenant_id         text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,
            kind              varchar(8) NOT NULL,
            object_key        varchar(300) NOT NULL,
            size_bytes        bigint NOT NULL,
            content_type      varchar(40) NOT NULL,
            original_filename varchar(200) NOT NULL,
            duration_ms       integer,
            codec             varchar(12),
            width             integer,
            height            integer,
            poster_key        varchar(300),
            poster_bytes      integer NOT NULL DEFAULT 0,
            created_by        text REFERENCES "user"(id) ON DELETE SET NULL,
            created_at        timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_{_ITEMS}_id_tenant UNIQUE (id, tenant_id),
            CONSTRAINT uq_{_ITEMS}_object_key UNIQUE (object_key),
            CONSTRAINT ck_{_ITEMS}_kind CHECK (kind IN ({_in(_KINDS)})),
            CONSTRAINT ck_{_ITEMS}_type CHECK (content_type IN ({_in(_TYPES)})),
            CONSTRAINT ck_{_ITEMS}_size CHECK (size_bytes BETWEEN 1 AND {_MAX_FILE_BYTES}),
            CONSTRAINT ck_{_ITEMS}_key_of_its_tenant
                CHECK (object_key LIKE tenant_id || '/media/%'),
            CONSTRAINT ck_{_ITEMS}_poster
                CHECK ((poster_key IS NULL) = (poster_bytes = 0)
                       AND poster_bytes BETWEEN 0 AND {_POSTER_MAX_BYTES}),
            CONSTRAINT ck_{_ITEMS}_duration CHECK (duration_ms IS NULL OR duration_ms >= 0)
        )
        """
    )
    op.execute(
        f"CREATE INDEX ix_{_ITEMS}_tenant_created ON {_ITEMS} (tenant_id, created_at DESC, id)"
    )

    op.execute(
        f"""
        CREATE TABLE {_UPLOADS} (
            id                uuid PRIMARY KEY DEFAULT uuidv7(),
            tenant_id         text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,
            kind              varchar(8) NOT NULL,
            object_key        varchar(300) NOT NULL,
            declared_bytes    bigint NOT NULL,
            content_type      varchar(40) NOT NULL,
            original_filename varchar(200) NOT NULL,
            created_by        text REFERENCES "user"(id) ON DELETE SET NULL,
            created_at        timestamptz NOT NULL DEFAULT now(),
            expires_at        timestamptz NOT NULL,
            CONSTRAINT uq_{_UPLOADS}_id_tenant UNIQUE (id, tenant_id),
            CONSTRAINT uq_{_UPLOADS}_object_key UNIQUE (object_key),
            CONSTRAINT ck_{_UPLOADS}_kind CHECK (kind IN ({_in(_KINDS)})),
            CONSTRAINT ck_{_UPLOADS}_type CHECK (content_type IN ({_in(_TYPES)})),
            CONSTRAINT ck_{_UPLOADS}_size
                CHECK (declared_bytes BETWEEN 1 AND {_MAX_FILE_BYTES}),
            CONSTRAINT ck_{_UPLOADS}_key_of_its_tenant
                CHECK (object_key LIKE tenant_id || '/media/%'),
            CONSTRAINT ck_{_UPLOADS}_window CHECK (expires_at > created_at)
        )
        """
    )
    op.execute(f"CREATE INDEX ix_{_UPLOADS}_tenant ON {_UPLOADS} (tenant_id, expires_at)")
    op.execute(f"CREATE INDEX ix_{_UPLOADS}_expiry ON {_UPLOADS} (expires_at)")

    op.execute(
        f"""
        CREATE TABLE {_LEDGER} (
            tenant_id      text PRIMARY KEY REFERENCES organization(id) ON DELETE CASCADE,
            media_bytes    bigint NOT NULL DEFAULT 0,
            media_items    integer NOT NULL DEFAULT 0,
            extra_bytes    bigint NOT NULL DEFAULT 0,
            extra_blocks   integer NOT NULL DEFAULT 0,
            bucket_bytes   bigint,
            bucket_objects integer,
            drift_bytes    bigint,
            reconciled_at  timestamptz,
            updated_at     timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_{_LEDGER}_counts CHECK (media_bytes >= 0 AND media_items >= 0),
            CONSTRAINT ck_{_LEDGER}_extra CHECK (extra_bytes >= 0 AND extra_blocks >= 0)
        )
        """
    )

    for table in (_ITEMS, _UPLOADS, _LEDGER):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} FOR ALL "
            "USING (tenant_id = app_current_tenant()) "
            "WITH CHECK (tenant_id = app_current_tenant())"
        )
        op.execute(_platform_policy(table, "SELECT"))
    op.execute(_platform_policy(_UPLOADS, "DELETE"))
    op.execute(_platform_policy(_LEDGER, "UPDATE"))
    op.execute(_platform_policy(_LEDGER, "INSERT"))

    # --- the grants, narrowed and read back ------------------------------------
    op.execute(f"REVOKE ALL ON {_ITEMS} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, DELETE ON {_ITEMS} TO {_APP_ROLE}")
    op.execute(f"GRANT INSERT ({', '.join(_ITEM_COLUMNS)}) ON {_ITEMS} TO {_APP_ROLE}")
    op.execute(f"REVOKE ALL ON {_UPLOADS} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, DELETE ON {_UPLOADS} TO {_APP_ROLE}")
    op.execute(f"GRANT INSERT ({', '.join(_UPLOAD_COLUMNS)}) ON {_UPLOADS} TO {_APP_ROLE}")
    op.execute(f"REVOKE ALL ON {_LEDGER} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT ON {_LEDGER} TO {_APP_ROLE}")

    for table, columns in ((_ITEMS, _ITEM_COLUMNS), (_UPLOADS, _UPLOAD_COLUMNS)):
        held = _held(conn, _APP_ROLE, table)
        inserts = _columns_with(conn, _APP_ROLE, table, "INSERT")
        updates = _columns_with(conn, _APP_ROLE, table, "UPDATE")
        if held != {"SELECT", "DELETE"} or inserts != set(columns) or updates:
            raise RuntimeError(
                f"0161: {_APP_ROLE} holds {sorted(held)}, INSERT on {sorted(inserts)} and "
                f"UPDATE on {sorted(updates)} of {table}."
            )
    ledger_held = _held(conn, _APP_ROLE, _LEDGER)
    ledger_writes = _columns_with(conn, _APP_ROLE, _LEDGER, "INSERT") | _columns_with(
        conn, _APP_ROLE, _LEDGER, "UPDATE"
    )
    if ledger_held != {"SELECT"} or ledger_writes:
        raise RuntimeError(
            f"0161: {_APP_ROLE} holds {sorted(ledger_held)} and writes {sorted(ledger_writes)} "
            f"on {_LEDGER}: the ledger is written by the trigger and the definers only."
        )

    if _role_exists(conn, _AGENT_ROLE):
        for table in (_ITEMS, _UPLOADS, _LEDGER):
            op.execute(f"REVOKE ALL ON {table} FROM {_AGENT_ROLE}")
            if _held(conn, _AGENT_ROLE, table):
                raise RuntimeError(f"0161: {_AGENT_ROLE} can reach {table}.")

    # --- the ledger's one writer, and the worker's four doors --------------------
    op.execute(_LEDGER_TRIGGER)
    op.execute("REVOKE ALL ON FUNCTION app_media_ledger() FROM PUBLIC")
    op.execute(
        f"CREATE TRIGGER trg_{_ITEMS}_ledger AFTER INSERT OR DELETE ON {_ITEMS} "
        "FOR EACH ROW EXECUTE FUNCTION app_media_ledger()"
    )
    for body, signature in _DOORS:
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    granted = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_proc WHERE proname IN ("
            "'app_platform_media_objects', 'app_platform_storage_totals', "
            "'app_platform_storage_reconciled', 'app_platform_expire_media_uploads', "
            "'app_media_ledger') AND has_function_privilege(:r, oid, 'EXECUTE')"
        ),
        {"r": _APP_ROLE},
    ).scalar()
    if granted:
        raise RuntimeError(f"0161: {_APP_ROLE} can execute a door of the media ledger")

    op.execute(_DELETE_ACCOUNT_0161)
    if (
        conn.execute(
            sa.text(
                "SELECT count(*) FROM pg_proc WHERE proname = 'app_delete_account' "
                "AND prosrc ILIKE '%media_items%' AND prosrc ILIKE '%media_uploads%'"
            )
        ).scalar()
        != 1
    ):
        raise RuntimeError("app_delete_account does not hand back the studio's media")

    # --- the probes, as a TENANT ---------------------------------------------------
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'sonda-0161', true)"))
    for column, value, expected in (
        ("kind", "'audio'", f"ck_{_ITEMS}_kind"),
        ("content_type", "'video/x-msvideo'", f"ck_{_ITEMS}_type"),
        ("object_key", "'otro/media/x.mp4'", f"ck_{_ITEMS}_key_of_its_tenant"),
    ):
        values = {
            "kind": "'video'",
            "content_type": "'video/mp4'",
            "object_key": "'sonda-0161/media/x.mp4'",
        } | {column: value}
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        f"INSERT INTO {_ITEMS} (tenant_id, kind, object_key, size_bytes, "
                        "content_type, original_filename) VALUES ('sonda-0161', "
                        f"{values['kind']}, {values['object_key']}, 1, "
                        f"{values['content_type']}, 'x')"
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
        raise RuntimeError(f"a bad {column} got into {_ITEMS}: the CHECK does not bite.")

    print(
        f"0161 · {_ITEMS} + {_UPLOADS} + {_LEDGER}: FORCE RLS; the ledger kept by a definer "
        "trigger and read-only for the app role (read back); four owner-only doors; "
        "usage_events.size_bytes; media handed back by the account deletion."
    )


def downgrade() -> None:
    op.execute(_DELETE_ACCOUNT_0158)
    for _, signature in _DOORS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.execute(f"DROP TABLE IF EXISTS {_ITEMS}")
    op.execute("DROP FUNCTION IF EXISTS app_media_ledger()")
    op.execute(f"DROP TABLE IF EXISTS {_UPLOADS}")
    op.execute(f"DROP TABLE IF EXISTS {_LEDGER}")
    op.drop_constraint("ck_usage_events_size_bytes", "usage_events", type_="check")
    op.drop_column("usage_events", "size_bytes")
