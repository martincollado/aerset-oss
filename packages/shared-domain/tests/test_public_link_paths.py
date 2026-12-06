# SPDX-License-Identifier: AGPL-3.0-or-later
"""The three addresses a public mail links to exist where Python says they do.

Issue **#226**, appendix I4.3. `aerset_domain.public_links` is the THIRD copy
of a vocabulary that already lives in `apps/web/src/lib/i18n/index.ts` and in the
tree under `apps/web/src/pages/`; a `.py` cannot import a `.ts`, so the copy is
the price and this file is what keeps it honest — the shape of `planes.ts`
against `entitlements.py` and of `preguntas.ts` against the `CHECK` of 0084.

## The two failures are not the same size, and both are silent

**Python says translated, the web has no page**: the mail carries `/en/…`, the
reader clicks, and gets a **404 at the end of the one link a double opt-in rests
on**. Nothing on our side ever hears about it.

**Python says untranslated, the web has a page**: the reader gets the Spanish
page. It works, it is just the wrong language — the exact half-measure this whole
appendix exists to close, and the one nobody reports because the page opened.

So the cross runs in both directions, and it runs against **both** sources: the
declared registry (what the chrome links to) and the FILESYSTEM (what makes an
address exist at all). Those two can disagree with each other too, and if they
do, this file says which one — a path listed in `TRANSLATED_PATHS` with no page
behind it is the web's own 404 and Python would have been dragged into it.
"""

from __future__ import annotations

import re

import pytest
from test_comment_stripping import ROOT, strip_comments

from aerset_domain.language import DEFAULT_LOCALE, LOCALES, Locale
from aerset_domain.public_links import TRANSLATED_PATHS, localized_path

I18N = ROOT / "apps" / "web" / "src" / "lib" / "i18n" / "index.ts"
PAGES = ROOT / "apps" / "web" / "src" / "pages"


def _web_translated_paths() -> dict[Locale, set[str]]:
    """`TRANSLATED_PATHS` as the web declares it, read as text.

    Comments are stripped first with the repository's own lexer (#214): that
    constant's entries carry long prose explaining why one path is in and its
    neighbour is not, and those comments quote the very paths being explained.
    """
    source = strip_comments(I18N.read_text(encoding="utf-8"), lines="all")
    # Anchored on the assignment and not on the TYPE: that annotation nests
    # angle brackets (`Record<Exclude<Locale, 'es'>, …>`), so `<[^>]*>` stops at
    # the inner one and the reader silently finds nothing — which would make this
    # whole file green over an empty set. Hence the probe at the bottom.
    block = re.search(r"TRANSLATED_PATHS[^=]*=\s*\{(.*?)\n\};", source, re.S)
    assert block, "TRANSLATED_PATHS is no longer declared the way this test reads it"
    found: dict[Locale, set[str]] = {}
    for locale, body in re.findall(r"(\w+)\s*:\s*\[(.*?)\]", block.group(1), re.S):
        assert locale in LOCALES, f"the web lists a locale we do not serve: {locale}"
        found[locale] = set(re.findall(r"'([^']+)'", body))
    return found


def _pages_of(locale: Locale) -> set[str]:
    """The addresses that really exist under `pages/<locale>/`, as routes.

    Astro turns `index.astro` into the directory's own address and anything else
    into its stem, which is the whole of the mapping these four files need.
    """
    root = PAGES / locale
    if not root.is_dir():
        return set()
    routes: set[str] = set()
    for path in root.rglob("*.astro"):
        relative = path.relative_to(root)
        parts = list(relative.parts[:-1])
        if relative.stem != "index":
            parts.append(relative.stem)
        routes.add("/" + "/".join(parts) if parts else "/")
    return routes


def test_the_registry_agrees_with_the_web_declaration() -> None:
    """Both directions, per path, over the locales other than the default."""
    web = _web_translated_paths()
    for path, locales in TRANSLATED_PATHS.items():
        for locale in set(LOCALES) - {DEFAULT_LOCALE}:
            in_python = locale in locales
            in_web = path in web.get(locale, set())
            assert in_python == in_web, (
                f"{path!r} in {locale}: aerset_domain.public_links says "
                f"{in_python} and apps/web/src/lib/i18n/index.ts says {in_web}. "
                "One of them is sending a reader to the wrong page"
            )


def test_the_registry_agrees_with_the_pages_that_exist() -> None:
    """The declaration is a list; a page is a fact. Cross the fact too."""
    for path, locales in TRANSLATED_PATHS.items():
        for locale in set(LOCALES) - {DEFAULT_LOCALE}:
            exists = path in _pages_of(locale)
            assert (locale in locales) == exists, (
                f"{path!r} in {locale}: the registry says {locale in locales} and "
                f"apps/web/src/pages/{locale}/ says {exists}. A prefix with no page "
                "behind it is a 404 at the end of a mail"
            )


def test_the_default_locale_is_never_prefixed() -> None:
    """The routing decision of #226: the language the product is written in has no
    prefix, so its addresses are the bare ones."""
    for path in TRANSLATED_PATHS:
        assert localized_path(DEFAULT_LOCALE, path) == path


def test_an_untranslated_path_falls_back_instead_of_inventing_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fallback branch, exercised over a registry written for the purpose.

    It used to run over the live one, because `/lista-de-espera/confirmar` was
    the case: that page paints the research instrument of #176 and had therefore
    not been translated. **The owner ruled on 2026-08-21** — the page is served
    in English with the instrument left in Spanish and labelled — so that entry
    gained its locale and the live list has no untranslated address left.

    The old assertion said, in its own words, «delete this test rather than
    letting it pass over an empty list», and half of that is what happened: the
    vacuity is gone. What replaces it is not a deletion, because the branch it
    covers is the one a FOURTH address or a THIRD language walks straight into,
    and a mechanism nothing exercises is a mechanism nobody notices breaking —
    the failure mode of #196 by the other door. So the registry is substituted
    for one that has the shape the live one had yesterday, and the function is
    measured against it.
    """
    from aerset_domain import public_links

    monkeypatch.setattr(
        public_links,
        "TRANSLATED_PATHS",
        {"/una-pagina-sin-traducir": frozenset()},
    )
    for locale in LOCALES:
        assert public_links.localized_path(locale, "/una-pagina-sin-traducir") == (
            "/una-pagina-sin-traducir"
        )


def test_the_live_registry_has_no_untranslated_address_left() -> None:
    """The state of the world, asserted so that it is a fact and not a silence.

    A path that came BACK to an empty set would be a mail linking into Spanish
    again, which is recoverable and invisible: the page opens, it is just the
    wrong language, and nobody reports a page that opened. This is the assertion
    that makes that regression cost a red test — and the one to delete, on
    purpose and in the same commit, the day a fourth address is added that has no
    English page yet.
    """
    for path, locales in TRANSLATED_PATHS.items():
        assert set(locales) == set(LOCALES) - {DEFAULT_LOCALE}, (
            f"{path!r} is no longer translated into every locale we serve. If that "
            "is deliberate, delete this test in the same commit and say why"
        )


def test_an_address_that_is_not_a_public_mail_link_raises() -> None:
    """Guessing a prefix is what this module exists to stop."""
    with pytest.raises(KeyError):
        localized_path("en", "/studio/cuenta")


def test_the_sweep_bites() -> None:
    """A cross whose reader finds nothing is green for ever (#196)."""
    web = _web_translated_paths()
    assert web, "the web declaration was read as empty"
    assert "/precios" in web.get("en", set()), (
        "the reader no longer finds a path everyone agrees is translated"
    )
    assert _pages_of("en"), "no English page was found on disk"
