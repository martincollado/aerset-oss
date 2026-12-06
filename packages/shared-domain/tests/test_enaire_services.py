# SPDX-License-Identifier: AGPL-3.0-or-later
"""ENAIRE's directories, the pure half (2026-10-19): what is known, what is new, what is unreadable.

The listings are the real answers of `ENP?f=json` and `NSF_SRV?f=json` recorded with
`curl` on 2026-10-19 (no personal data in either). The weekly job and its network are
tested in `apps/worker/tests/test_enaire_services.py`.
"""

import json
from pathlib import Path

import pytest

from aerset_domain import enaire_services as es

FIXTURES = Path(__file__).parent / "fixtures" / "enaire"
ENP = json.loads((FIXTURES / "enp_services.json").read_text(encoding="utf-8"))
NSF = json.loads((FIXTURES / "nsf_srv_services.json").read_text(encoding="utf-8"))


def test_the_recorded_listings_are_exactly_what_the_code_knows() -> None:
    """If this fails, `KNOWN` and the recordings disagree and the job would be wrong."""
    found = es.parse_listing("ENP", ENP) + es.parse_listing("NSF_SRV", NSF)
    assert set(found) == set(es.KNOWN)
    assert len(found) == 6


# --- the pure half ------------------------------------------------------------------


def test_only_an_environmental_name_without_test_in_it_is_the_definitive_service() -> None:
    def key(name: str) -> es.ServiceKey:
        return es.ServiceKey(name, "MapServer")

    assert es.is_definitive_environmental(key("ENP/ZGUAS_Medioambiental"))
    assert es.is_definitive_environmental(key("NSF_SRV/ZG_Medioambientales_V1"))
    assert not es.is_definitive_environmental(key("ENP/ZGUAS_Medioambiental_pruebas"))
    assert not es.is_definitive_environmental(key("NSF_SRV/SRV_UAS_ZG_V3"))
    assert not es.is_definitive_environmental(key("ENP/ENP_APP_Local_V4"))


def test_tokens_round_trip_and_a_garbled_one_is_dropped() -> None:
    key = es.ServiceKey("NSF_SRV/SRV_UAS_ZG_data_V2", "MapServer")
    assert es.ServiceKey.from_token(key.token) == key
    assert es.ServiceKey.from_token("sin-separador") is None
    assert es.ServiceKey.from_token("|MapServer") is None


def test_the_same_name_with_another_type_is_another_service() -> None:
    found = es.parse_listing("NSF_SRV", NSF)
    extra = es.ServiceKey("NSF_SRV/SRV_UAS_ZG_V1", "ImageServer")
    assert es.new_services([*found, extra]) == [extra]
    assert es.new_services([*found, extra], already_told=frozenset({extra})) == []


def test_a_folder_is_keyed_under_its_root_and_is_news() -> None:
    found = es.parse_listing("NSF_SRV", {**NSF, "folders": ["Nueva"]})
    assert es.ServiceKey("NSF_SRV/Nueva", es.FOLDER) in found
    assert es.new_services(found) == [es.ServiceKey("NSF_SRV/Nueva", es.FOLDER)]


def test_what_disappeared_is_computed_per_root() -> None:
    found = [k for k in es.parse_listing("ENP", ENP) if "pruebas" not in k.name]
    assert es.disappeared(found, root="ENP") == [
        es.ServiceKey("ENP/ZGUAS_Medioambiental_pruebas", "MapServer")
    ]
    assert es.disappeared(es.parse_listing("NSF_SRV", NSF), root="NSF_SRV") == []


@pytest.mark.parametrize(
    "payload",
    [
        {"error": {"code": 400}},
        {"services": []},
        {"currentVersion": 11.3},
        [],
        {"services": [{"name": "ENP/X"}]},
        {"services": "no"},
        {"services": [{"name": "ENP/X", "type": "MapServer"}], "folders": [3]},
    ],
)
def test_a_listing_that_does_not_say_what_is_published_is_unreadable(payload) -> None:
    with pytest.raises(es.UnreadableListing):
        es.parse_listing("ENP", payload)


def test_the_urls_are_the_documented_directories_and_carry_no_credential() -> None:
    assert es.listing_url("ENP") == ("https://servais.enaire.es/insignias/rest/services/ENP?f=json")
    assert es.listing_url("NSF_SRV") == (
        "https://servais.enaire.es/insigniads/rest/services/NSF_SRV?f=json"
    )
    key = es.ServiceKey("NSF_SRV/SRV_UAS_ZG_data_V2", "MapServer")
    assert es.service_url("NSF_SRV", key) == (
        "https://servais.enaire.es/insigniads/rest/services/NSF_SRV/SRV_UAS_ZG_data_V2/MapServer"
    )
