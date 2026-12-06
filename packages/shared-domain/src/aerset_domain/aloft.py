# SPDX-License-Identifier: AGPL-3.0-or-later
"""The air a drone actually flies in: wind at height, shear and density altitude.

Issue **#287**. Pure and deterministic like `flight_conditions.py`: no I/O and no
clock. Three things live here, and two of them feed nothing but the screen.

## 1 · Which published height stands for the shoot's ceiling

Open-Meteo publishes the wind at 10 m and, depending on the model, at 80, 100
and 120 m above the ground (`forecast_models.py` has the measured table). A shoot
carries its planned maximum height (`shoots.max_height_m`). `level_for` picks the
LOWEST published level at or above that height — never the one below it — because
in the measurement the wind grows with height in almost every hour (median +1,3
m/s between 10 and 120 m, see §2), so rounding up is the direction that can only
overstate. When the model's highest level is BELOW the ceiling (the 0.25° models
stop at 100 m) the level is returned with `below_ceiling=True` and the screen
says so: «viento a 100 m; este modelo no publica más arriba».

A ceiling at or under 10 m has no «aloft»: the surface wind already describes it.

## 2 · Shear: how much stronger it is up there than where the pilot stands

**What this product calls shear is a SPEED difference and nothing more**: the
wind at the chosen level minus the wind at 10 m, in m/s. Not per 100 m, not a
direction change. The reason is the failure it exists to catch: a pilot judges
the wind at take-off, climbs, and meets air the aircraft has to fight on the way
home. That failure is a number of metres per second, not a gradient.

The threshold is OURS and it is not normative. Manned aviation has its own shear
scales, written for aircraft on an approach and not for a multirotor; nothing in
the drone rules this product cites sets a figure, and none is quoted or borrowed.
What there is, is a measurement:

**Measured on 2026-09-23**: `best_match`, 16 days, daylight hours only, eight
points (Santander, Madrid, Las Palmas, Zaragoza, Tarifa, Barcelona, Sevilla,
A Coruña) — 1.504 hours. The difference between 120 m and 10 m had a median of
+1,26 m/s, p90 +3,23, p95 +4,04 and p99 +7,70 m/s. A difference of **5 m/s or
more** happened in **2,6 %** of those hours at 120 m (2,3 % at 100 m, 1,6 % at
80 m). That is the line: rare enough not to paint every afternoon, and five
metres per second is half of the 10-12 m/s wind resistance a typical camera
drone publishes — the share of the aircraft's envelope a pilot would not see
from the ground. It raises a CAUTION and never a STOP: the stop is the wind at
height against the aircraft's limit, which `flight_conditions` judges on its own.

## 3 · Density altitude

The height in the standard atmosphere that has the same air DENSITY as the air
at the point. Thin air (heat, humidity, a high site) means less lift per rotor
turn, so the motors work harder and the battery lasts less. It is shown as a
figure with that sentence and NOTHING is judged on it: no manufacturer in the
catalogue publishes a density-altitude ceiling and this product does not invent
one.

The formula is the US National Weather Service's, transcribed with its constants
(weather.gov/media/epz/wxcalc/densityAltitude.pdf, read 2026-09-23):

    e    = 6.11 * 10^(7.5*Td / (237.3 + Td))           vapour pressure, mb; Td in °C
    Tv   = T / (1 - (e / P_mb) * (1 - 0.622))          virtual temperature, K
    h_d  = 145366 * (1 - (17.326 * P_inHg / Tv_R)^0.235)   feet

with the STATION pressure (not the sea-level one) in millibars for `e/P` and in
inches of mercury for the last line, and `Tv` in degrees Rankine there. Open-Meteo
publishes `surface_pressure` (the pressure at the ground, which is the station
pressure) and `dew_point_2m`, so every input comes from the same forecast hour.
The result is converted to metres at the end and only at the end.
"""

from __future__ import annotations

from dataclasses import dataclass

#: See §2 of the header: 5 m/s more wind at the flight level than at 10 m.
#: Ours, measured, not a regulatory figure.
SHEAR_CAUTION_MS = 5.0

#: At or below this ceiling there is nothing «aloft»: 10 m is where the surface
#: wind is measured.
SURFACE_LEVEL_M = 10

# The NWS constants, as the document prints them.
_E_COEF_MB = 6.11
_EPSILON_COMPLEMENT = 1 - 0.622
_DA_FEET = 145366
_DA_RATIO = 17.326
_DA_EXPONENT = 0.235
_MB_PER_INHG = 33.8639
_FEET_TO_M = 0.3048


@dataclass(frozen=True)
class Level:
    """The published height that stands for a shoot's ceiling."""

    #: Metres above the ground.
    height_m: int
    #: `True` when the model publishes nothing as high as the ceiling asked for:
    #: the figure is from lower down and the screen has to say it.
    below_ceiling: bool


def level_for(ceiling_m: float | None, levels: tuple[int, ...]) -> Level | None:
    """The lowest published level at or above `ceiling_m`, or the highest one.

    `None` when there is no ceiling, no published level, or the ceiling does not
    rise above the surface wind's own height.
    """
    if ceiling_m is None or not levels or ceiling_m <= SURFACE_LEVEL_M:
        return None
    ordered = sorted(levels)
    for level in ordered:
        if level >= ceiling_m:
            return Level(height_m=level, below_ceiling=False)
    return Level(height_m=ordered[-1], below_ceiling=True)


def shear_ms(aloft_ms: float | None, surface_ms: float | None) -> float | None:
    """The wind at height minus the wind at 10 m. Negative when it drops."""
    if aloft_ms is None or surface_ms is None:
        return None
    return round(aloft_ms - surface_ms, 2)


def density_altitude_m(
    temperature_c: float | None,
    dew_point_c: float | None,
    station_pressure_hpa: float | None,
) -> float | None:
    """The density altitude in metres, by the NWS formula in the header.

    `None` when any input is missing or absurd — a figure computed from half the
    inputs would be a number with the authority of a formula and none of its
    meaning.
    """
    if temperature_c is None or dew_point_c is None or station_pressure_hpa is None:
        return None
    if station_pressure_hpa <= 0:
        return None
    vapour_mb = _E_COEF_MB * 10 ** ((7.5 * dew_point_c) / (237.3 + dew_point_c))
    kelvin = temperature_c + 273.15
    virtual_k = kelvin / (1 - (vapour_mb / station_pressure_hpa) * _EPSILON_COMPLEMENT)
    rankine = virtual_k * 1.8
    inhg = station_pressure_hpa / _MB_PER_INHG
    feet = _DA_FEET * (1 - (_DA_RATIO * inhg / rankine) ** _DA_EXPONENT)
    return round(feet * _FEET_TO_M, 0)
