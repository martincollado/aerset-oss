# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public counters for the marketing site.

The landing page argues «we keep the catalogue up to date» and «the community
keeps adding spots». Those arguments are worth exactly as much as the number
next to them is current, so the numbers come from the database instead of being
typed into a component — and they grow on their own as the platform does.

## No session, and that is the whole design

Every table counted here is either reference data with no tenant (aerodromes,
protected areas, corpus) or readable by anybody (`permit_rules` where
`tenant_id IS NULL`, spots with `status = 'published'`). Verified against the
real database as the `aerset_app` role with no context set — see the RLS
policies: `spots_lectura` is `status = 'published' OR created_by =
app_current_user()`, so an anonymous count returns the published ones and
nothing else.

The context IS set explicitly to nobody anyway. On a pooled connection, not
setting it inherits whoever used it last, and «the numbers on the public home
page depend on who happened to hit the API before you» is the kind of bug that
never looks like a bug.

## Cached, because a landing page gets hit by robots

Seven counts on tables of thousands of rows are cheap, but the home page is the
most-crawled URL we have. A short TTL keeps the numbers fresh enough to feel
alive (a spot published now shows up within minutes) and stops a crawl from
turning into a query per hit.

## Who can (issue #186 audit)

Nobody: it carries no principal. These are public counters for the home page.

"""

import time
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api.community.context import set_user_context
from aerset_api.deps import DbSession

router = APIRouter(tags=["stats"])

#: How long a read is good for. Five minutes: fresh enough that whoever
#: publishes a spot sees it reflected right away, and long enough that a crawl
#: does not turn into one query per hit.
TTL_SECONDS = 300

_cache: dict[str, Any] = {"at": 0.0, "data": None}


class PublicStats(BaseModel):
    """What the web may show with nobody signed in.

    SEAM OF THE WIRE (issue #222): the nine keys stay in Spanish. They are
    declared by `apps/web/src/lib/stats.ts::PublicStats` and painted by four
    MARKETING surfaces —the home page, `/producto`, the community section and
    the box in `Superficies.tsx`—, and a payload key is copy for a screen: it
    only moves when the screen moves. The column names of the `SELECT` below are
    the SAME on purpose, because that is what allows the model to be built with
    `PublicStats(**dict(row))`.
    """

    #: Procedures in the shared catalog (the ones that belong to no tenant).
    reglas: int
    #: Aerodromes with their frequencies.
    aerodromos: int
    #: Protected natural areas loaded.
    areas_protegidas: int
    #: Official documents indexed for the assistant.
    corpus_documentos: int
    #: Chunks with an embedding: the figure that grows as the corpus widens.
    corpus_fragmentos: int
    #: Aircraft models in the shared catalog.
    modelos_equipo: int
    #: Spots published by the community.
    spots: int
    #: Of those, the ones published in the last seven days.
    spots_semana: int
    #: Autonomous communities and cities with protected-area data.
    comunidades: int


_QUERY = text("""
    SELECT
      (SELECT count(*) FROM permit_rules WHERE tenant_id IS NULL) AS reglas,
      (SELECT count(*) FROM aerodromes)                            AS aerodromos,
      (SELECT count(*) FROM protected_areas)                       AS areas_protegidas,
      (SELECT count(*) FROM corpus_documents)                      AS corpus_documentos,
      (SELECT count(*) FROM corpus_chunks)                         AS corpus_fragmentos,
      (SELECT count(*) FROM equipment_models)                      AS modelos_equipo,
      (SELECT count(*) FROM spots)                                 AS spots,
      (SELECT count(*) FROM spots
        WHERE created_at >= now() - INTERVAL '7 days')             AS spots_semana,
      -- `protected_areas.region` viene del origen como una LISTA separada por
      -- comas («Cataluña,Comunidad Valenciana»), así que contar valores
      -- distintos daría 40 y no 19. Se parte y se cuentan los nombres, sin
      -- «AGE» —Administración General del Estado—, que no es un territorio.
      (SELECT count(DISTINCT btrim(x))
         FROM protected_areas, unnest(string_to_array(region, ',')) AS x
        WHERE btrim(x) NOT IN ('AGE', ''))                         AS comunidades
""")


@router.get("/public/stats", response_model=PublicStats)
async def public_stats(session: DbSession) -> PublicStats:
    """The public site's figures. No session, and cached."""
    now = time.monotonic()
    if _cache["data"] is not None and (now - _cache["at"]) < TTL_SECONDS:
        return _cache["data"]

    # Explicit even though the result does not need it: see the header.
    await set_user_context(session, None)

    row = (await session.execute(_QUERY)).mappings().one()
    data = PublicStats(**dict(row))

    _cache["data"] = data
    _cache["at"] = now
    return data
