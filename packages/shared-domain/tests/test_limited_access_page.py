# SPDX-License-Identifier: AGPL-3.0-or-later
"""The page that catches whoever could not get in: it never accuses, and never goes mute.

Findings H3 and H4 of review #160, plus the rule of issue #223 («el producto
ASESORA, jamás AFIRMA»). None of the three properties pinned here raises
anything when it is undone — the page still serves a 200 with the wrong wording,
which is precisely why they sat there for months:

* **Nothing is asserted that is not known.** With the beta on, this page catches
  EVERY authentication failure and not only the invitation one: Better Auth uses
  it as `errorURL` for a refused sign-up and equally for an expired secret, a
  `state_mismatch` or a dropped network. Telling all of them «tu cuenta todavía
  no está en esa lista» states something false about the account of an invited
  guest whose Google round trip failed, and sends to a waiting list somebody who
  already has access.
* **What CAN be told apart is read, not guessed.** The other arrival — a live
  session the middleware turns away — does have an answer, and it is asked of
  the same gate (`isInvited`).
* **There is always a way out.** The exits lived inside `betaOn &&`, so the day
  seats open the page that catches an access failure would be left with a sign
  out button and nothing else — and whoever lands there that day is a customer.

This directory belongs to `shared-domain` and reads from `apps/*`, with the same
permission `test_invitations_web.py` and `test_plan_limits_web.py` already take.

## 2026-08-21: THE COPY MOVED, AND THIS FILE HAD TO MOVE WITH IT

The page's sentences went to `lib/i18n/{es,en}.ts` — it is the one screen whose
language is CHOSEN rather than routed (from the session, or from
`Accept-Language`, to pick what is shown and never to redirect: rule A6). Every
assertion below used to read the `.astro` and would have gone on passing over a
file that no longer holds a single sentence: **green, and looking at nothing** —
the vacuity of #196, arriving through the door this repository has now watched
close four times.

So the sweeps split by what they are about. The two that are about the SHAPE of
the page (which exits hang off the beta flag, and what decides the headline)
still read the `.astro`, because that is where those live. The one that is about
the WORDING reads the catalogue — **and reads it in every locale**, with a list
of forbidden forms per language. That second half is the point: the risk that
arrived with the translation is not that the Spanish gets worse, it is that the
English is written without #223 in front of it, in a file no Spanish-shaped
regular expression can see.
"""

from __future__ import annotations

import re
from pathlib import Path

from test_comment_stripping import strip_comments

ROOT = Path(__file__).resolve().parents[3]
PAGE = ROOT / "apps" / "web" / "src" / "pages" / "acceso-limitado.astro"
CATALOGUE = ROOT / "apps" / "web" / "src" / "lib" / "i18n"

FLAG = "betaOn && ("

#: The catalogue block this page reads. Named once: it is what makes «did the
#: reader find anything at all?» a question with an answer.
BLOCK = "accessLimited"

#: ASSERTIVE forms this page may not use again (issue #223), **per language**.
#: The FORM is what is hunted — a sentence about the account of whoever is
#: looking — and never a lone word: «lista» is perfectly legitimate inside a
#: «puede que», and so is «list» inside a «may not».
#:
#: The English list is not a translation of the Spanish one and must not become
#: one: it is the same criterion written for another language, exactly as
#: `test_no_promises.py::FORBIDDEN_BY_LOCALE` is.
ASSERTIONS: dict[str, tuple[str, ...]] = {
    "es": (
        "tu cuenta todavía no está en esa lista",
        "tu cuenta no está",
        "no estás invitado",
        "no estás en la lista",
        "no tienes acceso",
    ),
    "en": (
        "your account is not on that list",
        "your account is not",
        "you are not invited",
        "you are not on the list",
        "you have no access",
        "you do not have access",
    ),
}

#: And the forms that DO work in front of a mention of the list, per language.
#: They are few and enumerated rather than inferred: the point of this test is
#: that naming the list forces one of them, not that anything vaguely careful
#: passes.
HEDGES: dict[str, tuple[str, ...]] = {
    "es": ("puede que", "puede ser", "si te invit"),
    "en": ("may not", "might not", "may be", "if somebody invited you"),
}

#: How each language writes «the list» when this page names it. The sweep needs
#: something to find, or it measures nothing.
LIST_MENTIONS: dict[str, str] = {
    "es": r"en (?:esa|la) lista",
    "en": r"on (?:that|the) list",
}


def _code() -> str:
    """The page without comments: its prose explains the bug this hunts."""
    return strip_comments(PAGE.read_text(encoding="utf-8"), lines="all")


def _copy(locale: str) -> str:
    """The `accessLimited` block of one catalogue, as text.

    Read by matching braces from the key rather than with a regular expression
    over the whole object: these blocks nest, and `\\{.*?\\}` would stop at the
    first inner brace and hand back a fragment — a reader that silently finds
    less than it thinks is the failure this whole file exists to avoid. Comments
    are stripped first with the repository's own lexer (#214), because the
    catalogue explains the ruling beside the strings it rules.
    """
    source = strip_comments((CATALOGUE / f"{locale}.ts").read_text(encoding="utf-8"), lines="all")
    start = source.find(f"\n  {BLOCK}: {{")
    assert start != -1, f"{locale}.ts no longer declares `{BLOCK}`: this sweep reads nothing"
    i = source.index("{", start)
    depth = 0
    for j in range(i, len(source)):
        if source[j] == "{":
            depth += 1
        elif source[j] == "}":
            depth -= 1
            if depth == 0:
                return source[i : j + 1]
    raise AssertionError(f"`{BLOCK}` is not closed in {locale}.ts")


def _without_beta_blocks(code: str) -> tuple[str, int]:
    """The file with every `betaOn && (…)` region cut out, and how many there were.

    That is the world of the day seats open. The count comes back with the text
    on purpose: without it, renaming the flag would leave this sweep looking at
    the whole file and passing vacuously, which is the lesson of #196.
    """
    parts: list[str] = []
    i = 0
    removed = 0
    while (j := code.find(FLAG, i)) != -1:
        parts.append(code[i:j])
        k = j + len(FLAG) - 1
        depth = 0
        while k < len(code):
            if code[k] == "(":
                depth += 1
            elif code[k] == ")":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        removed += 1
        i = k + 1
    parts.append(code[i:])
    return "".join(parts), removed


def test_a_way_out_survives_the_beta_being_switched_off() -> None:
    """H4. Retrying and writing to us work in both worlds; the waiting list does not.

    Checked by deleting everything that hangs off the flag and demanding doors
    remain. The waiting list MAY hang off it — «te avisamos cuando abramos
    plazas» says nothing once there are seats — and that is exactly what makes
    it the probe: if it disappears with the cut, the cut works.
    """
    code = _code()
    without_beta, removed = _without_beta_blocks(code)
    assert removed >= 1, (
        "no `betaOn && (…)` region left to cut: this sweep would be looking at "
        "the whole file and would pass vacuously"
    )
    # The three exits are resolved once in the frontmatter now —`pathIn(locale,
    # …)`, so an English reader is sent to the English page— and what says which
    # one hangs off the flag is where its VARIABLE is used, not where the string
    # is written. The literal path therefore appears above the cut in every case
    # and is no longer the probe; `href={waitlist}` is.
    assert "href={waitlist}" not in without_beta, (
        "the cut did not take the waiting list with it, so it is not cutting what it thinks"
    )
    for exit_href in ("href={login}", "href={contact}"):
        assert exit_href in without_beta, (
            f"{exit_href} lives inside `betaOn`: the day the beta opens, the page "
            "that catches an access failure offers nothing"
        )


def test_the_page_asserts_nothing_about_the_account_looking_at_it() -> None:
    """H3 and issue #223: it advises, it does not pronounce. **In every language.**

    `isInvited` fails CLOSED — an unreadable `studio_invite` answers «no» — so
    not even the branch that can be answered may be written as a verdict about
    anybody's account.

    Read from the CATALOGUE since 2026-08-21, and once per locale. Reading the
    `.astro` would now find no sentence at all and pass over nothing; reading
    only Spanish would leave the language this page has just started being served
    in unwatched, which is precisely where a fresh sentence gets written without
    this rule in front of it.
    """
    for locale, assertions in ASSERTIONS.items():
        copy = _copy(locale).lower()
        for phrase in assertions:
            assert phrase not in copy, f"the {locale} copy asserts again: «{phrase}»"
        mentions = list(re.finditer(LIST_MENTIONS[locale], copy))
        assert mentions, (
            f"the {locale} copy no longer names the list: check this sweep still measures anything"
        )
        for mention in mentions:
            window = copy[max(0, mention.start() - 320) : mention.end() + 160]
            assert any(hedge in window for hedge in HEDGES[locale]), (
                f"a mention of the list with no hedge in front, in {locale}: that is "
                "a verdict about the account looking at it, not advice"
            )


def test_the_catalogue_reader_bites() -> None:
    """A sweep whose reader finds nothing is green for ever (#196).

    The block reader is the new machinery here, so it gets its own probe: it has
    to come back with a block, that block has to be the right one, and it has to
    stop where the block stops rather than swallowing the rest of the catalogue.
    """
    for locale in ASSERTIONS:
        block = _copy(locale)
        assert block.startswith("{") and block.endswith("}")
        assert "gateBody:" in block, f"the {locale} reader did not find the block it names"
        assert "waitlistLinkLabel:" in block, f"the {locale} reader stopped short of the block"
        assert "contact: {" not in block, (
            f"the {locale} reader ran past `{BLOCK}` and is sweeping the whole catalogue"
        )


def test_the_language_is_chosen_and_never_redirected() -> None:
    """Rule A6, on the one page that has to apply it.

    `/acceso-limitado` is reached only by redirection, so it has no address to
    read a locale off and it CHOOSES: the session's preference when there is a
    session, then the reader's `ae_lang` cookie (a choice, since 2026-10-31),
    then `Accept-Language`. What it may never do is redirect on any of them —
    the exit appendix E5 wrote as option (b), and the only one of the three
    that touches neither `errorURL` nor the routing.

    Undoing this is silent in the worst way: sending somebody who is already
    stuck to `/en/acceso-limitado` produces an address `middleware.ts` does not
    classify, so it would answer differently on a tenant host and nobody would
    hear about it.
    """
    code = _code()
    assert "suggestedLocale(" in code, (
        "the page stopped reading `Accept-Language`, so a reader with no session "
        "gets Spanish whatever they asked for"
    )
    assert "chosenLocale(" in code and "LOCALE_COOKIE" in code, (
        "the page stopped reading the `ae_lang` cookie: a reader who CHOSE English "
        "on the public web and then fails to sign in gets Spanish again"
    )
    assert "session.locale" in code, (
        "a live session's own preference is no longer what wins: `Accept-Language` "
        "is the fallback for whoever has no account, never the answer for somebody "
        "who has chosen"
    )
    assert "Astro.redirect" not in code, (
        "this page redirects. By `Accept-Language` a language is CHOSEN and never "
        "redirected to (rule A6), and there is no prefixed twin of this address"
    )
    assert "Accept-Language" in code and "Vary" in code, (
        "the header decides the body and the response does not say so: a shared "
        "cache may hand one reader the copy computed for another, and the page "
        "opens, so nobody reports it"
    )


def test_what_can_be_told_apart_is_READ_from_the_gate() -> None:
    """The middleware's redirect does have an answer, and it comes from `isInvited`.

    It is the same function the middleware just evaluated, so the page invents
    no criterion of its own and does not depend on the shape of the URL — which
    is what keeps it right if the redirect ever changes.
    """
    code = _code()
    assert "isInvited(" in code, (
        "the page stopped asking the gate and is deducing the reason from the URL again"
    )
    assert "getSession(" in code, "with no session there is nothing to ask the gate about"


def test_the_error_code_does_NOT_pick_the_accusing_wording() -> None:
    """`?error=` means «something failed», never «you are not invited».

    Better Auth sends a refused sign-up and any other OAuth failure here with
    exactly the same shape, so hanging the invitation wording off that parameter
    is H3 rebuilt.
    """
    code = _code()
    for prop in ("headA", "headB"):
        expression = re.search(rf"{prop}=\{{([^}}]*)\}}", code)
        assert expression, f"the {prop} heading is gone"
        body = expression.group(1)
        assert "authError" not in body, (
            f"{prop} is decided by Better Auth's error code: that accuses somebody "
            "who only had an OAuth failure of not being invited"
        )
        assert "gateRefusesThem" in body, f"{prop} is no longer decided by what the gate answers"
    # The label is copy and moved to the catalogue; the CODE itself is not — it
    # is an identifier somebody pastes into a search, so it is printed verbatim
    # in every language. What is asserted is that the two are still painted
    # together: the label alone would be a heading over nothing.
    assert "{t.errorCodeLabel} {authError}" in code, (
        "the small-print code is gone: without it a misconfigured OAuth client is "
        "an afternoon of looking in the wrong place"
    )
    for locale in ASSERTIONS:
        assert "errorCodeLabel:" in _copy(locale), (
            f"the {locale} copy has no label for Better Auth's code, so that line "
            "comes out as a bare identifier with nothing saying what it is"
        )
