# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Community boot never re-inherits the FREE caps (#611, F1b).

`tenant_settings.plan` defaults to FREE, and before the seam every instance enforced its numbers.
With the edition answering «no cap» the core must create past them. Runs in both CI jobs: it asks
for the Community registry explicitly, so it does not depend on whether Cloud is installed.
"""

from datetime import UTC, datetime
from typing import Any, cast

import pytest

from aerset_api import tenancy
from aerset_domain.extensions import _community


@pytest.mark.asyncio
async def test_enforcing_a_quota_in_community_never_touches_the_plan(monkeypatch) -> None:
    monkeypatch.setattr(tenancy, "get_extensions", _community)

    class NoDatabase:
        def __getattr__(self, name):  # any query would mean the core went back to counting
            raise AssertionError(f"Community asked the database for {name}")

    db: Any = cast(Any, NoDatabase())
    for resource in tenancy.COUNTED:
        await tenancy.enforce_quota(db, "t", resource)
    await tenancy.enforce_shoot_quota(db, "t", datetime.now(UTC))
    await tenancy.enforce_feature(db, "t", "custom_permit_rules")
