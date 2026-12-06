// SPDX-License-Identifier: AGPL-3.0-or-later
// Aerset extension — background service worker.
//
// The content script runs on drones.ses.mir.es, so it cannot reach Aerset
// itself. This worker holds the host_permissions and does the fetching.
//
// It authenticates with a BEARER TOKEN, not the session cookie. The cookie is
// SameSite=Lax and never travels to a cross-site request, so it works in local
// development and would 401 in production — the failure would only show up once
// deployed. The token is granted once through `connect()` below and revocable
// from the studio.

// Lo que ve alguien que la instala desde la Chrome Web Store, asi que es la
// URL publica y no la de desarrollo. Con `http://localhost:3000` aqui, cada
// instalacion nueva llegaba rota y en silencio: el panel aparecia, "Conectar"
// fallaba, y no habia forma de adivinar que el arreglo era abrir un desplegable
// y escribir otra URL.
//
// En la version publicada esto NO es configurable: es la unica URL con la que
// la extension habla. Ver `esDepuracion()`.
//
// Desde la 1.6.0 es el HOST DEL ESTUDIO, `app.aerset.com`, y no el apex. Hasta
// la 1.5.2 era `https://lowlevel.studio`, y el cambio de marca rompio conectar
// sin tocar la lectura: la web deja pasar sin redireccion toda peticion con
// `Authorization: Bearer` (`carriesBearer` en `apps/web/src/lib/hosts.ts`), asi
// que los rodajes se seguian leyendo; pero la pestaña de «Conectar» si sigue la
// 301 a `aerset.com`, y la pagina que entrega el token acababa en un origen que
// ni `externally_connectable` ni el `sender.origin` de abajo aceptaban.
//
// `app.aerset.com` y no `aerset.com` porque el estudio se muda a su propio
// host (APP_HOST_SPLIT): apuntar al apex funcionaria hoy y volveria a romper
// conectar el dia que se encienda la separacion en produccion. Ese host ya
// sirve el estudio con la separacion apagada — es un host de plataforma que
// sirve la misma web —, asi que vale desde ya y no hay que cambiarlo despues.
const DEFAULT_BASE = 'https://app.aerset.com';

/**
 * Bases que una copia de depuracion pudo dejar guardadas y que ya no sirven: los
 * nombres anteriores, que hoy contestan con una 301 a los de Aerset. Con una de
 * ellas en `aersetBase`, «Conectar» abriria una pagina que acaba en otro
 * origen y `onMessageExternal` rechazaria su token como «origen no permitido»,
 * sin que nada en el panel dijera por que.
 */
const RETIRED_BASES = new Set([
  'https://lowlevel.studio',
  'https://www.lowlevel.studio',
  'https://lowlevel.now',
]);

/**
 * Donde guarda el modo depuracion la URL elegida. `content.js` usa el mismo
 * nombre (el panel de depuracion la escribe).
 */
const BASE_KEY = 'aersetBase';

/**
 * Lo unico que hay que migrar al actualizar.
 *
 * El TOKEN no: es la misma credencial para la misma API (`aex_`; las emitidas
 * antes del renombrado del 2026-10-02 con otro prefijo ya no las acepta la API
 * desde el 2026-11-02, decision del dueno), y vale igual contra `app.aerset.com`
 * — la extension nunca guardo la base junto al token. Lo que puede quedar viejo
 * es la base guardada, que solo lee el modo depuracion (en una instalacion de
 * tienda se ignora): se borra si es uno de los nombres retirados; una URL de
 * desarrollo (localhost, stg) es una eleccion de quien depura y se respeta.
 */
chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason !== 'update') return;
  (async () => {
    try {
      const stored = await chrome.storage.sync.get(BASE_KEY);
      const base = stored[BASE_KEY];
      const guardada = typeof base === 'string' ? base.trim().replace(/\/+$/, '') : '';
      if (RETIRED_BASES.has(guardada)) await chrome.storage.sync.remove(BASE_KEY);
    } catch {
      // Sin `storage.sync` no hay nada que migrar.
    }
  })();
});

/**
 * Debug mode — is this an unpacked copy, loaded by whoever develops it?
 *
 * The browser answers, not us and not the user: `installType` is
 * `'development'` only for an extension loaded from a directory with developer
 * mode on ("Cargar descomprimida"), and always `'normal'` for a Chrome Web
 * Store install. There is no setting, flag or storage key that flips it, so a
 * store user cannot turn debug mode on — they would have to download the
 * source and load it themselves, and at that point they already own the code
 * and there is nothing left to protect.
 *
 * The alternative considered was a `DEBUG` constant in a `config.js` rewritten
 * by a packaging script. It was REJECTED because it fails OPEN: the day someone
 * zips the directory by hand — which is exactly how this extension has been
 * packaged so far — the store build ships with the URL editable and nothing in
 * the browser would notice. This check cannot be forgotten: it is computed at
 * runtime from how the extension got installed.
 *
 * `chrome.management.getSelf()` needs NO `management` permission (it and
 * `getPermissionWarningsByManifest` are the two exempt methods), so this adds
 * nothing to the store listing's permission review. Verified against Chrome
 * 151 with no `management` in the manifest.
 *
 * Failing to answer means NOT debug: the restricted build is the safe one.
 */
let modoDepuracion = null;

async function esDepuracion() {
  if (modoDepuracion !== null) return modoDepuracion;
  try {
    const info = await chrome.management.getSelf();
    modoDepuracion = info.installType === 'development';
  } catch {
    modoDepuracion = false;
  }
  return modoDepuracion;
}

/**
 * La URL de Aerset con la que habla la extension.
 *
 * Fuera del modo depuracion devuelve SIEMPRE `DEFAULT_BASE`, sin mirar
 * `chrome.storage`. No es cosmetica: `aersetBase` vive en `storage.sync`, que
 * se replica por la cuenta de Google a todos los Chrome de la persona, asi que
 * un valor de desarrollo escrito en un equipo llegaria a una instalacion de
 * tienda en otro — y ahi mandaria la credencial y las peticiones a un sitio que
 * no es el nuestro, ademas de hacer que `onMessageExternal` rechazara como
 * «origen no permitido» a la propia pagina del estudio.
 */
async function baseUrl() {
  if (!(await esDepuracion())) return DEFAULT_BASE;
  const { [BASE_KEY]: base } = await chrome.storage.sync.get(BASE_KEY);
  return (base || DEFAULT_BASE).replace(/\/+$/, '');
}

/**
 * La página de Aerset nos habla directamente.
 *
 * `externally_connectable` en el manifiesto ya limita quién puede: solo
 * https://app.aerset.com. El origen se comprueba igualmente porque la copia de
 * desarrollo añade localhost o stg a esa lista, y ahí sí conviene ser explícito
 * sobre de dónde se acepta una credencial.
 */
chrome.runtime.onMessageExternal.addListener((msg, sender, sendResponse) => {
  // `return true` y no un listener `async`: Chrome cierra el canal en cuanto el
  // listener vuelve salvo que devuelva exactamente `true`, y una promesa no lo
  // es. Aquí ya hay más de un `await` por delante —`chrome.management` primero—
  // así que la respuesta llega después de que el canal se habría cerrado.
  (async () => {
    const permitido = await baseUrl();
    if (sender.origin !== permitido) {
      sendResponse({ ok: false, error: 'origen no permitido' });
      return;
    }
    if (!msg || msg.type !== 'll-token' || typeof msg.token !== 'string' || !msg.token) {
      sendResponse({ ok: false, error: 'mensaje sin token' });
      return;
    }
    // Guardar es TODO lo que hay que hacer. El panel del formulario no se entera
    // por una respuesta que le llegue de vuelta —esa la puede perder— sino por
    // `chrome.storage.onChanged`, que Chrome entrega a cada pestaña donde el
    // panel esté vivo, incluidas las que no pidieron nada.
    await chrome.storage.local.set({ token: msg.token });
    sendResponse({ ok: true });
  })();
  return true;
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === 'll-get') {
    (async () => {
      try {
        // `local`, NO `sync`: sync replica el valor por la cuenta de Google del
        // usuario y a todos sus Chrome. Esto es una credencial portadora que da
        // lectura a los datos de un tenant, y no tiene por que salir del equipo
        // donde se concedio. El precio es autorizar una vez por equipo, que es
        // un clic, y a cambio revocar desde el studio deja de competir con una
        // copia dormida en otro portatil.
        const { token } = await chrome.storage.local.get('token');
        if (!token) {
          sendResponse({ ok: false, error: 'noauth' });
          return;
        }
        const url = (await baseUrl()) + msg.path;
        const res = await fetch(url, {
          headers: { Authorization: `Bearer ${token}` },
          redirect: 'follow',
          // `no-store` is belt and braces, not the fix for anything measured:
          // Aerset sends these answers with no `Cache-Control`, no `ETag` and
          // no `Last-Modified` (checked against production on 2026-08-07), so
          // there is nothing for the HTTP cache to reuse today. But the panel
          // now re-reads the list to SHOW CHANGES, and the day someone adds a
          // caching header to an Astro endpoint the extension would go back to
          // showing a stale list with no error anywhere.
          cache: 'no-store',
        });
        // A login redirect (or an HTML page) means "not authenticated".
        const ct = res.headers.get('content-type') || '';
        if (!ct.includes('application/json')) {
          sendResponse({ ok: false, status: res.status, error: 'auth' });
          return;
        }
        const cuerpo = await res.json();
        if (!res.ok) {
          // Un fallo en JSON trae MOTIVO, y el motivo se enseña. Aerset
          // distingue «la credencial ya no vale» de «esta cuenta no está en la
          // beta», y decirle «vuelve a conectar» a lo segundo manda a alguien a
          // repetir para siempre algo que nunca va a funcionar.
          sendResponse({
            ok: false,
            status: res.status,
            error: 'auth',
            detalle: typeof cuerpo?.error === 'string' ? cuerpo.error : null,
          });
          return;
        }
        sendResponse({ ok: true, status: res.status, data: cuerpo });
      } catch (e) {
        sendResponse({ ok: false, status: 0, error: String(e) });
      }
    })();
    return true; // keep the message channel open for the async response
  }

  // El panel pregunta en qué modo está para decidir si enseña el campo de URL.
  if (msg && msg.type === 'll-mode') {
    (async () => {
      sendResponse({ ok: true, debug: await esDepuracion(), base: await baseUrl() });
    })();
    return true;
  }

  if (msg && msg.type === 'll-connect') {
    (async () => {
      try {
        // Se abre Aerset en una PESTAÑA NORMAL y la propia página entrega el
        // token por `onMessageExternal`.
        //
        // Antes esto usaba `chrome.identity.launchWebAuthFlow`, y ahí estaba el
        // fallo: esa ventana NO comparte la sesión del navegador, así que
        // obligaba a repetir el login de Google dentro de ella. Cuando eso no
        // salía —y con Google a menudo no sale— la ventana se cerraba sin
        // llegar al redirect y Chrome informaba «The user did not approve
        // access»: un mensaje que culpa a quien lo lee y era cosa nuestra.
        //
        // En una pestaña de verdad la sesión ya está puesta: no hay segundo
        // login, no hay ventana rara, y el usuario ve dónde está.
        //
        // Se responde EN CUANTO se abre la pestaña, sin esperar al token. Antes
        // este canal se quedaba abierto hasta tres minutos aguantando la
        // promesa de la entrega, y de ahí salían dos fallos: quien tardaba más
        // —porque tenía que iniciar sesión— veía «no se autorizó a tiempo»
        // aunque después autorizara bien, y quien autorizaba desde el menú del
        // studio, sin pasar por este botón, no era esperado por nadie. En los
        // dos casos el token acababa guardado y el panel seguía diciendo «sin
        // conectar». Ahora quien avisa al panel es `chrome.storage.onChanged`.
        const base = await baseUrl();
        await chrome.tabs.create({ url: `${base}/studio/extension?conectar=1` });
        sendResponse({ ok: true });
      } catch (e) {
        sendResponse({ ok: false, error: String(e) });
      }
    })();
    return true;
  }

  return false;
});
