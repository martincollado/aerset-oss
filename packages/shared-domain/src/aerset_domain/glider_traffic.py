# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Open Glider Network as a second source of the visible traffic (#304, study #290).

This module is PURE, the split of `air_traffic.py`: it builds the two requests,
reads the two answers and decides what of them may reach a screen. Asking,
remembering and braking live in `aerset_api.glider_traffic`, the one door to
`live.glidernet.org` and `ddb.glidernet.org`.

## What OGN adds, and what it does not

adsb.lol hears ADS-B. The Open Glider Network is a network of volunteer
868 MHz receivers that hears **FLARM, FANET and OGN trackers** — the gliders,
paragliders, hang gliders, tugs and light aircraft that carry no ADS-B, which are
exactly the ones the adsb.lol layer names as missing. It also relays ADS-B its
antennas hear, which is why the two lists have to be merged
(`air_traffic.merge`). What neither network hears is still not drawn: an aircraft
that transmits nothing, one no antenna reached, and one whose owner asked OGN not
to be tracked.

## The licence and the three rules, read on 2026-09-23

`https://www.glidernet.org/ogn-data-usage/` (`USAGE_RULES_URL`), literally:

    Anyone is free to to use OGN data by following some basic rules:
    Data provided by OGN are under the licence ODbL.
    But you must also apply the following rules:
    When you re-distribute OGN data, you must follow DDB tracking privacy choices
    You do not re-distribute OGN data older than 24 hours

So: **ODbL 1.0** (attribution under §4.3, `ATTRIBUTION`; nothing stored, so no
derivative database under §4.4 — the adsb.lol layer's reasoning, unchanged), the
**DDB privacy choices** (below), and **nothing older than 24 hours** — this layer
drops any position older than `MAX_POSITION_AGE_S`, five MINUTES, so the rule is
met with three orders of magnitude to spare.

## The DDB privacy choices, and how each one is honoured

`http://wiki.glidernet.org/opt-in-opt-out` (`PRIVACY_URL`), read the same day:

- A FLARM with its own «no-tracking» flag set: «such packets are immidiately
  rejected by the OGN ground station … Such data is not relayed the the OGN
  infrastructure (nor logged anywhere!)». It never reaches us.
- A device registered in the OGN Devices Database (DDB) with «I do not want to be
  tracked»: «your position will not be displayed on live.glidernet.org». The
  gateway we ask IS live.glidernet.org, so it should not reach us either — and
  because «should» is not a check, every device id the gateway's answer names is
  looked up in the DDB itself (`ddb_url`, the documented `device_id` filter of
  `https://github.com/glidernet/ogn-ddb`) and **a device whose `tracked` is `N`
  is dropped**. A device the DDB does not know is an unregistered one, which OGN
  shows «not identifiable» by default: kept, anonymous.
- A device that is not `identified`, or not registered at all, comes from the
  gateway with its identity already replaced («Your "call sign" is chosen at
  random (each day) and will start with an underscore»; device id `0`). There is
  nothing left to look up, and nothing identifying to hide.
- **Everything is anonymised regardless of the flags**: the competition number,
  the registration, the device id and the gateway's hash never leave
  `positions_from` except the device id, which lives only as long as the privacy
  check and is never cached, logged or served. `Sighting` cannot hold any of them.
- **The check fails CLOSED.** If the DDB cannot be read, a position whose device
  id could not be checked is not drawn (`Visible.unverified`), and the screen says
  that some OGN aircraft may be missing because their privacy choice could not be
  checked. It does not say how many: a count of hidden aircraft over a point is
  itself a trace of somebody who asked not to be traced.

## The positions OGN relays from SafeSky are NOT shown

OGN relays positions from the SafeSky app (destination `OGNSKY` in the APRS
stream, receiver label `SafeSky` in the gateway's answer; measured on 2026-09-23:
8 of 306 positions in a box over the Peninsula, 35,5-44° N and 10° W-4,5° E). SafeSky's own terms
(`https://public-api.safesky.app/public/api-policy.html`, §1 LICENCE) read «Use of
SafeSky Platform and Content is not allowed, except on the basis of a written
Agreement by SafeSky», and its list of prohibited practices includes «Combining
User Data with any other data». Whether OGN's ODbL covers what it relays from
SafeSky is not written anywhere we found (study #290, §1.2), and without an
agreement the answer is no: **they are dropped** (`SAFESKY_RECEIVER`) and not
counted on screen. The blind spot is written too: the gateway marks them by a
receiver LABEL, so the day it renames it this filter stops matching without an
error; `test_glider_traffic.py` pins the label against the recorded answer.

## Why the live gateway and not the APRS stream

OGN publishes its data as an APRS-IS stream (`aprs.glidernet.org:14580`), which
needs a process connected for ever — a new Deployment with health of its own.
The OGN wiki page «Subscribing to OGN Data»
(`http://wiki.glidernet.org/wiki:subscribe-to-ogn-data`, revision 83) lists the
other way in its own words: «Instead of subscribing to an aprs server directly,
it is possible to get aggregated data from several sources via various APIs»,
naming `http://live.glidernet.org` with its documentation
(`GATEWAY_DOC_URL`, the `lxml.php` endpoint: the markers inside a bounding box).
That is a documented, operator-listed HTTP door that asks one question per cell
and holds no connection, the adsb.lol layer's shape; so this layer uses it, from
the API process, and needs no worker.

## The answer, field by field

`lxml.php?a=0&b=<north>&c=<south>&d=<east>&e=<west>` answers
`<markers><m a="…"/>…</markers>`, one marker per aircraft heard in the last ten
minutes (`a=0`), fourteen comma-separated fields — their meaning read from the
gateway's own client (`ogn.js`, `gesmark()` and `affinfodata()`):

    0 lat · 1 lon · 2 competition number · 3 registration · 4 altitude (m) ·
    5 time (UTC) · 6 seconds since last heard · 7 track (°) · 8 ground speed
    (km/h) · 9 climb (m/s) · 10 aircraft type · 11 receiver · 12 device id ·
    13 hash

Kept: 0, 1, 4, 6, 7, 8, 9 and 10 (turned into the ADS-B emitter category the
screen already speaks, `CATEGORY_OF_TYPE`). Read and dropped once used: 11 (the
SafeSky filter) and 12 (the privacy check). Never read: 2, 3, 5 and 13.

**The altitude is the device's GNSS altitude** (FLARM and OGN trackers report
their receiver's), so it travels as `altitude_kind = "geometric"` and the screen
labels it «ft (GNSS)». The ceiling (`air_traffic.CEILING_FT`) is applied to it as
it is: there is no pressure altitude to apply it to. **There is no on-ground
flag**, and none is guessed from a zero ground speed: a paraglider soaring into a
wind reads zero too. A glider parked on its field with the FLARM on is drawn.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from aerset_domain import air_traffic
from aerset_domain.air_traffic import CellKey, Sighting, UnreadableTraffic

LIVE_URL = "https://live.glidernet.org/lxml.php"
DDB_URL = "https://ddb.glidernet.org/download/"
USAGE_RULES_URL = "https://www.glidernet.org/ogn-data-usage/"
PRIVACY_URL = "http://wiki.glidernet.org/opt-in-opt-out"
GATEWAY_DOC_URL = "https://github.com/glidernet/ogn-live#backend"
#: What the screen links as the source: the page with the rules this module follows.
SOURCE_URL = USAGE_RULES_URL
#: ODbL §4.3: the notice that makes anyone aware the content came from OGN. The
#: gateway's own map credits «Open Glider Network»; this names the project, its
#: address and the licence.
ATTRIBUTION = "Open Glider Network (glidernet.org), ODbL"
LICENCE = air_traffic.LICENCE
LICENCE_URL = air_traffic.LICENCE_URL

#: A position older than this is not drawn: at 100 km/h a glider is 8 km away
#: after five minutes. The gateway answers up to ten minutes back (`a=0`); the
#: rule of OGN's own is 24 hours, which this is far inside.
MAX_POSITION_AGE_S = 300

#: The receiver label the gateway puts on positions relayed from SafeSky.
SAFESKY_RECEIVER = "safesky"

#: The OGN aircraft type (field 10) → the ADS-B emitter category the screen already
#: draws and names (`B1` glider, `B2` lighter-than-air, `B3` parachutist, `B4` hang
#: glider / paraglider, `B6` unmanned, `A7` rotorcraft). The powered types (tug,
#: drop plane, aeroplane, jet) map to NOTHING: ADS-B splits them by weight
#: (`A1`…`A5`) and an OGN device does not say it, so inventing «light» would be a
#: claim about somebody else's aircraft.
CATEGORY_OF_TYPE: dict[int, str] = {
    1: "B1",  # glider / motor glider
    3: "A7",  # helicopter
    4: "B3",  # parachute / skydiver
    6: "B4",  # hang glider
    7: "B4",  # paraglider
    11: "B2",  # balloon
    12: "B2",  # airship
    13: "B6",  # UAV
}
#: Type 15 is a «static object» (a ground station, a marker): not an aircraft.
NOT_AN_AIRCRAFT = frozenset({15})

FT_PER_M = 3.28084
KMH_PER_KT = 1.852
FPM_PER_MS = 196.850394

#: A device id the DDB can be asked about: six hex digits (FLARM, OGN or ICAO).
_DEVICE_ID = re.compile(r"^[0-9A-F]{6}$")
_MARKER = re.compile(r'<m\s+a="([^"]*)"\s*/>')
_ROOT = re.compile(r"<markers\b[^>]*(/>|>.*</markers>)", re.S)
#: How many ids go in one DDB question. The URL stays well under any server's cap.
DDB_BATCH = 60


def bbox_of(key: CellKey) -> tuple[float, float, float, float]:
    """`(north, south, east, west)` of the box asked for a cell.

    The cell grown by `air_traffic.RADIUS_KM` on every side, with the longitude
    margin taken at the cell's edge nearest the pole (where a degree is shortest),
    so the box holds the served radius from ANY point of the cell — the superset
    rule of the adsb.lol door, in a box instead of a circle.
    """
    i, j = key
    g = air_traffic.GRID_DEGREES
    south, north = i * g, (i + 1) * g
    west, east = j * g, (j + 1) * g
    km_per_deg = math.pi / 180 * air_traffic.EARTH_RADIUS_KM
    dlat = air_traffic.RADIUS_KM / km_per_deg
    worst_lat = min(89.0, max(abs(south), abs(north)))
    dlon = air_traffic.RADIUS_KM / (km_per_deg * math.cos(math.radians(worst_lat)))
    # Rounded OUTWARD to four decimals (11 m), so the rounding can only grow the box.
    return (
        math.ceil((north + dlat) * 1e4) / 1e4,
        math.floor((south - dlat) * 1e4) / 1e4,
        math.ceil((east + dlon) * 1e4) / 1e4,
        math.floor((west - dlon) * 1e4) / 1e4,
    )


def live_url(key: CellKey) -> str:
    """The exact URL the product asks for a cell. The recorder uses it too."""
    north, south, east, west = bbox_of(key)
    return f"{LIVE_URL}?a=0&b={north}&c={south}&d={east}&e={west}"


def ddb_url(device_ids: list[str]) -> str:
    """One DDB question for these ids (≤ `DDB_BATCH`), JSON forced with `j=1`."""
    return f"{DDB_URL}?j=1&device_id={','.join(device_ids)}"


@dataclass(frozen=True)
class Position:
    """One marker of the gateway, read. **Never leaves the process.**

    `device_id` exists only for the privacy check and is `None` when the gateway
    already anonymised the device (id `0`); it is never cached, logged or served —
    `visible` returns bare `Sighting`s.
    """

    sighting: Sighting
    device_id: str | None
    relayed_from_safesky: bool


def _float(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _position(raw: str) -> Position | None:
    """One `a="…"` → a `Position`, or `None` when it cannot or must not be drawn."""
    fields = raw.split(",")
    if len(fields) < 13:
        return None
    lat, lon = _float(fields[0]), _float(fields[1])
    if lat is None or lon is None or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        return None
    age = _float(fields[6])
    if age is None or age < 0 or age > MAX_POSITION_AGE_S:
        return None
    kind = _float(fields[10])
    ogn_type = None if kind is None else int(kind)
    if ogn_type in NOT_AN_AIRCRAFT:
        return None
    alt_m = _float(fields[4])
    track = _float(fields[7])
    speed = _float(fields[8])
    climb = _float(fields[9])
    device = fields[12].strip().upper()
    altitude = None if alt_m is None else round(alt_m * FT_PER_M)
    sighting = Sighting(
        lat=lat,
        lon=lon,
        altitude_ft=altitude,
        altitude_kind=None if alt_m is None else "geometric",
        track_deg=None if track is None else track % 360,
        ground_speed_kt=None if speed is None else round(speed / KMH_PER_KT, 1),
        vertical_rate_fpm=None if climb is None else round(climb * FPM_PER_MS),
        type_code=None,
        category=CATEGORY_OF_TYPE.get(ogn_type) if ogn_type is not None else None,
        seen_pos_s=age,
        on_ground=False,
        source=air_traffic.OGN,
        geometric_ft=altitude,
    )
    return Position(
        sighting=sighting,
        # «0» is the gateway's own anonymisation; anything else is asked about.
        device_id=None if device in ("", "0") else device,
        relayed_from_safesky=SAFESKY_RECEIVER in fields[11].strip().lower(),
    )


def positions_from(body: str) -> tuple[Position, ...]:
    """The whole answer of `lxml.php`, read.

    An answer that is not a `<markers>` document is UNREADABLE and raises — an
    empty tuple would be «nothing is flying», produced by a change of shape.
    """
    if not isinstance(body, str) or _ROOT.search(body) is None:
        raise UnreadableTraffic("no <markers> document in the answer")
    out: list[Position] = []
    for raw in _MARKER.findall(body):
        position = _position(raw)
        if position is not None:
            out.append(position)
    return tuple(out)


def ids_to_check(positions: tuple[Position, ...]) -> list[str]:
    """The distinct device ids the DDB can be asked about, sorted."""
    return sorted(
        {
            p.device_id
            for p in positions
            if p.device_id and not p.relayed_from_safesky and _DEVICE_ID.match(p.device_id)
        }
    )


@dataclass(frozen=True)
class DevicePrivacy:
    """What the DDB says the owner chose. `tracked=False` means «do not show me»."""

    tracked: bool
    identified: bool


def privacy_from(payload: Any, asked: list[str]) -> dict[str, DevicePrivacy | None]:
    """The DDB's answer about `asked`: a choice per id, `None` for «not registered».

    An id the DDB does not return was ASKED and is not in the database, which is
    the unregistered case OGN shows anonymously by default; it maps to `None`,
    which `visible` keeps. A payload without a `devices` list raises: a changed
    shape is «could not check», never «nobody opted out».
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("devices"), list):
        raise UnreadableTraffic("no `devices` list in the DDB answer")
    out: dict[str, DevicePrivacy | None] = dict.fromkeys(asked)
    wanted = set(asked)
    for row in payload["devices"]:
        if not isinstance(row, dict):
            continue
        device = str(row.get("device_id", "")).strip().upper()
        if device not in wanted:
            continue
        out[device] = DevicePrivacy(
            tracked=str(row.get("tracked", "")).strip().upper() == "Y",
            identified=str(row.get("identified", "")).strip().upper() == "Y",
        )
    return out


@dataclass(frozen=True)
class Visible:
    """What may be drawn, and how much could not be vouched for."""

    sightings: tuple[Sighting, ...]
    #: Positions not drawn because their privacy choice could NOT be checked. Logged
    #: and turned into a sentence; never a number on screen (module docstring).
    unverified: int


def visible(positions: tuple[Position, ...], privacy: dict[str, DevicePrivacy | None]) -> Visible:
    """The positions that may reach a screen, stripped to bare `Sighting`s.

    Dropped: what came relayed from SafeSky, every device whose owner set
    `tracked = N` in the DDB, and — failing closed — every device id that could
    not be checked (`privacy` has no entry for it). Kept: devices the gateway
    already anonymised (no id), and ids the DDB was asked about and does not know.
    """
    out: list[Sighting] = []
    unverified = 0
    for p in positions:
        if p.relayed_from_safesky:
            continue
        if p.device_id is not None:
            if p.device_id not in privacy:
                unverified += 1
                continue
            choice = privacy[p.device_id]
            if choice is not None and not choice.tracked:
                continue
        out.append(p.sighting)
    return Visible(sightings=tuple(out), unverified=unverified)
