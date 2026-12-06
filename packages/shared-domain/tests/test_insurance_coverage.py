# SPDX-License-Identifier: AGPL-3.0-or-later
"""The five states of a unit's insurance coverage, and the words that may not appear.

Issue #281. `aerset_domain.insurance_coverage` is pure, so the states are pinned
here with dates and lists and no database. Three things are asserted:

1. **The boundaries.** «Caduca pronto» begins on the SAME day the daily expiry
   notice starts warning (`jobs/document_expiry.py::HORIZON_DAYS`), read from that
   file and not transcribed — a chip that says «vigente» while the bell says «caduca
   en 30 días» is two screens disagreeing about one paper.
2. **The aggregation**: the best policy on record wins and nothing is lost —
   an expired policy beside a valid one leaves the unit VALID.
3. **The voice (#223).** No web catalogue may say a unit «no está asegurada»: the
   product only knows what was filed, so the sentence for `NONE` is «ninguna póliza
   registrada nombra…». `test_no_promises.py` guards permission shapes in general;
   this guards the one this feature would be tempted to write.
"""

from __future__ import annotations

import ast
import re
from datetime import date, timedelta

import pytest
from test_comment_stripping import ROOT

from aerset_domain.insurance_coverage import (
    BEST_FIRST,
    EXPIRING_SOON_DAYS,
    CoverageState,
    NamedPolicy,
    coverage_state,
    policy_state,
)

TODAY = date(2026, 9, 23)
WORKER_JOB = ROOT / "apps/worker/src/aerset_worker/jobs/document_expiry.py"
WEB_CATALOGUES = (
    ROOT / "apps/web/src/lib/i18n/es.ts",
    ROOT / "apps/web/src/lib/i18n/en.ts",
)


def _in(days: int | None) -> date | None:
    return None if days is None else TODAY + timedelta(days=days)


class TestOnePolicyAgainstToday:
    @pytest.mark.parametrize(
        ("days", "expected"),
        [
            (None, CoverageState.UNDATED),
            (-1, CoverageState.EXPIRED),
            (-400, CoverageState.EXPIRED),
            # Ending TODAY is still in force today, and it is the soonest «soon».
            (0, CoverageState.EXPIRING_SOON),
            (1, CoverageState.EXPIRING_SOON),
            (EXPIRING_SOON_DAYS, CoverageState.EXPIRING_SOON),
            (EXPIRING_SOON_DAYS + 1, CoverageState.VALID),
            (365, CoverageState.VALID),
        ],
    )
    def test_the_state_of_a_policy(self, days, expected):
        assert policy_state(_in(days), TODAY) is expected

    def test_a_policy_is_never_none(self):
        """`NONE` means nothing names the unit; a policy that exists cannot be it."""
        for days in (None, -1, 0, 10, 100):
            assert policy_state(_in(days), TODAY) is not CoverageState.NONE


class TestTheUnitTakesItsBestPolicy:
    def test_nothing_named_is_none(self):
        assert coverage_state([], TODAY) is CoverageState.NONE

    @pytest.mark.parametrize(
        ("expiries", "expected"),
        [
            ([-1, 200], CoverageState.VALID),
            ([-1, 10], CoverageState.EXPIRING_SOON),
            ([-1, None], CoverageState.UNDATED),
            ([None, 10], CoverageState.EXPIRING_SOON),
            ([-5, -1], CoverageState.EXPIRED),
            ([200, 10, None, -1], CoverageState.VALID),
        ],
    )
    def test_the_best_evidence_on_record_wins(self, expiries, expected):
        policies = [NamedPolicy(str(i), _in(d)) for i, d in enumerate(expiries)]
        assert coverage_state(policies, TODAY) is expected

    def test_the_order_is_written_once_and_covers_every_policy_state(self):
        assert set(BEST_FIRST) == set(CoverageState) - {CoverageState.NONE}
        assert BEST_FIRST[0] is CoverageState.VALID


class TestSoonMeansTheSameAsTheBell:
    def test_the_horizon_is_the_expiry_notices(self):
        """Read from the worker's source with `ast`: the worker is another app and
        `shared-domain` may not import it."""
        tree = ast.parse(WORKER_JOB.read_text(encoding="utf-8"))
        values = [
            node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "HORIZON_DAYS" for t in node.targets)
            and isinstance(node.value, ast.Constant)
        ]
        assert values == [EXPIRING_SOON_DAYS], (
            f"document_expiry.HORIZON_DAYS is {values} and «caduca pronto» begins at "
            f"{EXPIRING_SOON_DAYS}: the chip and the bell would disagree about one paper"
        )


#: Ways of saying a unit IS NOT insured. The product cannot know that: it knows
#: which policies were FILED. Accent-folded before matching.
_NOT_INSURED = re.compile(
    r"no\s+esta\s+asegurad|sin\s+seguro\b|no\s+tiene\s+seguro|not\s+insured|uninsured"
)


def _fold(text: str) -> str:
    return (
        text.lower()
        .replace("á", "a")
        .replace("é", "e")
        .replace("í", "i")
        .replace("ó", "o")
        .replace("ú", "u")
    )


class TestTheVoice:
    @pytest.mark.parametrize("catalogue", WEB_CATALOGUES, ids=lambda p: p.name)
    def test_no_catalogue_says_a_unit_is_not_insured(self, catalogue):
        found = _NOT_INSURED.findall(_fold(catalogue.read_text(encoding="utf-8")))
        assert not found, (
            f"{catalogue.name} says {found}. The product knows what was FILED: say "
            "«ninguna póliza registrada nombra…» / «no policy on file names…» (#223)"
        )

    def test_the_probe_bites(self):
        assert _NOT_INSURED.search(_fold("Esta aeronave no está asegurada"))
        assert _NOT_INSURED.search(_fold("This aircraft is not insured"))
        assert not _NOT_INSURED.search(_fold("Ninguna póliza registrada nombra esta aeronave"))

    @pytest.mark.parametrize("catalogue", WEB_CATALOGUES, ids=lambda p: p.name)
    def test_the_none_sentence_names_the_gap(self, catalogue):
        """The destination form is there, in both languages."""
        text = _fold(catalogue.read_text(encoding="utf-8"))
        assert "ninguna poliza registrada" in text or "no policy on file" in text
