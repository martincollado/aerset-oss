# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/geo/light` — the light of a shoot day, through the real ASGI stack.

Issue #279. The arithmetic is pinned in `packages/shared-domain/tests/test_solar.py`
against NOAA and USNO; what is pinned HERE is the wire: the civil time the
route picks for a point, the fail-closed answer outside Spain, the slot narrowed
to the shoot's hours, and that the conventions and the provenance travel with
the numbers instead of being copied into a screen.
"""

from __future__ import annotations

import pytest

from aerset_domain import solar

SANTANDER = (43.4623, -3.81)
CANARIES = (28.1235, -15.4363)  # Las Palmas de Gran Canaria

#: The published constant of the development shortcut. The route carries a
#: principal like every other one of this router —see `test_gates_by_role.py`.
DEV_AUTH = {"Authorization": "Bearer dev-bypass-token"}


@pytest.fixture
def client(monkeypatch, requires_database):
    """The real stack with the development shortcut on. The rate limiter is a
    table, so a database is a requirement even though the route reads nothing.
    Both variables through `monkeypatch`, as `test_volmet.py` explains."""
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("ENVIRONMENT", "local")
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c
    monkeypatch.undo()
    get_settings.cache_clear()


def _get(client, lat: float, lon: float, **params: str):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"/v1/geo/light?lat={lat}&lon={lon}&{query}", headers=DEV_AUTH)


def test_a_day_in_santander_with_its_hours_rounded_to_the_minute(client):
    r = _get(client, *SANTANDER, date="2026-09-23")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True
    assert body["timezone"] == "Europe/Madrid"
    # NOAA Solar Calculator: 08:03:29 and 20:11:01 (see `test_solar.py`).
    assert (body["sunrise"], body["sunset"]) == ("08:03", "20:11")
    assert body["civil_dusk"] == "20:40"  # 20:39:30, rounded to the nearest minute
    assert [len(body["golden_hours"]), len(body["blue_hours"])] == [2, 2]
    assert body["golden_hours"][1]["end"] == body["blue_hours"][1]["start"]
    assert [i["part"] for i in body["golden_hours"]] == ["morning", "evening"]
    assert len(body["samples"]) == 96
    assert body["window"] is None
    # The conventions and the provenance ride with the numbers.
    assert body["golden_low_deg"] == solar.GOLDEN_LOW_DEG
    assert body["golden_high_deg"] == solar.GOLDEN_HIGH_DEG
    assert body["blue_low_deg"] == solar.BLUE_LOW_DEG
    assert body["source_url"] == solar.SOURCE_URL
    night = body["samples"][0]
    assert night["time"] == "00:00"
    assert night["shadow_ratio"] is None and night["shadow_azimuth_deg"] is None


def test_the_canaries_are_told_in_their_own_hour(client):
    body = _get(client, *CANARIES, date="2026-06-21").json()
    assert body["timezone"] == "Atlantic/Canary"
    assert body["sunrise"] == "07:06"  # NOAA: 07:05:41 at UTC+1


def test_the_slot_is_narrowed_and_says_it_runs_past_civil_dusk(client):
    body = _get(client, *SANTANDER, date="2026-09-23", start="19:30", end="21:00").json()
    window = body["window"]
    assert window["start"] == "19:30" and window["end"] == "21:00"
    assert [s["time"] for s in window["samples"]][:2] == ["19:30", "19:45"]
    assert window["samples"][-1]["time"] == "21:00"
    assert window["ends_after_sunset"] is True
    assert window["ends_after_civil_dusk"] is True
    assert window["golden_overlap"] is True
    lit = [s for s in window["samples"] if s["elevation_deg"] > 0]
    assert lit and all(s["shadow_ratio"] is not None for s in lit)


def test_a_slot_with_seconds_is_read_as_the_shoot_stores_it(client):
    body = _get(client, *SANTANDER, date="2026-09-23", start="12:00:00", end="14:00:00").json()
    assert body["window"]["start"] == "12:00"
    assert body["window"]["ends_after_civil_dusk"] is False


def test_an_unreadable_slot_leaves_the_day_whole(client):
    body = _get(client, *SANTANDER, date="2026-09-23", start="noon", end="14:00").json()
    assert body["available"] is True and body["window"] is None


def test_outside_spain_there_is_no_hour_rather_than_a_guessed_one(client):
    body = _get(client, 38.7223, -9.1393, date="2026-09-23").json()  # Lisbon
    assert body["available"] is False
    assert body["sunrise"] is None and body["samples"] == []


def test_a_bad_coordinate_or_date_is_refused(client):
    assert _get(client, 91, 0, date="2026-09-23").status_code == 422
    assert _get(client, *SANTANDER, date="23/09/2026").status_code == 422
