# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record the adsb.lol answer the traffic tests replay (issue #296).

    uv run python scripts/record_adsblol_fixture.py

Writes `apps/api/tests/fixtures/adsblol/madrid_cell.json`: the body of ONE real
`GET /v2/point/{lat}/{lon}/{radius}`, asked EXACTLY as `aerset_api.air_traffic`
asks it — the URL comes from `aerset_domain.air_traffic.point_url` for the cell
that holds Cuatro Vientos, so the fixture is the answer to the request the
product sends and not to a hand-built one. Cuatro Vientos because it is where a
Spanish sample has light aircraft and helicopters low down next to approaches.

## The identifiers are REPLACED before the file is written

The raw answer carries each aircraft's registration (`r`), callsign (`flight`),
ICAO address (`hex`) and squawk. The product drops all four; this repository does
not keep them either, even in a test fixture, for the reason the product drops
them — the registration of a private light aircraft identifies a person. Each is
replaced by a SYNTHETIC value of the same shape (`EC-ZZA`, `TEST001`, `0ff001`,
`7000`) so the stripped-fields test still has something real-shaped to strip, and
everything else —positions, altitudes, tracks, categories, types, ages— stays
byte for byte what adsb.lol served. The data is ODbL: © adsb.lol contributors.

ONE call, and never in a loop: the study saw a 429 at the seventh quick call.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx2

from aerset_domain import air_traffic

OUT = Path(__file__).resolve().parents[1] / "apps" / "api" / "tests" / "fixtures" / "adsblol"

#: Cuatro Vientos (LECU). The cell, not this point, is what is asked.
POINT = (40.3708, -3.7851)


def scrub(payload: dict) -> dict:
    """Replace every identifier with a synthetic value of the same shape."""
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for n, item in enumerate(payload.get("ac", []), start=1):
        if "hex" in item:
            item["hex"] = f"0ff{n:03x}"
        if item.get("r"):
            item["r"] = f"EC-Z{letters[(n // 26) % 26]}{letters[n % 26]}"
        if item.get("flight"):
            item["flight"] = f"TEST{n:03d} "
        if item.get("squawk"):
            item["squawk"] = "7000"
    return payload


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    url = air_traffic.point_url(air_traffic.cell_of(*POINT))
    with httpx2.Client(timeout=30, headers={"User-Agent": "Aerset fixture recorder"}) as c:
        response = c.get(url)
    print(f"{url}: HTTP {response.status_code}, {len(response.content)} bytes")
    if response.status_code != 200:
        return 1
    payload = scrub(response.json())
    target = OUT / "madrid_cell.json"
    target.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{target.name}: {len(payload.get('ac', []))} aircraft")
    return 0


if __name__ == "__main__":
    sys.exit(main())
