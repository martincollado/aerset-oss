# SPDX-License-Identifier: AGPL-3.0-or-later
"""The TWO name borders, crossed by their vocabulary (issue #101).

This repository has two public name spaces and they are different **on
purpose**, each with its reason written down:

  - **The organisation slug** (`apps/web/src/lib/reserved-slugs.ts`) protects a
    HOSTNAME: whoever holds `admin` holds `admin.lowlevel.studio`. Its strongest
    layer is derived from the routes in `src/pages/`, so a new section reserves
    itself.
  - **The community handle** (`aerset_domain/spots.py`) protects a SIGNATURE:
    everything hangs off `/u/`, so colliding with a route is impossible and what
    is prevented is impersonation.

They are not unified and this file does not ask for that: they are two files, in
two languages, with two curated lists that do not have to match —`www` means
nothing in a handle and `me` means nothing in a hostname—.

**What does have to match is who one can pass oneself off as.** The community
closed the `aesa-oficial` hole by looking at TOKENS instead of at substrings;
the slug side was still an exact match, so `aesa` was taken and `aesa-oficial`
was free — the same hole, in the place where the confusion is most expensive,
because what comes out on the other side is a subdomain of our domain and not a
profile page. While the slug was derived from the Google account's name that
required renaming the account; since #101 it is typed into a box.

So an authority somebody adds on one side and not on the other leaves half a
border open, and that is what fails here. The comparison is TEXTUAL —the `.ts`
is read as text, just as in `test_platform_hosts.py`— because `check()` uses
`import.meta.glob`, which only Vite resolves: there is no way to run it outside
a build, and `apps/web` has no test runner.
"""

from __future__ import annotations

import re
from pathlib import Path

from aerset_domain.spots import _TOKENS_ROL, _TOKENS_SUPLANTACION

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
RESERVED_TS = ROOT / "apps" / "web" / "src" / "lib" / "reserved-slugs.ts"


def _list_from_ts(name: str) -> frozenset[str]:
    """The literals of a `const X = [...]` in the reserved-slugs file."""
    text = RESERVED_TS.read_text(encoding="utf-8")
    body = re.search(rf"const {name} = \[(.*?)\];", text, re.S)
    assert body, f"`const {name} = [...]` is not in {RESERVED_TS.name}"
    return frozenset(re.findall(r"'([^']+)'", body.group(1)))


def test_the_authorities_are_the_same_on_both_borders():
    """A new authority on one side and not on the other is half a door open."""
    from_the_slug = _list_from_ts("TOKENS_SUPLANTACION")
    missing = sorted(_TOKENS_SUPLANTACION - from_the_slug)
    assert not missing, (
        f"{missing} are rejected in a community handle and NOT in an organization "
        "slug, which is the one that turns into "
        "`<slug>.lowlevel.studio`. If it really does not apply, take it out of "
        "`_TOKENS_SUPLANTACION` too and write down why."
    )
    sobran = sorted(from_the_slug - _TOKENS_SUPLANTACION)
    assert not sobran, (
        f"{sobran} are rejected in a slug and not in a handle. The other "
        "direction hurts less but is the same inconsistency: whoever sets out to "
        "impersonate them will go to `/u/`."
    )


def test_the_titles_are_the_same_on_both_borders():
    """«oficial», «soporte», «verificado»: a title is not something you give
    yourself."""
    from_the_slug = _list_from_ts("TOKENS_ROL")
    assert sorted(from_the_slug) == sorted(_TOKENS_ROL), (
        "The reserved roles diverge between `reserved-slugs.ts` and "
        f"`spots.py`: only in the slug {sorted(from_the_slug - _TOKENS_ROL)}, only in "
        f"the handle {sorted(_TOKENS_ROL - from_the_slug)}."
    )


def test_the_slug_looks_by_tokens_and_not_by_substring():
    """The signal is textual, and it is what stops the `aesa-oficial` hole reopening.

    What needs to exist is the splitting on hyphens before comparing. An
    `includes()` over the whole string would reject somebody called
    `travesaesa`, which is a false positive over a real company — the reason
    `spots.py` does it this way is written in its own docstring.
    """
    text = RESERVED_TS.read_text(encoding="utf-8")
    assert "slug.split('-')" in text, (
        "`check()` no longer splits the slug on hyphens. If the comparison has become "
        "a substring one, `travesaesa` can no longer be registered; if it has "
        "disappeared, `aesa-oficial` is free again."
    )


def test_the_brand_does_go_by_substring_and_with_the_hyphens_folded():
    """The only exception, and it shares it with `spots.py`.

    `low-level` and `aerset` are the same claim written two ways, so here
    splitting into words would be the gap.
    """
    text = RESERVED_TS.read_text(encoding="utf-8")
    assert "const glued = slug.replace(/-/g, '');" in text, (
        "The brand check no longer folds hyphens: `low-level-studio` "
        "can be registered as a subdomain of ours again."
    )
    # Both names of the product (#317): the new one, and the one that still
    # redirects to us for a year.
    for brand in ("aerset", "lowlevel"):  # rename_aerset: keep (the old brand)
        assert f"glued.includes('{brand}')" in text, (
            f"`{brand}` is no longer reserved: `{brand}-soporte` can be a subdomain of ours."
        )
