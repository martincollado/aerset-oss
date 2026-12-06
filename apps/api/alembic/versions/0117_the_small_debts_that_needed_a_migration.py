# SPDX-License-Identifier: AGPL-3.0-or-later
"""The small debts of waves 64 and 65 that could not be paid without DDL.

Revision ID: 0117
Revises: 0116

Wave 67's only migration, and it carries four unrelated things because four
waves each left a debt whose cheapest half was one `ALTER`. They are written in
the order they are needed, not in the order they were found: 67b is blocked on
the first two columns and nothing else in this file, so those two go first and
the rest is appended below them.

## 1. `"user".notices_by_email` and `user_notifications.mailed_at` (67b)

The bells the product already rings live in `user_notifications` (0099) and are
written through `app_platform_notify_user`. Sending the same event by mail needs
two facts the schema cannot answer today: **may we write to this person at all**
and **has this row already left**.

`notices_by_email` sits in `"user"` for the reason 0096 wrote out at length for
`"preferredLanguage"` and that is not repeated here: a studio can hold two
people, whoever belongs to two studios does not change inbox when they switch,
and an organisation that could switch a member's mail on is an organisation
deciding what reaches a personal inbox. It is `NOT NULL DEFAULT true` and not
nullable-means-unasked, which is the one place this column differs from 0096's
and the difference is deliberate: a language has to be *chosen* before it is a
choice, while «do you want the mail we already show you in the bell» has a
defensible default, and the same default the bell already has. The unsubscribe
is per person, in Ajustes, and it is one boolean because the bell is one badge.

The grants are **measured and not written**: the privileges on `"user"` are
TABLE privileges (0026), so a new column arrives holding exactly what the table
holds — `SELECT` and `UPDATE` for `aerset_app`, which is what Ajustes needs to
read the switch and to flip it. Writing `GRANT SELECT ("notices_by_email")` on
top of that would be a catalogue entry that changes nothing and that reads, next
year, as «this column is grant-scoped» when it is not. What this migration does
instead is assert it, because «it inherits» is an intention until it is read
back.

`user_notifications.mailed_at` is the worker's own bookkeeping: NULL means «this
bell has not left by mail», a timestamp means it has, and the unique
`(user_id, dedupe_key)` of 0099 is what already stops a second row for the same
subject. The worker connects **as the owner** (0099's own note, and 0102's), so
it needs no grant at all; what it needs is that nobody else can write it.

**And that is why this file revokes a TABLE privilege to hand back a column
one.** 0029's lesson, spelled out again because it costs a table lock to learn:
`REVOKE UPDATE (mailed_at) ON user_notifications FROM aerset_app` runs without
error and without effect while the role still holds `UPDATE` on the table. The
app updates exactly one column of this table — `read_at`, from
`POST /v1/notifications/{id}/read`, from `read-all`, and from «no sugerir» in
`routes/spots.py` — so the table privilege becomes a column privilege on
`read_at` and `mailed_at` is left with `SELECT` only. `mailed_at` is READ by the
app on purpose: the bell can say «te lo enviamos también por correo», and that
sentence must not need a second door.

## 2. `app_delete_account()` hands back the history export's archive (64b)

Issue #248. The function already collects three families of object key —the
studio's documents, the photographs a flight record carried, and the `.txt` of a
parked import— and hands them to the route, which deletes every one of them from
the bucket. It did NOT collect `history_export_jobs.object_key`, and that object
is the whole logbook with its telemetry in one file. The row went with the
account by cascade; the bytes stayed until the ephemeral sweep reached them,
seven days later. Wave 64 measured the gap and left it as a RED-when-fixed test
rather than as a comment; this is the fix that turns it red.

The function is **recreated whole** and not patched, because there is no other
way: a migration cannot import another, so 0105's body is transcribed here with
one block added — the `SELECT` that 64b wrote in its own test, verbatim, in the
place the three others already occupy. The transcription keeps 0105's comments as
they stand, Spanish included: what makes this file safe to read next to
`pg_get_functiondef` is that the ONLY difference between the two bodies is the
block this migration is about.

The signature does not move. `CREATE OR REPLACE` cannot change the output
columns, so a fourth family of keys in a column of its own would cost a `DROP`
plus a `CREATE` — a window with no function, a lost ACL, and every caller of the
four columns rewritten — for keys the caller does exactly the same thing with.

## 3. `spot_suggestion_dismissals` (64c)

Wave 64c had no migration and said so: «no sugerir» was written as `read_at` on
the person's own notice, which is durable and free and which has one asymmetry —
a field the weekly sweep has not announced yet has no row to mark, so the screen
could not offer to silence it and said so in a sentence. This table is the
column that wave could not write, and with it `announced` stops being a
condition for silencing anything: it goes on travelling, because «this was
announced» is a true and useful fact about a suggestion, but the button no longer
depends on it.

It is the third class of data, of `user_notifications` and `job_candidate_prefs`:
a person's, inside a studio. The full list of who reads it is at the DDL.

## 4. `occurrence_transitions` (65a)

Wave 65a wrote the state machine and its route and could not write a migration,
so «who moved this report and when» was `updated_at` plus the handler's name and
no more. This is that history, one row per act, written in the SAME transaction
as the `UPDATE` of `occurrences.status` — a history written afterwards, or by a
trigger nobody can see from the route, is a history that disagrees with the row
the first time a transaction rolls back.

The **cola con enlace caducable** of the same wave is NOT here: that decision is
the owner's and it is still open.

Probes as a TENANT where they insert (the cluster's migration role is
`NOSUPERUSER NOBYPASSRLS`).
"""

import sqlalchemy as sa
from alembic import op

revision = "0117"
down_revision = "0116"
branch_labels = None
depends_on = None

#: The one column of `user_notifications` the API writes. Everything else on the
#: table is the platform's, and after this migration the grant says so.
_APP_WRITES = "read_at"

_MAIL_STATEMENTS = [
    'ALTER TABLE "user" ADD COLUMN notices_by_email boolean NOT NULL DEFAULT true',
    "ALTER TABLE user_notifications ADD COLUMN mailed_at timestamptz",
    # See the header: the column-scoped REVOKE is the no-op, the table-scoped one
    # is the change. The GRANT that follows is what keeps «mark read» working.
    "REVOKE UPDATE ON user_notifications FROM aerset_app",
    f"GRANT UPDATE ({_APP_WRITES}) ON user_notifications TO aerset_app",
    # The STUDIO half of the same bookkeeping (67b): `notifications` (0013) carries
    # FLIGHT_IMPORT, HISTORY_EXPORT, FLEET_ALERT, BATTERY_HEALTH and
    # TRAINING_CURRENCY. Same meaning, same narrowing: the app writes `read_at`
    # there and nothing else (`/v1/notifications/{id}/read`, `/read-all`).
    "ALTER TABLE notifications ADD COLUMN mailed_at timestamptz",
    "REVOKE UPDATE ON notifications FROM aerset_app",
    # `notifications` carries `updated_at` with `onupdate=func.now()` (the mixin),
    # so every ORM UPDATE writes it: the grant names both, or «mark read» dies.
    f"GRANT UPDATE ({_APP_WRITES}, updated_at) ON notifications TO aerset_app",
]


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

#: 0105's body, for the `downgrade`. A transcription, and it cannot be anything
#: else — the same rule that file wrote for 0093's.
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

# ---------------------------------------------------------------------------
# 3 · `spot_suggestion_dismissals` — «no sugerir», with no notice to lean on
# ---------------------------------------------------------------------------
#
# WHO READS THIS TABLE, in full, because a table under FORCE that a path forgets
# to set the context for reads as empty and never as an error:
#
# - `GET /v1/spots/suggestions` (`routes/spots.py`), as the PERSON — the route
#   already calls `set_user_context` before it reads the bell, and it is the same
#   context this needs.
# - `POST /v1/spots/suggestions/{key}/dismiss`, the only writer.
# - **Nobody else, and the worker least of all.** `apps/worker/.../
#   spot_suggestions.py` connects as the owner and this table has NO platform
#   policy, so the weekly sweep cannot see a silence and may still ring a bell
#   for a field somebody silenced before it ever got announced. That is deliberate
#   and it is the cheap half: the bell is one line that the screen then ignores
#   for ever, whereas a platform door onto «what this person does not want to
#   hear about» is a door onto a person's silences. If it ever becomes worth
#   closing, the shape is a policy `TO aerset USING (app_platform_read())` and a
#   worker that sets nothing — not a grant to the application role.
#
# The primary key is the row's identity and there is no `id`: a silence is one per
# (studio, person, field), an `INSERT … ON CONFLICT DO NOTHING` is the whole write
# path, and a surrogate key would let the same silence exist twice.
#
# `tenant_id` is in the KEY and in the POLICY although the frontier asked for is
# the person's. The suggestion is computed out of the studio's own logbook, so the
# same person in two studios is being suggested two different sets of fields;
# collapsing the silence across studios would silence a field in a studio where
# nobody ever saw it. The person half is what makes this the third class of data;
# the tenant half is the ordinary one every table carrying `tenant_id` has.

_DISMISSALS = [
    "CREATE TABLE spot_suggestion_dismissals (\n"
    "    tenant_id    text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,\n"
    '    user_id      text NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,\n'
    "    key          varchar(80) NOT NULL,\n"
    "    dismissed_at timestamptz NOT NULL DEFAULT now(),\n"
    "    PRIMARY KEY (tenant_id, user_id, key)\n"
    ")",
    "ALTER TABLE spot_suggestion_dismissals ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE spot_suggestion_dismissals FORCE ROW LEVEL SECURITY",
    "CREATE POLICY spot_suggestion_dismissals_mine ON spot_suggestion_dismissals FOR SELECT\n"
    "    USING (user_id = app_current_user() AND tenant_id = app_current_tenant())",
    "CREATE POLICY spot_suggestion_dismissals_silence ON spot_suggestion_dismissals FOR INSERT\n"
    "    WITH CHECK (user_id = app_current_user() AND tenant_id = app_current_tenant())",
    # The four arrive by the default privileges of 0026 and two of them would be
    # ungoverned (`test_grants_have_a_policy`): a silence is written once and read
    # for ever, and un-silencing is a product decision nobody has taken.
    "REVOKE ALL ON spot_suggestion_dismissals FROM aerset_app",
    "GRANT SELECT ON spot_suggestion_dismissals TO aerset_app",
    "GRANT INSERT (tenant_id, user_id, key) ON spot_suggestion_dismissals TO aerset_app",
]

# ---------------------------------------------------------------------------
# 4 · `occurrence_transitions` — who moved a report, and when
# ---------------------------------------------------------------------------
#
# WHO READS THIS TABLE:
#
# - `GET /v1/occurrences/{id}` (`routes/occurrences.py`), as the person, to paint
#   the timeline on the report's page.
# - `POST /v1/occurrences/{id}/transition`, which writes one row per act in the
#   SAME transaction as the `UPDATE` of `occurrences.status`.
# - Nobody else. There is no platform policy and no definer, for 0109's own
#   reason (article 15(2)): a report is not the studio's, and least of all is the
#   record of who handled it.
#
# **The policy is `occurrence_attachments`' (0116), transcribed with `actor` in
# the place of `created_by`** — read it there rather than re-deriving it here. The
# frontier of the report is the frontier of everything that hangs off it: the
# author, the handler this report was assigned to, and the studio's handler. A
# colleague therefore reads NO transitions at all, which is a notch stricter than
# «the acts are public and the narrative is not» and is the notch the projection
# of 0109 already chose for the attachment of a report: a timeline of who took
# and closed a report, at what hour, is the de-identification undone by a
# timestamp, exactly as a photograph of the aircraft is by a place and a day.
#
# Append-only. No `UPDATE` and no `DELETE` policy and no grant for either: a
# history somebody can edit is not a history. Rows go with the report, and the
# report with the studio, by the composite cascade.
#
# The composite foreign key to `occurrences (id, tenant_id)` leans on the
# `UNIQUE (id, tenant_id)` that 0116 had to add — 0109's primary key is `id`
# alone — and it is what makes a row of one studio's report impossible to hang
# off another studio's tenant.

_TRANSITION_ACTS = ("SUBMIT", "TAKE", "CLOSE")
_OCCURRENCE_STATUSES = ("DRAFT", "OPEN", "UNDER_REVIEW", "CLOSED")


def _in_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


_TRANSITIONS = [
    "CREATE TABLE occurrence_transitions (\n"
    "    id            uuid PRIMARY KEY DEFAULT uuidv7(),\n"
    "    tenant_id     text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,\n"
    "    occurrence_id uuid NOT NULL,\n"
    "    act           varchar(20) NOT NULL,\n"
    "    from_status   varchar(20) NOT NULL,\n"
    "    to_status     varchar(20) NOT NULL,\n"
    '    actor         text REFERENCES "user"(id) ON DELETE SET NULL,\n'
    "    at            timestamptz NOT NULL DEFAULT now(),\n"
    "    CONSTRAINT fk_occurrence_transitions_report\n"
    "        FOREIGN KEY (occurrence_id, tenant_id)\n"
    "        REFERENCES occurrences (id, tenant_id) ON DELETE CASCADE,\n"
    f"    CONSTRAINT ck_occurrence_transitions_act CHECK (act IN ({_in_list(_TRANSITION_ACTS)})),\n"
    "    CONSTRAINT ck_occurrence_transitions_states CHECK (\n"
    f"        from_status IN ({_in_list(_OCCURRENCE_STATUSES)})\n"
    f"        AND to_status IN ({_in_list(_OCCURRENCE_STATUSES)})\n"
    "        AND from_status <> to_status\n"
    "    )\n"
    ")",
    "CREATE INDEX ix_occurrence_transitions_report\n"
    "    ON occurrence_transitions (tenant_id, occurrence_id, at)",
    "ALTER TABLE occurrence_transitions ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE occurrence_transitions FORCE ROW LEVEL SECURITY",
    "CREATE POLICY occurrence_transitions_read ON occurrence_transitions FOR SELECT\n"
    "    USING (\n"
    "        tenant_id = app_current_tenant()\n"
    "        AND (\n"
    "            actor = app_current_user()\n"
    "            OR EXISTS (\n"
    "                SELECT 1 FROM occurrences o\n"
    "                 WHERE o.id = occurrence_id AND o.tenant_id = occurrence_transitions.tenant_id\n"
    "                   AND (o.created_by = app_current_user()\n"
    "                        OR o.handler_user_id = app_current_user())\n"
    "            )\n"
    "            OR app_current_user() = app_occurrence_handler()\n"
    "        )\n"
    "    )",
    "CREATE POLICY occurrence_transitions_write ON occurrence_transitions FOR INSERT\n"
    "    WITH CHECK (tenant_id = app_current_tenant() AND actor = app_current_user())",
    "REVOKE ALL ON occurrence_transitions FROM aerset_app",
    "GRANT SELECT ON occurrence_transitions TO aerset_app",
    "GRANT INSERT (tenant_id, occurrence_id, act, from_status, to_status, actor)\n"
    "    ON occurrence_transitions TO aerset_app",
]


def _assert_mail_columns(conn: sa.engine.Connection) -> None:
    """Read the two columns of 67b back: privileges, default and nullability."""
    for privilege in ("SELECT", "UPDATE"):
        held = conn.execute(
            sa.text(
                "SELECT has_column_privilege('aerset_app', '\"user\"', 'notices_by_email', :p)"
            ),
            {"p": privilege},
        ).scalar()
        if not held:
            raise RuntimeError(
                f'aerset_app cannot {privilege} "user".notices_by_email: the switch in '
                "Ajustes would be invisible or unflippable."
            )
    can_read, can_write = conn.execute(
        sa.text(
            "SELECT has_column_privilege('aerset_app', 'user_notifications', "
            "'mailed_at', 'SELECT'), "
            "has_column_privilege('aerset_app', 'user_notifications', "
            "'mailed_at', 'UPDATE')"
        )
    ).one()
    if not can_read:
        raise RuntimeError("the app cannot read user_notifications.mailed_at.")
    if can_write:
        raise RuntimeError(
            "the app can still write user_notifications.mailed_at: the table-wide UPDATE "
            "was not narrowed, so the column REVOKE is the silent no-op of 0029."
        )
    if not conn.execute(
        sa.text("SELECT has_column_privilege('aerset_app', 'user_notifications', :c, 'UPDATE')"),
        {"c": _APP_WRITES},
    ).scalar():
        raise RuntimeError("marking a personal notice read just stopped working.")
    default, not_null = conn.execute(
        sa.text(
            "SELECT column_default, is_nullable = 'NO' FROM information_schema.columns "
            "WHERE table_name = 'user' AND column_name = 'notices_by_email'"
        )
    ).one()
    if not not_null or default != "true":
        raise RuntimeError(
            f"notices_by_email is not NOT NULL DEFAULT true (default={default!r}): "
            "an account born without a value would receive nothing and say nothing."
        )


def _assert_the_archive_is_handed_back(conn: sa.engine.Connection) -> None:
    """The function reads `history_export_jobs`, in its own catalogue entry.

    Cheap and it bites: the whole debt of 64b is one `SELECT` that was missing,
    and a `CREATE OR REPLACE` that silently replaced the body with the old one
    —a bad merge, a transcription that dropped a block— would leave every test
    of this repository green and the ZIP on disk.
    """
    reads = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_proc "
            "WHERE proname = 'app_delete_account' AND prosrc ILIKE '%history_export_jobs%'"
        )
    ).scalar()
    if reads != 1:
        raise RuntimeError(
            "app_delete_account() does not read history_export_jobs: the logbook's archive "
            "would stay in the bucket after the account is gone (issue #248)."
        )


def _probe_the_new_tables(conn: sa.engine.Connection) -> None:
    """Both tables refuse a row that is nobody's, as a TENANT and as a PERSON.

    The migration role is `NOSUPERUSER NOBYPASSRLS` in the cluster, so `FORCE`
    applies to it too and the context has to be set before anything is written.
    Each probe expects a REFUSAL and names the constraint it must come from: a
    row that goes in is the boundary not biting, and a row refused by the wrong
    thing is a probe measuring something else.
    """
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'probe-0117', true)"))
    conn.execute(sa.text("SELECT set_config('app.user_id', 'probe-0117-user', true)"))

    # A silence written for SOMEBODY ELSE. The FK to `"user"` may fire first —
    # there is no such account — and both endings are a refusal by name.
    try:
        with conn.begin_nested():
            conn.execute(
                sa.text(
                    "INSERT INTO spot_suggestion_dismissals (tenant_id, user_id, key) "
                    "VALUES ('probe-0117', 'probe-0117-somebody-else', 'k')"
                )
            )
    except sa.exc.IntegrityError:
        pass
    except sa.exc.ProgrammingError as exc:
        # In the cluster the migration role is NOSUPERUSER NOBYPASSRLS, so the
        # POLICY refuses the row before the FK gets a look — which is the very
        # frontier this probe is for (stg, 2026-09-09: «new row violates
        # row-level security policy»). Locally the owner bypasses RLS and it is
        # the FK that answers. Both are the refusal; anything else is not.
        if "row-level security" not in str(exc):
            raise RuntimeError(
                f"the silence probe never reached a boundary: {str(exc)[:160]}"
            ) from exc
    else:
        raise RuntimeError(
            "a silence was written in somebody else's name: "
            "spot_suggestion_dismissals_silence does not bite."
        )

    # An act that is not in the state machine. The composite FK to `occurrences`
    # fires too (there is no report), and both name a constraint of this table.
    try:
        with conn.begin_nested():
            conn.execute(
                sa.text(
                    "INSERT INTO occurrence_transitions "
                    "(tenant_id, occurrence_id, act, from_status, to_status, actor) "
                    "VALUES ('probe-0117', uuidv7(), 'REOPEN', 'CLOSED', 'OPEN', "
                    "'probe-0117-user')"
                )
            )
    except sa.exc.IntegrityError as exc:
        named = str(exc)
        if (
            "ck_occurrence_transitions_act" not in named
            and "fk_occurrence_transitions_report" not in named
        ):
            raise RuntimeError(
                f"the act probe was refused by something else: {named[:200]}"
            ) from exc
    except sa.exc.ProgrammingError as exc:
        raise RuntimeError(f"the act probe never reached a constraint: {str(exc)[:160]}") from exc
    else:
        raise RuntimeError("a fourth act got into occurrence_transitions: the CHECK does not bite.")


def upgrade() -> None:
    conn = op.get_bind()
    for statement in _MAIL_STATEMENTS:
        op.execute(statement)
    _assert_mail_columns(conn)

    op.execute(_DELETE_ACCOUNT_0117)
    _assert_the_archive_is_handed_back(conn)

    for statement in _DISMISSALS + _TRANSITIONS:
        op.execute(statement)
    _probe_the_new_tables(conn)

    total = conn.execute(sa.text('SELECT count(*) FROM "user"')).scalar_one()
    parked = conn.execute(
        sa.text("SELECT count(*) FROM history_export_jobs WHERE object_key IS NOT NULL")
    ).scalar_one()
    for column, privilege, expected in (
        ("mailed_at", "SELECT", True),
        ("mailed_at", "UPDATE", False),
        ("read_at", "UPDATE", True),
    ):
        has = conn.execute(
            sa.text("SELECT has_column_privilege('aerset_app', 'notifications', :c, :p)"),
            {"c": column, "p": privilege},
        ).scalar()
        if has is not expected:
            raise RuntimeError(
                f"notifications.{column} {privilege} for aerset_app is {has}, expected {expected}: "
                "the studio half of the notice mail would be either unreadable or writable by the app."
            )
    print(
        f"0117 · accounts reachable by mail unless they say otherwise: {total} · "
        f"history archives now handed back on deletion: {parked} · "
        "spot_suggestion_dismissals and occurrence_transitions under FORCE."
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS occurrence_transitions")
    op.execute("DROP TABLE IF EXISTS spot_suggestion_dismissals")
    # Back to 0105's body, which is a transcription and cannot be anything else.
    # The archive stops being handed back, which is the hole 64b documented and
    # `test_account_deletion.py` measures in whichever direction it stands.
    op.execute(_DELETE_ACCOUNT_0105)
    op.execute("REVOKE UPDATE ON user_notifications FROM aerset_app")
    op.execute("GRANT UPDATE ON notifications TO aerset_app")
    op.execute("ALTER TABLE notifications DROP COLUMN IF EXISTS mailed_at")
    op.execute("GRANT UPDATE ON user_notifications TO aerset_app")
    op.execute("ALTER TABLE user_notifications DROP COLUMN IF EXISTS mailed_at")
    op.execute('ALTER TABLE "user" DROP COLUMN IF EXISTS notices_by_email')
