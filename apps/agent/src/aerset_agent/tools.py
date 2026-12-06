# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the agent can look up, and the boundary it cannot cross.

## The one property that matters

**NO TOOL TAKES A TENANT IDENTIFIER AS A PARAMETER.** Not one. The tenant comes
from the authenticated principal, travels in `TurnRequest` and is bound into
`AgentDeps` before the model ever runs, so «list the projects of tenant X» is not
a request the model is able to express — there is no argument to put X in. Prompt
injection cannot reach across tenants because there is nothing to inject into.

Under Pydantic AI that property is stronger than it was, because the JSON schema
the provider receives is DERIVED from the signature: an identity parameter would
have to be declared to exist, and the moment it is, the schema publishes it.
`test_tools_are_the_measured_ones.py` walks the signatures anyway — three layers
because one is a promise and three are a property:

1. **Identity is ambient, never an argument.** Here, and in the schema.
2. **RLS.** Every tenant table is FORCE ROW LEVEL SECURITY with a policy on
   `app_current_tenant()`, set per turn on this service's own connection.
3. **Grants.** The central knowledge tables are SELECT-only for the app role
   (migration 0022), so nothing the agent does can write to what every tenant
   reads.

## The identity note lives in a trailing docstring SECTION, and that is measured

Everything before the first `Args:` becomes the tool's `description`, i.e. tokens
paid on every request of every turn; a section AFTER it is not published at all.
Measured on 2026-09-17 against `FunctionToolset(docstring_format='google')`. So
the summary of each tool is the declaration text WORD FOR WORD as `chat.py`
carried it — that text is what decides whether the model picks the right tool and
it was written to be chosen from a list, not read by a person — and the rule the
parent lane asked to have written down rides in `Note:`, where it costs nothing.

**The tenth tool (`flight_requirements`, wave 91) is the exception to that
docstring rule and the reason is a sweep, not a preference**: its text goes as
`description=` and its parameters as `Field(description=…)`, because
`test_no_promises.py` excludes docstrings by position and a tool description is
what a model reads before deciding what our answer means — the same decision
the public MCP took for its five. Its identity note lives in the tool's own
comments instead.

## Two families, deliberately named apart

**Tenant tools** answer «what do *I* have». **Knowledge tools** answer «what is
true» — the regulation corpus, aerodromes, the drone catalogue — and are CENTRAL
by design. The distinction is not cosmetic: a tenant tool leaking is a data
breach; a knowledge tool leaking is a feature. They are two `FunctionToolset`s
and not one for that reason, and because the `call` event tells the reader which
side a call touched.

## The SAVEPOINT is ONE rule and not nine copies

A failing query aborts the whole transaction, and then every later tool in the
same turn dies with «current transaction is aborted» — so a single bad argument
from the model used to take down the entire answer instead of one lookup. It was
nine identical `begin_nested()` blocks' worth of discipline enforced by a single
`call_tool`; here it is a `WrapperToolset` around both toolsets, so a tenth tool
is covered by existing code rather than by somebody remembering.

## And the tools run SEQUENTIALLY, which is not a preference

Measured and written down in CLAUDE.md, chapter «El servidor MCP público», third
finding: **one `AsyncSession` does not serve two queries at once**. SQLAlchemy's
asyncpg dialect serialises them behind a mutex, so «parallel» buys nothing at
best; and over a COLD session — one that has not opened its connection yet — the
second caller gets `InvalidRequestError: This session is provisioning a new
connection; concurrent operations are not permitted`. Both tools then swallow it
in their own `except` and the turn answers from nothing, with no error anywhere.
`engine.py` sets `parallel_tool_call_execution_mode('sequential')` for the run.
"""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

import httpx2
import structlog
from pydantic import Field
from pydantic_ai import ModelRetry, RunContext, ToolReturn
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset, ToolsetTool, WrapperToolset
from sqlalchemy import text

from aerset_agent import geo
from aerset_agent.config import Settings, get_settings
from aerset_agent.deps import AgentDeps
from aerset_agent.flight import find_flights, flight_summary
from aerset_domain.agent_events import AskEvent, AskOption, EmbeddingCall, GeocodeCall, Usage
from aerset_domain.costs import TokenUsage
from aerset_domain.enums import Environment
from aerset_domain.messages import agent_flight_note
from aerset_domain.retrieval import EmbeddingSpend, corpus_is_loaded, retrieve

log = structlog.get_logger()

#: Rows any single tool may return. A model handed 400 shoots produces a worse
#: answer than one handed 20, and the token bill is real.
MAX_ROWS = 20

#: The embedding spends of the turn being run, or `None` outside one.
#:
#: **A `ContextVar` and not a field of `AgentDeps`**, for two reasons. `deps` is
#: frozen and belongs to the contract lane 89a fixed; and the sink `retrieve()`
#: calls takes `(session, tenant_id, spend)` and nothing else, so there is no
#: argument to hang a per-turn list on — which is correct, because the domain
#: must not learn what a turn is.
#:
#: It is the same mechanism `observability.py` binds a `request_id` with, and for
#: the same shape of problem: one unit of work, one value, set at the top and
#: reset in a `finally`. `None` — the default — is a path with no turn to ride on
#: (the briefing, a script), and there the sink only logs.
_OF_THIS_TURN: ContextVar[list[EmbeddingCall] | None] = ContextVar(
    "aerset_agent_embedding_spends", default=None
)


@contextmanager
def collecting_embedding_spend() -> Generator[list[EmbeddingCall]]:
    """The turn's list, for the length of the turn.

    The token is reset in a `finally` so a turn cannot leave its list bound to
    the task for the next one — an async generator's `set()` writes into the
    context of whoever resumes it, so the reset is what keeps this per turn
    rather than per task.
    """
    collected: list[EmbeddingCall] = []
    token = _OF_THIS_TURN.set(collected)
    try:
        yield collected
    finally:
        _OF_THIS_TURN.reset(token)


#: The geocode lookups of the turn being run, or `None` outside one. A SIBLING of
#: `_OF_THIS_TURN` and not a second list inside it: the two are read by two
#: different billers on the other side (`record_embedding_spend` prices tokens
#: against a model, `record_metered` prices a call against `METERED_PRICES`),
#: and one list of two shapes would make each of them filter the other's out.
_GEOCODED_THIS_TURN: ContextVar[list[GeocodeCall] | None] = ContextVar(
    "aerset_agent_geocode_lookups", default=None
)


@contextmanager
def collecting_geocode_lookups() -> Generator[list[GeocodeCall]]:
    """The turn's geocode list, for the length of the turn. Same lifetime rule
    as `collecting_embedding_spend`, for the same reason."""
    collected: list[GeocodeCall] = []
    token = _GEOCODED_THIS_TURN.set(collected)
    try:
        yield collected
    finally:
        _GEOCODED_THIS_TURN.reset(token)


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
    of which is JSON. It shipped broken exactly the other way once: the model
    call succeeded, was billed, and the answer was then thrown away with a 500
    while encoding it.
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


# ---------------------------------------------------------------------------
# Tenant tools
# ---------------------------------------------------------------------------
# Every query below filters `tenant_id = :tenant` explicitly AND runs under RLS.
# The explicit filter is not redundant: RLS is the backstop, and a backstop you
# rely on as the primary control is one bug away from being the only control.

tenant_tools = FunctionToolset[AgentDeps](docstring_format="google", id="tenant")


@tenant_tools.tool
async def list_projects(ctx: RunContext[AgentDeps], status: str | None = None) -> dict:
    """Los proyectos del usuario. Filtra por estado si se indica.

    Args:
        status: IDEA, PREPRO, SHOOT, POST, DELIVERED o PUBLISHED

    Note:
        THE TENANT IS NEVER AN ARGUMENT. It comes from `RunContext[AgentDeps]`,
        bound from the authenticated principal before the model ran, which is
        what stops this tool from being pointed at somebody else's data.
    """
    rows = (
        (
            await ctx.deps.session.execute(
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
                {"tenant": ctx.deps.tenant_id, "status": status, "limit": MAX_ROWS},
            )
        )
        .mappings()
        .all()
    )
    return jsonable({"projects": [dict(r) for r in rows], "count": len(rows)})


@tenant_tools.tool
async def list_shoots(ctx: RunContext[AgentDeps], upcoming_only: bool = True) -> dict:
    """Los rodajes del usuario con fecha, hora, altura máxima, localización (con coordenadas), proyecto y las aeronaves asignadas. Por defecto solo los futuros.

    Args:
        upcoming_only: false para incluir también los pasados

    Note:
        THE TENANT IS NEVER AN ARGUMENT — see `list_projects`.
    """
    rows = (
        (
            await ctx.deps.session.execute(
                text(
                    """
                    SELECT s.scheduled_date, s.status, s.start_time, s.end_time,
                           s.max_height_m, l.name AS location, l.lat, l.lon,
                           p.title AS project,
                           (
                               SELECT coalesce(json_agg(json_build_object(
                                   'brand', e.brand, 'model', e.model, 'serial', e.serial,
                                   'weight_g', e.weight_g, 'eas_class', e.eas_class
                               ) ORDER BY e.model), '[]'::json)
                               FROM shoot_equipment se
                               JOIN equipment e ON e.id = se.equipment_id
                               WHERE se.shoot_id = s.id AND e.category = ANY(:categories)
                           ) AS aircraft
                    FROM shoots s
                    LEFT JOIN locations l ON l.id = s.location_id
                    LEFT JOIN projects p ON p.id = s.project_id
                    WHERE s.tenant_id = :tenant
                      AND (NOT :upcoming OR s.scheduled_date >= current_date)
                    ORDER BY s.scheduled_date
                    LIMIT :limit
                    """
                ),
                {
                    "tenant": ctx.deps.tenant_id,
                    "upcoming": upcoming_only,
                    "limit": MAX_ROWS,
                    "categories": list(AIRCRAFT_CATEGORIES),
                },
            )
        )
        .mappings()
        .all()
    )
    return jsonable({"shoots": [dict(r) for r in rows], "count": len(rows)})


@tenant_tools.tool
async def operator_profile(ctx: RunContext[AgentDeps]) -> dict:
    """Quién es el operador y quién el piloto del estudio: razón social, dirección, teléfono y número de registro de operador de AESA; nombre, teléfono, correo, certificados y seguro del piloto. Úsalo SIEMPRE que haya que rellenar una comunicación o un correo a una autoridad, en vez de dejar huecos.

    Note:
        THE TENANT IS NEVER AN ARGUMENT — see `list_projects`. Reads the column
        subset migration 0146 grants on `tenant_settings`: never the plan, the
        Stripe ids or an identity-document number.
    """
    row = (
        (
            await ctx.deps.session.execute(
                text(
                    """
                    SELECT contact_email,
                           op_legal_name, op_first_surname, op_second_surname,
                           op_address, op_city, op_province, op_postal_code,
                           op_phone, op_registration_number,
                           pil_first_name, pil_first_surname, pil_second_surname,
                           pil_phone, pil_email, pil_province,
                           pil_competency_cert, pil_training_accreditation,
                           pil_insurer, pil_insurance_policy, pil_insurance_valid_until
                    FROM tenant_settings
                    WHERE tenant_id = :tenant
                    """
                ),
                {"tenant": ctx.deps.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return {"available": False, "reason": "no_settings"}

    def name(*parts: str | None) -> str | None:
        joined = " ".join(p.strip() for p in parts if p and p.strip())
        return joined or None

    return jsonable(
        {
            "available": True,
            "operator": {
                "name": name(
                    row["op_legal_name"], row["op_first_surname"], row["op_second_surname"]
                ),
                "aesa_registration_number": row["op_registration_number"],
                "phone": row["op_phone"],
                "address": row["op_address"],
                "city": row["op_city"],
                "province": row["op_province"],
                "postal_code": row["op_postal_code"],
                "contact_email": row["contact_email"],
            },
            "pilot": {
                "name": name(
                    row["pil_first_name"], row["pil_first_surname"], row["pil_second_surname"]
                ),
                "phone": row["pil_phone"],
                "email": row["pil_email"],
                "province": row["pil_province"],
                "competency_certificate": row["pil_competency_cert"],
                "training_accreditation": row["pil_training_accreditation"],
                "insurer": row["pil_insurer"],
                "insurance_policy": row["pil_insurance_policy"],
                "insurance_valid_until": row["pil_insurance_valid_until"],
            },
        }
    )


@tenant_tools.tool
async def list_equipment(ctx: RunContext[AgentDeps]) -> dict:
    """El equipo del usuario: drones, mandos, baterías y cámaras, con peso, clase EASA y límite de viento del fabricante.

    Note:
        THE TENANT IS NEVER AN ARGUMENT — see `list_projects`.
    """
    rows = (
        (
            await ctx.deps.session.execute(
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
                {"tenant": ctx.deps.tenant_id, "limit": MAX_ROWS},
            )
        )
        .mappings()
        .all()
    )
    return jsonable({"equipment": [dict(r) for r in rows], "count": len(rows)})


@tenant_tools.tool
async def expiring_documents(ctx: RunContext[AgentDeps], days: int = 60) -> dict:
    """Documentos y certificados del usuario que caducan pronto. Úsala siempre que pregunten por seguros, licencias, caducidades o si pueden volar.

    Args:
        days: Horizonte en días, 60 por defecto

    Note:
        THE TENANT IS NEVER AN ARGUMENT — see `list_projects`. This is the
        question an operator asks the day before a shoot, and the one that is
        genuinely expensive to get wrong.
    """
    rows = (
        (
            await ctx.deps.session.execute(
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
                {"tenant": ctx.deps.tenant_id, "days": days, "limit": MAX_ROWS},
            )
        )
        .mappings()
        .all()
    )
    return jsonable({"documents": [dict(r) for r in rows], "count": len(rows)})


@tenant_tools.tool
async def flight_hours(ctx: RunContext[AgentDeps]) -> dict:
    """Horas y número de vuelos registrados en el libro del usuario.

    Note:
        THE TENANT IS NEVER AN ARGUMENT — see `list_projects`.
    """
    row = (
        (
            await ctx.deps.session.execute(
                text(
                    """
                    SELECT count(*) AS flights,
                           coalesce(sum(duration_min), 0) AS minutes
                    FROM flights WHERE tenant_id = :tenant
                    """
                ),
                {"tenant": ctx.deps.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    data = dict(row) if row else {"flights": 0, "minutes": 0}
    data["hours"] = round((data.get("minutes") or 0) / 60, 1)
    return jsonable(data)


@tenant_tools.tool
async def flight_lookup(
    ctx: RunContext[AgentDeps],
    flight_id: str | None = None,
    query: str | None = None,
    flown_on: str | None = None,
) -> dict:
    """UN vuelo del libro del usuario, con su cabecera, sus sucesos con el instante y el porcentaje de batería de cada uno, sus máximos, la batería de inicio a fin y las secciones del contexto ya calculado (zonas, NOTAM, espacios protegidos, altura, terreno, meteorología). Úsala SIEMPRE que la pregunta sea sobre un vuelo concreto —«el vuelo de ayer», «el de la playa», «por qué saltó el RTH»—. Sin argumentos devuelve los vuelos recientes con cuántos días hace de cada uno, para poder preguntar cuál.

    Args:
        flight_id: El identificador del vuelo, si ya lo tienes
        query: Cómo lo ha llamado el usuario: el nombre del vuelo, el lugar o la aeronave. No pongas aquí una fecha.
        flown_on: Fecha del vuelo en formato AAAA-MM-DD, si se conoce

    Note:
        THE TENANT IS NEVER AN ARGUMENT — see `list_projects`. A description that
        matches more than one flight returns the CANDIDATES and never a flight:
        picking the first would answer about somebody else's afternoon with total
        confidence, which is the failure this tool cannot recover from.
    """
    deps = ctx.deps
    if flight_id:
        try:
            wanted = UUID(flight_id)
        except ValueError, AttributeError, TypeError:
            # A model invents an identifier now and then. That is data the model
            # can read and correct itself with, never a 500 inside the loop.
            return jsonable(
                {
                    "found": False,
                    "note": agent_flight_note("agent.flight.no_match", deps.locale),
                    "matches": await find_flights(deps.session, deps.tenant_id),
                }
            )
        summary = await flight_summary(deps.session, deps.tenant_id, wanted, locale=deps.locale)
        if summary is None:
            return jsonable(
                {
                    "found": False,
                    "note": agent_flight_note("agent.flight.no_match", deps.locale),
                    "matches": await find_flights(deps.session, deps.tenant_id),
                }
            )
        return jsonable({"found": True, **summary})

    matches = await find_flights(deps.session, deps.tenant_id, query=query, flown_on=flown_on)
    if not matches:
        return jsonable(
            {
                "found": False,
                "note": agent_flight_note("agent.flight.no_match", deps.locale),
                "matches": await find_flights(deps.session, deps.tenant_id),
            }
        )
    if len(matches) == 1:
        summary = await flight_summary(
            deps.session, deps.tenant_id, UUID(matches[0]["flight_id"]), locale=deps.locale
        )
        if summary is not None:
            return jsonable({"found": True, **summary})
    return jsonable(
        {
            "found": False,
            "note": agent_flight_note("agent.flight.several_matches", deps.locale),
            "matches": matches,
        }
    )


# ---------------------------------------------------------------------------
# Knowledge tools
# ---------------------------------------------------------------------------
# Central, shared, read-only. No tenant filter because there is no tenant column:
# the AIP is the AIP for everybody.

knowledge_tools = FunctionToolset[AgentDeps](docstring_format="google", id="knowledge")


async def _corpus_is_loaded(session) -> bool:
    """Is there anything at all to ground an answer in?

    A thin wrapper over `aerset_domain.retrieval` and not a re-export: it is the
    one seam a test can substitute to assert this module's own behaviour —
    the numbering, the `ToolReturn.metadata`, the empty-corpus sentence — without
    a database and without paying for an embedding.
    """
    return await corpus_is_loaded(session)


async def _record_the_embedding_spend(session: Any, tenant_id: str, spend: EmbeddingSpend) -> None:
    """Where this service writes down a paid embedding: it REPORTS it.

    **The agent reports and the API bills**, which is the whole of the split.
    `usage_events.tenant_id` is `NOT NULL` with a foreign key against
    `organization`, `costs.price_for` is the API's authority over price, and this
    service's database role has no `INSERT` at all (migration 0129). So the spend
    is appended to the turn's list, travels in `TurnEvent.embedding` and is
    written by `record_embedding_spend` on the other side — nothing here is
    priced and nothing here is inserted.

    **The LOG LINE stays** even now that the field exists. It is one line per
    provider call, it is what makes the volume recoverable while wave 90 is still
    wiring the consumer, and it is the only trace on the paths that have no turn
    to ride on (the briefing today, a script tomorrow).

    `model` is `None` on the backends nobody invoices (`dev`, `bge-m3`,
    `ollama`, `tei`) and then `usage` is `None` too: the call is COUNTED and the
    price is not invented. A tariffed zero would add to the totals as if it were
    money, which is worse than the gap.

    **No `thoughts` are subtracted here and there is nothing to subtract**, which
    is worth saying because `engine.usage_of` does subtract them four files away.
    Two independent reasons: an embedding returns a VECTOR, so `output_tokens` is
    zero by construction (`embeddings.Embedder.last_usage` says so in its own
    docstring) and reasoning is a generation concept; and the number here comes
    from `aerset_domain.embeddings`, not from Pydantic AI, so the premise that
    made the subtraction necessary — that `models/google.py` folds thoughts INTO
    the output count — is not even true of this path. Copying that arithmetic
    over would be wrong twice.
    """
    collected = _OF_THIS_TURN.get()
    if collected is not None:
        collected.append(
            EmbeddingCall(
                model=spend.model,
                usage=_usage_of_a_spend(spend.usage) if spend.model else None,
                variants=spend.variants,
            )
        )
    log.info(
        "agent_embedding_spend",
        tenant=tenant_id,
        model=spend.model,
        input_tokens=spend.usage.input_tokens if spend.usage else None,
        variants=spend.variants,
        reported=collected is not None,
    )


def _usage_of_a_spend(usage: TokenUsage | None) -> Usage:
    """A `TokenUsage` into the wire's four numbers, field for field.

    Not `engine.usage_of`: that one subtracts the reasoning because Pydantic AI
    folds it into the output count, and this number never went through Pydantic
    AI. Here the four fields are carried across unchanged, which is what lets
    `record_embedding_spend` read them without reinterpreting anything.
    """
    if usage is None:  # pragma: no cover - guarded by the caller
        return Usage(input=0, output=0, reasoning=0, cached=0)
    return Usage(
        input=usage.input_tokens,
        output=usage.output_tokens,
        reasoning=usage.reasoning_tokens,
        cached=usage.cached_tokens,
    )


async def _retrieve(session, query: str, *, tenant_id: str, backend: str, url: str, key: str):
    """Top-6 corpus chunks for a query.

    **`tenant_id` is passed and is never `None` here**, and neither is the sink:
    embedding the question is a billed call to the provider BEFORE the database
    is touched, and both parameters exist so that a new place that searches the
    corpus cannot forget to answer «whose money is this» and «who writes it
    down». `None` on either is the public MCP caller's answer and nobody else's.
    """
    return await retrieve(
        session,
        query,
        tenant_id=tenant_id,
        on_usage=_record_the_embedding_spend,
        backend=backend,
        embeddings_url=url,
        api_key=key,
        limit=6,
    )


def _numerar(deps: AgentDeps, chunk) -> tuple[int, bool]:
    """The number this chunk is cited by, and whether it is NEW in this turn.

    It is handed out here and not in the web because the number has to be in what
    the model READS: if the rendering assigned it, the `[2]` in the text and the
    «[2]» in the list would be two different numberings that coincide by accident.

    It groups by DOCUMENT (title + link), not by chunk: two chunks of the same
    Real Decreto are one source, and numbering them apart fills the list with
    identical entries the reader has to discard one by one.
    """
    key = (chunk.title, chunk.url)
    for existing in deps.citations:
        if (existing["title"], existing["url"]) == key:
            return int(existing["n"]), False
    entry = {
        "n": len(deps.citations) + 1,
        "title": chunk.title,
        "source": chunk.source,
        "url": chunk.url,
        # What KIND of document this is — from `corpus_documents.doc_type`, which
        # lets a reader tell a Real Decreto from a study note before following
        # the link (wave 70).
        "doc_type": chunk.doc_type,
        "vintage": chunk.vintage,
    }
    deps.citations.append(entry)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    return int(entry["n"]), True


@knowledge_tools.tool
async def search_regulation(ctx: RunContext[AgentDeps], query: str) -> ToolReturn:
    """Busca en el corpus normativo compartido (AESA, BOE, EASA). Úsala para cualquier pregunta sobre qué dice la norma. Devuelve pasajes con su fuente.

    Args:
        query: La consulta en español

    Note:
        Shared platform data: there is no tenant column to filter on, and no
        tenant argument either. The `n` each passage carries is the `[2]` the
        reader sees below the answer, so it is handed out HERE, where the model
        reads it.

        The sources ride in `ToolReturn.metadata` and NOT in the value the model
        gets: `return_value` is the model's, `metadata` is ours and is what feeds
        the `sources` event. One list, two readers, no second numbering.
    """
    deps = ctx.deps
    # «No match for this query» and «there is no corpus» are the same empty list,
    # and the difference decides whether the model should say «no encuentro eso»
    # or shut up entirely. Left ambiguous it fills the gap from memory: measured
    # on the briefing path with an empty corpus, it produced an insurance
    # obligation attributed to a real regulation number that says no such thing.
    if not await _corpus_is_loaded(deps.session):
        return ToolReturn(
            return_value={
                "passages": [],
                "count": 0,
                "corpus_status": (
                    "EL CORPUS NORMATIVO ESTA VACIO en este entorno. No hay ninguna fuente que "
                    "citar. No respondas la pregunta normativa con conocimiento propio: di que "
                    "no tienes informacion y que el corpus todavia no esta cargado."
                ),
            },
            metadata={"sources": []},
        )

    chunks = await _retrieve(
        deps.session,
        query,
        tenant_id=deps.tenant_id,
        backend=deps.embeddings_backend,
        url=deps.embeddings_url,
        key=deps.embeddings_api_key,
    )
    passages = []
    nuevas: list[dict] = []
    for c in chunks:
        pasaje = {
            "text": c.content,
            "source": c.source,
            "title": c.title,
            "url": c.url,
            "doc_type": c.doc_type,
            "vintage": c.vintage,
        }
        # The number ONLY exists when the list is going to be shown: the model
        # cannot cite a number it has not seen, so the switch does not depend on
        # the prompt being obeyed alone.
        if deps.show_citations:
            n, is_new = _numerar(deps, c)
            pasaje["n"] = n
            if is_new:
                nuevas.append(deps.citations[n - 1])  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        passages.append(pasaje)
    return ToolReturn(
        return_value=jsonable({"passages": passages, "count": len(chunks)}),
        metadata={"sources": nuevas},
    )


@knowledge_tools.tool
async def find_aerodromes(
    ctx: RunContext[AgentDeps], lat: float, lon: float, radius_km: float = 30
) -> dict:
    """Aeródromos y helipuertos cerca de una coordenada, con sus frecuencias publicadas. Información compartida de la plataforma.

    Args:
        lat: Latitud en grados decimales
        lon: Longitud en grados decimales
        radius_km: 30 por defecto

    Note:
        Shared reference data — the same airfield for every tenant, and no tenant
        argument.
    """
    rows = (
        (
            await ctx.deps.session.execute(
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
    return jsonable({"aerodromes": [dict(r) for r in rows], "count": len(rows)})


@knowledge_tools.tool
async def drone_specs(ctx: RunContext[AgentDeps], query: str) -> dict:
    """Especificaciones de fabricante del catálogo compartido: peso, clase EASA, límite de viento, rango de temperatura. Busca por marca o modelo.

    Args:
        query: Marca o modelo, p. ej. mavic

    Note:
        Central on purpose: a Mavic 3's wind limit is the same for every operator,
        and maintaining one catalogue is a reason to subscribe rather than a cost
        each tenant pays alone. No tenant argument.
    """
    rows = await _catalogue_models(ctx.deps.session, query)
    return jsonable({"models": rows, "count": len(rows)})


async def _catalogue_models(session: Any, query: str) -> list[dict[str, Any]]:
    """The ONE query over `equipment_models`, by brand or model.

    Factored and not copied: `drone_specs` shows the rows to the model and
    `flight_requirements` reads weight and class off ONE of them, and two
    spellings of «which rows match a name» would answer «which drone» two
    different ways in the same turn.
    """
    rows = (
        (
            await session.execute(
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
    return [dict(r) for r in rows]


def _pick_model(rows: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    """The one row a name points at, or `None` when it points at several.

    An exact match on the model or on «brand model» wins over a substring («Mini
    3» is a row of its own and also a substring of «Mini 3 Pro»); a single row
    wins by being alone; anything else is NOT a choice this function makes — the
    tool evaluates without the aircraft and hands the candidates back, and the
    engine's own rule keeps a weight-conditioned requirement applicable when the
    weight is unknown, which is the safe side.
    """
    wanted = geo.fold(query)
    exact = [
        r
        for r in rows
        if geo.fold(str(r.get("model") or "")) == wanted
        or geo.fold(f"{r.get('brand') or ''} {r.get('model') or ''}") == wanted
    ]
    if len(exact) == 1:
        return exact[0]
    if len(rows) == 1:
        return rows[0]
    return None


# ---------------------------------------------------------------------------
# A place, and what the catalogue demands there (wave 91)
# ---------------------------------------------------------------------------

#: `description=` and NOT a docstring, bilingual, like the five tools of the
#: public MCP: `test_no_promises.py` sweeps string literals and excludes
#: docstrings by position, and a tool description is the most consequential copy
#: of this service — it is what the model reads before deciding what our answer
#: means. `apps/agent/src` is in `PYTHON_TREES`, so this text is inside the sweep.
FLIGHT_REQUIREMENTS_DESCRIPTION = (
    "Qué trámites exige el catálogo de Aerset para volar en un PUNTO de España: "
    "el motor determinista de permisos sobre las zonas UAS de ENAIRE, los espacios "
    "protegidos de MITECO y el aeródromo más cercano, con el régimen de categoría "
    "abierta de la aeronave. DOS entradas: `place` (un lugar por su nombre, que se "
    "geocodifica; si hay varios candidatos devuelve `ambiguous: true` con la lista y "
    "NO evalúa: pregunta cuál) o `lat`/`lon` (coordenadas en la mano, sin "
    "geocodificar nada). `environment` es de QUIEN PREGUNTA (URBAN, RURAL, COASTAL, "
    "INDUSTRIAL, PROTECTED_NATURAL): si no lo ha dicho ni se deduce de sus palabras, "
    "pregúntaselo antes de llamar. `drone_model` resuelve peso y clase contra el "
    "catálogo. Cada requisito trae su autoridad, su plazo, su fuente y su fecha de "
    "revisión; `lead_time_verified: true` con `lead_time_days: null` es un plazo "
    "verificado como inexistente; `reachable: false` significa que el plazo de ese "
    "trámite ya ha pasado para la fecha pedida y `earliest_date` es la primera fecha "
    "para la que aún llegaría. `operation_subcategories` dice en qué subcategoría cae "
    "la operación (A1, A2, A3 o SPECIFIC); `null` significa aeronave desconocida y "
    "entonces las reglas por peso y por subcategoría se exigen POR PRECAUCIÓN. La "
    "respuesta es lo que el catálogo EXIGE, nunca un veredicto sobre la operación: "
    "`not_covered` enumera lo que no consulta y la última palabra la tienen AESA y el "
    "visor de ENAIRE. Sin `drone_model` mira el INVENTARIO del estudio: una sola "
    "aeronave se asume (`drone.assumed_from_inventory: true`, dilo y ofrece "
    "corregirla), varias vuelven en `aircraft_candidates` para preguntar cuál. Cuando "
    "el turno lo permite, trae además el CIELO del punto para la fecha: `airspace` "
    "(zonas con sus techos y si alcanzan `height_m`, NOTAM vigentes con su texto, cota "
    "del terreno, obstáculos y su `above_ceiling_m`) y `weather` (el día pedido: "
    "viento y rachas máximos, lluvia, orto y ocaso, el veredicto `window.worst` con "
    "sus `concerns`, y las horas si el plan las trae). `weather.available: false` "
    "es un día fuera del horizonte o un proveedor caído: no lo menciones. · What "
    "Aerset's catalogue "
    "demands for a flight at a POINT in Spain: the deterministic permit engine over "
    "ENAIRE's UAS zones, MITECO's protected areas and the nearest aerodrome, with the "
    "aircraft's open-category regime. TWO entries: `place` (a place by name, "
    "geocoded; several candidates come back as `ambiguous: true` with the list and "
    "nothing is evaluated: ask which) or `lat`/`lon` (coordinates in hand, nothing "
    "geocoded). `environment` is the ASKER's (URBAN, RURAL, COASTAL, INDUSTRIAL, "
    "PROTECTED_NATURAL): if it was neither said nor inferable from their words, ask "
    "before calling. `drone_model` resolves weight and class marking from the "
    "catalogue. Every requirement carries its authority, lead time, source and "
    "review date; `lead_time_verified: true` with `lead_time_days: null` is a lead "
    "time verified as absent; `reachable: false` means that filing's lead time has "
    "already passed for the requested date and `earliest_date` is the first date it "
    "would still reach. `operation_subcategories` says which subcategory the "
    "operation falls under (A1, A2, A3 or SPECIFIC); `null` is an unknown aircraft, "
    "and then the weight- and subcategory-conditioned rules are demanded AS A "
    "PRECAUTION. The answer is what the catalogue DEMANDS, never a "
    "verdict on the operation: `not_covered` names what is not consulted, and the "
    "authority and ENAIRE's viewer have the last word. Without `drone_model` it looks "
    "at the studio's INVENTORY: one aircraft is assumed (`drone.assumed_from_inventory: "
    "true`; say so and offer to correct it), several come back as "
    "`aircraft_candidates` to ask which. When the turn allows it, it also brings the "
    "SKY over the point for the date: `airspace` (zones with their ceilings and "
    "whether they reach `height_m`, active NOTAMs with their text, terrain elevation, "
    "obstacles with `above_ceiling_m`) and `weather` (the day asked: max wind and "
    "gusts, rain, sunrise and sunset, the `window.worst` verdict with its `concerns`, "
    "and the hours when the plan carries them). `weather.available: false` is a day "
    "beyond the horizon or a provider outage: do not mention it."
)

#: The API answers a point in ~1 s with ENAIRE warm and up to `TIMEOUT_S` (10 s)
#: when it has to ask servAIS; 15 s to read leaves that whole budget and a
#: margin, 5 s to connect is a pod that is not there.
API_TIMEOUT = httpx2.Timeout(15.0, connect=5.0)

#: The route, by path. `Settings.api_url` supplies the host.
REQUIREMENTS_PATH = "/v1/public/regulation/requirements"

# ---------------------------------------------------------------------------
# The SKY over the point (2026-09-18): airspace and weather, through the API
# ---------------------------------------------------------------------------
#
# The owner's decision of that day: «¿puedo volar en X?» is answered looking at
# what the product already knows and the assistant did not reach — the NOTAMs,
# the terrain, the obstacles and the weather window of the day. Both live behind
# `current_principal` on the API: `/v1/geo/weather` prices its Open-Meteo call to
# the tenant and trims the horizon by PLAN, `/v1/geo/airspace` counts the terrain
# call and assesses each NOTAM against the flight. Re-implementing either here
# would be a second copy of a verdict, so the tool ASKS the API — with the turn
# token the API signed into this turn (`TurnRequest.turn_token`), a five-minute
# credential that opens exactly these two GETs and nothing else
# (`aerset_api.auth.TURN_TOKEN_PATHS`).
#
# Two reads in ONE round, gathered: they are HTTP calls and not queries on the
# shared session, so the sequential rule of `_retrieve` does not apply. Without a
# token the sky is simply not consulted and the answer carries neither key — the
# prompt reads their absence as «say nothing about the weather», which is the
# owner's rule for a feature that is an extra when it exists.
AIRSPACE_PATH = "/v1/geo/airspace"
WEATHER_PATH = "/v1/geo/weather"
TURN_TOKEN_HEADER = "x-turn-token"

#: The airspace route asks servAIS, VIGOR and the terrain in one round trip and
#: the obstacles in a second, with 15 s of its own; the weather route 10 s. Twenty
#: to read is that budget plus a margin; five to connect is a pod that is not
#: there.
SKY_TIMEOUT = httpx2.Timeout(20.0, connect=5.0)

#: What travels to the model per zone, NOTAM and hour. A zone's `message` is
#: prose ENAIRE writes for a screen and a NOTAM's text is a telegram; both are
#: kept, trimmed, so the model can quote what applies without the payload
#: growing past what a round can afford.
ZONE_MESSAGE_CHARS = 280
NOTAM_TEXT_CHARS = 320
MAX_SKY_HOURS = 24
#: The open-category ceiling, Regulation (EU) 2019/947. Written here rather than
#: imported from the API: this service cannot import `aerset_api` (ADR-057).
OPEN_CATEGORY_CEILING_M = 120

#: The refusal's list, derived from the enum so it cannot go stale.
ENVIRONMENTS = tuple(member.value for member in Environment)

#: What is NOT reached from this tool, said in the answer and in CLAUDE.md, with
#: the dossier (§5.1, §10.4) as the source. The route's own `not_covered` names
#: the sources IT does not consult (NOTAM, terrain, obstacles); these are the
#: three the ROUTE cannot know about this caller.
TERRAIN_NOT_REACHED = "La cota del terreno: un suelo AMSL sin cota cuenta, del lado restrictivo."
NOT_REACHED = (
    "Las reglas PROPIAS del estudio y sus desactivaciones: se evalúa el catálogo "
    "GENERAL, así que una regla que el estudio desactivó se exige igual (falla "
    "hacia avisar de más).",
    # Dropped from the answer when the airspace was consulted (2026-09-18): that
    # route resolves the AMSL floors against the terrain and reports the figure.
    TERRAIN_NOT_REACHED,
    "Una capa de usos del suelo: `environment` lo dice la persona, no la coordenada.",
)


def _settings() -> Settings:
    """The seam a test replaces. `get_settings` is `lru_cache`d and reads `.env`."""
    return get_settings()


def _http_client(timeout: httpx2.Timeout) -> httpx2.AsyncClient:
    """The seam a test replaces with an `httpx2.MockTransport` — a REAL transport
    of the same library, never a double of the tool."""
    return httpx2.AsyncClient(timeout=timeout)


def _record_the_geocode_lookup(
    tenant_id: str, *, query_chars: int, results: int, cached: bool
) -> None:
    """Where this service writes down a geocode: it REPORTS it (`GeocodeCall`).

    The same split as `_record_the_embedding_spend`: appended to the turn's list,
    carried in `TurnEvent.geocoding`, billed by the API with `record_metered`
    (kind `geocode_lookup`). A `cached=True` entry is reported and gets NO row on
    the other side — nothing was bought — which is why it still travels: the
    biller has to be able to tell the two apart, not guess from an absence.

    **The query does not travel and is not logged.** It is a person's words; the
    frame reaches the API's log and this line reaches ours. `query_chars` is
    enough to see abuse. The log line is per PAID call only (`cached=False`),
    because it is what `GEOCODE_AGENT_PER_TENANT.reason` says will be counted to
    re-read the cap.
    """
    collected = _GEOCODED_THIS_TURN.get()
    if collected is not None:
        collected.append(GeocodeCall(query_chars=query_chars, results=results, cached=cached))
    if not cached:
        log.info(
            "agent_geocode_lookup",
            tenant=tenant_id,
            results=results,
            cached=cached,
            query_chars=query_chars,
            reported=collected is not None,
        )


async def _resolve_place(deps: AgentDeps, place: str) -> dict[str, Any]:
    """A name → ONE candidate, or the reason there is not one.

    Returns `{"candidate": Candidate, "cached": bool}` on the one path that
    evaluates, and otherwise the dict the model reads: `resolved: false` with a
    `reason` (`not_found`, `rate_limited`, `geocoding_unavailable`,
    `geocoding_failed`) or `ambiguous: true` with the candidates.

    **The order is cache, then key, then bucket, then the call** — the three
    steps of carril D1 («caché, semáforo, llamada»), plus the key before the
    bucket because a pod that cannot buy anything must not spend the tenant's
    cap on a call it will never make. What the bucket counts is a call that
    LEAVES the pod, which is what the tenant pays for.
    """
    query = place.strip()
    if not query:
        return {"resolved": False, "reason": "not_found", "hint": "Indica un lugar."}

    hit = geo.cached(query)
    if hit is not None:
        _record_the_geocode_lookup(
            deps.tenant_id, query_chars=len(query), results=len(hit), cached=True
        )
        outcome = _outcome_of(hit)
        if "candidate" in outcome:
            # Said to the model too, not only to the biller: «resolved from
            # memory» is a fact about how fresh the point is.
            outcome["cached"] = True
        return outcome

    key = _settings().google_geocoding_api_key
    if not key:
        geo.warn_once("agent_geocode_key_missing")
        return {"resolved": False, "reason": "geocoding_unavailable"}

    if deps.geocodes_left is not None:
        made = sum(1 for call in (_GEOCODED_THIS_TURN.get() or []) if not call["cached"])
        if made >= deps.geocodes_left:
            # The studio's monthly allowance of paid geocodings is spent (#612, D7): the
            # call is Google Maps money the platform pays whoever pays the AI. It DEGRADES
            # like the hourly bucket below and the prompt's rule already covers it —
            # «pide las coordenadas y sigue con ellas»; cutting would leave someone in the
            # field without an answer.
            log.info("agent_geocode_plan_quota", tenant=deps.tenant_id)
            return {
                "resolved": False,
                "reason": "rate_limited",
                "limit": "monthly",
                "hint": "Se han agotado las búsquedas de lugar de este mes en el plan; "
                "pide las coordenadas.",
            }
    mark = await geo.hit_the_geocode_cap(deps.session, deps.tenant_id)
    if mark.exceeded:
        log.warning(
            "agent_geocode_rate_limited",
            tenant=deps.tenant_id,
            limit=mark.limit.prefix,
            retry_after_s=mark.reset_seconds,
        )
        return {
            "resolved": False,
            "reason": "rate_limited",
            "retry_after_s": mark.reset_seconds,
        }

    candidates: list[geo.Candidate] = []
    failure: str | None = None
    try:
        async with _http_client(geo.TIMEOUT) as client:
            candidates = await geo.geocode(client, query, key=key)
    except geo.GeocodeFailed as exc:
        failure = exc.status
    except Exception as exc:
        # `type(exc).__name__` and never `str(exc)`: an httpx2 message carries
        # the URL, and the URL carries the key.
        failure = type(exc).__name__
    finally:
        # Paid whether or not the answer arrived (`GEOCODE_LOOKUP`'s rule): the
        # request left the pod, so it is reported either way.
        _record_the_geocode_lookup(
            deps.tenant_id, query_chars=len(query), results=len(candidates), cached=False
        )
    if failure is not None:
        log.warning("agent_geocode_failed", tenant=deps.tenant_id, status=failure)
        return {"resolved": False, "reason": "geocoding_failed", "status": failure}

    geo.remember(query, candidates)
    return _outcome_of(candidates)


def _outcome_of(candidates: list[geo.Candidate]) -> dict[str, Any]:
    if not candidates:
        return {
            "resolved": False,
            "reason": "not_found",
            # The measured sentence of `/api/geocode`: «Santander» alone does not
            # resolve, «Santander, España» does.
            "hint": "No encontramos ese sitio. Prueba a añadir la provincia o el país.",
        }
    distinct: dict[str, geo.Candidate] = {}
    for candidate in candidates:
        distinct.setdefault(candidate.formatted_address, candidate)
    if len(distinct) > 1:
        return {
            "resolved": False,
            "ambiguous": True,
            "candidates": [c.as_dict() for c in distinct.values()],
        }
    return {"candidate": next(iter(distinct.values()))}


#: The two categories of `equipment` that are an AIRCRAFT. A remote, a battery
#: or a camera have no weight the engine reads.
AIRCRAFT_CATEGORIES = ("DRONE_FPV", "DRONE_STAB")


async def _inventory_aircraft(session: Any, tenant_id: str) -> list[dict[str, Any]]:
    """The tenant's aircraft, for the assumption the owner asked for (2026-09-18).

    «Se asume o nombra, pero se pregunta también abiertamente»: with ONE aircraft
    in the inventory the tool evaluates for it and says so, and the prompt ends
    the turn offering to correct it; with several it evaluates without one and
    hands the list back so the prompt can ask which. `eas_class` here is the
    UNIT's answer (issue #232): `LEGACY` when its owner never confirmed the
    label, which is what the route wants for an unmarked airframe.
    """
    rows = (
        (
            await session.execute(
                text(
                    """
                    SELECT brand, model, weight_g, eas_class, max_wind_ms, status
                    FROM equipment
                    WHERE tenant_id = :tenant AND category = ANY(:categories)
                    ORDER BY model
                    LIMIT 10
                    """
                ),
                {"tenant": tenant_id, "categories": list(AIRCRAFT_CATEGORIES)},
            )
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


def _trim(value: Any, chars: int) -> str | None:
    if not value:
        return None
    text_ = " ".join(str(value).split())
    return text_ if len(text_) <= chars else text_[: chars - 1] + "…"


def _airspace_of(answer: Any, *, height_m: int | None) -> dict[str, Any]:
    """The airspace route's body, trimmed to what a model can act on."""
    if isinstance(answer, BaseException):
        log.error("agent_airspace_unreachable", error=type(answer).__name__)
        return {"available": False, "reason": "api_unreachable"}
    if answer.status_code == 429:
        return {"available": False, "reason": "rate_limited"}
    if answer.status_code != 200:
        log.error("agent_airspace_failed", status=answer.status_code)
        return {"available": False, "reason": f"api_{answer.status_code}"}
    body = answer.json() or {}
    if not body.get("available"):
        return {"available": False, "reason": "enaire_unavailable"}
    zones = []
    for z in body.get("zones") or []:
        contact = z.get("contact") or {}
        zones.append(
            {
                "name": z.get("name"),
                "identifier": z.get("identifier"),
                "kind": z.get("kind"),
                "reasons": z.get("reasons"),
                "lower": z.get("lower"),
                "lower_reference": z.get("lower_reference"),
                "upper": z.get("upper"),
                "upper_reference": z.get("upper_reference"),
                "applies_at_height": z.get("applies_at_height"),
                "authority": contact.get("authority"),
                "service": contact.get("service"),
                "message": _trim(z.get("message"), ZONE_MESSAGE_CHARS),
            }
        )
    notams = []
    for n in body.get("notams") or []:
        notams.append(
            {
                "notam_id": n.get("notam_id"),
                "aerodrome": n.get("aerodrome"),
                "valid_from": n.get("valid_from"),
                "valid_to": n.get("valid_to"),
                "daily_schedule": n.get("daily_schedule"),
                "applies": n.get("applies"),
                "period": n.get("period"),
                "schedule": n.get("schedule"),
                "height": n.get("height"),
                "text": _trim(n.get("text"), NOTAM_TEXT_CHARS),
            }
        )
    obstacles = body.get("obstacles") or {}
    # The AGL floors above the ground among the zones: when the person has not
    # said a height and this is not empty, the verdict DEPENDS on it (a 60 m CTR
    # floor is coordination or not), so the prompt asks with those numbers as
    # the buttons. AMSL floors are left out: without a terrain figure in hand
    # they are not a height anybody can answer «below» or «above» to. And floors
    # AT OR ABOVE the open-category ceiling are left out too (the TMA at 305 m AGL
    # over Santander): a zone applies only to a flight that goes ABOVE its floor
    # (`engine.zone_applies_at_height`, `>`), so they split no verdict a flight of
    # at most 120 m can reach, and offering «Más de 305 m» as a button is a
    # question nobody in that category answers.
    floors_agl = sorted(
        {
            float(z["lower"])
            for z in zones
            if z.get("lower")
            and (z.get("lower_reference") or "").upper() == "AGL"
            and float(z["lower"]) < OPEN_CATEGORY_CEILING_M
        }
    )
    return {
        "available": True,
        "judged_at_height_m": height_m,
        "floors_agl": floors_agl,
        "terrain_elevation_m": body.get("terrain_elevation_m"),
        "zones": zones,
        "notams": notams,
        "obstacles": {
            "available": bool(obstacles.get("available")),
            "radius_m": obstacles.get("radius_m"),
            "total": obstacles.get("total", 0),
            "nearest": [
                {
                    "kind": o.get("kind"),
                    "name": o.get("name"),
                    "top_m": o.get("top_m"),
                    "height_m": o.get("height_m"),
                    "distance_m": o.get("distance_m"),
                    "lighted": o.get("lighted"),
                    "above_ceiling_m": o.get("above_ceiling_m"),
                }
                for o in (obstacles.get("obstacles") or [])
            ],
        },
        "frequencies": [
            {"service": f.get("service"), "value": f.get("value"), "name": f.get("name")}
            for f in (body.get("frequencies") or [])
        ],
        "attribution": body.get("attribution"),
        "viewer_url": body.get("viewer_url"),
    }


def _weather_of(answer: Any, *, for_date: str) -> dict[str, Any]:
    """The weather route's body, reduced to THE day asked.

    «Si se escapa, ni lo menciona» (the owner, 2026-09-18): a day beyond the
    provider's — or the plan's — horizon comes back `available: false` with
    `beyond_horizon`, and the prompt treats any unavailable weather as a topic
    not to raise. The verdict (`window.worst` and its concerns) is the SAME
    deterministic assessment the shoot screen paints; nothing is judged here.

    **The wind aloft travels when a height was asked (2026-10-02).** With
    `height_m` the route picks the published level that stands for it
    (`aloft.level_for`, the same one the shoot screen and «Rodando» show) and
    every hour carries `wind_aloft_ms` and `shear_ms`; `aloft` says which level
    and whether it is BELOW the height asked (the model publishes nothing as
    high). Without them the assistant had only the 10 m wind and answered «no
    figure at 80 m» beside a screen that painted one. No `aloft` = no figure
    aloft, and the prompt says so instead of estimating one.
    """
    if isinstance(answer, BaseException):
        log.error("agent_weather_unreachable", error=type(answer).__name__)
        return {"available": False, "reason": "api_unreachable"}
    if answer.status_code == 429:
        return {"available": False, "reason": "rate_limited"}
    if answer.status_code != 200:
        log.error("agent_weather_failed", status=answer.status_code)
        return {"available": False, "reason": f"api_{answer.status_code}"}
    body = answer.json() or {}
    if not body.get("available"):
        return {"available": False, "reason": "provider_unavailable"}
    day = next((d for d in body.get("days") or [] if d.get("date") == for_date), None)
    if day is None:
        return {
            "available": False,
            "reason": "beyond_horizon",
            "horizon_days": body.get("horizon_days"),
        }
    hours = [
        {
            "hour": h.get("hour"),
            "wind_ms": h.get("wind_ms"),
            "gusts_ms": h.get("gusts_ms"),
            "precipitation_probability": h.get("precipitation_probability"),
            "visibility_m": h.get("visibility_m"),
            "temperature_c": h.get("temperature_c"),
            "wind_aloft_ms": h.get("wind_aloft_ms"),
            "shear_ms": h.get("shear_ms"),
            "worst": h.get("worst"),
            "daylight": h.get("daylight"),
        }
        for h in (body.get("hours") or [])
        if h.get("date") == for_date
    ][:MAX_SKY_HOURS]
    window = body.get("window") or None
    if window is not None:
        window = {
            "worst": window.get("worst"),
            "concerns": [
                {
                    "factor": c.get("factor"),
                    "severity": c.get("severity"),
                    "message": c.get("message"),
                }
                for c in (window.get("concerns") or [])
            ],
            "sunrise": window.get("sunrise"),
            "sunset": window.get("sunset"),
            "after_sunset": window.get("after_sunset"),
            "wind_aloft_max_ms": window.get("wind_aloft_max_ms"),
            "shear_max_ms": window.get("shear_max_ms"),
        }
    level = body.get("aloft") or None
    if level is not None:
        level = {
            "height_m": level.get("height_m"),
            "asked_m": level.get("asked_m"),
            "below_ceiling": level.get("below_ceiling"),
        }
    return {
        "available": True,
        "date": for_date,
        "day": {
            "weather_code": day.get("weather_code"),
            "temp_min": day.get("temp_min"),
            "temp_max": day.get("temp_max"),
            "precipitation_mm": day.get("precipitation_mm"),
            "precipitation_probability": day.get("precipitation_probability"),
            "wind_max_ms": day.get("wind_max_ms"),
            "wind_gusts_ms": day.get("wind_gusts_ms"),
            "sunrise": day.get("sunrise"),
            "sunset": day.get("sunset"),
        },
        "window": window,
        "hours": hours,
        "hourly_detail": bool(hours),
        "aloft": level,
        "planetary_kp": body.get("planetary_kp"),
        "attribution": body.get("attribution"),
    }


async def _sky(
    deps: AgentDeps, *, lat: float, lon: float, for_date: str, height_m: int | None
) -> dict[str, Any]:
    """Airspace and weather over the point, as this tenant, in one gathered round."""
    base = _settings().api_url.rstrip("/")
    headers = {TURN_TOKEN_HEADER: deps.turn_token}
    air: dict[str, Any] = {"lat": lat, "lon": lon, "date": for_date}
    if height_m is not None:
        air["height_m"] = height_m
    wx: dict[str, Any] = {"lat": lat, "lon": lon, "date": for_date}
    if height_m is not None:
        # The same height as the zones: the weather route answers with the wind at
        # the published level that stands for it, and judges it (#287).
        wx["height_m"] = height_m
    async with _http_client(SKY_TIMEOUT) as client:
        airspace, weather = await asyncio.gather(
            client.get(base + AIRSPACE_PATH, params=air, headers=headers),
            client.get(base + WEATHER_PATH, params=wx, headers=headers),
            return_exceptions=True,
        )
    return {
        "airspace": _airspace_of(airspace, height_m=height_m),
        "weather": _weather_of(weather, for_date=for_date),
    }


@knowledge_tools.tool(description=FLIGHT_REQUIREMENTS_DESCRIPTION)
async def flight_requirements(
    ctx: RunContext[AgentDeps],
    *,
    environment: Annotated[
        str,
        Field(
            description=(
                "Entorno del vuelo, de quien pregunta: URBAN, RURAL, COASTAL, INDUSTRIAL "
                "o PROTECTED_NATURAL. Sin valor por defecto: si no lo sabes, pregunta."
            )
        ),
    ],
    place: Annotated[
        str | None,
        Field(description="El lugar por su nombre, p. ej. «Casino de Santander». Se geocodifica."),
    ] = None,
    lat: Annotated[float | None, Field(description="Latitud en grados decimales")] = None,
    lon: Annotated[float | None, Field(description="Longitud en grados decimales")] = None,
    night: Annotated[bool, Field(description="true si el vuelo es nocturno")] = False,
    date: Annotated[
        str | None,
        Field(description="Fecha prevista del vuelo, AAAA-MM-DD. Hoy si no se indica."),
    ] = None,
    drone_model: Annotated[
        str | None,
        Field(description="Modelo de la aeronave, p. ej. «Mini 3 Pro», para su peso y su clase."),
    ] = None,
    height_m: Annotated[
        int | None,
        Field(
            ge=0,
            le=500,
            description=(
                "Altura prevista sobre el suelo, en metros, si la persona la dijo. Decide "
                "qué zonas y NOTAM alcanzan el vuelo, qué obstáculos quedan por encima y "
                "a qué altura se da el viento (`weather.aloft`). Pásala SIEMPRE que "
                "pregunten el viento a una altura."
            ),
        ),
    ] = None,
) -> ToolReturn:
    deps = ctx.deps
    try:
        env = Environment(environment.strip().upper())
    except ValueError, AttributeError:
        return ToolReturn(
            return_value={
                "error": f"`environment` no válido: «{environment}».",
                "valid_environments": list(ENVIRONMENTS),
            }
        )
    if date is not None:
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            return ToolReturn(
                return_value={"error": f"`date` no válida: «{date}». Formato AAAA-MM-DD."}
            )

    result: dict[str, Any] = {}
    if lat is None or lon is None:
        if not place:
            return ToolReturn(
                return_value={
                    "resolved": False,
                    "reason": "missing_place",
                    "hint": "Indica `place` (un lugar) o `lat` y `lon` (una coordenada).",
                }
            )
        outcome = await _resolve_place(deps, place)
        candidate = outcome.get("candidate")
        if candidate is None:
            # Not resolved, ambiguous, capped or unavailable: the model reads why,
            # and NOTHING is evaluated — a point picked in silence is the failure
            # this tool cannot recover from.
            return ToolReturn(return_value=jsonable(outcome))
        lat, lon = candidate.lat, candidate.lon
        result["place"] = {**candidate.as_dict(), "cached": bool(outcome.get("cached", False))}

    params: dict[str, Any] = {
        "lat": lat,
        "lon": lon,
        "environment": env.value,
        # The words FastAPI's bool parser accepts; `str(True)` would be «True».
        "night": "true" if night else "false",
    }
    if date is not None:
        params["date"] = date
    if height_m is not None:
        # The engine judges the zones at the planned height (2026-09-18): a CTR
        # whose floor is 60 m AGL stops demanding coordination for a 30 m flight.
        params["height_m"] = height_m
    if not drone_model:
        # The owner's rule (2026-09-18): the aircraft comes from the INVENTORY
        # before it is asked for. One → evaluate for it and say so; several →
        # evaluate without one and hand the list back; none → as before.
        owned = await _inventory_aircraft(deps.session, deps.tenant_id)
        if len(owned) == 1:
            only = owned[0]
            result["drone"] = {
                "matched": True,
                "assumed_from_inventory": True,
                "brand": only["brand"],
                "model": only["model"],
                "weight_g": only["weight_g"],
                "class_marking": only["eas_class"],
                "max_wind_ms": only["max_wind_ms"],
                "note": (
                    "Única aeronave del inventario: se evalúa para ella. Dilo y ofrece corregirla."
                ),
            }
            if only["weight_g"] is not None:
                params["drone_weight_g"] = int(only["weight_g"])
            if only["eas_class"]:
                params["class_marking"] = str(only["eas_class"])
        elif owned:
            result["drone"] = {
                "matched": False,
                "note": "Varias aeronaves en el inventario: pregunta cuál antes de detallar.",
            }
            result["aircraft_candidates"] = [f"{r['brand']} {r['model']}" for r in owned]
    if drone_model:
        rows = await _catalogue_models(deps.session, drone_model)
        chosen = _pick_model(rows, drone_model)
        if chosen is None:
            result["drone"] = {
                "matched": False,
                "candidates": [f"{r['brand']} {r['model']}" for r in rows],
                "note": "Sin aeronave: el motor mantiene aplicables las reglas por peso.",
            }
        else:
            result["drone"] = {
                "matched": True,
                "brand": chosen["brand"],
                "model": chosen["model"],
                "weight_g": chosen["weight_g"],
                # `LEGACY` only if the row says so: the catalogue stores NULL for
                # an unmarked aircraft and NULL is not sent, so the route treats
                # the class as unknown and fails towards the restrictive side.
                "class_marking": chosen["eas_class"],
                "max_wind_ms": chosen.get("max_wind_ms"),
            }
            if chosen["weight_g"] is not None:
                params["drone_weight_g"] = int(chosen["weight_g"])
            if chosen["eas_class"]:
                params["class_marking"] = str(chosen["eas_class"])

    url = _settings().api_url.rstrip("/") + REQUIREMENTS_PATH
    try:
        async with _http_client(API_TIMEOUT) as client:
            response = await client.get(url, params=params)
    except Exception as exc:
        log.error("agent_flight_requirements_unreachable", error=type(exc).__name__)
        result.update({"available": False, "reason": "api_unreachable"})
        return ToolReturn(return_value=jsonable(result))
    if response.status_code >= 500:
        # NEVER an empty requirement list: «could not ask» is not «nothing applies».
        log.error("agent_flight_requirements_failed", status=response.status_code)
        result.update({"available": False, "reason": f"api_{response.status_code}"})
        return ToolReturn(return_value=jsonable(result))
    if response.status_code >= 400:
        # A 4xx is the model's to fix (a date out of range, a coordinate off the
        # planet); the detail is data it can read.
        result.update(
            {
                "available": False,
                "reason": f"api_{response.status_code}",
                "detail": response.text[:300],
            }
        )
        return ToolReturn(return_value=jsonable(result))

    # The JSON WHOLE: `not_covered`, `zones_available`, `protected_available`,
    # `judged_at_height_m`, `attribution`, `viewer_url` and `disclaimer` are what
    # makes the answer auditable, and the prompt tells the model to say them.
    body = response.json()
    result.update({"available": True, **body})
    not_reached = list(NOT_REACHED)
    if deps.turn_token:
        sky = await _sky(
            deps,
            lat=lat,
            lon=lon,
            for_date=date or datetime.now(UTC).date().isoformat(),
            height_m=height_m,
        )
        result.update(sky)
        if sky["airspace"].get("available"):
            # The terrain IS consulted now: the airspace route resolves AMSL
            # floors against it and reports the figure.
            not_reached = [line for line in NOT_REACHED if line != TERRAIN_NOT_REACHED]
    result["not_reached"] = not_reached
    return ToolReturn(return_value=jsonable(result))


# ---------------------------------------------------------------------------
# Asking the reader, with options (wave 92c)
# ---------------------------------------------------------------------------

#: A third family, of ONE tool, and neither a tenant nor a knowledge tool: it
#: reads no row, so it is announced as neither (`shared` is a question about
#: data, and this touches none). It gets no `call` event and no place in the
#: turn's `calls` — asking is not a consultation, and the `ask` event IS its
#: record.
dialogue_tools = FunctionToolset[AgentDeps](docstring_format="google", id="dialogue")

#: What a question may offer: enough to cover «URBAN / RURAL / COASTAL /
#: INDUSTRIAL / PROTECTED_NATURAL», few enough that a phone paints them as chips.
ASK_MIN_OPTIONS = 2
ASK_MAX_OPTIONS = 6

ASK_USER_DESCRIPTION = (
    "Haz UNA pregunta a la persona ofreciéndole opciones que la pantalla pinta como "
    "botones. Úsala cuando la respuesta correcta DEPENDE de una decisión suya y las "
    "opciones son pocas: el entorno del vuelo (URBAN, RURAL, COASTAL, INDUSTRIAL, "
    "PROTECTED_NATURAL), abierta (A2) o específica, cuál de varios candidatos de un "
    "lugar, o el modelo de la aeronave (con `free_text: true`). Una sola pregunta por "
    "turno, y después TERMINA el turno escribiendo esa misma pregunta en tu respuesta. "
    "La persona contesta con el texto de la opción, que llega como su siguiente "
    "mensaje. · Ask the person ONE question with options the screen paints as buttons. "
    "Use it when the right answer DEPENDS on a decision of theirs and the options are "
    "few: the flight's environment, open (A2) versus specific category, which of "
    "several place candidates, or the aircraft model (with `free_text: true`). One "
    "question per turn, then END the turn by writing that same question in your "
    "answer. The person replies with the option's text, which arrives as their next "
    "message."
)


@dialogue_tools.tool(description=ASK_USER_DESCRIPTION)
async def ask_user(
    ctx: RunContext[AgentDeps],
    *,
    question: Annotated[str, Field(description="La pregunta, en una frase.")],
    options: Annotated[
        list[str],
        Field(
            description=(
                "Entre 2 y 6 respuestas cortas, en castellano y en el orden en que se "
                'ofrecen, p. ej. ["Entorno urbano", "Campo", "Costa"].'
            )
        ),
    ],
    free_text: Annotated[
        bool,
        Field(description="true si además vale una respuesta escrita (un peso, un modelo)."),
    ] = False,
) -> dict[str, Any]:
    """Record the question for the engine, which emits it as the `ask` event.

    The tool RETURNS an instruction and not an answer: the run cannot pause for
    the reader, so the only correct continuation is to end the turn with the
    question written out, and the model is told so where it reads results.
    Malformed options are a result the model can read and fix, never a raise —
    the SAVEPOINT chapter's rule.
    """
    labels = [str(o).strip() for o in (options or []) if str(o).strip()]
    labels = list(dict.fromkeys(labels))  # order kept, repeats dropped
    if not question.strip():
        return {"error": "`question` está vacía."}
    if not ASK_MIN_OPTIONS <= len(labels) <= ASK_MAX_OPTIONS:
        return {
            "error": (
                f"`options` tiene que traer entre {ASK_MIN_OPTIONS} y {ASK_MAX_OPTIONS} "
                f"respuestas distintas; llegaron {len(labels)}."
            )
        }
    ctx.deps.asks.append(
        AskEvent(
            type="ask",
            question=question.strip(),
            options=[AskOption(value=label, label=label) for label in labels],
            free_text=bool(free_text),
        )
    )
    return {
        "asked": True,
        "next": (
            "Pregunta enviada a la pantalla con sus botones. TERMINA el turno ahora: "
            "escribe la pregunta en tu respuesta, sin llamar a más herramientas ni "
            "contestarla tú."
        ),
    }


# ---------------------------------------------------------------------------
# The SAVEPOINT, written once
# ---------------------------------------------------------------------------


class SavepointPerTool(WrapperToolset[AgentDeps]):
    """A SAVEPOINT around every tool call, wherever the tool lives.

    Without it, one failing query aborts the whole transaction and every later
    tool in the same turn dies with «current transaction is aborted» — so a
    single bad argument from the model takes down the entire answer instead of
    one lookup. An agent loop makes several calls per turn; they have to fail
    independently.

    **A failure is DATA and not a crash.** A model will occasionally invent a
    parameter or ask something the database refuses; returning that as a result
    the model can read lets it correct itself, and raising would turn a
    predictable LLM quirk into a 500 in the middle of a paid turn. The two shapes
    are told apart because the remedy differs: bad arguments are the model's to
    fix, anything else is ours to look at — hence the ERROR line.

    The identity strip is belt and braces on top of the schema: an identity
    argument cannot be declared (see this module's header), so this can only fire
    if somebody adds one, and then the log line is what says so.
    """

    async def call_tool(
        self,
        name: str,
        tool_args: dict[str, Any],
        ctx: RunContext[AgentDeps],
        tool: ToolsetTool[AgentDeps],
    ) -> Any:
        clean = {k: v for k, v in (tool_args or {}).items() if k not in FORBIDDEN_TOOL_ARGS}
        if len(clean) != len(tool_args or {}):
            log.warning("agent_stripped_identity_arg", tool=name, tenant=ctx.deps.tenant_id)
        try:
            async with ctx.deps.session.begin_nested():
                return await super().call_tool(name, clean, ctx, tool)
        except ModelRetry:
            # The tool asked the model to try again — that is a conversation and
            # not a failure, and swallowing it here would turn a retry into an
            # answer composed from an error string.
            raise
        except TypeError as exc:
            log.warning("agent_bad_tool_args", tool=name, error=str(exc)[:200])
            return {"error": f"Argumentos no válidos para '{name}'."}
        except Exception as exc:
            log.error("agent_tool_failed", tool=name, error=str(exc)[:300])
            return {"error": f"La herramienta '{name}' falló."}


#: The two families, each behind the one SAVEPOINT rule. Separate instances
#: rather than one combined toolset so `TOOLSET_OF` can answer, per call, which
#: side of the data boundary it touched — which is the `shared` flag of the
#: `call` event.
TENANT_TOOLSET: AbstractToolset[AgentDeps] = SavepointPerTool(tenant_tools)
KNOWLEDGE_TOOLSET: AbstractToolset[AgentDeps] = SavepointPerTool(knowledge_tools)
#: Behind the same SAVEPOINT for uniformity — it opens one it never needs.
DIALOGUE_TOOLSET: AbstractToolset[AgentDeps] = SavepointPerTool(dialogue_tools)

#: Tool names that only ever read SHARED data. Derived from the toolset rather
#: than transcribed, so a tenth tool cannot be born on the wrong side of a list
#: somebody forgot to edit.
KNOWLEDGE_TOOL_NAMES = frozenset(knowledge_tools.tools)
TENANT_TOOL_NAMES = frozenset(tenant_tools.tools)
#: The one tool that reads nothing and is therefore announced as nothing.
DIALOGUE_TOOL_NAMES = frozenset(dialogue_tools.tools)
ALL_TOOL_NAMES = TENANT_TOOL_NAMES | KNOWLEDGE_TOOL_NAMES | DIALOGUE_TOOL_NAMES
