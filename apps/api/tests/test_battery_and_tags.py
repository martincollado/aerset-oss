# SPDX-License-Identifier: AGPL-3.0-or-later
"""The battery of the log crossed with the inventory, and a flight's own labels.

Issue **#245**, phase 4, migration **0108**, the API's half. Five questions this
file answers and nothing else does:

**1. Does the record's battery find the inventory?** `flights.battery_sn` is a
string the black box read and `equipment.serial` is a string somebody typed. The
crossing is what turns «BAT-1» into a row that has a health series, and it has to
happen on confirm AND on the read of a job — because the pack may be registered
after the import.

**2. Is the health series only about BATTERIES?** A camera has flights too. A
route that answered a camera's «battery health» would be publishing a number about
a piece of kit that has none, which is worse than a 404.

**3. Do the two thresholds travel, and are they the ones that were measured?**
They are the whole of the feature's judgement (`djilog.CELL_DEVIATION_ALERT_V`,
`HEALTH_ALERT_PCT`), and a screen that hard-coded them would be a fourth copy.

**4. Does the tag frontier hold in BOTH directions?** A person may not take a name
the importer owns, and the importer may not lose a person's words. `PUT` replaces
the manual set and leaves the automatic one alone; there is no shape of body that
inverts that.

**5. Does any of it cross a studio?** Two studios are alive at once and both
carry a battery with the SAME serial — which is the only arrangement in which the
crossing of point 1 can be seen to go wrong, because a serial is not unique between
studios and nothing says it should be.

The fixtures are in `black_box.py`. It skips —never silently passes— when the
database or migration 0108 is not there.
"""

from __future__ import annotations

import uuid

import pytest
from black_box import (
    PROPOSAL,
    a_dji_header,
    a_drone,
    a_replay,
    as_,
    finish_the_job,
    upload,
)
from sqlalchemy import text

from aerset_domain.djilog import (
    CELL_DEVIATION_ALERT_V,
    HEALTH_ALERT_PCT,
    HIGH_SPEED_KMH,
    RTH_BATTERY_ACTION,
    TAG_HIGH_SPEED,
    TAG_RTH_BATTERY,
)
from aerset_domain.messages import refusal


async def a_battery(client, tag: str, *, serial: str | None = None) -> str:
    """A pack in the inventory. `category = BATTERY` is the point of the helper:
    the crossing of point 1 keys off it and a `DRONE_STAB` with the same serial
    must not match."""
    r = await client.post(
        "/equipment",
        json={
            "category": "BATTERY",
            "brand": "DJI",
            "model": f"Batería Mini 3 Pro {tag}",
            "serial": serial if serial is not None else f"BAT-{tag}",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def a_confirmed_import(
    client, admin_engine, drone_id: str, *, proposal_extra: dict, events: list | None = None
) -> dict:
    """Upload, finish the job as the worker would, and confirm it. Returns the flight.

    **The date and the duration go in the BODY and not only in the proposal**, and
    that is the route's shape and not a shortcut: `confirm_flight_import` takes the
    same body `POST /flights` takes, so those two come from the form the pilot is
    looking at — pre-filled from the proposal by the screen. A helper that only set
    them on the proposal would have every flight land on one date with a duration of
    zero, which is what this comment exists to stop the next reader debugging.
    """
    proposal = {**PROPOSAL, **proposal_extra}
    job = (await upload(client, a_dji_header())).json()
    await finish_the_job(
        admin_engine,
        job["job_id"],
        proposal=proposal,
        telemetry=a_replay(),
        events=events or [],
        photos=[],
    )
    r = await client.post(
        f"/flights/import/{job['job_id']}/confirm",
        json={
            "equipment_id": drone_id,
            "flown_on": proposal["flown_on"],
            "duration_min": proposal["duration_min"],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# 1 · The record's battery finds the inventory
# ---------------------------------------------------------------------------


async def test_confirming_links_the_pack_the_record_named(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The whole of point 1: the serial the black box read becomes a row.

    Asserted on `battery_id` and on `battery_sn` at once, because the pair is the
    contract: the serial is always the truth about the flight and the id is only
    whether that serial is catalogued. A test that checked the id alone would pass
    on a route that had thrown the measurement away.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "link")
        pack = await a_battery(client, "link", serial="BAT-LINK")
        flight = await a_confirmed_import(
            client, black_box_admin_engine, drone, proposal_extra={"battery_sn": "BAT-LINK"}
        )
        assert flight["battery_id"] == pack
        assert flight["battery_sn"] == "BAT-LINK"


async def test_a_serial_nobody_registered_leaves_the_link_empty_and_keeps_the_serial(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The normal state of a pack nobody has catalogued, and it is NOT an error.

    This is the case the two fields exist for. Collapsing them would make «no
    tenemos esa batería dada de alta» indistinguishable from «este vuelo no llevaba
    batería», and only the first has something for a person to do about it.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "nolink")
        flight = await a_confirmed_import(
            client, black_box_admin_engine, drone, proposal_extra={"battery_sn": "BAT-GHOST"}
        )
        assert flight["battery_id"] is None
        assert flight["battery_sn"] == "BAT-GHOST"


async def test_a_drone_with_the_batterys_serial_is_NOT_the_battery(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`category = BATTERY` is a condition and not decoration.

    A serial is only unique among one manufacturer's batteries, so an aircraft and
    a pack can carry the same string. Without the category the crossing would hang
    a flight's battery off a drone, and `GET …/battery-health` would then serve a
    drone's «health» — a figure about a thing that has no cells.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        r = await client.post(
            "/equipment",
            json={
                "category": "DRONE_STAB",
                "brand": "DJI",
                "model": "Mini impostor",
                "serial": "BAT-CLASH",
                "weight_g": 249,
                "class_label_confirmed": False,
            },
        )
        assert r.status_code == 201, r.text
        drone = await a_drone(client, "clash")
        flight = await a_confirmed_import(
            client, black_box_admin_engine, drone, proposal_extra={"battery_sn": "BAT-CLASH"}
        )
        assert flight["battery_id"] is None, "an aircraft was taken for a battery"


async def test_the_match_is_resolved_when_the_JOB_is_READ_and_not_frozen_on_it(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """A pilot who registers the pack AFTER importing gets the match.

    This is why `battery_id` is not written onto the proposal: the proposal is what
    the worker measured and cannot change, while «is this pack catalogued» is a
    question about the studio's kit right now. Stored, the answer would stay «no»
    until the file was imported again.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        job = (await upload(client, a_dji_header())).json()
        await finish_the_job(
            black_box_admin_engine,
            job["job_id"],
            proposal={**PROPOSAL, "battery_sn": "BAT-LATE"},
            telemetry=a_replay(),
            events=[],
            photos=[],
        )
        before = (await client.get(f"/flights/import/{job['job_id']}")).json()
        assert before["battery_id"] is None
        assert before["battery_in_inventory"] is False

        pack = await a_battery(client, "late", serial="BAT-LATE")

        after = (await client.get(f"/flights/import/{job['job_id']}")).json()
        assert after["battery_id"] == pack
        assert after["battery_in_inventory"] is True


async def test_two_studios_with_the_SAME_battery_serial_do_not_cross(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Point 5, and the arrangement is the only one that can show it.

    Nothing makes a battery serial unique between studios — two operators buy the
    same pack model and DJI numbers them from the same pool — so a crossing here
    would not look like a bug in one studio's data. Both studios register `BAT-SAME`
    and each import has to find its own row.
    """
    first, second = black_box_studios["tenants"][:2]
    users = black_box_studios["users"]

    async with as_(black_box_engine, second, users[1]) as other:
        theirs = await a_battery(other, "same-b", serial="BAT-SAME")

    async with as_(black_box_engine, first, users[0]) as client:
        mine = await a_battery(client, "same-a", serial="BAT-SAME")
        drone = await a_drone(client, "same")
        flight = await a_confirmed_import(
            client, black_box_admin_engine, drone, proposal_extra={"battery_sn": "BAT-SAME"}
        )
        assert flight["battery_id"] == mine
        assert flight["battery_id"] != theirs


# ---------------------------------------------------------------------------
# 2 · The health series, and who it is about
# ---------------------------------------------------------------------------


async def test_a_camera_has_no_battery_health_and_is_told_so_as_a_battery(
    black_box_studios, black_box_engine
) -> None:
    """Point 2. A 404 whose noun is «la batería» and not «el equipo».

    The row exists and the caller can see it on the inventory screen, so a sentence
    denying «el equipo» would deny something that is in front of them. And it is a
    404 and not a 422: the request is well formed, what was asked for does not
    exist.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        camera = (
            await client.post(
                "/equipment",
                json={"category": "CAMERA", "brand": "DJI", "model": "Pocket 3"},
            )
        ).json()["id"]
        r = await client.get(f"/equipment/{camera}/battery-health")
        assert r.status_code == 404, r.text
        assert "batería" in r.json()["detail"].lower()


async def test_a_battery_of_ANOTHER_studio_answers_the_same_404(
    black_box_studios, black_box_engine
) -> None:
    """The other half of the same answer, and it is what makes it leak nothing.

    A camera here and a battery over there get the same sentence, so the reply
    cannot be used to learn that a given id is a battery in somebody's studio.
    """
    first, second = black_box_studios["tenants"][:2]
    users = black_box_studios["users"]
    async with as_(black_box_engine, second, users[1]) as other:
        theirs = await a_battery(other, "hidden")
    async with as_(black_box_engine, first, users[0]) as client:
        r = await client.get(f"/equipment/{theirs}/battery-health")
        assert r.status_code == 404


async def test_the_series_is_one_row_per_flight_with_the_health_derived(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The figures, and the one that is NOT stored.

    2.073 of 2.450 mAh is 84,6 %, which is the owner's oldest pack in May 2026 —
    the real measurement, used here so the arithmetic is checked against a number
    somebody can look up rather than an invented pair.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "series")
        pack = await a_battery(client, "series", serial="BAT-SERIES")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-SERIES",
                "battery_cycles": 8,
                "battery_full_capacity_mah": 2073,
                "battery_designed_capacity_mah": 2450,
                "battery_max_cell_deviation_v": 0.049,
                "battery_max_temperature_c": 30.1,
            },
        )
        body = (await client.get(f"/equipment/{pack}/battery-health")).json()

        assert body["flights"] == 1
        assert body["cycles"] == 8
        assert body["health_pct"] == 84.6
        assert body["series"][0]["health_pct"] == 84.6
        # A number and not a string: Pydantic serialises a `Decimal` as a string and
        # a chart that declared `number` then draws nothing and reports nothing.
        assert isinstance(body["series"][0]["max_cell_deviation_v"], float)
        assert body["series"][0]["max_cell_deviation_v"] == 0.049


async def test_a_flight_with_no_designed_capacity_answers_null_and_never_zero(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Measured: 1 of the owner's 35 records carries no `SmartBatteryStatic`.

    So the denominator can be absent, and the wrong answer is `0` — «0 % de salud»
    is the one figure on this screen that sends somebody to buy a battery that is
    fine.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "nodesign")
        pack = await a_battery(client, "nodesign", serial="BAT-NODESIGN")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-NODESIGN",
                "battery_full_capacity_mah": 3744,
                "battery_designed_capacity_mah": None,
                "battery_cycles": None,
                "battery_max_cell_deviation_v": 0.031,
            },
        )
        body = (await client.get(f"/equipment/{pack}/battery-health")).json()
        assert body["health_pct"] is None
        assert body["cycles"] is None
        # And the spread IS there: the two halves go missing independently, which is
        # the whole reason they are five columns and not one object.
        assert body["series"][0]["max_cell_deviation_v"] == 0.031


async def test_the_summary_takes_the_last_flight_that_ANSWERED_each_figure(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Not «the last flight», which is a different thing and the trap here.

    The newest flight of this pack carries no cycles; the one before it does. A
    summary built off `series[-1]` would report «sin ciclos» for a pack whose count
    is perfectly well known — a gap invented by the order of a list.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "gap")
        pack = await a_battery(client, "gap", serial="BAT-GAP")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-GAP",
                "flown_on": "2026-05-01",
                "battery_cycles": 6,
                "battery_full_capacity_mah": 2146,
                "battery_designed_capacity_mah": 2450,
                "battery_max_cell_deviation_v": 0.050,
            },
        )
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-GAP",
                "flown_on": "2026-05-31",
                "battery_cycles": None,
                "battery_full_capacity_mah": None,
                "battery_designed_capacity_mah": None,
                "battery_max_cell_deviation_v": 0.053,
            },
        )
        body = (await client.get(f"/equipment/{pack}/battery-health")).json()
        assert body["flights"] == 2
        assert body["cycles"] == 6, "the summary lost a cycle count the book still holds"
        assert body["health_pct"] == 87.6
        # The spread DOES come from the newest flight, because that one reported it.
        assert body["cell_deviation_last_v"] == 0.053
        assert body["cell_deviation_first_v"] == 0.050
        assert body["cell_deviation_trend_v"] == 0.003


async def test_the_thresholds_travel_and_are_the_measured_ones(
    black_box_studios, black_box_engine
) -> None:
    """Point 3. Crossed against the DOMAIN's constants and not against literals.

    A test with `0.09` written in it would pass on a route that had copied the
    number; this one fails the day the route stops reading `djilog`. The values
    themselves are pinned in `packages/shared-domain/tests/test_battery_health.py`
    against the distribution they came from.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        pack = await a_battery(client, "thresholds")
        body = (await client.get(f"/equipment/{pack}/battery-health")).json()
        assert body["cell_deviation_threshold_v"] == CELL_DEVIATION_ALERT_V
        assert body["health_threshold_pct"] == HEALTH_ALERT_PCT
        # An empty pack answers 200 with an empty series and both alerts off. A 404
        # would be wrong: the battery exists, it just has not flown.
        assert body["series"] == []
        assert body["cell_deviation_alert"] is False
        assert body["health_alert"] is False


async def test_the_alert_flags_follow_the_LAST_flight_and_not_the_worst_ever(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """A pack that had one bad flight in 2022 and has been fine since is fine.

    The nightly sweep asks the same question of the same rows, so this is also what
    stops the panel and the notification disagreeing about one pack.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "recovered")
        pack = await a_battery(client, "recovered", serial="BAT-RECOVERED")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-RECOVERED",
                "flown_on": "2022-10-03",
                "battery_max_cell_deviation_v": CELL_DEVIATION_ALERT_V + 0.05,
            },
        )
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-RECOVERED",
                "flown_on": "2026-05-31",
                "battery_max_cell_deviation_v": 0.030,
            },
        )
        body = (await client.get(f"/equipment/{pack}/battery-health")).json()
        assert body["cell_deviation_alert"] is False
        # And the worst is still PUBLISHED: «no warning» is not «nothing happened»,
        # and the history is what a person looks at before a shoot.
        assert body["cell_deviation_worst_v"] == CELL_DEVIATION_ALERT_V + 0.05


# ---------------------------------------------------------------------------
# 3 · The hours, split by where they came from
# ---------------------------------------------------------------------------


async def test_the_hours_split_by_source_and_still_add_up(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`from_log_min + typed_min == total_minutes`, always.

    The total is what the service threshold reads and it does NOT change: an
    imported flight is not a lesser flight. What is new is being able to say how
    much of it the aircraft measured — which is the claim of this phase, and a
    single figure cannot show it.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "hours")
        r = await client.post(
            "/flights",
            json={"equipment_id": drone, "flown_on": "2026-05-02", "duration_min": 11},
        )
        assert r.status_code == 201, r.text
        await a_confirmed_import(
            client, black_box_admin_engine, drone, proposal_extra={"duration_min": 6}
        )

        hours = (await client.get(f"/equipment/{drone}/hours")).json()
        assert hours["total_minutes"] == 17
        assert hours["from_log_min"] == 6
        assert hours["typed_min"] == 11
        assert hours["from_log_min"] + hours["typed_min"] == hours["total_minutes"]
        assert hours["from_log_flights"] == 1
        assert hours["flights"] == 2


async def test_the_firmware_seen_is_a_list_with_dates_and_the_last_one_on_the_detail(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Two versions, two windows, newest first — and the same answer on both routes.

    The two routes are the maintenance answer and the inventory detail, and they read
    ONE `GROUP BY` (`logbook.firmware_seen`) precisely so a screen cannot show them
    from two different moments.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "fw")
        for day, version in (
            ("2026-05-01", "01.00.0500"),
            ("2026-05-20", "01.01.0100"),
            ("2026-05-31", "01.01.0100"),
        ):
            await a_confirmed_import(
                client,
                black_box_admin_engine,
                drone,
                proposal_extra={"flown_on": day, "firmware": version},
            )

        hours = (await client.get(f"/equipment/{drone}/hours")).json()
        assert [f["firmware"] for f in hours["firmware_seen"]] == ["01.01.0100", "01.00.0500"]
        newest = hours["firmware_seen"][0]
        assert newest["first_seen_on"] == "2026-05-20"
        assert newest["last_seen_on"] == "2026-05-31"
        assert newest["flights"] == 2

        detail = (await client.get(f"/equipment/{drone}")).json()
        assert detail["last_firmware"] == "01.01.0100"
        assert detail["firmware_seen"] == hours["firmware_seen"]


# ---------------------------------------------------------------------------
# 4 · The tags
# ---------------------------------------------------------------------------


async def test_confirming_writes_the_automatic_tags_the_record_earned(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Both automatic tags at once, from the two facts that produce them.

    `RTH_BATTERY_ACTION` is `SmartPowerGoHome`, measured in 4 of the owner's 35
    records; the speed threshold is `HIGH_SPEED_KMH`. Both are read from the domain
    so this test cannot pass on a route that copied either number.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "autotags")
        flight = await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={"max_speed_kmh": HIGH_SPEED_KMH},
            events=[
                {
                    "t_ms": 1000,
                    "kind": "flight_action",
                    "severity": "warning",
                    "code": RTH_BATTERY_ACTION,
                    "message": "Acción automática",
                }
            ],
        )
        tags = (await client.get(f"/flights/{flight['id']}/tags")).json()
        assert sorted(t["tag"] for t in tags) == sorted([TAG_HIGH_SPEED, TAG_RTH_BATTERY])
        assert {t["kind"] for t in tags} == {"auto"}


async def test_a_flight_that_trips_neither_reading_gets_no_tags(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The probe of the test above: a rule that tagged everything would pass it.

    One km/h under the threshold and the pilot's own `AppAutoGoHome` — which is the
    button being pressed and deliberately NOT the battery deciding.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "notags")
        flight = await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={"max_speed_kmh": HIGH_SPEED_KMH - 1},
            events=[
                {
                    "t_ms": 1000,
                    "kind": "flight_action",
                    "severity": "warning",
                    "code": "AppAutoGoHome",
                    "message": "Acción automática",
                }
            ],
        )
        assert (await client.get(f"/flights/{flight['id']}/tags")).json() == []


async def test_a_manual_tag_may_not_take_a_name_the_importer_owns(
    black_box_studios, black_box_engine
) -> None:
    """Its own key, because the way out is «pick another word» and nothing else.

    If it were allowed, the next confirm of the same record would adopt a person's
    tag as its own — an edit undone by a machine, silently.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "reserved")
        flight = (
            await client.post("/flights", json={"equipment_id": drone, "flown_on": "2026-05-02"})
        ).json()
        r = await client.put(f"/flights/{flight['id']}/tags", json={"tags": [TAG_HIGH_SPEED]})
        assert r.status_code == 422, r.text
        # The payload is problem+json and carries no `code` — the key lives on the
        # exception and in the log. What a person reads is the catalogue's sentence,
        # so the assertion goes through `refusal()`: a test with the words typed into
        # it would pass on a route that raised the wrong key with a right-looking
        # sentence, which is the pair `test_refusal_catalogue.py` crosses.
        assert r.json()["detail"] == refusal("flight_tag.reserved", "es", tag=TAG_HIGH_SPEED)


@pytest.mark.parametrize(
    "bad", ["Con Mayúsculas", "dos palabras", "_empieza-mal", "x" * 41, "acentuada-ñ"]
)
async def test_a_tag_that_could_never_be_found_by_the_filter_is_refused(
    black_box_studios, black_box_engine, bad: str
) -> None:
    """The shape, and it is checked BEFORE the reserved names.

    «Velocidad Alta» is told what a tag looks like rather than that it is reserved,
    which it is not. And the refusal exists because of the filter: a tag with a
    capital or a space enters, and then `?tag=` never finds it — the most silent
    failure a filter can have.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, f"shape-{uuid.uuid4().hex[:6]}")
        flight = (
            await client.post("/flights", json={"equipment_id": drone, "flown_on": "2026-05-02"})
        ).json()
        r = await client.put(f"/flights/{flight['id']}/tags", json={"tags": [bad]})
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == refusal("flight_tag.invalid", "es", tag=bad)


async def test_putting_manual_tags_replaces_them_and_leaves_the_automatic_ones(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The frontier of point 4, in both directions and in one test.

    First a `PUT` that adds two words to a flight that already carries an automatic
    tag; then a `PUT` that removes one of them. The automatic tag has to survive
    both, because it is a claim about what the record measured and not an opinion.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "mixed")
        flight = await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={"max_speed_kmh": HIGH_SPEED_KMH + 5},
        )

        first = (
            await client.put(f"/flights/{flight['id']}/tags", json={"tags": ["boda", "playa"]})
        ).json()
        assert sorted(t["tag"] for t in first) == ["boda", TAG_HIGH_SPEED, "playa"]
        assert {t["tag"]: t["kind"] for t in first}[TAG_HIGH_SPEED] == "auto"
        assert {t["tag"]: t["kind"] for t in first}["boda"] == "manual"

        second = (
            await client.put(f"/flights/{flight['id']}/tags", json={"tags": ["playa"]})
        ).json()
        assert sorted(t["tag"] for t in second) == [TAG_HIGH_SPEED, "playa"]

        empty = (await client.put(f"/flights/{flight['id']}/tags", json={"tags": []})).json()
        assert [t["tag"] for t in empty] == [TAG_HIGH_SPEED], (
            "an empty body took an automatic tag with it"
        )


async def test_the_filter_finds_the_tagged_flights_and_an_unknown_tag_is_an_empty_list(
    black_box_studios, black_box_engine
) -> None:
    """`?tag=` and the one decision about it: an unknown tag is not a 422.

    The vocabulary is open, so there is no list to validate against — and «no hay
    vuelos con esa etiqueta» is also the true answer for a tag whose last flight was
    deleted.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "filter")
        tagged, plain = [
            (await client.post("/flights", json={"equipment_id": drone, "flown_on": day})).json()
            for day in ("2026-05-02", "2026-05-03")
        ]
        await client.put(f"/flights/{tagged['id']}/tags", json={"tags": ["rodaje"]})

        found = (await client.get("/flights?tag=rodaje")).json()
        assert [f["id"] for f in found] == [tagged["id"]]
        assert plain["id"] not in [f["id"] for f in found]
        # And the tags ride on the LIST too, in one query for the page.
        assert [t["tag"] for t in found[0]["tags"]] == ["rodaje"]

        assert (await client.get("/flights?tag=no-existe")).json() == []
        assert (await client.get("/flights?tag=RODAJE")).json() == [], (
            "the filter folded case and matched a tag nobody wrote"
        )


async def test_a_tag_does_not_reach_another_studio(black_box_studios, black_box_engine) -> None:
    """Point 5 for `flight_tags`: FORCE RLS with a tenant policy and no platform path.

    The second studio asks for the same word and gets nothing — and it also cannot
    read the first studio's flight to tag it, which is the 404 above.
    """
    first, second = black_box_studios["tenants"][:2]
    users = black_box_studios["users"]
    async with as_(black_box_engine, first, users[0]) as client:
        drone = await a_drone(client, "rls")
        flight = (
            await client.post("/flights", json={"equipment_id": drone, "flown_on": "2026-05-02"})
        ).json()
        await client.put(f"/flights/{flight['id']}/tags", json={"tags": ["secreto"]})

    async with as_(black_box_engine, second, users[1]) as other:
        assert (await other.get("/flights?tag=secreto")).json() == []
        assert (await other.get(f"/flights/{flight['id']}/tags")).status_code == 404
        assert (
            await other.put(f"/flights/{flight['id']}/tags", json={"tags": ["mio"]})
        ).status_code == 404


async def test_the_tags_are_in_the_export_and_so_is_what_the_pack_said(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`EXPORT_COLUMNS` promises «every column», and this is that promise checked.

    A migration that widens `flights` and leaves the export behind makes the export
    quietly stop being the whole logbook — which is the hostage-taking it exists
    against. Asserted on the CSV's own cells and on the header's order, because the
    header and the `SELECT` are written apart on purpose.
    """
    import csv
    import io

    from aerset_api.routes.logbook import EXPORT_COLUMNS

    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "export")
        pack = await a_battery(client, "export", serial="BAT-EXPORT")
        flight = await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-EXPORT",
                "battery_cycles": 8,
                "battery_full_capacity_mah": 2073,
                "battery_designed_capacity_mah": 2450,
                "battery_max_cell_deviation_v": 0.049,
                "battery_max_temperature_c": 30.1,
                "max_speed_kmh": HIGH_SPEED_KMH + 1,
            },
        )
        await client.put(f"/flights/{flight['id']}/tags", json={"tags": ["boda"]})

        r = await client.get("/flights/export.csv")
        rows = list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))
        row = next(x for x in rows if x["flight_id"] == flight["id"])

        assert list(row) == list(EXPORT_COLUMNS)
        assert row["battery_id"] == pack
        assert row["battery_sn"] == "BAT-EXPORT"
        assert row["battery_cycles"] == "8"
        assert row["battery_designed_capacity_mah"] == "2450"
        # The decimal point stays a POINT in a CSV, whatever the reader's language:
        # a file whose numbers change shape cannot be read back by the tool it was
        # exported for.
        assert row["battery_max_cell_deviation_v"] == "0.049"
        assert sorted(row["tags"].split()) == sorted(["boda", TAG_HIGH_SPEED])


async def test_deleting_a_battery_from_the_inventory_keeps_the_flights(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`SET NULL` and not `RESTRICT`, which is the difference from `equipment_id`.

    Throwing a pack away is the normal end of a battery's life. It must not be the
    reason a flight cannot be deleted from the inventory screen, and it must not take
    the flight with it — the serial the record read is still the truth about that
    flight.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "gone")
        pack = await a_battery(client, "gone", serial="BAT-GONE")
        flight = await a_confirmed_import(
            client, black_box_admin_engine, drone, proposal_extra={"battery_sn": "BAT-GONE"}
        )
        assert flight["battery_id"] == pack

        assert (await client.delete(f"/equipment/{pack}")).status_code == 204

        after = next(f for f in (await client.get("/flights")).json() if f["id"] == flight["id"])
        assert after["battery_id"] is None
        assert after["battery_sn"] == "BAT-GONE", "the measurement went with the inventory row"


async def test_the_composite_key_refuses_a_battery_of_another_studio(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The frontier written in the KEY and not only in the code (0108).

    The route resolves the battery inside the tenant, so this cannot happen through
    an HTTP request — which is exactly why it is asserted against the database: with
    a plain foreign key the row would be writable, and the `SET NULL` of a delete
    would cross the frontier without passing through any policy (measured in 0039).
    """
    first, second = black_box_studios["tenants"][:2]
    users = black_box_studios["users"]
    async with as_(black_box_engine, second, users[1]) as other:
        theirs = await a_battery(other, "foreign")
    async with as_(black_box_engine, first, users[0]) as client:
        drone = await a_drone(client, "foreign")
        flight = (
            await client.post("/flights", json={"equipment_id": drone, "flown_on": "2026-05-02"})
        ).json()

    async with black_box_admin_engine.begin() as conn:
        with pytest.raises(Exception) as caught:
            await conn.execute(
                text("UPDATE flights SET battery_id = :b WHERE id = :f"),
                {"b": theirs, "f": flight["id"]},
            )
    assert "fk_flights_battery" in str(caught.value), (
        f"the cross-tenant link was accepted, or refused by something else: {caught.value}"
    )
