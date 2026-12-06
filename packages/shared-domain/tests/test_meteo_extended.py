# SPDX-License-Identifier: AGPL-3.0-or-later
"""The extended weather of issue #287, as pure domain: no database, no network.

Four things are pinned here and each one fails loudly if it moves:

1. which published height stands for a shoot's ceiling (`aloft.level_for`) —
   the rounding is UP, never down, and a model that stops short says so;
2. the density altitude is the NWS formula, cross-checked against the ISA
   density formula written independently here, so a transcription slip in one
   of the constants shows up as two numbers that disagree;
3. the wind at height is judged against the SAME envelope as the surface wind,
   shear is a caution and never a stop, and neither is judged without a height;
4. the model catalogue: the default publishes every column the verdict reads,
   the AIFS says what it lacks, and the call weight follows Open-Meteo's own
   published example.
"""

from __future__ import annotations

from datetime import date

import pytest

from aerset_domain import aloft
from aerset_domain.flight_conditions import (
    Aircraft,
    ConcernNote,
    Conditions,
    Factor,
    Severity,
    assess,
    worst,
)
from aerset_domain.forecast_models import (
    DAILY_VARIABLES,
    DEFAULT_MODEL,
    HOURLY_VARIABLES,
    MODELS,
    hourly_variables,
    model_of,
    request_weight,
)
from aerset_domain.viability import (
    ViabilityReason,
    ViabilityState,
    WeatherFacts,
    judge_weather,
)
from aerset_domain.viability_notes import reason_sentence

# ---------------------------------------------------------------------------
# 1 · The published height that stands for the ceiling
# ---------------------------------------------------------------------------


class TestLevelFor:
    def test_it_rounds_up_to_the_next_published_height(self) -> None:
        assert aloft.level_for(60, (80, 100, 120)) == aloft.Level(80, below_ceiling=False)
        assert aloft.level_for(81, (80, 100, 120)) == aloft.Level(100, below_ceiling=False)
        assert aloft.level_for(120, (80, 100, 120)) == aloft.Level(120, below_ceiling=False)

    def test_a_ceiling_above_the_model_is_said_not_hidden(self) -> None:
        """The 0.25° models publish 100 m only: a 120 m ceiling gets the 100 m
        wind WITH the flag, so the screen says the figure is from lower down."""
        assert aloft.level_for(120, (100,)) == aloft.Level(100, below_ceiling=True)

    @pytest.mark.parametrize("ceiling", [None, 0, 5, 10])
    def test_no_ceiling_or_a_surface_one_has_no_aloft(self, ceiling) -> None:
        assert aloft.level_for(ceiling, (80, 100, 120)) is None

    def test_no_published_level_has_no_aloft(self) -> None:
        assert aloft.level_for(120, ()) is None


# ---------------------------------------------------------------------------
# 2 · Density altitude
# ---------------------------------------------------------------------------


def _isa_density_altitude_m(temp_c: float, dew_c: float, pressure_hpa: float) -> float:
    """An INDEPENDENT route to the same figure: moist-air density, then the ISA
    density-altitude relation h = (T0/L)*(1 - (rho/rho0)^(L*R/(g - L*R))).

    Written from the standard-atmosphere constants and not from the NWS sheet,
    so the two only agree if both transcriptions are right.
    """
    t0, lapse, r_dry, g, rho0 = 288.15, 0.0065, 287.05, 9.80665, 1.225
    vapour = 6.1078 * 10 ** (7.5 * dew_c / (237.3 + dew_c)) * 100  # Pa
    p = pressure_hpa * 100
    t = temp_c + 273.15
    rho = (p - vapour) / (r_dry * t) + vapour / (461.495 * t)
    exponent = lapse * r_dry / (g - lapse * r_dry)
    return (t0 / lapse) * (1 - (rho / rho0) ** exponent)


class TestDensityAltitude:
    @pytest.mark.parametrize(
        ("temp", "dew", "pressure"),
        [
            (15.0, -40.0, 1013.25),  # the standard atmosphere at sea level, dry
            (25.9, 3.8, 947.4),  # Madrid, a September afternoon (the fixture's shape)
            (35.0, 22.0, 1005.0),  # a humid heatwave on the coast
            (0.0, -5.0, 900.0),  # a cold day on a high plateau
        ],
    )
    def test_the_nws_formula_agrees_with_the_isa_one(self, temp, dew, pressure) -> None:
        nws = aloft.density_altitude_m(temp, dew, pressure)
        assert nws is not None
        assert abs(nws - _isa_density_altitude_m(temp, dew, pressure)) < 25, nws

    def test_the_standard_atmosphere_is_at_sea_level(self) -> None:
        assert abs(aloft.density_altitude_m(15.0, -40.0, 1013.25) or 999) < 30

    def test_heat_and_humidity_raise_it(self) -> None:
        dry_cool = aloft.density_altitude_m(15.0, 0.0, 1000.0)
        hot_humid = aloft.density_altitude_m(32.0, 24.0, 1000.0)
        assert dry_cool is not None and hot_humid is not None
        assert hot_humid > dry_cool + 500

    @pytest.mark.parametrize(
        "inputs", [(None, 5.0, 1000.0), (15.0, None, 1000.0), (15.0, 5.0, None), (15.0, 5.0, 0)]
    )
    def test_a_missing_input_is_no_figure(self, inputs) -> None:
        assert aloft.density_altitude_m(*inputs) is None


# ---------------------------------------------------------------------------
# 3 · The wind at height and the shear enter the verdict, carefully
# ---------------------------------------------------------------------------


class TestWindAloftAndShear:
    def test_the_wind_at_height_uses_the_aircrafts_own_limit(self) -> None:
        craft = Aircraft(name="Mini 4 Pro", max_wind_ms=8.0)
        concerns = assess(
            Conditions(wind_ms=3.0, wind_aloft_ms=9.0, aloft_height_m=120, aircraft=craft)
        )
        aloft_concerns = [c for c in concerns if c.factor is Factor.WIND_ALOFT]
        assert [c.severity for c in aloft_concerns] == [Severity.STOP]
        assert aloft_concerns[0].limit == 8.0
        assert aloft_concerns[0].height == 120

    def test_without_a_height_the_wind_up_there_is_not_judged(self) -> None:
        """A figure nobody can place is not a verdict."""
        concerns = assess(Conditions(wind_ms=2.0, wind_aloft_ms=15.0, aloft_height_m=None))
        assert not [c for c in concerns if c.factor in (Factor.WIND_ALOFT, Factor.SHEAR)]

    def test_shear_is_a_caution_from_five_metres_per_second(self) -> None:
        below = assess(Conditions(wind_ms=2.0, wind_aloft_ms=6.9, aloft_height_m=100))
        at = assess(Conditions(wind_ms=2.0, wind_aloft_ms=7.0, aloft_height_m=100))
        assert not [c for c in below if c.factor is Factor.SHEAR]
        (shear,) = [c for c in at if c.factor is Factor.SHEAR]
        assert shear.severity is Severity.CAUTION
        assert shear.note is ConcernNote.SHEAR_CAUTION
        assert aloft.SHEAR_CAUTION_MS == 5.0

    def test_shear_never_stops_on_its_own(self) -> None:
        """A huge difference in light air is a warning about what the pilot
        cannot feel, not a ceiling; the stop is the wind up there vs the limit."""
        concerns = assess(Conditions(wind_ms=0.0, wind_aloft_ms=7.5, aloft_height_m=120))
        assert worst(concerns) is Severity.CAUTION
        assert all(c.severity is not Severity.STOP for c in concerns if c.factor is Factor.SHEAR)

    def test_the_window_can_pass_the_worst_hours_shear(self) -> None:
        """Two maxima from different hours would understate it; the caller's
        hour-by-hour figure wins."""
        concerns = assess(
            Conditions(wind_ms=6.0, wind_aloft_ms=8.0, aloft_height_m=120, shear_ms=5.5)
        )
        (shear,) = [c for c in concerns if c.factor is Factor.SHEAR]
        assert shear.measured == 5.5

    def test_the_wind_up_there_can_raise_what_the_surface_did_not(self) -> None:
        """Not a test of the forecast — a pin on the claim in `aloft.py`: judging
        the wind at 120 m with the SAME envelope adds a caution for a 9 m/s hour
        whose surface reading alone raised nothing."""
        surface_only = assess(Conditions(wind_ms=4.0, gusts_ms=7.0))
        with_height = assess(
            Conditions(wind_ms=4.0, gusts_ms=7.0, wind_aloft_ms=9.0, aloft_height_m=120)
        )
        assert worst(surface_only) is None
        assert worst(with_height) is Severity.CAUTION


# ---------------------------------------------------------------------------
# 4 · The model catalogue and what a request weighs
# ---------------------------------------------------------------------------


class TestTheModelCatalogue:
    def test_the_default_publishes_every_column_the_verdict_reads(self) -> None:
        default = model_of(None)
        assert default.key == DEFAULT_MODEL == "best_match"
        assert default.unpublished == ()
        assert default.aloft_levels_m == (80, 100, 120)

    def test_the_aifs_says_what_it_lacks(self) -> None:
        aifs = MODELS["ecmwf_aifs025_single"]
        assert set(aifs.unpublished) == {"GUSTS", "VISIBILITY", "RAIN"}
        assert aifs.aloft_levels_m == (100,)

    def test_every_unpublished_factor_is_a_real_factor(self) -> None:
        factors = {f.value for f in Factor}
        for model in MODELS.values():
            assert set(model.unpublished) <= factors, model.key

    def test_only_the_heights_a_model_publishes_are_asked_for(self) -> None:
        assert hourly_variables(MODELS["ecmwf_ifs025"]) == (*HOURLY_VARIABLES, "wind_speed_100m")
        assert hourly_variables(model_of(None))[-3:] == (
            "wind_speed_80m",
            "wind_speed_100m",
            "wind_speed_120m",
        )

    def test_the_weight_follows_open_meteos_published_example(self) -> None:
        """«a request for 2 weeks of data with 15 weather variables will be
        calculated as 1.5 API calls» — the rule reproduced on our own lists."""
        assert request_weight(model_of(None), 14) == pytest.approx(
            (len(DAILY_VARIABLES) + len(hourly_variables(model_of(None)))) / 10
        )
        # The weather route asks 16 days with a date: 21 variables → ≈2.40 calls,
        # up from ≈1.6 before #287 and ≈2.17 before #312 (sky code and wind
        # direction, what the hourly timeline draws).
        assert request_weight(model_of(None), 16) == pytest.approx(21 / 10 * 16 / 14, abs=1e-3)


# ---------------------------------------------------------------------------
# 5 · A column that was not carried is not a calm column (viability)
# ---------------------------------------------------------------------------


def _facts(**kw) -> WeatherFacts:
    base = dict(located=True, available=True, window_judged=True, horizon_days=16)
    return WeatherFacts(**(base | kw))


class TestTheShootsWeatherLayer:
    TODAY = date(2026, 9, 23)

    def test_unjudged_columns_make_the_layer_unknown_not_clean(self) -> None:
        verdict = judge_weather(
            _facts(unjudged_factors=("GUSTS", "VISIBILITY")),
            shoot_date=self.TODAY,
            today=self.TODAY,
        )
        assert verdict.state is ViabilityState.UNKNOWN
        assert verdict.reason is ViabilityReason.WEATHER_PARTIAL
        assert "rachas" in reason_sentence(verdict, "es")
        assert "gusts" in reason_sentence(verdict, "en")

    def test_a_raised_concern_still_leads(self) -> None:
        verdict = judge_weather(
            _facts(concern_factors=("WIND_ALOFT",), unjudged_factors=("GUSTS",)),
            shoot_date=self.TODAY,
            today=self.TODAY,
        )
        assert verdict.state is ViabilityState.CONDITIONS
        assert "viento a la altura del vuelo" in reason_sentence(verdict, "es")

    def test_nothing_missing_and_nothing_raised_is_the_only_clean_row(self) -> None:
        verdict = judge_weather(_facts(), shoot_date=self.TODAY, today=self.TODAY)
        assert verdict.state is ViabilityState.NOTHING_FLAGGED
