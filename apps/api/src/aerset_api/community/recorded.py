# SPDX-License-Identifier: AGPL-3.0-or-later
"""A walk recorded on the phone, turned into the GPX the upload route already takes.

Wave **69**. Until today the approach track of a spot could only arrive as a GPX
FILE, and the sheet told people to go and record it with somebody else's app.
The phone records it now, and what it sends is not a file: it is a list of fixes.

## The server composes the GPX, and that is the decision

The alternative —the phone builds the XML and posts it to
`POST /v1/spots/{id}/tracks`— was rejected for a reason that has nothing to do
with convenience: the moment a client we do not ship writes the file, the FORMAT
becomes part of the contract, and every version of the app in somebody's pocket
is a GPX writer we cannot fix. Composing here means the phone sends what it
measured (coordinates, instants, accuracy) and the shape of the file stays ours.
Concretely, this is what it bought on day one: the accuracy figure, which is
what a GPX has no room for and what decides which fixes are worth keeping.

## And it composes it with the SAME writer, then walks the SAME path

`aerset_domain.gpx.write_gpx` is the one GPX serializer in this repository —
the flight export moved out of its own copy for this (`gpx.py`'s header) — and
the bytes it returns are handed to `parse_gpx` exactly as an uploaded file's are:
same size cap, same point cap, same polyline, same distance, same storage key,
same row, same points award. A recorded track is not a second kind of track, and
nothing downstream can tell it from an uploaded one.

## A pause is a `<trkseg>`, and that is what stops the drive being «walked»

The recorder splits the walk into LEGS: somebody records from the car, pauses at
the gate, drives to the trailhead, resumes. The first shape of this body was one
flat list of fixes, and the cost was measurable — the distance was summed
straight through the gap, so twelve kilometres of driving were printed as part of
an approach somebody plans their afternoon against.

So each fix carries the `leg` it belongs to and the composed file gets **one
`<trkseg>` per leg**, which is not an invention: a GPX track holds several
segments precisely to say «the recorder was off between these two points», and
every reader already draws them as separate strokes. What follows from it:

- the DISTANCE is summed within legs and never across the gap between two
  (`community/tracks.py::parse_gpx`, which reads the composed file exactly as it
  reads an uploaded one, so an uploaded multi-segment GPX gets the same treatment
  and always should have);
- the POLYLINE stays the whole route concatenated — it is one line on a static
  map and a gap drawn straight is what a reader already understands;
- a leg left with fewer than two points (the accuracy drop can empty one) adds
  nothing to the distance and is STILL WRITTEN, because a stretch whose fixes
  were all unusable is not a stretch nobody walked.

A body with no `leg` at all is one leg, so the shape that shipped first still
validates and still means what it meant.

## The ceilings are the ones that were already there, and none of them moved

`MAX_POINTS` (20.000) and `MAX_BYTES` (5 MB) are `community.tracks`'s, imported
and not re-typed. What is new is only what happens when a RECORDING hits the
point cap: a file that is too long is refused, because somebody exported the
wrong thing and can export it again — but a recording cannot be recorded again,
the walk is over. So it is **decimated uniformly to the cap** and the answer says
`decimated: true`. The bytes cap is not checked here at all: it is checked where
it always was, by `parse_gpx`, on the composed file.

## What is dropped and what is refused, and why they are not the same list

- **A fix with an accuracy worse than `MAX_ACCURACY_M` is DROPPED.** A phone
  under tree cover reports 300 m of error and a position tens of metres off the
  path; a route drawn through those is a route that sends the next person into
  the trees. It is not a refusal because the rest of the walk is good, and the
  answer says how many went (`dropped_low_accuracy`) rather than throwing away
  the whole recording over the stretch under the pines.
- **A fix at exactly (0, 0) is DROPPED SILENTLY**, which is the rule
  `flightlog.py`, `djilog.py` and `routes/replay.py` already write three times:
  those are the samples before the GPS locked, and taken as good they send the
  trace to Null Island and turn a 400 m walk into a 5.000 km one. It is silent
  here for the same reason it is silent there — nobody can act on it, and the
  leading unlocked samples are normal.
- **A recording where NOTHING is located is refused** (`recorded_track.no_fix`),
  and that key exists because of the DJI lesson of 2026-09-09: a record with
  samples and not one position read clean, reached a proposal and blew up on the
  `CHECK` at the far end. Here the far end is a polyline of Null Island drawn on
  a public map.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise

from aerset_api.community.tracks import MAX_POINTS, MIN_POINTS
from aerset_domain.errors import Coded
from aerset_domain.geotrack import decimate
from aerset_domain.gpx import Point, instant, write_gpx
from aerset_domain.language import Locale
from aerset_domain.messages import recorded_track_label, refusal

__all__ = [
    "MAX_ACCURACY_M",
    "MAX_NAME",
    "MAX_SPAN",
    "ComposedTrack",
    "InvalidRecordedTrack",
    "RecordedFix",
    "Recording",
    "compose",
]

#: A fix worse than this is not used to draw anything. A hundred metres is the
#: width of the field the route is supposed to cross: at 300 m of reported error
#: the position is not a worse version of where somebody was, it is somewhere
#: else. It is a DROP and never a refusal — see the module header.
MAX_ACCURACY_M = 100.0

#: An approach is a walk from where one parks to the take-off point. A recording
#: spanning more than a day is a phone somebody left recording, and the shape it
#: would draw is a day of their life rather than a route.
MAX_SPAN = timedelta(days=1)

#: The same 120 characters `parse_gpx` already trims a `<name>` to, so a name
#: typed on the phone and a name read out of an uploaded file cannot end up with
#: two different lengths in one column.
MAX_NAME = 120

#: What the composed file calls itself. Only its SUFFIX ever survives —
#: `build_community_key` keeps the extension and throws the stem away — so this
#: is `upload_track`'s own fallback, and the key of a recorded track is therefore
#: indistinguishable from the key of an uploaded one.
FILENAME = "track.gpx"

#: The one sentence inside the file that is not somebody's words. English and
#: fixed, for `flight_export`'s reason: a `<desc>` is part of the file's
#: STRUCTURE and not copy, and one that moved with an account setting would make
#: two exports of one track differ for no reason a reader could see.
DESCRIPTION = "Approach track recorded on a phone. Elevation as the device reported it."


class InvalidRecordedTrack(Coded):
    """A recording that cannot become a track (family `recorded_track`).

    A family APART from `track`, and not a widening of it, by the rule
    `refusals.py` writes at each class: `InvalidGpx` refuses a FILE somebody
    exported —a DTD, an unreadable XML, a root that is not `<gpx>`— and this one
    refuses a RECORDING, of which no file exists anywhere. The way out differs in
    every case (export it again against record it again), and the two are read on
    different screens.

    Like `InvalidGpx` it carries a stable key beside a sentence already worded in
    the reader's language, and the route re-throws it as
    `ValidationFailed(str(e))`.
    """


@dataclass(frozen=True, slots=True)
class RecordedFix:
    """One position the phone reported, with the two things a GPX cannot carry.

    `accuracy_m` is the horizontal error the device declares, and it is the whole
    reason this route exists rather than the phone writing the file itself.
    `None` means the device did not say — which is trusted rather than assumed to
    be bad: an old handset that reports no accuracy would otherwise have every
    one of its fixes dropped and be told its recording is unusable.

    `leg` is which stretch of the walk the fix belongs to; see `compose`.
    """

    lat: float
    lon: float
    ele_m: float | None
    at: datetime
    accuracy_m: float | None
    leg: int = 0


@dataclass(frozen=True, slots=True)
class Recording:
    """What the phone sends: when it started, when it stopped, and what it saw."""

    name: str | None
    started_at: datetime
    ended_at: datetime
    fixes: list[RecordedFix]


@dataclass(frozen=True, slots=True)
class ComposedTrack:
    """The file, plus the two things that happened to the recording on the way."""

    gpx: bytes
    name: str
    decimated: bool
    dropped_low_accuracy: int


def _located(fix: RecordedFix) -> bool:
    return bool(fix.lat or fix.lon)


def _default_name(started_at: datetime, locale: Locale) -> str:
    return recorded_track_label(
        "recorded_track.default_name", locale, date=started_at.date().isoformat()
    )


def compose(recording: Recording, *, locale: Locale) -> ComposedTrack:
    """The recording as a GPX, or the reason it is not one.

    The order of what follows is deliberate. The STRUCTURAL refusals come first,
    over the raw list, because they are about the recording as a whole and their
    sentences must not be changed by anything this function threw away; the drops
    come after, and only then is what survives counted. A recording refused for
    having too few points has too few points, and never «too few after we
    discarded some without telling you».
    """
    fixes = recording.fixes

    if len(fixes) < MIN_POINTS:
        raise InvalidRecordedTrack(
            refusal("recorded_track.not_enough_points", locale, min=MIN_POINTS),
            code="recorded_track.not_enough_points",
        )

    if any(not (-90.0 <= f.lat <= 90.0) or not (-180.0 <= f.lon <= 180.0) for f in fixes):
        raise InvalidRecordedTrack(
            refusal("recorded_track.coordinates_out_of_range", locale),
            code="recorded_track.coordinates_out_of_range",
        )

    # The two declared instants belong to the same sequence as the fixes, so
    # `ended_at` before `started_at` is the same failure as a clock that jumped
    # mid-walk and is answered by the same sentence. Non-DECREASING and not
    # strictly increasing: a phone sampling fast writes two fixes in one
    # millisecond, and refusing that would refuse a perfectly good recording.
    moments = [recording.started_at, *(f.at for f in fixes), recording.ended_at]
    if any(b < a for a, b in pairwise(moments)):
        raise InvalidRecordedTrack(
            refusal("recorded_track.time_goes_backwards", locale),
            code="recorded_track.time_goes_backwards",
        )

    # The legs are one sequence too, and a decreasing one is a body nobody could
    # have recorded: the phone opens a new leg on «reanudar» and never goes back
    # to a closed one. **Its own key and not `time_goes_backwards`**, although
    # both say «this list is not in order»: that one is about the CLOCK and its
    # sentence tells somebody not to change the phone's time, which is advice
    # that cannot fix this and would send them looking at the wrong thing. This
    # one is a client that assembled the body wrong, and the only way out is a
    # newer app — see the catalogue entry, which says exactly that and does not
    # ask for the walk to be done again.
    if any(b.leg < a.leg for a, b in pairwise(fixes)):
        raise InvalidRecordedTrack(
            refusal("recorded_track.legs_out_of_order", locale),
            code="recorded_track.legs_out_of_order",
        )

    if moments[-1] - moments[0] > MAX_SPAN:
        raise InvalidRecordedTrack(
            refusal("recorded_track.longer_than_a_day", locale),
            code="recorded_track.longer_than_a_day",
        )

    located = [f for f in fixes if _located(f)]
    if not located:
        raise InvalidRecordedTrack(
            refusal("recorded_track.no_fix", locale), code="recorded_track.no_fix"
        )

    kept = [f for f in located if f.accuracy_m is None or f.accuracy_m <= MAX_ACCURACY_M]
    dropped = len(located) - len(kept)
    if len(kept) < MIN_POINTS:
        raise InvalidRecordedTrack(
            refusal("recorded_track.too_inaccurate", locale, accuracy=round(MAX_ACCURACY_M)),
            code="recorded_track.too_inaccurate",
        )

    decimated = len(kept) > MAX_POINTS
    if decimated:
        kept = decimate(kept, MAX_POINTS)

    name = (recording.name or "").strip()[:MAX_NAME] or _default_name(recording.started_at, locale)
    body = "".join(
        write_gpx(
            title=name,
            description=DESCRIPTION,
            time=instant(recording.started_at),
            track_name=name,
            track_description=DESCRIPTION,
            points=[
                Point(
                    lat=fix.lat,
                    lon=fix.lon,
                    elevation=None if fix.ele_m is None else round(fix.ele_m, 1),
                    time=instant(fix.at),
                    leg=fix.leg,
                )
                for fix in kept
            ],
        )
    )
    return ComposedTrack(
        gpx=body.encode("utf-8"),
        name=name,
        decimated=decimated,
        dropped_low_accuracy=dropped,
    )
