# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which numerical model a forecast comes from (issue #287).

Open-Meteo serves several models behind ONE endpoint and chooses between them
with its `models=` parameter. Until #287 this product never passed it, so every
forecast was `best_match` — Open-Meteo's own blend — and the screen did not say
so. This module is the catalogue of what may be asked for, and it is DATA:
every figure in it was measured against the real service before it was written.

## What was measured, on 2026-09-23, and why the defaults are what they are

Three Spanish points (Santander at sea level, Madrid at 667 m, Las Palmas), the
free host, 16 days asked for, every hourly and daily variable this product reads
plus the heights and pressure levels that could carry a wind aloft:

| model (`models=`)       | grid                 | reaches   | 80/120 m | 100 m | gusts | visib. | rain % |
|-------------------------|----------------------|-----------|----------|-------|-------|--------|--------|
| `best_match`            | Open-Meteo's blend   | 16 days   | yes      | yes   | yes   | yes    | yes    |
| `ecmwf_ifs`             | IFS HRES, ~9 km      | ~15 days  | yes      | yes   | yes   | yes    | ~14 d  |
| `ecmwf_ifs025`          | IFS, 0.25° (~25 km)  | ~15 days  | NO       | yes   | yes   | NO     | ~14 d  |
| `ecmwf_aifs025_single`  | AIFS, 0.25° (~25 km) | ~15 days  | NO       | yes   | NO    | NO     | NO     |

(`ecmwf_aifs025` without the suffix answered every column empty: that is not a
model the endpoint serves, and it is not in this catalogue.)

- **The default stays `best_match`**, and not by inertia: it is the only one
  that publishes EVERY column the verdict reads, for all sixteen days. A default
  that silently judged without gusts would be a calmer screen for the same sky.
- **The IFS is offered twice** because the issue asked for the 0.25° product and
  the measurement found a better one beside it: the HRES open data at ~9 km also
  publishes the 80 and 120 m winds and the visibility. Both are listed with what
  each one does not publish, so the choice is informed rather than guessed.
- **The AIFS publishes no gusts, no visibility and no rain probability.** It is
  offered because it is the model the competitor sells; what it lacks is SAID on
  screen (`unpublished`), and the verdict of a window judged with it names the
  factors it could not judge (`WindowAssessment.unjudged`) instead of reading
  as calm.
- **The shoot's verdict (`/v1/shoots/{id}/viability`) is ALWAYS the default
  model.** Choosing a model is exploration on the weather page; the traffic
  light a pilot reads beside the paperwork is not re-derived from whichever
  model somebody clicked last.

## Why pressure levels were measured and NOT used

Madrid sits at 667 m and its surface pressure is ~947 hPa, yet every model
answered `wind_speed_1000hPa` and `geopotential_height_1000hPa` there with
numbers: a level that is UNDER the ground, extrapolated. A wind aloft read from a
pressure level has to be cross-checked with the terrain first or it is a figure
for air that does not exist. The height levels (80/100/120 m) are metres above
the GROUND by definition, which is the frame a shoot's planned height
(`shoots.max_height_m`) is typed in. So this product reads heights, and pressure
levels are left out.

## What it costs (the call weight)

Open-Meteo counts a request with more than 10 variables, or more than two weeks,
as FRACTIONAL calls: «a request for 2 weeks of data with 15 weather variables
will be calculated as 1.5 API calls» (open-meteo.com/en/pricing, read
2026-09-23). The forecast asked 14 variables over 16 days (≈1.6 calls); #287
adds the wind at each published height plus the dew point and the surface
pressure for the density altitude, which is `request_weight` below and is
written into `costs.py`'s chapter. One model per request, always: asking two
models in one call multiplies the weight by two.

## Attribution

ECMWF's open data is published under CC BY 4.0, and Open-Meteo's licence page
names ECMWF as a source that has to be credited. The attribution line of each
model travels in the response next to the data, like `WEATHER_ATTRIBUTION`.
"""

from __future__ import annotations

from dataclasses import dataclass

#: When the table above was measured. A model's horizon and columns are the
#: provider's, not ours, and they change: re-measure before trusting this date.
MEASURED_ON = "2026-09-23"


@dataclass(frozen=True)
class ForecastModel:
    """One model that `GET /v1/geo/weather?model=` may ask for."""

    #: What travels on the wire and in the page's `?modelo=`. Equal to the
    #: Open-Meteo id on purpose: a second vocabulary would be a mapping to keep.
    key: str
    #: The display name. A PRODUCT name (ECMWF IFS, AIFS), so it is not
    #: translated — except `best_match`, whose words come from the catalogue.
    name: str
    #: Grid spacing in km, as the provider documents it, or `None` for a blend.
    resolution_km: float | None
    #: Days the model reached in the measurement. Informative: the response's own
    #: last day is what the screen prints.
    horizon_days: int
    #: Heights above ground, in metres, that the model publishes a wind for.
    aloft_levels_m: tuple[int, ...]
    #: `flight_conditions.Factor` values the model does NOT publish, measured.
    #: The screen says them out loud and the window verdict lists them as
    #: unjudged: a missing column is never read as a calm one.
    unpublished: tuple[str, ...]
    #: The credit line the licence asks for, shown next to the data.
    attribution: str


DEFAULT_MODEL = "best_match"

MODELS: dict[str, ForecastModel] = {
    "best_match": ForecastModel(
        key="best_match",
        name="Open-Meteo",
        resolution_km=None,
        horizon_days=16,
        aloft_levels_m=(80, 100, 120),
        unpublished=(),
        attribution="Previsión: Open-Meteo",
    ),
    "ecmwf_ifs": ForecastModel(
        key="ecmwf_ifs",
        name="ECMWF IFS HRES",
        resolution_km=9,
        horizon_days=15,
        aloft_levels_m=(80, 100, 120),
        unpublished=(),
        attribution="Previsión: ECMWF IFS (CC BY 4.0) vía Open-Meteo",
    ),
    "ecmwf_ifs025": ForecastModel(
        key="ecmwf_ifs025",
        name="ECMWF IFS 0.25°",
        resolution_km=25,
        horizon_days=15,
        aloft_levels_m=(100,),
        unpublished=("VISIBILITY",),
        attribution="Previsión: ECMWF IFS (CC BY 4.0) vía Open-Meteo",
    ),
    "ecmwf_aifs025_single": ForecastModel(
        key="ecmwf_aifs025_single",
        name="ECMWF AIFS",
        resolution_km=25,
        horizon_days=15,
        aloft_levels_m=(100,),
        unpublished=("GUSTS", "VISIBILITY", "RAIN"),
        attribution="Previsión: ECMWF AIFS (CC BY 4.0) vía Open-Meteo",
    ),
}

#: The variables every request carries, before the per-model heights. Written
#: here and not in the route so `request_weight` counts the real list.
DAILY_VARIABLES = (
    "weather_code",
    "temperature_2m_min",
    "temperature_2m_max",
    "precipitation_sum",
    "precipitation_probability_max",
    "wind_speed_10m_max",
    "wind_gusts_10m_max",
    "sunrise",
    "sunset",
)
HOURLY_VARIABLES = (
    "wind_speed_10m",
    "wind_gusts_10m",
    "precipitation_probability",
    "visibility",
    "temperature_2m",
    # The two the density altitude needs besides the temperature (#287).
    "dew_point_2m",
    "surface_pressure",
    # The two the hourly timeline DRAWS (#312): the sky of each hour and where
    # the wind blows from. Nothing is judged on either.
    "weather_code",
    "wind_direction_10m",
)


def model_of(key: str | None) -> ForecastModel:
    """The catalogue entry for `key`, the default when none was asked for.

    The route types its parameter as a `Literal` of these keys, so an unknown one
    is a 422 before it reaches here; a `KeyError` here is a bug, not input.
    """
    return MODELS[key or DEFAULT_MODEL]


def hourly_variables(model: ForecastModel) -> tuple[str, ...]:
    """What to ask for, hour by hour: the common list plus the model's heights.

    Only the heights the model publishes are asked for, because each variable
    weighs a tenth of a call and an always-empty column is paid for all the same.
    """
    return HOURLY_VARIABLES + tuple(f"wind_speed_{level}m" for level in model.aloft_levels_m)


def request_weight(model: ForecastModel, days: int) -> float:
    """What Open-Meteo counts one forecast request as, by its published rule.

    «more than 10 weather variables or … more than 2 weeks … are considered
    multiple API calls … fractional counts are used» (open-meteo.com/en/pricing,
    2026-09-23): the weight is the product of the two excesses, each floored at 1.
    """
    variables = len(DAILY_VARIABLES) + len(hourly_variables(model))
    return round(max(1.0, variables / 10) * max(1.0, days / 14), 3)
