# SPDX-License-Identifier: AGPL-3.0-or-later
"""A ported studio surface paints its dates in the account's language too.

Issue **#226**. `lib/dates.ts` has taken a locale since the foundations wave and
`/studio` omitted it everywhere, which was written down as a decision with an end
date rather than a default hiding one: the studio's language belongs to the
PERSON — the account-language column of migration 0096 — and until phase 1 that
preference reached the mails and the `<html lang>` and nothing else.

(The column is described and not named, deliberately. `test_account_language_web
.py` keeps a written list of the Python that may so much as NAME it, and that
list may only shrink; this file has no business being on it, because what it
checks is that a locale reaches a formatter — it never goes near the table.)

**The first studio caller to pass it is the assistant's history** (2026-08-21),
and it went first because it is where the default hurt most: a list of
conversations whose only distinguishing mark IS the date, inside a panel whose
every other word had already been translated.

## Why this needs a guard at all, when `astro check` sees everything else

Because the argument is OPTIONAL. Dropping it compiles, renders, and answers
`14 ago, 09:12` to somebody reading an English studio — no error, no warning, no
failing type. It is the same silence `test_spanish_decimals.py` already watches
for `@numbers`, where the rule is «no studio call decides a separator by
omission»; a date is the sibling case and this is its half.

## What is deliberately NOT asserted here

Any count over the rest of `/studio`. Those call sites still omit the argument
and still get Spanish, which is correct until each screen is ported, and a
repo-wide ratchet would go red on work that is in flight in the next screen
along. What is pinned is the surface that HAS been ported, so it cannot quietly
un-port itself.
"""

from __future__ import annotations

import re

from test_comment_stripping import ROOT, strip_comments

PANEL = ROOT / "apps" / "web" / "src" / "components" / "agent" / "AgentPanel.tsx"
LAYOUT = ROOT / "apps" / "web" / "src" / "layouts" / "Studio.astro"


def _code(path):
    """Without comments: both files explain this rule in prose, and the prose
    quotes the very call being checked."""
    return strip_comments(path.read_text(encoding="utf-8"), lines="all")


def test_the_history_date_is_written_in_the_accounts_language() -> None:
    code = _code(PANEL)
    calls = re.findall(r"formatDate\(([^)]*)\)", code)
    assert calls, "the panel no longer formats a date: this sweep measures nothing"
    for call in calls:
        assert "locale" in call, (
            "the assistant's history is painting a date with no locale, so it comes "
            "out in Spanish inside an English studio — silently, because the "
            "argument is optional and everything still compiles"
        )


def test_the_locale_is_HANDED_DOWN_and_not_resolved_twice() -> None:
    """One answer per render to «what language is this person reading».

    `Studio.astro` resolves `session.locale` once to pick the panel's copy; the
    date has to come off that same value. Two resolutions inside one render is
    how the words and the date end up disagreeing — and it would look right in
    every test that only reads one of them.
    """
    layout = _code(LAYOUT)
    mount = re.search(r"<AgentPanel[^>]*>", layout)
    assert mount, "the panel is no longer mounted the way this sweep reads it"
    assert "locale={locale}" in mount.group(0), (
        "`Studio.astro` stopped handing the island its locale, so the panel is "
        "either resolving one of its own or painting dates in the default"
    )
    panel = _code(PANEL)
    assert "locale: Locale" in panel, "the panel no longer declares the property"
    # A TYPE import and nothing more: an island that imports the catalogue drags
    # `es.ts` and `en.ts` into the browser bundle, marketing copy included. The
    # measurement is in the panel's own header; this is what keeps it true.
    assert "import type { Locale }" in panel, (
        "the panel imports the locale module for real. It must be a type import, "
        "or the browser starts downloading a catalogue to draw a date"
    )
