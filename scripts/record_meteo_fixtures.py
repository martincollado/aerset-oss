# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record the Open-Meteo and AEMET answers the #287 tests replay.

    uv run python scripts/record_meteo_fixtures.py            # Open-Meteo + AEMET's no-key answers
    AEMET_API_KEY=… uv run python scripts/record_meteo_fixtures.py --aemet   # + the real station table

Writes `apps/api/tests/fixtures/open_meteo_models/*.json` and
`apps/api/tests/fixtures/aemet/*`, each the body byte for byte of a real call,
asked EXACTLY as the product asks it: the variable lists come from
`aerset_domain.forecast_models`, so the fixture is the answer to the request
`routes/geo.py::weather` sends and not to a hand-built one.

What each file is for:

- **santander_best_match.json** — the default model with the three heights, the
  dew point and the surface pressure. Every column the verdict reads is there.
- **madrid_best_match.json** — the same at 667 m, where the density altitude is
  far from the elevation and the surface pressure is ~947 hPa.
- **santander_ecmwf_aifs025_single.json** — the AIFS, asked with `models=`: no
  gusts, no visibility, no rain probability, only 100 m aloft. The case the
  window has to call «not judged» instead of calm.
- **aemet/no_key.txt** — what `opendata.aemet.es` answers to a request with NO
  key: HTTP 200 and an EMPTY body (measured 2026-09-23). Never «no stations».
- **aemet/bad_key.json** — the 401 to a key that is not a JWT.
- **aemet/todas_datos.json** — ONLY with `--aemet` and a real key: the station
  table the `datos` URL points at. Until the owner step of `PENDIENTE-DUENO.md`
  is done the file in the repository is HAND-BUILT from the field names AEMET
  documents, and says so in its README; re-record it the day the key exists.

The key is read from the ENVIRONMENT and sent in the `api_key` header, never on
the command line and never in a URL. Nothing is written anywhere but the two
fixture directories.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx2

from aerset_domain.forecast_models import DAILY_VARIABLES, hourly_variables, model_of

ROOT = Path(__file__).resolve().parents[1] / "apps" / "api" / "tests" / "fixtures"
OPEN_METEO = ROOT / "open_meteo_models"
AEMET = ROOT / "aemet"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AEMET_URL = "https://opendata.aemet.es/opendata/api/observacion/convencional/todas"

RECORD: list[tuple[str, float, float, str]] = [
    ("santander", 43.4623, -3.8099, "best_match"),
    ("madrid", 40.4169, -3.7035, "best_match"),
    ("santander", 43.4623, -3.8099, "ecmwf_aifs025_single"),
]


def forecast_params(lat: float, lon: float, key: str) -> dict[str, object]:
    """The parameters `routes/geo.py::weather` sends with a date set."""
    model = model_of(key)
    params: dict[str, object] = {
        "latitude": lat,
        "longitude": lon,
        "daily": ",".join(DAILY_VARIABLES),
        "hourly": ",".join(hourly_variables(model)),
        "wind_speed_unit": "ms",
        "timezone": "auto",
        "forecast_days": 16,
    }
    if key != "best_match":
        params["models"] = key
    return params


def _aemet_get(client: httpx2.Client, url: str, **kwargs) -> httpx2.Response:
    """AEMET drops connections and answers empty 200s under load (measured
    2026-09-23), so each recording is tried a few times before giving up."""
    last: Exception | None = None
    for _ in range(5):
        try:
            return client.get(url, **kwargs)
        except httpx2.HTTPError as exc:
            last = exc
    raise SystemExit(f"AEMET did not answer five times: {type(last).__name__}")


def main() -> int:
    OPEN_METEO.mkdir(parents=True, exist_ok=True)
    AEMET.mkdir(parents=True, exist_ok=True)
    with httpx2.Client(timeout=30) as client:
        for name, lat, lon, key in RECORD:
            response = client.get(FORECAST_URL, params=forecast_params(lat, lon, key))
            response.raise_for_status()
            path = OPEN_METEO / f"{name}_{key}.json"
            path.write_text(json.dumps(response.json(), ensure_ascii=False) + "\n")
            print(f"{path.name}: {len(response.content)} B")

        empty = _aemet_get(client, AEMET_URL)
        (AEMET / "no_key.txt").write_bytes(empty.content)
        print(f"aemet no key: HTTP {empty.status_code}, {len(empty.content)} B")
        bad = _aemet_get(client, AEMET_URL, headers={"api_key": "not-a-key"})
        (AEMET / "bad_key.json").write_bytes(bad.content)
        print(f"aemet bad key: HTTP {bad.status_code}, {len(bad.content)} B")

        if "--aemet" in sys.argv:
            key = os.environ.get("AEMET_API_KEY", "")
            if not key:
                print("--aemet needs AEMET_API_KEY in the environment", file=sys.stderr)
                return 2
            index = _aemet_get(client, AEMET_URL, headers={"api_key": key}).json()
            datos = _aemet_get(client, index["datos"])
            (AEMET / "todas_datos.json").write_bytes(datos.content)
            print(f"aemet datos: HTTP {datos.status_code}, {len(datos.content)} B")
    return 0


if __name__ == "__main__":
    sys.exit(main())
