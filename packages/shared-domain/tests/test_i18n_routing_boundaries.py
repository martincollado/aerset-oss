# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a language prefix may go, and where it may NEVER go (issue #226).

Two foundations of the same shape — both are about which piece of the public
namespace a locale is allowed to occupy — so they are checked together.

## 1 · A language code is a slug, and a slug is a hostname

`de.lowlevel.studio` classifies TODAY as the tenant whose slug is `de`
(`classifyHost` returns `{kind:'tenant-subdomain', slug:'de'}`), and `/de/precios`
is what the path-prefix strategy puts in front of every marketing page. So the
twenty-four ISO 639-1 codes of the EU's official languages are platform names,
and they are reserved in `apps/web/src/lib/reserved-slugs.ts` with their reason.

**Measured on 2026-08-20, and it is the finding**: all twenty-four are ALREADY
unregistrable, and by a rule that says nothing about languages — every ISO 639-1
code is two letters and `MIN_SLUG` is three, so `check('de')` answers `corto`.
The reservation therefore changes not one of today's rejections. It is written
anyway because **a guard that depends on a constant about something else is not a
guard**: the day somebody lowers `MIN_SLUG` to 2 — a perfectly reasonable product
decision, «AG Films» would want `ag` — the twenty-four codes come free in that
same commit, with nothing to say so.

Which of the two name borders this belongs to was a decision and not an
oversight. `test_slug_impersonation.py` describes them: the organisation SLUG
protects a hostname, the community HANDLE protects a signature. A language code
collides with a hostname and with a route prefix, and with nothing under `/u/` —
so it lives in `CURADOS` of the slug side and **not** in the two impersonation
vocabularies that file crosses. It is matched EXACTLY and never by token: `de`,
`it` and `pl` are fragments of ordinary words, so a token rule would reject
`de-films`, `it-drones` and `pl-aereo`, i.e. real companies.

## 2 · The PRIVATE area never carries a locale prefix, and that is fixed here

The dossier measured the trap and left it as a risk (§2.4): `middleware.ts`
decides by PATH PREFIX — `zonaPrivada = path.startsWith('/studio')`, plus
`PLATFORM_ONLY`, `ALLOWED_ON_TENANT_HOST` and the `isPrivateArea()` that picks the
CSP — and **none of them recognises `/xx/…`**. Under a prefix, `/en/studio/…`
would not ask for a session, would not check the closed beta, would not resolve
the role, and would ship with `frame-ancestors 'self'` instead of `'none'`, i.e.
frameable — literally the hole #150 closed in the back office. All of it silent.

The owner's decision 2 is that the language of the studio and of the mails is an
account preference, so **the studio never carries a prefix** and none of those
three problems can exist. This file fixes that decision instead of repairing a
case that must not happen, because normalising the path in the middleware would
make `/en/studio` merely *work* — and a private URL that works in four languages
is four addresses per screen, thirty-eight screens, with nobody to look for them.

**And the mechanism is enumerable, which is what makes this checkable rather than
hopeful.** Astro generates nothing on its own: a route under `/en/…` exists only
if (a) a file exists under `src/pages/en/`, or (b) `i18n.fallback` is declared,
which serves the default locale's route under the prefix. So there are exactly
two doors, both of them in the tree, and both are checked below.

## 3 · A CHOICE may redirect, and it may not reach any of that (wave 81)

The public web grew a language selector, and with it the cookie `ae_lang`: a
person presses «English» and the next visit to a page that HAS an English version
is redirected there (302). That is new and it does not dent rule A6 —
`Accept-Language` still never chooses an address — because the two facts are not
the same kind of fact: a header says how somebody configured a browser years ago
and a cookie exists only because somebody pressed something. The header OFFERS
(a band, painted by the layouts) and the choice REDIRECTS.

**What the redirect may not touch is everything §2 is about, plus two more
lists**, and that fence is checked here rather than described: the session area,
the prefixes allowed on a tenant host (`/p/`, `/api`, `/_`, the assets) and four
named addresses with their reasons. It is DERIVED in `middleware.ts` — the tenant
list is spread in and the private gate is a separate condition — so a fourth
private area or a sixth allowed prefix arrives inside the fence with its own
change, instead of being remembered.

## THE BLIND SPOT

If somebody ever gives the middleware a prefix-aware path, the argument of §2
stops being about safety and becomes about URL count. The test that anchors the
premise (`test_the_private_gate_still_decides_by_raw_prefix`) is what forces this
header to be re-read that day rather than silently outliving its reason.
"""

from __future__ import annotations

import re

import pytest
from test_comment_stripping import ROOT, strip_comments

WEB = ROOT / "apps" / "web"
PAGES = WEB / "src" / "pages"
RESERVED_TS = WEB / "src" / "lib" / "reserved-slugs.ts"
MIDDLEWARE_TS = WEB / "src" / "middleware.ts"
SECURITY_TS = WEB / "src" / "lib" / "security.ts"
I18N_INDEX = WEB / "src" / "lib" / "i18n" / "index.ts"
ASTRO_CONFIG = WEB / "astro.config.ts"

#: The ISO 639-1 codes of the twenty-four official languages of the European
#: Union. Written out rather than derived: there is no list of them in this
#: repository and inventing one from a library would be a dependency for a
#: constant that changes when a treaty does.
EU_LANGUAGE_CODES = frozenset(
    {
        "bg",  # Bulgarian
        "cs",  # Czech
        "da",  # Danish
        "de",  # German
        "el",  # Greek
        "en",  # English
        "es",  # Spanish
        "et",  # Estonian
        "fi",  # Finnish
        "fr",  # French
        "ga",  # Irish
        "hr",  # Croatian
        "hu",  # Hungarian
        "it",  # Italian
        "lt",  # Lithuanian
        "lv",  # Latvian
        "mt",  # Maltese
        "nl",  # Dutch
        "pl",  # Polish
        "pt",  # Portuguese
        "ro",  # Romanian
        "sk",  # Slovak
        "sl",  # Slovene
        "sv",  # Swedish
    }
)

#: The prefixes the middleware treats as the session area. Read from the tree
#: below and cross-checked against `security.ts`, never transcribed.
# `_` too: the deferred sections of a studio screen live under `/_server-islands`
# (issue #297), and a pattern that cannot read that prefix would drop it from
# the crossing below without anything going red.
PRIVATE_PREFIX_PATTERN = re.compile(r"path\.startsWith\('(/[a-z_-]+)'\)")


def _reserved_list(name: str) -> frozenset[str]:
    """The literals of a `const X = [...]` in `reserved-slugs.ts`."""
    text = RESERVED_TS.read_text(encoding="utf-8")
    body = re.search(rf"const {name} = \[(.*?)\];", text, re.S)
    assert body, f"`const {name} = [...]` is no longer in {RESERVED_TS.name}"
    return frozenset(re.findall(r"'([^']+)'", body.group(1)))


def _locale_folders() -> set[str]:
    """Folders under `src/pages/` whose name is a language code."""
    return {
        path.name
        for path in PAGES.iterdir()
        if path.is_dir() and re.fullmatch(r"[a-z]{2}(-[a-z]{2})?", path.name)
    }


# ---------------------------------------------------------------------------
# 1 · The language codes are reserved slugs
# ---------------------------------------------------------------------------


def test_every_eu_language_code_is_a_reserved_slug():
    reserved = _reserved_list("LANGUAGE_CODES")
    missing = sorted(EU_LANGUAGE_CODES - reserved)
    assert not missing, (
        f"{missing} are not reserved in {RESERVED_TS.name}. `de.lowlevel.studio` "
        "classifies as the tenant `de`, and `/de/precios` is where the German "
        "site goes: whoever registers the slug and the language site would be "
        "fighting over the same hostname"
    )
    extra = sorted(reserved - EU_LANGUAGE_CODES)
    assert not extra, (
        f"{extra} are reserved as language codes and are not one of the EU's "
        "twenty-four. If a language outside the Union is being served, add it to "
        "EU_LANGUAGE_CODES with its reason; a reservation nobody can justify is a "
        "name taken from a customer for nothing"
    )


def test_the_reservation_is_wired_into_the_curated_list():
    """A list nothing reads is a list that protects nothing."""
    text = strip_comments(RESERVED_TS.read_text(encoding="utf-8"), lines="line_openers")
    assert re.search(r"\.\.\.LANGUAGE_CODES\.map\(\(s\) => \[s, 'idioma'\] as const\)", text), (
        "LANGUAGE_CODES is no longer folded into CURADOS: the list exists and "
        "`check()` never looks at it"
    )
    # The sentence a person is told lives in the catalogue since #520, in both
    # languages, keyed by the id `check()` reports (`studioRefusals.address.reasons`).
    for name in ("es.ts", "en.ts"):
        catalogue = strip_comments(
            (RESERVED_TS.parents[0] / "i18n" / name).read_text(encoding="utf-8"),
            lines="line_openers",
        )
        start = catalogue.index("studioRefusals: {")
        reasons = catalogue[catalogue.index("reasons: {", start) :]
        reasons = reasons[: reasons.index("\n      },")]
        assert re.search(r"^\s*idioma:\s*'", reasons, re.M), (
            f"the catalogue's `reasons` ({name}) has no `idioma` entry, so a rejection "
            "would come out as the generic «name not available» — which is precisely "
            "what `check()` refuses to do"
        )


def test_the_codes_are_matched_exactly_and_never_by_token():
    """`de-films` is a real company and has to keep being registrable.

    The token rule of `TOKENS_SUPLANTACION` exists for authorities, where a whole
    word never forms part of a real name. A two-letter language code is the
    opposite case, so it belongs in the exact-match list — and the way to check
    that is that it is NOT in either token vocabulary.
    """
    tokens = _reserved_list("TOKENS_SUPLANTACION") | _reserved_list("TOKENS_ROL")
    overlap = sorted(EU_LANGUAGE_CODES & tokens)
    assert not overlap, (
        f"{overlap} are in a TOKEN vocabulary, which splits the slug on hyphens: "
        "that rejects `de-films`, `it-drones` and `pl-aereo`, i.e. real companies. "
        "A language code collides with a hostname, not with an identity"
    )


def test_the_reservation_does_not_lean_on_the_minimum_length():
    """The measurement of the header, kept where somebody will read it.

    Every ISO 639-1 code is two characters and `MIN_SLUG` is three, so today the
    curated entry is DORMANT and changes no rejection. That is fine and it is why
    the entry exists: the day this number moves, the reservation is the only
    thing left standing, and it already is.
    """
    text = RESERVED_TS.read_text(encoding="utf-8")
    minimum = re.search(r"export const MIN_SLUG = (\d+);", text)
    assert minimum, "MIN_SLUG is no longer declared where this file can read it"
    assert all(len(code) == 2 for code in EU_LANGUAGE_CODES)
    assert int(minimum.group(1)) >= 3, (
        "MIN_SLUG has dropped below 3, so the two-letter language codes are now "
        "reachable and the curated list is what stops them. Nothing to fix — read "
        "this test's docstring and confirm the list is still complete"
    )


def test_every_locale_this_site_can_serve_is_reserved():
    """The tie that makes adding a language reserve its name.

    Both directions of «served»: the folders that exist under `src/pages/` and
    the `LOCALES` the catalogue declares. They are not the same list — a locale
    can be declared before its pages exist — and each one alone would miss a case.
    """
    reserved = _reserved_list("LANGUAGE_CODES")
    declared = set(
        re.findall(r"'([a-z]{2}(?:-[a-z]{2})?)'", I18N_INDEX.read_text(encoding="utf-8"))
    )
    declared &= EU_LANGUAGE_CODES | _locale_folders()
    for served in sorted(_locale_folders() | declared):
        assert served in reserved, (
            f"the site can serve `{served}` and that name is not reserved: a "
            f"customer could register the slug `{served}` and own "
            f"`{served}.lowlevel.studio`"
        )


# ---------------------------------------------------------------------------
# 2 · The private area is never under a locale prefix
# ---------------------------------------------------------------------------


def _private_prefixes() -> list[str]:
    """The prefixes the middleware's session gate compares against."""
    source = strip_comments(MIDDLEWARE_TS.read_text(encoding="utf-8"), lines="line_openers")
    gate = re.search(r"const zonaPrivada =([^;]+);", source)
    assert gate, (
        "`zonaPrivada` is no longer declared as one expression in middleware.ts. "
        "Read the header of this file: the whole argument rests on that gate "
        "comparing the RAW path"
    )
    prefixes = PRIVATE_PREFIX_PATTERN.findall(gate.group(1))
    assert prefixes, "the session gate no longer compares any prefix"
    return prefixes


def test_the_two_declarations_of_the_private_area_agree():
    """`middleware.ts` decides who gets IN; `security.ts` decides who may FRAME it.

    They are written apart on purpose — that is in `security.ts`'s own header —
    and until now nothing checked that they say the same thing. A prefix in one
    and not in the other is a screen behind a session gate served with
    `frame-ancestors 'self'`, or the reverse.
    """
    security = strip_comments(SECURITY_TS.read_text(encoding="utf-8"), lines="line_openers")
    declared = re.search(r"const PRIVATE_AREA = \[(.*?)\];", security, re.S)
    assert declared, "PRIVATE_AREA is no longer declared in security.ts"
    framing = sorted(re.findall(r"'([^']+)'", declared.group(1)))
    assert framing == sorted(_private_prefixes()), (
        f"the session gate guards {sorted(_private_prefixes())} and the framing "
        f"policy guards {framing}"
    )


def test_the_private_gate_still_decides_by_raw_prefix():
    """The premise of the whole decision, pinned so it cannot lapse quietly.

    While this is true, `/en/studio` is not merely an ugly URL: it is a screen
    with no session gate and a weaker CSP. If somebody makes the middleware
    prefix-aware, this test is what sends them to the header before they conclude
    the ban is now unnecessary.
    """
    source = strip_comments(MIDDLEWARE_TS.read_text(encoding="utf-8"), lines="line_openers")
    assert "const path = context.url.pathname;" in source, (
        "the middleware no longer compares `context.url.pathname` directly. If the "
        "path is now normalised, re-read the header of this file: the reason for "
        "the ban changes from safety to URL count, and the ban probably stays"
    )


def _private_under_a_locale(routes: list[str], locales: set[str], private: list[str]) -> list[str]:
    """Routes of the form `/<locale><private prefix>…`. Pure, so it can be probed."""
    return [
        route
        for route in routes
        for locale in locales
        for prefix in private
        if route.startswith(f"/{locale}{prefix}")
    ]


def _locale_routes() -> list[str]:
    """Every route a locale folder declares, as a path."""
    routes: list[str] = []
    for locale in _locale_folders():
        for path in sorted((PAGES / locale).rglob("*")):
            if path.suffix not in {".astro", ".ts", ".js", ".md", ".mdx"}:
                continue
            rel = path.relative_to(PAGES).with_suffix("").as_posix()
            routes.append("/" + rel.removesuffix("/index"))
    return routes


def test_no_page_of_the_private_area_lives_under_a_locale_prefix():
    offenders = _private_under_a_locale(_locale_routes(), _locale_folders(), _private_prefixes())
    assert not offenders, (
        f"{offenders} put the session area under a language prefix. "
        "`zonaPrivada` and `isPrivateArea()` compare the RAW path, so those "
        "screens would be served with no session, with no closed-beta check and "
        "with `frame-ancestors 'self'` — silently. The language of the studio is "
        "an account preference (owner's decision 2 of #226), not an address"
    )


def test_the_prefix_probe_bites():
    """The sweep is fired at a synthetic route list rather than at the tree.

    Writing a probe file under `src/pages/` would be writing into a working tree
    four other agents are building from, so the detector is a pure function and
    the probe is its input — which also makes it independent of what happens to
    exist today.
    """
    private = _private_prefixes()
    assert private, "there is nothing to probe with"
    routes = [f"/en{private[0]}", f"/en{private[0]}/ajustes", "/en/extension", "/precios"]
    caught = _private_under_a_locale(routes, {"en"}, private)
    assert caught == [f"/en{private[0]}", f"/en{private[0]}/ajustes"], caught
    assert not _private_under_a_locale(["/en/extension", "/precios"], {"en"}, private)


def test_there_is_no_fallback_locale_because_it_would_create_that_very_route():
    """The SECOND door, and the only other way `/en/studio` can come to exist.

    `test_i18n_skeleton.py` pins the absence of `fallback` too, for a different
    reason — it would publish indexable English URLs holding Spanish copy and
    leave nothing able to count what is really translated. Here the reason is
    harder: `fallback` serves the DEFAULT locale's routes under the prefix, so it
    would mint `/en/studio/**` from the Spanish tree in one line of config,
    without a single file appearing anywhere for the sweep above to find.
    """
    config = strip_comments(ASTRO_CONFIG.read_text(encoding="utf-8"), lines="line_openers")
    block = config.split("i18n:", 1)[-1].split("security:", 1)[0]
    assert "fallback" not in block, (
        "a `fallback` has appeared in the i18n block. It does not only publish "
        "untranslated marketing under a prefix: it publishes the STUDIO there, "
        "past the session gate. Read the header of this file"
    )


@pytest.mark.parametrize("locale", sorted(_locale_folders()))
def test_a_locale_folder_serves_only_marketing(locale: str):
    """The positive half: what a prefixed folder is ALLOWED to hold.

    Checked as well as the ban because the ban only knows the two prefixes that
    are private TODAY. A third private area added tomorrow appears in
    `zonaPrivada` and this catches its pages under a prefix from the other side —
    a locale folder that grows an `api/`, a `p/` or anything not marketing is a
    decision somebody has to write down.
    """
    # Each entry is a MARKETING page that exists in a second language, with the
    # reason it is marketing and not something else. It grows one page per port
    # and it is a list rather than a pattern on purpose: «anything not under
    # `studio/`» would let a locale folder grow an `api/` or a `p/` in silence,
    # and those are the two that cost something.
    allowed = {
        # The skeleton's page (foundations wave).
        "extension",
        # `/en/precios` — the pages phase, first batch. It is the page that
        # closes a sale, it holds no product mock-up and no normative citation,
        # and its numbers come from Stripe and `entitlements.py` in every
        # language. Nothing of the studio is behind it.
        "precios",
        # `/en` — the pages phase, second batch. The home page, and it took the
        # owner's decision of 2026-08-20 to become portable: the hero's studio
        # mock-up is marketing FICTION and not a capture, so its copy translates
        # as a property. What IS a capture — the six `.webp` of `Capacidades` —
        # is untouched, which is the line this entry rests on. Nothing of the
        # studio is served here: the community map is public data from
        # `/api/spots`, the same band the anonymous Spanish page paints.
        "index",
        # `/en/producto` — same batch, and the other decision: the normative
        # passage its assistant section quotes stays in SPANISH, as its authority
        # published it (#218). It lives in `lib/quotations.ts` and never in the
        # catalogue, which is why `test_i18n_frontier.py` is still green over
        # this page. Marketing throughout: three mock-ups and prose.
        "producto",
        # `/en/login` — the pages phase, third batch. It is the far end of the
        # marketing funnel and not the studio: it carries NO session, the
        # session gate does not look at it (`zonaPrivada` guards `/studio` and
        # `/colaboracion`, and this is neither), and it is what the English
        # chrome has been linking to — in Spanish — from every English page
        # since the chrome landed. What it holds is a lead sentence and the
        # provider buttons; what comes AFTER the door is governed by the account
        # preference of migration 0096 and not by this address.
        "login",
        # `/en/signup` — same batch and same reasoning, plus the half only this
        # page has: it is where `Accept-Language` becomes the account's language
        # preference (migration 0096), so an English reader who signs up here is
        # recorded as one. Its `?plan=` still points at the unprefixed
        # `/studio/ajustes`, deliberately.
        "signup",
        # `/en/lista-de-espera` and `/en/lista-de-espera/baja` — the batch that
        # followed the owner signing an English consent sentence on 2026-08-21.
        # Marketing and not the studio: no session, `zonaPrivada` does not look
        # at either of them, and while the beta is closed the waiting list is
        # where `lib/alta.ts` sends EVERY sign-up call to action — so this is
        # the last step of the funnel and not a door into the product.
        #
        # The consent sentence they paint is NOT copy of this folder: it is
        # served by the API, in the language of the route, and frozen into the
        # row. That is what kept these two out for three phases and what let
        # them in today.
        #
        # `/en/lista-de-espera/confirmar` joined them on the owner's OTHER
        # ruling of the same day: the page is served in English with the Van
        # Westendorp study of #176 left in Spanish and labelled. The instrument
        # is still crossed word for word against migration 0073 and still
        # measures what it measured — what came out is the chrome around it.
        "lista-de-espera",
        # `/en/contacto` and `/en/contacto/validar` — same batch, same reasoning
        # and the same served sentence. The contact form has no tick box, so the
        # consent IS the sending, which makes the served sentence carry more and
        # not less. Nothing of the studio is behind either address: whoever
        # writes has no account and no organisation, which is the fourth data
        # frontier `aerset_domain/contacto.py` declares.
        "contacto",
        # `/en/avisos/baja` — the notice mail's unsubscribe (issue #262). It is
        # marketing by the only definition this guard uses: no session,
        # `zonaPrivada` does not look at it, and what identifies whoever opens it
        # is the signed token in the link and nothing else. It exists in English
        # from its first day because the mail that composes it is already written
        # in the READER's language, so a link that dropped them into Spanish to
        # finish would be the half-measure appendix I4.3 exists to close.
        #
        # The page it sends people BACK to —`/studio/cuenta`— carries no prefix,
        # which is the rule this file keeps: the studio's language is the
        # account's and never the address's.
        "avisos",
    }
    served = {
        path.relative_to(PAGES / locale).parts[0].removesuffix(".astro")
        for path in (PAGES / locale).rglob("*")
        if path.is_file()
    }
    unexpected = sorted(served - allowed)
    assert not unexpected, (
        f"`/{locale}/` now serves {unexpected}. Only marketing goes under a "
        "language prefix: the studio's language is the person's, a portfolio's is "
        "the tenant's, and a legal page is signed by whoever would sign the "
        "translation. Widen `allowed` here with the reason, or move the page"
    )


# ---------------------------------------------------------------------------
# 3 · The language CHOICE, and the fence around what it may move
# ---------------------------------------------------------------------------

#: The named exclusions of `NEVER_MOVED_BY_CHOICE`, each with the reason it is
#: there. **It may only shrink**: every entry is an address the public language
#: choice is not allowed to move, and one that stops needing the exemption is a
#: page that has become ordinary marketing.
CHOICE_EXCLUSIONS_WITH_REASON: dict[str, str] = {
    "/invitacion": (
        "Served in the language of the ACCOUNT, from the row of migration 0096 — the "
        "reclassification of I5 the closure of #226 built. A choice acted on here "
        "would be a second answer to a question the row already answers, and "
        "`/en/invitacion` is what §2 of this file exists to make impossible."
    ),
    "/u/": (
        "The community's public profiles. `pages/en/u/` does not exist and the "
        "exclusions table of appendix K says why (a MEASURE that expires on its "
        "own), so acting on a choice here could only send somebody to a 404."
    ),
    "/entrar": (
        "The OAuth hand-off: a STEP and not a page. A 302 inserted in front of it "
        "loses the `state` and the PKCE on the way to a provider."
    ),
    "/salir": (
        "Signing out is a POST. The guard only moves GET and HEAD, so this is belt "
        "and braces — and it is written down because the day somebody widens the "
        "method check, this is the entry that stops it being a silent 302 turning a "
        "POST into a GET."
    ),
    "/idioma": (
        "The endpoint that WRITES the choice. Without it, choosing would redirect "
        "the very request that was about to record the choice."
    ),
}


def _choice_block() -> str:
    """The `NEVER_MOVED_BY_CHOICE` declaration, with its comments taken out."""
    source = strip_comments(MIDDLEWARE_TS.read_text(encoding="utf-8"), lines="line_openers")
    block = re.search(r"const NEVER_MOVED_BY_CHOICE = \[(.*?)\];", source, re.S)
    assert block, (
        "`NEVER_MOVED_BY_CHOICE` is no longer declared as one array literal in "
        "middleware.ts. It is the fence around what a language choice may move: "
        "read §3 of this file's header before replacing it with anything"
    )
    return block.group(1)


def test_the_choice_fence_is_DERIVED_and_not_transcribed():
    """The tenant list is SPREAD IN, so it cannot fall out by being forgotten.

    `ALLOWED_ON_TENANT_HOST` holds `/p/` — a portfolio, whose language is the
    tenant's commercial decision and not that of whoever walks past — plus `/api`,
    `/_` and the two asset prefixes, none of which is a document anybody reads. A
    transcribed copy would be right today and would diverge the first time that
    list grows, and the symptom would be a 302 in front of the API proxy.
    """
    assert "...ALLOWED_ON_TENANT_HOST" in _choice_block(), (
        "the fence no longer spreads `ALLOWED_ON_TENANT_HOST` in: `/p/`, `/api` and "
        "`/_` are now movable by a language cookie, which puts a 302 in front of a "
        "tenant's portfolio and of the API proxy"
    )


def test_the_named_exclusions_are_a_written_list_that_may_only_shrink():
    declared = set(re.findall(r"'([^']+)'", _choice_block()))
    undocumented = sorted(declared - set(CHOICE_EXCLUSIONS_WITH_REASON))
    assert not undocumented, (
        f"{undocumented} are excluded from the language redirect with no reason in "
        "this file. Add them with the reason, or take them out: an exclusion nobody "
        "can justify is a page that quietly stopped being translatable"
    )
    stale = sorted(set(CHOICE_EXCLUSIONS_WITH_REASON) - declared)
    assert not stale, (
        f"{stale} are documented here and no longer excluded in middleware.ts. "
        "Either the exemption went away —delete the entry— or somebody removed it "
        "by accident, which is a 302 over one of those addresses"
    )
    empty = [path for path, why in CHOICE_EXCLUSIONS_WITH_REASON.items() if not why.strip()]
    assert not empty, f"exclusions with no written reason: {empty}"


def _choice_guard() -> str:
    """The `if (...)` that decides whether a choice may move this request."""
    source = strip_comments(MIDDLEWARE_TS.read_text(encoding="utf-8"), lines="line_openers")
    guard = re.search(r"if \(\s*host\.kind === 'platform' &&(.*?)\) \{", source, re.S)
    assert guard, (
        "the language-choice guard is no longer an `if` starting at "
        "`host.kind === 'platform'`. That first condition is what keeps every tenant "
        "host out of this, and a tenant host is not a path so no list can cover it"
    )
    return guard.group(1)


def test_the_private_area_is_kept_out_by_the_GATE_and_not_by_a_copy_of_it():
    """`!zonaPrivada`, the same expression the session gate decides with.

    Copying `/studio` and `/colaboracion` into the fence would have been two more
    string literals that agree with the gate today. This way there is one
    declaration of «what is behind the session», and `/en/studio` stays impossible
    for the reason §2 gives rather than for a second reason that can rot.
    """
    assert "!zonaPrivada" in _choice_guard(), (
        "the language choice can now move the SESSION AREA. The studio's language is "
        "the account's (owner's decision 2 of #226): read §2 and §3 of this file"
    )
    assert "NEVER_MOVED_BY_CHOICE.some" in _choice_guard(), (
        "the fence is declared and nothing reads it, which protects nothing"
    )


def test_only_a_SAFE_METHOD_is_moved_by_the_choice():
    """A 302 in front of a POST arrives at its destination as a GET with no body."""
    guard = _choice_guard()
    for method in ("'GET'", "'HEAD'"):
        assert method in guard, f"the choice guard no longer names {method}"
    assert "context.request.method ===" in guard, (
        "the language choice is no longer restricted by method: a 302 in front of a "
        "form submission turns the POST into a GET and drops the body"
    )


def test_the_choice_is_a_302_that_keeps_the_query():
    source = strip_comments(MIDDLEWARE_TS.read_text(encoding="utf-8"), lines="line_openers")
    assert re.search(r"context\.redirect\(target \+ context\.url\.search, 302\)", source), (
        "the language redirect is no longer «the target plus the query, 302». The "
        "query has to travel —a choice must not swallow a `?plan=`, a `?next=` or "
        "the `?ref=` stored two lines earlier— and a 301 would be cached by the "
        "browser, which outlives the choice it was made from"
    )


def test_the_redirect_reads_the_COOKIE_and_the_offer_reads_the_HEADER():
    """Rule A6, as a division of files rather than as a promise.

    `test_account_language_web.py::test_nothing_REDIRECTS_by_accept_language` is a
    file-level sweep, so this is the positive half of the same fact: the file that
    redirects names the cookie and nothing else, and the modules that read the
    header hold no redirect. Without this half the sweep is satisfied by a
    middleware that reads neither.
    """
    source = strip_comments(MIDDLEWARE_TS.read_text(encoding="utf-8"), lines="all")
    assert "LOCALE_COOKIE" in source and "chosenLocale(" in source, (
        "`middleware.ts` no longer redirects on the language cookie: a choice that "
        "is recorded and never acted on is a selector that forgets"
    )
    assert "accept-language" not in source.lower(), (
        "`middleware.ts` has started reading `Accept-Language`. By that header a "
        "language is OFFERED and never redirected to (rule A6, dossier §2.5): the "
        "offer is painted by the layouts, which redirect nowhere"
    )


def _moved_by_choice(paths: list[str], private: list[str], fenced: list[str]) -> list[str]:
    """The fence's arithmetic, pure — so the probe never writes into the tree."""
    return [
        path for path in paths if not any(path.startswith(prefix) for prefix in [*private, *fenced])
    ]


def test_the_fence_probe_bites():
    """Fired at a synthetic list, the same way §2's probe is and for the same reason:
    writing files under `src/pages/` would be writing into a tree other agents build
    from, so the detector is a pure function and the probe is its input."""
    private = _private_prefixes()
    fenced = sorted(set(re.findall(r"'([^']+)'", _choice_block())) | {"/p/", "/api", "/_"})
    fenced_out = [
        "/studio/vuelos",
        "/colaboracion",
        "/p/una-agencia",
        "/api/spots",
        "/_astro/index.js",
        "/invitacion",
        "/u/alguien",
        "/idioma/en",
    ]
    assert _moved_by_choice(fenced_out, private, fenced) == [], (
        "one of the addresses the fence exists for is still movable: "
        f"{_moved_by_choice(fenced_out, private, fenced)}"
    )
    # And it is not vacuous: ordinary marketing IS movable, which is the whole point.
    marketing = ["/precios", "/en/precios", "/", "/producto"]
    assert _moved_by_choice(marketing, private, fenced) == marketing
