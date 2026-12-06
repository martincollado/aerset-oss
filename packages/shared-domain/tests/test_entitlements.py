# SPDX-License-Identifier: AGPL-3.0-or-later
"""The plan catalogue, pinned.

Entitlements are pure data, and pure data drifts silently: a typo in a limit or
a plan added to the enum but not to PLAN_LIMITS does not fail anything until a
tenant hits it in production. These tests are the guard.

They assert the SHAPE and the INVARIANTS, not every number — the numbers are a
product decision that will change, but the ladder must always go up, every plan
must be priced, and the compliance-vs-paid split must hold.
"""

from dataclasses import fields

import pytest

from aerset_domain import entitlements as entitlements_module
from aerset_domain.entitlements import (
    ALWAYS_FREE_SAFETY,
    DEFERRED_GATES,
    PLAN_INFO,
    PLAN_LIMITS,
    Limits,
    check_deferred_feature,
    check_feature,
    check_quota,
    forecast_horizon,
    limits_for,
    opens,
    plan_above,
)
from aerset_domain.enums import Plan
from aerset_domain.errors import QuotaExceeded

LADDER = [Plan.FREE, Plan.BASIC, Plan.PRO, Plan.EXPERT]


def test_every_plan_is_priced_and_described():
    # A plan the enum knows but the catalogue does not is the silent 500:
    # limits_for(plan) would KeyError deep in a write path.
    for plan in Plan:
        assert plan in PLAN_LIMITS, f"{plan} missing from PLAN_LIMITS"
        assert plan in PLAN_INFO, f"{plan} missing from PLAN_INFO"
        assert PLAN_INFO[plan]["name"]
        assert "order" in PLAN_INFO[plan]


def test_enum_and_catalogue_agree_on_the_ladder():
    assert list(Plan) == LADDER
    order = [int(PLAN_INFO[p]["order"]) for p in LADDER]
    assert order == sorted(order) == [0, 1, 2, 3]


def test_the_ladder_never_goes_down():
    """Each step up is >= the one below on every numeric limit (None = unlimited
    = the top). A plan that gave you LESS for more money is a pricing bug."""

    def rank(value: int | None) -> float:
        return float("inf") if value is None else value

    numeric = [
        "projects",
        "shoots_per_month",
        "locations",
        "equipment",
        "portfolio_pieces",
        "clients",
        "members",
        "agent_queries_per_month",
        "storyboard_generations_per_month",
        "document_ocr_per_month",
    ]
    for field in numeric:
        values = [rank(getattr(limits_for(p), field)) for p in LADDER]
        assert values == sorted(values), f"{field} is not monotonic across the ladder"


def test_compliance_core_is_free_everywhere():
    """The safety/compliance core carries no per-plan flag at all — it is not in
    Limits, so it cannot be gated by accident. This test documents that intent:
    the fields that DO exist are the paid ones, and nothing named 'weather',
    'permits', 'logbook', 'notam' or 'extension' is among them.

    **`weather` is still on this list after issue #98, and that is the point.**
    What that issue added is `extended_forecast`, which tiers the planning
    DEPTH — how many days you can browse, how far the hourly grid reaches. There
    is deliberately no column that can turn the forecast off, cap it per month or
    gate the window verdict, because those are the shapes a plan flag would have
    to take to make somebody fly without knowing the weather. A field called
    `weather` appearing here would be exactly that, so it stays forbidden.
    """
    fields = set(limits_for(Plan.FREE).__dataclass_fields__)
    for forbidden in (
        "weather",
        "weather_per_month",
        "forecast",
        "permits",
        "logbook",
        "notam",
        "extension",
        "maintenance",
    ):
        assert forbidden not in fields


def test_the_forecast_is_tiered_by_DEPTH_and_never_by_access():
    """Issue #98, pinned by what it does NOT do.

    Three properties, and all three are about safety before they are about
    price:

      1. **Every plan has a forecast.** `extended_forecast` widens it; there is
         no value in this table that turns it off. Charging for looking at
         whether it is flyable is what this module's header forbids.
      2. **It carries no monthly cap.** A counter here would bound a cost that
         does not exist (Open-Meteo is not in `costs.METERED_PRICES`) and would
         turn query number 11 into a 402 in front of somebody about to take off.
      3. **The ladder is monotonic**, which is the issue's explicit condition: no
         higher plan sees fewer days or less detail.
    """
    columns = {col.name for col in fields(Limits)}
    for prohibida in ("weather_queries_per_month", "forecast_per_month", "forecast_days"):
        assert prohibida not in columns, (
            f"`{prohibida}` has entered Limits: a weather quota or numeric cap "
            "bounds no spend at all and can leave somebody with no answer"
        )

    days = [forecast_horizon(p)[0] for p in LADDER]
    assert days == sorted(days), f"the daily horizon is not monotonic: {days}"
    assert all(d > 0 for d in days), "no plan can be left with no forecast"
    hours = [forecast_horizon(p)[1] for p in LADDER]
    assert [float("inf") if h is None else h for h in hours] == sorted(
        float("inf") if h is None else h for h in hours
    ), f"the hourly detail is not monotonic: {hours}"


def test_only_the_top_rung_removes_the_storyboard_watermark():
    """Issue #66, and the finding that moved its rung TWICE.

    The issue asked for a mark on FREE and BASIC. On 2026-08-12 that closed
    nothing: both had `storyboards=False` since the feature opened up to PRO on
    2026-08-05, so they generated not one panel to mark and the lever would have
    been born decorative — the `COMPROBACIONES_HOY_DECORATIVAS` family, which
    that module enumerates so as not to grow it. So the lever was written as
    «Estudio marked / Productora clean».

    **And on 2026-08-13 #63 opened sketches up on Piloto, so the caveat fell
    away and the lever is the one #66 asked for**: Piloto and Estudio marked,
    Productora clean. The shape of the test does not change because it never
    pinned the number of plans that draw — it pins that **of those that draw,
    only the last one removes it**, which is the property, not the snapshot.

    FREE stays at `False` because the ladder is monotonic and because the day it
    draws too, the mark is already in place.
    """
    assert [limits_for(p).unbranded_storyboards for p in LADDER] == [False, False, False, True]
    # And where it matters: of the plans that generate, only the last removes it.
    generan = [p for p in LADDER if limits_for(p).storyboards]
    assert len(generan) >= 2, "with only one plan drawing it, this lever separates nothing"
    removed = [limits_for(p).unbranded_storyboards for p in generan]
    assert removed == [False] * (len(generan) - 1) + [True], (
        f"the mark is no longer «every plan that draws except the last one»: {removed}"
    )


def test_the_boolean_gates_do_not_close_as_the_plan_goes_up():
    """The ladder of `test_the_ladder_never_goes_down`, for the booleans.

    Without this, a paid plan could lose a feature relative to the one below and
    nothing would say so: that test only walks the numeric fields, and there are
    more gates to open now than when it was written.
    """
    for col in (c.name for c in fields(Limits) if c.type in (bool, "bool")):
        flags = [bool(getattr(limits_for(p), col)) for p in LADDER]
        assert flags == sorted(flags), f"{col} closes as the plan goes up: {flags}"


def test_free_is_the_hobbyist_funnel_made_real():
    """Realigned 2026-08-03 with the landing's hobbyist pitch: ONE project,
    UNLIMITED shoots, and the assistant with a small monthly allowance. The
    landing may only promise what this table grants — change them together."""
    free = limits_for(Plan.FREE)
    assert free.projects == 1
    assert free.shoots_per_month is None  # flying is never the metered thing
    assert free.equipment
    assert free.agent is True and free.agent_queries_per_month == 9
    # The paid capabilities stay off.
    assert free.document_ocr is False
    assert free.storyboards is False


def test_flying_is_unlimited_on_every_plan():
    """The pricing thesis: you pay for projects, gear and AI — never for
    flying. A cap on shoots in ANY plan would contradict the whole ladder."""
    for plan in LADDER:
        assert limits_for(plan).shoots_per_month is None


def test_ocr_is_the_paid_core_feature():
    assert limits_for(Plan.FREE).document_ocr is False
    # Paid from basic up, and capped on EVERY paid plan since issue #118 —
    # EXPERT read `None` here, which was not a decision, it was a leftover.
    assert limits_for(Plan.BASIC).document_ocr is True
    assert limits_for(Plan.BASIC).document_ocr_per_month == 20
    assert limits_for(Plan.EXPERT).document_ocr_per_month == 1_000


def test_agent_allowance_climbs_the_ladder_storyboards_from_basic():
    """Storyboards opened up to PRO on 2026-08-05 and to BASIC on 2026-08-13.

    They were EXPERT-only when the capability did not exist yet. With the module
    built and its cost measured — 0,041 € a sketch — the ceiling is what bounds
    the bill, not the tier: 40 sketches is 1,64 € against a 29 € subscription,
    and BASIC's five are 0,20 € against 6 €.

    **#63's repricing moved two numbers on this line** (2026-08-13): Piloto's
    assistant allowance (25 → 50) and its ink (0 → 5). Both go up, so the ladder
    stays monotonic without touching anything above. The landing may only
    promise what this table grants, so it moves with this.
    """
    assert [limits_for(p).agent for p in LADDER] == [True, True, True, True]
    # The last one was `None` —no ceiling— until issue #118. Now all four rungs
    # carry a number: EXPERT's is protective, not commercial, and its
    # calculation is in `entitlements.py`.
    assert [limits_for(p).agent_queries_per_month for p in LADDER] == [9, 50, 100, 600]
    assert [limits_for(p).storyboards for p in LADDER] == [False, True, True, True]
    # And the ink ladder goes up, never down: a better plan cannot give less.
    caps = [limits_for(p).storyboard_generations_per_month for p in LADDER]
    assert caps == [0, 5, 40, 100]


def test_check_quota_blocks_at_the_limit_and_names_the_plan():
    with pytest.raises(QuotaExceeded, match="Gratis"):
        check_quota(Plan.FREE, "projects", 1)  # at the limit, one more is too many
    # Unlimited never blocks.
    check_quota(Plan.EXPERT, "projects", 10_000)


def test_check_feature_gates_the_booleans():
    with pytest.raises(QuotaExceeded):
        check_feature(Plan.FREE, "custom_permit_rules")
    check_feature(Plan.PRO, "custom_permit_rules")  # included, does not raise


def test_the_custom_domain_is_no_longer_a_plan_capability():
    """The withdrawal of issue #157 (from #102), pinned as an ABSENCE.

    Same discipline as the crew's absent cap: what was decided NOT to leave is
    what has to be checkable, because a capability that finds its way back into
    a plan table on its own is seen by nobody until a customer buys it.

    What makes this worth writing down is what sits on the other side: the offer
    was withdrawn because **it cannot be delivered** —the TLS handshake is cut
    off by an SNI we do not know and every domain would need authorisation, a
    certificate, an entry in the map, an edit to the `HTTPRoute` and a
    deployment—, not because nobody wanted it. The day that gets automated,
    whoever puts this column back has to delete this test by hand, and that
    deletion is the conversation.

    **The opposite is NOT checked, and that is on purpose**: the tenant
    subdomain (`<slug>.lowlevel.studio`, ADR-011) was NEVER a column of this
    table because it is free on all four plans. Its not appearing here says
    nothing about it; what pins it is `test_platform_hosts.py`.
    """
    columns = {col.name for col in fields(Limits)}
    assert "custom_domain" not in columns, (
        "the custom domain is back in entitlements.py. If that is deliberate, the "
        "route, the screen and —above all— the certificate issuance that issue #102 "
        "measured as non-existent have to be put back too."
    )
    # And the capability cannot slip in through the side door: `check_feature`
    # reads an attribute, so a name that does not exist has to fail and not
    # answer «not included» in silence.
    with pytest.raises(AttributeError):
        check_feature(Plan.EXPERT, "custom_domain")


def test_the_client_book_is_capped_only_where_there_is_a_rung_above():
    """The client cap (issue #46), and the property that makes it defensible.

    It is capped because a book with tax numbers and history is COMMERCE and not
    compliance, which is the line `entitlements.py`'s header draws. What is
    checked here is the other thing: that the 402 never ends up offering an
    upgrade to somebody already at the very top. No `if` is needed anywhere
    because **PRO and EXPERT are unlimited**, so the cap can only fire where
    there IS a rung above.

    The day PRO stops being unlimited, this test falls and it has to go through
    `plan_above` the way `enforce_agent_query` does.
    """
    assert limits_for(Plan.PRO).clients is None
    assert limits_for(Plan.EXPERT).clients is None
    for plan in LADDER:
        if limits_for(plan).clients is not None:
            assert plan_above(plan) is not None, (
                f"{plan.name} caps clients and has no plan above it: the 402 would send "
                "somebody already on the top rung to /precios"
            )


def test_one_client_too_many_is_rejected_naming_the_plan():
    with pytest.raises(QuotaExceeded, match="Gratis"):
        check_quota(Plan.FREE, "clients", 3)
    check_quota(Plan.PRO, "clients", 10_000)


def test_a_shoots_crew_carries_NO_cap_on_any_plan():
    """Issue #114's decision, pinned so that it stays a decision.

    Naming the observers of an EVLOS is what makes the operation notifiable, so
    a cap there would charge for flying legally — which this module's header
    forbids. And what settles the argument is that **the cap on the people who
    need ACCESS already exists and is called `members`**: a record has no
    session, does not open the studio and consumes no seat, so a second cap
    would charge twice for the same thing under two names.

    This is a list that may only SHRINK in the opposite direction to the usual:
    the day it is decided to cap the crew, this test falls and whoever changes
    it has to rewrite the sentence above with their argument — which is exactly
    what did not happen with the member cap for months (#142).
    """
    columns = {col.name for col in fields(Limits)}
    for prohibida in ("crew", "crew_members", "observers", "flight_operators", "operators"):
        assert prohibida not in columns, (
            f"`{prohibida}` has entered Limits: if it really is capped, the header of "
            "entitlements.py has to be rewritten and it needs a counter in capacidades.ts"
        )
    assert "The crew roster and third-party operators carry NO cap" in (
        entitlements_module.__doc__ or ""
    )


def test_the_repair_log_carries_NO_cap_on_any_plan():
    """Issue #113's decision, pinned so that it stays a decision.

    Charging for recording what broke pushes people not to record it, and that
    log is exactly what gets shown when something goes wrong — so a cap there
    would put a price on what this module's header declares free. And the same
    argument as the crew's settles it from the other side: **a repair hangs off
    a piece of gear, and `equipment` already carries a cap**, so a second cap
    would charge twice for the same thing under two names.

    A list that may only SHRINK in the opposite direction to the usual: the day
    it is decided to cap this, this test falls and whoever changes it has to
    rewrite the sentence above with their argument.
    """
    columns = {col.name for col in fields(Limits)}
    for prohibida in ("repairs", "repair_parts", "repairs_per_month", "maintenance"):
        assert prohibida not in columns, (
            f"`{prohibida}` has entered Limits: if it really is capped, the header of "
            "entitlements.py has to be rewritten and it needs a counter in capacidades.ts"
        )
    assert "The repair log carries NO cap either" in (entitlements_module.__doc__ or "")


def test_the_operational_checklists_carry_NO_cap_on_any_plan():
    """Issue #229's decision, pinned so that it stays a decision.

    The three moments —the day before, before take-off, after landing— are a
    SAFETY list, so a cap there prices the one thing this module's header says
    stays free, and it fails in the direction that hurts: a checklist skipped
    because a counter ran out is worse than one that never existed, because the
    studio believed it had one. And the finisher of #113 and #114 applies
    unchanged: a checklist hangs off a SHOOT, and `shoots_per_month` is already
    capped, so a second cap would charge twice for the same thing under two names.

    The per-item switch is in here on purpose: turning off a house line is
    deciding which checks apply to your own operation, which is the same call as
    `PUT /permit-rules/{code}/toggle` — ungated on all four rungs since it
    existed, because charging for it would be charging to fly safely.

    A list that may only SHRINK in the opposite direction to the usual: the day
    it is decided to cap this, this test falls and whoever changes it has to
    rewrite the sentence above with their argument.
    """
    columns = {col.name for col in fields(Limits)}
    for prohibida in (
        "checklists",
        "checklist_templates",
        "checklist_items",
        "custom_checklists",
        "operational_checklists",
    ):
        assert prohibida not in columns, (
            f"`{prohibida}` has entered Limits: if it really is capped, the header of "
            "entitlements.py has to be rewritten and it needs a counter in capacidades.ts"
        )
    assert "The operational checklists carry NO cap either" in (entitlements_module.__doc__ or "")


# ---------------------------------------------------------------------------
# The September split and the switch that waits for the end of the beta (#306)
# ---------------------------------------------------------------------------


def test_the_september_split_is_the_owners():
    """Written as the owner decided it on 2026-09-23, rung by rung.

    Four from Piloto, one from Estudio. It is asserted by NAME and not only by the
    monotonic ladder above, because a column that slipped to Estudio would still
    be monotonic and would still charge a Piloto for what was promised to them.
    """
    from_basic = {"advanced_weather", "flight_3d", "gnss_terrain", "cadastre_heights"}
    for column in from_basic:
        assert [getattr(limits_for(p), column) for p in LADDER] == [False, True, True, True], column
    assert [limits_for(p).equipment_labels for p in LADDER] == [False, False, True, True]
    assert from_basic | {"equipment_labels"} == DEFERRED_GATES


def test_every_deferred_gate_is_a_boolean_column_some_plan_closes():
    """A deferred name that is not a door would wait for a switch that opens nothing."""
    booleans = {c.name for c in fields(Limits) if c.type in (bool, "bool")}
    assert booleans >= DEFERRED_GATES
    for gate in DEFERRED_GATES:
        assert any(not getattr(limits_for(p), gate) for p in LADDER), gate


def test_with_the_switch_OFF_no_deferred_gate_closes_on_any_plan():
    """The closed beta: every plan opens the five, Gratis included."""
    for plan in LADDER:
        for gate in DEFERRED_GATES:
            assert opens(plan, gate, gates_enforced=False), (plan, gate)
            check_deferred_feature(plan, gate, gates_enforced=False)  # does not raise


def test_with_the_switch_ON_the_plan_table_applies():
    for plan in LADDER:
        for gate in DEFERRED_GATES:
            assert opens(plan, gate, gates_enforced=True) is getattr(limits_for(plan), gate)
    with pytest.raises(QuotaExceeded) as refused:
        check_deferred_feature(Plan.FREE, "flight_3d", gates_enforced=True)
    assert "Gratis" in str(refused.value)
    assert refused.value.upgradable is True
    with pytest.raises(QuotaExceeded) as refused:
        check_deferred_feature(Plan.BASIC, "equipment_labels", gates_enforced=True, locale="en")
    assert "Piloto" in str(refused.value)
    check_deferred_feature(Plan.PRO, "equipment_labels", gates_enforced=True)


def test_the_switch_does_not_move_a_gate_that_was_already_enforced():
    """`extended_forecast` and company close exactly as before, both ways."""
    for gate in ("extended_forecast", "custom_permit_rules", "storyboards", "job_postings"):
        assert gate not in DEFERRED_GATES
        for enforced in (False, True):
            assert opens(Plan.FREE, gate, gates_enforced=enforced) is getattr(
                limits_for(Plan.FREE), gate
            )


def test_a_deferred_gate_cannot_be_closed_by_the_door_that_ignores_the_switch():
    """`check_feature` does not know the switch, so it refuses the five out loud.

    Otherwise an `enforce_feature(…, "flight_3d")` written tomorrow would close
    the door during the beta with no error anywhere — the one thing ruled out.
    """
    for gate in DEFERRED_GATES:
        with pytest.raises(ValueError, match="DEFERRED_GATES"):
            check_feature(Plan.EXPERT, gate)
    with pytest.raises(ValueError, match="not a deferred gate"):
        check_deferred_feature(Plan.FREE, "extended_forecast", gates_enforced=True)


def test_the_safety_surfaces_of_september_can_never_be_a_column():
    """The always-free half of the split, pinned by its absence.

    The shoot's traffic light, the RD 517 distances, NOTAM, visible traffic, the
    light, GNSS under an open sky, the coverage link, the shoot's 3D view and the
    policies naming aircraft: a column of `Limits` is the only shape a paywall on
    any of them could take, so none of their names may become one.
    """
    columns = {c.name for c in fields(Limits)}
    assert ALWAYS_FREE_SAFETY, "the list went empty: this test would pass by vacuity"
    assert not columns & set(ALWAYS_FREE_SAFETY), columns & set(ALWAYS_FREE_SAFETY)
