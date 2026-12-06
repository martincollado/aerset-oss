# SPDX-License-Identifier: AGPL-3.0-or-later
"""The light of a shoot day (issue #279), pinned against PUBLISHED references.

Three sources, each for what it publishes, and none of them is this module:

- **NOAA Solar Calculator** (https://gml.noaa.gov/grad/solcalc/) for sunrise,
  sunset, solar noon and the sun's elevation and azimuth at a local instant. The
  figures below are the calculator's OWN functions (`calcSunriseSet`,
  `calcSolNoon`, `calcAzEl`) evaluated on its page on 2026-09-23, with the time
  zone the calculator would be given for each date (Madrid/Santander UTC+1 in
  winter and UTC+2 in summer; Las Palmas UTC+0 and UTC+1). Minutes are kept to
  three decimals as the calculator returns them before it rounds for display.
- **USNO Astronomical Applications** (`aa.usno.navy.mil/api/rstt/oneday`, read
  on 2026-09-23) for CIVIL TWILIGHT, which NOAA's calculator does not print. USNO
  rounds to the minute, so those rows are compared at one minute.
- **Open-Meteo**, through the forecast the agent's tests RECORDED for Santander
  (`apps/agent/tests/fixtures/weather.json`, 2026-09-18…24): a third party's
  sunrise and sunset, which is what the weather panel already shows. It is the
  cross-check that the two numbers a screen can put side by side agree.

Tolerances are the issue's: ≤ 1 minute for a rise, a set or a twilight, ≤ 0.5°
for a position.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from aerset_domain import solar

ROOT = Path(__file__).resolve().parents[3]
OPEN_METEO_FIXTURE = ROOT / "apps/agent/tests/fixtures/weather.json"

MADRID = (40.4168, -3.7038)
SANTANDER = (43.4623, -3.8100)
CANARIES = (28.1235, -15.4363)  # Las Palmas de Gran Canaria
CITIES = {"madrid": MADRID, "santander": SANTANDER, "las_palmas": CANARIES}

#: NOAA Solar Calculator, 2026-09-23. (city, date) → local minutes after midnight
#: for sunrise, sunset and solar noon, as `calcSunriseSet(...).timelocal` and
#: `calcSolNoon(...)` return them.
NOAA_EVENTS: dict[tuple[str, str], tuple[float, float, float]] = {
    ("madrid", "2026-03-20"): (438.408, 1166.759, 802.391),
    ("madrid", "2026-06-21"): (404.758, 1308.523, 856.533),
    ("madrid", "2026-09-23"): (483.238, 1210.492, 847.376),
    ("madrid", "2026-12-21"): (514.345, 1071.444, 792.649),
    ("santander", "2026-03-20"): (438.671, 1167.422, 802.816),
    ("santander", "2026-06-21"): (394.443, 1319.687, 856.958),
    ("santander", "2026-09-23"): (483.486, 1211.017, 847.801),
    ("santander", "2026-12-21"): (524.799, 1061.839, 793.074),
    ("las_palmas", "2026-03-20"): (425.726, 1153.029, 789.312),
    ("las_palmas", "2026-06-21"): (425.682, 1261.474, 843.470),
    ("las_palmas", "2026-09-23"): (470.661, 1197.156, 834.295),
    ("las_palmas", "2026-12-21"): (469.100, 1090.583, 779.595),
}

#: NOAA Solar Calculator `calcAzEl`, 2026-09-23: (city, date, local minutes) →
#: (apparent elevation, azimuth), degrees. 10:00 and 18:00 local.
NOAA_POSITIONS: dict[tuple[str, str, int], tuple[float, float]] = {
    ("madrid", "2026-03-20", 600): (28.878, 118.133),
    ("madrid", "2026-03-20", 1080): (15.582, 256.371),
    ("madrid", "2026-06-21", 600): (34.249, 86.986),
    ("madrid", "2026-06-21", 1080): (40.576, 267.642),
    ("madrid", "2026-09-23", 600): (21.029, 109.256),
    ("madrid", "2026-09-23", 1080): (23.498, 247.913),
    ("madrid", "2026-12-21", 600): (12.059, 135.629),
    ("madrid", "2026-12-21", 1080): (-2.096, 240.694),
    ("santander", "2026-03-20", 600): (27.343, 119.466),
    ("santander", "2026-03-20", 1080): (14.921, 255.493),
    ("santander", "2026-06-21", 600): (34.277, 88.989),
    ("santander", "2026-06-21", 1080): (40.458, 264.970),
    ("santander", "2026-09-23", 600): (19.928, 110.243),
    ("santander", "2026-09-23", 1080): (22.396, 246.642),
    ("santander", "2026-12-21", 600): (9.837, 135.955),
    ("santander", "2026-12-21", 1080): (-3.573, 240.762),
    ("las_palmas", "2026-03-20", 600): (36.710, 113.584),
    ("las_palmas", "2026-03-20", 1080): (15.269, 261.710),
    ("las_palmas", "2026-06-21", 600): (35.557, 80.067),
    ("las_palmas", "2026-06-21", 1080): (37.112, 279.283),
    ("las_palmas", "2026-09-23", 600): (27.357, 106.222),
    ("las_palmas", "2026-09-23", 1080): (24.792, 255.379),
    ("las_palmas", "2026-12-21", 600): (22.697, 135.384),
    ("las_palmas", "2026-12-21", 1080): (1.587, 242.436),
}

#: USNO, `rstt/oneday`, 2026-09-23: (city, date) → (begin civil twilight, end
#: civil twilight), local HH:MM rounded by USNO to the minute.
USNO_CIVIL: dict[tuple[str, str], tuple[str, str]] = {
    ("madrid", "2026-03-20"): ("06:51", "19:54"),
    ("madrid", "2026-06-21"): ("06:12", "22:22"),
    ("madrid", "2026-09-23"): ("07:36", "20:38"),
    ("madrid", "2026-12-21"): ("08:04", "18:22"),
    ("santander", "2026-03-20"): ("06:50", "19:56"),
    ("santander", "2026-06-21"): ("05:59", "22:36"),
    ("santander", "2026-09-23"): ("07:35", "20:39"),
    ("santander", "2026-12-21"): ("08:12", "18:15"),
    ("las_palmas", "2026-03-20"): ("06:42", "19:36"),
    ("las_palmas", "2026-06-21"): ("06:39", "21:28"),
    ("las_palmas", "2026-09-23"): ("07:27", "20:21"),
    ("las_palmas", "2026-12-21"): ("07:23", "18:36"),
}


def _light(city: str, iso: str) -> solar.DayLight:
    lat, lon = CITIES[city]
    zone = solar.spain_zone_of(lat, lon)
    assert zone is not None
    return solar.day_light(date.fromisoformat(iso), lat, lon, zone)


def _minutes(moment: datetime | None) -> float:
    assert moment is not None
    return moment.hour * 60 + moment.minute + moment.second / 60 + moment.microsecond / 6e7


def _clock(hhmm: str) -> float:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


@pytest.mark.parametrize(("city", "iso"), sorted(NOAA_EVENTS))
def test_sunrise_sunset_and_noon_match_the_noaa_calculator(city: str, iso: str) -> None:
    light = _light(city, iso)
    rise, sets, noon = NOAA_EVENTS[(city, iso)]
    assert abs(_minutes(light.sunrise) - rise) <= 1.0
    assert abs(_minutes(light.sunset) - sets) <= 1.0
    assert abs(_minutes(light.solar_noon) - noon) <= 1.0


@pytest.mark.parametrize(("city", "iso", "minute"), sorted(NOAA_POSITIONS))
def test_position_matches_the_noaa_calculator(city: str, iso: str, minute: int) -> None:
    lat, lon = CITIES[city]
    zone = ZoneInfo(solar.spain_zone_of(lat, lon) or "")
    day = date.fromisoformat(iso)
    at = datetime(day.year, day.month, day.day, minute // 60, minute % 60, tzinfo=zone)
    position = solar.sun_position(at, lat, lon)
    elevation, azimuth = NOAA_POSITIONS[(city, iso, minute)]
    assert abs(position.elevation_deg - elevation) <= 0.5
    assert abs(position.azimuth_deg - azimuth) <= 0.5


@pytest.mark.parametrize(("city", "iso"), sorted(USNO_CIVIL))
def test_civil_twilight_matches_usno(city: str, iso: str) -> None:
    light = _light(city, iso)
    dawn, dusk = USNO_CIVIL[(city, iso)]
    # USNO rounds to the minute, so the comparison is against the rounded value:
    # half a minute of rounding plus the issue's minute of tolerance.
    assert abs(_minutes(light.civil_dawn) - _clock(dawn)) <= 1.5
    assert abs(_minutes(light.civil_dusk) - _clock(dusk)) <= 1.5


def test_sunrise_and_sunset_agree_with_the_open_meteo_the_weather_panel_shows() -> None:
    """The recorded forecast for Santander: a third party's HH:MM. Both numbers
    can end up on the same screen, so they have to agree.

    The route CUTS Open-Meteo's instant to HH:MM (`geo._hhmm` slices the string),
    so «07:58» means some moment in [07:58, 07:59). The tolerance is measured
    from that minute, not from its first second.
    """
    forecast = json.loads(OPEN_METEO_FIXTURE.read_text(encoding="utf-8"))
    lat, lon = forecast["lat"], forecast["lon"]
    assert solar.spain_zone_of(lat, lon) == "Europe/Madrid"
    checked = 0
    for day in forecast["days"]:
        light = solar.day_light(date.fromisoformat(day["date"]), lat, lon, "Europe/Madrid")
        for ours, theirs in ((light.sunrise, day["sunrise"]), (light.sunset, day["sunset"])):
            minute = _clock(theirs)
            assert minute - 1.0 <= _minutes(ours) <= minute + 2.0, (day["date"], theirs)
        checked += 1
    assert checked >= 7  # a fixture that shrank to nothing must not pass vacuously


@pytest.mark.parametrize(("city", "iso"), sorted(NOAA_EVENTS))
def test_every_crossing_lands_on_its_own_threshold(city: str, iso: str) -> None:
    """Golden and blue hours have no published reference, so they are pinned by
    what they ARE: at each bound the sun's geometric centre is at that angle."""
    light = _light(city, iso)
    lat, lon = CITIES[city]
    bounds = [
        (light.golden_hours[0].start, solar.GOLDEN_LOW_DEG),
        (light.golden_hours[0].end, solar.GOLDEN_HIGH_DEG),
        (light.golden_hours[1].start, solar.GOLDEN_HIGH_DEG),
        (light.golden_hours[1].end, solar.GOLDEN_LOW_DEG),
        (light.blue_hours[0].start, solar.BLUE_LOW_DEG),
        (light.blue_hours[0].end, solar.BLUE_HIGH_DEG),
        (light.blue_hours[1].start, solar.BLUE_HIGH_DEG),
        (light.blue_hours[1].end, solar.BLUE_LOW_DEG),
    ]
    for moment, threshold in bounds:
        geometric = solar.sun_position(moment, lat, lon).geometric_elevation_deg
        assert abs(geometric - threshold) <= 0.05, (moment, threshold)
    # The order of the day, which is the whole point of naming them.
    assert light.civil_dawn == light.blue_hours[0].start
    assert light.blue_hours[0].end == light.golden_hours[0].start
    assert light.golden_hours[0].start < light.sunrise < light.golden_hours[0].end  # pyright: ignore[reportOperatorIssue, reportOptionalOperand]  # ty: ignore[unsupported-operator]
    assert light.golden_hours[1].start < light.sunset < light.golden_hours[1].end  # pyright: ignore[reportOperatorIssue, reportOptionalOperand]  # ty: ignore[unsupported-operator]
    assert light.blue_hours[1].end == light.civil_dusk


def test_the_shadow_points_away_from_the_sun_and_is_none_at_night() -> None:
    light = _light("madrid", "2026-06-21")
    lit = [s for s in light.samples if s.elevation_deg > 0]
    dark = [s for s in light.samples if s.elevation_deg <= 0]
    assert lit and dark
    for s in lit:
        assert s.shadow_ratio is not None and s.shadow_ratio > 0
        assert s.shadow_azimuth_deg is not None
        assert abs(((s.shadow_azimuth_deg - s.azimuth_deg) % 360) - 180) < 1e-9
    for s in dark:
        assert s.shadow_ratio is None and s.shadow_azimuth_deg is None
    # At 45° a shadow is as long as the object is tall.
    assert solar.shadow_ratio(45.0) == pytest.approx(1.0)
    assert solar.shadow_ratio(0.0) is None


def test_samples_follow_the_local_clock_on_the_days_it_changes() -> None:
    """The last Sunday of March has 23 local hours and October's has 25; stepping
    in UTC is what keeps a nonexistent 02:30 out of the list."""
    lat, lon = MADRID
    normal = solar.day_light(date(2026, 6, 21), lat, lon, "Europe/Madrid").samples
    spring = solar.day_light(date(2026, 3, 29), lat, lon, "Europe/Madrid").samples
    autumn = solar.day_light(date(2026, 10, 25), lat, lon, "Europe/Madrid").samples
    assert (len(normal), len(spring), len(autumn)) == (96, 92, 100)
    assert all(s.at.date() == date(2026, 3, 29) for s in spring)
    assert "02:30" not in {s.at.strftime("%H:%M") for s in spring}


def test_the_canaries_run_an_hour_behind_the_peninsula() -> None:
    assert solar.spain_zone_of(*MADRID) == "Europe/Madrid"
    assert solar.spain_zone_of(*SANTANDER) == "Europe/Madrid"
    assert solar.spain_zone_of(*CANARIES) == "Atlantic/Canary"
    assert solar.spain_zone_of(39.57, 2.65) == "Europe/Madrid"  # Palma
    assert solar.spain_zone_of(48.85, 2.35) is None  # Paris: not ours to place
    # Portugal runs an hour behind Madrid and sits inside the peninsular box:
    # its western half is cut out (see `SPAIN_ZONES_EXCLUDED`).
    assert solar.spain_zone_of(38.72, -9.14) is None  # Lisbon
    assert solar.spain_zone_of(41.15, -8.61) is None  # Porto
    assert solar.spain_zone_of(41.90, -8.87) == "Europe/Madrid"  # A Guarda, Galicia
    assert solar.spain_zone_of(37.19, -7.41) == "Europe/Madrid"  # Ayamonte, Huelva


def test_a_slot_that_runs_past_civil_dusk_says_so_and_decides_nothing() -> None:
    light = _light("santander", "2026-09-23")  # dusk 20:39
    late = solar.window_light(light, time(19, 30), time(21, 0))
    assert late.ends_after_sunset and late.ends_after_civil_dusk
    assert late.golden_overlap and late.blue_overlap
    assert late.samples[0].at.strftime("%H:%M") == "19:30"
    assert late.samples[-1].at.strftime("%H:%M") == "21:00"

    midday = solar.window_light(light, time(12, 0), time(14, 0))
    assert not (midday.ends_after_sunset or midday.ends_after_civil_dusk)
    assert not (midday.golden_overlap or midday.blue_overlap)
    assert len(midday.samples) == 9  # both ends inclusive, every 15 minutes

    overnight = solar.window_light(light, time(22, 0), time(1, 0))
    assert overnight.ends_after_civil_dusk
    assert overnight.samples[-1].at.strftime("%H:%M") == "23:45"


def test_a_crossing_that_never_happens_is_none_and_no_interval_is_invented() -> None:
    """The polar case does not reach Spain; it is guarded anyway."""
    light = solar.day_light(date(2026, 6, 21), 80.0, 15.0, "Europe/Oslo")
    assert light.sunrise is None and light.sunset is None
    assert light.civil_dawn is None and light.civil_dusk is None
    assert light.golden_hours == () and light.blue_hours == ()
    assert all(s.elevation_deg > 0 for s in light.samples)


def test_an_instant_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError):
        solar.sun_position(datetime(2026, 6, 21, 12, 0), *MADRID)
    # And an aware one in any zone gives the same sun.
    here = solar.sun_position(datetime(2026, 6, 21, 12, 0, tzinfo=UTC), *MADRID)
    there = solar.sun_position(
        datetime(2026, 6, 21, 14, 0, tzinfo=ZoneInfo("Europe/Madrid")), *MADRID
    )
    assert here == there
