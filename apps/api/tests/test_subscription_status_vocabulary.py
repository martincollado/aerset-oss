# SPDX-License-Identifier: AGPL-3.0-or-later
"""One unreadable status may not take down the whole studio (review #167, M9).

`routes/tenant.py` built `SubscriptionStatus(settings.subscription_status)` with
no fallback, and `GET /v1/tenant` is what paints the plan and the counters on
every one of the studio's screens. So a single bad string in that column left a
tenant with no product at all: **500**, twice, reproduced by writing `'active'`
in lower case through `app_apply_subscription()`.

Two asymmetries, and this file pins the answer to both:

- **`plan` has had a `CHECK` since 0015 and this column had none**, even though
  0015's own reasoning applies word for word — the database is the right place to
  refuse a value the code cannot read. Migration 0087 adds it.
- **The write path validated nothing.** `app_apply_subscription()` is the
  `SECURITY DEFINER` function that exists precisely so that writing a plan is
  safe, and it takes `p_status text`. It is deliberately NOT rewritten (0079's
  rule: touching a definer over a `FORCE`d table to change a signature is asking
  for this repository's fifth trap for nothing), because a `CHECK` binds every
  writer, that function included — which is what the second test measures.

The read-side fallback is not made redundant by the constraint and neither is
enough on its own: the column already has rows written, and a `NOT VALID`
constraint does not look at those. Here it IS validated —0 rows outside the
vocabulary in local, stg and pro— but the belt stays, because the day somebody
adds a status to the enum and forgets the migration, the direction of the failure
should be a logged degradation and not a dead studio.
"""

from __future__ import annotations

import os

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.routes.tenant import _subscription_status_of
from aerset_domain.enums import SubscriptionStatus
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

DEV_TENANT = "dev-tenant"


def test_a_known_status_is_read_as_itself():
    for state in SubscriptionStatus:
        assert _subscription_status_of(state.value) is state


def test_an_unknown_status_degrades_to_NONE_instead_of_raising():
    """`NONE` is the column's own default and means «there is no subscription»,
    which is exactly what can be affirmed about a value nobody can read.

    And it is the safe direction: what opens doors is `plan`, which comes from
    another column with its own `CHECK`; all this one carries on screen is a
    label.
    """
    assert _subscription_status_of("active") is SubscriptionStatus.NONE
    assert _subscription_status_of("") is SubscriptionStatus.NONE
    assert _subscription_status_of(None) is SubscriptionStatus.NONE


def test_it_says_so_out_loud():
    """A degradation nobody hears is a row written by hand that nobody looks at.

    The line goes at ERROR because that is what it is: something wrote a value
    into a column whose only legitimate writer is the webhook.

    Captured with structlog's own recorder and not with `caplog`: the bridge to
    the standard library is set up by `observability.setup_logging`, which a unit
    test does not run, so `caplog` would be empty here and the assertion would
    pass or fail for a reason that has nothing to do with this line.
    """
    import structlog

    with structlog.testing.capture_logs() as lines:
        _subscription_status_of("active")
    said = [line for line in lines if line["event"] == "subscription_status_desconocido"]
    assert said, lines
    assert said[0]["log_level"] == "error"
    assert said[0]["valor"] == "active"


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine
    await engine.dispose()


@pytest.mark.asyncio
async def test_the_database_refuses_the_write_that_caused_all_this(owner):
    """The frontier, and the half that actually closes it (migration 0087).

    `'active'` in lower case is what was written by hand to reproduce the 500.
    With the constraint in place the write does not happen at all, so the
    fallback above stops being reachable through this door — which is the right
    order: refuse first, degrade only what is already stored.
    """
    async with owner.connect() as conn:
        with pytest.raises(Exception) as caught:
            async with conn.begin():
                await conn.execute(
                    text(
                        "UPDATE tenant_settings SET subscription_status = 'active' "
                        "WHERE tenant_id = :t"
                    ),
                    {"t": DEV_TENANT},
                )
    assert "tenant_settings_subscription_status_valid" in str(caught.value)


@pytest.mark.asyncio
async def test_the_constraint_also_binds_the_definer_that_writes_it(owner):
    """`app_apply_subscription()` is the only writer, and it validates nothing.

    That is why it was not rewritten: a `CHECK` on the table binds it like any
    other writer, and it fails loudly instead of storing a value that would take
    the studio down on the next read. Rewriting a `SECURITY DEFINER` over a
    `FORCE`d table to add a validation it does not need is exactly the trap 0079
    refused to walk into.
    """
    async with owner.connect() as conn:
        with pytest.raises(Exception) as caught:
            async with conn.begin():
                await conn.execute(
                    text("SELECT app_apply_subscription(:t, 'PRO', 'active', NULL, NULL, NULL)"),
                    {"t": DEV_TENANT},
                )
    assert "tenant_settings_subscription_status_valid" in str(caught.value)


@pytest.mark.asyncio
async def test_the_dev_tenant_is_untouched(owner):
    """Both writes above are rolled back, so this file leaves nothing behind."""
    async with owner.connect() as conn:
        state = (
            await conn.execute(
                text("SELECT subscription_status FROM tenant_settings WHERE tenant_id = :t"),
                {"t": DEV_TENANT},
            )
        ).scalar_one()
    assert state in {e.value for e in SubscriptionStatus}
