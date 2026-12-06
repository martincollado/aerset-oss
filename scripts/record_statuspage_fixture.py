# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record the Cloudflare status-page components the service-health tests replay.

    uv run python scripts/record_statuspage_fixture.py

Writes `packages/shared-domain/tests/fixtures/cloudflare_components.json`: the real
`https://www.cloudflarestatus.com/api/v2/components.json` (176 KB, 480 components,
mostly points of presence) cut down to the records the tests read, each kept byte
for byte as Cloudflare served it:

- the three components we use (`aerset_domain.services_catalog`, `cloudflare`),
  plus the other neighbours of their names ("DNS Updates", "Email Sending", ...)
  so that an exact match is tested against near misses;
- the group headers (`group: true`), including the regional ones that are on
  `major_outage` when this is recorded — the very reading that made the global
  indicator «Partial System Outage» for four days (2026-10-04..08);
- a few points of presence in each state.

`_recorded` says when it was fetched. One call, never in a loop.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx2

from aerset_domain.services_inventory import SERVICES

URL = "https://www.cloudflarestatus.com/api/v2/components.json"
OUT = (
    Path(__file__).resolve().parents[1]
    / "packages"
    / "shared-domain"
    / "tests"
    / "fixtures"
    / "cloudflare_components.json"
)
NEIGHBOURS = ("DNS Updates", "Email Sending", "Secondary DNS", "Zero Trust", "Argo Smart Routing")
#: Points of presence kept: one per state, if the page has one.
POPS_PER_STATUS = 2


def main() -> None:
    mine = next(s for s in SERVICES if s.id == "cloudflare").probe.products
    page = httpx2.get(URL, timeout=15).raise_for_status().json()
    kept, seen = [], {}
    for c in page["components"]:
        if c["name"] in mine or c["name"] in NEIGHBOURS or c.get("group"):
            kept.append(c)
        elif c.get("group_id") and seen.get(c["status"], 0) < POPS_PER_STATUS:
            seen[c["status"]] = seen.get(c["status"], 0) + 1
            kept.append(c)
    out = {
        "_recorded": f"{datetime.now(tz=UTC):%Y-%m-%d %H:%M} UTC from {URL}, cut down",
        "page": page["page"],
        "components": kept,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(kept)} of {len(page['components'])} components -> {OUT}")


if __name__ == "__main__":
    main()
