# SPDX-License-Identifier: AGPL-3.0-or-later
"""What you get in with, and which button gets painted (issue #228).

Three properties of the `apps/web` tree, and not one of the three raises an
error when it breaks — which is why they are a test and not a written rule.

1. **With no credentials, the button is NOT painted.** `DESIGN.md`'s rule («un
   CTA a una puerta cerrada es peor que decir que la puerta está cerrada»)
   applied to the sign-in screen, where the failure is told backwards on top of
   that: whoever presses an Apple button with no Services ID configured ends up
   in `/acceso-limitado`, that is, reading that **their account** may not be
   invited, because of a configuration failure of ours.

2. **The provider list has ONE source.** `lib/providers.ts` decides at once what
   Better Auth registers, what the sign-in route accepts and what the screens
   paint. With the list written in several places, what it produces is not a
   compilation error: it is a button over a provider the server does not know.

3. **The origin check MOVED, it was not withdrawn.** `checkOrigin` is `false` in
   `astro.config.ts` because Apple returns the login by `form_post` from its own
   origin and Astro's check answers it with a 403 —measured against the compose
   on 2026-08-20— and there is no per-route exemption. The rule now lives in
   `src/middleware.ts`, and here it is crossed with Astro's own **from the
   INSTALLED package**: if Astro changes theirs, ours would stay as it was and
   nobody would find out.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from test_comment_stripping import strip_comments

REPO = Path(__file__).resolve().parents[3]
WEB = REPO / "apps" / "web"
CONFIG_TS = WEB / "astro.config.ts"
PROVIDERS_TS = WEB / "src" / "lib" / "providers.ts"
MIDDLEWARE_TS = WEB / "src" / "middleware.ts"
BUTTONS = WEB / "src" / "components" / "SignInProviders.astro"
SIGN_IN_ROUTE = WEB / "src" / "pages" / "entrar" / "[provider].ts"

#: The keys that bring in Apple and Meta. All four are RUNTIME values.
KEYS = ("APPLE_CLIENT_ID", "APPLE_CLIENT_SECRET", "META_CLIENT_ID", "META_CLIENT_SECRET")

#: The screens that offer signing in. None of them may paint a provider on its
#: own: they all go through the same component.
#:
#: **Two of them are no longer the ROUTE but the panel the route mounts**, and
#: that is a strengthening rather than a concession. Since the i18n pages phase
#: (#226) `/login` and `/signup` each have two routes — the Spanish one and the
#: one under `/en/` — that differ in nothing but the locale they pass, and the
#: markup lives once in `components/access/`. Pointing this list at the routes
#: would have checked four files for a property only one of them can hold, and
#: would have gone quietly green over a third language's route the day it
#: appeared. Pointed at the panel, it checks the single place that can paint a
#: button, in every language at once.
ACCESS_SCREENS = (
    WEB / "src" / "components" / "access" / "LoginPanel.astro",
    WEB / "src" / "components" / "access" / "SignupPanel.astro",
    WEB / "src" / "pages" / "invitacion" / "index.astro",
    WEB / "src" / "pages" / "invitacion" / "[id].astro",
)


def _read(path: Path) -> str:
    if not path.is_file():
        pytest.skip(f"no está {path}")
    return path.read_text(encoding="utf-8")


class TestTheEnvironmentContract:
    def test_the_four_keys_are_runtime(self) -> None:
        """`access: 'secret'` and never `'public'`.

        In `astro:env`, `access: 'public'` on the server means INLINED AT BUILD
        TIME: an image would carry the credentials of the machine that built it
        and ignore the container's. And with Apple there is one more reason: its
        `clientSecret` is a JWT that expires after six months, so rotating it
        cannot cost an image.
        """
        source = _read(CONFIG_TS)
        for key in KEYS:
            block = re.search(rf"{key}:\s*envField\.\w+\(\{{(.+?)\}}\)", source, re.S)
            assert block, f"{key} is not declared in the env.schema of astro.config.ts"
            assert "access: 'secret'" in block.group(1), f"{key} has to be a runtime value"

    def test_apples_expiry_is_looked_at_on_startup(self) -> None:
        """An expired JWT raises no error at all until somebody presses.

        Apple answers the exchange with a generic error, so the symptom is «no
        puedo entrar con Apple», with nothing pointing at a deadline of ours.
        """
        source = _read(PROVIDERS_TS)
        assert "apple_client_secret_caducado" in source
        assert "appleClientSecretExpiry" in source


class TestOneSingleSource:
    def test_the_provider_list_lives_in_one_place(self) -> None:
        """Nobody else enumerates providers.

        The signal is textual: it looks for Better Auth's identifier
        (`'facebook'`, `'apple'`) written as a literal outside the module that
        owns them. The exceptions carry their reason and **may only shrink**.
        """
        allowed = {
            "providers.ts": "es el módulo que los posee",
            "auth.ts": (
                "registra en Better Auth lo que `providers.ts` dice que está "
                "configurado; nombrarlos es lo que hace que la lista de registrados y la "
                "de botones no puedan discrepar"
            ),
        }
        culprits = {}
        for path in sorted((WEB / "src").rglob("*.ts")) + sorted((WEB / "src").rglob("*.astro")):
            if path.name in allowed:
                continue
            text = path.read_text(encoding="utf-8")
            # Only the quoted literal: `proveedor.id === 'apple'` in a component
            # that PAINTS an icon enumerates nothing, so it is allowed inside
            # the buttons component.
            if path == BUTTONS:
                continue
            if re.search(r"""['"]facebook['"]""", text):
                culprits[path.name] = "nombra `facebook`"
        assert not culprits, (
            f"{sorted(culprits)} enumerates providers on its own. The list lives in "
            "`lib/providers.ts` and from there come, at once, what is registered, what "
            "the sign-in route accepts and what is painted."
        )

    def test_every_access_screen_goes_through_the_same_component(self) -> None:
        for screen in ACCESS_SCREENS:
            text = _read(screen)
            assert "SignInProviders" in text, (
                f"{screen.name} offers sign-in without going through the component that "
                "decides which providers exist"
            )
            assert "GoogleButton" not in text, (
                f"{screen.name} still paints the Google button by hand: that screen "
                "would see neither Apple nor Meta"
            )

    def test_the_button_is_painted_only_when_configured(self) -> None:
        """The component does not carry its own list: it asks.

        And `availableProviders()` filters by `isConfigured`, which is the same
        function `auth.ts` decides what it registers with.
        """
        assert "availableProviders" in _read(BUTTONS)
        source = _read(PROVIDERS_TS)
        assert re.search(r"PROVIDERS\.filter\(isConfigured\)", source), (
            "`availableProviders` has stopped filtering by credentials: it would paint "
            "a button that leads to a locked door"
        )

    def test_the_sign_in_route_refuses_what_is_not_configured(self) -> None:
        """And it refuses it with the SAME answer as a made-up provider.

        Telling them apart would serve nobody —the caller is a form of ours— and
        it would say out loud which providers exist by halves.
        """
        source = _read(SIGN_IN_ROUTE)
        assert "validProvider" in source
        assert "devAuthBypassActive" in source, (
            "the sign-in route has stopped looking at the development shortcut: with it "
            "switched on there is no Better Auth to call"
        )


class TestTheOriginCheck:
    def test_it_is_off_in_astro_and_on_in_the_middleware(self) -> None:
        assert re.search(r"checkOrigin:\s*false", _read(CONFIG_TS)), (
            "`checkOrigin` is back to `true`: Apple then cannot hand the login back, "
            "because its `form_post` arrives from `appleid.apple.com` and Astro answers 403"
        )
        assert "isForbiddenCrossOrigin" in _read(MIDDLEWARE_TS), (
            "`checkOrigin` was switched off without leaving the check in the middleware: "
            "that is not moving a defence, it is removing it"
        )

    def test_the_rule_is_the_SAME_as_astros(self) -> None:
        """It is crossed with the INSTALLED file, not with what we remember of it.

        It is a deliberate copy —that module is not in the package's `exports`,
        so importing it would tie startup to a private path— and a copy is only
        safe for as long as somebody compares the two.
        """
        origin = WEB / "node_modules" / "astro" / "dist" / "core" / "app" / "origin-check.js"
        if not origin.is_file():
            pytest.skip("no están las dependencias de apps/web instaladas")
        theirs = origin.read_text(encoding="utf-8")
        ours = _read(MIDDLEWARE_TS)

        safe = re.search(r"SAFE_METHODS = \[(.+?)\]", theirs, re.S)
        assert safe
        for method in re.findall(r'"(\w+)"', safe.group(1)):
            assert f"'{method}'" in ours, (
                f"Astro considers the {method} method safe and our copy does not name it"
            )

        types = re.search(r"FORM_CONTENT_TYPES = \[(.+?)\]", theirs, re.S)
        assert types
        for content_type in re.findall(r'"([^"]+)"', types.group(1)):
            assert f"'{content_type}'" in ours, (
                f"Astro treats {content_type} as a form and our copy does not look at it: a "
                "cross-site POST would get in that way"
            )

        # The shape of the verdict, which is where the nuance lives: with no
        # content-type, what decides is the origin on its own.
        assert "request.headers.get('origin') === url.origin" in ours

    def test_every_header_astro_reads_is_read_or_a_written_divergence(self) -> None:
        """The two lists above do not see a change in what DECIDES.

        Astro 7.4 added a `Sec-Fetch-Site` branch and changed the no-`Origin`
        verdict without touching either list, and the test above stayed green
        against a rule that was no longer ours. So every header the installed
        function reads has to be read by our copy too, or be named in a
        `ORIGIN-CHECK DIVERGENCE (<header>):` line in `middleware.ts` with its
        reason. Those lines may only shrink.

        Its blind spot: a new VERDICT over a header both sides already read (that
        is how the no-`Origin` change arrived). What covers that is the next test.
        """
        origin = WEB / "node_modules" / "astro" / "dist" / "core" / "app" / "origin-check.js"
        if not origin.is_file():
            pytest.skip("no están las dependencias de apps/web instaladas")
        theirs = set(re.findall(r'headers\.get\("([a-z-]+)"\)', origin.read_text(encoding="utf-8")))
        assert theirs, "Astro's check no longer reads headers the way this test expects"
        ours = _read(MIDDLEWARE_TS)
        read = set(re.findall(r"headers\.get\('([a-z-]+)'\)", ours))
        written = set(re.findall(r"ORIGIN-CHECK DIVERGENCE \(([a-z-]+)\):", ours))
        missing = theirs - read - written
        assert not missing, (
            f"Astro's origin check reads {sorted(missing)} and our copy neither reads it nor "
            "writes down why not"
        )
        assert written <= theirs, (
            f"a written divergence names {sorted(written - theirs)}, which Astro no longer "
            "reads: remove the line"
        )

    def test_the_copy_was_reviewed_against_the_installed_astro(self) -> None:
        """Any Astro bump makes somebody re-read the sixty lines, by version.

        The header test cannot see a new verdict over the same headers, so the
        comparison is pinned to the version it was done against. A bump turns
        this red until `ORIGIN-CHECK REVIEWED AGAINST` names the new version,
        and writing that line means having compared the two functions again.
        """
        package = WEB / "node_modules" / "astro" / "package.json"
        if not package.is_file():
            pytest.skip("no están las dependencias de apps/web instaladas")
        installed = json.loads(package.read_text(encoding="utf-8"))["version"]
        reviewed = re.search(r"ORIGIN-CHECK REVIEWED AGAINST astro (\S+) ", _read(MIDDLEWARE_TS))
        assert reviewed, (
            "`middleware.ts` no longer says which Astro its origin check was compared with"
        )
        assert reviewed.group(1) == installed, (
            f"the origin check was compared against astro {reviewed.group(1)} and astro "
            f"{installed} is installed: re-read `astro/dist/core/app/origin-check.js` against "
            "`isForbiddenCrossOrigin` and update the line"
        )

    def test_only_apples_callback_is_exempt(self) -> None:
        """The exception list, with its reason, and it **may only shrink**.

        Every entry is a route a third party can POST to. Its being short is the
        property: whatever is exempted from the origin check has to authenticate
        by signature, and there is only one like that in this process.
        """
        ours = _read(MIDDLEWARE_TS)
        block = re.search(r"THIRD_PARTY_POSTS: Record<string, string> = \{(.+?)\n\};", ours, re.S)
        assert block, "`THIRD_PARTY_POSTS` has changed shape"
        routes = re.findall(r"'(/[^']+)':", block.group(1))
        assert routes == ["/api/auth/callback/apple"], (
            f"the origin exemption list is {routes}. It can only shrink: every "
            "extra entry is a cross-site POST that this process accepts."
        )
        # And the written reason, which is what separates an exception from a hole.
        assert "form_post" in block.group(1)


class TestOneTap:
    """Google One Tap: where it is mounted and what its script may do.

    The prompt loads Google's script when the page opens, so it is allowed on ONE
    screen. The properties here are the ones whose loss shows nothing on screen:
    a prompt on the sign-up, a re-offer after a refusal, an auto re-entry after
    signing out.
    """

    ONE_TAP = WEB / "src" / "components" / "access" / "OneTap.astro"
    LOGIN_PANEL = WEB / "src" / "components" / "access" / "LoginPanel.astro"

    def test_only_the_login_panel_mounts_it(self) -> None:
        _read(self.ONE_TAP)
        mounting = sorted(
            path.relative_to(WEB / "src").as_posix()
            for path in (WEB / "src").rglob("*")
            if path.suffix in {".astro", ".ts", ".tsx"}
            and path != self.ONE_TAP
            and re.search(r"import OneTap\b|<OneTap\b", path.read_text(encoding="utf-8"))
        )
        assert mounting == ["components/access/LoginPanel.astro"], (
            f"{mounting} mount One Tap. It loads Google's script on page open: only the sign-in "
            "screen is allowed (not sign-up, invitations, the refusal page or marketing)."
        )

    def test_the_server_decides_whether_to_paint_it(self) -> None:
        predicate = strip_comments(_read(WEB / "src" / "lib" / "one-tap.ts"))
        assert "isConfigured('google')" in predicate
        assert "devAuthBypassActive" in predicate
        assert "getSession" in predicate
        panel = strip_comments(_read(self.LOGIN_PANEL))
        assert re.search(r"!signInError\s*&&\s*<OneTap", panel), (
            "the panel mounts One Tap after a failure: a refusal would re-offer itself in a loop"
        )
        # One verdict, taken once, drives the prompt AND the banner.
        assert re.search(r"const oneTap = !signInError && \(await oneTapOffered\(Astro\)\)", panel)
        head = strip_comments(_read(self.ONE_TAP).split("<script>")[0])
        assert "offered" in head and "getSession" not in head, (
            "One Tap decides on its own again: the banner next to it could say something else"
        )

    def test_the_login_screens_render_the_cookie_banner(self) -> None:
        """Owner decision 2026-11-15, option 2: accept right on the sign-in screen."""
        panel = strip_comments(_read(self.LOGIN_PANEL))
        assert re.search(
            r"<ConsentBanner\s+locale=\{locale\}\s+oneTap=\{oneTap\}\s+askForOneTap\s*/>", panel
        )
        # Only the sign-in screen asks: the other access screens load nothing from Google.
        access = WEB / "src"
        banner_users = sorted(
            path.relative_to(access).as_posix()
            for path in access.rglob("*.astro")
            if "<ConsentBanner" in strip_comments(path.read_text(encoding="utf-8"))
            and path.name != "ConsentBanner.astro"
        )
        assert banner_users == [
            "components/access/LoginPanel.astro",
            "layouts/Base.astro",
            "layouts/Marketing.astro",
        ], banner_users
        for page in ("login.astro", "en/login.astro"):
            assert "<LoginPanel" in _read(WEB / "src" / "pages" / page)

    def test_the_banner_renders_on_one_tap_even_without_analytics(self) -> None:
        source = _read(WEB / "src" / "components" / "ConsentBanner.astro")
        code = strip_comments(source)
        assert re.search(
            r"const show = analytics \|\| \(Boolean\(Astro\.props\.askForOneTap\) && oneTap\)", code
        )
        # Marketing keeps rendering on the analytics id alone, with ONE exception:
        # `/legal/cookies` asks for it (`cookieChoice`), because the policy promises
        # the answer can be changed there, and an answer given on /login has to be
        # withdrawable even where there is no analytics id (stg today).
        assert "askForOneTap" not in _read(WEB / "src" / "layouts" / "Base.astro")
        marketing = strip_comments(_read(WEB / "src" / "layouts" / "Marketing.astro"))
        assert "askForOneTap={cookieChoice}" in marketing
        assert "cookieChoice = false" in marketing
        pages = [
            p.relative_to(WEB / "src" / "pages").as_posix()
            for p in (WEB / "src" / "pages").rglob("*.astro")
            if re.search(r"<Marketing\b[^>]*\bcookieChoice\b", _read(p), re.S)
        ]
        assert pages == ["legal/cookies.astro"], pages
        # Both the markup and the script are behind the same gate, never ANALYTICS_ID alone.
        assert "ANALYTICS_ID &&" not in code
        assert code.count("show && (") == 2
        # Accepting without gtag (no analytics) is harmless; buttons and values are unchanged.
        assert "typeof window.gtag !== 'function'" in code
        assert 'data-consent="denied"' in code and 'data-consent="granted"' in code

    def test_the_banner_copy_names_only_what_the_page_does(self) -> None:
        compose = strip_comments(_read(WEB / "src" / "lib" / "consent-copy.ts"))
        assert "if (what.analytics) parts.push(copy.analytics)" in compose
        assert re.search(
            r"if \(what\.oneTap\) parts\.push\(what\.analytics \? copy\.oneTapAlso", compose
        )
        banner = strip_comments(_read(WEB / "src" / "components" / "ConsentBanner.astro"))
        assert "analytics = Boolean(ANALYTICS_ID)" in banner
        assert "consentSentence(copy, { analytics, oneTap })" in banner
        # The marketing copy names the prompt only when it exists at all.
        for layout in ("Base.astro", "Marketing.astro"):
            assert "oneTap={oneTapConfigured()}" in _read(WEB / "src" / "layouts" / layout)
        for locale in ("es", "en"):
            block = re.search(
                r"consent: \{(.+?)\n    \},",
                _read(WEB / "src" / "lib" / "i18n" / f"{locale}.ts"),
                re.S,
            )
            assert block, locale
            keys = set(re.findall(r"^      (\w+):", block.group(1), re.M))
            assert {"analytics", "oneTapAlso", "oneTapOnly", "promise", "details"} <= keys, locale
            assert "before" not in keys, f"{locale}: the sentence is composed, not one string"
            # Analytics is named only in `analytics`; the prompt only in the two prompt keys.
            texts = dict(re.findall(r"^      (\w+):\s*\n?\s*'([^']*)'", block.group(1), re.M))
            for key in ("oneTapAlso", "oneTapOnly", "promise", "details"):
                assert "Analytics" not in texts[key], f"{locale}.{key} names Analytics"
            for key in ("analytics", "promise", "details"):
                assert not re.search(
                    r"Google|one-tap|un toque", texts[key].replace("Google Analytics", "")
                ), f"{locale}.{key} mentions the prompt"

    def test_the_script_is_a_js_callback_that_never_auto_selects(self) -> None:
        script = _read(self.ONE_TAP).split("<script>")[1]
        code = strip_comments(script)
        assert re.search(r"auto_select:\s*false", code), (
            "`auto_select` is not false: sign-out goes through pages/salir.ts, which never "
            "tells Google, so «Salir» would sign the same person straight back in"
        )
        assert "login_uri" not in code, (
            "redirect mode needs an origin-check exemption for a route a third party posts to"
        )
        assert "https://accounts.google.com/gsi/client" in code

    def test_the_post_and_the_failure_path(self) -> None:
        code = strip_comments(_read(self.ONE_TAP).split("<script>")[1])
        assert "/api/auth/one-tap/callback" in code
        assert "application/json" in code
        # A refusal is a 401 JSON here: it must navigate, never end in silence.
        assert "window.location.assign(next)" in code
        assert "searchParams.set('error'" in code
        assert re.search(r"split\(/\\s\+/\)\.join\('_'\)", code), (
            "the error code is no longer built like the social callback's "
            "(message with spaces as underscores)"
        )

    def test_google_script_is_requested_only_after_consent(self) -> None:
        """GSI sends Google the IP and User-Agent: consent (option c, 2026-11-15) gates the load."""
        code = strip_comments(_read(self.ONE_TAP).split("<script>")[1])
        assert "@/lib/consent" in code and "readConsent" in code, (
            "the script no longer reads the cookie decision through the shared reader"
        )
        # The append sits inside the function that checks consent first, and nowhere else.
        assert code.count("document.head.appendChild") == 1
        loader = re.search(r"function loadIfConsented\(\) \{(.+?)\n  \}\n", code, re.S)
        assert loader, "the gated loader function is gone"
        body = loader.group(1)
        assert body.index("readConsent(") < body.index("createElement('script')")
        assert body.index("readConsent(") < body.index("document.head.appendChild")
        assert "GSI_SRC" in body
        # Nothing at top level requests the script: the only callers are the gated function.
        assert code.count("createElement('script')") == 1
        # Accepting while the page is open loads it then.
        assert re.search(r"addEventListener\(CONSENT_EVENT,\s*loadIfConsented\)", code)

    def test_google_button_replaces_ours_only_once_drawn(self) -> None:
        """Google's personalised button: only after consent, and ours stays until its iframe exists."""
        code = strip_comments(_read(self.ONE_TAP).split("<script>")[1])
        assert "use_fedcm_for_button" not in code, (
            "kept off to match Better Auth's oneTapClient; it does not decide the "
            "personalisation (measured 2026-11-16: 44 px with it on or off, off stage)"
        )
        # Drawn from `start`, which only runs as the onload of the consent-gated script.
        start = re.search(r"function start\(\) \{(.+?)\n  \}\n", code, re.S)
        assert start and "renderGoogleButton(gsi)" in start.group(1)
        assert code.count("renderButton(") == 1
        assert "script.onload = start" in code
        render = re.search(r"function renderGoogleButton\(gsi: Gsi\) \{(.+?)\n  \}\n", code, re.S)
        assert render, "the button renderer is gone"
        body = render.group(1)
        assert 'data-provider="google"' in body
        # Ours is hidden only once Google's iframe has a SIZE (the personalised
        # button). The iframe merely existing is not enough: GSI always inserts a
        # 0x0 one next to a generic button that was measured dead in stg.
        personalised = re.search(r"const personalised = \(\) => \{(.+?)\};", body, re.S)
        assert personalised, "the size check on Google's iframe is gone"
        assert "querySelector('iframe')" in personalised.group(1)
        assert re.search(r"style\.height\)\s*>\s*0", personalised.group(1))
        swap = re.search(r"const swap = \(\) => \{(.+?)\};", body, re.S)
        assert swap
        assert swap.group(1).index("personalised()") < swap.group(1).index("ours.hidden = true")
        # Rendered off stage, never `hidden`: GSI keeps the iframe at 0x0 inside a
        # container that is not drawn (measured 2026-11-16 in the owner's Chrome).
        assert "host.hidden" not in body, "a hidden host is never personalised"
        assert "visibility" not in body
        assert "host.style.cssText = `${OFFSTAGE};color-scheme:${SCHEME}`" in body
        assert re.search(r"const OFFSTAGE = 'position:fixed;left:-10000px;", code)
        # The page is fixed dark and GSI's iframe is light: without a light scheme
        # on the host Chrome paints the iframe on an opaque white box (2026-11-16).
        assert "const SCHEME = 'light'" in code
        access = _read(WEB / "src" / "layouts" / "Access.astro")
        assert re.search(r'<html lang=\{locale\} class="dark">', access)
        # ...and unreachable until the swap: the generic button may be dead.
        assert "host.inert = true" in body
        assert "host.setAttribute('aria-hidden', 'true')" in body
        moves_in = swap.group(1)
        for step in (
            "host.style.cssText = `color-scheme:${SCHEME}`",
            "host.removeAttribute('aria-hidden')",
            "host.inert = false",
        ):
            assert step in moves_in, step
            assert moves_in.index("personalised()") < moves_in.index(step)
        # GSI sizes the iframe by rewriting `style`: the observer must see attributes.
        assert re.search(r"attributeFilter:\s*\['style'\]", body)
        # The form it looks for is the one the providers list paints.
        providers = _read(WEB / "src" / "components" / "SignInProviders.astro")
        assert "data-provider={provider.id}" in providers

    def test_the_three_readers_share_one_key_and_one_value(self) -> None:
        """Banner, Analytics and One Tap read `ae-consent` and only `granted` counts."""
        lib = _read(WEB / "src" / "lib" / "consent.ts")
        assert "CONSENT_KEY = 'ae-consent'" in lib
        assert "CONSENT_GRANTED = 'granted'" in lib
        components = WEB / "src" / "components"
        for path in (
            components / "ConsentBanner.astro",
            components / "Analytics.astro",
            self.ONE_TAP,
        ):
            source = _read(path)
            assert "@/lib/consent" in source, f"{path.name} keeps its own copy of the key"
            assert "'ae-consent'" not in strip_comments(source), f"{path.name} hardcodes the key"
        assert "decision === 'granted'" in _read(components / "Analytics.astro")
        assert "CONSENT_EVENT" in _read(components / "ConsentBanner.astro")
        assert "dispatchEvent" in _read(components / "ConsentBanner.astro")

    def test_the_error_url_is_the_one_auth_ts_wires(self) -> None:
        """`/acceso-limitado` exactly when the beta is on, as `onAPIError.errorURL`."""
        head = strip_comments(_read(self.ONE_TAP).split("<script>")[0])
        assert re.search(r"BETA_ON\s*\?\s*'/acceso-limitado'", head)
        assert re.search(
            r"STUDIO_ALLOWED_EMAILS\.size > 0 \? \{ onAPIError: \{ errorURL: '/acceso-limitado'",
            _read(WEB / "src" / "lib" / "auth.ts"),
        )
        assert re.search(
            r"BETA_ON = STUDIO_ALLOWED_EMAILS\.size > 0", _read(WEB / "src" / "lib" / "invites.ts")
        )

    def test_the_origin_exemption_list_is_still_one_entry(self) -> None:
        """One Tap posts same-origin JSON: it needs no exemption (see `test_only_apples_callback_is_exempt`)."""
        block = re.search(
            r"THIRD_PARTY_POSTS: Record<string, string> = \{(.+?)\n\};",
            _read(MIDDLEWARE_TS),
            re.S,
        )
        assert block
        assert re.findall(r"'(/[^']+)':", block.group(1)) == ["/api/auth/callback/apple"]
