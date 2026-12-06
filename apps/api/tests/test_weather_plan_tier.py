# SPDX-License-Identifier: AGPL-3.0-or-later
"""Weather tiered by plan, and above all what it does NOT tier (issue #98).

This file is the issue's safety half. Tiering a forecast in an aeronautical
product is only legitimate as long as the answer to «¿puedo volar este rodaje?»
is the same in all four plans, so what is pinned here is not so much the trim as
its limits:

  - the window's verdict (`window`) comes out the same in Gratis as in
    Productora,
  - the day being asked about arrives WHOLE even if it falls beyond the plan's
    horizon — the case of the shoot twelve days away from a seven-day plan,
  - no field disappears: the gusts, the visibility and each hour's `worst` travel
    complete. See `entitlements.py`'s header for the three trims that were
    considered and discarded for this very reason.

And the price half: **`?days=16` from a base plan still returns seven.** A cap
that is lifted by editing the URL is not a cap.

No database and no network: the plan and the provider are substituted. What is
exercised is the whole route through the ASGI stack, because the question of
whether a parameter can widen the horizon only makes sense there.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from aerset_api.routes.geo import ForecastDay, ForecastHour, _por_plan
from aerset_domain.entitlements import (
    FORECAST_DAYS_BASE,
    FORECAST_DAYS_EXTENDED,
    FORECAST_HOURLY_DAYS_BASE,
    forecast_horizon,
    limits_for,
)
from aerset_domain.enums import Plan

HOY = date(2026, 8, 12)
DATES = [(HOY + timedelta(days=i)).isoformat() for i in range(16)]


def _days() -> list[ForecastDay]:
    return [
        ForecastDay(
            date=d,
            weather_code=1,
            temp_min=12.0,
            temp_max=24.0,
            precipitation_mm=0.0,
            precipitation_probability=10,
            wind_max_ms=5.0,
            wind_gusts_ms=11.0,
        )
        for d in DATES
    ]


def _hours() -> list[ForecastHour]:
    return [
        ForecastHour(
            time=f"{d}T{h:02d}:00",
            date=d,
            hour=f"{h:02d}:00",
            wind_ms=5.0,
            gusts_ms=11.0,
            visibility_m=9000.0,
            temperature_c=21.0,
            worst="CAUTION",
        )
        for d in DATES
        for h in (9, 12, 18)
    ]


class TestTheTrimIsOneOfEXPLORATION:
    def test_the_base_plan_browses_seven_days_and_the_extended_one_sixteen(self):
        base, _, limited = _por_plan(
            _days(),
            _hours(),
            horizon_days=FORECAST_DAYS_BASE,
            horizon_hours=FORECAST_HOURLY_DAYS_BASE,
            date=None,
        )
        assert [d.date for d in base] == DATES[:FORECAST_DAYS_BASE]
        assert limited is True

        ampliado, _, without_trim = _por_plan(
            _days(),
            _hours(),
            horizon_days=FORECAST_DAYS_EXTENDED,
            horizon_hours=None,
            date=None,
        )
        assert [d.date for d in ampliado] == DATES
        assert without_trim is False

    def test_the_hourly_detail_is_trimmed_apart_from_the_daily_one(self):
        """They are two dimensions and the issue asks for both. With only one,
        «más días» and «más detalle» would be the same lever sold twice."""
        _, hours, _ = _por_plan(
            _days(),
            _hours(),
            horizon_days=FORECAST_DAYS_BASE,
            horizon_hours=FORECAST_HOURLY_DAYS_BASE,
            date=None,
        )
        assert {h.date for h in hours} == set(DATES[:FORECAST_HOURLY_DAYS_BASE])

    def test_the_ladder_is_monotonic(self):
        """The issue's explicit condition: no higher plan sees less."""
        days = [forecast_horizon(p)[0] for p in Plan]
        assert days == sorted(days), days
        # `None` is «todo lo que dé el proveedor», i.e. the top of the ladder.
        hours = [
            float("inf") if forecast_horizon(p)[1] is None else forecast_horizon(p)[1] for p in Plan
        ]
        assert hours == sorted(hours), hours
        assert min(days) >= 7, "the free plan already gave seven days: the ladder cannot go down"


class TestWhatIsNEVERTrimmed:
    """The safety half. Every test in here is a trim that is forbidden."""

    def test_the_day_asked_about_arrives_even_if_it_falls_outside_the_horizon(self):
        """The real case: a shoot twelve days away from a seven-day plan.

        That day is the question «¿podré volar?», and it is not charged for in
        any plan.
        """
        lejano = DATES[12]
        days, hours, _ = _por_plan(
            _days(),
            _hours(),
            horizon_days=FORECAST_DAYS_BASE,
            horizon_hours=FORECAST_HOURLY_DAYS_BASE,
            date=lejano,
        )
        assert lejano in {d.date for d in days}
        # And with ALL its hours, not just the day's card: knowing which hour is
        # the bad one is the useful half of the answer.
        assert len([h for h in hours if h.date == lejano]) == 3

    def test_no_field_disappears_in_the_base_plan(self):
        """Gusts, visibility and the per-hour verdict. Showing mean wind and
        hiding the gust is the only way a plan trim can invite somebody to fly;
        it is written in `entitlements.py` and it is checked here."""
        days, hours, _ = _por_plan(
            _days(),
            _hours(),
            horizon_days=FORECAST_DAYS_BASE,
            horizon_hours=FORECAST_HOURLY_DAYS_BASE,
            date=None,
        )
        for d in days:
            assert d.wind_gusts_ms is not None and d.wind_max_ms is not None
        for h in hours:
            assert h.gusts_ms is not None
            assert h.visibility_m is not None
            assert h.worst is not None

    def test_the_hours_kept_are_the_SAME_hours(self):
        """A trim that also reduced the resolution within the day would be a
        fourth trim nobody has decided on."""
        _, hours, _ = _por_plan(
            _days(),
            _hours(),
            horizon_days=FORECAST_DAYS_BASE,
            horizon_hours=FORECAST_HOURLY_DAYS_BASE,
            date=None,
        )
        of_the_first_day = [h.hour for h in hours if h.date == DATES[0]]
        assert of_the_first_day == ["09:00", "12:00", "18:00"]

    def test_the_weather_is_not_a_plan_gate(self):
        """`extended_forecast` is depth, not access: there is no plan left with
        no forecast, and that is why this capability has neither a monthly quota
        nor a 402 behind it."""
        for plan in Plan:
            assert forecast_horizon(plan)[0] > 0
        assert limits_for(Plan.FREE).extended_forecast is False
        assert limits_for(Plan.PRO).extended_forecast is True


class TestItIsNotWidenedFromTheRequest:
    """The price half, against the real route."""

    @staticmethod
    def _payload(days: int) -> dict:
        dates = DATES[:days]
        return {
            "daily": {
                "time": dates,
                "weather_code": [1] * len(dates),
                "temperature_2m_min": [12.0] * len(dates),
                "temperature_2m_max": [24.0] * len(dates),
                "precipitation_sum": [0.0] * len(dates),
                "precipitation_probability_max": [10] * len(dates),
                "wind_speed_10m_max": [5.0] * len(dates),
                "wind_gusts_10m_max": [11.0] * len(dates),
                "sunrise": [f"{d}T07:10" for d in dates],
                "sunset": [f"{d}T21:30" for d in dates],
            },
            "hourly": {
                "time": [f"{d}T{h:02d}:00" for d in dates for h in (9, 12, 18)],
                "wind_speed_10m": [5.0] * (len(dates) * 3),
                "wind_gusts_10m": [11.0] * (len(dates) * 3),
                "precipitation_probability": [10] * (len(dates) * 3),
                "visibility": [9000.0] * (len(dates) * 3),
                "temperature_2m": [21.0] * (len(dates) * 3),
            },
        }

    def _pedir(self, plan: Plan, query: str, monkeypatch):
        from aerset_api import deps
        from aerset_api.auth import Principal, current_principal
        from aerset_api.main import app
        from aerset_api.routes import geo
        from aerset_domain.enums import MemberRole

        payload = self._payload(16)

        class _Response:
            def raise_for_status(self):
                return None

            def json(self):
                return payload

        class _Client:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, params=None):
                return _Response()

        monkeypatch.setattr(geo.httpx2, "AsyncClient", _Client)

        async def _plan(session, tenant_id):
            return plan

        monkeypatch.setattr(geo, "get_plan", _plan)

        class _Session:
            """No database, but it DOES collect the usage rows.

            `add` and `flush` exist because since issue #191 the route records
            its call to Open-Meteo (`record_usage`). That they are counted
            correctly belongs to `test_meteo_usage.py`, which needs a real
            database; here it is enough not to pretend that write does not
            happen.
            """

            def __init__(self):
                self.eventos = []

            async def execute(self, *a, **k):
                raise AssertionError("esta prueba no debe tocar la base")

            def add(self, obj):
                self.eventos.append(obj)

            async def flush(self):
                return None

            async def commit(self):
                return None

            async def rollback(self):
                return None

        async def _session():
            yield _Session()

        async def _principal():
            return Principal("u", "u@example.com", "t-meteo", MemberRole.OWNER)

        app.dependency_overrides[deps.get_session] = _session
        app.dependency_overrides[current_principal] = _principal
        try:
            with TestClient(app) as client:
                return client.get(f"/v1/geo/weather?{query}").json()
        finally:
            app.dependency_overrides.clear()

    def test_days_16_from_a_base_plan_still_gives_seven(self, monkeypatch):
        body = self._pedir(Plan.FREE, "lat=43.47&lon=-3.79&days=16", monkeypatch)
        assert body["available"] is True
        assert len(body["days"]) == FORECAST_DAYS_BASE
        assert body["limited_by_plan"] is True
        assert body["horizon_days"] == FORECAST_DAYS_BASE

    @pytest.mark.parametrize(
        "extra",
        ["days=999", "days=16&extended_forecast=true", "days=16&plan=EXPERT", "days=-1"],
    )
    def test_no_parameter_widens_the_horizon(self, extra, monkeypatch):
        # **With `Plan.FREE` and not with `Plan.BASIC` since 2026-08-13** (issue
        # #63): the extended forecast went into Piloto, so asking that plan to
        # stay at seven days asserted the opposite of what `entitlements.py`
        # says. The base plan of this column is now Gratis, and it is the only
        # one; the test does not deduce it on purpose, because what it checks is
        # that a PARAMETER does not widen anything and for that a plan that is
        # really limited is needed.
        body = self._pedir(Plan.FREE, f"lat=43.47&lon=-3.79&{extra}", monkeypatch)
        assert len(body["days"]) <= FORECAST_DAYS_BASE, extra

    def test_the_extended_plan_gets_all_sixteen(self, monkeypatch):
        body = self._pedir(Plan.PRO, "lat=43.47&lon=-3.79", monkeypatch)
        assert len(body["days"]) == FORECAST_DAYS_EXTENDED
        assert body["limited_by_plan"] is False

    def test_the_shoots_verdict_is_the_SAME_at_both_extremes(self, monkeypatch):
        """The proof one has to be able to show: the same shoot, twelve days
        away, on the cheapest plan and on the dearest, answered the same."""
        query = f"lat=43.47&lon=-3.79&date={DATES[12]}&start=09:00&end=12:00"
        free = self._pedir(Plan.FREE, query, monkeypatch)
        productora = self._pedir(Plan.EXPERT, query, monkeypatch)
        assert free["window"] == productora["window"] is not None
        # And the shoot's day is in the short plan's response, with its hours.
        assert DATES[12] in {d["date"] for d in free["days"]}
        assert [h for h in free["hours"] if h["date"] == DATES[12]]

    def test_asking_for_fewer_days_does_not_blame_the_plan(self, monkeypatch):
        """`days=3` from Productora trims because the caller asked for it, not
        the plan: marking it as a plan limit would send whoever is already at the
        very top to `/precios`."""
        body = self._pedir(Plan.EXPERT, "lat=43.47&lon=-3.79&days=3", monkeypatch)
        assert len(body["days"]) == 3
        assert body["limited_by_plan"] is False
