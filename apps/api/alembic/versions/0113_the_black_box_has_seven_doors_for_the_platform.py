# SPDX-License-Identifier: AGPL-3.0-or-later
"""The black box has seven doors for the platform, and each returns numbers.

Revision ID: 0113
Revises: 0112

Wave 63d (issue #250) wrote the readers of the backoffice's «Caja negra» screens
against seven `SECURITY DEFINER` functions it could only apply by hand to the
local database, because one wave has one migration writer. This is that body,
made a revision by the consolidation.

**The frontier is a property of the DOOR, not of the query behind it.** Every
function here returns COUNTS, BYTES and DATES: none returns `blob`,
`pilot_blob`, a photo's key, an import's `original_filename` or `object_key`, a
proposal's `polyline` or a serial number. What cannot be selected is what the
door never returns, and `apps/backoffice-api/tests/test_black_box_frontier.py`
keeps the panel's SQL from naming any of it.

**Two kinds of door, because the two halves of the black box are not the same.**
`flight_photos`, `flight_import_jobs`, `history_export_jobs`, `flights` and
`flight_shares` already carry a platform policy (0052's switch), so their doors
turn `app.platform` on. `flight_telemetry`, `flight_events`, `flight_context` and
`occurrences` have NO platform path — 0105 says the absence is a decision and
#250 repeats that it does not open it — so their doors LOOP over the tenants
with `app.tenant_id` set, through the policy those tables already have, and add
up bytes. A number of bytes is not a row. The loop also filters
`WHERE tenant_id = t.id` explicitly: a superuser ignores RLS in silence, and
without the filter the local owner counted the whole table once per tenant.

**Granted to nobody.** The backoffice connects as the owner
(`settings.admin_database_url`), like the worker does for 0110's queue. The
probe below reads the privilege back for `aerset_app`, because PostgreSQL's
default hands EXECUTE to PUBLIC and a definer that turns `app.platform` on with
that default is the black box served to the application role (0063/0095/0098).
"""

import re

import sqlalchemy as sa
from alembic import op

revision = "0113"
down_revision = "0112"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"

_SIGNATURES = (
    "app_platform_black_box_telemetry()",
    "app_platform_black_box_objects()",
    "app_platform_black_box_growth(integer)",
    "app_platform_flight_imports(timestamptz)",
    "app_platform_flight_import_failures(timestamptz)",
    "app_platform_flight_import_fleet(timestamptz)",
    "app_platform_flight_readings()",
)

_BODY = r"""
CREATE FUNCTION app_platform_black_box_telemetry()
RETURNS TABLE (
    tenant_id text,
    flights bigint,
    telemetry_bytes bigint,
    pilot_bytes bigint,
    pilot_flights bigint,
    points bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev_tenant text := current_setting('app.tenant_id', true);
    t record;
BEGIN
    FOR t IN SELECT o.id FROM public.organization o LOOP
        PERFORM set_config('app.tenant_id', t.id, true);
        RETURN QUERY
            SELECT t.id,
                   count(*)::bigint,
                   coalesce(sum(octet_length(x.blob)), 0)::bigint,
                   coalesce(sum(octet_length(x.pilot_blob)), 0)::bigint,
                   count(*) FILTER (WHERE x.pilot_blob IS NOT NULL)::bigint,
                   coalesce(sum(x.point_count), 0)::bigint
            FROM public.flight_telemetry x
            -- The predicate is BELT, the policy is braces. `flight_telemetry`
            -- is `FORCE`, so in stg and pro the policy is what filters; the
            -- local owner is a superuser and ignores RLS entirely, and without
            -- this line every tenant of a development database gets handed the
            -- whole table's bytes — a panel that reads 10 MB where there are 2 KB
            -- and nothing anywhere saying so.
            WHERE x.tenant_id = t.id
            HAVING count(*) > 0;
    END LOOP;
    PERFORM set_config('app.tenant_id', coalesce(prev_tenant, ''), true);
END
$$;

-- ---------------------------------------------------------------------------
-- 2 · What lives in the bucket, through the PLATFORM switch.
--
-- `archive_expiring_today` is the figure that decides whether a link somebody
-- was promised a week of is about to stop working; `parked_bytes` is the
-- telemetry of an import nobody confirmed, which 0105 calls the cost of the
-- design and the sweep is meant to bound.
-- ---------------------------------------------------------------------------
CREATE FUNCTION app_platform_black_box_objects()
RETURNS TABLE (
    tenant_id text,
    photo_count bigint,
    photo_bytes bigint,
    archive_count bigint,
    archive_bytes bigint,
    archive_oldest timestamptz,
    archive_expiring_today bigint,
    parked_jobs bigint,
    parked_bytes bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        WITH photos AS (
            SELECT p.tenant_id,
                   count(*)::bigint AS n,
                   coalesce(sum(p.size_bytes), 0)::bigint AS bytes
            FROM public.flight_photos p
            WHERE p.storage_key IS NOT NULL
            GROUP BY p.tenant_id
        ),
        archives AS (
            SELECT h.tenant_id,
                   count(*)::bigint AS n,
                   coalesce(sum(h.size_bytes), 0)::bigint AS bytes,
                   min(h.created_at) AS oldest,
                   count(*) FILTER (
                       WHERE h.expires_at < (now() + interval '24 hours')
                   )::bigint AS expiring
            FROM public.history_export_jobs h
            WHERE h.status = 'done'
              AND h.object_key IS NOT NULL
              AND h.expires_at > now()
            GROUP BY h.tenant_id
        ),
        parked AS (
            SELECT j.tenant_id,
                   count(*)::bigint AS n,
                   coalesce(
                       sum(octet_length(j.telemetry))
                       + sum(coalesce(octet_length(j.pilot_telemetry), 0)),
                       0
                   )::bigint AS bytes
            FROM public.flight_import_jobs j
            WHERE j.status = 'done'
              AND j.telemetry IS NOT NULL
            GROUP BY j.tenant_id
        ),
        every_tenant AS (
            SELECT k.tenant_id FROM photos k
            UNION SELECT k.tenant_id FROM archives k
            UNION SELECT k.tenant_id FROM parked k
        )
        SELECT e.tenant_id,
               coalesce(p.n, 0), coalesce(p.bytes, 0),
               coalesce(a.n, 0), coalesce(a.bytes, 0), a.oldest, coalesce(a.expiring, 0),
               coalesce(k.n, 0), coalesce(k.bytes, 0)
        FROM every_tenant e
        LEFT JOIN photos p ON p.tenant_id = e.tenant_id
        LEFT JOIN archives a ON a.tenant_id = e.tenant_id
        LEFT JOIN parked k ON k.tenant_id = e.tenant_id;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$;

-- ---------------------------------------------------------------------------
-- 3 · Growth by week, for the whole platform.
--
-- Not per tenant on purpose: this is the series that decides retention (#247's
-- deferred decision 4), and that decision is about the bill, which has one
-- payer. Per-tenant bytes are question 1 and already have their own door.
-- ---------------------------------------------------------------------------
CREATE FUNCTION app_platform_black_box_growth(p_weeks integer)
RETURNS TABLE (
    week date,
    telemetry_flights bigint,
    telemetry_bytes bigint,
    pilot_bytes bigint,
    photo_count bigint,
    photo_bytes bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    prev_tenant text := current_setting('app.tenant_id', true);
    since timestamptz := date_trunc('week', now()) - make_interval(weeks => p_weeks - 1);
    t record;
BEGIN
    CREATE TEMP TABLE IF NOT EXISTS black_box_growth_scratch (
        week date, flights bigint, bytes bigint, pilot bigint
    ) ON COMMIT DROP;
    DELETE FROM black_box_growth_scratch;

    FOR t IN SELECT o.id FROM public.organization o LOOP
        PERFORM set_config('app.tenant_id', t.id, true);
        INSERT INTO black_box_growth_scratch
            SELECT date_trunc('week', x.created_at)::date,
                   count(*)::bigint,
                   coalesce(sum(octet_length(x.blob)), 0)::bigint,
                   coalesce(sum(octet_length(x.pilot_blob)), 0)::bigint
            FROM public.flight_telemetry x
            WHERE x.tenant_id = t.id AND x.created_at >= since
            GROUP BY 1;
    END LOOP;
    PERFORM set_config('app.tenant_id', coalesce(prev_tenant, ''), true);

    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        WITH weeks AS (
            SELECT generate_series(since, date_trunc('week', now()), interval '1 week')::date AS week
        ),
        telemetry AS (
            SELECT s.week,
                   sum(s.flights)::bigint AS flights,
                   sum(s.bytes)::bigint AS bytes,
                   sum(s.pilot)::bigint AS pilot
            FROM black_box_growth_scratch s
            GROUP BY s.week
        ),
        photos AS (
            SELECT date_trunc('week', p.created_at)::date AS week,
                   count(*)::bigint AS n,
                   coalesce(sum(p.size_bytes), 0)::bigint AS bytes
            FROM public.flight_photos p
            WHERE p.storage_key IS NOT NULL AND p.created_at >= since
            GROUP BY 1
        )
        SELECT w.week,
               coalesce(t2.flights, 0), coalesce(t2.bytes, 0), coalesce(t2.pilot, 0),
               coalesce(f.n, 0), coalesce(f.bytes, 0)
        FROM weeks w
        LEFT JOIN telemetry t2 ON t2.week = w.week
        LEFT JOIN photos f ON f.week = w.week
        ORDER BY w.week;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$;

-- ---------------------------------------------------------------------------
-- 4 · Imports by day and state, with how long they took.
--
-- `p50` and `p95` are measured from `created_at` to `finished_at`, i.e. the
-- WAIT a person sees, not the parse: a job that sat sixty seconds in the queue
-- and parsed in two took sixty-two, and the sixty are ours.
-- ---------------------------------------------------------------------------
CREATE FUNCTION app_platform_flight_imports(p_since timestamptz)
RETURNS TABLE (
    tenant_id text,
    day date,
    status text,
    n bigint,
    p50_seconds numeric,
    p95_seconds numeric,
    oldest timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT j.tenant_id,
               j.created_at::date,
               j.status::text,
               count(*)::bigint,
               percentile_cont(0.5) WITHIN GROUP (
                   ORDER BY extract(epoch FROM (j.finished_at - j.created_at))
               )::numeric(12, 2),
               percentile_cont(0.95) WITHIN GROUP (
                   ORDER BY extract(epoch FROM (j.finished_at - j.created_at))
               )::numeric(12, 2),
               min(j.created_at)
        FROM public.flight_import_jobs j
        WHERE j.created_at >= p_since
        GROUP BY j.tenant_id, j.created_at::date, j.status;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$;

-- ---------------------------------------------------------------------------
-- 5 · Why they failed. The CODE, never the message and never the file.
-- ---------------------------------------------------------------------------
CREATE FUNCTION app_platform_flight_import_failures(p_since timestamptz)
RETURNS TABLE (tenant_id text, error_code text, n bigint, last_seen timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT j.tenant_id, j.error_code::text, count(*)::bigint, max(j.created_at)
        FROM public.flight_import_jobs j
        WHERE j.created_at >= p_since AND j.error_code IS NOT NULL
        GROUP BY j.tenant_id, j.error_code;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$;

-- ---------------------------------------------------------------------------
-- 6 · What hardware turns up. `aircraft_name` and NOTHING else out of the
-- proposal: that object also holds `aircraft_sn`, `rc_sn`, `camera_sn`,
-- `battery_sn` and the flight's `polyline`.
-- ---------------------------------------------------------------------------
CREATE FUNCTION app_platform_flight_import_fleet(p_since timestamptz)
RETURNS TABLE (aircraft text, n bigint, with_pilot bigint, with_photos bigint)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT coalesce(j.proposal ->> 'aircraft_name', '')::text,
               count(*)::bigint,
               count(*) FILTER (WHERE j.pilot_telemetry IS NOT NULL)::bigint,
               count(*) FILTER (
                   WHERE jsonb_array_length(coalesce(j.photos, '[]'::jsonb)) > 0
               )::bigint
        FROM public.flight_import_jobs j
        WHERE j.created_at >= p_since AND j.proposal IS NOT NULL
        GROUP BY 1;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$;

-- ---------------------------------------------------------------------------
-- 7 · The readings that matter. Half through the switch, half through the
-- tenant policy, for the reason at the top of this file.
-- ---------------------------------------------------------------------------
CREATE FUNCTION app_platform_flight_readings()
RETURNS TABLE (
    tenant_id text,
    flights bigint,
    flights_with_telemetry bigint,
    flights_imported bigint,
    contexts bigint,
    contexts_current bigint,
    occurrences_linked bigint,
    occurrences_total bigint,
    shares_live bigint,
    shares_revoked bigint,
    exports_done bigint,
    exports_failed bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    prev_tenant text := current_setting('app.tenant_id', true);
    t record;
BEGIN
    CREATE TEMP TABLE IF NOT EXISTS black_box_readings_scratch (
        tenant_id text, telemetry bigint, contexts bigint,
        contexts_current bigint, linked bigint, occurrences bigint
    ) ON COMMIT DROP;
    DELETE FROM black_box_readings_scratch;

    FOR t IN SELECT o.id FROM public.organization o LOOP
        PERFORM set_config('app.tenant_id', t.id, true);
        INSERT INTO black_box_readings_scratch
            SELECT t.id,
                   (SELECT count(*) FROM public.flight_telemetry x
                     WHERE x.tenant_id = t.id),
                   (SELECT count(*) FROM public.flight_context c
                     WHERE c.tenant_id = t.id),
                   (SELECT count(*) FROM public.flight_context c
                     WHERE c.tenant_id = t.id AND c.version = 1),
                   (SELECT count(*) FROM public.occurrences o2
                     WHERE o2.tenant_id = t.id AND o2.flight_id IS NOT NULL),
                   (SELECT count(*) FROM public.occurrences o2
                     WHERE o2.tenant_id = t.id);
    END LOOP;
    PERFORM set_config('app.tenant_id', coalesce(prev_tenant, ''), true);

    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        WITH flights AS (
            SELECT f.tenant_id, count(*)::bigint AS n FROM public.flights f GROUP BY f.tenant_id
        ),
        imported AS (
            SELECT j.tenant_id, count(DISTINCT j.flight_id)::bigint AS n
            FROM public.flight_import_jobs j
            WHERE j.flight_id IS NOT NULL AND j.status = 'confirmed'
            GROUP BY j.tenant_id
        ),
        shares AS (
            SELECT s.tenant_id,
                   count(*) FILTER (
                       WHERE s.revoked_at IS NULL
                         AND (s.expires_at IS NULL OR s.expires_at > now())
                   )::bigint AS live,
                   count(*) FILTER (WHERE s.revoked_at IS NOT NULL)::bigint AS revoked
            FROM public.flight_shares s
            GROUP BY s.tenant_id
        ),
        exports AS (
            SELECT h.tenant_id,
                   count(*) FILTER (WHERE h.status = 'done')::bigint AS done,
                   count(*) FILTER (WHERE h.status = 'failed')::bigint AS failed
            FROM public.history_export_jobs h
            GROUP BY h.tenant_id
        ),
        every_tenant AS (
            SELECT k.tenant_id FROM flights k
            UNION SELECT k.tenant_id FROM black_box_readings_scratch k
            UNION SELECT k.tenant_id FROM shares k
            UNION SELECT k.tenant_id FROM exports k
        )
        SELECT e.tenant_id,
               coalesce(f.n, 0),
               coalesce(r.telemetry, 0),
               coalesce(i.n, 0),
               coalesce(r.contexts, 0),
               coalesce(r.contexts_current, 0),
               coalesce(r.linked, 0),
               coalesce(r.occurrences, 0),
               coalesce(s.live, 0),
               coalesce(s.revoked, 0),
               coalesce(x.done, 0),
               coalesce(x.failed, 0)
        FROM every_tenant e
        LEFT JOIN flights f ON f.tenant_id = e.tenant_id
        LEFT JOIN black_box_readings_scratch r ON r.tenant_id = e.tenant_id
        LEFT JOIN imported i ON i.tenant_id = e.tenant_id
        LEFT JOIN shares s ON s.tenant_id = e.tenant_id
        LEFT JOIN exports x ON x.tenant_id = e.tenant_id;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$;

"""


def upgrade() -> None:
    conn = op.get_bind()
    # asyncpg prepares every statement, so the seven bodies go one at a time.
    for statement in re.split(r"(?m)^(?=CREATE FUNCTION )", _BODY):
        if statement.strip():
            op.execute(statement)
    for signature in _SIGNATURES:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    # The probe reads the outcome back, not the intent: can the application
    # role execute any of the seven? It must not.
    for signature in _SIGNATURES:
        can = conn.execute(
            sa.text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
            {"r": _APP_ROLE, "f": signature},
        ).scalar()
        if can:
            raise RuntimeError(
                f"{_APP_ROLE} can EXECUTE {signature} after the REVOKE: the black box "
                "would be served to the application role. Refusing to finish."
            )
    print(
        f"0113 · seven platform doors of the black box, EXECUTE revoked from PUBLIC and unreachable for {_APP_ROLE}."
    )


def downgrade() -> None:
    for signature in reversed(_SIGNATURES):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
