# SPDX-License-Identifier: AGPL-3.0-or-later
"""`/extension/privacidad`: it is not indexed, and its canonical does NOT point at the other.

Search Console flagged that address on 2026-08-20 and the obvious way out —a
`rel=canonical` towards `/legal/privacidad`— was ruled out **by measuring the
overlap**:

  /legal/privacidad     eight processing activities of the platform (account,
                        waiting list, contact, billing, assistant, community,
                        support, technical log), seven third parties, the
                        controller/processor frontier, rights and the AEPD.
  /extension/privacidad the three permissions of the manifest, the credential
                        stored on the machine, the Ministry's form and how it is
                        revoked — none of that is in the other one.

That is, **they are not mirrors**, and a canonical asserts «this is a copy of
that». Putting it there would be writing a falsehood with a concrete cost: the URL
the Chrome Web Store has registered as the extension's policy would resolve in a
search engine to a page that does not talk about the extension, which is exactly
the discrepancy between listing and policy for which an extension gets rejected.

What can be asserted is that that page does not exist for a search engine: it
exists because the store demands a URL of its own. `noindex, follow` says that and
nothing else.

This file watches the four things that keep that decision being the one that is
written, and the fourth is the one that matters six months from now: **if one day
the two pages ARE mirrors, the canonical stops being a lie and it has to be
decided again**. The signal is the extension no longer naming what is its own.

The signal is TEXTUAL, with the blind spot that drags along: it says the tag is
written, not what comes out on the wire. Comments are stripped first with the
shared lexer of #214 — this page EXPLAINS the decision in its header and names
`/legal/privacidad` and the word «canonical» there, so reading it without
stripping comments would accuse it precisely for saying the right thing (the
`CamposVolar` case of #211).
"""

from __future__ import annotations

import pytest
from test_comment_stripping import ROOT, strip_comments

WEB = ROOT / "apps" / "web"
EXTENSION_PAGE = WEB / "src" / "pages" / "extension" / "privacidad.astro"
LEGAL_PAGE = WEB / "src" / "pages" / "legal" / "privacidad.astro"
MARKETING = WEB / "src" / "layouts" / "Marketing.astro"
SOCIAL_META = WEB / "src" / "components" / "SocialMeta.astro"

#: What makes this page NOT a copy of `/legal/privacidad`, and therefore what
#: makes the canonical a lie. They are the three things the Chrome Web Store asks
#: to be declared and that the platform's policy does not say in a single line.
#: **This list is the measurement, not decoration**: the day the page stops naming
#: them, either it no longer describes the extension, or it has turned into a
#: mirror of the other one — and both force re-reading the header of this file
#: before touching anything.
WHAT_MAKES_IT_ITS_OWN_DOCUMENT = (
    "storage",
    "drones.ses.mir.es",
    "credencial",
)


@pytest.fixture(scope="module")
def extension_page() -> str:
    return strip_comments(EXTENSION_PAGE.read_text(encoding="utf-8"))


def test_the_page_asks_not_to_be_indexed(extension_page: str) -> None:
    """The page asks for it, and it asks the layout that owns the `<head>`."""
    assert "noindex" in extension_page, (
        "`/extension/privacidad` has to ask for `noindex`: it exists because the Chrome "
        "Web Store demands a URL of its own, not for a search engine"
    )


def test_the_layout_carries_it_all_the_way_to_the_tag() -> None:
    """The two hops, because a page cannot write into the `<head>`.

    Without the layout forwarding it, the property is accepted and ignored — the
    kind of silence this repository chases: the page would say it asks for
    `noindex` and the HTML would not carry it.
    """
    layout = strip_comments(MARKETING.read_text(encoding="utf-8"))
    assert "noindex={noindex}" in layout, "`Marketing` has to pass `noindex` on to `SocialMeta`"
    meta = strip_comments(SOCIAL_META.read_text(encoding="utf-8"))
    assert 'name="robots"' in meta and "noindex, follow" in meta, (
        "`SocialMeta` has to emit `robots` with `noindex, follow`"
    )
    assert meta.count('name="robots"') == 1, (
        "ONE single `robots` tag: with two, which one wins is decided by each crawler"
    )


def test_it_is_follow_and_never_nofollow() -> None:
    """`nofollow` would cut the crawl of a page that is still public.

    All that is asked is that it does not come up in results. The only `nofollow`
    left is the one of the environment that shows drafts (#71), where what is not
    indexed is the WHOLE site.
    """
    meta = strip_comments(SOCIAL_META.read_text(encoding="utf-8"))
    assert meta.count("noindex, nofollow") == 1, (
        "the only `nofollow` is the one of the environment with drafts (#71)"
    )


def test_the_canonical_does_not_lie(extension_page: str) -> None:
    """The half that really protects something: it does NOT point at the other page.

    A canonical towards `/legal/privacidad` would assert that this one is a copy of
    that one, and it is not. The ordinary link in the body IS legitimate, and that
    is why what is chased is the tag and not the address.
    """
    for line in extension_page.splitlines():
        lowered = line.lower()
        if "canonical" not in lowered:
            continue
        assert "/legal/privacidad" not in lowered, (
            "canonical of `/extension/privacidad` towards `/legal/privacidad`: the two "
            f"pages are NOT mirrors, so that is a false claim — {line.strip()}"
        )


def test_it_is_still_its_own_document(extension_page: str) -> None:
    """The probe over time: the day it stops being one, it has to be decided again.

    If these three disappear, either the page has stopped describing the extension
    —and then the store listing and the policy disagree— or it has turned into a
    mirror of `/legal/privacidad`, and then the canonical ruled out above stops
    being a lie. Both cases are a conversation, not a diff.
    """
    missing = [word for word in WHAT_MAKES_IT_ITS_OWN_DOCUMENT if word not in extension_page]
    assert not missing, (
        f"`/extension/privacidad` no longer names {missing}, which is what separates it "
        "from `/legal/privacidad`: read the header of this file again before touching anything"
    )


def test_the_platform_policy_still_points_at_it() -> None:
    """`noindex` cannot turn into «disappeared».

    That link is what keeps it reachable for a person now that it will not come up
    in a search engine, and it is also where `/legal/privacidad` explains that
    there are two documents and why.
    """
    legal = strip_comments(LEGAL_PAGE.read_text(encoding="utf-8"))
    assert "/extension/privacidad" in legal, (
        "`/legal/privacidad` has to keep linking to the extension's policy"
    )


def test_no_other_marketing_page_asks_for_noindex() -> None:
    """The scope, written down: TWO pages, each with its own reason, and no more.

    `noindex` is cheap to copy and expensive to discover — a product page that
    stopped being indexed by inheriting a copy-and-paste raises no error at all and
    is not noticed until traffic goes down. This list can only change with a
    written decision:

    - `extension/privacidad`: the Chrome Web Store copy of the policy (above).
    - `p/vuelo/[token]`: a flight replay shared by link (#248, wave 59). The token
      IS the access control — an unlisted address — and a crawler that indexed one
      would turn «whoever has the link» into «whoever searches». Not a marketing
      page: nothing there is meant to bring traffic.
    """
    asking = sorted(
        page.relative_to(WEB).as_posix()
        for page in (WEB / "src" / "pages").rglob("*.astro")
        if "noindex" in strip_comments(page.read_text(encoding="utf-8"))
    )
    assert asking == [
        "src/pages/extension/privacidad.astro",
        "src/pages/p/vuelo/[token].astro",
    ], f"pages asking for `noindex` that are not decided here: {asking}"
