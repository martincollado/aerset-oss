# SPDX-License-Identifier: AGPL-3.0-or-later
"""Authorise a Places search session before the web calls Google (issue #543).

`/api/lugares` (apps/web) is the proxy to Google Places and it holds the key, but the
studio's quota, the platform's budget and the per-user rate are the API's authority
(`usage_events` and `costs` live here). So the proxy asks this route FIRST, with the
session token it is about to use, and calls Google only on a 204.

## Who can (issue #186 audit)

Any member. Opening a search session is a field tool of whoever plans a shoot, not an act of
the studio; what it spends is bounded per plan, per user and by the platform's budget.

- **402** — the plan's monthly sessions are spent (`PLACES_SESSIONS_PER_MONTH`).
- **429** — more than `PLACES_PER_USER` authorisations a minute from this person.
- **503** — the platform's daily budget is spent or its switch is off.

A token already counted is let through without a new unit: Google bills one session for
every keystroke and the details call that closes it, and so do we.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Response
from pydantic import BaseModel

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.ratelimit import RateExceeded, hit_limit, note_excess
from aerset_api.tenancy import authorize_places_session, places_session_is_open
from aerset_domain.rate_limits import PLACES_PER_USER

router = APIRouter(prefix="/places", tags=["places"])


class PlacesSessionIn(BaseModel):
    #: The token the browser generated (`crypto.randomUUID()`). A UUID and nothing else:
    #: the proxy interpolates it into a URL, so its SHAPE is validated here as well.
    session: uuid.UUID


@router.post("/session", status_code=204)
async def authorize(body: PlacesSessionIn, principal: CurrentPrincipal, db: DbSession) -> Response:
    # A session already counted costs nothing and is not rate-limited: the per-user rate counts
    # SESSIONS OPENED, which is what its reason says, and not every keystroke of one search.
    if await places_session_is_open(db, principal.tenant_id, body.session):
        return Response(status_code=204)
    mark = await hit_limit(db, PLACES_PER_USER, principal.user_id)
    if mark.exceeded:
        note_excess(mark)
        raise RateExceeded(
            f"Demasiadas búsquedas seguidas. Espera {mark.reset_seconds} s.",
            retry_after=mark.reset_seconds,
            limit=PLACES_PER_USER.limit,
        )
    await authorize_places_session(
        db,
        principal.tenant_id,
        body.session,
        datetime.now(UTC),
        locale=principal.locale,
        user_id=principal.user_id,
    )
    return Response(status_code=204)
