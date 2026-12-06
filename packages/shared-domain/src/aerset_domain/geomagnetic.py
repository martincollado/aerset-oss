# SPDX-License-Identifier: AGPL-3.0-or-later
"""The planetary Kp index, and the two things this product is allowed to say about it.

Kp is a **planetary** index of geomagnetic activity: one number for the whole
Earth, derived from a network of magnetometer observatories, published every
three hours on a quasi-logarithmic 0-9 scale. It is NOT a function of a
coordinate, and that is the first thing this module exists to keep straight —
issue #240 trap 1. Everything here is pure: the fetch, the cache and the HTTP
model live in `aerset_api.geomagnetic`, because `shared-domain` cannot do I/O.

## The licence, checked before a line of this was written (issue #240, step 0)

Same discipline as MITECO (README ADR-013), Open-Meteo (#182) and OurAirports:
nothing enters this product from a source nobody read the terms of.

NOAA / National Weather Service, https://www.weather.gov/disclaimer, read
2026-09-08: «The information on National Weather Service (NWS) Web pages are in
the public domain, unless specifically noted otherwise, and may be used without
charge for any lawful purpose». The AWS Open Data registry entry for this very
dataset says the same in one line: «NOAA data disseminated through NODD are open
to the public and can be used as desired»
(https://registry.opendata.aws/noaa-space-weather/).

So: **commercial use is allowed, no key, no registration, no fee.** The three
conditions that come with it are not paperwork, and two of them shape the code:

1. **No claim of copyright and no implied endorsement.** NOAA does not endorse
   us, so the number is served as NOAA's observation with NOAA named next to it
   — `ATTRIBUTION` travels inside the response, it is not a footer somebody may
   forget to paint.
2. **Modified content may not be presented as official government material.** So
   nothing here derives, smooths, interpolates or rounds the Kp into a figure of
   ours. `latest_kp` picks a published record and hands it over as published,
   with the instant NOAA stamped on it.
3. The NWS name and visual identifier are trademarks. We print the words «NOAA
   SWPC» as the source of a datum, which is attribution, and no logo is used.

## What this product does NOT say about Kp, and why (issue #240 trap 3)

**There is no go / no-go here, and there is no severity.** The honest position is
the one the issue states: at Spanish latitudes the degradation of consumer GNSS
shows up at high Kp, and *we have not measured the threshold*. A traffic light
needs a number in front of it and we do not have one, so `assess()` in
`flight_conditions.py` never sees this value and nothing here returns a verdict.

It is the same rule `flightlog.py` applies to height above sea level: «a figure
that looks aeronautical without being one is worse than not giving it». What is
given instead is the measurement, the scale it belongs to, and — in the web
copy — what that rung of the scale means, which is NOAA's own published wording
and not an opinion of ours about anybody's flight.

`storm_scale` below is therefore a LOOKUP of NOAA's published G-scale, not a
judgement: the mapping is theirs, the boundaries are theirs, and a Kp under 5
returns `None` because NOAA's scale simply does not start below there — not
because we decided it is safe.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime

#: The 3-hourly planetary Kp product. Deliberately NOT `planetary_k_index_1m`,
#: which serves the ESTIMATED Kp recomputed every minute: that one is a
#: provisional figure that moves under the reader, and a page refreshed twice in
#: five minutes would show two different «current» values with no explanation.
#: Kp is defined on the three-hour interval and this endpoint is the one that
#: publishes it as such.
SOURCE_URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json"

#: Where a human reads the terms quoted in the module docstring. Kept as data,
#: not only as prose, so the next source review has the link it needs.
LICENCE_URL = "https://www.weather.gov/disclaimer"

#: Named in the response itself, the way `geo.py` names MITECO and Open-Meteo.
#: The attribution is COPY and is therefore Spanish, like the other two.
ATTRIBUTION = "Índice Kp: NOAA SWPC"

#: The day somebody read the licence and the payload shape against the live
#: endpoint, in the discipline of migration 0064 and `volmet.py`.
REVIEWED_AT = date(2026, 9, 8)

#: The published scale's ends. A value outside them is not a quiet day, it is a
#: payload this module does not understand — see `latest_kp`.
KP_MIN, KP_MAX = 0.0, 9.0

#: NOAA's own geomagnetic storm scale, as its lower Kp bound. Reproduced, not
#: invented: https://www.swpc.noaa.gov/noaa-scales-explanation. Ordered high
#: first so the first match wins.
_STORM_SCALE: tuple[tuple[float, str], ...] = (
    (9.0, "G5"),
    (8.0, "G4"),
    (7.0, "G3"),
    (6.0, "G2"),
    (5.0, "G1"),
)


def storm_scale(kp: float) -> str | None:
    """NOAA's G rung for this Kp, or `None` below the scale's first rung.

    `None` means «NOAA's storm scale does not start here», which is a statement
    about the scale. It is NOT «conditions are fine» and no caller may render it
    as one — the web copy says «sin tormenta en la escala de NOAA», never «se
    puede volar».
    """
    for floor, label in _STORM_SCALE:
        if kp >= floor:
            return label
    return None


def latest_kp(records: Iterable[Mapping[str, object]]) -> tuple[float, datetime] | None:
    """The most recently observed record of the NOAA product, or `None`.

    `None` is returned for every payload this function cannot stand behind — an
    empty series, a record with no usable `Kp`, a value off the 0-9 scale, a
    timestamp that does not parse. **It never falls back to zero**, and that is
    the point rather than defensive habit: zero is the quietest reading the scale
    has, so a parse failure that returned it would publish «actividad
    geomagnética nula» on the strength of a broken response. Issue #240 says it
    in one line — jamás inventes un Kp ni devuelvas 0.

    The series is not assumed to be sorted: the maximum by timestamp is taken.
    NOAA does publish it in order today, and relying on that would make the
    correctness of a displayed figure depend on an ordering nobody promised.
    """
    best: tuple[float, datetime] | None = None
    for record in records:
        raw_kp = record.get("Kp", record.get("kp_index"))
        raw_time = record.get("time_tag")
        if raw_kp is None or not isinstance(raw_time, str):
            continue
        try:
            kp = float(raw_kp)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        except TypeError, ValueError:
            continue
        if not (KP_MIN <= kp <= KP_MAX):
            continue
        try:
            # NOAA stamps UTC without saying so ("2026-09-08T06:00:00"). The
            # timezone is attached here rather than left naive: this instant is
            # rendered in a browser in Spanish local time, and a naive datetime
            # would be read as local and shift the reading by two hours in
            # summer — a three-hour index displayed two hours wrong is a
            # different interval.
            observed = datetime.fromisoformat(raw_time)
        except ValueError:
            continue
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=UTC)
        if best is None or observed > best[1]:
            best = (kp, observed)
    return best
