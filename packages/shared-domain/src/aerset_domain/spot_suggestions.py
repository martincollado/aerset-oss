# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a studio ALREADY flies, read off its own take-off points. Issue **#249**.

The last box of phase 7, and the one that reaches the other side of the product:
a spot is COMMUNITY data — no `tenant_id`, its frontier is the author (migration
0029) — and a flight is the studio's. This module is the only place where the two
meet, and it meets them the cheapest way there is: it takes the home points the
logbook already stores (`flights.home_lat/home_lon`, migration 0109), groups the
ones that are the same field, and answers «you have taken off here four times, on
three different days».

## IT SUGGESTS A PLACE. IT NEVER SAYS ANYTHING ABOUT FLYING THERE

The whole sentence this feature is allowed to write is a COUNT of rows we already
hold. «Has despegado aquí cuatro veces» is a fact about the logbook; «aquí se
puede volar» is a verdict, it belongs to `community.classification` and to the
engine behind it, and it is computed when — and only when — somebody actually
creates the spot and the classifier runs on the point. Nothing in this module
looks at a zone, an aerodrome or a protected area, and nothing in it may start
to: a suggestion that arrived pre-blessed would be the product granting
permission by omission, which is issue #223 through the one door nobody was
watching. `test_no_promises.py` sweeps the copy; this docstring is the reason.

And the OPT-IN is the act of creating the spot, not a column. There is no
`suggest_me_spots` flag anywhere and there must not be one: what this produces is
a notice with a link to the ordinary «subir un spot» form with the coordinates
already filled in, and if nobody presses the button nothing is ever published.
A spot born from a suggestion is a spot somebody typed a name for and submitted,
exactly like every other one.

## What «the same place» means here, and the three numbers that decide it

A take-off point is not a coordinate, it is a field. The same field over a season
spreads by a couple of hundred metres because a pilot parks where there is room —
that is not a guess, it is what `routes/logbook.py::PLACE_RADIUS_M` measured
against the owner's own book when it chose 500 m for naming a saved Location. So:

  - `CLUSTER_RADIUS_M` (150) is a radius from the group's CENTROID, i.e. a circle
    300 m across, which holds that measured spread while still being too small to
    swallow the next village.
  - `MIN_FLIGHTS` (3) and `MIN_DAYS` (2) are what turn «flew here» into «flies
    here». Three take-offs on one afternoon is one shoot; three on two days is a
    habit, and a habit is the only thing worth putting on a map.
  - `WINDOW_DAYS` (365) is how far back it looks, and **it is not a number of
    ours**: it is `flight_stats.DEFAULT_RANGE_DAYS`, the window that panel adds up
    by default and draws its heat map from. A place you fly from is a seasonal
    habit — a beach in July, a moor in February — so a shorter window would split
    the year in half, and inventing a fourth window would give the studio two
    different answers to «how much have I flown lately».

## And the two radii that say «you already have this»

`KNOWN_SPOT_RADIUS_M` (300) for a spot and `KNOWN_LOCATION_RADIUS_M` (500) for a
saved Location, and the asymmetry is deliberate rather than an oversight:

  - A spot is a PLACE and frequently has no take-off point at all (`takeoff_lat`
    is nullable on purpose, 0029: «se puede despegar de muchos puntos»), so what
    is compared is two centres. 300 m is twice `CLUSTER_RADIUS_M`, which is the
    property that matters: a group this module would create and a spot that
    already exists cannot both claim the same ground.
  - A Location is the studio's own saved point and the product ALREADY answers
    «is this take-off the same place as that Location» — in `nearest_location`,
    at 500 m. A second number here would let the logbook name a flight «La
    Magdalena» while this strip offered to create a spot on the same field, which
    is two answers to one question and the failure this repository writes tests
    to prevent.

## It is PURE, and that is what makes it readable

Rows in, dataclasses out, no session and no clock. The worker (`jobs/
spot_suggestions.py`) and the route (`routes/spots.py::spot_suggestions`) both
call `repeated_sites` with the same rows, which is the only way the weekly notice
and the strip on the screen can be the same statement rather than two.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from aerset_domain.geotrack import EARTH_RADIUS_M, haversine_m

#: How far from a group's centroid a take-off point may be and still be the same
#: field. See the header: it is a RADIUS, so the group is 300 m across.
CLUSTER_RADIUS_M = 150.0

#: Take-offs a place needs before it is offered at all.
MIN_FLIGHTS = 3

#: DIFFERENT days those take-offs have to fall on. Without it, three flights on
#: one afternoon —one shoot, with batteries— would read as a habit.
MIN_DAYS = 2

#: How far back the logbook is read. `flight_stats.DEFAULT_RANGE_DAYS`, copied
#: because `packages/shared-domain` may not import `apps/*`; the cross is written
#: in `packages/shared-domain/tests/test_spot_suggestions.py`.
WINDOW_DAYS = 365

#: A group nearer than this to a spot that already exists is not a suggestion.
KNOWN_SPOT_RADIUS_M = 300.0

#: The same, for one of the studio's own saved Locations. `logbook.PLACE_RADIUS_M`
#: and not a number of ours — see the header.
KNOWN_LOCATION_RADIUS_M = 500.0

#: The grid the notice's `dedupe_key` is snapped to, in metres. Fifty, so a group
#: whose centroid drifts by one more flight lands on the same key and the weekly
#: sweep does not announce the same field twice; and small enough that two fields
#: 300 m apart can never collide onto one key.
KEY_GRID_M = 50.0

#: What the key starts with. It lives here beside the shape rather than in the
#: worker because both ends of the wire have to spell it the same way: the sweep
#: writes it into a `dedupe_key` and the route reads that key back.
KEY_PREFIX = "spot_suggestion"

#: `user_notifications.kind`. Written here for the same reason as the prefix: the
#: worker writes rows under it and the route reads and dismisses them, and a
#: mismatch would be a strip that never sees a single notice — with no error
#: anywhere, because a `WHERE kind = 'typo'` is a perfectly valid query.
NOTICE_KIND = "SPOT_SUGGESTION"

#: How far around a studio's own flights the existing spots are looked up, in
#: degrees. A CHEAP PREFILTER and never the decision — what decides is
#: `haversine_m` at `KNOWN_SPOT_RADIUS_M`. Half a degree is ~55 km, so it cannot
#: exclude anything the 300 m check would have found, and it keeps a studio that
#: flies in Cantabria from reading every spot in Spain. Shared so the sweep and
#: the screen cannot look at two different neighbourhoods.
BBOX_PAD_DEGREES = 0.5

#: Metres in one degree of latitude, DERIVED from the radius `haversine_m` uses
#: rather than from the 111.320 everybody quotes. If the two disagreed, a key
#: would name a point the distance check does not consider the same place.
_METRES_PER_DEGREE = math.pi * EARTH_RADIUS_M / 180.0

#: Below this cosine the longitude step explodes, so it is clamped. It only bites
#: within about half a degree of the poles, where this product has no users and
#: where a longitude grid means nothing anyway.
_MIN_COSINE = 0.01


@dataclass(frozen=True, slots=True)
class TakeoffPoint:
    """One flight's take-off, as the logbook holds it.

    `max_altitude_m` is above the TAKE-OFF point and not above sea level (0062),
    and it travels because it is the one figure of the group that says what kind
    of flying happens there. `pilot_name` is the raw string somebody typed; who
    that is, if anybody, is resolved by the caller.
    """

    lat: float
    lon: float
    flown_on: date
    max_altitude_m: int | None = None
    pilot_name: str | None = None


@dataclass(frozen=True, slots=True)
class KnownPlace:
    """Somewhere this studio already has on a map: a spot, or a saved Location.

    `radius_m` rides with the point instead of being chosen by `repeated_sites`,
    because the two kinds do not share a number and the reason is written in the
    header. A caller that mixed them up would get a silently narrower or wider
    answer, so the number is data.
    """

    lat: float
    lon: float
    radius_m: float


@dataclass(frozen=True, slots=True)
class RepeatedSite:
    """A field this studio takes off from, and everything a sentence needs.

    No verdict, no difficulty, no zone: see the module header. What is here is a
    count, two dates, a centroid and the highest this studio has flown there.
    """

    lat: float
    lon: float
    flights: int
    days: int
    first_flown_on: date
    last_flown_on: date
    max_altitude_m: int | None
    #: The raw `pilot_name` that signed most of the take-offs here, or `None` when
    #: none of them was signed. Ties are broken by the name, so the answer does
    #: not depend on the order the rows came back in.
    top_pilot_name: str | None

    @property
    def key(self) -> str:
        """The `dedupe_key` of the notice this group produces."""
        return site_key(self.lat, self.lon)


def snap_to_grid(lat: float, lon: float, *, grid_m: float = KEY_GRID_M) -> tuple[float, float]:
    """The centroid moved onto the ~50 m grid the key is built from.

    The longitude step is divided by the cosine of the latitude so a cell is
    roughly square on the ground: without it, a cell at 43° north would be 50 m
    tall and 37 m wide, and a group drifting east-west would change key sooner
    than one drifting north-south.
    """
    step_lat = grid_m / _METRES_PER_DEGREE
    snapped_lat = round(lat / step_lat) * step_lat
    step_lon = step_lat / max(math.cos(math.radians(snapped_lat)), _MIN_COSINE)
    snapped_lon = round(lon / step_lon) * step_lon
    return round(snapped_lat, 5), round(snapped_lon, 5)


def site_key(lat: float, lon: float) -> str:
    """`spot_suggestion:43.46963:-3.76573`, the `dedupe_key` of one field.

    It carries the point rather than a hash of it on purpose: `key_point` below
    reads it back, so the strip on the screen can match a group it has just
    computed against a notice written a week ago even if one more flight moved the
    centroid a few metres. A hash would only match an identical centroid, which is
    the thing that does not survive a new flight.
    """
    snapped_lat, snapped_lon = snap_to_grid(lat, lon)
    return f"{KEY_PREFIX}:{snapped_lat:.5f}:{snapped_lon:.5f}"


def key_point(key: str) -> tuple[float, float] | None:
    """The point a key names, or `None` when the string is not one of ours.

    `None` and never an exception: what is parsed here is a `dedupe_key` written
    by an earlier version of this code, or typed into a URL by somebody, and a row
    we do not recognise is simply not one of these suggestions.
    """
    parts = key.split(":")
    if len(parts) != 3 or parts[0] != KEY_PREFIX:
        return None
    try:
        lat, lon = float(parts[1]), float(parts[2])
    except ValueError:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def is_site_key(key: str) -> bool:
    """Whether a `dedupe_key` belongs to this family at all."""
    return key_point(key) is not None


@dataclass
class _Group:
    """A cluster being built. Mutable on purpose; nothing outside sees it."""

    points: list[TakeoffPoint]

    @property
    def lat(self) -> float:
        return sum(point.lat for point in self.points) / len(self.points)

    @property
    def lon(self) -> float:
        return sum(point.lon for point in self.points) / len(self.points)

    def would_still_fit(self, point: TakeoffPoint, radius_m: float) -> bool:
        """Whether the group is still one circle of `radius_m` with this point in.

        **The test is on the group AFTER the point, not on the distance to the
        centroid before it**, and that difference is the whole robustness of this
        module. Measuring against the centroid as it stands makes the answer depend
        on which end of the field the first flight was: with take-offs at -100 m, 0
        and +100 m the first point opens the group at its edge, the centroid is
        still at -50 when the third arrives, and a perfectly ordinary 200 m field
        splits into two groups of two and one — i.e. into no suggestion at all,
        silently. Asking whether the WHOLE group still fits gives the same answer
        whatever order the points came in, and it bounds the group at twice
        `radius_m` across rather than letting a line of points chain across a
        beach.
        """
        candidate = [*self.points, point]
        lat = sum(each.lat for each in candidate) / len(candidate)
        lon = sum(each.lon for each in candidate) / len(candidate)
        return all(haversine_m(each.lat, each.lon, lat, lon) <= radius_m for each in candidate)


def _usable(point: TakeoffPoint) -> bool:
    """A fix at exactly (0, 0) is NOT a position.

    It is the samples before the GPS locked, and `routes/logbook.py`,
    `flightlog.py` and `routes/replay.py` all drop it for the same reason: taken
    as good it puts the take-off in the Gulf of Guinea, and three flights of a
    studio that all failed to get a fix would be offered as a place to fly from.
    """
    if point.lat == 0.0 and point.lon == 0.0:
        return False
    return -90.0 <= point.lat <= 90.0 and -180.0 <= point.lon <= 180.0


def _cluster(points: list[TakeoffPoint], radius_m: float) -> list[_Group]:
    """Each point joins the first group that still fits in one circle with it in.

    Not k-means and not single linkage: what is being answered is «is this the
    same field», the answer is a fixed distance, and the alternatives need either
    a parameter nobody can defend (how many fields does this studio have?) or
    accept a chain of points 140 m apart running for kilometres along a beach.
    See `_Group.would_still_fit` for why the test is on the group and not on the
    distance to the centroid.

    **The input is sorted first**, by date and then by position, so the answer is
    the data's and not the database's row order. Two fields nearer to each other
    than `twice radius_m` do end up as one group with its centre between them —
    that is the price of a single distance, and it is the recoverable direction:
    the person sees the point on a map before saving and drags it, whereas a field
    split into two under-threshold halves is offered as nothing at all and says
    nothing about why.
    """
    groups: list[_Group] = []
    for point in sorted(points, key=lambda p: (p.flown_on, p.lat, p.lon)):
        for group in groups:
            if group.would_still_fit(point, radius_m):
                group.points.append(point)
                break
        else:
            groups.append(_Group([point]))
    return groups


def _top_pilot(points: list[TakeoffPoint]) -> str | None:
    """Whoever signed most of the take-offs here, by the raw name on the flight.

    Ties go to the name that sorts first so the answer cannot depend on row order,
    and a group nobody signed answers `None` — which the caller turns into «tell
    the studio's owner», never into a name it made up.
    """
    counted: dict[str, int] = {}
    for point in points:
        name = (point.pilot_name or "").strip()
        if name:
            counted[name] = counted.get(name, 0) + 1
    if not counted:
        return None
    return min(counted.items(), key=lambda pair: (-pair[1], pair[0]))[0]


def _is_known(group: _Group, known: list[KnownPlace]) -> bool:
    return any(
        haversine_m(group.lat, group.lon, place.lat, place.lon) <= place.radius_m for place in known
    )


def repeated_sites(
    points: list[TakeoffPoint],
    *,
    known: list[KnownPlace] | None = None,
    radius_m: float = CLUSTER_RADIUS_M,
    min_flights: int = MIN_FLIGHTS,
    min_days: int = MIN_DAYS,
) -> list[RepeatedSite]:
    """The fields this studio flies from that are not on any map yet.

    In: every take-off point of the window, and everywhere the studio already has
    something (published spots near by, its own spots, its own Locations), each
    with the radius its kind is compared at.

    Out: the groups that met both thresholds and are not already covered, most
    flown first. An empty list is the normal answer for most studios and it is
    not a failure — the screen says so in as many words.

    **The «already covered» filter runs LAST, after the thresholds**, and the
    order is load-bearing: filtering points near a known place first would let the
    remainder of a field that already has a spot form a second, smaller group a
    few hundred metres away and be offered as a new place.
    """
    usable = [point for point in points if _usable(point)]
    groups = _cluster(usable, radius_m)
    covered = known or []

    found: list[RepeatedSite] = []
    for group in groups:
        days = {point.flown_on for point in group.points}
        if len(group.points) < min_flights or len(days) < min_days:
            continue
        if _is_known(group, covered):
            continue
        heights = [
            point.max_altitude_m for point in group.points if point.max_altitude_m is not None
        ]
        found.append(
            RepeatedSite(
                lat=round(group.lat, 6),
                lon=round(group.lon, 6),
                flights=len(group.points),
                days=len(days),
                first_flown_on=min(days),
                last_flown_on=max(days),
                max_altitude_m=max(heights) if heights else None,
                top_pilot_name=_top_pilot(group.points),
            )
        )
    # Most flown first, then most recent, then the key: a stable order, so the
    # strip on the screen does not shuffle between two loads that read the same
    # rows.
    found.sort(key=lambda site: (-site.flights, -site.last_flown_on.toordinal(), site.key))
    return found
