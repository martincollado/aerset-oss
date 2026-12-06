# SPDX-License-Identifier: AGPL-3.0-or-later
"""Why this NOTAM is on the list, said in the language the reader is owed.

Issue **#226**. This is the EDGE of `aerset_domain.notam`: that module decides
whether a published NOTAM can reach a planned flight and answers with facts and
keys, and this one turns those into the two or three lines an operator reads on
Operaciones.

## Why it is a separate module and not two lines inside `notam.py`

Because `notam.py` is a verdict surface. It is listed in
`test_i18n_frontier.py::NORMATIVE_SURFACES`, so it cannot import a message
catalogue at all — not «should not», cannot, and a test says so. A verdict that
changed with the reader's language would be a verdict about a country nobody
chose, and the cheapest way for that to start is for a locale to get one line
into the module that decides.

It is also a separate module and not a helper inside `routes/geo.py`, which is
where `expiry_sentence` would suggest putting it (that one lives next to the job
that triggers it). The difference is who else could need it: the mail is written
in one place and this list is not — the studio serves it today, and #229's
operational checklist and any future briefing would compose it from the same
facts. A second composer is a second wording, and two wordings of one verdict
diverge without anything going red.

## One wording, two languages — and the SPANISH did not move a byte

Every sentence below was cut character for character out of `notam.py` as it
stood before the catalogue, and `test_notam_notes.py` holds all seven against a
baseline transcribed from that previous state. Comparing the catalogue with
itself would have passed whatever it said; that is the discipline
`test_quota_messages.py` set for the eight 402s.

## What is NOT translated, and it is a frontier and not an omission

`{schedule}` and `{floor}` are items D and F **verbatim** — ENAIRE's own
characters, the same line the mails draw around a document's title. The NOTAM's
own text (item E) never reaches this module at all: that is a citation, and a
citation is quoted in the language its authority published it in (#218). And the
metres are printed with `:.0f` and no thousands separator, which is byte for
byte what the module printed before: a NOTAM floor is an altitude in the low
hundreds, and a separator moved into it would be a number changing shape between
two people reading the same shoot.
"""

from __future__ import annotations

from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import notam_messages
from aerset_domain.messages.shapes import NotamMessages
from aerset_domain.notam import NotamReason, NotamRelevance


def _floor_detail(relevance: NotamRelevance, t: NotamMessages) -> str:
    """Item F quoted, or the words for a NOTAM that publishes no lower limit.

    Two fragments of ONE sentence rather than two sentences, for the reason
    `EquipmentWarningMessages.joiner` is a field: the sentence around the hole is
    the same in both cases, and splitting it would be two things to keep in step
    for ever. Which fragment applies is decided by `floor_text` being absent —
    `assess_notam` already strips it, so an item F of only whitespace arrives
    here as «not published», which is what it is.
    """
    if relevance.floor_text:
        return t.floor_quoted.format(floor=relevance.floor_text)
    return t.floor_absent


def notam_notes(relevance: NotamRelevance, locale: Locale = DEFAULT_LOCALE) -> tuple[str, ...]:
    """The reasons, as sentences, in the order the three dimensions are judged.

    Empty is the common and correct answer: a NOTAM that applies for all three
    reasons has nothing to explain, and a line repeated identically on every row
    is a caption for the list rather than an annotation on a row.

    It cannot raise on a reason it does not know. A key with no sentence would be
    a `KeyError` raised while serving an airspace lookup — the screen that
    carries the NOTAM list failing to load over a footnote — so an unknown reason
    is skipped and `test_notam_notes.py` is what makes that impossible instead,
    by crossing the seven members against the catalogue in both directions.

    The default locale is Spanish rather than a required argument because the
    only caller that has no reader is a test; every serving path has a
    `Principal` and passes `principal.locale`.
    """
    t = notam_messages(locale)
    lines: list[str] = []
    for reason in relevance.reasons:
        match reason:
            case NotamReason.PERIOD_INCOMPLETE:
                lines.append(t.period_incomplete)
            case NotamReason.PERIOD_BEFORE:
                lines.append(t.period_before)
            case NotamReason.PERIOD_AFTER:
                lines.append(t.period_after)
            case NotamReason.SCHEDULE_UNREADABLE:
                lines.append(t.schedule_unreadable.format(schedule=relevance.schedule_text))
            case NotamReason.SCHEDULE_OUTSIDE:
                lines.append(t.schedule_outside.format(schedule=relevance.schedule_text))
            case NotamReason.FLOOR_UNREFERENCED:
                lines.append(t.floor_unreferenced.format(floor=_floor_detail(relevance, t)))
            case NotamReason.FLOOR_ABOVE_FLIGHT:
                # `:.0f` and not `round()`: it is what the module printed before
                # this catalogue existed, down to how it breaks a tie.
                lines.append(
                    t.floor_above_flight.format(
                        floor_m=f"{relevance.floor_m:.0f}",
                        flight_m=f"{relevance.flight_m:.0f}",
                    )
                )
    return tuple(lines)
