# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading OurAirports' frequency file (#341), against rows RECORDED from it.

`fixtures/ourairports/airport-frequencies-sample.csv` is the real file's header and
real rows of eight Spanish idents plus five foreign ones, fetched from
`davidmegginson.github.io/ourairports-data/airport-frequencies.csv` on 2026-10-01
(the file's `Last-Modified` was 2026-09-30). Public domain.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aerset_domain import aerodrome_frequencies as ourairports

SAMPLE = Path(__file__).parent / "fixtures" / "ourairports" / "airport-frequencies-sample.csv"


def test_the_recorded_file_is_read_whole() -> None:
    rows = ourairports.parse_csv(SAMPLE.read_text())
    assert len(rows) == 37
    lexj = [r for r in rows if r.airport_ident == "LEXJ"]
    assert {(r.kind, r.frequency) for r in lexj} == {
        ("APP", "118.375"),
        ("GND", "121.7"),
        ("TWR", "118.1"),
    }
    # TEXT, never a float: the digits are the source's.
    assert all(isinstance(r.frequency, str) for r in rows)
    assert all(r.notation == "MHZ" for r in rows)


def test_a_row_without_a_description_keeps_none() -> None:
    rows = ourairports.parse_csv(SAMPLE.read_text())
    (arcal,) = [r for r in rows if r.airport_ident == "01FL"]
    assert arcal.description is None


@pytest.mark.parametrize(
    "body",
    [
        "",
        "   \n",
        '"id","airport_ref","airport_ident","type","description"\n1,2,"LEXJ","TWR","x"\n',
        '"id","airport_ref","airport_ident","type","description","frequency_mhz"\n',
        "<html>maintenance</html>",
    ],
)
def test_a_foreign_shape_is_refused_never_read_as_no_frequencies(body: str) -> None:
    with pytest.raises(ourairports.UnreadableFrequencies):
        ourairports.parse_csv(body)


def test_a_row_missing_what_identifies_it_is_dropped() -> None:
    assert ourairports.to_frequency({"id": "1", "airport_ident": "LEXJ", "type": "TWR"}) is None
    assert (
        ourairports.to_frequency(
            {"id": "1", "airport_ident": "LEXJ", "type": " ", "frequency_mhz": "118.1"}
        )
        is None
    )


@pytest.mark.parametrize(
    ("kind", "service"),
    [
        ("TWR", "TWR"),
        ("twr", "TWR"),
        ("Tower", "TWR"),
        ("Approach", "APP"),
        ("LEZG_APP", "APP"),
        ("LEHC_AFIS", "AFIS"),
        ("ATIS DEP", "ATIS"),
        ("GMC", "GND"),
        ("CTAF", "CTAF"),
        # Never guessed: an INFO might be an AFIS, a RADIO might be a CTAF.
        ("INFO", "OTHER"),
        ("RADIO", "OTHER"),
        ("UNIC", "OTHER"),
        ("A/G", "OTHER"),
        ("auto informacion", "OTHER"),
        (None, "OTHER"),
    ],
)
def test_the_service_is_folded_conservatively(kind, service) -> None:
    assert ourairports.service_of(kind) == service


def test_the_six_services_sort_first_in_the_owners_order() -> None:
    kinds = ["UNIC", "GND", "TWR", "CTAF", "APP", "ATIS", "LEHC_AFIS"]
    ordered = sorted(kinds, key=ourairports.service_rank)
    assert ordered == ["APP", "TWR", "LEHC_AFIS", "ATIS", "GND", "CTAF", "UNIC"]
