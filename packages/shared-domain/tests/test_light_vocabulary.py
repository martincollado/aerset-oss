# SPDX-License-Identifier: AGPL-3.0-or-later
"""The storyboard's time-of-day slugs, crossed with the light table that reads them.

Issue #279. `apps/web/src/lib/light.ts::PARTS_BY_TIME_OF_DAY` decides which of the
day's hours a storyboard frame is shown, keyed by `time_of_day`. Those keys are
`aerset_domain.storyboard.TIMES_OF_DAY`'s slugs, written a second time in
TypeScript because an island cannot import Python. A slug renamed on one side
and not the other breaks nothing visible: the frame falls back to sunrise and
sunset, which is true of any day, and nobody notices the golden hour is gone.
So the two are crossed here, in the direction that can drift.
"""

from __future__ import annotations

import re
from pathlib import Path

from aerset_domain.storyboard import TIMES_OF_DAY

ROOT = Path(__file__).resolve().parents[3]
LIGHT_TS = ROOT / "apps/web/src/lib/light.ts"

_TABLE = re.compile(r"PARTS_BY_TIME_OF_DAY[^=]*=\s*\{(?P<body>.*?)\n\};", re.S)
_KEY = re.compile(r"^\s*([a-z_ñ]+)\s*:", re.M)


def _keys(source: str) -> set[str]:
    match = _TABLE.search(source)
    assert match, "PARTS_BY_TIME_OF_DAY is no longer where this test reads it"
    return set(_KEY.findall(match.group("body")))


def test_every_slug_the_light_table_reads_is_a_storyboard_slug() -> None:
    keys = _keys(LIGHT_TS.read_text(encoding="utf-8"))
    assert keys, "an empty table would pass vacuously"
    assert keys <= set(TIMES_OF_DAY), keys - set(TIMES_OF_DAY)
    # The four the issue is about are there: the light is what they MEAN.
    assert {"amanecer", "hora_dorada", "atardecer", "noche"} <= keys


def test_the_probe_sees_a_slug_that_does_not_exist() -> None:
    probe = "export const PARTS_BY_TIME_OF_DAY = {\n  golden_hour: ['bothGolden'],\n};"
    assert _keys(probe) == {"golden_hour"}
    assert not _keys(probe) <= set(TIMES_OF_DAY)
