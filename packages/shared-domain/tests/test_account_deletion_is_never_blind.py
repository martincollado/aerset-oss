# SPDX-License-Identifier: AGPL-3.0-or-later
"""Nobody confirms an irreversible deletion without being told what it takes.

Point 31 of review #168. `/studio/cuenta` opens a dialog that asks the API what
the deletion will carry off —documents, the subscription, the spots that stay on
the map— and it can fail: the API is another process, and the preview is one
call. What it did on failure was print «no hemos podido calcular qué se borrará»
AND leave the destructive button alive:

    const puede = escrito === email && !previa?.blocked_by;

With no preview, `previa?.blocked_by` is `undefined`, so the negation is `true`
and the gate came down to «has this person typed their own address?». The same
line was the client-side half of the `blocked_by` brake —the one that stops the
sole owner of an organisation with other people in it orphaning that studio— and
that half evaporated in exactly the moment it was most needed. The API re-checks
it (`routes/account.py`, and again inside `app_delete_account()`), so nothing was
ever destroyed that should not have been; what was on offer was a confirmation
made blind.

Nothing raises when this regresses. The dialog opens, the sentence is right, the
button is simply enabled — which is why it is pinned here by reading the source
rather than trusted to a review.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DIALOG = ROOT / "apps" / "web" / "src" / "components" / "layout" / "BorrarCuenta.tsx"


def source() -> str:
    return DIALOG.read_text(encoding="utf-8")


def test_the_file_is_still_the_one_this_test_is_about() -> None:
    """A guard reading a file that moved is a guard reading nothing (#196)."""
    body = source()
    assert "const puede =" in body, "the gate was renamed; this test reads it by name"
    assert "/api/cuenta/previa" in body, "the preview call moved out of this component"


def test_the_confirm_needs_a_preview_that_actually_arrived() -> None:
    """`previa !== null`, and not an optional chain that reads absent as fine."""
    gate = re.search(r"const puede =(.*?);", source(), re.S)
    assert gate, "the gate changed shape"
    expression = gate.group(1)
    assert "previa !== null" in expression, (
        f"with no preview the destructive button comes alive again: `const puede ={expression};`"
    )
    assert "previa?.blocked_by" not in expression, (
        "an optional chain reads «could not be asked» as «not blocked» — the "
        "exact failure this test exists for"
    )


def test_the_field_to_type_is_not_offered_without_a_preview() -> None:
    """The way in to the button is gated by the same fact as the button."""
    body = source()
    assert "{previa && !previa.blocked_by && (" in body, (
        "the confirmation field is painted on a screen that does not know what "
        "it is about to delete"
    )
