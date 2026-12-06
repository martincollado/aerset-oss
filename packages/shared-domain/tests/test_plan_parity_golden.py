# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan limits and the exact 402 of every (plan, resource), frozen before they moved (#611, F1b).

The open-core epic moves WHO answers «how many» (the `Entitlements` extension point) without
changing a single number or sentence a Cloud studio sees. This file is the guard: it renders every
plan against every `Limits` column and records the limit, whether it is a refusal, the exact es/en
text and `upgradable`, in `golden/plan_parity.json`, taken from the code as it stood BEFORE the
seam. It must pass unchanged afterwards. To change a plan on purpose, regenerate it:

    UPDATE_GOLDEN=1 uv run pytest packages/shared-domain/tests/test_plan_parity_golden.py
"""

import dataclasses
import json
import os
from pathlib import Path

from aerset_domain.entitlements import (
    DEFERRED_GATES,
    PLACES_SESSIONS_PER_MONTH,
    Plan,
    check_deferred_feature,
    check_feature,
    check_quota,
    limits_for,
    plan_above,
)
from aerset_domain.errors import QuotaExceeded
from aerset_domain.messages import quota_messages

GOLDEN = Path(__file__).parent / "golden" / "plan_parity.json"
LOCALES = ("es", "en")


def _refusal(call, *args, **kwargs) -> dict | None:
    try:
        call(*args, **kwargs)
    except QuotaExceeded as exc:
        return {"status": exc.status_code, "message": str(exc), "upgradable": exc.upgradable}
    return None


def _render() -> dict:
    out: dict = {}
    for plan in Plan:
        limits = dataclasses.asdict(limits_for(plan))
        above = plan_above(plan)
        entry: dict = {
            "limits": limits,
            "above": above.value if above is not None else None,
            "places_sessions": PLACES_SESSIONS_PER_MONTH[plan],
            "refusals": {},
        }
        for resource, value in limits.items():
            for locale in LOCALES:
                if isinstance(value, bool) or value is None:
                    if value is False and resource not in DEFERRED_GATES:
                        refusal = _refusal(check_feature, plan, resource, locale=locale)
                    elif value is False:
                        refusal = _refusal(
                            check_deferred_feature,
                            plan,
                            resource,
                            gates_enforced=True,
                            locale=locale,
                        )
                    else:
                        refusal = None
                elif isinstance(value, int):
                    refusal = _refusal(check_quota, plan, resource, value, locale=locale)
                else:
                    refusal = None
                entry["refusals"][f"{resource}/{locale}"] = refusal
        entry["job_posting_sentence"] = {
            locale: quota_messages(locale).job_posting_not_in_plan for locale in LOCALES
        }
        out[plan.value] = entry
    return out


def test_every_plan_and_resource_matches_the_golden_file() -> None:
    rendered = json.loads(json.dumps(_render(), sort_keys=True, ensure_ascii=False))
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(rendered, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    assert GOLDEN.exists(), "golden file missing: run with UPDATE_GOLDEN=1"
    assert rendered == json.loads(GOLDEN.read_text())


def test_the_golden_file_has_teeth() -> None:
    """A file with no refusal in it would pass for ever: the cap, the feature and the gate."""
    golden = json.loads(GOLDEN.read_text())
    refusals = [r for p in golden.values() for r in p["refusals"].values() if r]
    assert len(refusals) > 100
    assert {r["status"] for r in refusals} == {402}
    assert set(golden) == {p.value for p in Plan}


def test_a_refusal_with_a_plan_is_check_quotas_sentence_and_without_one_the_instances() -> None:
    from aerset_domain.entitlements import refuse_feature, refuse_quota

    plan = Plan.BASIC
    for locale in LOCALES:
        with_plan = refuse_quota(3, "Estudio", True, "projects", locale=locale)
        assert with_plan.upgradable is True and "Estudio" in str(with_plan)
        bare = refuse_quota(3, None, True, "projects", locale=locale)
        assert bare.upgradable is False and "Estudio" not in str(bare)  # never offers a ladder
        assert str(bare) != str(with_plan)
        off = refuse_feature(None, True, "custom_permit_rules", locale=locale)
        assert off.upgradable is False
    # The same words `check_quota` says for a real plan and its real cap.
    limit = limits_for(plan).projects
    assert limit is not None
    expected = _refusal(check_quota, plan, "projects", limit, locale="es")
    from aerset_domain.entitlements import PLAN_INFO

    got = refuse_quota(limit, PLAN_INFO[plan]["name"], True, "projects", locale="es")
    assert expected is not None and str(got) == expected["message"]
