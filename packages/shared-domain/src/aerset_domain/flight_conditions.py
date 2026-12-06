# SPDX-License-Identifier: AGPL-3.0-or-later
"""Are these conditions good for flying?

Pure and deterministic, like the permit engine: no I/O, no clock reads. It takes
the numbers and returns the concerns, each naming the factor, the value and the
threshold it crossed.

WHY IT EXPLAINS ITSELF. A red cross that says "not a good day" is useless: the
pilot cannot tell whether it is the wind, the rain or the light, so they either
ignore it or cancel a flight that was fine. Every concern here carries its own
reason, and the caller shows the reason.

THE THRESHOLDS ARE GENERIC AND OPERATIONAL, NOT LEGAL. They approximate a
typical consumer multirotor. They are NOT this operator's aircraft: a heavy
airframe tolerates far more wind than a sub-250 g one, and the manufacturer's
limit is the one that counts. The only threshold with a regulatory anchor is
visibility, and it is flagged as such. This never returns "you may fly" — the
strongest verdict is "these conditions are outside the generic envelope".
"""

from dataclasses import dataclass
from enum import StrEnum

from aerset_domain.aloft import SHEAR_CAUTION_MS

# Sustained wind, m/s. Most consumer multirotors quote a resistance around
# 10-12 m/s; past that the aircraft holds position by spending battery and the
# footage stops being usable well before the aircraft is in danger.
WIND_CAUTION_MS = 8.0
WIND_LIMIT_MS = 11.0

# Gusts matter more than sustained wind: it is the delta that upsets a gimbal
# and pushes an aircraft off its line.
GUST_CAUTION_MS = 10.0
GUST_LIMIT_MS = 12.0

# Rain. Almost no camera drone is rated for it.
RAIN_CAUTION_PCT = 40
RAIN_LIMIT_PCT = 70

# Visibility, metres. The 5 km figure is not invented: it is the minimum flight
# visibility the STS-02 standard scenario requires. Below that, keeping an
# aircraft in sight — which VLOS demands — stops being realistic.
VISIBILITY_CAUTION_M = 5000
VISIBILITY_LIMIT_M = 1500

# Battery chemistry: cold costs capacity, heat costs headroom.
TEMP_COLD_C = 0.0
TEMP_HOT_C = 40.0


class Severity(StrEnum):
    INFO = "INFO"
    CAUTION = "CAUTION"
    STOP = "STOP"


class Factor(StrEnum):
    """WHICH of the eight things a concern is about. Issue **#226** (six), **#287** (two).

    **The factor is a JOIN KEY, not a caption**, and since 2026-08-24 it is
    spelled like one. `WeatherIcon.astro` looks a glyph up by it (`FACTOR_GLYPH`)
    and two studio screens print it as the heading of a concern, so while the
    values were `Viento` and `Rachas` the vocabulary was a Spanish word doing two
    jobs at once — and the day somebody translated this module by editing the
    strings in place, `FACTOR_GLYPH[factor] ?? null` would have answered `null`
    and the icon would have disappeared with no error anywhere.

    So the values ARE the member names now, and the words moved to the interface
    catalogue (`WeatherMessages.factors`). Two things follow, and they are the
    reason this was one commit and not two:

      - **it is a WIRE change**, so it moved together with the payload, with
        `api.ts`, with `FACTOR_GLYPH` and with the two screens that print it —
        half of that is a heading rendering as `undefined` in production;
      - **what the screen paints in Spanish did not change one letter**. The
        catalogue answers «Viento», «Rachas», «Lluvia», «Visibilidad», «Frío»,
        «Calor», and `test_weather_factor_glyphs.py` holds those six against a
        baseline transcribed from the values this enum used to carry.

    The enum earns its keep the same way it did before: it makes the vocabulary
    ENUMERABLE, so the cross against the browser's map and against the catalogue
    can go red instead of an icon or a heading going missing.
    """

    WIND = "WIND"
    GUSTS = "GUSTS"
    RAIN = "RAIN"
    VISIBILITY = "VISIBILITY"
    COLD = "COLD"
    HEAT = "HEAT"
    #: The wind at the published height that stands for the shoot's ceiling
    #: (issue #287, `aloft.level_for`). Judged against the SAME envelope as the
    #: surface wind — the aircraft's own figure or the generic one — because the
    #: aircraft flies up there: no threshold of its own was invented for it.
    WIND_ALOFT = "WIND_ALOFT"
    #: How much stronger the wind is at that height than at 10 m (issue #287).
    #: Its threshold is OURS and measured, see `aloft.SHEAR_CAUTION_MS`.
    SHEAR = "SHEAR"


class ConcernNote(StrEnum):
    """WHY a concern was raised — the KEY, never the sentence. Issue **#236**.

    This was the last thing in the module that was a Spanish sentence composed in
    the engine. `Factor` moved its six words to the interface catalogue in #226
    and the note beside it did not, with the reason written on the field: unlike
    the factor it is not a join key, nothing downstream reads it but a `<p>`, and
    it interpolates numbers and the aircraft's own name. Those were reasons for
    it to be the LAST bite, never reasons for it to be a frontier — the
    thresholds here are generic and OPERATIONAL, as this module's header says,
    so nothing in these sentences affirms anything about the regulation.

    The shape is the one `notam.NotamReason` and `flight_context.ContextReason`
    already take: the engine answers with facts and a key, and
    `flight_condition_notes.py` composes the words for whoever is looking. It
    makes the vocabulary ENUMERABLE, which is what lets
    `test_flight_condition_notes.py` cross these against the catalogue in both
    directions instead of a concern quietly rendering as its own key.

    **The values are dotted and prefixed `flight_conditions.`**, for the reason
    `ContextReason`'s are: a bare `stop_named` in a log line names no surface.

    **Three keys where the sentence has three shapes, and never one key with a
    hole.** «que aguanta tu Mavic 3 Pro» and «que aguanta un multirrotor típico»
    are not one sentence with a slot: a hole that holds «un multirrotor típico»
    is a hole holding the grammar of one language, which is the finding #236
    wrote down for the six plurals. So the aircraft's own ceiling WITH a name to
    print, the same ceiling with NO name to print, and the generic envelope are
    three sentences and three keys.
    """

    # --- gusts, judged first because the gust is what upsets the aircraft ----
    GUSTS_STOP_NAMED = "flight_conditions.gusts.stop_named"
    GUSTS_STOP_OWN = "flight_conditions.gusts.stop_own"
    GUSTS_STOP_GENERIC = "flight_conditions.gusts.stop_generic"
    GUSTS_CAUTION_OWN = "flight_conditions.gusts.caution_own"
    GUSTS_CAUTION_GENERIC = "flight_conditions.gusts.caution_generic"

    # --- sustained wind -----------------------------------------------------
    WIND_STOP_NAMED = "flight_conditions.wind.stop_named"
    WIND_STOP_OWN = "flight_conditions.wind.stop_own"
    WIND_STOP_GENERIC = "flight_conditions.wind.stop_generic"
    WIND_CAUTION_NAMED = "flight_conditions.wind.caution_named"
    WIND_CAUTION_OWN = "flight_conditions.wind.caution_own"
    WIND_CAUTION_GENERIC = "flight_conditions.wind.caution_generic"

    # --- rain: one pair, because no aircraft figure governs it here ---------
    RAIN_STOP = "flight_conditions.rain.stop"
    RAIN_CAUTION = "flight_conditions.rain.caution"

    # --- visibility: the one threshold with a regulatory anchor -------------
    VISIBILITY_STOP = "flight_conditions.visibility.stop"
    VISIBILITY_CAUTION = "flight_conditions.visibility.caution"

    # --- temperature --------------------------------------------------------
    COLD_NAMED = "flight_conditions.cold.named"
    COLD_OWN = "flight_conditions.cold.own"
    COLD_GENERIC = "flight_conditions.cold.generic"
    HEAT_NAMED = "flight_conditions.heat.named"
    HEAT_OWN = "flight_conditions.heat.own"
    HEAT_GENERIC = "flight_conditions.heat.generic"

    # --- wind at the shoot's height (#287): the surface wind's three shapes --
    WIND_ALOFT_STOP_NAMED = "flight_conditions.wind_aloft.stop_named"
    WIND_ALOFT_STOP_OWN = "flight_conditions.wind_aloft.stop_own"
    WIND_ALOFT_STOP_GENERIC = "flight_conditions.wind_aloft.stop_generic"
    WIND_ALOFT_CAUTION_NAMED = "flight_conditions.wind_aloft.caution_named"
    WIND_ALOFT_CAUTION_OWN = "flight_conditions.wind_aloft.caution_own"
    WIND_ALOFT_CAUTION_GENERIC = "flight_conditions.wind_aloft.caution_generic"

    # --- shear (#287): one rung, never a stop --------------------------------
    SHEAR_CAUTION = "flight_conditions.shear.caution"


@dataclass(frozen=True)
class Concern:
    #: See `Factor`: a KEY the browser joins a glyph and a heading on, never a
    #: caption. `StrEnum`, so what travels is the bare identifier.
    factor: Factor
    severity: Severity
    #: See `ConcernNote`: WHICH sentence says this, as a key. The words are
    #: composed at the edge by `flight_condition_notes.concern_note`, in the
    #: language of whoever asked.
    note: ConcernNote
    #: The figure that crossed, in the unit it was measured in: m/s for wind and
    #: gusts, whole per cent for rain, METRES for visibility — the sentence
    #: prints kilometres and that conversion belongs to the composer, because it
    #: is a matter of how the number reads and not of what was measured — and °C
    #: for both temperatures.
    measured: float
    #: The ceiling this factor is judged against: the aircraft's own published
    #: figure when there is one, the generic envelope when there is not. It is
    #: the STOP threshold even on a CAUTION, because a caution about wind says
    #: how close the conditions are to the ceiling and not to the caution line —
    #: which is the number the sentence quotes.
    #:
    #: `None` for rain and visibility, and that is the shape of those two rather
    #: than a gap: their two rungs are two different constants of this module,
    #: neither of them an aircraft's, and their sentences name them literally.
    limit: float | None = None
    #: The aircraft's own name, when the limit is its own AND there is a name to
    #: print. A shoot with two aircraft has a strictest limit and no single name
    #: — see `_wind_limits`, where conflating the two was a real bug.
    aircraft: str | None = None
    #: Metres above the ground the figure was read at, for the two factors that
    #: are about height (#287). `None` for the rest, which are read at 2 or 10 m
    #: and whose sentences do not name a height.
    height: int | None = None


@dataclass(frozen=True)
class Aircraft:
    """What the manufacturer publishes about the aircraft that is actually flying.

    Every field is optional because most of them are simply not published for
    every model, and a missing limit means "not recorded" — never "no limit".
    When one is absent the generic threshold is used and the message says which
    it used, so nobody mistakes a default for their own datasheet.
    """

    name: str | None = None
    #: Wind resistance in m/s, NOT maximum flight speed.
    max_wind_ms: float | None = None
    temp_min_c: float | None = None
    temp_max_c: float | None = None
    #: Published ingress protection ("IP54"…). None = none published, which for
    #: a camera drone effectively means no rain.
    ip_rating: str | None = None


@dataclass(frozen=True)
class Conditions:
    """Everything known about the moment of the flight. Any field may be None:
    an unknown factor produces no concern rather than a false reassurance."""

    wind_ms: float | None = None
    gusts_ms: float | None = None
    precipitation_probability: int | None = None
    visibility_m: float | None = None
    temperature_c: float | None = None
    #: The aircraft assigned to the shoot. Without it the thresholds stay generic.
    aircraft: Aircraft | None = None
    #: The wind at the published height that stands for the shoot's ceiling, and
    #: that height (issue #287). Both or neither: a wind aloft with no height is
    #: a figure nobody can place, so it is not judged.
    wind_aloft_ms: float | None = None
    aloft_height_m: int | None = None
    #: The shear to judge, when the caller measured it hour by hour. A window is
    #: reduced to its worst values, and the worst shear is the worst HOUR's
    #: difference — not the difference of two maxima that may be hours apart.
    #: `None` means «compute it from the two winds above».
    shear_ms: float | None = None


#: Fraction of the aircraft's own wind limit at which to start warning. Reaching
#: the datasheet figure is not a target to fly at: it is where the manufacturer
#: stops promising the aircraft holds position, and gusts arrive on top of the
#: sustained wind. 75% leaves room for the gust.
OWN_LIMIT_CAUTION = 0.75


def _wind_limits(c: Conditions) -> tuple[float, float, bool, str | None]:
    """(caution, stop, is_own_limit, aircraft name) for sustained wind.

    With a published figure for THIS aircraft the thresholds are its own. Without
    one they stay generic — the point of the whole exercise is that "nada cruza
    los umbrales genéricos" tells a pilot with a 3.4 kg Inspire nothing useful.

    `is_own_limit` and the NAME are separate answers, and conflating them was a
    real bug: a shoot with two drones has a strictest limit but no single name to
    print, and keying the threshold off the name silently fell back to the
    generic envelope — the aircraft's own 8 m/s ceiling was fetched, then
    ignored.
    """
    limit = c.aircraft.max_wind_ms if c.aircraft else None
    if limit is None:
        return WIND_CAUTION_MS, WIND_LIMIT_MS, False, None
    return limit * OWN_LIMIT_CAUTION, limit, True, (c.aircraft.name if c.aircraft else None)


@dataclass(frozen=True)
class WindEnvelope:
    """The STOP limits `assess` judges wind and gusts against, for one aircraft.

    Published so a reader that only NAMES the limit (the live view of #341, whose
    sentence says «por encima del límite de …») reads the same numbers `assess`
    decided with, instead of a second copy of the rule.
    """

    wind_limit_ms: float
    gust_limit_ms: float
    own_limit: bool
    aircraft: str | None


def wind_envelope(aircraft: Aircraft | None) -> WindEnvelope:
    """The limits `assess` uses for wind and gusts with this aircraft (or none)."""
    _caution, wind_stop, own_wind, craft = _wind_limits(Conditions(aircraft=aircraft))
    return WindEnvelope(
        wind_limit_ms=wind_stop,
        gust_limit_ms=wind_stop if own_wind else GUST_LIMIT_MS,
        own_limit=own_wind,
        aircraft=craft,
    )


def assess(c: Conditions) -> list[Concern]:
    """Concerns worth showing, worst first. An empty list means nothing crossed a
    threshold — NOT that the flight is safe."""
    out: list[Concern] = []
    wind_caution, wind_stop, own_wind, craft = _wind_limits(c)
    # Gusts are judged against the same envelope: what a manufacturer publishes is
    # a wind-resistance figure, and a gust that exceeds it exceeds it.
    gust_stop = wind_stop if own_wind else GUST_LIMIT_MS
    gust_caution = wind_stop * OWN_LIMIT_CAUTION if own_wind else GUST_CAUTION_MS

    if c.gusts_ms is not None:
        if c.gusts_ms >= gust_stop:
            out.append(
                Concern(
                    factor=Factor.GUSTS,
                    severity=Severity.STOP,
                    note=(
                        ConcernNote.GUSTS_STOP_NAMED
                        if craft
                        else ConcernNote.GUSTS_STOP_OWN
                        if own_wind
                        else ConcernNote.GUSTS_STOP_GENERIC
                    ),
                    measured=c.gusts_ms,
                    limit=gust_stop,
                    aircraft=craft,
                )
            )
        elif c.gusts_ms >= gust_caution:
            out.append(
                Concern(
                    factor=Factor.GUSTS,
                    severity=Severity.CAUTION,
                    note=(
                        ConcernNote.GUSTS_CAUTION_OWN
                        if own_wind
                        else ConcernNote.GUSTS_CAUTION_GENERIC
                    ),
                    measured=c.gusts_ms,
                    # The STOP ceiling and not `gust_caution`: the share this
                    # sentence quotes is «of its limit», which is the figure the
                    # manufacturer publishes.
                    limit=gust_stop,
                    aircraft=craft,
                )
            )

    if c.wind_ms is not None:
        if c.wind_ms >= wind_stop:
            out.append(
                Concern(
                    factor=Factor.WIND,
                    severity=Severity.STOP,
                    note=(
                        ConcernNote.WIND_STOP_NAMED
                        if craft
                        else ConcernNote.WIND_STOP_OWN
                        if own_wind
                        else ConcernNote.WIND_STOP_GENERIC
                    ),
                    measured=c.wind_ms,
                    limit=wind_stop,
                    aircraft=craft,
                )
            )
        elif c.wind_ms >= wind_caution:
            out.append(
                Concern(
                    factor=Factor.WIND,
                    severity=Severity.CAUTION,
                    note=(
                        ConcernNote.WIND_CAUTION_NAMED
                        if own_wind and craft
                        else ConcernNote.WIND_CAUTION_OWN
                        if own_wind
                        else ConcernNote.WIND_CAUTION_GENERIC
                    ),
                    measured=c.wind_ms,
                    limit=wind_stop,
                    aircraft=craft,
                )
            )

    if c.wind_aloft_ms is not None and c.aloft_height_m is not None:
        # The SAME envelope as the surface wind, on purpose (#287): the aircraft's
        # published resistance is a figure about the air it flies in, and up
        # there is where it flies. Nothing new is invented for the height.
        if c.wind_aloft_ms >= wind_stop:
            out.append(
                Concern(
                    factor=Factor.WIND_ALOFT,
                    severity=Severity.STOP,
                    note=(
                        ConcernNote.WIND_ALOFT_STOP_NAMED
                        if craft
                        else ConcernNote.WIND_ALOFT_STOP_OWN
                        if own_wind
                        else ConcernNote.WIND_ALOFT_STOP_GENERIC
                    ),
                    measured=c.wind_aloft_ms,
                    limit=wind_stop,
                    aircraft=craft,
                    height=c.aloft_height_m,
                )
            )
        elif c.wind_aloft_ms >= wind_caution:
            out.append(
                Concern(
                    factor=Factor.WIND_ALOFT,
                    severity=Severity.CAUTION,
                    note=(
                        ConcernNote.WIND_ALOFT_CAUTION_NAMED
                        if own_wind and craft
                        else ConcernNote.WIND_ALOFT_CAUTION_OWN
                        if own_wind
                        else ConcernNote.WIND_ALOFT_CAUTION_GENERIC
                    ),
                    measured=c.wind_aloft_ms,
                    limit=wind_stop,
                    aircraft=craft,
                    height=c.aloft_height_m,
                )
            )
        # Shear is a CAUTION and only a caution: the stop, if there is one, is
        # the wind at height against the limit just above.
        shear = (
            c.shear_ms
            if c.shear_ms is not None
            else (c.wind_aloft_ms - c.wind_ms if c.wind_ms is not None else None)
        )
        if shear is not None and shear >= SHEAR_CAUTION_MS:
            out.append(
                Concern(
                    factor=Factor.SHEAR,
                    severity=Severity.CAUTION,
                    note=ConcernNote.SHEAR_CAUTION,
                    measured=round(shear, 2),
                    height=c.aloft_height_m,
                )
            )

    if c.precipitation_probability is not None:
        if c.precipitation_probability >= RAIN_LIMIT_PCT:
            out.append(
                Concern(
                    factor=Factor.RAIN,
                    severity=Severity.STOP,
                    note=ConcernNote.RAIN_STOP,
                    measured=float(c.precipitation_probability),
                )
            )
        elif c.precipitation_probability >= RAIN_CAUTION_PCT:
            out.append(
                Concern(
                    factor=Factor.RAIN,
                    severity=Severity.CAUTION,
                    note=ConcernNote.RAIN_CAUTION,
                    measured=float(c.precipitation_probability),
                )
            )

    if c.visibility_m is not None:
        if c.visibility_m < VISIBILITY_LIMIT_M:
            out.append(
                Concern(
                    factor=Factor.VISIBILITY,
                    severity=Severity.STOP,
                    note=ConcernNote.VISIBILITY_STOP,
                    measured=c.visibility_m,
                )
            )
        elif c.visibility_m < VISIBILITY_CAUTION_M:
            out.append(
                Concern(
                    factor=Factor.VISIBILITY,
                    severity=Severity.CAUTION,
                    note=ConcernNote.VISIBILITY_CAUTION,
                    measured=c.visibility_m,
                )
            )

    if c.temperature_c is not None:
        # The published operating range wins over the generic one when there is
        # one: below its floor the manufacturer stops guaranteeing the battery.
        cold = c.aircraft.temp_min_c if c.aircraft and c.aircraft.temp_min_c is not None else None
        hot = c.aircraft.temp_max_c if c.aircraft and c.aircraft.temp_max_c is not None else None
        cold_at = cold if cold is not None else TEMP_COLD_C
        hot_at = hot if hot is not None else TEMP_HOT_C

        if c.temperature_c <= cold_at:
            out.append(
                Concern(
                    factor=Factor.COLD,
                    severity=Severity.CAUTION,
                    # `craft` is the WIND helper's answer, so an aircraft with a
                    # published minimum and no wind figure is named «aeronave»
                    # here. That asymmetry is older than the catalogue and is
                    # preserved on purpose: it is what the product has printed.
                    note=(
                        ConcernNote.COLD_NAMED
                        if cold is not None and craft
                        else ConcernNote.COLD_OWN
                        if cold is not None
                        else ConcernNote.COLD_GENERIC
                    ),
                    measured=c.temperature_c,
                    limit=cold_at,
                    aircraft=craft,
                )
            )
        elif c.temperature_c >= hot_at:
            out.append(
                Concern(
                    factor=Factor.HEAT,
                    severity=Severity.CAUTION,
                    note=(
                        ConcernNote.HEAT_NAMED
                        if hot is not None and craft
                        else ConcernNote.HEAT_OWN
                        if hot is not None
                        else ConcernNote.HEAT_GENERIC
                    ),
                    measured=c.temperature_c,
                    limit=hot_at,
                    aircraft=craft,
                )
            )

    order = {Severity.STOP: 0, Severity.CAUTION: 1, Severity.INFO: 2}
    return sorted(out, key=lambda x: order[x.severity])


def worst(concerns: list[Concern]) -> Severity | None:
    """The severity to lead with, or None when nothing crossed a threshold."""
    for level in (Severity.STOP, Severity.CAUTION, Severity.INFO):
        if any(x.severity is level for x in concerns):
            return level
    return None
