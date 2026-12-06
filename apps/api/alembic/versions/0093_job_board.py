# SPDX-License-Identifier: AGPL-3.0-or-later
"""The community job board: postings, applications and the reveal (issue #231, F1).

A studio publishes that a shoot needs a pilot; pilots apply; the offerer picks
one and, at that instant and only then, the two sides exchange contact details
and the shoot's exact detail. The design is
`docs/decisiones/bolsa-empleo-dossier.md`; the five owner decisions of #231 are
what this migration executes. The pure half is `aerset_domain/job_board.py`.

## Three tables, and the frontier of each one is a DIFFERENT question

| Table | Frontier | Who reads it |
|---|---|---|
| `job_postings` | the offering TENANT, plus «published and there is a session» | the studio (its own, in any state) and every logged-in member of the community (only what is published) |
| `job_applications` | the candidate (AUTHOR) **OR** the posting's tenant | exactly the two sides, and nobody else |
| `job_application_events` | the same two, with `kind` PAIRED to the side | idem |
| `job_candidate_prefs` | the AUTHOR, and nobody else at all | its own person |

## The `OR` is the whole point, and it is NOT migration 0076 copied

`agent_sessions` (0076) carries two frontiers joined with `AND` because both
describe the SAME owner: the studio pays for the quota and the person owns the
transcript. Here the two sides are OPPOSED — one is the offerer, the other is the
candidate — so the operator is `OR`. Copying 0076 literally would leave the table
unreadable for everybody: a candidate is never `app_current_tenant()` of the
posting, and the offerer is never `app_current_user()` of the application.

## `job_applications.tenant_id` is NOT the tenant of whoever wrote the row

**Read that twice.** Everywhere else in this repository `tenant_id` means «whose
row is this». Here it means «which posting does this answer». Whoever writes
`WHERE tenant_id = principal.tenant_id` to list «my applications» gets ZERO rows
and no error.

**It is called `tenant_id` anyway and on purpose.**
`apps/api/tests/test_tenant_isolation.py` keys its walk off the PRESENCE of a
column with that name, and `NO_RLS_WITH_REASON` is empty, which is this
repository asserting «`tenant_id` is an RLS frontier, without exceptions».
Calling it `posting_tenant_id` would take the table out of that sweep in silence,
which is the exact shape of the trap `extension_tokens` cost. The frontier is
real; what was needed is this note.

The candidate's OWN tenant is not a frontier here, and that is the argument that
left `user_survey` without a `tenant_id` (#177): an application is a PERSON's. If
a studio has two people, one applying gives their colleague no right to read it;
and whoever belongs to two studios (#185) would be applying or not depending on
which one happened to be active.

## Exactly ONE definer for the application role, and it is the reveal

Accepting is the one act that CROSSES the frontier: it writes an event in the
offerer's tenant AND has to fold in the CANDIDATE's contact, which is data from
the other side, and both atomically — an «accepted» with no contact communicates
nothing, and a contact with no acceptance is a reveal with no cause. Everything
else (`seen`, `rejected`, `withdrawn`) is an ordinary `INSERT` whose policy pairs
the `kind` with the side, which is what replaces the per-column privileges that
do not exist: there is a single application role, so «this column, this side»
cannot be expressed with a `GRANT`.

**The four platform functions are a different job and they are the WORKER's.**
§3.5 of the dossier says there is no `app_platform_*` in F1, and that is still
true of what it was about: the panel does not read the board. What does read
across tenants is the retention sweep, which §5.4 requires in this same wave and
which runs as the OWNER — so it needs the switch or it deletes zero rows with the
job closing green.

## `FORCE` binds the OWNER, for the eleventh time in this repository

Every function here — the application's and the platform's — turns a switch on
and puts it back. A `SECURITY DEFINER` runs as the owner and `FORCE` binds the
owner, so without that line a read answers zero rows with no error and an insert
fails loudly (measured in 0085: the symptom depends on the OPERATION).

`app_delete_account` is touched for the same reason and it is the most expensive
operation in this repository, so it is done the way 0088 did it:
`CREATE OR REPLACE` keeping the signature byte for byte — the four output
columns are part of the type and changing them would need a `DROP`, i.e. a window
with no function and a lost ACL.

## Owner decision 5: SET NULL **and CLOSE**, in the same transaction

`job_postings.created_by` is `ON DELETE SET NULL`, as `spots.created_by` is: the
row survives as history with no author, which is this house's pattern for
community data. `RESTRICT` was rejected in as many words — it would block
somebody's right to delete their own account for having a live posting.

But a posting with nobody behind it cannot go on taking applications, so
`app_delete_account` CLOSES the live ones (`draft` and `published`) **before**
deleting the user, in its own transaction. Not a sweep afterwards: between the
deletion and the nightly job somebody would apply to a posting that can never
answer.

## Retention, and the deadlines travel as PARAMETERS

Five deadlines, all in `aerset_domain/job_board.py` with their reason, applied
by `job_board_sweep` at 05:40. Baked into the function body, changing them in the
domain would silently stop changing anything, because the migration is already
applied — the discipline of #216, #155 and the extension token's idle window.

The one the owner decided is the reveal: **90 days, and then the `jsonb` is
emptied leaving the event**. Keeping the row and dropping the payload is what
preserves the ability to count acceptances without keeping the pin and both
sides' contact details.

## Why a posting is CLOSED and never deleted

There is no `DELETE` policy and the `REVOKE` is what makes that true. It is the
only way the applications already sent go on meaning something, and the only way
the retention deadline has something to hang off. 0029 → 0081 is the twelve
migrations this repository already spent learning that a `GRANT` the 0026 default
privileges hand out plus a missing policy answers `DELETE 0` with no error.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

revision = "0093"
down_revision = "0092"
branch_labels = None
depends_on = None


# ---------------------------------------------------------------------------
# The vocabularies, transcribed on purpose
# ---------------------------------------------------------------------------
#
# Written out here and NOT imported from `aerset_domain.job_board`: a migration
# does not import from the domain, because the domain moves and this migration
# has to go on applying identically to a database that already ran it. What stops
# the copies parting is `test_job_zone_vocabulary.py`, which reads THIS file with
# `ast` and crosses it against the domain and against `forms.ts` — the discipline
# of `test_document_kinds.py` and of the `_VOCABULARIO` of 0084.

_REGIONS = (
    "Andalucía",
    "Aragón",
    "Asturias, Principado de",
    "Balears, Illes",
    "Canarias",
    "Cantabria",
    "Castilla y León",
    "Castilla - La Mancha",
    "Cataluña",
    "Comunitat Valenciana",
    "Extremadura",
    "Galicia",
    "Madrid, Comunidad de",
    "Murcia, Región de",
    "Navarra, Comunidad Foral de",
    "País Vasco",
    "Rioja, La",
    "Ceuta",
    "Melilla",
)

_REQUESTABLE_SLOTS = (
    "PILOT:PILOT_TRAINING_A1_A3",
    "PILOT:PILOT_COMPETENCE_A2",
    "PILOT:RADIO_OPERATOR",
    "PILOT:QUALIFICATION",
    "PILOT:INSURANCE",
    "PILOT:OPERATOR_REGISTRATION",
    "FLIGHT_PERMIT:STS_ES_01",
    "FLIGHT_PERMIT:STS_ES_02",
    "FLIGHT_PERMIT:STS_EU_01",
    "FLIGHT_PERMIT:STS_EU_02",
    "FLIGHT_PERMIT:STS_DECLARATION",
)

_POSTING_STATUS = ("draft", "published", "closed", "filled", "expired")
_OPERATED_BY = ("PRODUCTORA", "PILOTO", "PLATFORM")
_EVENT_KINDS = ("seen", "withdrawn", "rejected", "accepted")
_OPERATION_TYPES = ("VLOS", "EVLOS", "BVLOS")
_ENVIRONMENTS = ("URBAN", "RURAL", "COASTAL", "INDUSTRIAL", "PROTECTED_NATURAL")
_DECLARED_HOURS = ("MENOS_50", "DE_50_A_200", "DE_200_A_500", "MAS_500")


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def _platform_policy(table: str, cmd: str) -> str:
    """A PANEL/WORKER policy: bound to the owner role and behind 0052's switch.

    Copied from 0085 rather than imported, for the reason written there: the
    previous migration may be rewritten or withdrawn and this one still has to
    apply the same way. The role name is resolved with `current_user` and never
    written: Alembic runs with `ADMIN_DATABASE_URL`, so it is the owner by
    construction.
    """
    suffix = cmd.lower()
    if cmd == "INSERT":
        check = "WITH CHECK (public.app_platform_read())"
    elif cmd == "UPDATE":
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
# The one definer the APPLICATION role gets
# ---------------------------------------------------------------------------

_ACCEPT = """
CREATE FUNCTION app_job_application_accept(p_application_id uuid, p_revealed jsonb)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev_platform text := current_setting('app.platform', true);
    v_tenant text;
    v_author text;
    v_email text;
    v_actor text := public.app_current_user();
    n integer;
BEGIN
    -- 1 · Resolve the application UNDER THE CALLER'S CONTEXT, which is what
    --     checks that whoever accepts is the offerer. Reading it here rather
    --     than trusting a parameter is the difference between a function that
    --     verifies and one that obeys.
    SELECT a.tenant_id, a.created_by INTO v_tenant, v_author
      FROM public.job_applications a
     WHERE a.id = p_application_id
       AND a.tenant_id = public.app_current_tenant();
    IF v_tenant IS NULL THEN
        RETURN 0;
    END IF;

    -- 2 · The candidate's contact. `user` carries no RLS (measured:
    --     relrowsecurity = f), so this read needs no switch — and it is the
    --     ONLY thing this function reaches for across the frontier.
    SELECT u.email INTO v_email FROM public."user" u WHERE u.id = v_author;

    -- 3 · THE SWITCH, and it has to be the PLATFORM one — measured, not chosen.
    --
    --     §3.4 of the dossier proposed `set_config('app.tenant_id', v_tenant)`
    --     here and that is NOT enough, which only shows by running it: this
    --     function is `SECURITY DEFINER`, so it runs as the owner, and
    --     `job_application_events` is `FORCE`. The ordinary insert policy pairs
    --     the `kind` with the side and **`accepted` is deliberately in neither
    --     branch** — that is the whole point of the pairing — so no matter which
    --     tenant is set, nothing matches and PostgreSQL answers
    --     `new row violates row-level security policy for table
    --     "job_application_events"`. Loud, which is the good side and exactly
    --     what 0085 measured: a `WITH CHECK` that does not match is an ERROR,
    --     while a capped `SELECT` is silence.
    --
    --     So the door is the owner's, the one 0052 built, and it is opened for
    --     the length of ONE statement and put back. It is also what
    --     `test_definer_under_force.py` looks for: this function names three
    --     `FORCE`d tables and `WITHOUT_THE_SWITCH_WITH_REASON` is EMPTY and may
    --     only shrink, so the alternative is a written debt.
    --
    --     Setting `app.tenant_id` as well would be decoration: `v_tenant` was
    --     already read under the CALLER's context three lines up, which is the
    --     authorisation, and the row is written with that value. A second switch
    --     that changes nothing is a line whoever reads this would have to
    --     disprove.
    PERFORM set_config('app.platform', 'on', true);

    -- `ON CONFLICT DO NOTHING` against `ux_job_application_events_one_per_kind`:
    -- the second acceptance writes nothing and returns 0. The route checks the
    -- derived state first and answers 409 with its sentence; this is the atomic
    -- backstop, and returning the row count is what lets a write that hit
    -- nothing be LOGGED instead of answered with a 200 (the pattern of
    -- `app_apply_subscription`).
    INSERT INTO public.job_application_events
        (application_id, tenant_id, kind, actor, revealed)
    VALUES (p_application_id, v_tenant, 'accepted', v_actor,
            coalesce(p_revealed, '{}'::jsonb)
              || jsonb_build_object('candidate_email', v_email))
    ON CONFLICT (application_id, kind) DO NOTHING;
    GET DIAGNOSTICS n = ROW_COUNT;

    PERFORM set_config('app.platform', coalesce(prev_platform, ''), true);
    RETURN n;
END
$$
"""

_ACCEPT_DROP = "DROP FUNCTION IF EXISTS app_job_application_accept(uuid, jsonb)"


# ---------------------------------------------------------------------------
# The platform side: three readers and one purge, all for the WORKER
# ---------------------------------------------------------------------------
#
# `RETURNS SETOF` for the same reason as 0054 and 0084: the projection stays in
# the module that reads it, so counting one more thing does not ask for a
# migration. None of them can enumerate anything the sweep is not entitled to —
# they are the owner's path and `EXECUTE` is revoked from `PUBLIC`, and the
# application role is not a member of the owner (measured in production:
# `pg_auth_members` is empty for both roles).

_PLATFORM_READERS = {
    "app_platform_job_postings()": """
CREATE FUNCTION app_platform_job_postings()
RETURNS SETOF public.job_postings
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.job_postings;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    "app_platform_job_applications()": """
CREATE FUNCTION app_platform_job_applications()
RETURNS SETOF public.job_applications
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.job_applications;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    "app_platform_job_application_events()": """
CREATE FUNCTION app_platform_job_application_events()
RETURNS SETOF public.job_application_events
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.job_application_events;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
}

#: The purge. Five deadlines, five numbers back, ONE transaction.
#:
#: Expiring is not a deletion and it is not derived when serving: a state that
#: only exists while somebody looks at it is a state the aggregate queries never
#: see. `expires_on` is written at publication time by the domain
#: (`job_board.expiry_for`), so here it is a date comparison and nothing else —
#: which is why the sixty days do NOT travel as a parameter: they are spent
#: before the row exists.
_PURGE = """
CREATE FUNCTION app_platform_job_board_purge(
    p_draft_days integer,
    p_finished_days integer,
    p_withdrawn_days integer,
    p_reveal_days integer
)
RETURNS TABLE (
    drafts_deleted integer,
    postings_expired integer,
    finished_deleted integer,
    withdrawn_deleted integer,
    reveals_purged integer
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    -- THE ORDER IS PART OF THE DESIGN, and it is the narrow rules FIRST.
    --
    -- Deleting a finished posting takes its applications and their events with
    -- it by cascade. Run last, every count matches what the sweep measured
    -- beforehand; run first, a withdrawn application on a year-old closed
    -- posting is counted as due and then removed by somebody else's rule, and
    -- `job_board_sweep` reports «había vencidas y me llevé cero» at ERROR about
    -- a purge that did exactly the right thing. A false alarm is an alarm
    -- somebody silences.

    -- 1 · The reveal: the `jsonb` is EMPTIED and the event stays (owner decision
    --     4). `revealed_purged_at` is what tells «it was emptied at ninety days»
    --     from «there was nothing to reveal», which are two different facts and
    --     would otherwise be the same empty object.
    UPDATE public.job_application_events
       SET revealed = '{}'::jsonb, revealed_purged_at = now()
     WHERE kind = 'accepted'
       AND revealed <> '{}'::jsonb
       AND created_at < now() - make_interval(days => p_reveal_days);
    GET DIAGNOSTICS reveals_purged = ROW_COUNT;

    -- 2 · Withdrawn applications. Dated by the WITHDRAWAL and not by the
    --     application: whoever withdraws is asking to be out from that moment.
    DELETE FROM public.job_applications a
     WHERE EXISTS (
        SELECT 1 FROM public.job_application_events e
         WHERE e.application_id = a.id
           AND e.kind = 'withdrawn'
           AND e.created_at < now() - make_interval(days => p_withdrawn_days)
     );
    GET DIAGNOSTICS withdrawn_deleted = ROW_COUNT;

    -- 3 · Drafts nobody has touched.
    DELETE FROM public.job_postings
     WHERE status = 'draft'
       AND updated_at < now() - make_interval(days => p_draft_days);
    GET DIAGNOSTICS drafts_deleted = ROW_COUNT;

    -- 4 · A published posting whose day has come. It stamps `closed_at = now()`,
    --     so the rule below cannot take it in the same run: expiring starts its
    --     own year rather than ending one.
    UPDATE public.job_postings
       SET status = 'expired', closed_at = now(), updated_at = now()
     WHERE status = 'published' AND expires_on < current_date;
    GET DIAGNOSTICS postings_expired = ROW_COUNT;

    -- 5 · Finished postings and, by cascade, their applications and events.
    DELETE FROM public.job_postings
     WHERE status IN ('closed', 'filled', 'expired')
       AND coalesce(closed_at, updated_at) < now() - make_interval(days => p_finished_days);
    GET DIAGNOSTICS finished_deleted = ROW_COUNT;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN NEXT;
END
$$
"""

_PURGE_SIGNATURE = "app_platform_job_board_purge(integer, integer, integer, integer)"


# ---------------------------------------------------------------------------
# `app_delete_account`: the 0088 body plus the closing of live postings
# ---------------------------------------------------------------------------
#
# Transcribed from 0088 with ONE addition — a migration does not import from
# another one — and the SIGNATURE IS NOT TOUCHED. `CREATE OR REPLACE` cannot
# change the output columns of a `RETURNS TABLE`, so counting the closed postings
# in the result would mean a `DROP` plus a `CREATE`: a window with no function, a
# lost ACL, and every caller of the four columns rewritten. What the closing
# leaves behind instead is the row itself, which the test reads.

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

#: The 0088 body, for the `downgrade`. A transcription, and it cannot be anything
#: else: a migration does not import from another one.
_DELETE_ACCOUNT_0088 = """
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

    SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) = 1;

    SELECT coalesce(array_agg(DISTINCT spot_id), '{}') INTO v_spots
    FROM public.spot_ratings WHERE user_id = p_user_id;

    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    SELECT coalesce(array_agg(ts.stripe_subscription_id::text), '{}') INTO v_subs
    FROM public.tenant_settings ts
    WHERE ts.tenant_id = ANY(v_orgs)
      AND ts.stripe_subscription_id IS NOT NULL;

    SELECT coalesce(array_agg(d.storage_key::text), '{}') INTO v_claves
    FROM public.documents d
    WHERE d.tenant_id = ANY(v_orgs);

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    DELETE FROM public.organization WHERE id = ANY(v_orgs);
    DELETE FROM public."user" WHERE id = p_user_id;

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


def _grants(signature: str) -> tuple[str, str]:
    """`EXECUTE` out of `PUBLIC` and into the role that needs it.

    PostgreSQL grants `EXECUTE` to `PUBLIC` by default, and a definer open to
    `PUBLIC` is the hole 0052 exists not to open — measured on
    `app_tenant_by_domain`, whose `proacl` was `NULL` while ADR-006 cited it as
    the model of «`EXECUTE` revoked from `PUBLIC`».
    """
    return (
        f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC",
        f"GRANT EXECUTE ON FUNCTION {signature} TO aerset_app",
    )


def upgrade() -> None:
    # ----------------------------------------------------------- job_postings --
    op.create_table(
        "job_postings",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # SET NULL and not RESTRICT: owner decision 5. The row survives as
        # history with no author — this house's pattern for community data — and
        # nobody's right to delete their account is blocked by having published.
        # The closing of what is still live happens in `app_delete_account`.
        sa.Column(
            "created_by", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        # Trace only, NO foreign key, and the absence is the decision: with
        # `CASCADE`, deleting a shoot would delete postings that already received
        # applications; with `RESTRICT`, a year-old posting would stop somebody
        # tidying up their studio. The posting is a COPY and its life is its own.
        sa.Column("source_shoot_id", UUID(as_uuid=True)),
        sa.Column("flight_date", sa.Date(), nullable=False),
        # The WORKLOAD as a summary («trabajo de X horas»), owner decision 2. The
        # exact window is not here and cannot leak from here: it travels only in
        # the reveal, to whoever is chosen.
        sa.Column("work_hours", sa.Integer()),
        sa.Column("at_night", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("operation_type", sa.String(10)),
        sa.Column("max_height_m", sa.Integer()),
        # The zone, and the only geography this table holds: no lat, no lon, no
        # place name. Owner decision 1.
        sa.Column("region", sa.String(100), nullable=False),
        sa.Column("environment", sa.String(30)),
        # What the OFFERER asks for — not what the engine ruled. The verdict of
        # `permit_requests` never comes out through this door (rule #223).
        sa.Column(
            "required_slots",
            ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("operated_by", sa.String(16), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("expires_on", sa.Date()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            f"status IN ({_quoted(_POSTING_STATUS)})", name="ck_job_postings_status"
        ),
        sa.CheckConstraint(
            f"operated_by IN ({_quoted(_OPERATED_BY)})", name="ck_job_postings_operated_by"
        ),
        sa.CheckConstraint(f"region IN ({_quoted(_REGIONS)})", name="ck_job_postings_region"),
        sa.CheckConstraint(
            f"operation_type IS NULL OR operation_type IN ({_quoted(_OPERATION_TYPES)})",
            name="ck_job_postings_operation_type",
        ),
        sa.CheckConstraint(
            f"environment IS NULL OR environment IN ({_quoted(_ENVIRONMENTS)})",
            name="ck_job_postings_environment",
        ),
        sa.CheckConstraint(
            f"required_slots <@ ARRAY[{_quoted(_REQUESTABLE_SLOTS)}]::text[]",
            name="ck_job_postings_required_slots",
        ),
        sa.CheckConstraint(
            "work_hours IS NULL OR work_hours > 0", name="ck_job_postings_work_hours"
        ),
        # The destination of `job_applications`' composite foreign key.
        sa.UniqueConstraint("id", "tenant_id", name="uq_job_postings_id_tenant"),
    )

    # ------------------------------------------------------- job_applications --
    op.create_table(
        "job_applications",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("posting_id", UUID(as_uuid=True), nullable=False),
        # NOT the tenant of whoever writes the row: the tenant of the POSTING.
        # See the header, which is the most important paragraph of this file.
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column(
            "created_by",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("message", sa.Text()),
        # The frozen projection (dossier §2.5). `jsonb` because it is frozen
        # detail nobody sorts or filters by, like `spots.classification` and
        # `usage_events.unit_prices`.
        sa.Column("profile", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        # The consent sentence as it was SERVED, byte for byte, the way
        # `waitlist_signup` keeps its own: what has to be provable is what that
        # person said yes to that day, not what the constant says today.
        sa.Column("consent_text", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # COMPOSITE, like `shoot_crew` and like what 0061 did to `agent_messages`:
        # a plain foreign key against `job_postings.id` leaves perfectly writable
        # an application that claims to belong to A's posting while declaring B's
        # tenant, and referential actions do NOT go through RLS (measured in 0039).
        #
        # `CASCADE` and not the dossier's `NO ACTION`, and the reason was measured
        # rather than preferred: `job_applications` has no foreign key of its own
        # to `organization`, so when `app_delete_account` deletes the
        # organisation, `job_postings` cascades away and a `NO ACTION` here would
        # raise a foreign-key violation IN THE MIDDLE OF THE ACCOUNT DELETION —
        # exactly the failure 0065 avoided by choosing `NO ACTION` over `RESTRICT`
        # in the opposite situation, where both sides did cascade. Nothing else
        # reaches this cascade: there is no `DELETE` policy on `job_postings` and
        # the application role has no `DELETE` privilege on it.
        sa.ForeignKeyConstraint(
            ("posting_id", "tenant_id"),
            ("job_postings.id", "job_postings.tenant_id"),
            name="fk_job_applications_posting",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("posting_id", "created_by", name="uq_job_applications_one_per_person"),
        # The destination of the events' composite foreign key, for the same
        # reason the postings carry one: an event that claims to belong to A's
        # application while declaring B's tenant must not be writable, and a
        # referential action does not go through RLS.
        sa.UniqueConstraint("id", "tenant_id", name="uq_job_applications_id_tenant"),
    )

    # ------------------------------------------------- job_application_events --
    op.create_table(
        "job_application_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("application_id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        # Nullable, because `ON DELETE SET NULL` and `NOT NULL` cannot both be
        # true — the dossier wrote both. The event survives its actor: what
        # happened happened, and who did it is the column the deletion empties.
        sa.Column("actor", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        # What is revealed on accepting: the pin, the place, the access notes,
        # the exact window and both sides' contact details. Empty in the other
        # three kinds.
        sa.Column("revealed", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        # When retention emptied it (owner decision 4). It is what tells «it was
        # emptied at ninety days» from «there was nothing to reveal»: without it
        # both are the same empty object.
        sa.Column("revealed_purged_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ("application_id", "tenant_id"),
            ("job_applications.id", "job_applications.tenant_id"),
            name="fk_job_application_events_application",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            f"kind IN ({_quoted(_EVENT_KINDS)})", name="ck_job_application_events_kind"
        ),
        sa.CheckConstraint(
            "kind = 'accepted' OR revealed = '{}'::jsonb",
            name="ck_job_application_events_only_accepted_reveals",
        ),
        # One fact per kind and per application. It is what makes a double
        # acceptance impossible ATOMICALLY rather than by a check the route has to
        # remember, and it is what the definer's `ON CONFLICT` hangs off.
        sa.UniqueConstraint(
            "application_id", "kind", name="ux_job_application_events_one_per_kind"
        ),
    )

    # ---------------------------------------------------- job_candidate_prefs --
    #
    # The THIRD class of data: the frontier is the AUTHOR and there is no
    # `tenant_id`, and that absence is load-bearing exactly as it is in
    # `user_survey` (#177). What is stored here is a PERSON's decision about what
    # of themselves travels with an application; whoever belongs to two studios
    # has one answer, not one per studio.
    #
    # **Opt-in, born switched off, in both flags.** Forgetting leaves somebody
    # OUT, which is the only acceptable direction. And the consent that matters is
    # still the SENDING with the content in front (dossier §2.5); this row only
    # says what that content may contain.
    op.create_table(
        "job_candidate_prefs",
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "share_credentials", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "share_declared_hours", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("declared_hours", sa.String(16)),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            f"declared_hours IS NULL OR declared_hours IN ({_quoted(_DECLARED_HOURS)})",
            name="ck_job_candidate_prefs_declared_hours",
        ),
        # You cannot share what you have not declared. Fails closed, and it is
        # what keeps «horas declaradas» from ever meaning «cero horas».
        sa.CheckConstraint(
            "NOT share_declared_hours OR declared_hours IS NOT NULL",
            name="ck_job_candidate_prefs_shares_what_exists",
        ),
    )

    # ------------------------------------------------------------- the indexes --
    #
    # 0083 measured that the predicate RLS adds takes the `Index Cond` and the
    # application's own `WHERE` falls to `Filter`. **Here it comes out the other
    # way round, and that is worth knowing before touching any of these.**
    #
    # Measured 2026-08-20 against the local database with a `NOSUPERUSER
    # NOBYPASSRLS` role, 61 studios, 20.000 postings, 15.000 applications and
    # 8.000 events, all inside a transaction that rolled back:
    #
    # | query | plan | time |
    # |---|---|---|
    # | the board, by region and date | `ix_job_postings_published`, `Index Cond` on the region | 0,44 ms |
    # | the studio's own postings | `ix_job_postings_tenant` | 0,36 ms |
    # | «mis candidaturas», by author | `ix_job_applications_author` | 0,27 ms |
    # | the applications of a studio | `ix_job_applications_tenant` | 0,19 ms |
    # | the events of a page of twenty | `ix_job_application_events_application` | 0,09 ms |
    #
    # In all five the RLS predicate lands in `Filter` and the application's own
    # `WHERE` keeps the `Index Cond` — the opposite of 0083 — and the reason is
    # the `OR`: a disjunction over two different columns is not sargable, so the
    # planner cannot drive an index with it. **That is exactly why BOTH indexes
    # on `job_applications` are needed**: the policy cannot drive either plan, so
    # each of the two queries has to bring its own.
    op.execute(
        "CREATE INDEX ix_job_postings_published ON job_postings (region, flight_date) "
        "WHERE status = 'published'"
    )
    op.execute("CREATE INDEX ix_job_postings_tenant ON job_postings (tenant_id, created_at DESC)")
    # Not decoration: it is the index `app_delete_account` uses to find the live
    # postings it has to close, and that runs inside somebody's account deletion.
    op.execute("CREATE INDEX ix_job_postings_author ON job_postings (created_by)")
    # BOTH, because the two branches of the policy's `OR` are two different plans.
    op.execute(
        "CREATE INDEX ix_job_applications_tenant ON job_applications (tenant_id, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_job_applications_author ON job_applications (created_by, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_job_application_events_application "
        "ON job_application_events (application_id, created_at)"
    )

    # ------------------------------------------------------------ the frontier --
    for table in (
        "job_postings",
        "job_applications",
        "job_application_events",
        "job_candidate_prefs",
    ):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    # READ. What is published is seen by anybody WITH A SESSION; what is not, only
    # by its studio. The second half is the TENANT's and not the author's on
    # purpose: a draft is the studio's work, not the property of whoever started
    # it.
    #
    # `app_current_user() IS NOT NULL` is what makes the board require a session,
    # and it lives in the DATABASE and not in a route — different from
    # `spots_lectura`, which serves the public map with no context at all. The
    # price is written down: a route of this board that forgets `set_user_context`
    # sees ZERO postings with no error, which is what its test exercises with and
    # without the context.
    op.execute(
        """
        CREATE POLICY job_postings_read ON job_postings FOR SELECT USING (
            (status = 'published' AND app_current_user() IS NOT NULL)
            OR tenant_id = app_current_tenant()
        )
        """
    )
    op.execute(
        """
        CREATE POLICY job_postings_insert ON job_postings FOR INSERT WITH CHECK (
            tenant_id = app_current_tenant() AND created_by = app_current_user()
        )
        """
    )
    op.execute(
        """
        CREATE POLICY job_postings_update ON job_postings FOR UPDATE
            USING (tenant_id = app_current_tenant())
            WITH CHECK (tenant_id = app_current_tenant())
        """
    )
    # No DELETE policy, and the REVOKE is what makes that true rather than
    # decorative: 0026's `ALTER DEFAULT PRIVILEGES` hands the four commands to
    # every new table, so enumerating what is wanted does not take away what is
    # already granted (measured in 0029, and paid for in 0081).
    op.execute("REVOKE DELETE ON job_postings FROM aerset_app")

    # The `OR`, which is the heart of the matter. See the header.
    op.execute(
        """
        CREATE POLICY job_applications_read ON job_applications FOR SELECT USING (
            created_by = app_current_user()
            OR tenant_id = app_current_tenant()
        )
        """
    )
    # Only the candidate, and only against a PUBLISHED posting. The `EXISTS`
    # depends on whoever inserts being able to READ the posting — the policy above
    # allows it because it is published and there is a session — which is exactly
    # the shape of `agent_messages_alta`. The day `job_postings_read` narrows,
    # this `INSERT` starts failing LOUDLY (`new row violates row-level security
    # policy`), which is the good side: 0085 measured that a `WITH CHECK` that
    # does not match is an ERROR while a capped `SELECT` is silence.
    op.execute(
        """
        CREATE POLICY job_applications_insert ON job_applications FOR INSERT WITH CHECK (
            created_by = app_current_user()
            AND EXISTS (
                SELECT 1 FROM job_postings p
                 WHERE p.id = job_applications.posting_id
                   AND p.tenant_id = job_applications.tenant_id
                   AND p.status = 'published'
            )
        )
        """
    )
    # The row is IMMUTABLE. Everything that happens afterwards is an event.
    op.execute("REVOKE UPDATE, DELETE ON job_applications FROM aerset_app")

    op.execute(
        """
        CREATE POLICY job_application_events_read ON job_application_events FOR SELECT USING (
            tenant_id = app_current_tenant()
            OR EXISTS (
                SELECT 1 FROM job_applications a
                 WHERE a.id = job_application_events.application_id
                   AND a.tenant_id = job_application_events.tenant_id
                   AND a.created_by = app_current_user()
            )
        )
        """
    )
    # WRITE: the `kind` travels PAIRED with the frontier, in the same expression.
    # It is what replaces the per-column privileges that do not exist — with a
    # `status` column and an `OR`ed policy, the offerer could withdraw somebody
    # else's application and the candidate could mark themselves accepted.
    #
    # `accepted` is NOT here: only `app_job_application_accept` writes it, because
    # accepting is the one act that crosses the frontier. And the guard cannot be
    # «there is no acceptance yet» either: a policy on this table may not name
    # this table (that is recursion), which is why the uniqueness lives in an
    # index and the atomicity in the definer.
    op.execute(
        """
        CREATE POLICY job_application_events_insert ON job_application_events
        FOR INSERT WITH CHECK (
            actor = app_current_user()
            AND (
                (kind IN ('seen', 'rejected') AND tenant_id = app_current_tenant())
                OR (kind = 'withdrawn' AND EXISTS (
                      SELECT 1 FROM job_applications a
                       WHERE a.id = job_application_events.application_id
                         AND a.tenant_id = job_application_events.tenant_id
                         AND a.created_by = app_current_user()))
            )
        )
        """
    )
    op.execute("REVOKE UPDATE, DELETE ON job_application_events FROM aerset_app")

    # The preferences: four commands, one frontier, and no platform path — see
    # the note above the table. Deleting is not an operation here: switching them
    # off is setting the flags to false, and the row goes with the account by
    # cascade.
    for cmd, clause in (
        ("SELECT", "USING (user_id = app_current_user())"),
        ("INSERT", "WITH CHECK (user_id = app_current_user())"),
        (
            "UPDATE",
            "USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())",
        ),
    ):
        op.execute(
            f"CREATE POLICY job_candidate_prefs_{cmd.lower()} ON job_candidate_prefs "
            f"FOR {cmd} {clause}"
        )
    op.execute("REVOKE DELETE ON job_candidate_prefs FROM aerset_app")

    # ------------------------------------- the owner's door, for the worker --
    for table in ("job_postings", "job_applications", "job_application_events"):
        for cmd in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            op.execute(_platform_policy(table, cmd))

    # ------------------------------------------------------------- functions --
    op.execute(_ACCEPT)
    for statement in _grants("app_job_application_accept(uuid, jsonb)"):
        op.execute(statement)

    for signature, body in _PLATFORM_READERS.items():
        op.execute(body)
        # The platform path is the OWNER's. `EXECUTE` out of `PUBLIC` and NOT
        # into `aerset_app`: a reader that crosses tenants granted to the
        # application role would be the exemption 0052 exists to refuse.
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    op.execute(_PURGE)
    op.execute(f"REVOKE ALL ON FUNCTION {_PURGE_SIGNATURE} FROM PUBLIC")

    op.execute(_DELETE_ACCOUNT_0093)


def downgrade() -> None:
    op.execute(_DELETE_ACCOUNT_0088)
    op.execute(f"DROP FUNCTION IF EXISTS {_PURGE_SIGNATURE}")
    for signature in _PLATFORM_READERS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.execute(_ACCEPT_DROP)
    # The tables carry their policies, their indexes and the foreign keys that
    # point at them, so dropping in dependency order is enough.
    op.drop_table("job_candidate_prefs")
    op.drop_table("job_application_events")
    op.drop_table("job_applications")
    op.drop_table("job_postings")
