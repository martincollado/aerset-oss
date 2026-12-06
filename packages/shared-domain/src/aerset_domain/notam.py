# SPDX-License-Identifier: AGPL-3.0-or-later
"""Can this NOTAM be ruled out for this flight?

Pure and deterministic, like the permit engine and `flight_conditions`: no I/O,
no clock reads, no network. It takes what ENAIRE published about one NOTAM and
what the operator planned, and answers one narrow question — is there a reason,
from the published structured fields alone, to say this NOTAM cannot touch this
flight?

WHY IT EXISTS. A drone point in Spain typically returns four or five NOTAMs, and
until now they were filtered only by whether the shoot's DATE fell inside the
validity period. Most of them are areas segregated for OTHER unmanned activity,
valid for three months, active `0800-2100` daily, capped at 120 m AGL. A shoot
at 22:30 sees the whole list anyway. That is noise, and noise is what makes an
operator stop reading the list at all — which is the failure mode this whole
section exists to prevent.

WHY IT REFUSES TO INTERPRET. Item D and the Q-code are a notation, not data. A
naive parser reads `SR-SS` as a time range, or `MON-FRI 0800-1600` as
`0800-1600`, and the cost of being wrong here is telling somebody a flight is
clear when it is not. So this module parses ONLY shapes that are unambiguous,
and everything else comes back `UNKNOWN`, which the caller must treat exactly as
`APPLIES`. There is one direction of error this is allowed to make, and it is
keeping a NOTAM that did not matter.

TIMES ARE UTC, AND THAT IS THE TRAP. ICAO items B), C) and D) are UTC by
definition, and ENAIRE's payload confirms it: the raw `itemBIcaro` (`2606040800`)
matches `itemBstr` (`04/06/2026 08:00:00`) character for character. The shoot's
hours are local, and in August that is a two-hour gap in the dangerous
direction — 22:30 local is 20:30 UTC, still inside a NOTAM active `0800-2100`.
This module therefore refuses to accept a wall-clock time: the caller hands it
timezone-aware instants and owns the conversion.

HEIGHTS: ITEM F/G, NEVER THE Q-LINE NUMBERS. `LOWER_VAL` / `UPPER_VAL` are the
Q-line limits in hundreds of feet, rounded outward, and they carry no vertical
reference at all. A NOTAM whose item G reads `00100M AGL` (328 ft) is published
as `UPPER_VAL: 400`. Using them as metres — which is what a plain reading
invites — inflates every ceiling by a factor of three. Items F and G carry both
the unit and the reference, so those are what this module reads.

ONLY THE FLOOR CAN RULE A NOTAM OUT. The aircraft lifts off from the surface, so
it occupies the whole column from the ground to its ceiling. A NOTAM's own upper
limit therefore can never exclude it — only a floor above the flight's maximum
height can. And that floor is comparable only when it is referenced to the
ground (`GND`, `SFC`, `... AGL`). An AMSL or flight-level floor needs the terrain
elevation, which we do not have; `_zone_applies` already set that precedent for
UAS zones and this follows it rather than converting with a guessed ground
level. In practice every UAS NOTAM observed carries a GND/SFC floor, so the cost
of that strictness is small — and where it does bite, it bites by showing more.

WHO IS READING IS NONE OF THIS MODULE'S BUSINESS (issue #226). This used to hand
back Spanish sentences, which made it the one place in the engine layer where a
verdict and a language were welded together — and a translation wave's first
instinct on a file like that is to edit the strings in place. So it hands back
FACTS (`schedule_text`, `floor_text`, `floor_m`, `flight_m`) and the KEY of each
reason (`NotamReason`), and `notam_notes.py` composes the words at the edge from
the reader's locale. It is the shape `expiry_sentence` already had one floor up:
one wording, two languages, and the facts are what travel.

The frontier is mechanical rather than a promise: this module is listed in
`test_i18n_frontier.py::NORMATIVE_SURFACES`, so it cannot import a message
catalogue at all. A verdict that changed with the reader's language would be a
verdict about a country nobody chose.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

# Item D shapes this module accepts, and nothing else. One or more `HHMM-HHMM`
# tokens separated by whitespace, commas or `AND` — every token must match or
# the whole item is treated as not understood. This deliberately rejects day
# lists (`MON-FRI 0800-1600`), date ranges (`JUL 01-15 0800-1600`), `H24`, and
# anything anchored to sunrise/sunset (`SR-SS`, `SR MINUS30-SS PLUS30`), all of
# which occur in real NOTAMs and none of which this module claims to understand.
_DAILY_WINDOW = re.compile(r"^([01]\d|2[0-3])([0-5]\d)-(?:([01]\d|2[0-3])([0-5]\d)|(24)(00))$")
_SCHEDULE_SEPARATOR = re.compile(r"[\s,]+|\bAND\b")

# Item F/G shapes. `GND` and `SFC` both mean the surface. A bare number with no
# unit is NOT accepted: item F/G always carry one, and inventing a default is
# how a 400 becomes 400 metres.
_LEVEL_WITH_UNIT = re.compile(r"^(\d+)\s*(M|FT)\s*(AGL|AMSL|MSL|GND|SFC)?$")
_FLIGHT_LEVEL = re.compile(r"^FL\s*\d+$")

FEET_TO_METRES = 0.3048

MINUTES_PER_DAY = 24 * 60


class Verdict(StrEnum):
    """One dimension of the comparison.

    `UNKNOWN` is not a third state the caller may round down: it means the
    published data did not let us decide, and it must be handled exactly like
    `APPLIES`. It exists separately only so the UI can say WHY the NOTAM is
    still on the list.
    """

    APPLIES = "APPLIES"
    OUTSIDE = "OUTSIDE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class NotamRecord:
    """One NOTAM as ENAIRE published it, with nothing interpreted yet.

    `valid_from` / `valid_to` are timezone-aware instants (UTC). `schedule` is
    item D verbatim, `lower_text` / `upper_text` are items F and G verbatim. Any
    field may be None — a NOTAM missing the field we would have filtered on is
    a NOTAM we keep.
    """

    notam_id: str | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    schedule: str | None = None
    lower_text: str | None = None
    upper_text: str | None = None


@dataclass(frozen=True)
class FlightWindow:
    """The planned flight, already converted to UTC by the caller.

    `start` and `end` must be timezone-aware; a naive datetime is rejected
    rather than assumed to be UTC, because assuming is exactly the two-hour
    mistake this module is written to avoid. When the shoot has no hours set,
    the caller passes the whole local day and the schedule check will keep
    almost everything, which is the correct outcome for "we do not know when".

    `max_height_m_agl` is the shoot's planned ceiling above ground level. None
    means no height is planned yet, and no NOTAM can then be ruled out on
    height.
    """

    start: datetime
    end: datetime
    max_height_m_agl: float | None = None

    def __post_init__(self) -> None:
        if self.start.tzinfo is None or self.end.tzinfo is None:
            raise ValueError("FlightWindow needs timezone-aware instants")
        if self.end < self.start:
            raise ValueError("FlightWindow ends before it starts")


class NotamReason(StrEnum):
    """WHY a dimension answered what it answered — the key, never the sentence.

    Seven of them, because there are seven things this module can say about a
    NOTAM and no more. Three come out of the validity period, two out of item D
    and two out of the floor, which is exactly the shape of the three functions
    below.

    **They are an ENUM and not loose strings for the reason `Factor` is one**:
    it makes the vocabulary enumerable, so `test_notam_notes.py` can cross these
    seven against the catalogue in both directions and go red, instead of a
    reason quietly rendering as nothing. A key with no sentence behind it is the
    failure this whole refactor exists to make impossible.

    They are also NOT on the wire. What the payload carries is the composed
    `notes`, exactly as it did before — the browser joins nothing on these, so
    unlike `flight_conditions.Factor` there is no lookup table downstream that a
    rename would silently blank.
    """

    #: Item B or C missing: we do not know when this NOTAM is in force.
    PERIOD_INCOMPLETE = "period_incomplete"
    #: The flight lands before the NOTAM comes into force.
    PERIOD_BEFORE = "period_before"
    #: The NOTAM lapses before the flight starts.
    PERIOD_AFTER = "period_after"
    #: An item D in a shape this module does not claim to read.
    SCHEDULE_UNREADABLE = "schedule_unreadable"
    #: The flight's hours fall outside every daily window item D declares.
    SCHEDULE_OUTSIDE = "schedule_outside"
    #: Item F is missing, unreadable, or referenced to something not the ground.
    FLOOR_UNREFERENCED = "floor_unreferenced"
    #: The NOTAM's floor is above the flight's planned ceiling.
    FLOOR_ABOVE_FLIGHT = "floor_above_flight"


@dataclass(frozen=True)
class NotamRelevance:
    """Why this NOTAM is on the list, or why it is not — as FACTS and KEYS.

    `applies` is the only field a caller may branch on for visibility, and it is
    true unless some dimension came back `OUTSIDE`.

    `reasons` names WHY, in the order the three dimensions are judged, and the
    four fields beside it are the numbers and the verbatim strings those reasons
    talk about. Nothing here is a sentence: an operator who cannot see why
    something was set aside has no way to disagree with us — and on this data
    they must always be able to — but the words that say so belong to whoever
    knows which language is being read. See `notam_notes.py`.

    A reason describes THIS NOTAM. When the reason we could not decide is that
    the caller had nothing to compare against — no planned height — the verdict
    is still `UNKNOWN` and there is NO reason, because a line repeated
    identically on every row is a caption for the list, not an annotation on a
    row. That asymmetry is why `height` can be `UNKNOWN` with `reasons` empty.

    The facts travel whether or not a reason mentions them, which is the point of
    calling them facts: `floor_m` is what item F parsed to on a NOTAM that
    applies perfectly well, and a caller that wants to show it does not have to
    parse item F again.
    """

    applies: bool
    period: Verdict
    schedule: Verdict
    height: Verdict
    #: Keys, in period → schedule → height order. Empty means nothing to say.
    reasons: tuple[NotamReason, ...] = ()
    #: Item D verbatim, stripped. None when the NOTAM declares no schedule.
    schedule_text: str | None = None
    #: Item F verbatim, stripped. None when the NOTAM declares no lower limit —
    #: which is a different fact from an item F we could not read, and the two
    #: are told apart by `floor_m` being None with `floor_text` set.
    floor_text: str | None = None
    #: Item F as metres above ground, or None when not comparable at all.
    floor_m: float | None = None
    #: The flight's planned ceiling in metres AGL, or None when none is planned.
    flight_m: float | None = None


def parse_daily_windows(item_d: str | None) -> tuple[tuple[int, int], ...] | None:
    """Item D as minutes-from-midnight UTC ranges, or None when not understood.

    None and `()` are different answers. None means "this is a schedule we do
    not read" and the caller must keep the NOTAM. An empty tuple is never
    returned: an item D that parses to nothing is an item D we did not parse.

    A window whose end is before its start crosses midnight (`2200-0600`) and is
    returned as two ranges, because a NOTAM that runs into the small hours is
    active on both sides of the date line. `2400` is accepted as end-of-day.
    """
    if item_d is None:
        return None
    tokens = [t for t in _SCHEDULE_SEPARATOR.split(item_d.strip().upper()) if t]
    if not tokens:
        return None

    out: list[tuple[int, int]] = []
    for token in tokens:
        m = _DAILY_WINDOW.match(token)
        if not m:
            return None  # one token we do not understand disqualifies the whole item
        start = int(m.group(1)) * 60 + int(m.group(2))
        end_h, end_m = (m.group(3), m.group(4)) if m.group(3) else (m.group(5), m.group(6))
        end = int(end_h) * 60 + int(end_m)
        if end == start:
            return None  # a zero-length daily window is not a shape we claim to read
        if end < start:
            out.append((start, MINUTES_PER_DAY))
            out.append((0, end))
        else:
            out.append((start, end))
    return tuple(out)


def parse_level_m_agl(text: str | None) -> float | None:
    """Item F or G as metres above ground, or None when not comparable.

    None covers three different situations on purpose — missing, unreadable, and
    referenced to something other than the ground — because the caller does the
    same thing with all three: keep the NOTAM and say the height could not be
    bounded. `FL065`, `1500FT AMSL` and `UNL` all land here: converting them
    needs the terrain elevation under the flight, and guessing it is not an
    option this codebase takes.
    """
    if text is None:
        return None
    value = text.strip().upper()
    if not value:
        return None
    if value in {"GND", "SFC"}:
        return 0.0
    if _FLIGHT_LEVEL.match(value):
        return None  # pressure altitude; needs terrain elevation and QNH
    m = _LEVEL_WITH_UNIT.match(value)
    if not m:
        return None
    reference = m.group(3)
    if reference not in {"AGL", "GND", "SFC"}:
        return None  # AMSL/MSL, or no reference at all: not comparable to an AGL height
    metres = float(m.group(1))
    return metres if m.group(2) == "M" else metres * FEET_TO_METRES


def _period_verdict(
    record: NotamRecord, flight: FlightWindow
) -> tuple[Verdict, NotamReason | None]:
    """Does the flight fall inside the NOTAM's validity period?

    Compared as instants, not dates: a NOTAM ending `31/08/2026 21:00` does not
    cover a flight that lands at 22:00 that night, and the old date-only
    comparison said it did.
    """
    if record.valid_from is None or record.valid_to is None:
        return Verdict.UNKNOWN, NotamReason.PERIOD_INCOMPLETE
    if flight.end < record.valid_from:
        return Verdict.OUTSIDE, NotamReason.PERIOD_BEFORE
    if flight.start > record.valid_to:
        return Verdict.OUTSIDE, NotamReason.PERIOD_AFTER
    return Verdict.APPLIES, None


def _flight_minutes_by_day(flight: FlightWindow) -> list[tuple[int, int]]:
    """The flight split into per-UTC-day ranges of minutes from midnight.

    Needed because converting local hours to UTC can push a window onto the
    previous or next UTC date, and item D is a daily schedule in UTC. A shoot at
    00:30 local in August is 22:30 UTC the day before.
    """
    start, end = flight.start, flight.end
    out: list[tuple[int, int]] = []
    day = start.date()
    while day <= end.date():
        lo = start.hour * 60 + start.minute if day == start.date() else 0
        hi = end.hour * 60 + end.minute if day == end.date() else MINUTES_PER_DAY
        out.append((lo, hi))
        day = day + timedelta(days=1)
    return out


def _schedule_verdict(
    record: NotamRecord, flight: FlightWindow
) -> tuple[Verdict, NotamReason | None]:
    if record.schedule is None:
        return Verdict.APPLIES, None  # no item D: in force for the whole period
    windows = parse_daily_windows(record.schedule)
    if windows is None:
        return Verdict.UNKNOWN, NotamReason.SCHEDULE_UNREADABLE
    for lo, hi in _flight_minutes_by_day(flight):
        for wlo, whi in windows:
            if lo <= whi and hi >= wlo:
                return Verdict.APPLIES, None
    return Verdict.OUTSIDE, NotamReason.SCHEDULE_OUTSIDE


def _height_verdict(
    floor_m: float | None, flight: FlightWindow
) -> tuple[Verdict, NotamReason | None]:
    """Takes the FLOOR already parsed, and not the record, on purpose.

    `floor_m` is a fact `NotamRelevance` carries whatever this answers, so
    parsing item F inside here would mean parsing it twice and leaving two places
    that could disagree about what `GND` means.
    """
    if flight.max_height_m_agl is None:
        return Verdict.UNKNOWN, None  # nothing to compare against; the caller says so once
    if floor_m is None:
        return Verdict.UNKNOWN, NotamReason.FLOOR_UNREFERENCED
    if flight.max_height_m_agl < floor_m:
        return Verdict.OUTSIDE, NotamReason.FLOOR_ABOVE_FLIGHT
    return Verdict.APPLIES, None


def assess_notam(record: NotamRecord, flight: FlightWindow) -> NotamRelevance:
    """Decide whether this NOTAM stays on the operator's list.

    Three independent dimensions — validity period, daily schedule, vertical
    floor — each of which can only ever rule the NOTAM OUT. `applies` is false
    only when at least one of them says `OUTSIDE`; `UNKNOWN` never removes
    anything. This never returns "the flight is clear": the strongest statement
    it makes is "this particular NOTAM cannot reach this particular flight".

    It returns facts and keys and no words at all (issue #226) — the sentences
    are `notam_notes.py`'s, in whatever language the person reading is owed.
    """
    floor_m = parse_level_m_agl(record.lower_text)

    period, period_reason = _period_verdict(record, flight)
    schedule, schedule_reason = _schedule_verdict(record, flight)
    height, height_reason = _height_verdict(floor_m, flight)

    verdicts = (period, schedule, height)
    applies = Verdict.OUTSIDE not in verdicts
    reasons = tuple(r for r in (period_reason, schedule_reason, height_reason) if r is not None)
    return NotamRelevance(
        applies=applies,
        period=period,
        schedule=schedule,
        height=height,
        reasons=reasons,
        # `.strip()` here rather than at the edge: what the sentence quotes is
        # item D and item F verbatim, and where the whitespace is trimmed cannot
        # be a per-language decision.
        schedule_text=record.schedule.strip() if record.schedule is not None else None,
        floor_text=(record.lower_text or "").strip() or None,
        floor_m=floor_m,
        flight_m=flight.max_height_m_agl,
    )
