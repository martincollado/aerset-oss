# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record the Open Glider Network answers the traffic tests replay (issue #304).

    uv run python scripts/record_ogn_fixture.py

Writes, under `apps/api/tests/fixtures/ogn/`, one gateway answer per site in
`SITES` (`<site>.xml`) and one DDB answer (`ddb.json`) for the device ids they
name — each asked EXACTLY as `aerset_api.glider_traffic` asks: the gateway URL
comes from `aerset_domain.glider_traffic.live_url` for the cell that holds the
site, and the DDB URL from `ddb_url` over `ids_to_check`. So the fixtures are the
answers to the requests the product sends, not to hand-built ones.

## The identifiers are REPLACED before anything is written

A gateway marker carries a competition number, a registration, a receiver name
(sometimes a person's), a device id and a hash; a DDB row carries the device id,
the registration, the competition number and the aircraft model. The product
drops all of them; this repository does not keep them either, even in a test
fixture. Each is replaced by a SYNTHETIC value of the same shape — the device ids
consistently in both files, so the privacy check still has something to cross —
and the receiver label `SafeSky` is kept as it came, because it is the one the
product filters on. Positions, altitudes, ages, tracks, speeds, climbs and types
stay byte for byte what OGN served; of a DDB row only `device_type`, `tracked`
and `identified` survive. The data is ODbL: Open Glider Network (glidernet.org).

A handful of calls, never in a loop: OGN is a volunteer service.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import httpx2

from aerset_domain import air_traffic, glider_traffic

OUT = Path(__file__).resolve().parents[1] / "apps" / "api" / "tests" / "fixtures" / "ogn"

#: The sites whose CELL is asked. Gliding and free-flight sites in season.
SITES = {
    # Fuentemilanos (Segovia): the gliding field under the Guadarrama.
    "fuentemilanos": (40.8886, -4.2375),
    # Algodonales (Cádiz): the paragliding site of the Sierra de Líjar.
    "algodonales": (36.8967, -5.4051),
    # Castejón de Sos (Huesca): free flight in the Pyrenees, where the positions
    # OGN relays from SafeSky showed up in the study's snapshot.
    "castejon": (42.5125, 0.4920),
}

USER_AGENT = "Aerset fixture recorder (+https://aerset.com; info@aerset.com)"


class Scrubber:
    """Synthetic replacements, stable across the files of one run."""

    def __init__(self) -> None:
        self.devices: dict[str, str] = {}
        self.receivers: dict[str, str] = {}
        self.n = 0

    def device(self, real: str) -> str:
        real = real.strip().upper()
        if real in ("", "0"):
            return "0"
        if real not in self.devices:
            self.devices[real] = f"0FF{len(self.devices) + 1:03X}"
        return self.devices[real]

    def receiver(self, real: str) -> str:
        if glider_traffic.SAFESKY_RECEIVER in real.strip().lower():
            return real
        if real not in self.receivers:
            self.receivers[real] = f"RX{len(self.receivers) + 1:02d}"
        return self.receivers[real]

    def marker(self, raw: str) -> str:
        f = raw.split(",")
        if len(f) < 14:
            return raw
        self.n += 1
        anonymous = f[2].startswith("_")
        f[2] = f"_{self.n:02x}" if anonymous else f"T{self.n}"
        f[3] = f"{self.n:08x}" if anonymous else f"EC-Z{self.n:02d}"
        f[11] = self.receiver(f[11])
        f[12] = self.device(f[12])
        f[13] = f"{0xF0000000 + self.n:08x}"
        return ",".join(f)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    scrub = Scrubber()
    real_ids: set[str] = set()
    with httpx2.Client(timeout=30, headers={"User-Agent": USER_AGENT}) as client:
        for name, point in SITES.items():
            url = glider_traffic.live_url(air_traffic.cell_of(*point))
            response = client.get(url)
            print(f"{url}: HTTP {response.status_code}, {len(response.content)} bytes")
            if response.status_code != 200:
                return 1
            body = response.text
            real_ids |= set(glider_traffic.ids_to_check(glider_traffic.positions_from(body)))
            scrubbed = re.sub(
                r'<m a="([^"]*)"', lambda m: f'<m a="{scrub.marker(m.group(1))}"', body
            )
            (OUT / f"{name}.xml").write_text(scrubbed, encoding="utf-8")
            print(f"{name}.xml: {scrubbed.count('<m ')} markers")
        ids = sorted(real_ids)
        rows: list[dict[str, str]] = []
        for start in range(0, len(ids), glider_traffic.DDB_BATCH):
            batch = ids[start : start + glider_traffic.DDB_BATCH]
            response = client.get(glider_traffic.ddb_url(batch))
            print(f"DDB ({len(batch)} ids): HTTP {response.status_code}")
            if response.status_code != 200:
                return 1
            for row in response.json().get("devices", []):
                rows.append(
                    {
                        "device_type": row.get("device_type", ""),
                        "device_id": scrub.device(row.get("device_id", "")),
                        "aircraft_model": "",
                        "registration": "",
                        "cn": "",
                        "tracked": row.get("tracked", ""),
                        "identified": row.get("identified", ""),
                    }
                )
    ddb = {"asked": [scrub.device(i) for i in ids], "devices": rows}
    (OUT / "ddb.json").write_text(json.dumps(ddb, indent=1) + "\n", encoding="utf-8")
    print(f"ddb.json: {len(ids)} ids asked, {len(rows)} registered")
    return 0


if __name__ == "__main__":
    sys.exit(main())
