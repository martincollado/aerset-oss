# SPDX-License-Identifier: AGPL-3.0-or-later
"""The photos and videos of the CARD, matched to a flight — and only a thumbnail kept.

Revision ID: 0155
Revises: 0154
Create Date: 2026-10-01

## Why

The record marks when the shutter fired and when the camera recorded (164
`photo` and 104/104 video events in production, 2026-10-01), and since the
previous change the analysis draws them on the flight. What it cannot show is
the PICTURE: the owner's Mini 3 Pro embeds none in the `.txt`. The files are on
the aircraft's card. So the studio now lets a person drop them on the flight's
screen; the BROWSER reads each one's capture time (EXIF / `mvhd`), matches it to
the record's own photo marks, and makes a small WebP of it.

## What is kept, and what is NOT

**Never the original.** A 12 MP JPEG is 5-8 MB and a 4K clip is gigabytes; the
owner's rule is that originals are not uploaded, and nothing here needs them.
What is kept per file is one row:

- `kind` (`photo` | `video`), the bare `filename` (`DJI_0123.JPG`), the camera's
  own wall-clock reading (`captured_local`, no zone: the camera has none) and its
  offset against the flight's annotated start (`clock_offset_ms`, the «ajustado
  +43 s» the person saw), so a later reader can see how the moment was decided;
- `t_ms` — milliseconds from take-off, the replay's clock — and `duration_ms` for
  a video;
- `lat`/`lon` and where they came from (`position_source`: the camera's own GPS,
  or the track at that moment);
- `thumb_key`/`thumb_bytes`: ONE thumbnail of at most 480 px and 64 KiB (the API
  checks both), in the documents bucket under `{tenant}/flight-media/…`. NULL
  when the browser could not draw one (a DNG with no preview, a codec it cannot
  decode): the row still marks the moment.

## A TABLE OF ITS OWN, and not a column on `flight_photos` — measured

`flight_photos` (0105) was the obvious home and it does not fit:

- its `slot BETWEEN 1 AND 4` and `UNIQUE (flight_id, slot)` are the DJI format's
  four «moment pictures»; a card holds hundreds — relaxing them would leave the
  embedded rows with no constraint of their own;
- its `storage_key NOT NULL` is a JPEG the worker wrote; a matched file may have
  no thumbnail at all;
- its six readers — the replay, the shared link, the CSV/ZIP export, the history
  export, the panel's black-box counts and the agent — all mean «what the RECORD
  carried». Folding a person's files in would change what each of them says
  without any of them choosing to.

So: same SHAPE as `flight_photos` (composite FK to `flights`, CASCADE, `FORCE`
RLS, a platform `SELECT` for the sweep and the account deletion), different
table.

## Who reads it (the 0105 table, one row longer)

| reader | role | door |
|---|---|---|
| the studio (list, add, remove, thumbnail) | app | tenant policy |
| the shared link, when minted with photos | app | tenant policy after the token's definer |
| the orphan sweep | owner | `stored_objects` → `app_platform_stored_objects()`, platform policy |
| the account deletion | owner | `app_delete_account()`, with the switch |

`UPDATE` is revoked: a match is corrected by removing and adding again, and a
grant nobody uses is radius (`test_grants_have_a_policy.py`).

## The ceiling

300 files per flight (`flight_media.MAX_PER_FLIGHT`, in the API): the owner's
busiest record marks 21 photos; 300 thumbnails is under 20 MB per flight.

Probes as a TENANT where they insert (the cluster's migration role is
`NOSUPERUSER NOBYPASSRLS`): none here, the table is born empty.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0155"
down_revision = "0154"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"
_TABLE = "flight_media"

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
"""

#: 0147's definition for the way down: this one without its last branch.
_VIEW_0147 = _VIEW[: _VIEW.index("UNION ALL\n SELECT fm.tenant_id")]

#: `app_delete_account()` with ONE block added (the matched thumbnails), the rest
#: transcribed from 0117 verbatim — a migration cannot import another, and the
#: only difference between the two bodies must be the block this file is about.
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

#: 0117's body, for the way down.
_DELETE_ACCOUNT_0117 = """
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


def _platform_select_policy() -> str:
    """The platform read, aimed at the OWNER and behind the switch (0105's shape)."""
    return f"""
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY {_TABLE}_platform_select ON public.{_TABLE} '
        'FOR SELECT TO %I USING (public.app_platform_read())',
        current_user
    );
END
$do$
"""


def upgrade() -> None:
    conn = op.get_bind()
    op.create_table(
        _TABLE,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("flight_id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(5), nullable=False),
        # The bare name on the card. Never a path: a browser does not give one.
        sa.Column("filename", sa.String(255), nullable=False),
        # The camera's wall clock, as the file wrote it. No zone: it has none.
        sa.Column("captured_local", sa.DateTime(timezone=False)),
        # The camera clock against the flight's ANNOTATED start — the «ajustado
        # +43 s» the person saw, measured on the record's marks or corrected by
        # hand. Kept so how the moment was decided can be read later.
        sa.Column("clock_offset_ms", sa.BigInteger()),
        sa.Column("t_ms", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("lat", sa.Float()),
        sa.Column("lon", sa.Float()),
        sa.Column("position_source", sa.String(6)),
        sa.Column("thumb_key", sa.String(300)),
        sa.Column("thumb_bytes", sa.Integer()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
            name="fk_flight_media_flight",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["organization.id"], ondelete="CASCADE", name="fk_flight_media_tenant"
        ),
        sa.CheckConstraint("kind IN ('photo', 'video')", name="ck_flight_media_kind"),
        sa.CheckConstraint(
            "filename <> '' AND position('/' in filename) = 0 AND position(E'\\\\' in filename) = 0",
            name="ck_flight_media_filename_is_bare",
        ),
        sa.CheckConstraint("t_ms >= 0", name="ck_flight_media_t_ms"),
        sa.CheckConstraint(
            "duration_ms IS NULL OR (kind = 'video' AND duration_ms > 0)",
            name="ck_flight_media_duration_is_a_video_s",
        ),
        sa.CheckConstraint(
            "(lat IS NULL) = (lon IS NULL)", name="ck_flight_media_coordinates_travel_together"
        ),
        sa.CheckConstraint(
            "lat IS NULL OR (lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180)",
            name="ck_flight_media_coordinates_in_range",
        ),
        sa.CheckConstraint(
            "(lat IS NULL) = (position_source IS NULL) "
            "AND (position_source IS NULL OR position_source IN ('camera', 'track'))",
            name="ck_flight_media_position_says_where_from",
        ),
        sa.CheckConstraint(
            "(thumb_key IS NULL) = (thumb_bytes IS NULL) "
            "AND (thumb_bytes IS NULL OR thumb_bytes BETWEEN 1 AND 65536)",
            name="ck_flight_media_thumb_is_small",
        ),
        sa.UniqueConstraint("flight_id", "filename", name="uq_flight_media_file"),
    )
    op.create_index("ix_flight_media_tenant", _TABLE, ["tenant_id"])
    op.create_index("ix_flight_media_flight", _TABLE, ["flight_id", "t_ms"])

    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} FOR ALL "
        "USING (tenant_id = app_current_tenant()) "
        "WITH CHECK (tenant_id = app_current_tenant())"
    )
    op.execute(_platform_select_policy())
    # 0026 hands every new table the four verbs; a match is never edited.
    op.execute(f"REVOKE UPDATE ON {_TABLE} FROM {_APP_ROLE}")

    op.execute(_VIEW)
    op.execute(f"GRANT SELECT ON stored_objects TO {_APP_ROLE}")
    op.execute(_DELETE_ACCOUNT_0155)

    # --- Read back: a REVOKE that removed nothing, or a view that lost its option,
    # is not an error in PostgreSQL. Both have happened in this repository.
    options = conn.execute(
        sa.text("SELECT reloptions::text FROM pg_class WHERE relname = 'stored_objects'")
    ).scalar()
    if "security_invoker=true" not in (options or ""):
        raise RuntimeError(f"stored_objects came out WITHOUT security_invoker ({options!r})")
    if not conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_views WHERE viewname = 'stored_objects' "
            "AND definition ILIKE '%flight_media%' AND definition ILIKE '%thumb_key%'"
        )
    ).scalar():
        raise RuntimeError("stored_objects does not read flight_media.thumb_key")
    privileges = set(
        conn.execute(
            sa.text(
                "SELECT privilege_type FROM information_schema.role_table_grants "
                "WHERE table_name = :t AND grantee = :r"
            ),
            {"t": _TABLE, "r": _APP_ROLE},
        ).scalars()
    )
    if "UPDATE" in privileges or not {"SELECT", "INSERT", "DELETE"} <= privileges:
        raise RuntimeError(f"{_TABLE}: the app role holds {sorted(privileges)}")
    reads = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_proc WHERE proname = 'app_delete_account' "
            "AND prosrc ILIKE '%flight_media%'"
        )
    ).scalar()
    if reads != 1:
        raise RuntimeError("app_delete_account does not hand back the matched thumbnails")
    print(
        "0155 · flight_media: FORCE RLS, platform read, no UPDATE; swept; deleted with the account."
    )


def downgrade() -> None:
    op.execute(_DELETE_ACCOUNT_0117)
    op.execute(_VIEW_0147)
    op.execute(f"GRANT SELECT ON stored_objects TO {_APP_ROLE}")
    op.drop_table(_TABLE)
