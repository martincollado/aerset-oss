# SPDX-License-Identifier: AGPL-3.0-or-later
"""The job board's pure half: the state machine, the copy and the deadlines.

No database here on purpose — that is `apps/api/tests/test_job_board_rls.py`'s
job. What is pinned is what a database cannot answer: that the derived state has
one precedence and not two, that the sentences this feature prints stay in the
voice of #223, and that the retention deadlines are numbers somebody chose.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest
from test_no_promises import CONSTRUCTIONS

from aerset_domain.errors import ValidationFailed
from aerset_domain.job_board import (
    CANNOT_PUBLISH_YET,
    DECLARED_HOURS_LABEL,
    DRAFT_KEPT_DAYS,
    FINISHED_KEPT_DAYS,
    NO_EDITING_ONCE_PUBLISHED,
    PUBLICATION_WINDOW_DAYS,
    REVEAL_IS_NOT_REVERSIBLE,
    REVEAL_KEPT_DAYS,
    WITHDRAWN_KEPT_DAYS,
    ApplicationState,
    DeclaredHours,
    EventKind,
    OperatedBy,
    Provenance,
    check_operated_by,
    check_region,
    consent_sentence,
    credential_sentence,
    declared_hours_text,
    expiry_for,
    parse_slot,
    provenance_of,
    state_of,
)
from aerset_domain.language import LOCALES
from aerset_domain.messages import refusal

# --- The derived state --------------------------------------------------------


def test_an_application_with_no_events_is_sent():
    assert state_of([]) is ApplicationState.SENT


@pytest.mark.parametrize(
    ("kinds", "expected"),
    [
        ([EventKind.SEEN], ApplicationState.SEEN),
        ([EventKind.SEEN, EventKind.REJECTED], ApplicationState.REJECTED),
        ([EventKind.SEEN, EventKind.ACCEPTED], ApplicationState.ACCEPTED),
        ([EventKind.ACCEPTED, EventKind.WITHDRAWN], ApplicationState.WITHDRAWN),
        ([EventKind.REJECTED, EventKind.WITHDRAWN], ApplicationState.WITHDRAWN),
    ],
)
def test_the_precedence_is_written_once_and_does_not_depend_on_arrival_order(kinds, expected):
    """`withdrawn` beats everything, including `accepted`.

    A pilot who can no longer go has to be able to say so and the state has to
    show it. Reversing the order of the same events changes nothing, which is the
    property an append-only log needs: events arrive when they arrive.
    """
    assert state_of([k.value for k in kinds]) is expected
    assert state_of([k.value for k in reversed(kinds)]) is expected


def test_an_unknown_event_does_not_change_the_state():
    """Fails towards the state that was already there rather than towards SENT."""
    assert state_of(["seen", "something_else"]) is ApplicationState.SEEN


# --- The operator that cannot be us -------------------------------------------


def test_the_platform_is_refused_by_the_SERVER_and_not_only_by_a_form():
    """Issue #157's lesson: a route that survives its own door is an open route."""
    with pytest.raises(ValidationFailed) as refused:
        check_operated_by(OperatedBy.PLATFORM.value)
    assert str(refused.value) == refusal("job_board.platform_is_not_an_operator", "es")
    assert refused.value.code == "job_board.platform_is_not_an_operator"
    assert check_operated_by("PRODUCTORA") is OperatedBy.PRODUCTION_COMPANY
    assert check_operated_by("PILOTO") is OperatedBy.PILOT


def test_a_word_that_is_not_in_the_vocabulary_is_a_422_and_not_a_500():
    with pytest.raises(ValidationFailed):
        check_operated_by("EL_PRIMO_DE_MI_CUNADO")
    with pytest.raises(ValidationFailed):
        check_region("Santander")
    with pytest.raises(ValidationFailed):
        parse_slot("PILOT:OPERATIONS_MANUAL")


# --- The declared hours -------------------------------------------------------


def test_the_declared_hours_carry_their_label_in_the_same_sentence():
    """Beside the number, never in a footnote: that is the whole of decision 2."""
    text = declared_hours_text(DeclaredHours.OVER_500.value)
    assert "más de 500 horas" in text
    assert DECLARED_HOURS_LABEL in text


def test_not_having_declared_is_a_GAP_and_never_a_zero():
    """A zero would read as «no tiene horas», which is a claim nobody made."""
    assert declared_hours_text(None) is None


def test_an_unknown_band_is_refused_by_name():
    with pytest.raises(ValidationFailed):
        declared_hours_text("UN_MONTON")


# --- The projection describes an archive, it never judges it -------------------


def test_provenance_prefers_confirmed_then_read_then_typed():
    assert provenance_of(True, "PENDING") is Provenance.CONFIRMED
    assert provenance_of(False, "DONE") is Provenance.READ
    assert provenance_of(False, "FAILED") is Provenance.TYPED
    assert provenance_of(False, None) is Provenance.TYPED


def test_the_credential_sentence_describes_a_file_and_says_nothing_about_the_law():
    present = credential_sentence(
        "PILOT:PILOT_COMPETENCE_A2", date(2027, 4, 30), Provenance.CONFIRMED
    )
    assert "archivado" in present
    assert "Competencia A2" in present
    assert "30/04/2027" in present

    absent = credential_sentence("PILOT:INSURANCE", None, None)
    assert "No aporta" in absent

    undated = credential_sentence("PILOT:INSURANCE", None, Provenance.TYPED)
    assert "sin fecha de caducidad anotada" in undated


def test_no_sentence_this_feature_prints_grants_permission():
    """Rule #223, checked against the SAME catalogue `test_no_promises.py` uses.

    A replica of the catalogue would be a second list and the two would part;
    imported, a construction added there covers this feature the same day.

    **And it adds what that sweep cannot see**: it walks string LITERALS, so a
    sentence composed at runtime — a slot label and a date dropped into a
    template — is invisible to it. These are the composed ones.
    """
    sentences = [
        CANNOT_PUBLISH_YET,
        NO_EDITING_ONCE_PUBLISHED,
        *(refusal("job_board.platform_is_not_an_operator", locale) for locale in LOCALES),
        REVEAL_IS_NOT_REVERSIBLE,
        DECLARED_HOURS_LABEL,
        credential_sentence("PILOT:PILOT_COMPETENCE_A2", date(2027, 4, 30), Provenance.CONFIRMED),
        credential_sentence("PILOT:INSURANCE", None, None),
        consent_sentence(studio="Estudio X", shares_credentials=True, shares_hours=True),
    ]
    for sentence in sentences:
        for name, (pattern, destination) in CONSTRUCTIONS.items():
            assert not re.search(pattern, sentence, re.IGNORECASE), (
                f"«{sentence}» matches the forbidden shape «{name}». "
                f"The target shape is: {destination}"
            )


def test_the_402_of_publishing_says_what_is_OPEN_next_to_what_is_shut():
    """A shut door that does not name the open one reads as a broken product."""
    assert "Estudio" in CANNOT_PUBLISH_YET and "Productora" in CANNOT_PUBLISH_YET
    assert "gratis" in CANNOT_PUBLISH_YET.lower()
    # And no amount: the price is Stripe's (`test_money_authority.py`).
    assert "€" not in CANNOT_PUBLISH_YET


def test_the_consent_sentence_grows_with_what_is_actually_shared():
    """It is the opt-in itself, so it can only ever promise what was switched on."""
    bare = consent_sentence(studio="Estudio X", shares_credentials=False, shares_hours=False)
    assert "nombre y apellidos" in bare
    assert "horas" not in bare

    whole = consent_sentence(studio="Estudio X", shares_credentials=True, shares_hours=True)
    assert "nunca los PDF" in whole
    assert DECLARED_HOURS_LABEL in whole
    assert "cambiar tus documentos después no cambia lo enviado" in whole


# --- The expiry and the deadlines ---------------------------------------------


def test_the_expiry_never_outlives_the_shoot_and_never_the_window():
    today = date(2026, 8, 20)
    far = today + timedelta(days=365)
    assert expiry_for(far, today) == today + timedelta(days=PUBLICATION_WINDOW_DAYS)

    near = today + timedelta(days=5)
    assert expiry_for(near, today) == near


def test_a_requested_expiry_may_only_bring_it_FORWARD():
    """An offerer can say «this closes on Friday», never «this stays up a year»."""
    today = date(2026, 8, 20)
    far = today + timedelta(days=365)
    assert expiry_for(far, today, today + timedelta(days=3)) == today + timedelta(days=3)
    assert expiry_for(far, today, far) == today + timedelta(days=PUBLICATION_WINDOW_DAYS)


def test_the_five_deadlines_are_numbers_somebody_chose():
    """Pinned so that moving one is a deliberate act with this test in the diff.

    The reveal is the owner's decision 4 and the shortest of the five on purpose:
    it is the most sensitive thing this feature stores and the one with the
    shortest useful life.
    """
    assert REVEAL_KEPT_DAYS == 90
    assert WITHDRAWN_KEPT_DAYS == 30
    assert DRAFT_KEPT_DAYS == 90
    assert FINISHED_KEPT_DAYS == 365
    assert REVEAL_KEPT_DAYS < FINISHED_KEPT_DAYS, (
        "the revealed detail cannot outlive the trace that explains it"
    )
