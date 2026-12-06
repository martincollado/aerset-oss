# SPDX-License-Identifier: AGPL-3.0-or-later
"""Why this concern is on the panel, said in the language the reader is owed.

Issue **#236**, the last bite. This is the EDGE of
`aerset_domain.flight_conditions`: that module takes the numbers and decides
which of six factors crossed a threshold, answering with facts and the key of
each concern, and this one turns those into the sentence a pilot reads next to
the red mark.

## Why it is a separate module and not four lines inside `flight_conditions.py`

The same frontier `notam_notes.py` draws, for a weaker but still real version of
the same reason. `flight_conditions.py` is not on
`test_i18n_frontier.py::NORMATIVE_SURFACES` and should not be — its own header
says the thresholds are «GENERIC AND OPERATIONAL, NOT LEGAL», and the one figure
with a regulatory anchor is quoted as what STS-02 requires rather than as
permission. What it IS, is pure: no I/O, no clock reads, and no idea who is
looking. A locale reaching into `assess()` would be the first argument that has
nothing to do with the weather, and the second one would be easier.

It is also not a helper inside `routes/geo.py`, and that is the half measured
rather than assumed: `assess()` has two callers in that file already — the shoot
window and the hour-by-hour strip — and #229's operational checklist composes
from the same facts. A second composer is a second wording, and two wordings of
one concern drift apart without anything going red.

## One wording, two languages — and the SPANISH did not move a byte

Every sentence in the catalogue was cut character for character out of
`assess()` as it stood before it existed, and `test_flight_condition_notes.py`
holds all twenty-one against a baseline read from the previous state of the tree
with `git show`. Comparing the catalogue with itself would have passed whatever
it said; that is the discipline `test_quota_messages.py` set for the eight 402s
and `test_refusal_catalogue.py` for the hundred and fifty-eight refusals.

## The FIGURES are shaped here, and exactly as the engine used to shape them

`:.0f` for metres per second and degrees, `:.1f` for the kilometres of
visibility, `:.0%` for a share of the aircraft's own limit. No thousands
separator anywhere: none of these numbers reaches four digits, and a separator
moved into one would be a figure changing shape between two people reading the
same shoot. The aircraft's NAME is not translated — it is what the operator
typed into their fleet, and `test_flight_conditions.py` has pinned since the
beginning that a generic message must not claim to be a named aircraft's.
"""

from __future__ import annotations

from aerset_domain.flight_conditions import Concern, ConcernNote, Factor
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import condition_note

#: The notes whose sentence quotes the measurement as a SHARE of the ceiling
#: («el 83% de los 12 m/s de tu Mavic 3 Pro»). It is a set and not a computed
#: property of the concern because the share is only meaningful against an
#: aircraft's own published figure: printing «83% of the usual limit» would give
#: a generic envelope the authority of a datasheet.
SHARE_OF_THE_LIMIT = frozenset(
    {
        ConcernNote.GUSTS_CAUTION_OWN,
        ConcernNote.WIND_CAUTION_NAMED,
        ConcernNote.WIND_CAUTION_OWN,
    }
)


def _figures(concern: Concern) -> dict[str, str]:
    """The holes of one sentence, formatted as the engine used to format them.

    Every hole that CAN be filled is filled, whether or not this particular
    sentence has it: `str.format` ignores what it was not asked for, and the
    alternative is twenty-one branches saying which of three names each key
    wants — a second place where a key and its sentence have to agree, which is
    the thing `ConcernNote` exists to remove.
    """
    # Metres in, kilometres on screen: the conversion is the composer's because
    # it is a matter of how the number reads, not of what was measured.
    value = (
        f"{concern.measured / 1000:.1f}"
        if concern.factor is Factor.VISIBILITY
        else f"{concern.measured:.0f}"
    )
    holes = {"value": value}
    if concern.limit is not None:
        holes["limit"] = f"{concern.limit:.0f}"
        if concern.note in SHARE_OF_THE_LIMIT and concern.limit:
            holes["share"] = f"{concern.measured / concern.limit:.0%}"
    if concern.aircraft is not None:
        holes["craft"] = concern.aircraft
    if concern.height is not None:
        holes["height"] = f"{concern.height}"
    return holes


def concern_note(concern: Concern, locale: Locale = DEFAULT_LOCALE) -> str:
    """One concern, as the sentence that explains it.

    The default locale is Spanish rather than a required argument because the
    only callers with no reader are the domain tests; every serving path has a
    `Principal` and passes `principal.locale`, and
    `test_refusal_catalogue.py::test_no_route_decides_a_language_by_omission` is
    what stops that default from becoming the place a decision hides.

    It cannot raise. A key with no sentence behind it would be a `KeyError`
    thrown while answering «is today a day to go out» — the safety function of
    this product failing to load over a footnote — so the accessor answers with
    the key and `test_flight_condition_notes.py` is what makes that impossible
    instead, by crossing the twenty-one members against the catalogue in both
    directions.
    """
    return condition_note(concern.note.value, locale, **_figures(concern))
