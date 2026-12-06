// SPDX-License-Identifier: AGPL-3.0-or-later
import node from '@astrojs/node';
import react from '@astrojs/react';
import sentry from '@sentry/astro/integration';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig, envField, fontProviders, passthroughImageService } from 'astro/config';

const config = defineConfig({
  site: process.env.PUBLIC_SITE_URL ?? 'http://localhost:4321',
  output: 'server',
  adapter: node({ mode: 'standalone' }),
  // Prefetch OFF (issue #205, decided 2026-08-14). <ClientRouter /> — mounted
  // only by Base.astro, i.e. the studio and the tenant portfolio; the marketing
  // layout never mounts it — auto-inits prefetchAll with the `hover` strategy
  // unless this is false. Measured (#88): hovering a link renders the whole
  // page server-side, 5-10 calls per page, and a shoot card's render calls
  // Open-Meteo — so mousing over the shoot list was a provider call per card.
  // With the commercial plan (1M calls/month, #182) this stopped being a
  // licence risk and became plain waste against a contracted ceiling; the
  // cheap end of that trade is not to spend it. View transitions keep working:
  // this only disables the hover/viewport PRE-fetching.
  prefetch: false,
  // React entra con el rediseño (2026-08-03) como ISLAS, no como marco: la
  // página sigue siendo .astro y renderiza HTML; un componente React solo se
  // hidrata donde hay comportamiento real (agente, animaciones). Todo lo que
  // pueda ser estático se porta a .astro — decisión explícita del rediseño.
  integrations: [
    react(),
    // Sentry, ERRORS ONLY. The SDK reads its DSN at RUNTIME, never at build time:
    // `sentry.server.config.ts` from `process.env` and `sentry.client.config.ts`
    // from the `<meta>` tags `SentryMeta.astro` renders. No source maps are made
    // or uploaded (no auth token exists for this), and the plugin's telemetry is
    // off. Without `SENTRY_DSN` both configs skip `init`.
    sentry({ sourcemaps: { disable: true }, telemetry: false }),
    // `ssr.noExternal: true` SOLO al construir, y esta separación no es una
    // preferencia: con la clave puesta en el `vite` estático, `astro dev` NO
    // ARRANCA. Vite empaqueta también React en el bundle del servidor y su
    // module runner lo evalúa como ESM cuando `react/index.js` es CJS, así que
    // muere con `module is not defined` en su línea 6 antes de servir nada.
    //
    // **Tardó dos horas en verse y por eso se escribe aquí**: la clave entró el
    // 2026-08-11 con la #147 (imagen de 759 MB → 67 MB, un pod que se quedaba
    // más de una hora en `ContainerCreating`), el CI pasó y producción quedó
    // perfecta — porque `astro build` sí sabe empaquetar CJS. El contenedor de
    // desarrollo llevaba 24 h corriendo CON EL CONFIG ANTERIOR YA CARGADO, así
    // que no se enteró; el fallo esperaba al siguiente reinicio de quien fuera.
    // Un fallo que solo aparece al reiniciar es peor que uno que aparece al
    // guardar.
    //
    // El gancho `astro:config:setup` es lo único que sabe qué orden se está
    // ejecutando. `NODE_ENV` no sirve de discriminador: al cargar el config
    // todavía no está fijado.
    {
      name: 'aerset:empaquetar-el-servidor-solo-al-construir',
      hooks: {
        'astro:config:setup': ({ command, updateConfig }) => {
          if (command !== 'build') return;
          updateConfig({ vite: { ssr: { noExternal: true } } });
        },
      },
    },
  ],
  compressHTML: 'jsx',

  // ## Las imágenes se optimizan en el BUILD, y aquí se apaga Sharp (oleada 86a)
  //
  // `passthroughImageService()` sirve la imagen tal cual y, lo que importa,
  // **deja de emitir el endpoint `/_image`**: comprobado sobre el `dist` de
  // producción, ese chunk desaparece y `rg _image dist/` no encuentra nada.
  //
  // **No es una preferencia de rendimiento: es que el servicio de Sharp NO
  // FUNCIONABA EN PRODUCCIÓN Y NUNCA HABÍA FUNCIONADO.** `/login` pintaba
  //
  //     /_image?href=%2F_astro%2Flogin-scene.OQWImmO4.png&w=1792&h=2400&f=webp
  //
  // y esa dirección contestaba **500, `text/plain`, 21 bytes**, con este rastro
  // en el log del pod:
  //
  //     MissingSharp: Could not find Sharp.
  //         at loadSharp (file:///app/dist/server/chunks/sharp_*.mjs:50:9)
  //
  // La causa son dos decisiones correctas que juntas no lo son: `sharp` lleva
  // binarios nativos de `libvips` y no se puede empaquetar, así que estaba en
  // `ssr.external` (abajo); y la issue #147 dejó de copiar `node_modules` a la
  // etapa de ejecución del `Dockerfile` (759 MB → un pod más de una hora en
  // `ContainerCreating`). O sea una imagen cuyo servidor pide un módulo que no
  // está dentro. **Nada se puso rojo**: el build pasa, el contenedor arranca y
  // la sonda de salud pide `/` — la única dirección que necesitaba Sharp es la
  // única que no prueba nadie.
  //
  // ## Y aunque hubiera funcionado, no debería hacerse aquí
  //
  // `output: 'server'` significa que una página de acceso se renderiza por
  // petición, así que su `<Image>` **no se procesa en `astro build`**: se
  // convierte en una llamada a `/_image` que vuelve a derivar los mismos tres
  // anchos del mismo fichero para cada visitante, para siempre. Medido con una
  // imagen de producción a la que SÍ se le instaló Sharp, con el contenedor
  // limitado a la CPU que el pod tiene RESERVADA (`50m`):
  //
  //     w=1792 → 200, 571.838 B, **17,6 s**     (la página entera: 1,4 s)
  //     w=960  → 200, 274.452 B, **6,9 s**
  //
  // Con un núcleo entero son 490 ms y **no se memoiza**: la segunda petición de
  // la misma dirección vuelve a costar 420 ms. Además Astro encoda a 571.838 B
  // donde `scripts/optimize_images.mjs` deja 333.812 B con el mismo ancho.
  //
  // Las derivadas son los mismos bytes siempre, así que se calculan UNA vez en
  // un portátil (`pnpm run images`) y se cometen. Ver `scripts/optimize_images.mjs`.
  //
  // **La trampa para quien vuelva aquí**: mientras esta clave esté puesta, un
  // `<Image>` o un `getImage()` en una página SSR NO optimiza nada — sirve el
  // original entero. Por eso el árbol no puede volver a tener ninguno, y lo
  // impide `packages/shared-domain/tests/test_web_images.py` en vez de esta
  // frase.
  image: {
    service: passthroughImageService(),
  },

  // ## i18n de RUTAS (issue #226, esqueleto de medida)
  //
  // Castellano SIN PREFIJO: `prefixDefaultLocale: false` es el contrato
  // documentado de Astro para esto — los ficheros del idioma por defecto se
  // quedan donde están y solo los demás viven en una carpeta prefijada. O sea
  // que `/precios` sigue siendo `/precios`, y ni un enlace, ni un marcador, ni
  // una URL indexada cambia. Medido antes y después: la lista de rutas del
  // build es la misma más `/en/extension`.
  //
  // ### Lo que NO se declara, y cada ausencia es una decisión
  //
  // - **`fallback` no se pone.** Con `fallback: { en: 'es' }` una ruta que no
  //   existe en inglés serviría la castellana bajo `/en/…` (con
  //   `fallbackType: 'rewrite'`, sin redirigir). Suena a red de seguridad y es
  //   lo contrario: publicaría 100 URL inglesas con contenido en castellano,
  //   indexables, sin un solo error y sin nada que diga cuáles están
  //   traducidas de verdad. Sin `fallback`, lo no traducido es un 404 — que es
  //   la respuesta honesta a «esta página no existe en tu idioma» y además el
  //   único contador fiable de lo que falta.
  // - **`redirectToDefaultLocale` no aplica**: solo hace algo con
  //   `prefixDefaultLocale: true`.
  // - **`domains` no se usa hoy**, y no por gusto: mapear un idioma a un
  //   dominio propio (`aerset.de`) exigiría además tocar `lib/hosts.ts`, la
  //   `HTTPRoute` y `test_platform_hosts.py`. Y OJO con la variante barata que
  //   parece equivalente: `de.lowlevel.studio` NO es una opción hoy —
  //   `classifyHost()` lo clasificaría como subdominio del TENANT `de`, y
  //   ningún código de idioma está en `reserved-slugs.ts`. Ver el dossier.
  //
  // ### La trampa que hay que conocer antes de crecer
  //
  // `src/middleware.ts` decide por PREFIJO de ruta: `PLATFORM_ONLY`,
  // `ALLOWED_ON_TENANT_HOST`, `zonaPrivada = path.startsWith('/studio')` y el
  // `isPrivateArea()` que elige la CSP. Ninguno reconoce `/en/…`. Mientras solo
  // haya páginas de marketing traducidas eso no toca nada; el día que exista
  // una ruta privada bajo un prefijo, la puerta de sesión y la cabecera
  // `frame-ancestors` se apagan **sin dar ningún error**. Está costeado en
  // `docs/decisiones/i18n-dossier.md`.
  i18n: {
    locales: ['es', 'en'],
    defaultLocale: 'es',
    routing: {
      prefixDefaultLocale: false,
    },
  },

  // Sin esto, TODO envío de formulario en el clúster responde 403 con
  // «Cross-site POST form submissions are forbidden» — el login incluido.
  //
  // La comprobación CSRF de Astro es `request.headers.get('origin') === url.origin`,
  // y el origen INCLUYE el esquema. Istio termina TLS, así que el pod recibe HTTP
  // plano: `url.origin` sale `http://lowlevel.now` mientras el navegador manda
  // `Origin: https://lowlevel.now`. Nunca coinciden.
  //
  // El adaptador de Node sí lee `x-forwarded-proto`, pero
  // `validateForwardedHeaders` lo IGNORA cuando `allowedDomains` está vacío, que
  // es el valor por defecto. Poner la lista es lo que hace que la cabecera se
  // respete y el origen pase a ser https.
  //
  // OJO — esto no es solo una lista de permitidos, es de dónde sale
  // `Astro.url.hostname`: un Host que no esté aquí NO se rechaza, se sustituye
  // por `localhost`. Y `middleware.ts` clasifica el tenant con
  // `classifyHost(context.url.hostname)`, así que un hostname ausente no da un
  // error, sirve el sitio equivocado. Mantener en sync con `lib/hosts.ts` y con
  // los hostnames de las HTTPRoute — los tres o ninguno.
  //
  // No se usa `allowedDomains: [{}]` (admitir todo) a propósito: con el comodín,
  // cualquiera que alcance el pod puede fijar `Astro.url` por `X-Forwarded-Host`,
  // porque Envoy reenvía esa cabecera sin tocarla. Cuando existan los dominios
  // propios por tenant —hoy no— habrá que decidir entre generar esta lista o
  // aceptar ese comodín, y esa decisión es parte de esa función, no de esta.
  security: {
    // ── `checkOrigin` PASA AL MIDDLEWARE (issue #228) ──────────────────────
    //
    // **La comprobación no se retira: se mueve, con UNA excepción escrita.**
    // Vive ahora en `src/middleware.ts::cruceDeOrigenProhibido`, que es una
    // copia byte a byte de la regla de Astro (`astro/dist/core/app/
    // origin-check.js`, versión 7.1.6) más la lista de rutas que un TERCERO
    // tiene que poder postear.
    //
    // **Por qué hubo que moverla, medido contra el compose el 2026-08-20 y no
    // deducido**: Apple exige `response_mode=form_post` en cuanto se pide
    // algún scope —y pedimos `email`, que es la decisión 1 de la issue—, así
    // que el navegador POSTea el resultado desde `appleid.apple.com`. Con la
    // comprobación de Astro delante:
    //
    //     POST /api/auth/callback/apple
    //     Origin: https://appleid.apple.com
    //     Content-Type: application/x-www-form-urlencoded
    //     → 403 «Cross-site POST form submissions are forbidden»
    //
    // Es decir: **entrar con Apple no puede funcionar con `checkOrigin: true`,
    // en ningún navegador y con ninguna configuración**. Y no hay salida por
    // arriba: Astro monta su comprobación con `unshift` DELANTE de nuestro
    // `onRequest` (`core/base-pipeline.js`), no hay exención por ruta, y
    // `isPrerendered` —la única puerta— exige una ruta estática, que no puede
    // ejecutar código de servidor.
    //
    // `allowedDomains` NO depende de esta clave: son dos entradas
    // independientes del manifiesto (`manifest/serialized.js`), y el adaptador
    // de Node lee la suya por `getAllowedDomains()`. Así que `Astro.url` sigue
    // honrando `x-forwarded-proto` y `classifyHost()` sigue viendo el host de
    // verdad — que era el riesgo real de tocar esto.
    checkOrigin: false,
    allowedDomains: [
      { hostname: 'aerset.com', protocol: 'https' },
      { hostname: '**.aerset.com', protocol: 'https' },
      { hostname: 'aerset.app', protocol: 'https' },
      { hostname: '**.aerset.app', protocol: 'https' },
      { hostname: 'lowlevel.now', protocol: 'https' },
      { hostname: '**.lowlevel.now', protocol: 'https' },
      { hostname: 'lowlevel.studio', protocol: 'https' },
      { hostname: '**.lowlevel.studio', protocol: 'https' },
      // El host de stg anterior sigue en la HTTPRoute mientras haya sesiones y
      // marcadores vivos ahí.
      { hostname: '**.operator.example.com', protocol: 'https' },
      // Desarrollo: compose sirve HTTP plano en :3000.
      { hostname: 'localhost', protocol: 'http' },
    ],
  },

  // La tipografía de la marca NUEVA (rediseño 2026-08-03, sistema Meridian):
  // Space Grotesk para display, DM Sans para texto, JetBrains Mono se queda.
  // Mismos nombres de cssVariable que antes a propósito: Base.astro y todos los
  // estilos existentes siguen funcionando, solo cambia la letra que resuelven.
  // Las tres familias salen del REPOSITORIO (`packages/brand-fonts`), no de
  // `fonts.gstatic.com`. El 2026-08-11 esa descarga tumbo CINCO builds en
  // despliegues distintos con `[CannotFetchFontFile]`, dos de ellos seguidos:
  // el build dependia de que un tercero contestara justo cuando quieres
  // publicar. Y lo peor no era la espera — un build que falla al azar ENSEÑA A
  // REINTENTAR SIN MIRAR, que es como se cuela un fallo real disfrazado de
  // transitorio. Mismo criterio que llevo a extraer el wordmark a contornos.
  //
  // Subconjunto `latin`: cubre el castellano entero. Licencia OFL 1.1, ver
  // `packages/brand-fonts/README.md`. Si hace falta otro peso se baja alli y se
  // declara AQUI y en el otro `astro.config.ts`.
  //
  // UN fichero por familia y no uno por peso: Google sirve la fuente
  // VARIABLE —la misma URL para 400, 500, 600 y 700—, asi que la negrita
  // sale del eje `wght` y es real, no sintetizada. Comprobado: los cuatro
  // ficheros que bajaban por peso eran identicos byte a byte.
  //
  // `variants` va DENTRO de `options`: el esquema de familia es estricto y solo
  // acepta ahi lo que es propio del proveedor.
  fonts: [
    {
      provider: fontProviders.local(),
      name: 'Space Grotesk',
      cssVariable: '--font-display',
      options: {
        variants: [
          {
            weight: '400',
            style: 'normal',
            src: ['../../packages/brand-fonts/space-grotesk-variable.woff2'],
          },
          {
            weight: '500',
            style: 'normal',
            src: ['../../packages/brand-fonts/space-grotesk-variable.woff2'],
          },
          {
            weight: '600',
            style: 'normal',
            src: ['../../packages/brand-fonts/space-grotesk-variable.woff2'],
          },
          {
            weight: '700',
            style: 'normal',
            src: ['../../packages/brand-fonts/space-grotesk-variable.woff2'],
          },
        ],
      },
    },
    {
      provider: fontProviders.local(),
      name: 'DM Sans',
      cssVariable: '--font-sans',
      options: {
        variants: [
          {
            weight: '400',
            style: 'normal',
            src: ['../../packages/brand-fonts/dm-sans-variable.woff2'],
          },
          {
            weight: '500',
            style: 'normal',
            src: ['../../packages/brand-fonts/dm-sans-variable.woff2'],
          },
          {
            weight: '600',
            style: 'normal',
            src: ['../../packages/brand-fonts/dm-sans-variable.woff2'],
          },
          {
            weight: '700',
            style: 'normal',
            src: ['../../packages/brand-fonts/dm-sans-variable.woff2'],
          },
        ],
      },
    },
    {
      provider: fontProviders.local(),
      name: 'JetBrains Mono',
      cssVariable: '--font-mono',
      options: {
        variants: [
          {
            weight: '400',
            style: 'normal',
            src: ['../../packages/brand-fonts/jetbrains-mono-variable.woff2'],
          },
          {
            weight: '500',
            style: 'normal',
            src: ['../../packages/brand-fonts/jetbrains-mono-variable.woff2'],
          },
          {
            weight: '600',
            style: 'normal',
            src: ['../../packages/brand-fonts/jetbrains-mono-variable.woff2'],
          },
        ],
      },
    },
  ],

  // In astro:env, `access` decides WHEN a value is read, not just how sensitive
  // it is: 'public' server vars are INLINED AT BUILD TIME, so the container's
  // own environment is ignored. Everything that differs between environments is
  // therefore 'secret' (= read at runtime), even when the value is not a secret.
  // DEV_AUTH_BYPASS especially: inlined as true it would ship an image with
  // authentication disabled, whatever production sets.
  env: {
    schema: {
      API_URL: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // The API's PUBLIC host (`https://api.aerset.com`), which the BROWSER reaches:
      // «Rodando»'s live WebSocket opens there (ADR-059). `API_URL` above is the
      // cluster-internal one, which a browser cannot resolve. Runtime, like every
      // value that differs per environment.
      PUBLIC_API_URL: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // Sanity. `secret` no porque el id del proyecto lo sea —viaja en cada
      // consulta— sino porque el DATASET cambia por entorno, y `access:
      // 'public'` en astro:env significa INLINADO EN EL BUILD: una imagen
      // construida contra `production` seguiría leyendo `production` en
      // staging por mucho que la variable dijera otra cosa.
      SANITY_PROJECT_ID: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      SANITY_DATASET: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // Solo hace falta para leer borradores. El contenido publicado se sirve
      // sin token desde la CDN, así que la web funciona sin esto.
      SANITY_TOKEN: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      OWNER_EMAIL: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      DEV_AUTH_BYPASS: envField.boolean({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // `local` | `stg` | `pro`. The one fact the process knows about ITSELF,
      // and it is here for a single reason: `DEV_AUTH_BYPASS` is ANDed with it
      // in `src/lib/config.ts`, so a flag flipped in a cluster opens nothing.
      // Audit #94 built that guard on the Python side and it never crossed the
      // border to Astro — the web could not have ANDed anything, because it did
      // not declare this variable at all.
      //
      // `secret` for the usual reason, and here it is the WHOLE point: inlined
      // at build time, one image would carry the builder's environment (a
      // laptop's `local`) into production and the AND would be a no-op.
      ENVIRONMENT: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // The legal texts are still drafts. This used to be a `const = true` in
      // `src/lib/legal.ts`, so turning it off cost a web image build and a
      // deploy of both clusters — for a decision that is not technical at all
      // ("when a lawyer signs them off"). Runtime, so the day of the signature
      // is one ConfigMap key.
      LEGAL_EN_REVISION: envField.boolean({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // The legal holder's identity (aviso legal, privacidad, condiciones): the operator's own data,
      // set by each deployment (ConfigMap / .env), never in the code. See lib/legal.ts.
      LEGAL_HOLDER_NAME: envField.string({ context: 'server', access: 'secret', optional: true }),
      LEGAL_HOLDER_REGIME: envField.string({ context: 'server', access: 'secret', optional: true }),
      LEGAL_HOLDER_TAX_ID: envField.string({ context: 'server', access: 'secret', optional: true }),
      LEGAL_HOLDER_ADDRESS: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      LEGAL_HOLDER_EMAIL: envField.string({ context: 'server', access: 'secret', optional: true }),
      LEGAL_HOLDER_WEB: envField.string({ context: 'server', access: 'secret', optional: true }),
      AUTH_DATABASE_URL: envField.string({ context: 'server', access: 'secret', optional: true }),
      BETTER_AUTH_SECRET: envField.string({ context: 'server', access: 'secret', optional: true }),
      BETTER_AUTH_URL: envField.string({ context: 'server', access: 'secret', optional: true }),
      GOOGLE_CLIENT_ID: envField.string({ context: 'server', access: 'secret', optional: true }),
      GOOGLE_CLIENT_SECRET: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // ── Apple y Meta (issue #228) ──────────────────────────────────────
      //
      // Los cinco de Apple y los dos de Meta son de RUNTIME por lo mismo que
      // los de Google, y con un motivo extra que solo tiene Apple: su
      // `clientSecret` es un JWT que CADUCA (Apple rechaza cualquiera con más
      // de seis meses de vida), así que rotarlo no puede costar una imagen.
      //
      // Todos opcionales, y esa opcionalidad es la puerta: sin ellos el
      // proveedor no se registra en Better Auth y su botón NO se pinta. Ver
      // `src/lib/proveedores.ts`.
      APPLE_CLIENT_ID: envField.string({ context: 'server', access: 'secret', optional: true }),
      APPLE_CLIENT_SECRET: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // The key the notice mail's unsubscribe link is signed with (issue #262).
      // It is MINTED by the worker (Python) and VERIFIED here, because the
      // column it flips is Better Auth's and Node is its only writer — so the
      // two pods have to be given the same value under the same name, exactly
      // as `META_CLIENT_SECRET` already is between this app and the API.
      //
      // Optional, and empty degrades rather than failing: with no secret the
      // worker composes no link and this page answers «this link is no longer
      // valid», which is the truth. It is `access: 'secret'` and not `public`
      // for the reason at the top of `lib/config.ts` — a signing key inlined at
      // build time is a signing key baked into an image.
      NOTICE_LINK_SECRET: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      META_CLIENT_ID: envField.string({ context: 'server', access: 'secret', optional: true }),
      META_CLIENT_SECRET: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // `GOOGLE_MAPS_API_KEY` se RETIRÓ el 2026-08-13 (issue #212): su último
      // lector era la imagen de la API de mapas estáticos de la ficha de un
      // spot, que ahora dibuja MapLibre. Un `envField` que nadie lee no falla
      // nunca — por eso se va del contrato y no solo del código.
      // Buscar un lugar, SIEMPRE por el lado del servidor. El geocodificador
      // del navegador va con la clave de Maps JS y exige tener la Geocoding API
      // habilitada en ese proyecto; esta clave ya la tiene, y además un fallo
      // aquí se puede contar en vez de morir en silencio. Ver pages/api/geocode.ts.
      GOOGLE_GEOCODING_API_KEY: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // Private beta: comma-separated addresses that may reach the studio.
      // Runtime, so the guest list changes with a ConfigMap and not a rebuild.
      STUDIO_ALLOWED_EMAILS: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // Private preview: show the pricing, sell nothing. Same ConfigMap key the
      // API reads, so the page and the endpoint cannot disagree.
      PRIVATE_PREVIEW: envField.boolean({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // The job board's SCREENS (issue #231, F2). Off unless an environment
      // says otherwise, and the whole reason is legal rather than technical:
      // «F1 y F2 no se despliegan a producción hasta que la gestoría conteste;
      // stg sí» (dossier §8). So the code travels in the image and the screens
      // do not exist where this is off — `/studio/bolsa/**` answers 404 from
      // the middleware and the navigation row does not name it.
      //
      // `secret`, i.e. runtime, and here that is the entire point twice over:
      // inlined at build time one image would carry the builder's value into
      // production, and turning this on the day the answer arrives has to cost
      // a ConfigMap key and not an image of both clusters.
      //
      // **The SAME key the worker reads** (`apps/worker/settings.py`), out of
      // the same `aerset-config` ConfigMap both pods mount — the precedent of
      // `PRIVATE_PREVIEW` and of `ENVIRONMENT`. It is all or nothing per
      // environment: with the screens dark, `job_alert_sweep` must not be
      // mailing pilots about offers they cannot open. See `lib/job-board.ts`.
      JOB_BOARD_UI: envField.boolean({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // Whether the September plan gates CLOSE (issue #306). Runtime for the
      // reason of every per-environment value here, and for one of its own:
      // turning it on when the beta ends has to be one ConfigMap key, not an
      // image. The API reads the SAME key; see `lib/plan-gates.ts`.
      // #317: answer the old names (lowlevel.studio, lowlevel.now) with a 301
      // to the new ones. Per environment, read at runtime like the rest.
      LEGACY_HOST_REDIRECTS: envField.boolean({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // The studio on its own host (`app.aerset.com`, `app.aerset.app`) and the
      // marketing on the apex. Per environment, read at runtime like the rest.
      APP_HOST_SPLIT: envField.boolean({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      PLAN_GATES_ENFORCED: envField.boolean({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // The media library's switch (ADR-060, #383). Runtime, like the rest.
      MEDIA_LIBRARY_ENABLED: envField.boolean({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // The storage add-on's switch (F3 of #383). Runtime, like the rest.
      STORAGE_ADDON_ENABLED: envField.boolean({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // The IndexNow ownership key (wave 83). Runtime for the usual reason and
      // for one that is specific: the key is ALSO the NAME of the file that
      // proves we own the host (`pages/[indexnowKey].txt.ts`), so inlined at
      // build time a rotation would cost an image of both clusters instead of a
      // ConfigMap key — and a stale key means Bing marks it invalid, for every
      // host that uses it.
      //
      // Optional, and empty degrades honestly rather than failing: with no key
      // the proof file answers 404 (this site simply has no IndexNow identity
      // yet) and `scripts/indexnow_ping.py` refuses to submit anything. Minting
      // it is an act of the owner — see `docs/decisiones/geo-dossier.md`.
      INDEXNOW_KEY: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // GA4 measurement id. Runtime, and set only by the `pro` overlay: inlined
      // at build time one image would carry it into local and staging too, and
      // our own poking around would land in the same property as real usage.
      ANALYTICS_ID: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
      }),
      // URL de la extensión en la Chrome Web Store. PUBLICADA el 2026-08-06,
      // así que ya tiene id y va como valor por defecto: es información
      // pública y así la tienen los tres entornos sin tocar ningún overlay.
      //
      // Por ID Y NO POR EL ENLACE CON NOMBRE: la tienda construye el slug con
      // el título de la ficha, de modo que renombrarla rompería el enlace
      // largo. Con el id solo, la tienda redirige al que toque.
      //
      // Sigue siendo de runtime para poder apuntarla a otro sitio (o vaciarla,
      // que devuelve la página al estado «todavía no ha salido») sin
      // reconstruir la imagen.
      EXTENSION_URL: envField.string({
        context: 'server',
        access: 'secret',
        optional: true,
        default: 'https://chromewebstore.google.com/detail/hkhcapcdidheajcpibecdnpfhcghgbll',
      }),
    },
  },

  vite: {
    plugins: [tailwindcss()],

    // El tablero del storyboard usa @atlaskit/pragmatic-drag-and-drop, que es
    // CJS y NO declara "exports": sus subrutas son carpetas con un package.json
    // que apunta al dist de arriba. Vite las resuelve; el Node del contenedor
    // no, porque un import de carpeta en ESM es error duro:
    //
    //   ERR_UNSUPPORTED_DIR_IMPORT: Directory import
    //   /app/node_modules/@atlaskit/pragmatic-drag-and-drop/combine
    //
    // Y SOLO SE VE EN PRODUCCION. Con client:load el componente se renderiza
    // TAMBIEN en el servidor, asi que el import se evalua alli; en astro dev lo
    // resuelve Vite y todo va bien, pero en la imagen construida el chunk del
    // servidor hace un import externo de verdad y la pantalla de storyboard de
    // un proyecto responde 500. Paso en produccion el 2026-08-07.
    //
    // noExternal lo mete DENTRO del bundle del servidor, que es donde la
    // resolucion de Vite si funciona. Pasarlo a client:only tambien quitaria el
    // error, pero a cambio de no renderizar nada en el servidor.
    //
    // ## Y desde #147, `noExternal: true`: el servidor se empaqueta ENTERO
    //
    // La imagen de esta app pesaba 759 MB contra los 80-109 MB de las otras
    // cuatro, y el 2026-08-11 eso dejo de ser una cifra fea: el pod se quedo
    // MAS DE UNA HORA en `ContainerCreating` sin un solo error y el despliegue
    // no entro. El nodo estaba sano; era la imagen.
    //
    // Dentro habia 330 MB de `node_modules` contra 14 MB de `dist`, y los
    // grandes eran HERRAMIENTAS DE COMPILACION que no pintan nada sirviendo
    // paginas: `@rolldown/binding` 16 MB, `@esbuild` 10 MB, `lightningcss` en
    // DOS versiones a 8,5 MB, `@shikijs/langs` 8,6 MB. Mas `lucide-react` (35
    // MB de iconos) y `maplibre-gl` (20 MB), que son de navegador y ya viajan
    // compilados en `dist/client`.
    //
    // `pnpm prune --prod` no los quitaba, y no es que estuvieran mal
    // declarados: son dependencias de PRODUCCION de `astro`, que si hace falta
    // para el SSR. O sea que la imagen se llevaba el taller entero porque el
    // servidor importaba el paquete que lo arrastra. Mover `shadcn` a
    // desarrollo —el arreglo evidente— bajo de 759 a 669 MB: un 12%, y el
    // problema seguia igual.
    //
    // Con `noExternal: true` el bundle del servidor se basta solo y la imagen
    // de ejecucion NO copia `node_modules`.
    //
    // ### Lo unico que se quedaria fuera es lo NATIVO, y hoy no hay nada
    //
    // `ssr.external` llevaba `sharp`, porque sus binarios de plataforma
    // (`@img/sharp-libvips-*`) no se pueden meter en un bundle de JavaScript.
    // **Se retira en la oleada 86a**: con `image.service` en passthrough (ver
    // arriba) el bundle del servidor ya no lo importa por ningun camino, asi
    // que declararlo externo era mantener viva la unica linea que hacia
    // plausible que el pod necesitara un modulo nativo. Comprobado sobre el
    // `dist` construido: `rg -l "from ['\"]sharp" dist/server` no encuentra
    // nada y no queda ningun `sharp_*.mjs`.
    //
    // La lista se queda VACIA y declarada, no borrada: una lista vacia afirma
    // «nada nativo» y una ausente no afirma nada. Cualquier cosa que falle al
    // arrancar con ERR_MODULE_NOT_FOUND se anade AQUI y se instala aparte en la
    // imagen; lo que NO se hace es volver a copiar `node_modules` (issue #147).
    ssr: {
      external: [],
    },

    server: {
      // El enrutado por Host es la mitad de este producto — cada tenant tiene
      // su subdominio y los de pago su propio dominio — y el servidor de
      // desarrollo de Vite rechaza con 403 cualquier Host que no reconozca.
      // Sin esto, la unica forma de probar un host de tenant en local es
      // desplegar, que es tanto como no probarlo.
      //
      // Solo afecta a `astro dev`: la imagen de produccion sirve el build
      // compilado y nunca pasa por aqui.
      allowedHosts: [
        '.aerset.com',
        '.aerset.app',
        '.lowlevel.studio',
        '.lowlevel.now',
        '.lowlevel.design',
        '.operator.example.com',
        '.localhost',
      ],
    },
  },
});

// The self-hosted Community image (`scripts/oss/overlay/apps/web/Dockerfile`) is built with
// `AERSET_SELF_HOSTED=1`: its hostname is the operator's, unknown at build time, and its only way
// in is the compose's reverse proxy, which writes `X-Forwarded-*` itself. So `allowedDomains` is
// opened there, after the list above (the one the CLUSTER builds; the variable is unset there, so
// that image is unchanged).
if (process.env.AERSET_SELF_HOSTED === '1' && config.security) {
  config.security.allowedDomains = [{}];
}

export default config;
