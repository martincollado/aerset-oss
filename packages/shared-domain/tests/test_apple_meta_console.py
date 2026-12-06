# SPDX-License-Identifier: AGPL-3.0-or-later
"""The owner's console recipe, crossed with the tree that has to honour it (#228).

`docs/decisiones/apple-meta-consola.md` is not documentation about the code: it
is a list of values that get **typed into a third party's console**, once, by
hand, and then live there. Every one of them has a counterpart here — a return
URL that only works if it is the one Better Auth composes, a published path that
only answers if the Gateway carries it, a Secret key that only arrives if the
manifest asks for it by that name.

**Nothing in this repository fails when one of those pairs stops matching.**
Apple answers a generic `invalid_client`, Meta leaves its *Verify* button grey,
and the button that was supposed to light up simply is not painted. Worse, the
two halves are edited by different hands months apart: a route renamed here, a
`BETTER_AUTH_URL` changed in an overlay there, and the recipe goes on saying what
it said the day it was written.

And there is no rehearsal for this. **Apple admits neither `localhost` nor
HTTP**, and stg resolves to a private IP that Apple cannot reach, so the first
real attempt is production, with the owner in front of a console. That is the
whole reason this file exists: what cannot be tried out has to be checked.

What it pins:

1. **Every address the guide tells the owner to paste exists in this tree**, and
   the classification is exhaustive — an address of a shape nobody taught this
   test about fails instead of passing quietly.
2. **The four Secret keys are the same four the manifests ask for**, `optional`
   in both pods, and `META_CLIENT_SECRET` is ONE key name read by two workloads.
3. **The domain-verification file lands where it is served.** The adapter is the
   one that decides whether a dotted directory is served at all, and it is read
   from the installed package.
4. **Apple's `form_post` survives the round trip**, which does not depend on a
   cookie flag but on Better Auth bouncing that POST to a GET first — measured
   in the installed package, because an upgrade could take it away and the
   symptom would be «no se puede entrar con Apple», in production, on the day
   the credentials are put in.

See `test_login_providers_web.py` for the origin check that lets Apple's POST in
at all, and `test_account_linking.py` for why Meta is not a trusted provider.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
GUIDE = REPO / "docs" / "decisiones" / "apple-meta-consola.md"
WEB = REPO / "apps" / "web"
KUSTOMIZE = REPO / "infra" / "kustomize"
PRO = KUSTOMIZE / "overlays" / "pro" / "kustomization.yaml"
STG = KUSTOMIZE / "overlays" / "stg" / "kustomization.yaml"
WEBHOOK_ROUTE = KUSTOMIZE / "base" / "httproute-webhook.yaml"
PROVIDERS_TS = WEB / "src" / "lib" / "providers.ts"
HOSTS_TS = WEB / "src" / "lib" / "hosts.ts"
API_MAIN = REPO / "apps" / "api" / "src" / "aerset_api" / "main.py"
META_ROUTE = REPO / "apps" / "api" / "src" / "aerset_api" / "routes" / "meta.py"

#: The four values the owner carries from a console to the Secret.
KEYS = ("APPLE_CLIENT_ID", "APPLE_CLIENT_SECRET", "META_CLIENT_ID", "META_CLIENT_SECRET")

#: Apple rejects a `client_secret` whose `exp` is further away than this
#: (better-auth.com/docs/authentication/apple, and Apple's own documentation).
#: Six months in seconds.
APPLE_MAX_SECRET_LIFETIME = 15_777_000


_BRANDS = "(?:aerset|lowlevel)"  # rename_aerset: keep (old domains in the guide)


def _read(path: Path) -> str:
    if not path.is_file():
        pytest.skip(f"no está {path}")
    return path.read_text(encoding="utf-8")


def _overlay_origins(key: str) -> dict[str, str]:
    """`{environment: <key>}` read from the FIRST assignment in each overlay.

    The first one is the web's ConfigMap (`aerset-config`); the panel's
    `BETTER_AUTH_URL` comes later in the same file and is another application.
    """
    origins = {}
    for environment, overlay in (("pro", PRO), ("stg", STG)):
        found = re.search(rf"^\s*-\s*{key}=(\S+)\s*$", _read(overlay), re.M)
        assert found, f"no está `{key}` en el overlay de {environment}"
        origins[environment] = found.group(1).rstrip("/")
    return origins


def _platform_origins() -> dict[str, str]:
    """`{environment: BETTER_AUTH_URL}` — the origins where a session exists.

    They are taken from the overlays and not written here because they are the
    same values Better Auth composes its callback with: with the origin written
    twice, what breaks is precisely the pair this file exists to keep together.

    **The guide names both**, and that is the point since it stopped being true
    that stg could not be reached from outside: the whole recipe is rehearsed
    against stg before production is touched. What it may NOT name is a third
    host — a copied-and-pasted address from an old environment is a Return URL
    registered with Apple that answers nobody.

    Since `APP_HOST_SPLIT` this is the STUDIO host (`app.`), not the apex: the
    callbacks hang from here and nowhere else.
    """
    return _overlay_origins("BETTER_AUTH_URL")


def _site_origins() -> dict[str, str]:
    """`{environment: PUBLIC_SITE_URL}` — the apex, where the public pages live.

    The legal pages a console links to and the Meta deletion callback (the API,
    published by `httproute-webhook.yaml` on the apex) hang from here.
    """
    return _overlay_origins("PUBLIC_SITE_URL")


def _studio_host_origins() -> set[str]:
    """`https://app.<zone>` for each environment's apex that can split (`STUDIO_HOST_ZONES`).

    An environment turns `APP_HOST_SPLIT` on in its overlay only AFTER its image
    carries the code, so for a while its `BETTER_AUTH_URL` is still the apex and
    the guide has to name BOTH returns: the one Better Auth composes today and
    the one it will compose once the switch is on. The second is registered
    ahead of time, and it may only be the `app.` of one of our own apexes.
    """
    zones = re.search(r"STUDIO_HOST_ZONES = \[(.+?)\] as const", _read(HOSTS_TS), re.S)
    assert zones, "`STUDIO_HOST_ZONES` ha cambiado de forma en hosts.ts"
    splittable = set(re.findall(r"'([\w.-]+)'", zones.group(1)))
    return {
        f"https://app.{origin.removeprefix('https://')}"
        for origin in _site_origins().values()
        if origin.removeprefix("https://") in splittable
    }


def _guide_urls() -> list[str]:
    """Every address of OURS the guide names, with its query dropped.

    Any host under a zone of ours, old or new. **It used to match only
    `https://aerset.…`**, so when the guide moved to `aerset.com` (#317) it
    found NOTHING and the test below passed on an empty list — the vacuity this
    repository keeps paying for. The test now also demands the callbacks it
    expects to find.
    """
    urls = re.findall(r"https://(?:[a-z0-9-]+\.)*" + _BRANDS + r"\.[a-z]+[^\s`)*]*", _read(GUIDE))
    return sorted({url.split("?")[0].rstrip(".,") for url in urls})


def _webhook_rules() -> list[dict]:
    documents = list(yaml.safe_load_all(_read(WEBHOOK_ROUTE)))
    routes = [d for d in documents if isinstance(d, dict) and d.get("kind") == "HTTPRoute"]
    assert routes, "no hay ningún HTTPRoute en httproute-webhook.yaml"
    return list(routes[0]["spec"]["rules"])


def _published_paths() -> dict[str, str]:
    """`{path published to the internet: path the API answers on}`."""
    published = {}
    for rule in _webhook_rules():
        matches = [m["path"]["value"] for m in rule["matches"] if m["path"]["type"] == "Exact"]
        rewrites = [
            f["urlRewrite"]["path"]["replaceFullPath"]
            for f in rule.get("filters", [])
            if f["type"] == "URLRewrite"
        ]
        assert len(matches) == 1 and len(rewrites) == 1, (
            "una regla del HTTPRoute ha dejado de ser «un `Exact` y una reescritura»; "
            "la URL registrada en la consola de un tercero depende de esa forma"
        )
        published[matches[0]] = rewrites[0]
    return published


def _optional_secret_keys() -> dict[str, set[str]]:
    """`{workload: keys it takes from `aerset-secrets` with `optional: true`}`."""
    if not KUSTOMIZE.is_dir():
        pytest.skip(f"no están los manifiestos en {KUSTOMIZE}")
    found: dict[str, set[str]] = {}
    for file in sorted(KUSTOMIZE.rglob("*.yaml")):
        try:
            documents = list(yaml.safe_load_all(file.read_text(encoding="utf-8")))
        except yaml.YAMLError:
            continue
        for doc in documents:
            if not isinstance(doc, dict) or doc.get("kind") != "Deployment":
                continue
            name = doc["metadata"]["name"]
            containers = doc["spec"]["template"]["spec"].get("containers") or []
            for container in containers:
                for entry in container.get("env") or []:
                    ref = (entry.get("valueFrom") or {}).get("secretKeyRef") or {}
                    if ref.get("optional") and ref.get("name") == "aerset-secrets":
                        found.setdefault(name, set()).add(ref["key"])
    return found


class TestTheAddressesTheOwnerPastes:
    """Each one is typed into somebody else's console and then forgotten."""

    def test_every_address_of_ours_in_the_guide_exists_in_this_tree(self) -> None:
        """And it is EXHAUSTIVE, which is half the value.

        Every address of ours the guide names has to resolve to something in
        this tree —a provider Better Auth registers, a path the Gateway
        publishes, a directory `public/` serves, or a page— so an address added
        to the guide and answered by nobody fails here instead of failing in
        front of the owner with a console open. The guide grows —a new console,
        a new callback— and what cannot happen is that it grows an address
        nobody checked.
        """
        auth_origins = set(_platform_origins().values())
        site_origins = set(_site_origins().values())
        # The studio host a split environment moves its session to: a callback
        # may hang from it before the overlay flips (see `_studio_host_origins`).
        return_origins = auth_origins | _studio_host_origins()
        providers = re.search(r"PROVIDERS = \[(.+?)\] as const", _read(PROVIDERS_TS), re.S)
        assert providers, "`PROVIDERS` ha cambiado de forma en providers.ts"
        known_providers = set(re.findall(r"'(\w+)'", providers.group(1)))
        published = _published_paths()

        urls = _guide_urls()
        # Not vacuous: the Return URL Apple keeps has to be the one Better Auth
        # composes, in BOTH environments, or this loop proves nothing.
        for origin in sorted(auth_origins):
            assert f"{origin}/api/auth/callback/apple" in urls, (
                f"la guía no manda registrar {origin}/api/auth/callback/apple, que es la "
                "vuelta que Better Auth compone con el `BETTER_AUTH_URL` de ese overlay: "
                "Apple contestaría `invalid_client` a la que tenga registrada"
            )

        for url in urls:
            origin = next(
                (o for o in return_origins | site_origins if url == o or url.startswith(f"{o}/")),
                None,
            )
            assert origin, (
                f"{url} no cuelga de ninguno de los orígenes del producto: ni de los "
                f"`BETTER_AUTH_URL` ({sorted(auth_origins)}), donde vive la sesión, ni de "
                f"los `PUBLIC_SITE_URL` ({sorted(site_origins)}), donde vive el sitio"
            )
            path = url[len(origin) :]
            if not path:
                # The origin itself, named in prose: it is one of ours, which is
                # everything there is to check about it.
                continue

            callback = re.fullmatch(r"/api/auth/callback/(\w+)", path)
            if callback:
                assert origin in return_origins, (
                    f"la guía manda registrar {url}, y una vuelta de OAuth solo puede "
                    f"colgar de un `BETTER_AUTH_URL` ({sorted(return_origins)}): es de ahí "
                    "de donde Better Auth compone el `redirect_uri`, y cualquier otra "
                    "da `redirect_uri_mismatch` o `invalid_client`"
                )
                assert callback.group(1) in known_providers, (
                    f"la guía manda registrar {url} y `{callback.group(1)}` no es un "
                    "proveedor de `lib/providers.ts`: esa vuelta la contestaría un 404"
                )
                continue

            if path.startswith("/services/"):
                assert origin in site_origins, (
                    f"la guía manda registrar {url}, y los paths de `/services/` los "
                    "publica `httproute-webhook.yaml` en el ápex (`PUBLIC_SITE_URL`), "
                    "no en el host del estudio"
                )
                assert path in published, (
                    f"la guía manda registrar {url} y el Gateway no publica ese path "
                    f"({sorted(published)}). Una URL registrada en la consola de un "
                    "tercero y no publicada aquí es un endpoint que contesta 404 a quien "
                    "no vuelve a mirar"
                )
                continue

            if path.startswith("/.well-known/"):
                # The file itself is Apple's and arrives later; what has to
                # exist is the directory it is dropped into, which is what makes
                # it come out served at that exact address.
                assert (WEB / "public" / ".well-known").is_dir(), (
                    f"la guía manda comprobar {url} y no existe "
                    "`apps/web/public/.well-known/`, que es lo que sale servido en esa "
                    "dirección"
                )
                continue

            page = WEB / "src" / "pages"
            candidates = (
                page / f"{path.lstrip('/')}.astro",
                page / path.lstrip("/") / "index.astro",
            )
            assert any(c.is_file() for c in candidates), (
                f"la guía manda dar {url} a un tercero —o comprobarlo— y no hay página "
                f"que lo conteste ({[c.name for c in candidates]}). Meta rechaza una app "
                "cuya política de privacidad no carga"
            )

    def test_the_deletion_callback_is_published_and_lands_on_the_route(self) -> None:
        """Meta's URL, from its console to the function that answers it.

        Three files have to agree and no two of them are edited together: the
        guide, the `Exact` of the Gateway and the path the API mounts.
        """
        published = _published_paths()
        deletion = [p for p in published if p.endswith("/meta/data-deletion")]
        assert len(deletion) == 1, (
            f"el callback de borrado de Meta no está publicado una sola vez: {published}"
        )

        answered = published[deletion[0]]
        prefix = re.search(r"include_router\(meta\.router,\s*prefix=\"([^\"]+)\"", _read(API_MAIN))
        assert prefix, "`meta.router` ya no se monta en main.py"
        route = re.search(r"@router\.post\(\"([^\"]+)\"", _read(META_ROUTE))
        assert route, "`routes/meta.py` ya no declara su POST"
        assert answered == prefix.group(1) + route.group(1), (
            f"el Gateway reescribe a {answered} y la API contesta en "
            f"{prefix.group(1)}{route.group(1)}. Meta recibiría un 404 y lo leería como "
            "«esta app no atiende el borrado de datos»"
        )

    def test_the_guide_signs_apples_secret_for_less_than_apple_allows(self) -> None:
        """The command that signs the JWT, and Apple's ceiling.

        Six months is not a convention here: Apple rejects any `client_secret`
        with a longer life, and what it answers then is a generic `invalid_code`
        that looks like a failure of Apple's. Somebody widening the window in the
        guide to save themselves a rotation would be writing an outage.
        """
        found = re.search(r"now \+ (\d+) \* 24 \* 60 \* 60", _read(GUIDE))
        assert found, "el comando que firma el `client_secret` ha cambiado de forma"
        lifetime = int(found.group(1)) * 24 * 60 * 60
        assert lifetime <= APPLE_MAX_SECRET_LIFETIME, (
            f"la guía firma el JWT para {lifetime} s y Apple rechaza cualquiera por "
            f"encima de {APPLE_MAX_SECRET_LIFETIME} s"
        )


class TestTheFourKeys:
    def test_the_guide_and_the_manifests_name_the_SAME_keys(self) -> None:
        """Written twice —a table for a person, a manifest for the cluster— so
        the only thing that keeps them together is this.

        A key the guide names and nobody reads is a value the owner puts in and
        that changes nothing; one the manifest asks for and the guide does not
        name is a pod that never sees it.
        """
        guide = _read(GUIDE)
        for key in KEYS:
            assert key in guide, f"{key} ya no está en la guía del dueño"
        optional = _optional_secret_keys()
        asked_for = set().union(*optional.values()) if optional else set()
        for key in KEYS:
            assert key in asked_for, (
                f"{key} no lo pide ningún Deployment: ponerlo en el Secret no encendería "
                "nada, y la única señal sería un botón que sigue sin pintarse"
            )

    def test_meta_secret_is_ONE_key_read_by_TWO_pods(self) -> None:
        """The web signs the login with it; the API verifies Meta's HMAC with it.

        Two names for the same secret is how one gets rotated and the other does
        not — and then the login keeps working while the deletion callback starts
        refusing Meta with a 400 nobody looks at.
        """
        optional = _optional_secret_keys()
        readers = {name for name, keys in optional.items() if "META_CLIENT_SECRET" in keys}
        assert readers == {"aerset-web", "aerset-api"}, (
            f"`META_CLIENT_SECRET` lo leen {sorted(readers)}. Son dos pods y una sola "
            "cadena: la web firma el login con ella y la API verifica con ella la firma "
            "del callback de borrado"
        )

    def test_they_are_optional_and_that_is_the_decision(self) -> None:
        """Mandatory, the pod would sit in `CreateContainerConfigError`.

        These four are resolved in a third party's console AFTER this manifest
        exists — Apple's Services ID, Meta's app review — so the only thing that
        lets the tree be deployed before the paperwork is that their absence is
        allowed. What is not allowed is that it be silent: `providers.ts` says
        `proveedor_sin_configurar` on startup.
        """
        web = _optional_secret_keys().get("aerset-web", set())
        for key in KEYS:
            assert key in web, (
                f"{key} ha dejado de ser `optional: true` en el pod de la web: el "
                "despliegue se queda esperando a un trámite de una consola ajena"
            )


class TestTheDomainVerificationFile:
    """The only step of the guide that touches this repository."""

    def test_the_directory_the_guide_names_exists(self) -> None:
        """So that the file is dropped in, not looked for.

        `public/` is published at the root of the site, so the file Apple gives
        has to sit in a dotted directory — the kind a `git` tree does not keep on
        its own and a hurried hand creates in the wrong place.
        """
        assert re.search(r"apps/web/public/\.well-known", _read(GUIDE)), (
            "la guía ha dejado de decir dónde va el fichero de verificación de Apple"
        )
        well_known = WEB / "public" / ".well-known"
        assert well_known.is_dir(), (
            f"no existe {well_known}. La guía manda dejar ahí el "
            "`apple-developer-domain-association.txt`, y un directorio que hay que "
            "inventarse es un fichero colocado en otro sitio"
        )

    def test_the_adapter_still_serves_that_directory(self) -> None:
        """A dotted directory is not served by default, and the adapter decides.

        `send` —what `@astrojs/node` serves static files with— refuses anything
        under a dotted path unless it is told otherwise, and the exception for
        `/.well-known/` lives in the INSTALLED package, not in ours. If an
        upgrade withdrew it, nothing here would fail: Apple's *Verify* would
        simply never turn green, which is not a symptom anybody can trace back
        to a dependency bump.
        """
        serve_static = WEB / "node_modules" / "@astrojs" / "node" / "dist" / "serve-static.js"
        if not serve_static.is_file():
            pytest.skip("no están las dependencias de apps/web instaladas")
        source = serve_static.read_text(encoding="utf-8")
        assert re.search(r'startsWith\("/\.well-known/"\)\s*\?\s*"allow"', source), (
            "el adaptador de Node ya no sirve `/.well-known/`: Apple no podría verificar "
            "el dominio y el botón de «Iniciar sesión con Apple» no llegaría a existir"
        )


class TestApplesFormPost:
    def test_better_auth_bounces_the_form_post_to_a_GET(self) -> None:
        """What makes Apple's return work, and it is NOT a cookie flag.

        Apple hands the login back as a **cross-site POST** (`form_post`, which
        it demands as soon as any scope is asked for). A `SameSite=Lax` cookie
        does NOT travel on a cross-site POST —Lax is top-level navigation with a
        SAFE method— so if the state cookie were read there, every sign-in with
        Apple would die with `state_mismatch`.

        What saves it is that `callbackOAuth` answers the POST with a redirect to
        the same URL as a GET, **before looking at any state**: the browser then
        makes a top-level GET to our own origin and the `Lax` cookie does travel.

        It is read from the installed package because it is not our code and
        because it cannot be rehearsed: Apple admits neither `localhost` nor
        HTTP, so the first time this path runs it is production with the owner in
        front of a console.
        """
        callback = WEB / "node_modules" / "better-auth" / "dist" / "api" / "routes" / "callback.mjs"
        if not callback.is_file():
            pytest.skip("no están las dependencias de apps/web instaladas")
        source = callback.read_text(encoding="utf-8")

        post_branch = source.find('c.method === "POST"')
        state_read = source.find("parseState(c)")
        assert post_branch != -1, (
            "`callbackOAuth` ya no distingue el POST: Apple devuelve el login por "
            "`form_post` y esa rama es la que lo convierte en un GET del mismo sitio"
        )
        assert state_read != -1, "`callbackOAuth` ya no lee el `state`"
        assert post_branch < state_read, (
            "el POST ya no se resuelve ANTES de leer el `state`. La cookie de `state` es "
            "`SameSite=Lax` y no viaja en un POST de sitio cruzado: entrar con Apple "
            "moriría con `state_mismatch` en producción"
        )
        redirect = re.search(r'c\.method === "POST"[\s\S]{0,800}?throw c\.redirect\(', source)
        assert redirect, (
            "la rama del POST ya no redirige. Sin ese rebote, el callback de Apple lee "
            "el `state` en una petición que no lleva cookies"
        )
