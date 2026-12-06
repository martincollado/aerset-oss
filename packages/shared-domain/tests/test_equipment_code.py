# SPDX-License-Identifier: AGPL-3.0-or-later
"""The short code of a piece of kit, and its kit line (issue #371).

The folding is written twice — `aerset_domain/equipment_code.py` for the API and
`packages/live-core/scan.ts` for the two clients that read a scanned code — and once
more as a literal in migration 0157. This file pins the three to each other:

- the SAME fixture (`packages/live-core/fixtures/equipment_codes.json`) runs here and
  in `apps/web/src/lib/live-scan.test.ts`;
- the alphabet and the length of the TS module and of the migration are read off the
  files (a migration imports from no module) and must be the domain's;
- the kit lines mirror the assignment and live in «antes de despegar».
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from aerset_domain import equipment_code, kit_checklist, shoot_sessions
from aerset_domain.checklists import moment_of

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "packages" / "live-core" / "fixtures" / "equipment_codes.json"
SCAN_TS = ROOT / "packages" / "live-core" / "scan.ts"
MIGRATION = next(
    (ROOT / "apps" / "api" / "alembic" / "versions").glob(
        "*_each_piece_of_kit_gets_a_short_code.py"
    )
)
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["normalize"], ids=lambda c: repr(c["input"]))
def test_normalize_folds_what_a_person_types(case):
    assert equipment_code.normalize(case["input"]) == case["expected"]


def test_the_alphabet_is_crockfords_and_has_no_ambiguous_letter():
    assert len(equipment_code.ALPHABET) == 32
    assert len(set(equipment_code.ALPHABET)) == 32
    assert not set("ILOU") & set(equipment_code.ALPHABET)


def test_the_ts_half_says_the_same_alphabet_and_length():
    source = SCAN_TS.read_text(encoding="utf-8")
    alphabet = re.search(r"CODE_ALPHABET = '([^']+)'", source)
    length = re.search(r"CODE_LENGTH = (\d+)", source)
    assert alphabet and alphabet.group(1) == equipment_code.ALPHABET
    assert length and int(length.group(1)) == equipment_code.CODE_LENGTH


def test_the_migration_carries_the_same_literals():
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    values = {
        node.targets[0].id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
    }
    assert values["_ALPHABET"] == equipment_code.ALPHABET
    assert values["_LENGTH"] == equipment_code.CODE_LENGTH


def test_a_short_link_fits_a_version_3_symbol_at_level_m_on_every_origin():
    """42 bytes of room at version 3-M; the longest origin we serve stays under it."""
    for origin in ("https://app.aerset.com", "https://app.aerset.app", "http://localhost:4321"):
        payload = f"{origin}{equipment_code.SHORT_PATH}{'X' * equipment_code.CODE_LENGTH}"
        assert len(payload.encode()) <= 42, payload


# --- the kit lines -------------------------------------------------------------------------


def _piece(pid: str, category: str, model: str = "M", serial: str | None = None):
    return kit_checklist.Piece(id=pid, category=category, brand="DJI", model=model, serial=serial)


def test_a_kit_key_is_namespaced_and_fits_the_column():
    key = kit_checklist.key_for("019F8EC6-5398-7000-8000-0000000000AB")
    assert key == "equipment.019f8ec6-5398-7000-8000-0000000000ab"
    assert len(key) <= 80
    assert kit_checklist.equipment_id_of(key) == "019f8ec6-5398-7000-8000-0000000000ab"
    assert kit_checklist.equipment_id_of("preflight.setup.props") is None
    assert kit_checklist.equipment_id_of("equipment.") is None


def test_a_kit_line_is_before_takeoff_and_claims_no_house_moment():
    key = kit_checklist.key_for("a")
    assert shoot_sessions.phase_of(key) == "before_takeoff"
    assert moment_of(key) is None


def test_the_plan_adds_the_missing_in_order_and_removes_only_untouched_lines():
    pieces = [
        _piece("b", "BATTERY", "Batería"),
        _piece("r", "REMOTE", "RC 2"),
        _piece("d", "DRONE_STAB", "Mini 4 Pro", "SN1"),
    ]
    existing = [
        kit_checklist.Line(item_id="l-r", equipment_id="r", state="TODO"),
        kit_checklist.Line(item_id="l-gone-todo", equipment_id="x", state="TODO"),
        kit_checklist.Line(item_id="l-gone-done", equipment_id="y", state="DONE"),
        kit_checklist.Line(item_id="l-gone-na", equipment_id="z", state="N_A"),
    ]
    plan = kit_checklist.plan(pieces, existing)
    assert [p.id for p in plan.add] == ["d", "b"]
    assert plan.remove == ("l-gone-todo",)
    complete = [
        *existing,
        kit_checklist.Line(item_id="1", equipment_id="d", state="TODO"),
        kit_checklist.Line(item_id="2", equipment_id="b", state="TODO"),
    ]
    assert kit_checklist.plan(pieces, complete).add == ()


def test_the_label_is_the_name_and_the_serial():
    assert kit_checklist.label_of(_piece("d", "DRONE_STAB", "Mini 4 Pro", " SN1 ")) == (
        "DJI Mini 4 Pro · SN1"
    )
    assert kit_checklist.label_of(_piece("b", "BATTERY", "Batería")) == "DJI Batería"
    assert len(kit_checklist.label_of(_piece("x", "ACCESSORY", "x" * 400))) == 300


def test_the_section_is_ours_and_served_in_the_readers_language():
    assert kit_checklist.section_in("es") == "Equipo"
    assert kit_checklist.section_in("en") == "Kit"
    assert kit_checklist.section_in("de") == "Equipo"  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
