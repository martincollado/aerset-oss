# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every pack the records name, registered or not — `GET /v1/equipment/batteries`.

Issue **#245**, phase 4. `GET /equipment/{id}/battery-health` can only answer about
a row of `equipment`, so the pack the records mention and nobody ever registered is
invisible to it — and that is the common case. Six questions this file answers and
nothing else does:

**1. Does an unregistered serial come out at all?** It is the whole point: a pack
nobody typed into the inventory still flew, and the list has to say so rather than
hide it.

**2. Is the inventory match resolved on THIS read?** `flights.battery_id` is
written at confirm and nothing rewrites it afterwards, so a pack registered today
has a stored link of `NULL` over every flight it already flew. The list resolves
the match live — the rule `logbook.aircraft_in_inventory` writes down — and
publishes `linked_flights` so the gap between the two is a number instead of a
silence.

**3. Is that gap the one that needs a migration?** Yes, and the test below measures
it from both ends at once: this list says «10 flights» and `battery-health`, which
joins on the stored claim, says zero. Closing it is a backfill, i.e. the next wave.

**4. Is the route SHADOWED?** `equipment.router` carries `GET /equipment/{id}` with
a UUID parameter and is included before the module that owns the battery
arithmetic. A literal path declared in the wrong place is answered with a 422 about
a malformed id — no error, no log line, a wrong answer.

**5. Is a trend a trend?** One measurement is a reading. `0,000` would be read as
«flat», which is a claim about a pack nobody measured twice.

**6. Does any of it cross a studio?** Two studios are alive and both carry a flight
whose record named the SAME serial — which is the only arrangement in which the
crossing can be seen to go wrong, because a serial is not unique between studios.

The fixtures are `black_box.py`'s. It skips —never silently passes— when the
database or migration 0108 is not there.
"""

from __future__ import annotations

from black_box import a_drone, as_
from test_battery_and_tags import a_battery, a_confirmed_import

from aerset_domain.djilog import CELL_DEVIATION_ALERT_V, HEALTH_ALERT_PCT


def _row(body: dict, serial: str) -> dict:
    """The row for one serial, or a failure that names what did come back."""
    for row in body["batteries"]:
        if row["battery_sn"] == serial:
            return row
    raise AssertionError(f"{serial} not in {[b['battery_sn'] for b in body['batteries']]}")


# ---------------------------------------------------------------------------
# 1 · The route exists at all, i.e. it is not shadowed by `/{equipment_id}`
# ---------------------------------------------------------------------------


async def test_the_literal_path_is_not_eaten_by_the_uuid_parameter(
    black_box_studios, black_box_engine
) -> None:
    """A 422 here would be route shadowing, and it is the failure with no symptom.

    The assertion is on the ABSENCE of 422 and not merely on 200: a 200 could
    arrive from some future handler, while a 422 can only arrive from
    `/{equipment_id}` having matched the word «batteries» and failed to parse it as
    a UUID. That is the shape this test exists to keep out.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        r = await client.get("/equipment/batteries")
        assert r.status_code == 200, r.text
        assert r.json()["batteries"] == []
        assert r.json()["not_in_inventory"] == 0


# ---------------------------------------------------------------------------
# 2 · A pack nobody registered
# ---------------------------------------------------------------------------


async def test_a_serial_nobody_registered_is_LISTED_and_says_so(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """«Vista en los registros, no en el inventario» is a normal state, not a gap.

    `equipment_id` is `None` and `battery_sn` is the measurement, and the two are
    kept apart on purpose: collapsing them would make this pack either invisible or
    a fiction. Nothing is created here — a row in somebody's inventory is a
    person's act (#78, #134).
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "unreg")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-UNREGISTERED",
                "battery_cycles": 12,
                "battery_full_capacity_mah": 2073,
                "battery_designed_capacity_mah": 2450,
                "battery_max_temperature_c": 30.1,
            },
        )
        body = (await client.get("/equipment/batteries")).json()
        row = _row(body, "BAT-UNREGISTERED")

        assert row["equipment_id"] is None
        assert row["name"] is None
        assert row["flights"] == 1
        assert row["cycles"] == 12
        assert row["health_pct"] == 84.6
        assert body["not_in_inventory"] == 1

        # And the inventory is untouched: this route creates nothing.
        inventory = (await client.get("/equipment")).json()
        assert [e for e in inventory if e["category"] == "BATTERY"] == []


async def test_the_temperature_travels_as_a_NUMBER_and_not_a_string(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`Decimal` serialises as a string and a chart that declared `number` draws
    nothing and reports nothing — measured once already on `max_wind_ms`."""
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "num")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-NUM",
                "battery_max_temperature_c": 44.7,
                "battery_max_cell_deviation_v": 0.049,
            },
        )
        row = _row((await client.get("/equipment/batteries")).json(), "BAT-NUM")
        assert isinstance(row["max_temperature_c"], float)
        assert row["max_temperature_c"] == 44.7
        assert isinstance(row["cell_deviation_worst_v"], float)


# ---------------------------------------------------------------------------
# 3 · The inventory match, and the gap only a migration can close
# ---------------------------------------------------------------------------


async def test_a_pack_registered_BEFORE_the_import_is_linked_on_every_flight(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The ordinary case: the claim was written at confirm, so the two agree."""
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "before")
        pack = await a_battery(client, "before", serial="BAT-BEFORE")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={"battery_sn": "BAT-BEFORE"},
        )
        row = _row((await client.get("/equipment/batteries")).json(), "BAT-BEFORE")
        assert row["equipment_id"] == pack
        assert row["name"] == "DJI Batería Mini 3 Pro before"
        assert row["flights"] == 1
        assert row["linked_flights"] == 1


async def test_registering_the_pack_AFTERWARDS_reaches_the_flights_it_ALREADY_flew(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """**The gap wave 76d could only publish as a number, closed by migration 0123.**

    Nothing used to rewrite `flights.battery_id` once a flight was confirmed, so a
    pack somebody registered today had a stored link of `NULL` over its whole
    history — and `GET /equipment/{id}/battery-health`, which joins on that claim
    for the reasons its own header gives, answered ZERO flights about a pack that
    had flown. This test used to assert exactly that, and it was renamed rather than
    deleted so the `git log` says what changed.

    Now `POST /v1/equipment` calls `app_relink_flight_batteries()`, so the two
    routes agree: the list resolves the match on THIS read (it still does, because
    «is this in the studio's kit right now» is a question a stored answer goes stale
    on) and `linked_flights` equals `flights` because the claim was written too.

    `cycles` is asserted beside them for a reason: it comes from the record and not
    from the link, so a relink that had somehow rewritten the wrong flight would
    still show a pack with the right count and the wrong wear.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "after")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={"battery_sn": "BAT-AFTER", "battery_cycles": 41},
        )
        # Only now does anybody type the pack into the inventory.
        pack = await a_battery(client, "after", serial="BAT-AFTER")

        row = _row((await client.get("/equipment/batteries")).json(), "BAT-AFTER")
        assert row["equipment_id"] == pack, "the match is not resolved on this read"
        assert row["flights"] == 1
        assert row["linked_flights"] == 1, "registering the pack did not reach its flights"
        assert row["cycles"] == 41

        health = (await client.get(f"/equipment/{pack}/battery-health")).json()
        assert health["flights"] == 1, "battery-health joins on the claim, which is now written"
        assert health["cycles"] == 41


async def test_CORRECTING_a_serial_reaches_the_flights_the_wrong_one_never_matched(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """A typo fixed on the inventory row is the second way a pack arrives late.

    `PATCH /v1/equipment/{id}` relinks too, and only when the category or the serial
    MOVED: renaming a pack is by far the commonest edit and has no flights to reach.
    Asserting the `0 → 1` across the edit is what distinguishes «the relink ran on
    the correction» from «the relink runs on every write», which would be correct
    and merely wasteful — and from «it only runs on creation», which is the silent
    hole.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "typo")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={"battery_sn": "BAT-TYPO"},
        )
        pack = await a_battery(client, "typo", serial="BAT-TYP0")  # zero, not an O

        row = _row((await client.get("/equipment/batteries")).json(), "BAT-TYPO")
        assert row["equipment_id"] is None, "a serial that does not match must not match"
        assert row["linked_flights"] == 0

        fixed = await client.patch(
            f"/equipment/{pack}",
            json={
                "category": "BATTERY",
                "model": "Batería Mini 3 Pro typo",
                "brand": "DJI",
                "serial": "BAT-TYPO",
            },
        )
        assert fixed.status_code == 200, fixed.text

        row = _row((await client.get("/equipment/batteries")).json(), "BAT-TYPO")
        assert row["equipment_id"] == pack
        assert row["linked_flights"] == 1, "correcting the serial did not reach the flights"


async def test_the_inventory_serial_is_matched_FOLDED_and_the_grouping_key_is_not(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The asymmetry, deliberately: `battery_sn` is written by the aircraft into its
    own record and never by a person into a form, so «two spellings of one pack» is
    not a state that arises for it. `equipment.serial` IS typed, so the comparison
    against it folds — the one normalizer, imported from `flight_papers`.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "fold")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={"battery_sn": "BAT-FOLD"},
        )
        pack = await a_battery(client, "fold", serial="bat-fold")

        row = _row((await client.get("/equipment/batteries")).json(), "BAT-FOLD")
        assert row["equipment_id"] == pack
        # The measurement is kept as the record wrote it, never rewritten to the
        # spelling somebody typed.
        assert row["battery_sn"] == "BAT-FOLD"
        # **And the STORED link is NOT written here, which is the asymmetry migration
        # 0123 argues for rather than an oversight.** The read-time match folds (one
        # normalizer, `flight_papers._folded`); the relink compares the serial
        # EXACTLY, because a migration cannot import the domain's fold and a second
        # fold written in SQL would be a second answer to «is this the pack in the
        # inventory». So a studio whose typed serial differs from the record's only
        # in case sees its pack NAMED and its stored link short — and that residue is
        # what `linked_flights` is in the response for. If this ever reads 1, the
        # relink has grown a fold of its own and there are now two.
        assert row["linked_flights"] == 0


# ---------------------------------------------------------------------------
# 4 · A trend is a trend, and the thresholds travel
# ---------------------------------------------------------------------------


async def test_one_measurement_is_a_reading_and_NOT_a_trend(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`0,000` would be drawn as «flat», which is a claim nobody measured."""
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "once")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={"battery_sn": "BAT-ONCE", "battery_max_cell_deviation_v": 0.031},
        )
        row = _row((await client.get("/equipment/batteries")).json(), "BAT-ONCE")
        assert row["cell_deviation_first_v"] == 0.031
        assert row["cell_deviation_last_v"] == 0.031
        assert row["cell_deviation_trend_v"] is None


async def test_the_trend_is_last_minus_first_in_the_order_they_were_FLOWN(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Oldest to newest, and rounded: subtracting two three-decimal numbers through
    binary floats yields `0.020000000000000004`, and that is what would travel."""
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "trend")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-TREND",
                "flown_on": "2026-05-01",
                "battery_max_cell_deviation_v": 0.031,
            },
        )
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-TREND",
                "flown_on": "2026-05-31",
                "battery_max_cell_deviation_v": 0.051,
            },
        )
        row = _row((await client.get("/equipment/batteries")).json(), "BAT-TREND")
        assert row["flights"] == 2
        assert row["cell_deviation_first_v"] == 0.031
        assert row["cell_deviation_last_v"] == 0.051
        assert row["cell_deviation_trend_v"] == 0.02
        assert row["cell_deviation_worst_v"] == 0.051
        assert row["first_flown_on"] == "2026-05-01"
        assert row["last_flown_on"] == "2026-05-31"


async def test_the_alert_reads_the_LAST_measured_value_and_not_the_worst_ever(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """A pack that had one bad flight in 2022 and has been fine since is not a pack
    to warn about — and the nightly sweep asks the same question, so the panel, the
    list and the notification cannot disagree."""
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "alert")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-ALERT",
                "flown_on": "2026-05-01",
                "battery_max_cell_deviation_v": round(CELL_DEVIATION_ALERT_V + 0.02, 3),
            },
        )
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={
                "battery_sn": "BAT-ALERT",
                "flown_on": "2026-05-31",
                "battery_max_cell_deviation_v": round(CELL_DEVIATION_ALERT_V - 0.02, 3),
            },
        )
        body = (await client.get("/equipment/batteries")).json()
        row = _row(body, "BAT-ALERT")
        assert row["cell_deviation_alert"] is False
        assert row["cell_deviation_worst_v"] > CELL_DEVIATION_ALERT_V

        # The two thresholds travel, so no screen has to hard-code a fourth copy.
        assert body["cell_deviation_threshold_v"] == CELL_DEVIATION_ALERT_V
        assert body["health_threshold_pct"] == HEALTH_ALERT_PCT


# ---------------------------------------------------------------------------
# 5 · The studio frontier
# ---------------------------------------------------------------------------


async def test_two_studios_with_the_SAME_serial_see_only_their_own_flights(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """A serial is not unique between studios and nothing says it should be, so this
    is the only arrangement in which the grouping can be seen to cross."""
    first, second = black_box_studios["tenants"][:2]
    users = black_box_studios["users"]

    async with as_(black_box_engine, second, users[1]) as other:
        drone = await a_drone(other, "shared-b")
        await a_confirmed_import(
            other,
            black_box_admin_engine,
            drone,
            proposal_extra={"battery_sn": "BAT-SHARED", "flown_on": "2026-05-02"},
        )
        await a_confirmed_import(
            other,
            black_box_admin_engine,
            drone,
            proposal_extra={"battery_sn": "BAT-SHARED", "flown_on": "2026-05-03"},
        )

    async with as_(black_box_engine, first, users[0]) as client:
        drone = await a_drone(client, "shared-a")
        await a_confirmed_import(
            client,
            black_box_admin_engine,
            drone,
            proposal_extra={"battery_sn": "BAT-SHARED", "flown_on": "2026-05-01"},
        )
        row = _row((await client.get("/equipment/batteries")).json(), "BAT-SHARED")
        assert row["flights"] == 1, "the other studio's flights were counted"
        assert row["last_flown_on"] == "2026-05-01"

    async with as_(black_box_engine, second, users[1]) as other:
        row = _row((await other.get("/equipment/batteries")).json(), "BAT-SHARED")
        assert row["flights"] == 2
