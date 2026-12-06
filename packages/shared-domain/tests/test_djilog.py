# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the DJI reader promises, measured (issues #242, #243).

**No real record is committed to this repository and none ever will be.** The
owner's thirty-five are real flights of a real person — where they were, second
by second, over four years — so what is here is SYNTHESISED to the shape
`dji-log` produces, and the one test that touches the real ones lives in
`apps/worker/tests/test_dji_import.py` and skips when the folder is not there.

The synthetic frames are not invented out of nothing either: their field names
and types are transcribed from `dji-log-parser` 0.5.7's own `frame/*.rs`, which
is MIT and therefore legitimate to read (the licence that could not be read is
`open-dronelog`'s AGPL — see ADR-026).
"""

from __future__ import annotations

import json
import math

import pytest

from aerset_domain.djilog import (
    EVENT_KINDS,
    MAX_EVENTS,
    REPLAY_CONTRACT,
    SEVERITIES,
    DjiFlightSummary,
    InvalidDjiLog,
    decode_replay,
    encode_replay,
    parse_dji_log,
)
from aerset_domain.flightlog import FlightLogSummary

# ---------------------------------------------------------------------------
# The forge
# ---------------------------------------------------------------------------

#: Santander's bay, which is where the owner's records are. Any point would do
#: for the arithmetic; a real one keeps the distances legible when a test fails.
_LAT, _LON = 43.4623, -3.8099


def frame(
    index: int,
    *,
    lat: float | None = None,
    lon: float | None = None,
    height: float = 0.0,
    mode: str = "Hover",
    photo: bool = False,
    video: bool = False,
    uplink: int = 90,
    downlink: int = 90,
    tip: str = "",
    warn: str = "",
    **osd: object,
) -> dict:
    """One frame exactly as the CLI serialises it: camelCase, nested by block."""
    seconds = index / 10
    return {
        "custom": {"dateTime": f"2026-05-31T15:48:{13 + seconds:06.3f}Z"},
        "osd": {
            "flyTime": seconds,
            "latitude": _LAT + (index * 1e-5) if lat is None else lat,
            "longitude": _LON if lon is None else lon,
            "height": height,
            "heightMax": height,
            "vpsHeight": height,
            "altitude": height + 12.0,
            "xSpeed": 3.0,
            "ySpeed": 0.0,
            "zSpeed": 0.0,
            "pitch": 1.5,
            "roll": -0.5,
            "yaw": 180.0,
            "flycState": mode,
            "flightAction": "None",
            "goHomeStatus": "Standby",
            "gpsNum": 14,
            "isGpdUsed": True,
            "isCompassError": False,
            "imuInitFailReason": "None",
            "isBarometerDeadInAir": False,
            "isOutOfLimit": False,
            **osd,
        },
        "gimbal": {"pitch": -30.0, "roll": 0.0, "yaw": 180.0, "mode": "FPV"},
        "camera": {"isPhoto": photo, "isVideo": video},
        "rc": {
            "uplinkSignal": uplink,
            "downlinkSignal": downlink,
            "aileron": 1024,
            "elevator": 1024,
            "throttle": 1024,
            "rudder": 1024,
        },
        "battery": {
            "chargeLevel": max(0, 100 - index // 20),
            "voltage": 7.9,
            "current": -8.4,
            "currentCapacity": 2200,
            "fullCapacity": 2453,
            "cellNum": 2,
            "cellVoltages": [3.95, 3.94],
            "temperature": 24.5,
        },
        "home": {
            "latitude": _LAT,
            "longitude": _LON,
            "altitude": 12.0,
            "isHomeRecord": True,
            "isNearHeightLimit": False,
            "isNearDistanceLimit": False,
            "goHomeHeight": 30,
            "maxAllowedHeight": 120.0,
        },
        "recover": {
            "appPlatform": "iOS",
            "appVersion": "1.13.7",
            "aircraftName": "Mini 3 Pro del jefe",
            "aircraftSn": "1ZNBJ7T00A00XX",
            "cameraSn": "3P4KJ2M0012345",
            "rcSn": "5AMBK3900ABCDE",
            "batterySn": "0X8ZK6600FGHIJ",
        },
        "app": {"tip": tip, "warn": warn},
    }


def frames_json(frames: list[dict], **details: object) -> bytes:
    return json.dumps(
        {
            "version": 14,
            "details": {
                "totalTime": len(frames) / 10,
                "totalDistance": 400.0,
                "maxHeight": 80.0,
                "maxHorizontalSpeed": 12.0,
                "maxVerticalSpeed": 3.0,
                "photoNum": 2,
                "videoTime": 41,
                "aircraftName": "Mini 3 Pro del jefe",
                "aircraftSn": "1ZNBJ7T00A00XX",
                "cameraSn": "3P4KJ2M0012345",
                "rcSn": "5AMBK3900ABCDE",
                "appPlatform": "iOS",
                "appVersion": "1.13.7",
                "latitude": _LAT,
                "longitude": _LON,
                "momentPicLatitude": [_LAT, 0.0, 0.0, 0.0],
                "momentPicLongitude": [_LON, 0.0, 0.0, 0.0],
                **details,
            },
            "frames": frames,
        }
    ).encode()


def raw_json(records: list[dict]) -> bytes:
    return json.dumps({"version": 14, "details": {}, "records": records}).encode()


def a_flight(count: int = 120) -> list[dict]:
    return [frame(i, height=min(i, 80)) for i in range(count)]


# ---------------------------------------------------------------------------
# 1 · The summary is the SAME shape the CSV import already fills in
# ---------------------------------------------------------------------------


def test_the_dji_summary_carries_every_field_of_the_csv_one() -> None:
    """The screen is pre-filled by two importers and must not learn two shapes.

    This is the assertion that stops the two drifting: a field added to the CSV
    summary tomorrow fails here until this one has it too.
    """
    csv_fields = set(FlightLogSummary.__dataclass_fields__)
    dji_fields = set(DjiFlightSummary.__dataclass_fields__)
    assert csv_fields <= dji_fields, (
        f"the DJI summary is missing {sorted(csv_fields - dji_fields)}; the flight form "
        "is pre-filled by both and cannot have two shapes"
    )


def test_it_reads_the_flight() -> None:
    parse = parse_dji_log(frames_json(a_flight()))
    summary = parse.summary

    assert summary.source == "DJI"
    assert summary.sample_count == 120
    assert summary.duration_s == 12
    assert summary.duration_min == 0
    assert summary.max_altitude_m == 80
    # 119 steps of 1e-5 degrees of latitude, ~1,11 m each.
    assert 125 <= summary.max_distance_m <= 140
    assert summary.travelled_m == summary.max_distance_m
    assert summary.max_speed_kmh == round(3.0 * 3.6)
    assert summary.polyline
    assert summary.track_points == 120
    assert summary.unread == ("el firmware y la posición del piloto",)


def test_it_reads_what_only_the_dji_record_brings() -> None:
    parse = parse_dji_log(
        frames_json(a_flight()),
        raw_json(
            [
                {"type": "Firmware", "content": {"senderType": "Camera", "version": "1.0.0"}},
                {"type": "Firmware", "content": {"senderType": "MC", "version": "01.00.0600"}},
            ]
        ),
    )
    summary = parse.summary
    assert summary.aircraft_name == "Mini 3 Pro del jefe"
    assert summary.aircraft_sn == "1ZNBJ7T00A00XX"
    assert summary.battery_sn == "0X8ZK6600FGHIJ"
    assert summary.camera_sn == "3P4KJ2M0012345"
    assert summary.rc_sn == "5AMBK3900ABCDE"
    assert summary.app_version == "1.13.7"
    # The flight controller's, never the first component that spoke.
    assert summary.firmware == "01.00.0600"


def test_the_counts_come_from_the_frames_and_never_from_details() -> None:
    """Trap 6, and it is the one that was caught by looking at a real record.

    Over the owner's flight of 2026-11-01 `details.videoTime` says 7155 for a
    flight of 1.349 s and `details.photoNum` says zero over twenty-one pulses of
    `isPhoto`. So `details` is contradicted here on purpose: a figure under a
    label that means something else is worse than not having it.
    """
    frames = [
        frame(0),
        frame(1, photo=True),
        frame(2, video=True),
        frame(3, video=True),
        frame(4, video=True),
        frame(5),
        frame(6, photo=True),
    ]
    parse = parse_dji_log(frames_json(frames, photoNum=99, videoTime=7155))
    # Two pulses, not the ninety-nine `details` claims.
    assert parse.summary.photo_count == 2
    # Three frames recording at 10 Hz: the gaps 2->3 and 3->4, i.e. 0,2 s, which
    # rounds to zero seconds — and zero is the honest answer for a take that
    # short. Nothing near the 7155 `details` reports.
    assert parse.summary.video_seconds == 0

    long_take = [frame(0)] + [frame(i, video=True) for i in range(1, 200)]
    assert parse_dji_log(frames_json(long_take)).summary.video_seconds == 20


def test_the_height_of_the_summary_is_above_take_off_and_never_above_the_sea() -> None:
    """ADR-026's rule, and it is the one worth a test of its own.

    The record carries both and the blob keeps both; what the logbook publishes
    is the one above the take-off point. Confusing them produces a figure that
    reads like an aeronautical altitude without being one.
    """
    parse = parse_dji_log(frames_json([frame(i, height=50.0) for i in range(10)]))
    assert parse.summary.max_altitude_m == 50
    assert decode_replay(parse.telemetry)["series"]["altitude"][0] == 62.0


def test_the_samples_before_the_gps_lock_do_not_reach_the_track() -> None:
    """Trap 2, the same one both CSVs have. Taking (0, 0) as good turns a 400 m
    flight into a 5.000 km one."""
    frames = [frame(i, lat=0.0, lon=0.0) for i in range(5)] + a_flight(20)
    parse = parse_dji_log(frames_json(frames))
    assert parse.summary.sample_count == 25
    assert parse.summary.track_points == 20
    assert parse.summary.max_distance_m is not None
    assert parse.summary.max_distance_m < 100
    # And the sample still exists in the series: it happened, its position is
    # simply not known.
    assert decode_replay(parse.telemetry)["point_count"] == 25


def test_a_record_with_no_clock_is_not_dated_1970() -> None:
    """Trap 4. A flight dated 1970 in a logbook reads as a fact."""
    frames = a_flight(10)
    for one in frames:
        one["custom"]["dateTime"] = "1970-01-01T00:00:00Z"
    parse = parse_dji_log(frames_json(frames))
    assert parse.summary.started_at is None
    assert parse.summary.times_are_utc is False
    assert "la fecha y la hora" in parse.summary.unread
    # The duration survives: it comes from the aircraft's own counter.
    assert parse.summary.duration_s == 0 or parse.summary.duration_s is not None


# ---------------------------------------------------------------------------
# 2 · The blob
# ---------------------------------------------------------------------------


def test_the_replay_round_trips() -> None:
    blob = encode_replay(
        t_ms=[0, 100, 200],
        lat=[43.4623456, 43.4623556, 43.4623656],
        lon=[-3.8099123, -3.8099223, -3.8099323],
        series={"height": [0.0, 1.5, 3.2], "battery": [100.0, 100.0, 99.0]},
        sample_hz=10.0,
    )
    out = decode_replay(blob)
    assert out["contract"] == REPLAY_CONTRACT
    assert out["point_count"] == 3
    assert out["t_ms"] == [0, 100, 200]
    # 1e-7 degrees is ~1,1 cm, which is DJI's own resolution.
    assert all(
        abs(a - b) < 1e-7
        for a, b in zip(out["lat"], [43.4623456, 43.4623556, 43.4623656], strict=True)
    )
    assert out["series"]["height"] == [0.0, 1.5, 3.2]
    assert out["series"]["battery"] == [100.0, 100.0, 99.0]


def test_a_value_that_does_not_fit_is_clamped_and_never_wrapped() -> None:
    """A sensor glitch must not cost the import, and it must never come back as
    a different number with the opposite sign, which is what `struct` does."""
    blob = encode_replay(
        t_ms=[0], lat=[0.0], lon=[0.0], series={"batteryVoltage": [90.0]}, sample_hz=1.0
    )
    assert decode_replay(blob)["series"]["batteryVoltage"] == [65.535]


def test_the_blob_is_the_size_it_was_costed_at() -> None:
    """The number in the module's header, and the whole reason the telemetry can
    live in the CNPG that already exists (issue #243).

    4.323 points is the owner's measured flight. The 1,6 MB of JSON is his
    measurement; what this asserts is OUR half — that the typed arrays plus gzip
    stay in the tens of kilobytes and not the hundreds.
    """
    count = 4_323
    frames = [
        frame(
            i,
            height=60 + 20 * math.sin(i / 90),
            lat=_LAT + 0.004 * math.sin(i / 140),
            lon=_LON + 0.004 * math.cos(i / 140),
        )
        for i in range(count)
    ]
    parse = parse_dji_log(frames_json(frames))
    as_json = len(json.dumps(decode_replay(parse.telemetry), separators=(",", ":")).encode())
    print(
        f"\nreplay.v1 · {count} points · {len(decode_replay(parse.telemetry)['series'])} series"
        f"\n  JSON      {as_json:>9,} B"
        f"\n  blob      {len(parse.telemetry):>9,} B"
        f"\n  ratio     {as_json / len(parse.telemetry):>9.1f}x"
    )
    assert parse.point_count == count
    assert len(parse.telemetry) < 200_000, (
        f"the replay blob came out at {len(parse.telemetry)} B for {count} points. The "
        "decision to keep dense telemetry in the CNPG rests on this number"
    )


# ---------------------------------------------------------------------------
# 3 · The events
# ---------------------------------------------------------------------------


def test_a_state_is_not_an_event_but_a_change_of_state_is() -> None:
    frames = [frame(i, mode="Hover") for i in range(10)] + [
        frame(i, mode="GoHome") for i in range(10, 20)
    ]
    parse = parse_dji_log(frames_json(frames))
    modes = [e for e in parse.events if e.kind == "flight_mode"]
    assert [e.code for e in modes] == ["Hover", "GoHome"]
    assert modes[1].t_ms == 1000


def test_an_unknown_enum_value_is_recorded_and_not_dropped() -> None:
    """Trap 1: `Unknown(9)` serialises as a bare `9` because the variant is
    `#[serde(untagged)]`, and an unknown mode is exactly the one worth writing
    down."""
    frames = [frame(i, mode="Hover") for i in range(5)] + [frame(i, mode=9) for i in range(5, 10)]
    parse = parse_dji_log(frames_json(frames))
    assert [e.code for e in parse.events if e.kind == "flight_mode"] == ["Hover", "9"]


def test_the_photo_the_video_and_the_link() -> None:
    frames = [
        frame(0),
        frame(1, photo=True),
        frame(2, video=True),
        frame(3, video=True),
        frame(4, video=True, uplink=0, downlink=0),
        frame(5, video=False, uplink=80, downlink=80),
    ]
    parse = parse_dji_log(frames_json(frames))
    kinds = [(e.kind, e.t_ms) for e in parse.events if e.kind != "flight_mode"]
    assert ("photo", 100) in kinds
    assert ("video_start", 200) in kinds
    assert ("link_loss", 400) in kinds
    assert ("link_restored", 500) in kinds
    assert ("video_stop", 500) in kinds


def test_a_serious_warning_is_told_apart_from_an_ordinary_one() -> None:
    """Trap 3. The parser pours `AppWarn` and `AppSeriousWarn` into one string,
    so the severity is read from the raw records and matched back by text."""
    frames = [frame(0), frame(1, warn="Aircraft is out of control.")]
    parse = parse_dji_log(
        frames_json(frames),
        raw_json(
            [{"type": "AppSeriousWarn", "content": {"message": "Aircraft is out of control."}}]
        ),
    )
    warnings = [e for e in parse.events if e.kind.startswith("app_")]
    assert [e.kind for e in warnings] == ["app_serious_warn"]
    assert warnings[0].severity == "serious"

    without_the_raw_half = parse_dji_log(frames_json(frames))
    assert [e.kind for e in without_the_raw_half.events if e.kind.startswith("app_")] == [
        "app_warn"
    ]


def test_every_event_speaks_the_declared_vocabulary() -> None:
    """The kinds and the severities are what migration 0105 `CHECK`s, so a value
    invented at a raise site fails here rather than at the INSERT."""
    frames = [
        frame(0),
        frame(1, photo=True, warn="Cuidado.", tip="Modo deportivo."),
        frame(2, video=True, mode="GoHome", goHomeStatus="Cruise", flightAction="SmartPowerGoHome"),
        frame(3, isOutOfLimit=True, isCompassError=True),
    ]
    parse = parse_dji_log(frames_json(frames))
    assert parse.events
    for event in parse.events:
        assert event.kind in EVENT_KINDS, event
        assert event.severity in SEVERITIES, event
        assert event.code and event.message


def test_the_event_list_is_capped_and_says_so() -> None:
    """A list silently cut is a list that lies about what happened."""
    frames = [frame(i, mode="Hover" if i % 2 else "Atti") for i in range(2 * MAX_EVENTS + 20)]
    parse = parse_dji_log(frames_json(frames))
    assert len(parse.events) == MAX_EVENTS
    assert parse.events_truncated > 0


# ---------------------------------------------------------------------------
# 4 · The pilot
# ---------------------------------------------------------------------------


def _pilot_records(count: int) -> list[dict]:
    """`OSD` records are what advance the frame index; the GPS ones ride between
    them, which is the only clock a raw record has."""
    out: list[dict] = []
    for index in range(count):
        out.append({"type": "OSD", "content": {}})
        if index % 10 == 0:
            out.append(
                {
                    "type": "RCGPS",
                    "content": {
                        "latitude": int(_LAT * 1e7),
                        "longitude": int(_LON * 1e7),
                        "validData": 1,
                    },
                }
            )
    return out


def test_the_pilot_series_is_its_own_blob() -> None:
    parse = parse_dji_log(frames_json(a_flight(30)), raw_json(_pilot_records(30)))
    assert parse.pilot is not None
    pilot = decode_replay(parse.pilot)
    assert pilot["point_count"] == 3
    assert abs(pilot["lat"][0] - _LAT) < 1e-6
    # The whole point of keeping it: VLOS measured rather than assumed.
    assert parse.summary.max_pilot_distance_m is not None
    assert 20 <= parse.summary.max_pilot_distance_m <= 60


def test_the_controller_beats_the_phone_and_the_scales_are_not_mixed() -> None:
    """Trap 5: `RCGPS` is `i32` at 1e-7 degrees and `AppGPS` is `f64` degrees.
    Reading one as the other puts the pilot in the Gulf of Guinea."""
    records = [
        # The phone speaks first, so it is what there is…
        {"type": "AppGPS", "content": {"latitude": _LAT, "longitude": _LON}},
        {"type": "OSD", "content": {}},
        # …until the controller gets a fix, which drops what the phone said.
        {
            "type": "RCGPS",
            "content": {"latitude": int(_LAT * 1e7), "longitude": int(_LON * 1e7), "validData": 1},
        },
        {"type": "OSD", "content": {}},
        # And the phone keeps talking afterwards. Letting it back in would draw
        # the pilot in two places at once, a kilometre apart here.
        {"type": "AppGPS", "content": {"latitude": _LAT + 0.01, "longitude": _LON + 0.01}},
    ] + [{"type": "OSD", "content": {}} for _ in range(7)]
    parse = parse_dji_log(frames_json(a_flight(10)), raw_json(records))
    pilot = decode_replay(parse.pilot)
    assert pilot["point_count"] == 1
    assert abs(pilot["lat"][0] - _LAT) < 1e-6


def test_what_is_never_assembled_cannot_be_written_by_mistake() -> None:
    """The pilot's «do not keep where I was standing», and it is a refusal to
    BUILD the series rather than a filter over it."""
    parse = parse_dji_log(frames_json(a_flight(30)), raw_json(_pilot_records(30)), keep_pilot=False)
    assert parse.pilot is None
    assert parse.summary.max_pilot_distance_m is None


# ---------------------------------------------------------------------------
# 5 · The refusals
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b"not json at all", "dji.unreadable_output"),
        (b'{"version": 14}', "dji.unreadable_output"),
        (b'{"version": 14, "frames": []}', "dji.not_enough_samples"),
        # Samples and not one position: the owner's 12:16 record of 2026-05-31,
        # an aborted flight that never locked GPS. It used to read cleanly and
        # break at confirmation on the CHECK that a flight has track points.
        (frames_json([frame(i, lat=0.0, lon=0.0) for i in range(5)]), "dji.no_track"),
    ],
)
def test_it_refuses_with_a_key(payload: bytes, code: str) -> None:
    with pytest.raises(InvalidDjiLog) as raised:
        parse_dji_log(payload)
    assert raised.value.code == code
    assert str(raised.value)


def test_an_impossible_height_is_refused() -> None:
    with pytest.raises(InvalidDjiLog) as raised:
        parse_dji_log(frames_json([frame(i, height=20_000.0) for i in range(3)]))
    assert raised.value.code == "dji.impossible_altitude"


def test_a_file_with_more_than_one_flight_in_it_is_refused() -> None:
    frames = a_flight(3)
    frames[-1]["osd"]["flyTime"] = 13 * 3600
    with pytest.raises(InvalidDjiLog) as raised:
        parse_dji_log(frames_json(frames))
    assert raised.value.code == "dji.more_than_one_flight"


def test_coordinates_out_of_range_are_refused() -> None:
    with pytest.raises(InvalidDjiLog) as raised:
        parse_dji_log(frames_json([frame(0), frame(1, lat=91.0, lon=0.0)]))
    assert raised.value.code == "dji.coordinates_out_of_range"


# ---------------------------------------------------------------------------
# 6 · The photos
# ---------------------------------------------------------------------------


def test_the_embedded_photos_come_out_with_their_position() -> None:
    parse = parse_dji_log(
        frames_json(a_flight(10)), None, [(1, b"\xff\xd8\xff\xe0jpeg"), (2, b"\xff\xd8second")]
    )
    assert len(parse.photos) == 2
    first, second = parse.photos
    assert first.lat == pytest.approx(_LAT)
    # The second slot has no position of its own, so it falls back to the
    # flight's own take-off point rather than to the first photo's.
    assert second.lat == pytest.approx(_LAT)
    # There is no per-photo timestamp in the format and none is invented.
    assert first.t_ms is None
