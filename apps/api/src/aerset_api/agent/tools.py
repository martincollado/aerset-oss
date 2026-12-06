# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the agent can look up, and the boundary it cannot cross.

## The one property that matters

**NO TOOL TAKES A TENANT IDENTIFIER AS A PARAMETER.** Not one. The tenant comes
from the authenticated principal and is bound into the `ToolContext` before the
model ever runs, so "list the projects of tenant X" is not a request the model
is able to express — there is no argument to put X in. Prompt injection cannot
reach across tenants because there is nothing to inject into.

That is the first of three independent layers, and it is the only one that
depends on this file being right:

1. **Identity is ambient, never an argument.** Here.
2. **RLS.** Every tenant table is FORCE ROW LEVEL SECURITY with a policy on
   `app_current_tenant()`. A tool that somehow built a cross-tenant query still
   gets zero rows, because the session's tenant context is set per request from
   the same principal.
3. **Grants.** The central knowledge tables are SELECT-only for the app role
   (migration 0022), so nothing the agent does can write to what every other
   tenant reads.

Three layers because one is a promise and three are a property. If someone adds
a tool tomorrow and forgets, RLS still holds.

## Two families, deliberately named apart

**Tenant tools** answer "what do *I* have" — projects, shoots, flights,
equipment, expiring documents. Scoped, private, and useless to anyone else.

**Knowledge tools** answer "what is true" — the regulation corpus, aerodromes
and their frequencies, the drone catalogue. **Central by design.** Ingesting the
AIP or DJI's specifications per tenant would be absurd: this is the part of the
product that improves for everyone at once, and it is most of why a subscription
is worth paying for.

The distinction is not cosmetic. A tenant tool leaking is a data breach; a
knowledge tool leaking is a feature.

## Grounding

Every tool returns data or an explicit empty result, never a guess, and the
system prompt forbids stating anything a tool did not return. The permit engine
remains authoritative on WHAT paperwork a flight needs — the agent explains and
cites, and where they disagree the engine wins and the disagreement is shown.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.agent.flight import find_flights, flight_summary
from aerset_api.agent.retrieval import corpus_is_loaded, retrieve
from aerset_api.tenancy import record_embedding_spend
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import agent_flight_note

log = structlog.get_logger()

#: Rows any single tool may return. A model handed 400 shoots produces a worse
#: answer than one handed 20, and the token bill is real.
MAX_ROWS = 20


@dataclass(frozen=True)
class ToolContext:
    """Everything a tool is allowed to know about who is asking.

    `tenant_id` is here and NOT in any tool signature. It arrives from the
    authenticated principal and is the reason a tool cannot be pointed at
    somebody else's data.
    """

    session: AsyncSession
    tenant_id: str
    embeddings_backend: str
    embeddings_url: str
    #: For the `gemini` embeddings backend. Empty with the others.
    embeddings_api_key: str = ""
    #: Whether the reader is going to be SHOWN the source list. When it is off
    #: the passages come out WITHOUT a number: the model cannot cite a number it
    #: has not seen, so the switch does not depend on the prompt being obeyed
    #: alone. See the comment in the `pro` overlay — a text peppered with [1]
    #: with nothing to point at reads as a broken answer.
    show_citations: bool = True
    #: The language of whoever is asking (the account preference of migration
    #: 0096), so a note a tool returns is read by the model in the language the
    #: answer is going to be written in. It carries a default because sixty-odd
    #: doubles build a context by hand; the two places in production that build one
    #: pass `principal.locale` explicitly, so the default is never where a decision
    #: hides. **It is a preference and never an argument the model can set** — same
    #: property as `tenant_id`, and for a smaller reason: the language of an answer
    #: is the reader's, not the model's.
    locale: Locale = DEFAULT_LOCALE
    #: The corpus citations retrieved in THIS turn, in order and without repeats.
    #: A mutable list inside a frozen dataclass on purpose: the context is built
    #: once per request, so the numbering is per turn and is not dragged from one
    #: conversation to another. It is what makes the `[2]` the model writes and
    #: the «[2]» the reader sees be the same source.
    citations: list[dict] = field(default_factory=list)


# --- Tenant tools -------------------------------------------------------------
# Every query below filters `tenant_id = :tenant` explicitly AND runs under RLS.
# The explicit filter is not redundant: RLS is the backstop, and a backstop you
# rely on as the primary control is one bug away from being the only control.


async def list_projects(ctx: ToolContext, status: str | None = None) -> dict:
    """The caller's own projects, optionally filtered by status."""
    rows = (
        (
            await ctx.session.execute(
                text(
                    """
                    SELECT title, status, client, created_at::date AS created
                    FROM projects
                    WHERE tenant_id = :tenant
                      -- Cast required: asyncpg cannot infer the type of a
                      -- parameter that only appears in a NULL comparison.
                      AND (CAST(:status AS text) IS NULL OR status = :status)
                    ORDER BY created_at DESC
                    LIMIT :limit
                    """
                ),
                {"tenant": ctx.tenant_id, "status": status, "limit": MAX_ROWS},
            )
        )
        .mappings()
        .all()
    )
    return {"projects": [dict(r) for r in rows], "count": len(rows)}


async def list_shoots(ctx: ToolContext, upcoming_only: bool = True) -> dict:
    """The caller's shoots with their location and permit state."""
    rows = (
        (
            await ctx.session.execute(
                text(
                    """
                    SELECT s.scheduled_date, s.status, s.start_time, s.end_time,
                           s.max_height_m, l.name AS location, p.title AS project
                    FROM shoots s
                    LEFT JOIN locations l ON l.id = s.location_id
                    LEFT JOIN projects p ON p.id = s.project_id
                    WHERE s.tenant_id = :tenant
                      AND (NOT :upcoming OR s.scheduled_date >= current_date)
                    ORDER BY s.scheduled_date
                    LIMIT :limit
                    """
                ),
                {"tenant": ctx.tenant_id, "upcoming": upcoming_only, "limit": MAX_ROWS},
            )
        )
        .mappings()
        .all()
    )
    return {"shoots": [dict(r) for r in rows], "count": len(rows)}


async def list_equipment(ctx: ToolContext) -> dict:
    """The caller's own aircraft and gear, with the limits that ground a flight."""
    rows = (
        (
            await ctx.session.execute(
                text(
                    """
                    SELECT brand, model, category, status, serial,
                           weight_g, max_wind_ms, eas_class
                    FROM equipment
                    WHERE tenant_id = :tenant
                    ORDER BY category, model
                    LIMIT :limit
                    """
                ),
                {"tenant": ctx.tenant_id, "limit": MAX_ROWS},
            )
        )
        .mappings()
        .all()
    )
    return {"equipment": [dict(r) for r in rows], "count": len(rows)}


async def expiring_documents(ctx: ToolContext, days: int = 60) -> dict:
    """Documents and certificates expiring inside `days`.

    The question an operator asks the day before a shoot, and the one that is
    genuinely expensive to get wrong.
    """
    rows = (
        (
            await ctx.session.execute(
                text(
                    """
                    SELECT title, category, expires_on,
                           (expires_on - current_date) AS days_left
                    FROM documents
                    WHERE tenant_id = :tenant
                      AND expires_on IS NOT NULL
                      AND expires_on <= current_date + make_interval(days => :days)
                    ORDER BY expires_on
                    LIMIT :limit
                    """
                ),
                {"tenant": ctx.tenant_id, "days": days, "limit": MAX_ROWS},
            )
        )
        .mappings()
        .all()
    )
    return {"documents": [dict(r) for r in rows], "count": len(rows)}


async def flight_hours(ctx: ToolContext) -> dict:
    """Total logged flight time and count, from the caller's own logbook."""
    row = (
        (
            await ctx.session.execute(
                text(
                    """
                    SELECT count(*) AS flights,
                           coalesce(sum(duration_min), 0) AS minutes
                    FROM flights WHERE tenant_id = :tenant
                    """
                ),
                {"tenant": ctx.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    data = dict(row) if row else {"flights": 0, "minutes": 0}
    data["hours"] = round((data.get("minutes") or 0) / 60, 1)
    return data


async def flight_lookup(
    ctx: ToolContext,
    flight_id: str | None = None,
    query: str | None = None,
    flown_on: str | None = None,
) -> dict:
    """ONE flight of the caller's own logbook, as the record and our sources tell it.

    It is the only tenant tool that composes rather than lists, and the whole of it
    lives in `agent/flight.py` — including why the pilot's own position is never
    fetched and why a context section's REASON is repeated instead of filled in.

    **Three ways in and they are one question asked with more or less precision.**
    With `flight_id` it answers about that flight; with `query` and/or `flown_on` it
    resolves «the beach one», «yesterday's» or «OPS-015»; with nothing at all it
    lists the recent ones so the model can ask. **A description that matches more
    than one flight returns the CANDIDATES and never a flight**: picking the first
    would answer about somebody else's afternoon with total confidence, which is
    the failure this tool cannot recover from.

    Every candidate carries `days_ago`, computed by PostgreSQL, so «yesterday» is a
    number the model reads rather than arithmetic it performs on a date nobody gave
    it.
    """
    if flight_id:
        try:
            wanted = UUID(flight_id)
        except ValueError, AttributeError, TypeError:
            # A model invents an identifier now and then. That is data the model can
            # read and correct itself with, never a 500 inside the loop.
            return {
                "found": False,
                "note": agent_flight_note("agent.flight.no_match", ctx.locale),
                "matches": await find_flights(ctx.session, ctx.tenant_id),
            }
        summary = await flight_summary(ctx.session, ctx.tenant_id, wanted, locale=ctx.locale)
        if summary is None:
            return {
                "found": False,
                "note": agent_flight_note("agent.flight.no_match", ctx.locale),
                "matches": await find_flights(ctx.session, ctx.tenant_id),
            }
        return {"found": True, **summary}

    matches = await find_flights(ctx.session, ctx.tenant_id, query=query, flown_on=flown_on)
    if not matches:
        return {
            "found": False,
            "note": agent_flight_note("agent.flight.no_match", ctx.locale),
            "matches": await find_flights(ctx.session, ctx.tenant_id),
        }
    if len(matches) == 1:
        summary = await flight_summary(
            ctx.session, ctx.tenant_id, UUID(matches[0]["flight_id"]), locale=ctx.locale
        )
        if summary is not None:
            return {"found": True, **summary}
    return {
        "found": False,
        "note": agent_flight_note("agent.flight.several_matches", ctx.locale),
        "matches": matches,
    }


# --- Knowledge tools ----------------------------------------------------------
# Central, shared, read-only. No tenant filter because there is no tenant column:
# the AIP is the AIP for everybody.


def _numerar(ctx: ToolContext, chunk) -> int:
    """The number this chunk is cited by, stable within the turn.

    It is handed out here and not in the web because the number has to be in
    what the model READS: if the rendering assigned it, the `[2]` in the text and
    the «[2]» in the list would be two different numberings that coincide by
    accident.

    It groups by DOCUMENT (title + link), not by chunk: two chunks of the same
    Real Decreto are one source, and numbering them apart fills the list with
    identical entries the reader has to discard one by one.
    """
    key = (chunk.title, chunk.url)
    for existing in ctx.citations:
        if (existing["title"], existing["url"]) == key:
            return int(existing["n"])
    entry = {
        "n": len(ctx.citations) + 1,
        "title": chunk.title,
        "source": chunk.source,
        "url": chunk.url,
        # What KIND of document this is —`A1_A3`, `STS_TRAINING`, `RD_517_2024`—,
        # from `corpus_documents.doc_type`, which `retrieval.py` has been
        # selecting all along and this dict used to drop (wave **70**). It is
        # what lets a reader tell a Real Decreto from a study note before
        # following the link, and the briefing path's `Citation` has carried it
        # since it existed: what wave 70 fixes is that the CHAT lost it.
        "doc_type": chunk.doc_type,
        "vintage": chunk.vintage,
    }
    ctx.citations.append(entry)
    return int(entry["n"])


async def search_regulation(ctx: ToolContext, query: str) -> dict:
    """Semantic search over the shared regulatory corpus.

    Returns the chunks WITH their source, title and vintage. An answer about
    regulation that cannot say where it came from is worthless here, so the
    citation travels with the text rather than being reconstructed later.
    """
    # "No match for this query" and "there is no corpus" are the same empty list,
    # and the difference decides whether the model should say "no encuentro eso"
    # or shut up entirely. Left ambiguous, it fills the gap from memory: measured
    # on the briefing path with an empty corpus, it produced an insurance
    # obligation attributed to a real regulation number that says no such thing.
    # So the empty-corpus case says so out loud, in the tool result, where the
    # model reads it as data rather than as an instruction it may weigh.
    if not await corpus_is_loaded(ctx.session):
        return {
            "passages": [],
            "count": 0,
            "corpus_status": (
                "EL CORPUS NORMATIVO ESTA VACIO en este entorno. No hay ninguna fuente que "
                "citar. No respondas la pregunta normativa con conocimiento propio: di que "
                "no tienes informacion y que el corpus todavia no esta cargado."
            ),
        }

    chunks = await retrieve(
        ctx.session,
        query,
        # One billed call for every search the model asks for, and the model
        # asks for more than one when the question has two parts. It travels
        # with the tenant of whoever is asking, which is whose the cost is.
        tenant_id=ctx.tenant_id,
        # Who writes that spend down, since the retrieval came down to the
        # domain in wave 89 lane C: `usage_events` is the API's authority and
        # the domain cannot reach it. Same row, same instant, same price.
        on_usage=record_embedding_spend,
        backend=ctx.embeddings_backend,
        embeddings_url=ctx.embeddings_url,
        api_key=ctx.embeddings_api_key,
        limit=6,
    )
    passages = []
    for c in chunks:
        pasaje = {
            "text": c.content,
            "source": c.source,
            "title": c.title,
            "url": c.url,
            "doc_type": c.doc_type,
            "vintage": c.vintage,
        }
        # The number ONLY exists when the list is going to be shown. See
        # `ToolContext.show_citations`.
        if ctx.show_citations:
            pasaje["n"] = _numerar(ctx, c)
        passages.append(pasaje)
    return {"passages": passages, "count": len(chunks)}


async def find_aerodromes(ctx: ToolContext, lat: float, lon: float, radius_km: float = 30) -> dict:
    """Airfields near a coordinate, with their published frequencies.

    Shared reference data — the same airfield for every tenant.
    """
    rows = (
        (
            await ctx.session.execute(
                text(
                    """
                    SELECT a.icao, a.name, a.kind, a.city,
                           round((6371 * acos(least(1, greatest(-1,
                               cos(radians(:lat)) * cos(radians(a.lat))
                               * cos(radians(a.lon) - radians(:lon))
                               + sin(radians(:lat)) * sin(radians(a.lat))
                           ))))::numeric, 1) AS distance_km,
                           coalesce(string_agg(f.kind || ' ' || f.frequency, ', '), '') AS frequencies
                    FROM aerodromes a
                    LEFT JOIN aerodrome_frequencies f ON f.aerodrome_id = a.id
                    WHERE a.kind <> 'ABANDONED'
                      AND a.lat BETWEEN :lat - 1 AND :lat + 1
                      AND a.lon BETWEEN :lon - 1.5 AND :lon + 1.5
                    GROUP BY a.id
                    HAVING 6371 * acos(least(1, greatest(-1,
                               cos(radians(:lat)) * cos(radians(a.lat))
                               * cos(radians(a.lon) - radians(:lon))
                               + sin(radians(:lat)) * sin(radians(a.lat))
                           ))) <= :radius
                    ORDER BY distance_km
                    LIMIT :limit
                    """
                ),
                {"lat": lat, "lon": lon, "radius": radius_km, "limit": MAX_ROWS},
            )
        )
        .mappings()
        .all()
    )
    return {"aerodromes": [dict(r) for r in rows], "count": len(rows)}


async def drone_specs(ctx: ToolContext, query: str) -> dict:
    """Manufacturer specifications from the shared drone catalogue.

    Central on purpose: a Mavic 3's wind limit is the same for every operator,
    and maintaining one catalogue is a reason to subscribe rather than a cost
    each tenant pays alone.
    """
    rows = (
        (
            await ctx.session.execute(
                text(
                    """
                    SELECT brand, model, category, weight_g, max_wind_ms,
                           temp_min_c, temp_max_c, eas_class, ip_rating, source_url
                    FROM equipment_models
                    WHERE brand ILIKE :q OR model ILIKE :q
                    ORDER BY brand, model
                    LIMIT :limit
                    """
                ),
                {"q": f"%{query}%", "limit": MAX_ROWS},
            )
        )
        .mappings()
        .all()
    )
    return {"models": [dict(r) for r in rows], "count": len(rows)}


#: Registered tools. The split is explicit so a reviewer can see, in one place,
#: exactly which functions touch tenant data and which touch shared data.
TENANT_TOOLS = {
    "list_projects": list_projects,
    "list_shoots": list_shoots,
    "list_equipment": list_equipment,
    "expiring_documents": expiring_documents,
    "flight_hours": flight_hours,
    "flight_lookup": flight_lookup,
}

KNOWLEDGE_TOOLS = {
    "search_regulation": search_regulation,
    "find_aerodromes": find_aerodromes,
    "drone_specs": drone_specs,
}

ALL_TOOLS: dict[str, Any] = {**TENANT_TOOLS, **KNOWLEDGE_TOOLS}

#: Argument names no tool may ever declare. Asserted by a test rather than left
#: to review: the moment one of these becomes a parameter, the model can aim a
#: query at another tenant and every other defence becomes the only defence.
FORBIDDEN_TOOL_ARGS = frozenset(
    {"tenant_id", "tenant", "organization_id", "organizationId", "owner_id", "user_id"}
)


def jsonable(value: Any) -> Any:
    """A tool result with only JSON-native types in it.

    **Applied at the boundary, to every result, once.** Tool results are rows
    straight out of Postgres, so they carry `date`, `Decimal` and `UUID` — none
    of which is JSON. Three separate consumers then choke on them: the Gemini
    SDK serialising the function response, the transcript write, and the HTTP
    body. Converting in each place means three chances to forget; converting
    here means the problem cannot recur.

    It shipped broken exactly that way — the model call succeeded, was billed,
    and the answer was then thrown away with a 500 while encoding it.

    Dates become ISO strings and Decimals become floats, because both are what a
    model reads correctly and what a JSON client expects.
    """
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [jsonable(v) for v in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date | datetime | time | UUID):
        return value.isoformat() if hasattr(value, "isoformat") else str(value)
    return value


async def call_tool(name: str, ctx: ToolContext, arguments: dict) -> dict:
    """Run one tool by name. Unknown names and bad arguments are data, not crashes.

    A model will occasionally invent a tool or a parameter. Returning that as an
    error the model can read lets it correct itself; raising would turn a
    predictable LLM quirk into a 500.
    """
    fn = ALL_TOOLS.get(name)
    if fn is None:
        log.warning("agent_unknown_tool", tool=name)
        return {"error": f"No existe la herramienta '{name}'."}

    # Belt and braces against a model that passes an identity anyway: strip it
    # rather than let it reach a function that might one day accept **kwargs.
    clean = {k: v for k, v in (arguments or {}).items() if k not in FORBIDDEN_TOOL_ARGS}
    if len(clean) != len(arguments or {}):
        log.warning("agent_stripped_identity_arg", tool=name, tenant=ctx.tenant_id)

    try:
        # **A SAVEPOINT per tool call.** Without it, one failing query aborts the
        # whole transaction and every later tool in the same turn dies with
        # "current transaction is aborted" — so a single bad argument from the
        # model takes down the entire answer instead of one lookup. An agent
        # loop makes several calls per turn; they have to fail independently.
        async with ctx.session.begin_nested():
            return jsonable(await fn(ctx, **clean))
    except TypeError as exc:
        log.warning("agent_bad_tool_args", tool=name, error=str(exc)[:200])
        return {"error": f"Argumentos no válidos para '{name}'."}
    except Exception as exc:
        log.error("agent_tool_failed", tool=name, error=str(exc)[:300])
        return {"error": f"La herramienta '{name}' falló."}
