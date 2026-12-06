# SPDX-License-Identifier: AGPL-3.0-or-later
"""The storage add-on is never sold below what it costs (#383 F3, decision 2).

A pack rides the PLAN's invoice, so its marginal Stripe cost is the percentages
(premium card + Billing) and not a second fixed fee. Its cost is the bytes it
lets a studio keep, at the Madrid list price (`costs.storage_gb_month`, verified
2026-10-02). The download cap does not grow with the packs (it is the plan's), so
a pack adds no egress.

What this pins is the reason the founders' coupon must not reach the packs: at
50 % off the top tier (1,25 € → 0,625 €) a full pack costs more than it brings.
"""

from __future__ import annotations

import pytest

from aerset_domain.costs import (
    METERED_PRICES,
    STRIPE_BILLING_PERCENT,
    STRIPE_CARD_PERCENT_PREMIUM,
)
from aerset_domain.entitlements import (
    STORAGE_ADDON_BLOCK_BYTES,
    STORAGE_ADDON_TIERS,
    storage_addon_cents,
)

GIB = 2**30
MONTHS = {"month": 1, "year": 12}


def _block_cost_eur(interval: str) -> float:
    per_month = STORAGE_ADDON_BLOCK_BYTES / GIB * METERED_PRICES["storage_gb_month"].eur_per_unit
    return per_month * MONTHS[interval]


def _kept(cents: int) -> float:
    return cents / 100 * (1 - STRIPE_CARD_PERCENT_PREMIUM - STRIPE_BILLING_PERCENT)


@pytest.mark.parametrize("interval", ["month", "year"])
def test_every_tier_covers_a_full_pack_at_list_price(interval):
    for _up_to, cents in STORAGE_ADDON_TIERS[interval]:
        assert _kept(cents) > _block_cost_eur(interval), (
            f"a {interval} pack at {cents} cents keeps {_kept(cents):.3f} € and costs "
            f"{_block_cost_eur(interval):.3f} €"
        )


def test_the_founders_half_would_sell_the_top_tier_below_cost():
    top = STORAGE_ADDON_TIERS["month"][-1][1]
    assert _kept(top // 2) < _block_cost_eur("month"), (
        "if 50 % off the top tier ever stops losing money, decision 2's reason moved: reread it"
    )


def test_the_owner_figures_are_the_volume_prices():
    # 50 GB = 2 €, 200 GB = 7 €, 1 TB = 25 € a month (study, decision of 2026-10-02).
    assert storage_addon_cents(1) == 200
    assert storage_addon_cents(4) == 700
    assert storage_addon_cents(20) == 2500
    # A year is ten months.
    for blocks in (1, 4, 20, 80):
        assert storage_addon_cents(blocks, "year") == 10 * storage_addon_cents(blocks)
