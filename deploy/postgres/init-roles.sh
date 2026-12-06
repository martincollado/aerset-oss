#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Self-hosting: creates the database roles on the FIRST start of an empty data volume.
#
#   POSTGRES_USER   the bootstrap superuser (aerset_bootstrap). Used by this script and for backups
#                   only: no service is ever given its password.
#   aerset          owns the database and the public schema. NOT a superuser and NOT BYPASSRLS (as in
#                   the Cloud cluster, where CNPG creates it): the migrations, the seed, the worker's
#                   jobs and the web's sign-in tables run as it. Row-level security is `FORCE`d, so it
#                   is bound by the policies too.
#   aerset_app      serves every API request. NOSUPERUSER NOBYPASSRLS: tenant isolation depends on it.
#   aerset_agent    the assistant's role: connect + usage here, and migration 0129 grants it SELECT on
#                   eighteen tables and nothing else (and DML on one counter table, 0130).
#   aerset_agent_admin  NOLOGIN, created empty. Migration 0132 (the platform assistant's memory schema, a
#                   Cloud feature whose app is not in this edition) wants the role to exist, and the
#                   owner is not allowed to CREATE ROLE; in the Cloud cluster CNPG declares it. Nothing
#                   can log in as it.
#
# It replicates what infra/db/init/01-app-role.sql does for local development (same names, same
# attributes, same default privileges for aerset_app), minus the fixed passwords: here every password
# comes from the container's environment through psql's \getenv and is quoted by psql (:'name'), so it
# never touches the shell's argv, a command line or the SQL text. The role and database names are NOT
# variables on purpose: the migrations write `FOR ROLE aerset`, `aerset_app` and `aerset_agent`.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv owner_pw POSTGRES_OWNER_PASSWORD
\getenv app_pw POSTGRES_APP_PASSWORD
\getenv agent_pw POSTGRES_AGENT_PASSWORD
\getenv db POSTGRES_DB

CREATE ROLE aerset LOGIN PASSWORD :'owner_pw' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
CREATE ROLE aerset_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE ROLE aerset_agent LOGIN PASSWORD :'agent_pw' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE ROLE aerset_agent_admin NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;

ALTER DATABASE :"db" OWNER TO aerset;
GRANT CONNECT ON DATABASE :"db" TO aerset_app, aerset_agent;

\connect :"db"

-- postgis and pgvector are not trusted extensions: created here, as the superuser, so that the
-- migrations (CREATE EXTENSION IF NOT EXISTS, 0001/0002) find them and need no privilege of their own.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS vector;

ALTER SCHEMA public OWNER TO aerset;
GRANT USAGE ON SCHEMA public TO aerset_app, aerset_agent;

-- Tables and sequences are created later by Alembic, as `aerset`: grant by default (migration 0026
-- repeats this, idempotently). NO default privileges for aerset_agent, and that absence is the point:
-- migration 0129 grants it its eighteen tables by name.
ALTER DEFAULT PRIVILEGES FOR ROLE aerset IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aerset_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aerset IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO aerset_app;
SQL
