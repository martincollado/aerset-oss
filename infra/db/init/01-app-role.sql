-- Application database role for LOWLEVEL (local development).
--
-- WHY THIS EXISTS: PostgreSQL Row-Level Security is bypassed by superusers and
-- by roles with BYPASSRLS. The role that docker-entrypoint creates from
-- POSTGRES_USER is a superuser, so if the API connected as that role, every RLS
-- policy would be silently inert and tenants would see each other's data.
--
-- Migrations run as the owner role (POSTGRES_USER). The API runs as
-- aerset_app, which is NOSUPERUSER NOBYPASSRLS and therefore fully subject to
-- the policies.
--
-- Production (CNPG) does the same thing declaratively via spec.managed.roles —
-- see infra/kustomize/base/README.md.

CREATE ROLE aerset_app
  LOGIN PASSWORD 'aerset_app'
  NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;

GRANT CONNECT ON DATABASE aerset TO aerset_app;
GRANT USAGE ON SCHEMA public TO aerset_app;

-- Tables are created later by Alembic (as the owner), so grant by default.
ALTER DEFAULT PRIVILEGES FOR ROLE aerset IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aerset_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aerset IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO aerset_app;

-- ---------------------------------------------------------------------------
-- The AGENT's role (ADR-057, migration 0129). LOCAL DEVELOPMENT ONLY, like the
-- block above; production declares it in CNPG `spec.managed.roles`.
--
-- **NO `ALTER DEFAULT PRIVILEGES` for this one, and that absence is the point.**
-- Read the header above: this script runs BEFORE any table exists, so the
-- defaults it sets reach every table Alembic creates afterwards. That is right
-- for `aerset_app`, which needs DML across the product, and it would be exactly
-- wrong here — a default would hand the agent full DML over every table that ever
-- lands, which is the opposite of what migration 0129 spends its whole body
-- asserting. Widening it silently is how `protected_areas` ended up writable in
-- local and only in local (migration 0100's finding).
--
-- So this role arrives with `CONNECT` and `USAGE` and NOTHING else, and the
-- migration grants it `SELECT` on eighteen named tables — the same in local, in
-- stg and in pro, which is what makes a measurement taken on a laptop mean
-- something.
CREATE ROLE aerset_agent
  LOGIN PASSWORD 'aerset_agent'
  NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;

GRANT CONNECT ON DATABASE aerset TO aerset_agent;
GRANT USAGE ON SCHEMA public TO aerset_agent;
