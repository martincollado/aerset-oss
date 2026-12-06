# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the weight and the class of a device in the inventory come from.

A device does NOT have to be in the catalog (issue #78): an old drone, a
home-made build or a brand we do not cover are registered by hand and work for
everything. What does have to be exact is what we ASSERT about its two sensitive
numbers, because the permit engine reads them.

The one-line rule: `CATALOG` means «esto sigue siendo, hoy, lo que verificamos
nosotros». Anything else is `USER`.
"""

from aerset_domain.catalog import (
    claims_a_class_label,
    normalize_eas_class,
    resolve_specs_source,
)
from aerset_domain.enums import SPEC_SOURCE_RANK, SpecSource, worst_spec_source

CATALOG = {"catalog_weight_g": 249, "catalog_eas_class": "C0"}

#: The unit's owner has said their aircraft carries the physical class label.
#: Written out at every call site on purpose: the parameter has no default
#: (issue #232), so nobody can inherit an answer they never gave.
CONFIRMED = {"class_label_confirmed": True}
NOT_CONFIRMED = {"class_label_confirmed": False}


def test_the_same_numbers_as_the_catalog_are_the_catalogs() -> None:
    assert (
        resolve_specs_source(**CATALOG, weight_g=249, eas_class="C0", **CONFIRMED)
        is SpecSource.CATALOG
    )


def test_correcting_the_weight_turns_it_into_the_operators_own_datum() -> None:
    """The form invites correcting it —«verifica el peso real de tu unidad»— and
    it is right to: the engine looks at the device that flies, not at the
    brochure. But from then on the number is no longer ours, even though the
    model is still the same."""
    assert (
        resolve_specs_source(**CATALOG, weight_g=252, eas_class="C0", **CONFIRMED)
        is SpecSource.USER
    )


def test_changing_the_class_too() -> None:
    assert (
        resolve_specs_source(**CATALOG, weight_g=249, eas_class="C1", **CONFIRMED)
        is SpecSource.USER
    )


def test_with_no_catalog_row_the_datum_is_the_users() -> None:
    """And `USER`, not `UNKNOWN`: here it is perfectly well known who put the
    number in. `UNKNOWN` is only for what was written before this existed."""
    assert (
        resolve_specs_source(
            catalog_weight_g=None,
            catalog_eas_class=None,
            weight_g=900,
            eas_class="LEGACY",
            **NOT_CONFIRMED,
        )
        is SpecSource.USER
    )


def test_a_device_with_no_weight_cannot_claim_the_catalog() -> None:
    assert (
        resolve_specs_source(**CATALOG, weight_g=None, eas_class="C0", **CONFIRMED)
        is SpecSource.USER
    )


def test_legacy_and_empty_are_the_same_fact() -> None:
    """The trap that would have marked as «dato propio» every legacy model just
    picked from the catalog: the catalog stores NULL where the inventory stores
    LEGACY, and raw those two fields never coincide."""
    assert normalize_eas_class(None) == "LEGACY"
    assert normalize_eas_class("") == "LEGACY"
    assert normalize_eas_class(" c1 ") == "C1"
    assert (
        resolve_specs_source(
            catalog_weight_g=410,
            catalog_eas_class=None,
            weight_g=410,
            eas_class="LEGACY",
            **NOT_CONFIRMED,
        )
        is SpecSource.CATALOG
    )


# ---------------------------------------------------------------------------
# The class marking is the UNIT's, not the model's (issue #232)
# ---------------------------------------------------------------------------


def test_a_class_nobody_confirmed_is_NOT_the_catalogs() -> None:
    """The bug, in one line.

    Both numbers match the catalog row and the answer is still not `CATALOG`,
    because a catalog row cannot see a label stuck on an airframe. The same
    reference sold before and after certification is the same row here and two
    different aircraft out there.
    """
    assert (
        resolve_specs_source(**CATALOG, weight_g=249, eas_class="C0", **NOT_CONFIRMED)
        is SpecSource.UNKNOWN
    )


def test_and_it_is_UNKNOWN_rather_than_USER() -> None:
    """`USER` would say the owner typed it, and that is precisely what did not
    happen — the picker did. `UNKNOWN` is migration 0055's own word for a number
    whose author does not appear anywhere, and it ranks worst, so a shoot leaning
    on it warns while the question goes unanswered."""
    source = resolve_specs_source(**CATALOG, weight_g=249, eas_class="C0", **NOT_CONFIRMED)
    assert worst_spec_source([SpecSource.CATALOG, source]) is source


def test_an_UNMARKED_aircraft_needs_no_confirmation() -> None:
    """`LEGACY` claims no label, so there is nothing to confirm — and it is the
    safe side anyway: over 250 g it is what blocks urban flight. Asking for a
    confirmation here would turn the fail-closed answer into the expensive one."""
    assert (
        resolve_specs_source(
            catalog_weight_g=900,
            catalog_eas_class=None,
            weight_g=900,
            eas_class="LEGACY",
            **NOT_CONFIRMED,
        )
        is SpecSource.CATALOG
    )


def test_what_counts_as_CLAIMING_a_label() -> None:
    """The one frontier, shared by the derivation, the server gate and the SQL
    `CHECK` of migration 0090. `LEGACY` and «no consta» claim nothing; a class
    does."""
    assert claims_a_class_label("C0") is True
    assert claims_a_class_label(" c5 ") is True
    assert claims_a_class_label("LEGACY") is False
    assert claims_a_class_label(None) is False
    assert claims_a_class_label("") is False


def test_the_confirmation_does_not_rescue_a_corrected_weight() -> None:
    """The two questions stay separate. Confirming the label says nothing about
    the weight, so a corrected weight still drops the row to `USER` — otherwise
    a tick box would have bought back a provenance it never earned."""
    assert (
        resolve_specs_source(**CATALOG, weight_g=252, eas_class="C0", **CONFIRMED)
        is SpecSource.USER
    )


def test_the_WORST_provenance_wins() -> None:
    """When several aircraft feed the same datum, the least verified one rules.

    Fail-closed, and for a concrete reason: the weight the engine uses is the
    largest, so a hand-typed 200 g on a drone that weighs 900 does not win the
    `max()` and it is exactly the one that would hide the paperwork.
    """
    assert worst_spec_source([SpecSource.CATALOG, SpecSource.USER]) is SpecSource.USER
    assert worst_spec_source([SpecSource.USER, SpecSource.UNKNOWN]) is SpecSource.UNKNOWN
    assert worst_spec_source([SpecSource.CATALOG]) is SpecSource.CATALOG
    # With nothing to order there is no provenance, which is not the same as a bad one.
    assert worst_spec_source([]) is None


def test_the_ordering_covers_every_value() -> None:
    """A new value with no place in the ranking would blow `worst_spec_source` up
    with a KeyError in the middle of an evaluation."""
    assert set(SPEC_SOURCE_RANK) == set(SpecSource)
