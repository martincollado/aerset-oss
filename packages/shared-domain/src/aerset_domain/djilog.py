# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a DJI `.txt` flight record says, once something has decrypted it (#242, #243).

This module is the twin of `flightlog.py` and deliberately not an extension of
it: that one READS a file (a CSV, with `csv` from the standard library), this one
reads the OUTPUT OF A PROGRAM. The frontier is the whole point.

## Who decrypts, and why it is not us

DJI's records have been AES-encrypted since version 13 of the format, and the
thirty-five real records this was written against —a Mini 3 Pro, 2022-10 to
2026-05— are **all of them version 14**, 33 KB to 4,1 MB, 1,8 MB median. There is
no format to read until something decrypts the file, so «a format is not an
implementation» —the argument that carried the two CSVs— does not carry this
half (ADR-026's amendment of 2026-09-08).

What decrypts is **`dji-log`**, the CLI of `dji-log-parser` (MIT, 0.5.7,
`lvauvillier/dji-log-parser`), pinned into the worker's image with its sha256.
`open-dronelog` is AGPL-3.0, stays out of the server, and its source stays
unread — and that refusal costs nothing now, because what it offered was the
decryption and the thing underneath it is MIT.

**The record does NOT travel to DJI.** What travels is the already-encrypted key
material the log carries in its own header; what comes back are the AES keys, and
the decryption happens on our machine. Measured by the owner over 34 real
imports on 2026-09-08 (issue #242): 34 x HTTP 200, code 0, 0,88 s mean, no 429.

## Why the parsing runs in the WORKER and never in a request

`open-dronelog` takes 6,4 s per flight and `dji-log` fetches a keychain from DJI
before it can read a byte (0,88 s of network on its own, and DJI's quota is
undocumented). That does not fit inside `POST /v1/flights/import`, so the API
writes a row in `flight_import_jobs` and this runs behind it.

## What comes out

1. **The SUMMARY** — the same numbers `flightlog.FlightLogSummary` already puts
   on the screen (`DjiFlightSummary` carries every one of its fields, by name and
   by meaning, so the form that is already pre-filled by a CSV is pre-filled by
   this without learning a second shape), plus what only the DJI record brings:
   the aircraft's name and serial, the battery's, the camera's, the controller's,
   the app version, the firmware, the photo count and the seconds of video.
2. **The TELEMETRY** as one `replay.v1` blob — typed arrays plus gzip. Measured
   below.
3. **The EVENTS**, one row each, queryable.
4. **The PILOT's series** (RCGPS/AppGPS) as a SEPARATE blob, so it can be deleted
   on its own.
5. **The embedded JPEGs**, as bytes with their `t_ms` and position.

**And four and five come out EMPTY on the hardware this was built against, which
is a measurement and not a bug.** Five of the owner's records, spanning 2022-10
to 2026-05, were walked record by record on 2026-09-08: **zero `RCGPS`, zero
`AppGPS` and `momentPicImageBufferLen = [0, 0, 0, 0]` in all five**. A Mini 3 Pro
flown from DJI Fly writes neither the controller's position nor the moment
pictures. Both halves are built, both are inert on this fleet, and saying so here
is what stops somebody concluding from an empty `pilot_blob` that the reader is
broken.

## The size of the blob, with the number in front

`replay.v1` is a header of JSON plus the series back to back, each one in the
narrowest type that does not lose the datum (`i32` for coordinates at 1e-7 deg,
`i16` for tenths of a metre and hundredths of a metre per second, `u8` for a
percentage), and the whole thing gzipped.

**Measured on 2026-09-08 over THREE of the owner's real records**, decrypted
against DJI with his credential (`test_the_owners_real_records`):

    4.323 points ....  39.921 B   (the flight the owner measured at 38 KB)
    6.950 points ....  66.881 B
    2.034 points ....  19.462 B

So ~9,6 bytes per point — and the first line lands on the owner's own figure by
a different route, which is what makes two measurements worth having. For
contrast, the same first record as the CLI hands it over: **10,1 MB** of frames
JSON and **7,3 MB** of raw records, neither of which is stored   ← what is stored

Ten thousand flights are ~0,4 GB against a production database that occupies
7,8 MB in 20 Gi (issue #243). The `bytea` is `STORAGE EXTERNAL` on purpose:
TOAST would try to compress an already-compressed blob, pay the CPU and gain
nothing.

## Altitude above sea level is STORED and NOT PUBLISHED as a figure

ADR-026's rule survives whole. `osd.altitude` (above sea level) rides in the
blob because the 3D map needs it to lay a ribbon over the terrain, and it is NOT
one of the summary's numbers: the summary's height is `osd.height`, above the
TAKE-OFF point, which is the one that means something in a logbook. A figure that
reads like an aeronautical altitude without being one is worse than not having it.

## And the original `.txt` is not stored

Same as the CSV (migration 0062). The worker downloads it, parses it and deletes
it, whatever happens.

## The traps, all of them measured against the format or its parser

1. **The value of an enum is a STRING or a NUMBER.** `dji-log-parser` serialises
   `FlightMode::Hover` as `"Hover"` and `GoHomeStatus::Unknown(9)` as `9`,
   because the catch-all variant is `#[serde(untagged)]`. Reading only strings
   loses every unknown mode — which is exactly the one worth recording — so
   `_label` accepts both and never raises.
2. **Before the GPS lock the coordinates are (0, 0)**, the same as in both CSVs.
   Taking them as good sends the track to Null Island and turns a 400 m flight
   into a 5.000 km one, so they are skipped — for the track, for the distance and
   for the polyline, and NOT for the series, where the sample exists and its
   position is simply unknown.
3. **`app.tip` and `app.warn` are CUMULATIVE within a frame and reset between
   frames**, and the library merges `AppWarn` and `AppSeriousWarn` into the same
   `warn` string. Severity therefore cannot be read off the frames alone; the
   raw records are what tell the two apart, and that is why `parse_dji_log` takes
   both outputs.
4. **A record with no `Custom` record has no clock.** The frame's `dateTime` then
   comes out as the epoch, and a flight dated 1970 in a logbook is worse than a
   flight with no date. Below `_EPOCH_FLOOR` the date is dropped and said out
   loud in `unread`, never invented from the file name.
5. **The pilot's position is NOT in the frames.** `records_to_frames` ignores
   `RCGPS` and `AppGPS`, so it only exists in the raw output — which is the
   reason the worker runs `dji-log` twice. `RCGPS` carries its coordinates as
   `i32` in 1e-7 degrees and `AppGPS` as `f64` degrees already; mixing the two
   scales puts the pilot in the Gulf of Guinea.
6. **`details.photoNum` and `details.videoTime` do NOT say what they are called**,
   and this one was caught by comparing them with the flight they describe. Over
   the owner's record of 2026-11-01: 1.349 s of flight and
   `details.videoTime = 7155` — five times the whole flight — while the frames
   carry 3.006 with `isVideo`, i.e. **300 s** in twelve separate takes. And
   `details.photoNum = 0` over a record whose frames pulse `isPhoto` **twenty-one**
   times. So both counts are derived from the FRAMES: the photos by counting
   pulses, the video by adding up the time between consecutive recording frames.
   Publishing `videoTime` as seconds would have put a figure in a logbook that no
   instrument measured — the same failure as reading altitude above sea level as
   height.
"""

from __future__ import annotations

import gzip
import json
import struct
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime

from aerset_domain.errors import Coded
from aerset_domain.geotrack import MAX_RENDER_POINTS, encode_polyline, haversine_m, simplify
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import refusal, thousands

#: The value of `flights.log_source` for a record read this way. `LITCHI` and
#: `AIRDATA` are the other two, and the `CHECK` of migration 0105 widens 0062's
#: to admit this third one.
DJI = "DJI"

#: The name shown on screen, beside `flightlog.SOURCE_NAME`'s two.
SOURCE_NAME = "DJI"

#: 20 MB, and the number is measured rather than copied. The owner's thirty-five
#: real records run **33 KB to 4,1 MB, median 1,8 MB** — they carry up to four
#: embedded JPEGs, which is most of the weight of a large one. Twenty megabytes
#: is five times the largest one measured and the same frontier the CSV import
#: already applies, so a person who uploads the wrong file gets one answer and
#: not two. It is a TECHNICAL frontier and not a quota: nothing is counted,
#: accumulated or reset on the 1st (`entitlements.py`).
MAX_BYTES = 20 * 1024 * 1024

#: Frames. DJI samples at 10 Hz, so this is ~5,5 hours of recording, which is no
#: longer a flight. Same number and same reason as `flightlog.MAX_ROWS`.
MAX_FRAMES = 200_000

#: Fewer than two frames is not a flight, it is a reading.
MIN_FRAMES = 2

#: A record spanning more than this holds more than one flight, and putting it
#: into the logbook as one falsifies the aircraft's maintenance hours.
MAX_DURATION_S = 12 * 3600

#: A height above take-off beyond this is a corrupt record, not a flight.
MAX_ALTITUDE_M = 12_000

#: How many vertices the simplifier is handed, before it is handed them. RDP is
#: recursive and its depth follows the SHAPE of the path, so a long list reaches
#: `RecursionError` rather than an ugly result. Same value, same reason and same
#: order of operations as `flightlog.MAX_POINTS_TO_SIMPLIFY`.
MAX_POINTS_TO_SIMPLIFY = 4_000

#: The format carries at most four «moment pictures» and the CLI writes at most
#: four files. The cap is written here as well so that a future format with forty
#: does not silently fill a bucket.
MAX_PHOTOS = 4

#: A single embedded JPEG beyond this is not a thumbnail of a moment, it is
#: something else. The four in the owner's records are tens of kilobytes.
MAX_PHOTO_BYTES = 4 * 1024 * 1024

#: Events. A flight of 4.323 points produced 60-odd in the owner's measurement;
#: a pathological record that toggled a flag on every frame would produce one row
#: per frame, and `flight_events` is the one table here with a row per fact. The
#: cap truncates and SAYS SO (`events_truncated`), because a list silently cut is
#: a list that lies about what happened.
MAX_EVENTS = 5_000

#: How long a PROPOSAL nobody confirmed is kept, in days.
#:
#: What the row holds while it waits is the whole telemetry of a flight that may
#: never become one — where somebody was, second by second — so the period is
#: chosen against the two extremes rather than picked round. Not one day: an
#: import is looked at when the pilot next opens the studio, and a proposal that
#: evaporates over a weekend is a feature that only works for whoever is at the
#: desk. Not ninety, which is what the job board keeps: there the row is a
#: person's own application and here it is a copy of the raw material, kept
#: purely so that confirming does not have to pay DJI twice.
#:
#: Fourteen days is two weekends. It is a CEILING and not an exact term — the
#: sweep runs once a day, so a proposal lives between fourteen and fifteen — and
#: it travels to the database as a PARAMETER, because baked into the function it
#: would stop being changeable here, which is the discipline `contacto.py` and
#: `job_board.py` already write down.
IMPORT_RETENTION_DAYS = 14

#: How many records one pass of the worker's job reads. Two keychain requests
#: each, so eight is sixteen against a rate limit of thirty a minute.
#:
#: **A pass now LOOPS while it keeps finding work** (2026-09-09, wave 56), so this
#: is no longer «how fast a queue drains» — it is how much one pass does before
#: it lets the loop breathe and re-reads the brake. A pilot who drops eleven files
#: gets all eleven read in one wake-up, in two passes.
MAX_IMPORTS_PER_RUN = 8

#: How many records are read AT THE SAME TIME inside one pass.
#:
#: **Two, and the number comes off the pod rather than off a preference.** The
#: worker's container is limited to `cpu: 1000m` — one core
#: (`infra/kustomize/base/worker/deployment.yaml`) — and what one record spends is
#: roughly half waiting and half burning that core: two keychain requests at
#: 0,88 s each (measured over 34 real imports, issue #242) against a decode plus a
#: `replay.v1` encode that are CPU-bound Python under one GIL, with `dji-log`
#: itself competing for the same core as a subprocess.
#:
#: So the second worker hides the whole network wait of the first and costs
#: nothing that was not already queued behind the GIL; a third would overlap
#: nothing but CPU with CPU, and it would put six keychain requests in flight in
#: the same instant against a quota DJI documents nowhere.
#:
#: **The CPU figure is measured and the contention is NOT, and that distinction is
#: written where the numbers are** — the header of
#: `apps/worker/src/aerset_worker/jobs/dji_import.py`. On 2026-09-09 the parse
#: plus the `replay.v1` encode over a 4.323-point record came out at **84 ms of
#: CPU**; the parallelism table taken on the same laptop is unusable, because that
#: machine has many cores and the stand-in CLI decrypts nothing, and it says so
#: rather than pretending to justify this number.
MAX_PARALLEL_IMPORTS = 2

#: The Postgres channel the API rings when it has written a job, and the worker
#: listens on. **One name, in the domain, because two would be silence**: an API
#: that notifies `flight_import` and a worker listening on `flight_imports` is a
#: doorbell nobody hears, with no error anywhere and a five-minute wait as the
#: only symptom — the exact shape of the ARC label gotcha this repository already
#: paid for. `NOTIFY` needs no `GRANT`, so this crosses no permission.
#:
#: The reasoning for choosing this over an HTTP endpoint on the worker is in the
#: header of `jobs/dji_import.py`, where the mechanism is.
NOTIFY_CHANNEL = "flight_import"

#: The channel the API rings after writing a row in `history_export_jobs`, and the
#: worker listens on. **It lives beside its twin and not in the export's own
#: module** for the reason written above: one name, in the domain, because two
#: would be silence. `QUEUE_SWEEP_S` is already shared by both queues from here,
#: so this is the second half of the same vocabulary rather than a new home for
#: it.
#:
#: **A SECOND channel and not the same one**, which is a decision and not
#: symmetry: `NOTIFY` has no filter, so one channel for two queues would wake the
#: import listener on every archive somebody asks for and the export listener on
#: every record somebody uploads — a pass over a queue that is empty by
#: construction, and one that is `MAX_IMPORTS_PER_RUN` claims long the day it is
#: not. Two names cost one constant.
HISTORY_EXPORT_CHANNEL = "history_export"

#: How often the queue is swept ANYWAY, in seconds, doorbell or no doorbell.
#:
#: It was 300 until 2026-09-09 and it was the only thing that started an import:
#: a pilot waited up to five minutes for their reading to BEGIN. With the doorbell
#: the sweep stops being the mechanism and becomes the safety net — for a
#: `NOTIFY` sent while the worker was restarting, for a listener whose connection
#: dropped, and for a row written by anything that is not the API. Sixty seconds
#: is what a net is worth: short enough that the worst case is a minute instead of
#: five, long enough that an empty queue is one cheap `UPDATE … LIMIT 1` a minute.
QUEUE_SWEEP_S = 60

#: Anything before this is not a date, it is a clock that was never set. The DJI
#: record's time comes from its `Custom` records; with none, the library yields
#: the epoch, and «1970-01-01» in a logbook reads as a fact.
_EPOCH_FLOOR = datetime(2010, 1, 1, tzinfo=UTC)


class InvalidDjiLog(Coded):
    """The DJI record is no good, or DJI is not answering.

    Its sentence is read by whoever pressed «importar», so it is Spanish and it
    says what to do. **The family is `dji` and not `flight_log`** on purpose: the
    two refuse different things. `flight_log` refuses A FILE somebody uploaded —
    the wrong CSV, an ambiguous date, a waypoint mission; `dji` refuses a
    DEPENDENCY — a keychain DJI did not hand over, a format version that
    arrived after this code. Sharing a prefix would put «tu fichero no vale»
    and «DJI no contesta» under one word, and the second is not the pilot's
    fault.
    """


# ---------------------------------------------------------------------------
# The `replay.v1` container
# ---------------------------------------------------------------------------
#
# One blob, one flight, read whole. That is the access pattern issue #243
# measured and it is why there is no time-series database here: «write once, read
# the whole flight», 38 KB a time.

#: The contract's name. It travels inside the blob and in the API's payload, so a
#: reader can refuse a blob it does not understand instead of decoding rubbish.
REPLAY_CONTRACT = "replay.v1"

#: Four bytes so a blob can be recognised before it is decompressed.
_MAGIC = b"LLR1"


@dataclass(frozen=True)
class Series:
    """One column of the replay: what it is called, how it is stored, and by how
    much it was multiplied to fit.

    `scale` is the factor applied BEFORE rounding to the integer type, so the
    decoder divides by the same number and nobody has to remember which series
    is in tenths. A `scale` of 1 with a float type means the value travels as it
    came.
    """

    name: str
    dtype: str
    scale: float = 1.0


#: The narrowest type that does not lose the datum, one line each, and every one
#: of them justified where it is not obvious:
#:
#: - **coordinates in `i32` at 1e-7 degrees**, which is DJI's own resolution and
#:   ~1,1 cm. `f32` was measured and rejected: at latitude 43 it resolves ~4e-6
#:   degrees, i.e. about 40 cm, which is visible as a staircase on a 3D map.
#: - **heights in `i16` decimetres** (±3.276 m, and `MAX_ALTITUDE_M` refuses
#:   anything near it) — except `altitude`, above SEA level, which in Spain alone
#:   reaches 3.478 m at Mulhacén plus the flight's own height, so it is metres.
#: - **speeds in `i16` centimetres per second** (±327 m/s).
#: - **angles in `i16` tenths of a degree** (±3.276°, and an angle is ±180).
#: - **percentages and satellite counts in `u8`**, which is what they are.
#: - **stick positions raw in `u16`**: they are a controller's counts (364-1684
#:   on this hardware) and converting them to a percentage here would be this
#:   module deciding what a stick means.
_SERIES: tuple[Series, ...] = (
    Series("height", "i16", 10),
    Series("vpsHeight", "i16", 10),
    Series("altitude", "i16", 1),
    Series("speed", "i16", 100),
    Series("velocityX", "i16", 100),
    Series("velocityY", "i16", 100),
    Series("velocityZ", "i16", 100),
    Series("battery", "u8", 1),
    Series("batteryVoltage", "u16", 1000),
    Series("batteryTemp", "i16", 10),
    Series("batteryCurrent", "i16", 100),
    Series("batteryFullCapacity", "i32", 1),
    Series("batteryRemainedCapacity", "i32", 1),
    Series("satellites", "u8", 1),
    Series("rcSignal", "u8", 1),
    Series("rcUplink", "u8", 1),
    Series("rcDownlink", "u8", 1),
    Series("pitch", "i16", 10),
    Series("roll", "i16", 10),
    Series("yaw", "i16", 10),
    Series("gimbalPitch", "i16", 10),
    Series("gimbalRoll", "i16", 10),
    Series("gimbalYaw", "i16", 10),
    Series("rcAileron", "u16", 1),
    Series("rcElevator", "u16", 1),
    Series("rcThrottle", "u16", 1),
    Series("rcRudder", "u16", 1),
    Series("isPhoto", "u8", 1),
    Series("isVideo", "u8", 1),
)

#: How many cell voltages are carried, at most. Six is the largest pack
#: `dji-log-parser` knows about; the record says how many the aircraft has and
#: only those are written, so a two-cell Mini does not pay for four zeros.
MAX_CELLS = 6

_FORMATS: dict[str, str] = {
    "i8": "b",
    "u8": "B",
    "i16": "h",
    "u16": "H",
    "i32": "i",
    "u32": "I",
    "f32": "f",
}

_RANGES: dict[str, tuple[float, float]] = {
    "i8": (-128, 127),
    "u8": (0, 255),
    "i16": (-32768, 32767),
    "u16": (0, 65535),
    "i32": (-2147483648, 2147483647),
    "u32": (0, 4294967295),
}


def _pack(values: list[float], dtype: str, scale: float) -> bytes:
    """One column, in its own type.

    **It clamps instead of raising**, and that is a decision rather than
    laziness: the caller is a flight the pilot is waiting for, and a battery that
    reports 70 volts for one sample —which is a sensor glitch, not a flight— must
    not cost the whole import. What it may never do is wrap around silently,
    which is what `struct` does with an out-of-range integer.
    """
    fmt = _FORMATS[dtype]
    if dtype == "f32":
        return struct.pack(f"<{len(values)}f", *values)
    low, high = _RANGES[dtype]
    out = [min(high, max(low, round(v * scale))) for v in values]
    return struct.pack(f"<{len(out)}{fmt}", *out)


def _unpack(data: bytes, dtype: str, scale: float, count: int) -> list[float]:
    fmt = _FORMATS[dtype]
    values = struct.unpack_from(f"<{count}{fmt}", data)
    if dtype == "f32" and scale == 1.0:
        return list(values)
    return [v / scale for v in values]


def encode_replay(
    *,
    t_ms: list[int],
    lat: list[float],
    lon: list[float],
    series: dict[str, list[float]],
    sample_hz: float,
) -> bytes:
    """The blob that goes into `flight_telemetry.blob`.

    `LLR1` + a `u32` with the length of the header + the header in JSON + every
    column back to back, and gzip over the lot. The header names the columns and
    their types, so a blob written today is readable by a decoder that gained a
    column tomorrow — which is what the version in `contract` is for, and why
    the columns are NAMED in the blob instead of being positional.
    """
    columns: list[dict[str, object]] = [
        {"name": "t_ms", "dtype": "i32", "scale": 1},
        {"name": "lat", "dtype": "i32", "scale": 1e7},
        {"name": "lon", "dtype": "i32", "scale": 1e7},
    ]
    body = [
        _pack([float(v) for v in t_ms], "i32", 1),
        _pack(lat, "i32", 1e7),
        _pack(lon, "i32", 1e7),
    ]
    for spec in _series_for(series):
        columns.append({"name": spec.name, "dtype": spec.dtype, "scale": spec.scale})
        body.append(_pack(series[spec.name], spec.dtype, spec.scale))

    header = json.dumps(
        {
            "contract": REPLAY_CONTRACT,
            "point_count": len(t_ms),
            "sample_hz": round(sample_hz, 3),
            "columns": columns,
        },
        separators=(",", ":"),
    ).encode()
    raw = _MAGIC + struct.pack("<I", len(header)) + header + b"".join(body)
    # Level 6 and not 9: measured over the 4.323-point replay, 9 buys 1,4% of
    # size for 3,5 times the CPU, and this runs once per import on a worker that
    # also has other jobs to get to.
    return gzip.compress(raw, compresslevel=6)


def _series_for(series: dict[str, list[float]]) -> list[Series]:
    """The declared columns that are actually present, plus the cell voltages.

    The cells are not in `_SERIES` because how many there are depends on the
    aircraft: a Mini 3 Pro has two and a Matrice has six, and writing six for
    everybody would store four columns of zeros per flight.
    """
    present = [s for s in _SERIES if s.name in series]
    for index in range(1, MAX_CELLS + 1):
        name = f"cellVoltage{index}"
        if name in series:
            present.append(Series(name, "u16", 1000))
    return present


def decode_replay(blob: bytes) -> dict[str, object]:
    """Back to lists, in the shape `GET /v1/flights/{id}/telemetry` publishes.

    It is here and not in the API because the encoder is here: two halves of one
    format written in two places part company, and this repository has paid for
    that twice (the token's idle window, the thumbnail cap).
    """
    raw = gzip.decompress(blob)
    if raw[:4] != _MAGIC:
        raise ValueError("not a replay blob")
    (header_len,) = struct.unpack_from("<I", raw, 4)
    header = json.loads(raw[8 : 8 + header_len])
    if header.get("contract") != REPLAY_CONTRACT:
        raise ValueError(f"unknown replay contract: {header.get('contract')!r}")

    count = int(header["point_count"])
    offset = 8 + header_len
    out: dict[str, object] = {
        "contract": REPLAY_CONTRACT,
        "point_count": count,
        "sample_hz": header["sample_hz"],
    }
    series: dict[str, list[float]] = {}
    for column in header["columns"]:
        dtype = column["dtype"]
        width = struct.calcsize(_FORMATS[dtype]) * count
        values = _unpack(raw[offset : offset + width], dtype, float(column["scale"]), count)
        offset += width
        name = column["name"]
        if name == "t_ms":
            out["t_ms"] = [int(v) for v in values]
        elif name in ("lat", "lon"):
            out[name] = values
        else:
            series[name] = values
    out["series"] = series
    return out


# ---------------------------------------------------------------------------
# What comes out
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DjiEvent:
    """Something that HAPPENED, at a millisecond, with a severity.

    `code` is a stable identifier and `message` is what to show. They are two
    fields and not one because a mode change's code is the mode's own name —
    `Hover`, `GoHome`— and its message is a sentence; keying on the sentence
    would be the mistake `errors.Coded` was written to stop.
    """

    t_ms: int
    kind: str
    severity: str
    code: str
    message: str


@dataclass(frozen=True)
class DjiPhoto:
    """A JPEG the record carries inside it, with when and where it was taken."""

    index: int
    t_ms: int | None
    lat: float | None
    lon: float | None
    data: bytes


@dataclass(frozen=True)
class DjiFlightSummary:
    """The flight as the record tells it. A PROPOSAL, not a row.

    Every field of `flightlog.FlightLogSummary` is here with the same name and
    the same meaning, so the screen that is already pre-filled by a CSV is
    pre-filled by this one without a second shape to learn. What is added below
    the line is what only the DJI record brings.
    """

    source: str
    started_at: datetime | None
    ended_at: datetime | None
    #: Always `True` when there is a date: the record's clock is UTC (its `Custom`
    #: records carry a Unix timestamp). Same meaning as in the CSV — «the screen
    #: says so and asks for the times to be checked» — and here it is not a
    #: fallback, it is the format.
    times_are_utc: bool
    duration_min: int | None
    duration_s: int | None
    #: Above the TAKE-OFF point. The one above sea level is in the blob and is
    #: not published as a figure; see the module's header.
    max_altitude_m: int | None
    max_distance_m: int | None
    travelled_m: int | None
    max_speed_kmh: int | None
    sample_count: int
    track_points: int
    polyline: str | None

    # --- what only the DJI record brings ---------------------------------
    aircraft_name: str | None = None
    aircraft_sn: str | None = None
    battery_sn: str | None = None
    camera_sn: str | None = None
    rc_sn: str | None = None
    app_version: str | None = None
    firmware: str | None = None
    photo_count: int = 0
    video_seconds: int = 0
    #: The greatest measured distance between the aircraft and the CONTROLLER,
    #: which is VLOS measured rather than assumed. `None` when the record brought
    #: no pilot position — a controller with no fix, or an import in which the
    #: pilot did not consent to it being read.
    max_pilot_distance_m: int | None = None

    # --- what the PACK said about itself (migration 0108, issue #245) ---------
    #
    # Five figures and not one «health»: what is stored is what was measured, and
    # the percentage is derived from two of them at read time (`BatteryHealth.
    # health_pct`). A stored percentage would be a number whose denominator can go
    # missing without the number changing.
    #
    # The names are the COLUMN names of 0108 and the proposal's, exactly like the
    # nine of 0105: `_DJI_FLIGHT_COLUMNS` in `routes/logbook.py` names them once
    # and `asdict(summary)` is what fills the proposal, so a rename that reached
    # one side and not the other stops the flight being written instead of writing
    # half of it.
    #
    # `battery_cycles` and `battery_designed_capacity_mah` are the two that come
    # from the RAW half, so they are `None` when the second `dji-log` run failed —
    # which is not fatal by design — and when the record carries no
    # `SmartBatteryStatic`, measured in 1 of the owner's 35.
    battery_cycles: int | None = None
    battery_full_capacity_mah: int | None = None
    battery_designed_capacity_mah: int | None = None
    #: The worst spread between live cells over the WHOLE flight, in volts. The
    #: threshold it is read against is `CELL_DEVIATION_ALERT_V`, whose number comes
    #: off these same records.
    battery_max_cell_deviation_v: float | None = None
    battery_max_temperature_c: float | None = None

    unread: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class DjiParse:
    """Everything one record produced, ready to be held under the import job.

    It is ONE object because it is one unit of work: the summary the pilot
    confirms, the telemetry that goes with the flight, and the photos that go to
    the bucket are written or discarded together.
    """

    summary: DjiFlightSummary
    #: `replay.v1`, gzipped. `flight_telemetry.blob`.
    telemetry: bytes
    #: The pilot's own series, same container, SEPARATE column so it can be
    #: deleted on its own (`flight_telemetry.pilot_blob`).
    pilot: bytes | None
    events: tuple[DjiEvent, ...]
    photos: tuple[DjiPhoto, ...]
    point_count: int
    sample_hz: float
    events_truncated: int = 0


# ---------------------------------------------------------------------------
# Reading the parser's output
# ---------------------------------------------------------------------------


def _label(value: object) -> str | None:
    """The name of an enum value, whatever shape it arrived in.

    `"Hover"` for a known variant, `"9"` for `Unknown(9)` — which serialises as a
    bare number because the catch-all is `#[serde(untagged)]`. See trap 1: an
    unknown mode is exactly the one worth writing down, so it is never dropped.
    """
    if value is None:
        return None
    if isinstance(value, str):
        return value or None
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, dict):
        # `Unknown { … }` and any future struct variant: the key is the name.
        return next(iter(value), None)
    return None


def _number(value: object) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, int | float):
        return float(value)
    return 0.0


def _flag(value: object) -> bool:
    return bool(value) if isinstance(value, bool | int | float) else False


def _text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _moment(frame: dict) -> datetime | None:
    """The frame's clock, or `None` when the record never carried one (trap 4)."""
    raw = frame.get("custom", {}).get("dateTime")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment if moment >= _EPOCH_FLOOR else None


def _for_drawing(points: list[tuple[float, float]]) -> str | None:
    """The track ready to paint: decimated, then simplified, then encoded.

    The order is the one `flightlog._for_drawing` writes down and it is not
    stylistic: simplifying first reaches RDP's recursion limit on a log with tens
    of thousands of samples, which is an exception and not an ugly drawing.
    """
    if len(points) < 2:
        return None
    if len(points) > MAX_POINTS_TO_SIMPLIFY:
        step = len(points) // MAX_POINTS_TO_SIMPLIFY + 1
        points = [*points[::step], points[-1]]
    return encode_polyline(simplify(points, MAX_RENDER_POINTS))


# ---------------------------------------------------------------------------
# The events
# ---------------------------------------------------------------------------

#: Every kind of event this module writes. It is the vocabulary migration 0105
#: `CHECK`s, and `packages/shared-domain/tests/test_djilog.py` crosses the two so
#: a kind added here without a migration fails here rather than in production.
EVENT_KINDS: tuple[str, ...] = (
    "flight_mode",
    "flight_action",
    "app_tip",
    "app_warn",
    "app_serious_warn",
    "photo",
    "video_start",
    "video_stop",
    "rth",
    "link_loss",
    "link_restored",
    "limit_reached",
    "imu",
    "compass",
)

#: Three levels and no more. `info` is «this happened», `warning` is «the pilot
#: was told», `serious` is «DJI itself called it serious». A fourth level would
#: be this module inventing a judgement about somebody else's flight.
SEVERITIES: tuple[str, ...] = ("info", "warning", "serious")

#: The status the aircraft is in when it is NOT going home. Anything else is an
#: event, including the `Unknown(n)` ones.
#:
#: **And on the fleet this was built against it is the ONLY value there is**, which
#: is a measurement and the reason the tag of §4 below is not keyed off this
#: column: `goHomeStatus` came out `Standby` in **158.802 of 158.802 frames** over
#: the owner's thirty-five records (2026-09-09). So the `rth` event kind exists,
#: is correct, and never fires here — and a tag that waited for it would simply
#: never appear, with no error anywhere. What the aircraft does write is
#: `flightAction`; see `RTH_BATTERY_ACTION`.
_RTH_IDLE = {"Standby", "None", "0"}


# ---------------------------------------------------------------------------
# 3 · The battery's health, and the fixed point that would have lied by 256
# ---------------------------------------------------------------------------
#
# ## What the record ACTUALLY carries, measured before anything was written
#
# The thirty-five real records were decrypted against DJI on **2026-09-09** and
# walked record by record for this (wave 58a). Three `SmartBatteryGroup` variants
# come out of the RAW half, and they carry different things:
#
# | variant | per record | what only it has |
# |---|---|---|
# | `SmartBatteryStatic` | **1** | `designed_capacity`, `loop_times`, `full_voltage`, `battery_life`, `battery_type`, an integer `serial_number` |
# | `SmartBatteryDynamic` | ~850 | `full_capacity`, `remained_capacity`, `temperature`, `capacity_percent`, `cell_count` |
# | `SmartBatterySingleVoltage` | ~835 | `cell_voltages` |
#
# The frames carry the second and third already —`djilog` has stored them as
# series since 0105 (`batteryFullCapacity`, `batteryTemp`, `cellVoltageN`)— so
# what this section adds from the RAW half is only the first row: the designed
# capacity and the cycle count, which exist nowhere else.
#
# ## THE TRAP, and it is the whole reason this section is documented at all
#
# `designed_capacity`, `full_voltage` and `loop_times` are **fixed point x256**,
# while `SmartBatteryDynamic.full_capacity` in the same record is plain mAh.
# Measured over the thirty-five:
#
#     designed_capacity  627.200 → 2.450 mAh   (a 2S Mini 3 Pro pack)
#     designed_capacity  985.600 → 3.850 mAh   (the Plus pack)
#     full_voltage     1.889.280 → 7.380 mV
#     loop_times   0 · 256 · 512 · 768 · 1.024 · 1.536 · 2.048  →  0 · 1 · 2 · 3 · 4 · 6 · 8
#
# Every one of the eight distinct `loop_times` values is an exact multiple of 256
# and, for the battery that appears in fifteen of the records, the sequence RISES
# with the calendar (0 in 2022-10, 8 in 2026-05). A bitfield does not do that.
# Publishing the raw number would have put «2.048 ciclos» and «627.200 mAh» on a
# maintenance screen — figures 256 times what any instrument measured, and the
# same family of failure as reading `details.videoTime` as seconds.
#
# ## What this fleet does NOT carry, said out loud
#
# - **`battery_life` is 0 in 34 of 34 records that have a static record.** So the
#   pack's own «life %» is not published: `health_pct` is computed from the two
#   capacities instead, which ARE measured.
# - **`SmartBatteryStatic.serial_number` is an INTEGER** (62.293, 40.533, …) and is
#   NOT the serial anybody can read off the pack. The alphanumeric one lives in
#   `recover.batterySn` (`52XPK82CA20LCJ`), which is what `battery_sn` already
#   carries and therefore what the inventory is matched against.
# - **One of the thirty-five has no `SmartBatteryStatic` at all**, so cycles and
#   designed capacity come out `None` for it. That is why both columns of
#   migration 0108 are nullable and why `health_pct` is not stored: a percentage
#   with a missing denominator is a null that looks like a zero.

#: The divisor of the three fixed-point fields of `SmartBatteryStatic`. Measured,
#: not guessed — see the table above.
BATTERY_FIXED_POINT = 256

#: Below this a cell is not reporting. The pack writes zeros before it has
#: spoken and on the frames after it stops, and a spread computed against a zero
#: is 4 V of «deviation» that never happened — which would fire every alarm on
#: every flight. Measured: the live cells of the thirty-five records sit between
#: 3,2 V and 4,4 V.
_CELL_ALIVE_V = 2.0

#: Cell spread, in volts, above which a pack is warned about (`battery.*`, the
#: sweep of `battery_health_sweep.py`). **0,090 V, and the number comes off the
#: thirty-five records rather than off folklore.**
#:
#: Per-flight maximum spread between live cells, 35 flights, 5 different packs,
#: 2022-10 to 2026-05, all of them in normal service:
#:
#:     min 0,012   p25 0,031   p50 0,039   p75 0,048   p90 0,053   p95 0,057   max 0,070
#:
#: So the whole healthy population lives under 0,070 V. The threshold is that
#: worst healthy flight plus one interquartile range of the same population
#: (0,048 - 0,031 = 0,017), i.e. 0,087 → **0,090**: it fires on 0 of 35, and a
#: pack that reaches it is outside everything two packs and three and a half years
#: produced. The margin is 1,29x the worst measured and 1,58x p95.
#:
#: **The 0,1 V that gets quoted for a lithium pack was deliberately not used**: it
#: is 43 % above the fleet's worst flight, i.e. a threshold whose only property is
#: that it never fires, and the brief for this wave named it as the thing not to
#: invent. What it would have cost is written where it can be re-measured: the
#: figures above come from `apps/worker/tests/test_battery_health.py::
#: test_the_thresholds_are_the_ones_the_records_measured`.
#:
#: It is a spread and not a per-cell voltage on purpose: a 2S pack and a 6S pack
#: disagree about every absolute figure and agree about this one.
CELL_DEVIATION_ALERT_V = 0.090

#: Health, in per cent of the designed capacity, below which a pack is warned
#: about. **80, and the arithmetic is the fleet's own.**
#:
#: Measured health (`full_capacity` / `designed_capacity`) over the same 35
#: records: **84,4 % to 99,8 %**. The two oldest 2.450 mAh packs are at 84,4 % and
#: 84,6 % after 43,5 months and are still flying, so a floor at 85 % would fire on
#: kit in normal service on the day it shipped. The measured fade for the pack
#: with fifteen records is 15,2 points over 43,5 months = **0,35 points a month**,
#: so 80 % is about **thirteen months** ahead of where that pack is now: the
#: warning arrives with a season of flying left in it rather than afterwards.
#:
#: And 80 % has a meaning a round number does not: it is the point at which
#: `equipment.autonomy_min` —the endurance the flight planning is done against— is
#: a fifth wrong.
HEALTH_ALERT_PCT = 80.0


@dataclass(frozen=True)
class BatteryHealth:
    """What one record says about the pack that flew it.

    Every field is `None`-able and for different reasons, which is the point of
    the type: the capacities and the temperature come from the FRAMES and are
    therefore always there when the pack spoke, while the cycles and the designed
    capacity come from the RAW half — so they are missing both when the second
    `dji-log` run failed (which is not fatal, by design) and when the record
    simply carries no `SmartBatteryStatic`, measured in 1 of 35.
    """

    cycles: int | None = None
    full_capacity_mah: int | None = None
    designed_capacity_mah: int | None = None
    max_cell_deviation_v: float | None = None
    max_temperature_c: float | None = None

    @property
    def health_pct(self) -> float | None:
        """Plena / diseñada, as a percentage — or `None`, never 0.

        It is DERIVED and not stored (migration 0108 keeps the two capacities and
        not this): a percentage whose denominator went missing is a null that
        reads as a zero, and «0 % de salud» is the one figure on this screen that
        would send somebody to buy a battery that is fine.
        """
        if not self.full_capacity_mah or not self.designed_capacity_mah:
            return None
        return round(self.full_capacity_mah / self.designed_capacity_mah * 100, 1)


def _battery_health(
    records: list[dict], columns: dict[str, list[float]], cells: int
) -> BatteryHealth:
    """The pack's health for THIS flight, from both halves of the CLI's output.

    The maxima are taken over the flight and not at one instant, and that is what
    makes them comparable between flights: the worst spread of a flight is a
    property of the pack, while the spread at second 40 is a property of when
    somebody looked.
    """
    static = next(
        (
            r.get("content") or {}
            for r in records
            if r.get("type") == "SmartBatteryGroup"
            and (r.get("content") or {}).get("type") == "SmartBatteryStatic"
        ),
        {},
    )
    cycles: int | None = None
    designed: int | None = None
    if static:
        # `// BATTERY_FIXED_POINT` and never a float divide: these are counts, and
        # «2,004 ciclos» is a number nothing measured. See the trap above.
        raw_loops = _number(static.get("loop_times"))
        raw_designed = _number(static.get("designed_capacity"))
        cycles = int(raw_loops) // BATTERY_FIXED_POINT
        designed = int(raw_designed) // BATTERY_FIXED_POINT or None

    # The frames' own columns, which is where these two already live since 0105.
    # `max` over the non-zero samples: the pack reports zero before it speaks.
    full = [v for v in columns.get("batteryFullCapacity", []) if v > 0]
    temps = [v for v in columns.get("batteryTemp", []) if v != 0]

    deviation: float | None = None
    if cells >= 2:
        series = [columns.get(f"cellVoltage{i}", []) for i in range(1, cells + 1)]
        for sample in zip(*series, strict=True):
            live = [v for v in sample if v > _CELL_ALIVE_V]
            if len(live) < 2:
                continue
            spread = max(live) - min(live)
            deviation = spread if deviation is None else max(deviation, spread)

    return BatteryHealth(
        cycles=cycles,
        # The mode would be defensible and the MAXIMUM is what is taken: the pack
        # reports its full capacity every frame and the reading drifts by a couple
        # of mAh, so the largest is the one that does not understate the pack.
        full_capacity_mah=round(max(full)) if full else None,
        designed_capacity_mah=designed,
        max_cell_deviation_v=round(deviation, 3) if deviation is not None else None,
        max_temperature_c=round(max(temps), 1) if temps else None,
    )


def battery_health_from_a_stored_replay(decoded: dict[str, object]) -> BatteryHealth:
    """What a STORED `replay.v1` blob can still say about the pack, and no more.

    For flights confirmed before migration 0108 existed, the five columns of
    `flights` are `NULL` and there is nothing left to read them off: the `.txt` was
    deleted at import, and `app_confirm_flight_import` sets `proposal = NULL` in the
    same statement that confirms. What survives is the blob — so this is the ONLY
    way back to those figures, and it is what the one-off
    `aerset_worker.backfill_battery_measurements` calls.

    **It recovers three of the five and says so by returning `None` for the other
    two.** `full_capacity_mah`, `max_cell_deviation_v` and `max_temperature_c` come
    from the FRAMES, which the blob keeps (`batteryFullCapacity`, `batteryTemp`,
    `cellVoltageN`, series since 0105). `cycles` and `designed_capacity_mah` come
    from the raw `SmartBatteryStatic`, which is stored nowhere at all — and with
    the designed capacity goes `health_pct`, the headline figure of the screen.
    That is not a limitation of this function; it is what a re-read cannot undo,
    and it is written here so nobody concludes from an empty percentage that the
    backfill failed.

    `records=[]` and not a re-parse: the arithmetic is `_battery_health`'s, called
    with the half that exists, so a blob and a fresh import cannot disagree about
    what the worst spread of a flight is. The cell count is read off the series
    themselves — the blob only carries `cellVoltageN` for cells that spoke.
    """
    series = decoded.get("series")
    columns: dict[str, list[float]] = series if isinstance(series, dict) else {}
    cells = sum(1 for name in columns if name.startswith("cellVoltage"))
    return _battery_health([], columns, cells)


# ---------------------------------------------------------------------------
# 4 · The tags a confirmed import writes by itself
# ---------------------------------------------------------------------------
#
# The KEYS are English identifiers and their words are in the catalogue
# (`messages/es.py`, `battery.*` / `flight_tag.*`): a tag is filtered by
# `GET /v1/flights?tag=`, so it is an identifier that travels in a URL, and a
# label somebody's language changed would change what a saved filter matches.

#: “This flight was fast”. **14 m/s = 50,4 km/h, and it is a MEASURED figure with
#: a stated limit.**
#:
#: Per-flight maximum horizontal speed over the thirty-five records: p50 10,1 m/s,
#: p75 14,4 m/s, max **16,62 m/s** — and the last is the airframe at its stops (a
#: Mini 3 Pro in Sport). So 14 m/s is 84 % of the fastest speed this airframe
#: demonstrated, and it is also p75 of what was actually flown: it tags **9 of the
#: 35**, which is «the quarter that was flown fast» rather than a word on
#: everything (a 10 m/s threshold would tag 18 of 35, i.e. half the book).
#:
#: **What it is NOT is per-model, and that is a gap and not a design.** The right
#: threshold is a fraction of the aircraft's own top speed, and the catalogue does
#: not carry one: `equipment.max_wind_ms` is WIND RESISTANCE and says so in its own
#: comment. So on a Matrice this tag will be silent, and the honest fix is a
#: `max_speed_ms` column in the catalogue, not a bigger number here.
HIGH_SPEED_MS = 14.0

#: The same frontier in the unit the summary keeps. Written out rather than
#: computed at the comparison so there is one number to change and one to read.
HIGH_SPEED_KMH = round(HIGH_SPEED_MS * 3.6)

#: The `flightAction` label that means «the aircraft went home because of the
#: BATTERY», and it is measured rather than assumed. The full vocabulary the
#: thirty-five records wrote, with its frame counts:
#:
#:     None 151.987 · PGoHomeFinish 3.017 · AppAutoGoHome 1.896 · AppAutoLanding 774
#:     SmartPowerGoHome 684 · VertLowLimitLanding 382 · OutOfControlGoHome 62
#:
#: `SmartPowerGoHome` appears in **4 of the 35 flights**, which is what makes this
#: tag worth having: it is rare, it is the aircraft deciding, and it is invisible
#: in a logbook otherwise. `AppAutoGoHome` is the PILOT pressing the button and is
#: deliberately not this tag; `OutOfControlGoHome` (1 of 35) is the link and not
#: the battery, and it is a tag this wave did not add rather than one folded in
#: here, because two causes under one word is a tag that cannot be acted on.
RTH_BATTERY_ACTION = "SmartPowerGoHome"

#: The keys, written once. `kind = 'auto'` in `flight_tags` for these two; a
#: person's own tags are `manual` and may not take these names — see
#: `routes/logbook.py::set_flight_tags`.
TAG_HIGH_SPEED = "high_speed"
TAG_RTH_BATTERY = "rth_battery"

#: Every tag this module writes by itself. The vocabulary is CLOSED on purpose:
#: it is what `test_flight_tags.py` crosses against the catalogue, so a key added
#: here with no words fails loudly instead of painting an identifier on a screen.
AUTOMATIC_TAGS: tuple[str, ...] = (TAG_HIGH_SPEED, TAG_RTH_BATTERY)

#: Shape a manual tag has to have. Lower case, no spaces, so that a tag is a URL
#: parameter and not a quoting problem; 40 characters because the column is
#: `varchar(40)` and a longer one travels all the way to PostgreSQL and comes back
#: as a 500 (the trap of `test_portfolio_limits.py`).
TAG_PATTERN = r"^[a-z0-9][a-z0-9_.-]{0,39}$"

#: How many tags one flight may carry. A flight with two hundred labels has none.
MAX_TAGS_PER_FLIGHT = 20


def automatic_tags(*, max_speed_kmh: int | None, action_codes: Collection[str]) -> tuple[str, ...]:
    """The tags a confirmed import writes, from what the record measured.

    **It takes the two FACTS and not a `DjiFlightSummary`**, and that is a decision
    about who can call it: by the time a confirm runs, the summary is a `jsonb`
    column and the events are rows of another one, so a signature that wanted the
    dataclasses would have forced the route to rebuild both out of JSON in order to
    ask a question about two fields. Two arguments make the rule callable from the
    route, from the worker and from a test with three lines in it — which is the
    whole point of it being pure.

    Pure and in the domain, for the reason `flight_conditions` is: the route that
    calls it is inside a transaction that is creating a flight, and a rule that
    can be read without a database is a rule that can be tested against the
    thirty-five real records.

    **What is NOT here, and why**, because a missing tag has to be a decision:

    - **`night`.** It needs the solar hour at that place on that day, and we do
      not have one for a flight in the past: `flight_conditions` carries no
      sunrise or sunset (its thresholds are wind, rain, visibility and
      temperature), and the only source that publishes them is Open-Meteo's
      FORECAST, which the flight context does read for a past day since
      2026-09-09 (`routes/flight_context.py::OPEN_METEO_PAST_URL`) — but this
      classifier runs at import, before any context exists, and asks nothing
      over the network. So the tag would have to be computed astronomically,
      which is a new source and a decision above this wave. A tag
      that guessed «noche» from a clock hour and no place would be wrong for six
      months of the year.
    - **The autonomous community.** The only offline resolver we own is
      `protected_areas` (PostGIS, with a `region` column), and it was measured
      against the home points of these same records on 2026-09-09: **3 of 26
      distinct home points fall inside any protected area at all**, and the one
      that does answers `AGE,Cantabria` — a composite of two authorities, in a
      vocabulary that is neither `job_board.REGIONS` nor the screen's. Tagging one
      flight in ten with a value nothing can group is worse than not tagging.
      Country is resolvable (`community/classification.py::_country`, Google) and
      is done by the route, which is the layer that may do I/O.
    """
    tags: list[str] = []
    # Compared in km/h and not in m/s, because the summary only keeps the rounded
    # kilometres: `max_speed_kmh` is what a person reads and what the export
    # carries, and re-deriving metres per second from it would compare a number
    # against a threshold neither of them is. 14 m/s → 50 km/h, so the frontier is
    # a whole kilometre wide and the tag cannot flicker on a rounding.
    if max_speed_kmh is not None and max_speed_kmh >= HIGH_SPEED_KMH:
        tags.append(TAG_HIGH_SPEED)
    if RTH_BATTERY_ACTION in action_codes:
        tags.append(TAG_RTH_BATTERY)
    return tuple(tags)


class _Events:
    """The list under construction, with the cap applied in one place."""

    def __init__(self) -> None:
        self.rows: list[DjiEvent] = []
        self.dropped = 0

    def add(self, t_ms: int, kind: str, severity: str, code: str, message: str) -> None:
        if len(self.rows) >= MAX_EVENTS:
            self.dropped += 1
            return
        self.rows.append(
            DjiEvent(t_ms=t_ms, kind=kind, severity=severity, code=code, message=message[:500])
        )


def _serious_messages(records: list[dict]) -> set[str]:
    """The warnings DJI itself marked as serious.

    Trap 3: `records_to_frames` pours `AppWarn` and `AppSeriousWarn` into the
    same `warn` string, so severity is not readable from the frames. It is read
    from the raw records, which keep the two apart, and matched back by text —
    the only key the two representations share.
    """
    out: set[str] = set()
    for record in records:
        if record.get("type") != "AppSeriousWarn":
            continue
        message = _text((record.get("content") or {}).get("message"))
        if message:
            out.add(message)
    return out


# ---------------------------------------------------------------------------
# The pilot's own series
# ---------------------------------------------------------------------------


def _pilot_series(
    records: list[dict], frame_ms: list[int]
) -> tuple[list[int], list[float], list[float]]:
    """Where the CONTROLLER was, sample by sample.

    Two records carry it and they do not agree on units (trap 5): `RCGPS` writes
    `i32` in 1e-7 degrees, `AppGPS` writes `f64` degrees. The controller is
    preferred where both exist — it is the aircraft's actual link partner and it
    is what VLOS is measured from — and the phone is the fallback.

    **A raw record carries no clock.** The time comes from its POSITION in the
    stream: the frames are one per `OSD` record, so counting `OSD` records while
    walking gives the frame each GPS record belongs to, and with it the
    millisecond that frame already has.
    """
    t_ms: list[int] = []
    lat: list[float] = []
    lon: list[float] = []
    frame_index = 0
    seen_rc = False
    for record in records:
        kind = record.get("type")
        if kind == "OSD":
            frame_index += 1
            continue
        if kind not in ("RCGPS", "AppGPS"):
            continue
        if kind == "AppGPS" and seen_rc:
            continue
        content = record.get("content") or {}
        if kind == "RCGPS":
            latitude = _number(content.get("latitude")) / 1e7
            longitude = _number(content.get("longitude")) / 1e7
            if not _flag(content.get("validData")) and latitude == 0.0 and longitude == 0.0:
                continue
        else:
            latitude = _number(content.get("latitude"))
            longitude = _number(content.get("longitude"))
        if latitude == 0.0 and longitude == 0.0:
            continue
        if abs(latitude) > 90 or abs(longitude) > 180:
            continue
        if kind == "RCGPS" and not seen_rc:
            # The controller wins from its first valid fix, and what the phone
            # had already contributed goes: two sources in one series is how a
            # pilot ends up drawn in two places at once.
            seen_rc = True
            t_ms, lat, lon = [], [], []
        index = min(max(frame_index - 1, 0), len(frame_ms) - 1) if frame_ms else 0
        t_ms.append(frame_ms[index] if frame_ms else 0)
        lat.append(latitude)
        lon.append(longitude)
    return t_ms, lat, lon


# ---------------------------------------------------------------------------


def parse_dji_log(
    frames_json: bytes | str,
    raw_json: bytes | str | None = None,
    photos: list[tuple[int, bytes]] | None = None,
    *,
    keep_pilot: bool = True,
    locale: Locale = DEFAULT_LOCALE,
) -> DjiParse:
    """Read what `dji-log` produced and return the flight it describes.

    `frames_json` is the CLI's normal output (`-o`), `raw_json` its `--raw` one,
    and `photos` the JPEGs it wrote with `-i`, in order and with their index.

    **It touches nothing and raises nothing but `InvalidDjiLog`**, whose sentence
    is what the pilot reads. `raw_json` is optional and its absence costs three
    named things and nothing else — the pilot's series, the firmware and the
    severity of the warnings — because a record that decrypted must not be lost
    over the second half of the reading.

    `keep_pilot=False` is the pilot's own «do not keep where I was standing».
    The series is then not built at all rather than built and dropped: what is
    never assembled cannot be written by mistake.

    **`locale` carries a default and no route may lean on it** (issue #226): the
    caller is a worker job, which has the account's language and passes it.
    """
    frames_doc = _document(frames_json, locale)
    frames = frames_doc.get("frames")
    if not isinstance(frames, list):
        raise InvalidDjiLog(refusal("dji.unreadable_output", locale), code="dji.unreadable_output")
    if len(frames) > MAX_FRAMES:
        raise InvalidDjiLog(
            refusal("dji.too_many_samples", locale, max=thousands(MAX_FRAMES, locale)),
            code="dji.too_many_samples",
        )
    if len(frames) < MIN_FRAMES:
        raise InvalidDjiLog(
            refusal("dji.not_enough_samples", locale), code="dji.not_enough_samples"
        )

    records = _records(raw_json, locale)
    serious = _serious_messages(records)
    details = frames_doc.get("details") or {}

    columns: dict[str, list[float]] = {s.name: [] for s in _SERIES}
    cells = _cell_count(frames)
    for index in range(1, cells + 1):
        columns[f"cellVoltage{index}"] = []

    t_ms: list[int] = []
    lat: list[float] = []
    lon: list[float] = []
    track: list[tuple[float, float]] = []
    events = _Events()

    first_moment: datetime | None = None
    last_moment: datetime | None = None
    max_height: float | None = None
    max_speed: float | None = None
    recover: dict = {}
    firmware = _firmware(records)

    previous: dict[str, object] = {}
    photo_pulses = 0
    recording_ms = 0
    previous_ms: int | None = None
    for frame in frames:
        osd = frame.get("osd") or {}
        gimbal = frame.get("gimbal") or {}
        camera = frame.get("camera") or {}
        rc = frame.get("rc") or {}
        battery = frame.get("battery") or {}
        home = frame.get("home") or {}
        if frame.get("recover"):
            recover = frame["recover"]

        moment = _moment(frame)
        if moment is not None:
            first_moment = first_moment or moment
            last_moment = moment

        fly_ms = round(_number(osd.get("flyTime")) * 1000)
        t_ms.append(fly_ms)

        latitude = _number(osd.get("latitude"))
        longitude = _number(osd.get("longitude"))
        if abs(latitude) > 90 or abs(longitude) > 180:
            raise InvalidDjiLog(
                refusal(
                    "dji.coordinates_out_of_range",
                    locale,
                    lat=f"{latitude:.4f}",
                    lon=f"{longitude:.4f}",
                ),
                code="dji.coordinates_out_of_range",
            )
        lat.append(latitude)
        lon.append(longitude)
        # Trap 2: before the lock both come out as zero. They stay in the series
        # —the sample happened— and they are kept out of the geometry.
        if latitude != 0.0 or longitude != 0.0:
            track.append((latitude, longitude))

        height = _number(osd.get("height"))
        max_height = height if max_height is None else max(max_height, height)
        speed_x, speed_y = _number(osd.get("xSpeed")), _number(osd.get("ySpeed"))
        horizontal = (speed_x**2 + speed_y**2) ** 0.5
        max_speed = horizontal if max_speed is None else max(max_speed, horizontal)

        uplink = _number(rc.get("uplinkSignal"))
        downlink = _number(rc.get("downlinkSignal"))
        columns["height"].append(height)
        columns["vpsHeight"].append(_number(osd.get("vpsHeight")))
        columns["altitude"].append(_number(osd.get("altitude")))
        columns["speed"].append(horizontal)
        columns["velocityX"].append(speed_x)
        columns["velocityY"].append(speed_y)
        columns["velocityZ"].append(_number(osd.get("zSpeed")))
        columns["battery"].append(_number(battery.get("chargeLevel")))
        columns["batteryVoltage"].append(_number(battery.get("voltage")))
        columns["batteryTemp"].append(_number(battery.get("temperature")))
        columns["batteryCurrent"].append(_number(battery.get("current")))
        columns["batteryFullCapacity"].append(_number(battery.get("fullCapacity")))
        columns["batteryRemainedCapacity"].append(_number(battery.get("currentCapacity")))
        columns["satellites"].append(_number(osd.get("gpsNum")))
        # `rcSignal` is the WEAKER of the two links and not a third measurement:
        # it is the one that decides whether the pilot still has the aircraft.
        columns["rcSignal"].append(min(uplink, downlink))
        columns["rcUplink"].append(uplink)
        columns["rcDownlink"].append(downlink)
        columns["pitch"].append(_number(osd.get("pitch")))
        columns["roll"].append(_number(osd.get("roll")))
        columns["yaw"].append(_number(osd.get("yaw")))
        columns["gimbalPitch"].append(_number(gimbal.get("pitch")))
        columns["gimbalRoll"].append(_number(gimbal.get("roll")))
        columns["gimbalYaw"].append(_number(gimbal.get("yaw")))
        columns["rcAileron"].append(_number(rc.get("aileron")))
        columns["rcElevator"].append(_number(rc.get("elevator")))
        columns["rcThrottle"].append(_number(rc.get("throttle")))
        columns["rcRudder"].append(_number(rc.get("rudder")))
        taking_a_photo = _flag(camera.get("isPhoto"))
        recording = _flag(camera.get("isVideo"))
        columns["isPhoto"].append(1.0 if taking_a_photo else 0.0)
        columns["isVideo"].append(1.0 if recording else 0.0)
        # Trap 6: the counts come from the FRAMES and never from `details`. See
        # the module's header — measured, `details` says zero photos over a
        # record that pulsed twenty-one.
        if taking_a_photo:
            photo_pulses += 1
        if recording and previous_ms is not None:
            recording_ms += max(0, fly_ms - previous_ms)
        previous_ms = fly_ms
        voltages = battery.get("cellVoltages") or []
        for index in range(1, cells + 1):
            value = voltages[index - 1] if index - 1 < len(voltages) else 0
            columns[f"cellVoltage{index}"].append(_number(value))

        _frame_events(fly_ms, osd, camera, rc, home, serious, frame, previous, events)

    if max_height is not None and max_height > MAX_ALTITUDE_M:
        raise InvalidDjiLog(
            refusal("dji.impossible_altitude", locale, metres=thousands(round(max_height), locale)),
            code="dji.impossible_altitude",
        )

    duration_s = _duration(t_ms, first_moment, last_moment)
    if duration_s is not None and duration_s > MAX_DURATION_S:
        raise InvalidDjiLog(
            refusal("dji.more_than_one_flight", locale, hours=duration_s // 3600),
            code="dji.more_than_one_flight",
        )

    sample_hz = (len(frames) - 1) / (duration_s or 1) if duration_s else 0.0
    # A record with samples and NOT ONE position: the aircraft never locked GPS
    # before the flight was aborted. Measured in 1 of the owner's 35 real records
    # (2026-05-31 12:16, 0 min, 2 km/h peak, start == end): it read cleanly, the
    # proposal reached `done`, and CONFIRMING it was an HTTP 500 — `flights`
    # carries a CHECK that the track has points (0062). A refusal at the reader
    # is the honest place: there is no flight to draw, place or measure, and the
    # sentence says what the record is rather than blaming the file.
    if not track:
        raise InvalidDjiLog(refusal("dji.no_track", locale), code="dji.no_track")

    telemetry = encode_replay(t_ms=t_ms, lat=lat, lon=lon, series=columns, sample_hz=sample_hz)

    pilot_blob: bytes | None = None
    max_pilot_m: int | None = None
    if keep_pilot:
        pilot_t, pilot_lat, pilot_lon = _pilot_series(records, t_ms)
        if pilot_t:
            pilot_blob = encode_replay(
                t_ms=pilot_t, lat=pilot_lat, lon=pilot_lon, series={}, sample_hz=sample_hz
            )
            max_pilot_m = _max_pilot_distance(t_ms, lat, lon, pilot_t, pilot_lat, pilot_lon)

    summary = _summarise(
        details=details,
        recover=recover,
        firmware=firmware,
        # Both halves of the pack's health in one object, built where the columns
        # and the raw records are both in scope. See section 3 and its x256 trap.
        battery=_battery_health(records, columns, cells),
        frames=len(frames),
        track=track,
        first_moment=first_moment,
        last_moment=last_moment,
        duration_s=duration_s,
        max_height=max_height,
        max_speed=max_speed,
        max_pilot_m=max_pilot_m,
        photo_pulses=photo_pulses,
        video_seconds=round(recording_ms / 1000),
        has_raw=bool(records),
    )

    return DjiParse(
        summary=summary,
        telemetry=telemetry,
        pilot=pilot_blob,
        events=tuple(events.rows),
        photos=_photos(photos or [], details, t_ms, first_moment),
        point_count=len(frames),
        sample_hz=sample_hz,
        events_truncated=events.dropped,
    )


def _document(payload: bytes | str, locale: Locale) -> dict:
    try:
        document = json.loads(payload)
    except (ValueError, UnicodeDecodeError) as error:
        raise InvalidDjiLog(
            refusal("dji.unreadable_output", locale), code="dji.unreadable_output"
        ) from error
    if not isinstance(document, dict):
        raise InvalidDjiLog(refusal("dji.unreadable_output", locale), code="dji.unreadable_output")
    return document


def _records(raw_json: bytes | str | None, locale: Locale) -> list[dict]:
    """The raw half. **Its absence is not a refusal** — see `parse_dji_log`."""
    if not raw_json:
        return []
    document = _document(raw_json, locale)
    records = document.get("records")
    return [r for r in records if isinstance(r, dict)] if isinstance(records, list) else []


def _firmware(records: list[dict]) -> str | None:
    """The flight controller's version, which is the one a maintenance record
    means by «firmware».

    Every component announces itself —camera, gimbal, controller, battery— so
    taking «the first `Firmware` record» would report whichever one spoke first.
    """
    for record in records:
        if record.get("type") != "Firmware":
            continue
        content = record.get("content") or {}
        if _label(content.get("senderType")) != "MC":
            continue
        if version := _text(content.get("version")):
            return version
    return None


def _cell_count(frames: list[dict]) -> int:
    """How many cells this aircraft's pack has, from the record itself.

    `cellNum` is filled by the parser from the product type, and a record whose
    battery never spoke leaves it at zero — in which case the length of the
    voltage list is the only thing left to ask.
    """
    for frame in frames:
        battery = frame.get("battery") or {}
        declared = int(_number(battery.get("cellNum")))
        if declared > 0:
            return min(declared, MAX_CELLS)
        voltages = battery.get("cellVoltages") or []
        if voltages:
            return min(len(voltages), MAX_CELLS)
    return 0


def _duration(t_ms: list[int], first: datetime | None, last: datetime | None) -> int | None:
    """The aircraft's own counter first, the clock second.

    `flyTime` does not depend on the time zone nor on a clock adjusted halfway
    through a flight, which is the same order `flightlog.py` applies and for the
    same reason.
    """
    if t_ms and t_ms[-1] > t_ms[0]:
        return round((t_ms[-1] - t_ms[0]) / 1000)
    if first is not None and last is not None and last > first:
        return round((last - first).total_seconds())
    return None


def _frame_events(
    t_ms: int,
    osd: dict,
    camera: dict,
    rc: dict,
    home: dict,
    serious: set[str],
    frame: dict,
    previous: dict[str, object],
    events: _Events,
) -> None:
    """Everything worth a row, decided by COMPARISON with the frame before.

    A state is not an event; a CHANGE of state is. Writing the mode of every
    frame would produce 4.323 rows saying the same thing four thousand times,
    which is the fastest way to make an event list unreadable.
    """
    mode = _label(osd.get("flycState"))
    if mode and mode != previous.get("mode"):
        events.add(t_ms, "flight_mode", "info", mode, f"Modo de vuelo: {mode}")
    previous["mode"] = mode

    action = _label(osd.get("flightAction"))
    if action and action not in ("None", "0") and action != previous.get("action"):
        events.add(t_ms, "flight_action", "warning", action, f"Acción automática: {action}")
    previous["action"] = action

    rth = _label(osd.get("goHomeStatus"))
    if rth and rth not in _RTH_IDLE and rth != previous.get("rth"):
        events.add(t_ms, "rth", "warning", rth, f"Vuelta a casa: {rth}")
    previous["rth"] = rth

    # A photo is a PULSE: the parser sets `isPhoto` on the frame it happened and
    # clears it on the next one, so there is nothing to compare against.
    if _flag(camera.get("isPhoto")):
        events.add(t_ms, "photo", "info", "photo", "Foto")

    video = _flag(camera.get("isVideo"))
    if video != previous.get("video", False):
        kind = "video_start" if video else "video_stop"
        events.add(t_ms, kind, "info", kind, "Vídeo: inicio" if video else "Vídeo: fin")
    previous["video"] = video

    # A link is lost when BOTH directions read zero. One of the two at zero is
    # normal for a moment on some aircraft and warning about it would teach
    # people to ignore the word.
    uplink, downlink = _number(rc.get("uplinkSignal")), _number(rc.get("downlinkSignal"))
    lost = uplink <= 0 and downlink <= 0
    if lost != previous.get("lost", False):
        if lost:
            events.add(t_ms, "link_loss", "serious", "link_loss", "Se perdió el enlace")
        else:
            events.add(t_ms, "link_restored", "info", "link_restored", "Enlace recuperado")
    previous["lost"] = lost

    for flag, code, message in (
        (_flag(osd.get("isOutOfLimit")), "out_of_limit", "Fuera del límite de vuelo"),
        (_flag(home.get("isNearHeightLimit")), "near_height_limit", "Cerca del límite de altura"),
        (
            _flag(home.get("isNearDistanceLimit")),
            "near_distance_limit",
            "Cerca del límite de distancia",
        ),
    ):
        if flag != previous.get(code, False):
            if flag:
                events.add(t_ms, "limit_reached", "warning", code, message)
            previous[code] = flag

    compass = _flag(osd.get("isCompassError"))
    if compass != previous.get("compass", False):
        if compass:
            events.add(t_ms, "compass", "serious", "compass_error", "Error de brújula")
        previous["compass"] = compass

    imu = _label(osd.get("imuInitFailReason"))
    imu_bad = (bool(imu) and imu not in ("None", "0")) or _flag(osd.get("isBarometerDeadInAir"))
    if imu_bad != previous.get("imu", False):
        if imu_bad:
            events.add(
                t_ms, "imu", "serious", imu or "barometer", f"Aviso de IMU: {imu or 'barómetro'}"
            )
        previous["imu"] = imu_bad

    app = frame.get("app") or {}
    for message in _split(_text(app.get("tip"))):
        events.add(t_ms, "app_tip", "info", "app_tip", message)
    for message in _split(_text(app.get("warn"))):
        if message in serious:
            events.add(t_ms, "app_serious_warn", "serious", "app_serious_warn", message)
        else:
            events.add(t_ms, "app_warn", "warning", "app_warn", message)


def _split(message: str | None) -> list[str]:
    """One frame's tips can be several, joined by the parser with a space.

    `append_message` glues them with `" "` after ending each with a full stop, so
    the sentences are recovered by that boundary. It is not perfect and it does
    not need to be: what it protects is that two warnings in one frame are two
    rows, which is what makes them countable.
    """
    if not message:
        return []
    parts = [p.strip() for p in message.split(". ") if p.strip()]
    return [p if p.endswith(".") else f"{p}." for p in parts] or [message]


def _max_pilot_distance(
    t_ms: list[int],
    lat: list[float],
    lon: list[float],
    pilot_t: list[int],
    pilot_lat: list[float],
    pilot_lon: list[float],
) -> int | None:
    """The greatest distance between aircraft and controller, VLOS measured.

    The two series do not share a sampling rate —the controller reports far less
    often— so each pilot fix is compared against the aircraft's position at the
    nearest time. Interpolating would produce a smoother number that no
    instrument measured.
    """
    if not pilot_t or not t_ms:
        return None
    worst = 0.0
    index = 0
    for moment, plat, plon in zip(pilot_t, pilot_lat, pilot_lon, strict=True):
        while index + 1 < len(t_ms) and abs(t_ms[index + 1] - moment) <= abs(t_ms[index] - moment):
            index += 1
        if lat[index] == 0.0 and lon[index] == 0.0:
            continue
        worst = max(worst, haversine_m(lat[index], lon[index], plat, plon))
    return round(worst) if worst else None


def _photos(
    photos: list[tuple[int, bytes]],
    details: dict,
    t_ms: list[int],
    first_moment: datetime | None,
) -> tuple[DjiPhoto, ...]:
    """The embedded JPEGs, with the position the record itself stored for each.

    The format keeps up to four «moment pictures» with their own coordinates in
    `details`; where those are zero the flight's own take-off point is used, and
    where that is zero as well the photo goes in with no position rather than
    with somebody else's.

    **There is no per-photo timestamp in the format.** What there is, is the
    record's `startTime`, so `t_ms` is `None` and the screen places the marker by
    the `isPhoto` pulse in the series instead of pretending to a millisecond.
    """
    latitudes = details.get("momentPicLatitude") or []
    longitudes = details.get("momentPicLongitude") or []
    out: list[DjiPhoto] = []
    for index, data in sorted(photos)[:MAX_PHOTOS]:
        if not data or len(data) > MAX_PHOTO_BYTES:
            continue
        slot = index - 1
        latitude = _number(latitudes[slot]) if slot < len(latitudes) else 0.0
        longitude = _number(longitudes[slot]) if slot < len(longitudes) else 0.0
        if latitude == 0.0 and longitude == 0.0:
            latitude, longitude = (
                _number(details.get("latitude")),
                _number(details.get("longitude")),
            )
        out.append(
            DjiPhoto(
                index=index,
                t_ms=None,
                lat=latitude or None,
                lon=longitude or None,
                data=data,
            )
        )
    return tuple(out)


def _summarise(
    *,
    details: dict,
    recover: dict,
    firmware: str | None,
    frames: int,
    track: list[tuple[float, float]],
    first_moment: datetime | None,
    last_moment: datetime | None,
    duration_s: int | None,
    max_height: float | None,
    max_speed: float | None,
    max_pilot_m: int | None,
    photo_pulses: int,
    video_seconds: int,
    has_raw: bool,
    battery: BatteryHealth,
) -> DjiFlightSummary:
    """The numbers, and the gaps said out loud.

    The distance is measured over the COORDINATES and not read from
    `details.totalDistance`, for the reason `flightlog.py` writes down: with two
    sources for one number they end up disagreeing and nobody knows which one
    they are looking at — and the coordinates are the same source as the track
    that gets drawn.
    """
    max_distance: float | None = None
    travelled: float | None = None
    if track:
        origin = track[0]
        max_distance = max(haversine_m(*origin, *point) for point in track)
        travelled = sum(haversine_m(*track[i], *track[i + 1]) for i in range(len(track) - 1))

    unread: list[str] = []
    # No `track` branch here: a record with no position is refused before this
    # is called (`dji.no_track`), so an empty track can no longer be «unread».
    if max_height is None:
        unread.append("la altura máxima")
    if max_distance is None:
        unread.append("la distancia")
    if duration_s is None:
        unread.append("la duración")
    if first_moment is None:
        unread.append("la fecha y la hora")
    if not has_raw:
        # Named, because «no aparece el firmware» with no explanation reads as a
        # record that did not carry one.
        unread.append("el firmware y la posición del piloto")
    elif battery.cycles is None:
        # The raw half arrived and still carried no `SmartBatteryStatic`, measured
        # in 1 of the owner's 35 records. Said separately from the line above
        # because the two are different facts: there the second CLI run failed,
        # here the record itself has no static battery record — and «0 ciclos» on a
        # maintenance screen for a pack that never reported them is the figure this
        # sentence exists to prevent.
        unread.append("los ciclos y la capacidad de diseño de la batería")

    return DjiFlightSummary(
        source=DJI,
        started_at=first_moment,
        ended_at=last_moment,
        times_are_utc=first_moment is not None,
        duration_min=None if duration_s is None else round(duration_s / 60),
        duration_s=duration_s,
        max_altitude_m=None if max_height is None else round(max_height),
        max_distance_m=None if max_distance is None else round(max_distance),
        travelled_m=None if travelled is None else round(travelled),
        max_speed_kmh=None if max_speed is None else round(max_speed * 3.6),
        sample_count=frames,
        track_points=len(track),
        polyline=_for_drawing(track),
        aircraft_name=_text(recover.get("aircraftName")) or _text(details.get("aircraftName")),
        aircraft_sn=_text(recover.get("aircraftSn")) or _text(details.get("aircraftSn")),
        battery_sn=_text(recover.get("batterySn")) or _text(details.get("batterySn")),
        camera_sn=_text(recover.get("cameraSn")) or _text(details.get("cameraSn")),
        rc_sn=_text(recover.get("rcSn")) or _text(details.get("rcSn")),
        app_version=_text(recover.get("appVersion")) or _text(details.get("appVersion")),
        firmware=firmware,
        photo_count=photo_pulses,
        video_seconds=video_seconds,
        max_pilot_distance_m=max_pilot_m,
        battery_cycles=battery.cycles,
        battery_full_capacity_mah=battery.full_capacity_mah,
        battery_designed_capacity_mah=battery.designed_capacity_mah,
        battery_max_cell_deviation_v=battery.max_cell_deviation_v,
        battery_max_temperature_c=battery.max_temperature_c,
        unread=tuple(unread),
    )
