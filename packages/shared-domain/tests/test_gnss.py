# SPDX-License-Identifier: AGPL-3.0-or-later
"""GNSS satellites and DOP (issue #288): every link of the chain against a PUBLISHED reference.

Each golden value says where it comes from. None of them is our own output
written back: that would be a test that passes by construction.

- SGP4 deep space (the branch GNSS orbits take): Vallado, Crawford, Hujsak &
  Kelso, «Revisiting Spacetrack Report #3», AIAA 2006-6753 — the verification
  run `tcppver.out`, satellite 11801 at 360 min. The file ships inside the
  `sgp4` wheel next to `SGP4-VER.TLE`.
- GMST: Vallado, *Fundamentals of Astrodynamics and Applications*, Example 3-5:
  1992-08-20 12:14 UT1 → 152.578 787 810°.
- TEME → Earth-fixed: AIAA 2006-6753 Rev. 2, appendix C (the same numbers
  skyfield's `test_appendix_c_conversion_from_TEME_to_ITRF` pins). Our frame
  change leaves out polar motion and UT1-UTC on purpose, which costs ~0,26 km
  at that radius — the tolerance says so.
- The whole chain, element set to azimuth and elevation: skyfield 1.55 (MIT,
  Brandon Rhodes), run on 2026-09-23 over the CSVs in `tests/celestrak/` at
  2026-09-23T10:00Z from Madrid (40.4168, -3.7038). Skyfield applies polar
  motion and UT1 from its own tables; across all 147 satellites the largest
  difference was 0,0005°, so 0,01° is generous and still meaningful.
- DOP: a geometry solved BY HAND below (one satellite at the zenith, three on
  the horizon 120° apart), whose normal matrix inverts in closed form.

The four CSVs are CelesTrak's GP data for GROUP=GPS-OPS, GALILEO, GLO-OPS and
BEIDOU, downloaded ONCE on 2026-09-23 at 09:58Z (one request per group, within
CelesTrak's usage policy) and never refreshed by the tests.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import pytest
from sgp4.api import Satrec, jday

from aerset_domain import gnss
from aerset_domain.gnss import Constellation

FIXTURES = Path(__file__).parent / "celestrak"
MADRID = (40.4168, -3.7038)
INSTANT = datetime(2026, 9, 23, 10, 0, tzinfo=UTC)


def _all_sets() -> list[gnss.ElementSet]:
    out: list[gnss.ElementSet] = []
    for constellation, group in gnss.CELESTRAK_GROUPS.items():
        text = (FIXTURES / f"{group.lower()}.csv").read_text()
        out.extend(gnss.parse_celestrak_csv(text, constellation))
    return out


@pytest.fixture(scope="module")
def satellites() -> gnss.Constellations:
    return gnss.Constellations.of(_all_sets())


# ───────────────────────────────────────────── the chain, link by link ──


def test_sgp4_deep_space_matches_the_published_verification_run():
    # SGP4-VER.TLE / tcppver.out, satellite 11801 (a deep-space orbit, like
    # every GNSS one), 360 minutes after epoch.
    line1 = "1 11801U          80230.29629788  .01431103  00000-0  14311-1      13"
    line2 = "2 11801  46.7916 230.4354 7318036  47.4722  10.4117  2.28537848    13"
    error, r, _v = Satrec.twoline2rv(line1, line2).sgp4_tsince(360.0)
    assert error == 0
    for got, published in zip(r, (-3305.22148694, 32410.84323331, -24697.16974954), strict=True):
        assert got == pytest.approx(published, abs=1e-6)


def test_gmst_matches_vallado_example_3_5():
    jd, fr = jday(1992, 8, 20, 12, 14, 0)
    assert math.degrees(gnss.gmst_rad(jd + fr)) == pytest.approx(152.578787810, abs=1e-7)


def test_teme_to_earth_fixed_matches_appendix_c_within_what_the_omissions_cost():
    jd, fr = jday(2004, 4, 6, 7, 51, 28.386009)
    got = gnss.teme_to_ecef((5094.18016210, 6127.64465950, 6380.34453270), jd, fr)
    published = (-1033.4793830, 7901.2952754, 6380.3565958)
    distance = math.dist(got, published)
    # UT1-UTC was -0,44 s that day: at 7.968 km from the axis that is ~0,26 km of
    # Earth rotation, plus a few metres of polar motion. Seen from the ground at
    # GNSS range (≥ 19.000 km) 0,3 km is under a thousandth of a degree.
    assert distance < 0.3


def test_the_observer_frame_puts_a_point_straight_up_at_the_zenith():
    lat, lon = MADRID
    ground = gnss.geodetic_to_ecef(lat, lon)
    above = gnss.geodetic_to_ecef(lat, lon, 20_000.0)
    _azimuth, elevation = gnss.look_angles(above, lat, lon, ground)
    assert elevation == pytest.approx(90.0, abs=1e-9)


@pytest.mark.parametrize(
    ("norad_id", "azimuth", "elevation"),
    [
        # skyfield 1.55, 2026-09-23T10:00Z, Madrid — see the module header.
        (32711, 104.0893, 62.6956),  # GPS BIIRM-6 (PRN 07)
        (35752, 303.4982, 12.8058),  # GPS BIIRM-8 (PRN 05)
        (40544, 203.1790, 68.7411),  # GSAT0203 (GALILEO 7)
        (41175, 53.7536, 17.1093),  # GSAT0208 (GALILEO 11)
        (32395, 139.7008, 15.6187),  # COSMOS 2436 (723)
        (36112, 67.3063, 14.0655),  # COSMOS 2457 (733)
        (36828, 34.5840, 10.9861),  # BEIDOU-2 IGSO-1 (C06)
        (37763, 44.0084, 23.4705),  # BEIDOU-2 IGSO-4 (C09)
    ],
)
def test_the_whole_chain_matches_skyfield(satellites, norad_id, azimuth, elevation):
    sky = gnss.sky_at(INSTANT, *MADRID, satellites, mask_deg=0.0)
    seen = {s.norad_id: s for s in sky.sightings}
    assert norad_id in seen
    assert seen[norad_id].azimuth_deg == pytest.approx(azimuth, abs=0.01)
    assert seen[norad_id].elevation_deg == pytest.approx(elevation, abs=0.01)


# ─────────────────────────────────────────────────────────────── DOP ──


def test_dop_of_the_hand_solved_geometry():
    """One satellite at the zenith and three on the horizon, 120° apart.

    Rows [-cos(el)sin(az), -cos(el)cos(az), -sin(el), 1]:
      zenith (0,0,-1,1); az 0 (0,-1,0,1); az 120 (-√3/2, ½, 0, 1); az 240 (√3/2, ½, 0, 1).
    GᵀG = diag(3/2, 3/2) ⊕ [[1, -1], [-1, 4]], and the 2x2 inverts to
    ⅓·[[4, 1], [1, 1]]. So q_ee = q_nn = 2/3, q_uu = 4/3, q_tt = 1/3:
      HDOP = √(4/3), VDOP = √(4/3), PDOP = √(8/3), TDOP = √(1/3), GDOP = √3.
    """
    d = gnss.dop([(0.0, 90.0), (0.0, 0.0), (120.0, 0.0), (240.0, 0.0)])
    assert d is not None
    assert d.hdop == pytest.approx(math.sqrt(4 / 3), abs=1e-9)
    assert d.vdop == pytest.approx(math.sqrt(4 / 3), abs=1e-9)
    assert d.pdop == pytest.approx(math.sqrt(8 / 3), abs=1e-9)
    assert d.tdop == pytest.approx(math.sqrt(1 / 3), abs=1e-9)
    assert d.gdop == pytest.approx(math.sqrt(3), abs=1e-9)


def test_fewer_than_four_satellites_is_no_fix_and_not_a_number():
    assert gnss.dop([(0.0, 90.0), (0.0, 30.0), (120.0, 30.0)]) is None


def test_a_degenerate_geometry_is_no_fix():
    # Four satellites on the SAME line of sight: the normal matrix is singular.
    assert gnss.dop([(45.0, 30.0)] * 4) is None


def test_open_sky_over_madrid_sees_all_four_constellations(satellites):
    sky = gnss.sky_at(INSTANT, *MADRID, satellites)
    assert all(sky.counts[c] > 0 for c in gnss.CONSTELLATIONS)
    assert sky.total == sum(1 for s in sky.sightings if not s.hidden_by_terrain)
    assert sky.dop is not None and sky.dop.pdop < 2.0
    assert all(s.elevation_deg >= gnss.DEFAULT_MASK_DEG for s in sky.sightings)


def test_a_higher_mask_can_only_remove_satellites(satellites):
    low = gnss.sky_at(INSTANT, *MADRID, satellites, mask_deg=5.0)
    high = gnss.sky_at(INSTANT, *MADRID, satellites, mask_deg=30.0)
    assert high.total < low.total
    assert {s.norad_id for s in high.sightings} <= {s.norad_id for s in low.sightings}
    assert high.dop is not None and low.dop is not None and high.dop.pdop > low.dop.pdop


# ──────────────────────────────────────────────────────── the terrain ──


def _profile(walls_deg: float) -> gnss.HorizonProfile:
    bins = 360 // gnss.HORIZON_AZIMUTH_STEP_DEG
    return gnss.HorizonProfile(
        step_deg=gnss.HORIZON_AZIMUTH_STEP_DEG, elevations_deg=(walls_deg,) * bins, origin_m=0.0
    )


def test_the_terrain_only_hides_it_never_adds(satellites):
    open_sky = gnss.sky_at(INSTANT, *MADRID, satellites)
    canyon = gnss.sky_at(INSTANT, *MADRID, satellites, horizon=_profile(35.0))
    assert canyon.total < open_sky.total
    assert canyon.hidden_by_terrain == open_sky.total - canyon.total
    assert all(s.elevation_deg >= 35.0 for s in canyon.sightings if not s.hidden_by_terrain)
    # The hidden ones are still LISTED, so the sky plot can draw them as hidden.
    assert len(canyon.sightings) == len(open_sky.sightings)


def test_the_horizon_is_built_from_the_dem_answer_with_curvature():
    points = gnss.horizon_samples(*MADRID)
    bins = 360 // gnss.HORIZON_AZIMUTH_STEP_DEG
    assert len(points) == 1 + bins * len(gnss.HORIZON_DISTANCES_M) <= 100  # ONE API call
    assert points[0] == MADRID
    # A flat plain at 600 m: the far samples sit BELOW the flat horizon by the
    # curvature drop, so every bin is slightly negative, never zero.
    flat = gnss.horizon_from_elevations([600.0] * len(points))
    assert flat is not None
    assert all(-0.2 < e < 0 for e in flat.elevations_deg)
    # A 500 m ridge at 1.500 m to the north only: bin 0 rises, the rest do not.
    ridge = [600.0] * len(points)
    ridge[1 + gnss.HORIZON_DISTANCES_M.index(1500)] = 1100.0
    walled = gnss.horizon_from_elevations(ridge)
    assert walled is not None
    assert walled.at(0.0) == pytest.approx(math.degrees(math.atan2(500 - 0.15, 1500)), abs=0.01)
    assert walled.at(90.0) < 0


def test_a_horizon_with_a_hole_is_no_horizon_at_all():
    points = gnss.horizon_samples(*MADRID)
    answer: list[float | None] = [600.0] * len(points)
    answer[7] = None
    assert gnss.horizon_from_elevations(answer) is None
    assert gnss.horizon_from_elevations([600.0] * (len(points) - 1)) is None


def test_the_sample_points_go_where_the_azimuth_says():
    lat, lon = MADRID
    north = gnss.destination(lat, lon, 0.0, 1000.0)
    east = gnss.destination(lat, lon, 90.0, 1000.0)
    assert north[0] > lat and north[1] == pytest.approx(lon, abs=1e-9)
    assert east[1] > lon and east[0] == pytest.approx(lat, abs=1e-4)
    # A kilometre is ~0,009° of latitude.
    assert north[0] - lat == pytest.approx(1000 / 111_195, rel=1e-3)


# ───────────────────────────────────────────────────── parsing and age ──


def test_the_fixture_groups_are_the_constellations_we_think():
    sets = _all_sets()
    by = {c: [e for e in sets if e.constellation is c] for c in gnss.CONSTELLATIONS}
    assert all(e.name.startswith("GPS ") for e in by[Constellation.GPS])
    assert all(e.name.startswith("GSAT") for e in by[Constellation.GALILEO])
    assert all(e.name.startswith("COSMOS") for e in by[Constellation.GLONASS])
    assert all(e.name.startswith("BEIDOU") for e in by[Constellation.BEIDOU])
    assert all(e.epoch.tzinfo is UTC for e in sets)


def test_a_csv_with_a_missing_column_is_refused_not_skipped():
    header = ",".join(f for f in gnss.OMM_FIELDS if f != "BSTAR")
    with pytest.raises(ValueError, match="BSTAR"):
        gnss.parse_celestrak_csv(header + "\n", Constellation.GPS)


def test_a_row_with_an_empty_field_is_refused_not_skipped():
    text = (FIXTURES / "gps-ops.csv").read_text().splitlines()
    broken = text[1].split(",")
    broken[3] = ""  # MEAN_MOTION
    with pytest.raises(ValueError, match="MEAN_MOTION"):
        gnss.parse_celestrak_csv("\n".join([text[0], ",".join(broken)]), Constellation.GPS)


def test_an_empty_answer_is_refused():
    with pytest.raises(ValueError, match="no element set"):
        gnss.parse_celestrak_csv(",".join(gnss.OMM_FIELDS) + "\n", Constellation.GPS)


def test_the_elements_speak_only_when_complete_fresh_and_near():
    sets = _all_sets()
    fetched = datetime(2026, 9, 23, 9, 58, tzinfo=UTC)
    now = fetched + timedelta(hours=1)
    today = date(2026, 9, 23)
    assert gnss.elements_status(sets, fetched, now=now, target=today).state is gnss.ElementsState.OK
    no_glonass = [e for e in sets if e.constellation is not Constellation.GLONASS]
    status = gnss.elements_status(no_glonass, fetched, now=now, target=today)
    assert status.state is gnss.ElementsState.MISSING
    assert status.missing == (Constellation.GLONASS,)
    assert gnss.elements_status([], None, now=now, target=today).state is gnss.ElementsState.MISSING
    stale = fetched + timedelta(hours=gnss.STALE_AFTER_HOURS + 1)
    assert (
        gnss.elements_status(sets, fetched, now=stale, target=today).state
        is gnss.ElementsState.STALE
    )
    far = today + timedelta(days=gnss.HORIZON_DAYS + 2)
    assert (
        gnss.elements_status(sets, fetched, now=now, target=far).state
        is gnss.ElementsState.BEYOND_HORIZON
    )


# ─────────────────────────────────────────────────────────── the hours ──


def test_the_whole_day_is_every_local_hour_including_a_clock_change():
    assert len(gnss.hours_of(date(2026, 9, 23), "Europe/Madrid")) == 24
    assert len(gnss.hours_of(date(2026, 10, 25), "Europe/Madrid")) == 25
    assert len(gnss.hours_of(date(2026, 3, 29), "Europe/Madrid")) == 23


def test_a_slot_is_its_two_ends_and_the_full_hours_between():
    hours = gnss.hours_of(date(2026, 9, 23), "Europe/Madrid", time(9, 30), time(12, 0))
    assert [h.strftime("%H:%M") for h in hours] == ["09:30", "10:00", "11:00", "12:00"]
    across = gnss.hours_of(date(2026, 9, 23), "Europe/Madrid", time(22, 15), time(1, 0))
    assert [h.strftime("%H:%M") for h in across] == ["22:15", "23:00", "23:59"]
