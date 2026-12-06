# SPDX-License-Identifier: AGPL-3.0-or-later
"""The panel counts the shoot sessions and the models that answered: three platform doors, all numbers.

Revision ID: 0152
Revises: 0151

«Rodando» (#341) records the day of a shoot as a session (`shoot_sessions`) with an
append-only log (`shoot_session_events`). Both are the STUDIO's data — `tenant_id` +
`ENABLE` + `FORCE` + `tenant_isolation` (0150) — so the back office, which connects
as the owner, reads **zero rows with no error** from either: the 0052 trap, the one
this repository has written down five times. The owner asked to SEE how the
experiment is used («uso de Rodando»), and these two functions are the door.

## What crosses the door, and what never does

Numbers, dates and two identifiers the panel already lists on its own screens (the
studio's id and the id of the person who started the session — `/tenants` and
`/usuarios` show both). Never the shoot's title, its location, a NOTAM's id or a
checklist line: an alert's key is cut at its first `:` (`notam.active:<id>` →
`notam.active`, `data.stale:<source>` → `data.stale`), so what comes out is the
TYPE of alert and its severity, counted — the question the owner asked — and not
which NOTAM or which line a crew was looking at.

## No platform policy on these tables, so the doors LOOP

0150 gave the two tables no `app.platform` path, and this migration does not open
one. Like `app_platform_black_box_telemetry()` (0113), each function walks the
studios with `app.tenant_id` set, through the policy the tables already have, and
adds up. The `WHERE x.tenant_id = t.id` is BELT: the local owner is a superuser and
ignores RLS, and without it every studio of a development database is handed the
whole table. The previous `app.tenant_id` is restored on the way out.

## The third door: which MODEL answered, counted (the assistant's two providers)

Since #272 the studio assistant answers with Gemini and falls over to an OpenAI
reserve (`entitlements.RESERVE_MODELS`) when Gemini is down. `usage_events.model`
records the model that ACTUALLY answered, but the analytical ledger
(`app_platform_usage_detail`, 0074/0097) groups by tenant and kind only, so the
panel could see that the assistant cost money and never which provider it paid.
`app_platform_usage_by_model()` is the same aggregation with `model` instead of
`tenant_id` — kind, model, calls, how many studios, the priced subset — through
the `app.platform` switch `usage_events` already has (0052), turned on and
restored. No tenant id crosses it: the per-studio split is 0074's door.

## Granted to nobody

PostgreSQL hands `EXECUTE` to `PUBLIC` by default, and a definer that walks every
studio with that default is the session log served to the application role
(0063/0095/0098/0113). Revoked, and READ BACK for `aerset_app` and, when it
exists, `aerset_agent`.

## Numbered AFTER the voice (0151), on purpose

Three branches of #341 are in flight at once; the voice wave (`feat/live-voice`)
holds 0151. This one revises it, so whichever merges first, the chain stays one
line (`test_migrations_single_head.py`). Nothing here depends on 0151's contents.
"""

import re

import sqlalchemy as sa
from alembic import op

revision = "0152"
down_revision = "0151"
branch_labels = None
depends_on = None

_GUARDED_ROLES = ("aerset_app", "aerset_agent")

_SIGNATURES = (
    "app_platform_shoot_sessions(timestamptz)",
    "app_platform_shoot_session_alerts(timestamptz)",
    "app_platform_usage_by_model(timestamptz, timestamptz)",
)

_BODY = r"""
CREATE FUNCTION app_platform_shoot_sessions(p_since timestamptz)
RETURNS TABLE (
    tenant_id text,
    started_at timestamptz,
    ended_at timestamptz,
    started_by text,
    alerts bigint,
    checklist_marks bigint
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
            SELECT s.tenant_id,
                   s.started_at,
                   s.ended_at,
                   s.started_by,
                   (SELECT count(*) FROM public.shoot_session_events e
                     WHERE e.tenant_id = t.id AND e.session_id = s.id
                       AND e.kind = 'alert')::bigint,
                   (SELECT count(*) FROM public.shoot_session_events e
                     WHERE e.tenant_id = t.id AND e.session_id = s.id
                       AND e.kind = 'checklist')::bigint
            FROM public.shoot_sessions s
            -- The predicate is BELT, the policy is braces (see the header).
            WHERE s.tenant_id = t.id
              -- An OPEN session is always returned, however old: «who is shooting
              -- right now» must not depend on the window the screen asked for.
              AND (s.started_at >= p_since OR s.ended_at IS NULL);
    END LOOP;
    PERFORM set_config('app.tenant_id', coalesce(prev_tenant, ''), true);
END
$$;

CREATE FUNCTION app_platform_shoot_session_alerts(p_since timestamptz)
RETURNS TABLE (
    tenant_id text,
    alert_type text,
    severity text,
    events bigint,
    sessions bigint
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
            -- The key cut at its first ':' — the TYPE, never the NOTAM or the source
            -- it was about (see the header).
            SELECT t.id,
                   split_part(e.alert_key, ':', 1),
                   e.severity,
                   count(*)::bigint,
                   count(DISTINCT e.session_id)::bigint
            FROM public.shoot_session_events e
            WHERE e.tenant_id = t.id
              AND e.kind = 'alert'
              AND e.occurred_at >= p_since
            GROUP BY split_part(e.alert_key, ':', 1), e.severity;
    END LOOP;
    PERFORM set_config('app.tenant_id', coalesce(prev_tenant, ''), true);
END
$$;

CREATE FUNCTION app_platform_usage_by_model(p_since timestamptz, p_until timestamptz)
RETURNS TABLE (
    kind varchar,
    model varchar,
    calls bigint,
    tenants bigint,
    calls_with_cost bigint,
    known_cost bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT u.kind,
               u.model,
               count(*)::bigint,
               count(DISTINCT u.tenant_id)::bigint,
               -- The non-nulls: «the cost of what could be priced» (0074).
               count(u.cost_nanoeuros)::bigint,
               coalesce(sum(u.cost_nanoeuros), 0)::bigint
        FROM public.usage_events u
        WHERE u.created_at >= p_since
          AND u.created_at < p_until
        GROUP BY u.kind, u.model;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$;
"""


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def upgrade() -> None:
    conn = op.get_bind()
    # asyncpg prepares every statement, so the three bodies go one at a time.
    for statement in re.split(r"(?m)^(?=CREATE FUNCTION )", _BODY):
        if statement.strip():
            op.execute(statement)
    for signature in _SIGNATURES:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    # The outcome, not the intent: can a tenant-facing role execute either door?
    for role in _GUARDED_ROLES:
        if not _role_exists(conn, role):
            continue
        for signature in _SIGNATURES:
            can = conn.execute(
                sa.text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
                {"r": role, "f": signature},
            ).scalar()
            if can:
                raise RuntimeError(
                    f"{role} can EXECUTE {signature} after the REVOKE: every studio's "
                    "numbers would be served to it. Refusing to finish."
                )
    print(
        "0152 · three platform doors (shoot sessions, their alerts, usage by model), "
        "EXECUTE revoked from PUBLIC "
        f"and unreachable for {', '.join(_GUARDED_ROLES)}."
    )


def downgrade() -> None:
    for signature in reversed(_SIGNATURES):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
