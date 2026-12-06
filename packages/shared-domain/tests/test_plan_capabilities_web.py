# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the studio MARKS as paid, against `entitlements.py` (issue #65).

`test_plan_limits_web.py`, next door, checks that the NUMBERS of the pricing table
are the ones that refuse. This checks the other thing: that the screen knows how to
COUNT whatever that table says — that no paid feature is left unmarked and that no
quota is left without a counter. Both fail equally quietly, and both end up in the
same place: the first news of a cap is the 402, which is how an honest plan reads as
a broken product.

## Which oversight each test catches, in one line

  - Adding a paid gate to `Limits` and not naming it in `capacidades.ts`: the
    navigation does not mark it and there is no notice to show. Nobody finds out
    until the first customer.
  - Adding a quota to `Limits` and not giving it a label: the Ajustes grid does not
    paint it (`if (!item) return null`), so the cap exists and is not seen.
  - Giving it a label and not publishing it in `/v1/tenant`: the grid does not paint
    it either, on the same line, and from the web it cannot be told from the
    previous case.
  - Naming a capability that no column of `Limits` gates: a notice that is never
    shown, or worse, one that is always shown.
  - Changing the ORDER of the plans in `planes.ts`: «which plan opens this» and
    `nextMemberRung` walk that list as it is, so an order other than the
    ladder's sends somebody to a plan that does not open it.

## What is NOT checked

The wording. The names and the sentences of `capacidades.ts` are prose and refuse
nothing; what is checked is that there is an entry for each thing a plan can close.
Same frontier as the file next door.

And it is not checked from the browser's side: this is file reading, like
`test_brand.py` and `test_web_tokens.py`, because Python is the only place that has
both trees in front of it.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest

from aerset_domain.entitlements import PLAN_INFO, PLAN_LIMITS, Limits
from aerset_domain.enums import Plan

#: `packages/shared-domain/tests/` → repository root.
ROOT = Path(__file__).resolve().parents[3]
WEB = ROOT / "apps" / "web" / "src"
CAPACIDADES_TS = WEB / "lib" / "capacidades.ts"
PLANES_TS = WEB / "lib" / "planes.ts"
ENTITLEMENTS_PY = ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "entitlements.py"
#: The two files the usage payload is split between: the absolute counts come from
#: the `COUNTED` dictionary of `tenancy.py` and the monthly ones are written in
#: `_build`. Both are read, because the split is an implementation detail and what
#: is checked is that the name travels.
API_USAGE = (
    ROOT / "apps" / "api" / "src" / "aerset_api" / "tenancy.py",
    ROOT / "apps" / "api" / "src" / "aerset_api" / "routes" / "tenant.py",
)

#: `members` does NOT appear in the counter grid and that is not an oversight: it
#: has its own panel in Ajustes, with the free seats and what to do when there are
#: none left (`membership.ts`). One more card saying «3/5» next to it would be the
#: same number twice and one of the two would end up out of date.
#:
#: A written exception, and one of those that **may only shrink**.
WITHOUT_ITS_OWN_CARD: frozenset[str] = frozenset({"members"})

_MAPPING = re.compile(r"export const (RECUENTOS|CUPOS_MENSUALES)[^=]*=\s*\{(.*?)\n\};", re.DOTALL)
_KEY = re.compile(r"^\s*(\w+):", re.M)
#: The keys of the `CAPACIDADES` object, which are columns of `Limits`.
_CAPACIDADES = re.compile(r"export const CAPACIDADES = \{(.*?)\n\} satisfies", re.DOTALL)
_ENTRY = re.compile(r"^  (\w+): \{", re.M)
#: The order of the ladder exactly as the web writes it. It anchors the whole line
#: —the `key: 'X',` of each entry of `PLANES`— so as not to be confused with the
#: `interface`'s union nor with a `plan.key === 'FREE'` further down.
_WEB_ORDER = re.compile(r"^\s+key: '(FREE|BASIC|PRO|EXPERT)',$", re.M)


def _text(path: Path) -> str:
    if not path.exists():  # pragma: no cover - only if the file is moved
        pytest.skip(f"no está {path}: este test necesita el repo entero")
    return path.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def capacidades_ts() -> str:
    return _text(CAPACIDADES_TS)


def _boolean_fields() -> list[str]:
    """The GATES: boolean columns of `Limits`.

    `field.type` may be the type or its name depending on how the annotations are
    evaluated (PEP 649), so both forms are accepted: this cannot be left empty
    silently the day it changes, because an empty list would make every test below
    pass.
    """
    fields = [c.name for c in dataclasses.fields(Limits) if c.type in (bool, "bool")]
    assert fields, "not one boolean column of Limits was recognised: review this test"
    return fields


def _numeric_fields() -> list[str]:
    """The COUNTERS: everything that is measured (`int` or `int | None`)."""
    return [c.name for c in dataclasses.fields(Limits) if c.name not in _boolean_fields()]


def _closable_gates() -> set[str]:
    """Gates that some plan does NOT include — i.e. what has to be marked.

    A gate that is open in all four plans (today `agent`) is not marked anywhere,
    and it is not an oversight: there is nothing closed to show. What separates it
    from the rest is this computation, not a hand-written list — the day a plan
    closes the assistant, that capability becomes mandatory here without anybody
    having to remember.
    """
    return {
        field
        for field in _boolean_fields()
        if any(not getattr(PLAN_LIMITS[plan], field) for plan in Plan)
    }


def test_every_feature_some_plan_closes_is_marked(capacidades_ts):
    """The heart of the matter, in both directions.

    If there is one too many, there is a notice written that is never shown (or that
    is always shown, which is worse). If one is missing, there is a paid feature the
    studio marks nowhere and whose first news is the 402.
    """
    block = _CAPACIDADES.search(capacidades_ts)
    assert block, "`export const CAPACIDADES` is not found in capacidades.ts"
    escritas = set(_ENTRY.findall(block.group(1)))
    assert escritas, "the pattern no longer finds a single capability: review it"

    esperadas = _closable_gates()
    assert escritas == esperadas, (
        "capacidades.ts and entitlements.py do not say the same thing about what can be "
        f"closed off. Missing: {sorted(esperadas - escritas)}. "
        f"Extra: {sorted(escritas - esperadas)}"
    )


def test_no_marked_capability_is_a_made_up_column(capacidades_ts):
    """The key HAS to be the column that decides, or the notice reads nothing.

    In TypeScript the `satisfies Partial<Record<LimitKey, …>>` already prevents it,
    but `LimitKey` comes from `planes.ts` and not from here: this is what ties the
    three together.
    """
    block = _CAPACIDADES.search(capacidades_ts)
    assert block
    columns = {c.name for c in dataclasses.fields(Limits)}
    for key in _ENTRY.findall(block.group(1)):
        assert key in columns, f"«{key}» is not a column of entitlements.Limits"


def test_everything_that_is_measured_has_a_label(capacidades_ts):
    """A cap with no counter is the whole issue: it is discovered by crashing into it."""
    maps = {name: set(_KEY.findall(body)) for name, body in _MAPPING.findall(capacidades_ts)}
    assert set(maps) == {"RECUENTOS", "CUPOS_MENSUALES"}, (
        f"expected the two label maps in capacidades.ts, found {sorted(maps)}"
    )
    with_a_label = maps["RECUENTOS"] | maps["CUPOS_MENSUALES"] | WITHOUT_ITS_OWN_CARD
    missing = set(_numeric_fields()) - with_a_label
    assert not missing, (
        f"these caps from entitlements.py have no label in capacidades.ts, so "
        f"Ajustes does not paint them and nobody sees their usage: {sorted(missing)}"
    )


def test_the_monthly_ones_are_in_the_monthly_map(capacidades_ts):
    """`shoots_per_month` and company reset on the 1st, and the label says so («este
    mes»). In the wrong map the label lies about when it goes back to zero, which is
    the only question whoever is looking at the counter asks."""
    maps = {name: set(_KEY.findall(body)) for name, body in _MAPPING.findall(capacidades_ts)}
    mensuales = {c for c in _numeric_fields() if c.endswith("_per_month")}
    mal = mensuales & maps["RECUENTOS"]
    assert not mal, f"these are monthly and they are in RECUENTOS: {sorted(mal)}"
    assert not (maps["CUPOS_MENSUALES"] - mensuales), (
        f"this is not monthly and it is in CUPOS_MENSUALES: "
        f"{sorted(maps['CUPOS_MENSUALES'] - mensuales)}"
    )


def test_the_api_publishes_the_usage_of_everything_it_measures():
    """The label is not enough: the card is painted with whatever `/v1/tenant` brings.

    `Object.entries(USAGE_LABELS)` skips the one that does not arrive (`if (!item)
    return null`), so a cap with a label and no datum gives no error: it simply does
    not appear, and from the screen it cannot be told from not having declared it.
    The check is TEXTUAL —the resource name, written in `_build`— because importing
    the route would pull in FastAPI and the whole database to read eight strings.
    """
    source = "\n".join(_text(path) for path in API_USAGE)
    missing = [c for c in _numeric_fields() if f'"{c}"' not in source]
    assert not missing, (
        f"these caps do not travel in /v1/tenant, so Ajustes cannot paint their counter: {missing}"
    )


def test_the_webs_ladder_is_in_ORDER():
    """«Which plan opens this» is answered by walking `PLANES` downwards.

    The real order is `PLAN_INFO['order']`. If the web reordered that list —for
    aesthetics, to put the highlighted one first—, `capacidades.openedBy` and
    `membership.nextMemberRung` would start proposing a plan that opens
    nothing, without anything failing.
    """
    escalera = [p.name for p in sorted(Plan, key=lambda p: int(PLAN_INFO[p]["order"]))]
    assert _WEB_ORDER.findall(_text(PLANES_TS)) == escalera


def test_the_free_core_promise_rests_on_something():
    """`FREE_CORE` says on screen that compliance is not charged for.

    It is the other half of the issue —that almost the whole core is free on purpose
    is a selling point that is told nowhere today— and it is the only sentence of
    `capacidades.ts` that asserts something about the product rather than about the
    table. Its backing is the decision written in the header of `entitlements.py`;
    the day planning a legal flight is charged for, that sentence changes, this
    falls, and whoever changes it gets all the way to the screen that promises it.
    Without this it would be a loose promise in a template.
    """
    assert "The compliance core is free for everyone on purpose" in _text(ENTITLEMENTS_PY)
    assert "FREE_CORE" in _text(CAPACIDADES_TS)


def test_no_screen_decides_on_its_own_what_is_paid():
    """The failure that opened this issue, with a name and a surname.

    `/studio/normativa` decided with `tenant.plan !== 'FREE'` and it was WRONG:
    `custom_permit_rules` does not enter Basic either, so a Basic was painted the
    whole «nueva regla propia» form only to be answered 402 on save. It is not that
    it drifted with time: it was born wrong, and nothing said so.

    The signal is comparing a plan with a literal. `planes.ts` and `capacidades.ts`
    are left out —there the plan keys are the data, not a decision— and so are the
    web's own tests.
    """
    sospechosa = re.compile(r"""plan\s*(===|!==)\s*['"](FREE|BASIC|PRO|EXPERT)['"]""")
    allowed = {"lib/planes.ts", "lib/capacidades.ts", "lib/membership.ts"}
    repeat_offenders: dict[str, list[str]] = {}
    for path in sorted(WEB.rglob("*")):
        if path.suffix not in (".astro", ".ts", ".tsx") or not path.is_file():
            continue
        relative = str(path.relative_to(WEB))
        if relative in allowed:
            continue
        found_ones = sospechosa.findall(path.read_text(encoding="utf-8"))
        if found_ones:
            repeat_offenders[relative] = [f"{a} {b}" for a, b in found_ones]
    assert not repeat_offenders, (
        "these screens decide what is paid for by comparing the plan against a literal, "
        "instead of asking capacidades.ts —which reads it from entitlements.py—: "
        f"{repeat_offenders}"
    )
