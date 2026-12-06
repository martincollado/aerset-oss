# SPDX-License-Identifier: AGPL-3.0-or-later
"""Recognition PROPOSES the type; the person is the one in charge (issue #82).

The rule is the same one that already governed the dates —`confirmed` separates
a suggestion from a fact— but here the price of getting it wrong is different
and that is why it is pinned separately: a misread date shows on the screen, a
badly set type changes which paperwork is on record as backing a flight.
"""

import pytest

from aerset_api.documents.extract import PROPOSABLE_KINDS, _proposed_kind
from aerset_api.routes.documents import _kind_final, _validate_slot
from aerset_domain.enums import DocumentCategory, DocumentKind, KindConfidence
from aerset_domain.errors import ValidationFailed

PILOT = DocumentCategory.PILOT
PERMISOS = DocumentCategory.FLIGHT_PERMIT


def read_text(kind: str | None, confidence: str | None = KindConfidence.HIGH.value) -> dict:
    return {"kind": kind, "kind_confidence": confidence}


class TestWhatTheModelReturnsIsCheckedAgain:
    """What a model answers is untrusted content, just as in the chat. That the
    list travelled inside the prompt is no guarantee of anything."""

    def test_a_type_from_the_list_passes_with_its_confidence(self):
        assert _proposed_kind({"kind": "INSURANCE", "confidence": "HIGH"}) == (
            "INSURANCE",
            KindConfidence.HIGH.value,
        )

    def test_the_confidence_is_also_understood_in_spanish(self):
        """The prompt is in Spanish; a model answering «ALTA» is the predictable
        thing, and reading that as silence would send everything to
        `UNCLASSIFIED` without anything failing."""
        assert _proposed_kind({"kind": "INSURANCE", "confidence": "alta"}) == (
            "INSURANCE",
            KindConfidence.HIGH.value,
        )

    def test_an_invented_type_is_read_as_if_it_had_not_answered(self):
        assert _proposed_kind({"kind": "SEGURO_DE_DRON", "confidence": "ALTA"}) == (None, None)

    def test_a_real_but_NOT_proposable_type_does_not_pass_either(self):
        """`OTHER` and `UNCLASSIFIED` are valid values of the column and even so
        the model cannot choose them: the first backs a rule and the second is
        what WE put there when this does not answer."""
        for forbidden in (DocumentKind.OTHER, DocumentKind.UNCLASSIFIED):
            assert forbidden not in PROPOSABLE_KINDS
            assert _proposed_kind({"kind": forbidden.value, "confidence": "ALTA"}) == (None, None)

    def test_with_no_declared_confidence_it_is_read_as_LOW_and_not_HIGH(self):
        """Whoever does not say how sure they are has not said «mucho»."""
        assert _proposed_kind({"kind": "EARO"}) == ("EARO", KindConfidence.LOW.value)


class TestWhoIsInCharge:
    def test_what_the_person_chooses_always_wins(self):
        elegido = DocumentKind.OPERATOR_REGISTRATION
        assert _kind_final(elegido, read_text("INSURANCE"), PILOT) == "OPERATOR_REGISTRATION"

    def test_with_no_choice_and_high_confidence_the_proposal_is_written(self):
        assert _kind_final(None, read_text("PILOT_COMPETENCE_A2"), PILOT) == "PILOT_COMPETENCE_A2"

    def test_a_MEDIUM_confidence_is_not_enough(self):
        """On purpose. It is a self-assessment by the model, not a measurement,
        and the datum that decides is one of those that change what paperwork is
        demanded."""
        proposal = read_text("PILOT_COMPETENCE_A2", KindConfidence.MEDIUM.value)
        assert _kind_final(None, proposal, PILOT) == "UNCLASSIFIED"

    def test_with_no_proposal_it_falls_to_UNCLASSIFIED_and_not_to_OTHER(self):
        """The whole difference: `OTHER` backs the protected-area authorisation,
        `UNCLASSIFIED` backs nothing."""
        assert _kind_final(None, read_text(None, None), PERMISOS) == "UNCLASSIFIED"
        assert _kind_final(None, {}, PERMISOS) == "UNCLASSIFIED"

    def test_a_proposal_from_another_folder_does_not_move_the_paper_between_folders(self):
        """The folder was chosen by a person; the type was not."""
        assert _kind_final(None, read_text("EARO"), PILOT) == "UNCLASSIFIED"


class TestTheFrontDoor:
    """Until this issue `kind` was free text into a `varchar(40)`: any string got
    in and the row ended up outside every vocabulary without raising an error. No
    rule reads it, so the document existed backing nothing.

    The language is NAMED at every call since issue #226: `_validate_slot` takes
    it keyword-only and without a default on purpose, so its one caller in
    production cannot leave the reader to a signature.
    """

    def test_an_unknown_type_is_a_422_and_not_a_mute_row(self):
        with pytest.raises(ValidationFailed):
            _validate_slot("PILOT", "PEPE", locale="es")

    def test_an_unknown_folder_too(self):
        with pytest.raises(ValidationFailed):
            _validate_slot("CAJON", "INSURANCE", locale="es")

    def test_a_type_from_the_other_folder_does_not_slip_through(self):
        with pytest.raises(ValidationFailed):
            _validate_slot("PILOT", "EARO", locale="es")

    def test_empty_means_detect_it_yourself_and_is_not_an_error(self):
        assert _validate_slot("PILOT", "", locale="es") == (PILOT, None)

    def test_the_historical_values_are_still_selectable(self):
        """0066 reclassifies nothing, so what is already stored has to remain
        storable and editable."""
        assert (
            _validate_slot("PILOT", "QUALIFICATION", locale="es")[1] is DocumentKind.QUALIFICATION
        )
        assert _validate_slot("FLIGHT_PERMIT", "STS_DECLARATION", locale="es")[1] is (
            DocumentKind.STS_DECLARATION
        )
