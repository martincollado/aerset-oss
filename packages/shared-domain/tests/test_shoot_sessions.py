# SPDX-License-Identifier: AGPL-3.0-or-later
"""The session of a shoot's day (#341, migration 0150): vocabularies and phases.

The three vocabularies the `CHECK`s of 0150 are built from are crossed against the
domain by reading the migration's literals with `ast` (a migration imports from
neither side), and the phase of an operational line is pinned by KEY, so the three
house moments of 0094 land where the live view says they do.
"""

from __future__ import annotations

import ast
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from aerset_domain import shoot_sessions
from aerset_domain.checklists import HOUSE_TEMPLATES
from aerset_domain.enums import ChecklistState
from aerset_domain.live_alerts import Severity

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps/api/alembic/versions/0150_a_shoot_is_run_as_a_session.py"


def _literal(name: str) -> tuple[str, ...]:
    tree = ast.parse(MIGRATION.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return tuple(ast.literal_eval(node.value))
    raise AssertionError(f"{name} not in 0150")


def test_the_migrations_vocabularies_are_the_domains() -> None:
    assert _literal("_EVENT_KINDS") == shoot_sessions.EVENT_KINDS
    assert _literal("_SEVERITIES") == shoot_sessions.SEVERITIES == tuple(s.value for s in Severity)
    assert _literal("_PHASES") == shoot_sessions.PHASES
    assert _literal("_STATES") == tuple(s.value for s in ChecklistState)


@pytest.mark.parametrize(
    ("key", "phase"),
    [
        ("preflight.setup.props", "before_takeoff"),
        ("postflight.field.power-down", "after_landing"),
        ("postflight.home.logbook", "after_landing"),
        ("inflight.watch.battery", "in_flight"),
        # The day BEFORE is not a phase of the day.
        ("preshoot.batteries", "other"),
        # A tenant's own line and one typed by hand carry no moment.
        ("own.abc", "other"),
        (None, "other"),
    ],
)
def test_the_phase_of_a_line_is_read_off_its_key(key, phase) -> None:
    assert shoot_sessions.phase_of(key) == phase


def test_every_house_line_lands_in_a_phase_and_in_flight_is_empty_today() -> None:
    phases = {shoot_sessions.phase_of(item.key) for t in HOUSE_TEMPLATES for item in t.items}
    assert phases == {"before_takeoff", "after_landing", "other"}


def test_the_proposal_is_the_sessions_local_clock_and_writes_nothing() -> None:
    zone = ZoneInfo("Europe/Madrid")
    proposal = shoot_sessions.logbook_proposal(
        shoot_id="s",
        location_id="l",
        place="La Magdalena",
        started_at_local=datetime(2026, 10, 1, 9, 5, tzinfo=zone),
        ended_at_local=datetime(2026, 10, 1, 12, 40, tzinfo=zone),
        aircraft_ids=("a1", "a2"),
        alerts=3,
        checklist_marks=12,
    )
    assert (proposal.flown_on.isoformat(), proposal.start_time, proposal.end_time) == (
        "2026-10-01",
        "09:05",
        "12:40",
    )
    assert proposal.aircraft_ids == ("a1", "a2")
