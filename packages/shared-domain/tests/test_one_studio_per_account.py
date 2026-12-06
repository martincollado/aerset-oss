# SPDX-License-Identifier: AGPL-3.0-or-later
"""One studio per account through the plugin's own route (issue #543).

Better Auth's `/organization/create` reads an unset `allowUserToCreateOrganization` as
TRUE and has no default `organizationLimit`: any session could mint organizations, each
with its own FREE quota. Nothing of ours uses that route (signup writes the organization
with `createPersonalOrganization`), so it is closed and pinned here, textually, like the
rest of `lib/auth.ts`'s decisions.
"""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[3] / "apps" / "web" / "src"
AUTH = (WEB / "lib" / "auth.ts").read_text()


def test_the_plugin_route_that_creates_organizations_is_closed():
    assert re.search(r"allowUserToCreateOrganization:\s*false", AUTH)
    assert re.search(r"organizationLimit:\s*1\b", AUTH)


def test_nothing_of_ours_calls_the_closed_route():
    """If something starts using it, it must pass a `userId` (a system action) on purpose."""
    offenders = []
    for path in WEB.rglob("*.ts*"):
        if path.name.endswith(".test.ts") or path == WEB / "lib" / "auth.ts":
            continue
        text = path.read_text()
        if "auth.api.createOrganization" in text or "organization/create" in text:
            offenders.append(str(path.relative_to(WEB)))
    assert not offenders, f"calls the closed plugin route: {offenders}"
