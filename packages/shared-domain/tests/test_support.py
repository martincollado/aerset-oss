# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is accepted from a support form, and what is answered to whoever filled
it in.

The property that breaks most often comes first: **the paragraphs survive**. A
well written bug report carries numbered steps, and collapsing its line breaks
turns it into a brick — with no error, no warning and no way of getting it back,
because what is stored is the result.
"""

import pytest

from aerset_domain.support import (
    KIND_LABELS,
    MAX_BODY,
    STATUS_LABELS,
    TICKET_KINDS,
    TICKET_STATUSES,
    InvalidTicket,
    clean_message,
    clean_ticket,
)


def _data(**changes) -> dict:
    base = {
        "subject": "No puedo guardar el rodaje",
        "kind": "problema",
        "body": "Le doy a guardar y no pasa nada.",
        "path": "/studio/rodajes",
    }
    return {**base, **changes}


def test_the_paragraphs_survive():
    t = clean_ticket(_data(body="Paso 1: entro.\n\nPaso 2: guardo.\n\nPaso 3: nada."))
    assert t.body == "Paso 1: entro.\n\nPaso 2: guardo.\n\nPaso 3: nada."


def test_extra_line_breaks_are_collapsed():
    """Three breaks in a row are a slip of the finger, not a paragraph."""
    t = clean_ticket(_data(body="Uno.\n\n\n\n\nDos."))
    assert t.body == "Uno.\n\nDos."


def test_the_subject_is_one_line():
    t = clean_ticket(_data(subject="  No   puedo\nguardar  "))
    assert t.subject == "No puedo guardar"


def test_with_no_subject_there_is_no_ticket():
    with pytest.raises(InvalidTicket, match="asunto"):
        clean_ticket(_data(subject="   "))


def test_with_no_message_there_is_no_ticket():
    """A ticket with no message would be an empty row in an inbox, and whoever
    opened it would believe they had told us something."""
    with pytest.raises(InvalidTicket, match="Cuéntanos"):
        clean_ticket(_data(body="\n\n  \n"))


def test_the_kind_has_to_be_one_of_the_three():
    with pytest.raises(InvalidTicket, match="Elige"):
        clean_ticket(_data(kind="urgentisimo"))


def test_the_path_is_optional():
    """A ticket opened from the mail or from a phone does not carry it, and
    rejecting it for that would be closing the door this exists to open."""
    assert clean_ticket(_data(path="")).path is None


def test_a_message_that_is_too_long_is_rejected_with_words():
    with pytest.raises(InvalidTicket, match="caracteres"):
        clean_message("x" * (MAX_BODY + 1))


def test_the_vocabularies_are_complete():
    """Three places paint these names —the studio, the panel and the database—
    and a list missing a label shows the raw value."""
    assert set(STATUS_LABELS) == set(TICKET_STATUSES)
    assert set(KIND_LABELS) == set(TICKET_KINDS)
