# Run Aerset Community with Docker Compose

This folder is the official way to run the Community edition (AGPL-3.0) on one machine: PostgreSQL, the
API, the assistant agent, the background worker, the MCP server, the web app and a Caddy reverse proxy
that terminates HTTPS. Nothing else is needed, and nothing here talks to Stripe or to any backoffice.

Only the proxy publishes ports (80, 443). The database has no published port and sits on an internal
network with no route to the internet.

## Requirements

- A Linux (or macOS) host with Docker Engine 25 or newer and the Compose plugin v2.30 or newer.
- About 2 vCPU, 4 GB of RAM and 10 GB of disk for a small studio (an estimate, not a benchmark).
- A public hostname whose DNS record points at the host, with ports 80 and 443 reachable (Caddy gets
  and renews a Let's Encrypt certificate by itself).
- An OAuth client for sign-in (Google, or Meta). Studios sign in with an identity provider; there is no
  email and password sign-in. The redirect URI is `https://<your host>/api/auth/callback/google`.

## Install

1. Download only this folder, not the whole repository:

   ```sh
   git clone --depth 1 --filter=blob:none --sparse https://github.com/martincollado/aerset-oss.git
   cd aerset-oss
   git sparse-checkout set deploy
   cd deploy
   ```

2. Create your configuration:

   ```sh
   cp .env.example .env
   chmod 600 .env
   ```

3. Fill in `PUBLIC_HOST`, `ACME_EMAIL`, `OWNER_EMAIL` and the Google (or Meta) OAuth pair in `.env`.

4. Generate the secrets. The loop below fills every blank secret with a fresh random value without
   printing it and without putting it on a command line (command arguments are visible to other users
   of the machine through `ps`):

   ```sh
   umask 077
   : > .env.new
   while IFS= read -r line; do
     case "$line" in
       POSTGRES_*_PASSWORD=|NOTICE_LINK_SECRET=|AGENT_TURN_SECRET=) line="${line}$(openssl rand -hex 24)" ;;
       BETTER_AUTH_SECRET=)                                         line="${line}$(openssl rand -hex 32)" ;;
       BYOK_KEK=)                                                   line="${line}$(openssl rand -base64 32)" ;;
     esac
     printf '%s\n' "$line"
   done < .env > .env.new && mv .env.new .env
   ```

   Run it once. Do not run it again on a stack that already has data: the database passwords are fixed
   the first time the empty volume starts, and `BYOK_KEK` encrypts keys already stored.

5. Start it:

   ```sh
   docker compose up -d --wait
   ```

   A one-shot `preflight` service runs first, with no network. It refuses to start the stack when a
   secret is empty, short, repeated, or looks like an example value, naming the variable (never its
   value). Then Postgres starts, `migrate` applies the schema, and the services come up. `--wait`
   returns when everything is healthy.

6. Open `https://<your host>/` and sign in with the provider you configured, using the `OWNER_EMAIL`
   address. The first sign-in with that address creates the owner account. While `STUDIO_ALLOWED_EMAILS`
   is unset, no other address can sign up; add a comma-separated list to allow more people, or set it
   to an empty value to open sign-up to anyone who can sign in with your provider.

## Verify the images

After the first publication, check that an image was built and signed by the project's publishing
workflow before you run it (needs [cosign](https://docs.sigstore.dev/cosign/installation/) 2.x):

```sh
cosign verify \
  --certificate-identity https://github.com/martincollado/aerset-deploy/.github/workflows/publish-oss-images.yaml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  docker.io/mcolladodev/aerset-api:0.1.0
```

Repeat for `aerset-web`, `aerset-worker`, `aerset-mcp`, `aerset-agent` and `aerset-postgres`. To pin an
image by digest, append it to the tag in `.env`, for example
`AERSET_API_VERSION=0.1.0@sha256:<digest>`.

## Update

Each service is versioned on its own. Read the release notes, set the new tags in `.env`
(`AERSET_<SERVICE>_VERSION`), then:

```sh
docker compose pull
docker compose up -d --wait
```

`migrate` runs again on every start and only applies what is missing. Take a backup first (below).

## Back up

All state lives in three named volumes: `postgres_data` (the database), `documents` and `media`
(uploaded files). The database is the one that matters most. A consistent dump, written to a file only
you can read:

```sh
umask 077
docker compose exec -T postgres pg_dump -U aerset_bootstrap -Fc aerset > aerset-$(date +%F).dump
```

To restore, stop the application services, recreate the database empty and load the dump (tested
against an empty database of the same stack):

```sh
docker compose stop api agent worker mcp web
docker compose exec -T postgres psql -U aerset_bootstrap -d postgres -c 'DROP DATABASE aerset' -c 'CREATE DATABASE aerset'
docker compose exec -T postgres pg_restore -U aerset_bootstrap -d aerset --exit-on-error < aerset-YYYY-MM-DD.dump
docker compose up -d --wait
```

Also copy the `documents` and `media` volumes, and keep `.env` somewhere safe: without `BYOK_KEK` the
stored AI provider keys cannot be decrypted.

## Known residual risk in `aerset-postgres`

The image is `postgres:18` (Debian 13) plus PostGIS and pgvector. Debian's `libxml2` carries CVE-2026-6653, a
use-after-free in `xmlParseInternalSubset` that a crafted XML document can use for denial of service (rated
CRITICAL). Debian has published **no fix yet**, so the scan that gates a release (`--ignore-unfixed`) does not
stop on it. The library is loaded by PostgreSQL's XML functions and by PostGIS's GML/KML readers; Aerset's own
code calls none of them (it parses uploaded XML in Python, not in the database), and the compose publishes no
port for the database, which sits on an internal network. Update the image as soon as a base with the fix is
released. The `gosu` binary is rebuilt from source with a current Go toolchain for a related reason
(CVE-2025-68121 in the Go 1.24.6 the upstream binary is built with).

## What this stack does not include

- Google Cloud Storage media library: `MEDIA_LIBRARY_ENABLED` stays off, files go to local volumes.
- Email delivery other than `console` (log only) and Amazon SES.
- The live Rodando socket (`PUBLIC_API_URL`) is not routed by the proxy.
- Stripe, billing and the multi-tenant backoffice: those are part of the hosted Cloud edition.

## Notes on the web build

The web image is built once for everybody. Two things are fixed at build time and do not depend on your
host: the `PUBLIC_SITE_URL` used for `hreflang` alternates (`http://localhost:3000`), and a throwaway
`ASTRO_KEY` for the encrypted server-island props, which are only identifiers and carry no secrets. The
hostname you serve from is read at run time (`PUBLIC_HOST`). If you need your own values for either,
rebuild `apps/web/Dockerfile` with `--build-arg PUBLIC_SITE_URL=https://studio.example.com`. Every build mints its own `ASTRO_KEY`, so an image you build yourself
has a key that is yours and not the public one.

## Troubleshooting

- `required variable X is missing a value` (compose): the variable is blank or not in `.env`.
- `preflight` fails: read its log with `docker compose logs preflight`; it names every variable that
  failed and why.
- Certificate errors: confirm the DNS record resolves to this host and that 80/443 are reachable from
  the internet.
- `docker compose ps` shows an unhealthy service: `docker compose logs <service>`.
