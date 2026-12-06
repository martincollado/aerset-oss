# SPDX-License-Identifier: AGPL-3.0-or-later
"""Annex VI is 74 and NOT 78, and the four that are missing are named (#239).

The list in `aerset_domain.occurrences` is a transcription of a normative text
that was pruned on purpose, and a pruned official list stops being one the moment
the pruning stops being stated. So this file pins both halves:

- the list is **74**, which is decision 3 of 2026-09-09;
- and **74 + 4 == 78**, which is what stops a list that quietly shrank to 73 next
  year from still calling itself «the annex». Asserting 74 alone would pass on a
  list somebody had trimmed twice.

The second family of assertions is about PROVENANCE. `test_catalog_sources.py`
and `volmet.py` already carry this discipline for a curated constant: the source,
the vintage and the day it was read travel with the data, because a normative
sentence with no citation is our sentence.
"""

from __future__ import annotations

import re
from collections import Counter

from aerset_domain.occurrences import (
    ANNEX_VI,
    ANNEX_VI_BY_CODE,
    ANNEX_VI_FULL_COUNT,
    ANNEX_VI_REMARK_1,
    ANNEX_VI_REMARK_2,
    ANNEX_VI_REVIEWED_AT,
    ANNEX_VI_SOURCE_URL,
    ANNEX_VI_VINTAGE,
    PHASES_BY_SECTION,
    PRIVATE_COLUMNS,
    PRUNED_COUNT,
    PRUNED_SUBSECTION,
    PUBLIC_COLUMNS,
    SECTION_BY_NUMBER,
    SUBSECTION_LABEL,
    SUGGESTED_CODE_BY_EVENT,
    FlightPhase,
    OccurrenceClass,
    OccurrenceSection,
    phase_from_flight_mode,
    phases_for,
)

#: What each section of the annex holds AFTER the pruning, counted over the
#: official Spanish text on 2026-09-09. Written out rather than derived from the
#: tuple: a count taken from the thing being counted asserts nothing.
PER_SECTION = {
    OccurrenceSection.AIR_OPS: 28,
    OccurrenceSection.TECHNICAL: 11,
    OccurrenceSection.ATM_ANS: 6,
    OccurrenceSection.EMERGENCY: 8,
    OccurrenceSection.ENVIRONMENT: 9,
    OccurrenceSection.USPACE: 10,
    OccurrenceSection.OTHER: 1,
    OccurrenceSection.INFOSEC: 1,
}


def test_the_list_is_seventy_four_and_not_seventy_eight() -> None:
    """Decision 3 of #239, pinned from both ends."""
    assert len(ANNEX_VI) == 74
    assert len(ANNEX_VI) + PRUNED_COUNT == ANNEX_VI_FULL_COUNT == 78


def test_the_pruned_subsection_is_gone_and_only_that_one() -> None:
    """§1.5, «operaciones con ocupantes a bordo». Nothing else was removed.

    Checked by PREFIX and not by counting, because the failure this protects
    against is the opposite one: somebody re-adding the four, or removing a fifth
    entry from a neighbouring sub-section while «cleaning up».
    """
    assert not [e for e in ANNEX_VI if e.code.startswith(f"{PRUNED_SUBSECTION}.")]
    assert Counter(e.section for e in ANNEX_VI) == PER_SECTION


def test_every_code_is_unique_and_well_formed() -> None:
    """The code is what gets STORED, so two entries under one is a row nobody can
    resolve. The shape is the annex's own numbering and it has to fit
    `occurrences.occurrence_code`, a `varchar(12)`."""
    codes = [e.code for e in ANNEX_VI]
    assert len(set(codes)) == len(codes)
    assert len(ANNEX_VI_BY_CODE) == len(codes)
    assert all(re.fullmatch(r"\d+(\.\d+){1,2}", c) for c in codes)
    assert max(len(c) for c in codes) <= 12


def test_every_entry_carries_the_official_sentence() -> None:
    """A transcription with an empty entry is a list with a hole in it, and a
    truncated one is a normative sentence we shortened."""
    for entry in ANNEX_VI:
        assert entry.text.strip(), entry.code
        assert entry.text.endswith((".", "].")), entry.code
        assert entry.section is SECTION_BY_NUMBER[entry.code.split(".")[0]]


def test_the_provenance_travels_with_the_text() -> None:
    """Where it is from, which text, and when a person read it. Plus Observation
    2 VERBATIM — the sentence that says this annex does not reach our customers,
    which is the one a screen has to be able to show beside the list."""
    assert ANNEX_VI_SOURCE_URL.startswith("http://data.europa.eu/eli/")
    assert "2026/1821" in ANNEX_VI_VINTAGE
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", ANNEX_VI_REVIEWED_AT)
    assert "certificado o una declaración para el diseño" in ANNEX_VI_REMARK_2
    assert "2018/1139" in ANNEX_VI_REMARK_2
    # Observation 1 is what stops the section being read as a filter.
    assert "no debe ser interpretada" in ANNEX_VI_REMARK_1


def test_every_entry_resolves_to_a_phase_and_the_phases_are_ours() -> None:
    """The derivation of decision 5, checked in both directions.

    `POST_FLIGHT` is deliberately unreachable from any code and that is asserted
    rather than left to be discovered: the annex has no post-flight occurrence, so
    a mapping that produced one would mean somebody had invented an entry.
    """
    for entry in ANNEX_VI:
        suggested = phases_for(entry.code)
        assert suggested, entry.code
        assert all(isinstance(p, FlightPhase) for p in suggested)
    reachable = {p for e in ANNEX_VI for p in phases_for(e.code)}
    assert FlightPhase.POST_FLIGHT not in reachable
    assert reachable == {
        FlightPhase.PLANNING,
        FlightPhase.TAKEOFF,
        FlightPhase.LANDING,
        FlightPhase.IN_FLIGHT,
    }
    # An unknown code answers nothing rather than raising: this feeds a draft.
    assert phases_for("9.9.9") == ()
    assert set(PHASES_BY_SECTION) >= {e.subsection or e.code.split(".")[0] for e in ANNEX_VI}


def test_the_two_sections_the_annex_divides_have_their_headings() -> None:
    """`1.2` means nothing; «Despegue y aterrizaje…» means what it says."""
    divided = {e.subsection for e in ANNEX_VI if e.subsection}
    assert divided == set(SUBSECTION_LABEL)


def test_the_class_default_is_a_value_of_the_standard() -> None:
    """`NOT_DETERMINED` is ECCAIRS code 500 and not our way of saying «vacío»,
    which is what makes «no lo sé todavía» expressible without inventing it."""
    assert OccurrenceClass.NOT_DETERMINED in OccurrenceClass
    assert len(OccurrenceClass) == 7


def test_the_two_column_sets_do_not_overlap_and_do_not_leak() -> None:
    """The de-identification, checked as a partition.

    A column in both lists would be a decision written twice, and the two would
    part. And the four that matter most are pinned by name: this is the assertion
    that fails if somebody «tidies» `created_by` or a narrative into the public
    half — which no route review would catch, because both lists read plausibly.
    """
    assert not set(PUBLIC_COLUMNS) & set(PRIVATE_COLUMNS)
    for column in ("created_by", "handler_user_id", "narrative_private", "flight_id", "title"):
        assert column in PRIVATE_COLUMNS, column
    assert "narrative_public" in PUBLIC_COLUMNS


def test_the_black_box_suggestion_is_deliberately_almost_empty() -> None:
    """One entry, and every code it names is in the annex.

    The count is pinned because the risk here is growth by good intentions: a
    suggestion that is wrong puts an official label on somebody's report that they
    did not choose. `SUGGESTED_CODE_BY_EVENT`'s docstring lists what was
    considered and left out, and adding one means arguing with that list.
    """
    assert len(SUGGESTED_CODE_BY_EVENT) == 1
    assert SUGGESTED_CODE_BY_EVENT["link_loss"] == "2.1.4"
    assert all(code in ANNEX_VI_BY_CODE for code in SUGGESTED_CODE_BY_EVENT.values())


def test_the_flight_mode_never_refuses_and_defaults_to_in_flight() -> None:
    """It fills a draft, so an unknown mode is `IN_FLIGHT` and never an error."""
    assert phase_from_flight_mode("AutoTakeoff") is FlightPhase.TAKEOFF
    assert phase_from_flight_mode("AutoLanding") is FlightPhase.LANDING
    assert phase_from_flight_mode("GPS_Atti") is FlightPhase.IN_FLIGHT
    assert phase_from_flight_mode(None) is FlightPhase.IN_FLIGHT
    assert phase_from_flight_mode("Unknown(42)") is FlightPhase.IN_FLIGHT
