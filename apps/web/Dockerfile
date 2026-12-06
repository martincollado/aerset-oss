# Aerset web, Community edition (AGPL-3.0-or-later). Astro 7 SSR (@astrojs/node standalone).
#
# Build context is the REPOSITORY ROOT:  docker build -f apps/web/Dockerfile -t aerset-web .
#
# This file replaces apps/web/Dockerfile of the private tree in the public cut (scripts/oss/overlay).
# Differences, on purpose: bases pinned by tag AND digest of the multi-arch index; no ASTRO_KEY
# secret; `AERSET_SELF_HOSTED=1` at build (see below); `PUBLIC_SITE_URL` defaults to localhost.
# `test_oss_dockerfiles.py` (private tree) keeps its COPY lines in step with the original.

# ------------------------------------------------------------------- deps ---
FROM node:26-alpine@sha256:454d0b047f8c94058fee4e5c4c05c6ff84eb61989321c334cbb6f343f295a9eb AS deps

ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
# Node 25+ ships no corepack: install it, pinned, and it still prepares the
# exact pnpm as before (checked against node:26-alpine on 2026-10-30).
RUN npm install -g corepack@0.36.0 && corepack enable && corepack prepare pnpm@11.3.0 --activate

WORKDIR /app
# pnpm 11 turns unapproved install scripts into ERR_PNPM_IGNORED_BUILDS (exit
# 1), so the policy has to be explicit. It lives in the repo's
# pnpm-workspace.yaml — one source of truth shared by local dev, CI and this
# image — rather than being invented here, where it could drift.
COPY apps/web/package.json apps/web/pnpm-lock.yaml apps/web/pnpm-workspace.yaml ./

RUN pnpm install --frozen-lockfile

# ---------------------------------------------------------------- builder ---
FROM node:26-alpine@sha256:454d0b047f8c94058fee4e5c4c05c6ff84eb61989321c334cbb6f343f295a9eb AS builder

ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
# Node 25+ ships no corepack: install it, pinned, and it still prepares the
# exact pnpm as before (checked against node:26-alpine on 2026-10-30).
RUN npm install -g corepack@0.36.0 && corepack enable && corepack prepare pnpm@11.3.0 --activate

WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY apps/web/ ./
# Las tipografias viven fuera de la app, en `packages/brand-fonts`, y
# `astro.config.ts` las referencia con `../../`. Sin esta copia el build da
# `[UnknownFilesystemError]` — el contexto es la raiz del repo pero la
# imagen solo traia el directorio de la app. Ver issue #146.
COPY packages/brand-fonts/ ../../packages/brand-fonts/
# Y por lo mismo, `packages/numbers`: el lector de numeros escritos a la
# espanola, que es UN fichero compartido por esta aplicacion y por el panel
# (issue #178). No es un paquete de pnpm y no puede serlo — las dos webs son dos
# workspaces distintos —, asi que viaja como fuente, exactamente igual que las
# tipografias. `tsconfig.json` lo alias a `@numbers`.
COPY packages/numbers/ ../../packages/numbers/
# Y `packages/agent-ui`: el cromo de actividad del asistente —el rotor, la lista
# de pasos y su cronometro— compartido por el estudio y el panel para que los dos
# chats se sientan iguales (oleada 93). Mismo trato que los dos de arriba: se
# comparte por RUTA, con un alias en `tsconfig.json`, porque son dos workspaces
# de pnpm distintos y una dependencia `workspace:` no existe entre ellos.
COPY packages/agent-ui/ ../../packages/agent-ui/
# Y `packages/map-clusters`: como se agrupan los spots en los mapas (issue #299),
# una sola definicion para los mapas de las dos webs. No importa nada, que es la
# condicion de `packages/numbers` para compartirse por RUTA; alias `@map-clusters`.
COPY packages/map-clusters/ ../../packages/map-clusters/
# Y `packages/live-core`: la cola de avisos, la regla de cuando habla la voz, el
# locutor y los formatos de «Rodando» (#341), compartidos con la app del movil para
# que la tableta y la web digan lo mismo. Importa solo `packages/numbers` y se
# comparte por RUTA, como las de arriba.
COPY packages/live-core/ ../../packages/live-core/

# astro.config.ts reads PUBLIC_SITE_URL at BUILD time (Astro's `site`). In this public image it is
# `http://localhost:3000` unless the builder passes another one, and a self-hoster cannot change it at
# run time. What it affects: only the hreflang `<link rel="alternate">` of the marketing pages
# (`Astro.site ?? Astro.url`); canonicals, robots.txt and the sitemaps are built from the request's
# origin (lib/seo.ts), and the API reads PUBLIC_SITE_URL at run time. Rebuild with
# `--build-arg PUBLIC_SITE_URL=https://<your-domain>` to get your own hreflang.
ARG PUBLIC_SITE_URL=http://localhost:3000
ENV PUBLIC_SITE_URL=$PUBLIC_SITE_URL

# The operator's hostname is unknown at build time, so the Community build opens Astro's
# `allowedDomains` (astro.config.ts) instead of listing aerset.com's hosts. The compose's reverse
# proxy is the only way in and writes `X-Forwarded-*` itself; do not publish this container's port
# directly. Real hostnames are declared at run time with PLATFORM_HOSTS_EXTRA (lib/hosts.ts).
ENV AERSET_SELF_HOSTED=1

# Sin `pnpm prune --prod`: ya no se copia `node_modules` a la imagen final, asi
# que podarlo no ahorraria un byte. Ver la etapa de runtime.
#
# ## ASTRO_KEY: none is passed to a public build
#
# Astro encrypts the props of each server island (`server:defer`) with a key read from `ASTRO_KEY` AT
# BUILD and baked into `dist/server`; without it the build mints its own. The Cloud image passes a fixed
# one as a BuildKit secret. This image must NEVER receive that one: whatever key is baked is readable by
# anyone who pulls a public image, so the build mints a throwaway one. What that costs: the key is
# public and the same for every instance of one image build, so props of an island are not confidential
# (they are identifiers; the session, the closed-beta gate and the tenant come from the cookie, never
# from the props, see components/shoot/ShootSkyIsland.astro). A self-hoster who wants a key of their
# own rebuilds the image: every build mints a new one.
RUN pnpm run build

# ---------------------------------------------------------------- runtime ---
FROM node:26-alpine@sha256:454d0b047f8c94058fee4e5c4c05c6ff84eb61989321c334cbb6f343f295a9eb AS runtime

WORKDIR /app

# uid 1001 matches the cluster convention. The stock `node` user is 1000.
RUN addgroup -g 1001 -S app && adduser -u 1001 -S -G app app

# SOLO `dist`. El servidor se empaqueta entero (`ssr.noExternal: true` en
# astro.config.ts, issue #147), asi que `entry.mjs` se basta solo y aqui NO se
# copia `node_modules`.
#
# Antes se copiaba entera y la imagen pesaba 759 MB contra los 80-109 MB de las
# otras cuatro del proyecto. El 2026-08-11 eso impidio un despliegue: el pod se
# quedo mas de una hora en `ContainerCreating`, sin un solo error, mientras las
# demas bajaban en ~6 s. Dentro habia 330 MB de dependencias contra 14 MB de
# `dist`, y los grandes eran herramientas de COMPILACION —rolldown, esbuild,
# lightningcss por duplicado, shiki— que llegaban como dependencias de
# produccion de `astro`.
#
# Si algo revienta al arrancar con ERR_MODULE_NOT_FOUND, el arreglo es anadir
# ese paquete a `ssr.external` y volver a instalarlo aqui, NO volver a copiar
# `node_modules`.
#
# ## Y ESA FRASE SE COBRO `/login` DURANTE MESES (oleada 86a, 2026-09-14)
#
# `sharp` estaba en `ssr.external` —lleva binarios nativos de libvips y no se
# puede empaquetar— y la segunda mitad, «volver a instalarlo aqui», NO SE HIZO
# NUNCA. Asi que esta imagen servia un `dist/server/chunks/sharp_*.mjs` que pide
# un modulo que no esta dentro, y la unica direccion que lo necesitaba
# —`/_image`, o sea la foto de la pagina de entrada— contestaba **500,
# `text/plain`, 21 bytes** en produccion, con `MissingSharp` en el log del pod.
# Reproducido identico con ESTA imagen en local.
#
# **Nada se puso rojo, y esa es la leccion**: el build pasa, el contenedor
# arranca y el HEALTHCHECK de abajo pide `/`, que es la pagina que no lleva
# ninguna imagen. Un `COPY` que falta no da error; lo da el import, y solo en la
# peticion que lo ejecuta.
#
# Hoy `ssr.external` esta VACIO y `astro.config.ts` declara
# `passthroughImageService()`, asi que no hay nada nativo que instalar y el
# bundle no importa `sharp` por ningun camino (comprobado sobre el `dist`
# construido). Las imagenes se derivan una vez en un portatil con
# `scripts/optimize_images.mjs`. **Antes de volver a escribir un `ssr.external`,
# escribe el `RUN pnpm add` de al lado en el mismo commit** — o mejor, comprueba
# que ese modulo hace falta de verdad en tiempo de ejecucion.
COPY --from=builder --chown=1001:1001 /app/dist ./dist
COPY --from=builder --chown=1001:1001 /app/package.json ./package.json

# The server is a single bundle started with `node`; nothing at run time needs npm, npx, yarn or
# corepack. The base image bundles them, and npm carries its own `tar` (7.5.x, HIGH CVE-2026-140229..
# 140235, fixed in tar 8): that is where Trivy found it, not in this app's lockfile. Removing the
# package managers drops the finding and a whole attack surface (nothing can `npm install` in a
# compromised container). The build stages keep them.
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
        /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
        /usr/local/bin/yarn /usr/local/bin/yarnpkg /opt/yarn-v* \
    && ! command -v npm

USER 1001

ENV NODE_ENV=production \
    HOST=0.0.0.0 \
    PORT=3000

EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD node -e "fetch('http://127.0.0.1:3000/').then(r => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))"

CMD ["node", "./dist/server/entry.mjs"]
