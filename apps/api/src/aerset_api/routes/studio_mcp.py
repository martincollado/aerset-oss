# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the authenticated studio MCP (`apps/mcp`, #295) asks the API for.

The MCP process holds NO credential: it forwards the caller's own key (`Authorization: Bearer
aek_…`) here, so what a model can read is exactly what that key can read, authorized on every
call by `auth.api_key_principal` (key, scope `mcp:studio`, the `studio_mcp` capability, tenant
context for RLS, per-key pace).

These are the reads the studio MCP exposes (shoots, viability, fleet) plus the DRAFT door. They
call the very handlers of `routes/studio_api.py`, so there is one allow-list of fields and one
way to page; only the door in front (scope + capability) differs, which is why a key with
`mcp:studio` and no `read:*` reads through here and through nothing else.

**Nothing here writes**, and the draft answers `persisted: false` like `POST /v1/studio/shoots/
draft`: the studio's own `POST /v1/shoots`, from a person's session, is the only way a shoot is
created.

## Who can (issue #186 audit)

**Only a key with the `mcp:studio` scope.** Same door as `studio_api.py`
(`auth.api_key_principal`, here with `SCOPE_MCP_STUDIO`, capability `studio_mcp`); no
`CurrentPrincipal`, so no session opens them. The MCP server forwards its caller's key on every
call and this router validates it again. Read-only; the draft never writes.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends

from aerset_api.auth import ApiKeyPrincipal, api_key_principal
from aerset_api.deps import DbSession
from aerset_api.routes import shoots as shoots_routes
from aerset_api.routes import studio_api
from aerset_domain.api_keys import SCOPE_MCP_STUDIO
from aerset_domain.enums import ShootStatus
from aerset_domain.rate_limits import STUDIO_API_PER_MINUTE

router = APIRouter(prefix="/studio-mcp", tags=["studio-mcp"])

McpKey = Annotated[
    ApiKeyPrincipal,
    Depends(api_key_principal(SCOPE_MCP_STUDIO, pace=STUDIO_API_PER_MINUTE)),
]


@router.get("/shoots", response_model=studio_api.Page[studio_api.StudioShootOut])
async def mcp_list_shoots(
    session: DbSession,
    principal: McpKey,
    limit: studio_api.Limit = studio_api.DEFAULT_LIMIT,
    cursor: studio_api.Cursor = None,
    status: ShootStatus | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> studio_api.Page[studio_api.StudioShootOut]:
    return await studio_api.list_shoots(
        session, principal, limit, cursor, status, date_from, date_to
    )


@router.get("/shoots/{shoot_id}", response_model=studio_api.StudioShootOut)
async def mcp_get_shoot(
    shoot_id: uuid.UUID, session: DbSession, principal: McpKey
) -> studio_api.StudioShootOut:
    return await studio_api.get_shoot(shoot_id, session, principal)


@router.get("/shoots/{shoot_id}/viability", response_model=shoots_routes.ShootViabilityOut)
async def mcp_shoot_viability(
    shoot_id: uuid.UUID, session: DbSession, principal: McpKey
) -> shoots_routes.ShootViabilityOut:
    return await studio_api.get_shoot_viability(shoot_id, session, principal)


@router.get("/fleet", response_model=studio_api.Page[studio_api.FleetItemOut])
async def mcp_list_fleet(
    session: DbSession,
    principal: McpKey,
    limit: studio_api.Limit = studio_api.DEFAULT_LIMIT,
    cursor: studio_api.Cursor = None,
) -> studio_api.Page[studio_api.FleetItemOut]:
    return await studio_api.list_fleet(session, principal, limit, cursor)


@router.post("/shoots/draft", response_model=studio_api.DraftShootOut)
async def mcp_draft_shoot(
    body: studio_api.DraftShootIn, session: DbSession, principal: McpKey
) -> studio_api.DraftShootOut:
    return await studio_api.draft_shoot(body, session, principal)
