# SPDX-License-Identifier: AGPL-3.0-or-later
"""A literal count of a registry in a test is a DECISION, and it says so here.

2026-09-22, the day this was written, three tests went stale in one session
for the same reason: a fact that lives in ONE place — a registry, a map, a
flag — was repeated in a test as a literal, and when the source moved the
copy did not. `{"documents": False, "catalog": True}` copied
`PANEL_CAN_DELETE_FROM`; `toBe(11)` copied the size of the phone's `KINDS`
map; a monkeypatch set a store to a value the flag already had. Nothing red
until the source moved, and then red for a day, unseen, because the full
suite only ran on a laptop.

Two kinds of literal look identical and are not:

- **A MIRROR**: the test repeats a value it could IMPORT. That is a second
  copy of one fact, and it rots. The fix is always to derive
  (`assert flags == dict(PANEL_CAN_DELETE_FROM)`).
- **A PIN**: the test freezes the size of a CURATED registry on purpose, so
  that growing it is a deliberate act — the ten global rules, the nineteen
  regions, the seventy-four codes of Annex VI. Those literals are the point,
  and each carries a docstring saying why.

This file cannot tell them apart by reading the number, and it does not try.
What it does is refuse a NEW one until somebody has answered the question:
every `assert len(REGISTRY) == N` in a Python test, and every
`Object.keys(MAP).length).toBe(N)` in a TypeScript test, has to be in
`PINNED_WITH_REASON` with the sentence that makes it a pin. A literal that
is really a mirror has no such sentence to write, which is how the question
gets answered on the same commit instead of a day after the source moved.

The blind spot is written: a mirror written as `== {literal dict}` or as a
bare `== 11` on something other than `len()` is not caught. The three cases
of 2026-09-22 were fixed by hand; this guards the shape that recurs.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_comment_stripping import strip_comments

ROOT = Path(__file__).resolve().parents[3]

PYTHON_TEST_TREES = (
    "apps/api/tests",
    "apps/agent/tests",
    "apps/agent-admin/tests",
    "apps/mcp/tests",
    "apps/worker/tests",
    "packages/shared-domain/tests",
)
WEB_TEST_TREES = ("apps/web/src", "apps/mobile/src")

#: `assert len(REGISTRY) == N` — an UPPER_CASE name is a module constant, which
#: is what a registry is; `len(rows)` on a local is a result and not a pin.
PY_PIN = re.compile(r"assert len\(([A-Z][A-Z0-9_]+)\) == (\d+)")
#: `expect(Object.keys(MAP).length).toBe(N)` and its `values`/`entries` forms.
TS_PIN = re.compile(
    r"Object\.(?:keys|values|entries)\(([A-Za-z_][A-Za-z0-9_]*)\)\.length\)\.toBe\((\d+)\)"
)

#: Every pin that exists, keyed by (file relative to the repo, registry name),
#: with the sentence that makes it a decision. A hit not here fails the walk.
#: The list may GROW — a new curated registry is not debt — but every entry has
#: to say what growing the registry would MEAN; if the only honest sentence is
#: «it mirrors X», the test should derive from X instead of being listed here.
PINNED_WITH_REASON: dict[tuple[str, str], str] = {
    ("apps/agent/tests/test_engine.py", "PERMISSION_SHAPES"): (
        "the #223 catalogue: a shape added is a sentence the product is now forbidden to "
        "say, and it must be added in all four copies at once."
    ),
    ("apps/agent/tests/test_engine.py", "PERMISSION_SHAPES_EN"): (
        "the English half of the same catalogue; sized apart because the bench replica "
        "only carries the Spanish half."
    ),
    ("apps/api/tests/test_catalog_sources.py", "CLASS_LEANING_ON_A_HOME_PAGE"): (
        "a debt list that reached zero on 2026-08-19 and may only stay there."
    ),
    ("apps/api/tests/test_verified_lead_times.py", "GLOBAL_RULES"): (
        "the regulatory catalogue: one more rule is one more legal claim somebody has to "
        "sustain against the BOE."
    ),
    ("apps/api/tests/test_verified_lead_times.py", "WITH_A_LEAD_TIME"): (
        "the rules that carry a deadline; #35 measured five, and the sixth (night ops) "
        "was removed because no regulation backs it."
    ),
    ("packages/shared-domain/tests/test_battery_health.py", "CELL_SPREAD_PER_FLIGHT"): (
        "the measured sample of 35 real records; a trimmed list proves nothing about a fleet."
    ),
    ("packages/shared-domain/tests/test_battery_health.py", "MAX_SPEED_PER_FLIGHT"): (
        "same sample, same reason."
    ),
    ("packages/shared-domain/tests/test_battery_health.py", "HEALTH_PER_FLIGHT"): (
        "34 and not 35: one record carries no static row, and that gap is the measurement."
    ),
    ("packages/shared-domain/tests/test_job_zone_vocabulary.py", "REGIONS"): (
        "the 19 autonomous communities of the MIR form; adding one is a deliberate act in "
        "three files, never a typo that widens a public vocabulary."
    ),
    ("packages/shared-domain/tests/test_blog.py", "COVER_EXAMPLES"): (
        "the scene examples are the covers that EXIST; the count follows the published set."
    ),
    ("packages/shared-domain/tests/test_annex_vi.py", "ANNEX_VI"): (
        "decision 3 of #239: seventy-four codes and not seventy-eight, pinned from both ends."
    ),
    ("packages/shared-domain/tests/test_annex_vi.py", "SUGGESTED_CODE_BY_EVENT"): (
        "one suggestion only; a wrong one puts an official label on a report nobody chose, "
        "and adding one means arguing with the docstring's list of what was left out."
    ),
    ("apps/mobile/src/notices/feed.test.ts", "KINDS"): (
        "the cheap half of test_notice_kinds_are_named.py: the literal is what makes "
        "somebody notice a map that grew on one side only. Moves with the Python sweep."
    ),
}


def _hits() -> dict[tuple[str, str], int]:
    found: dict[tuple[str, str], int] = {}
    for tree in PYTHON_TEST_TREES:
        for path in (ROOT / tree).rglob("test_*.py"):
            if path.resolve() == Path(__file__).resolve():
                continue  # the probe snippets below are the pattern, not a pin
            body = strip_comments(path.read_text(encoding="utf-8"), lines="all")
            for m in PY_PIN.finditer(body):
                found[(str(path.relative_to(ROOT)), m.group(1))] = int(m.group(2))
    for tree in WEB_TEST_TREES:
        for path in (ROOT / tree).rglob("*.test.ts*"):
            body = strip_comments(path.read_text(encoding="utf-8"), lines="all")
            for m in TS_PIN.finditer(body):
                found[(str(path.relative_to(ROOT)), m.group(1))] = int(m.group(2))
    return found


def test_every_literal_registry_size_is_a_written_decision() -> None:
    strays = sorted(k for k in _hits() if k not in PINNED_WITH_REASON)
    assert not strays, (
        f"Literal registry sizes with no written reason: {strays}. Is it a PIN (a curated "
        "registry whose growth must be a deliberate act) or a MIRROR (a value the test could "
        "import)? A pin goes in PINNED_WITH_REASON with the sentence that makes it one; a "
        "mirror is derived from its source instead — see the header of this file."
    )


def test_the_reason_list_names_only_pins_that_exist() -> None:
    """An entry whose pin is gone is a sentence about nothing; delete it."""
    gone = sorted(k for k in PINNED_WITH_REASON if k not in _hits())
    assert not gone, f"PINNED_WITH_REASON names pins that no longer exist: {gone}"


def test_every_reason_is_a_sentence() -> None:
    assert all(len(v.strip()) > 20 for v in PINNED_WITH_REASON.values())


@pytest.mark.parametrize(
    ("snippet", "expected"),
    [
        ("assert len(SOME_REGISTRY) == 7\n", {"SOME_REGISTRY": 7}),
        ("    assert len(rows) == 7\n", {}),  # a local result, not a registry
        ("assert len(SOME_REGISTRY) == expected\n", {}),  # derived, not literal
        ("expect(Object.keys(KINDS).length).toBe(11);\n", {"KINDS": 11}),
        ("expect(Object.keys(KINDS).length).toBe(Object.keys(other).length);\n", {}),
    ],
)
def test_the_pattern_bites_and_only_on_literals(snippet: str, expected: dict[str, int]) -> None:
    """The probe: a sweep that finds nothing is indistinguishable from one that does not look."""
    pat = TS_PIN if "expect(" in snippet else PY_PIN
    assert {m.group(1): int(m.group(2)) for m in pat.finditer(snippet)} == expected
