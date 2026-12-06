# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two public, sessionless doors the MCP server calls (ADR-056, wave 83 lane c).

`apps/mcp` exposes Aerset's sourced knowledge of Spanish drone regulation as
MCP tools, so that an assistant answering «¿puedo volar mi dron en Santander?»
calls this product instead of paraphrasing a forum. The MCP server holds no
database credential and no domain logic: it talks to this API over HTTP, which is
why the two endpoints it needs live here and are `/v1/public/*`.

## What each of the two is, and why they are not one

- **`GET /public/regulation/search`** is RETRIEVAL over the corpus: the same
  `agent.retrieval.retrieve()` the assistant uses, with the same source
  penalties, the same two-per-document cap and the same bilingual dictionary of
  #218. It returns passages with their document, their URL and their vintage.
  **No generation happens on this path, ever** — see the header of `apps/mcp`:
  an anonymous caller never causes a call to a language model on our account.
- **`GET /public/regulation/requirements`** is the ENGINE: `permits.engine`
  evaluated over the global rule catalogue for a point, a date and an aircraft.
  It is deterministic, it is the same code the studio runs, and it names the
  regime and who demands each requirement. It never says an operation may go
  ahead (issue #223).

Keeping them apart is rule F6 stated as two URLs: the engine decides WHAT, and
the corpus is what explains HOW. A single endpoint returning both would invite a
caller to read the prose as the verdict.

## The order of the three steps, and it is carril D1's order

`search` costs money — one billed call to `gemini-embedding-2` per miss — so it is
built exactly like `GET /v1/geo/public/zones`:

1. **The cache first** (`_QUERIES`). A repeated question never reaches the
   provider and never touches the traffic light either: an answer that does not
   leave this process costs nobody anything, and charging it against a cap would
   refuse people for work that was not done.
2. **The traffic light second, and only on a miss**, so what the bucket counts is
   the OUTBOUND call — `REGULATION_SEARCH_PER_MINUTE`, whose comment carries the
   measured price of one call.
3. **The search last.**

Swapping 1 and 2 turns the caps into caps on requests and
`test_public_regulation.py` goes red.

## Nobody can be charged for this, and that is the decision rather than a gap

`usage_events.tenant_id` is `NOT NULL` with a foreign key against `organization`,
and an MCP caller is anonymous by construction. The three exits #195 enumerated
for the spot reclassification are the same three here, and the one taken is the
third-from-last: **the call is recorded as a LOG LINE and not as a row**
(`public_regulation_embedding`, written inside `retrieve()`), plus the two
rate-limit buckets, which between them are the counter the map's upstream calls
already have. A platform tenant sentinel was rejected: it is a fake row in
`organization`, i.e. a studio every screen that counts studios would have to
learn to skip. ADR-056 argues it with the numbers.

## Who can (issue #186 audit)

**Anybody, with no session at all, and that is the point of the wave rather than a
relaxation.** The audit's question is «who does this router open up to», and the answer
here has to be read route by route:

- **`GET /public/regulation/search`** — anyone. What it serves is the text of published
  law and of official guides, each fragment with the document it came from and that
  document's own date. There is nothing in it that belongs to anybody: the corpus is
  reference data with no `tenant_id` and no RLS, the same class as `protected_areas` and
  `permit_rules`. What is rationed is not access but RHYTHM, because the embedding is a
  billed call — hence the cache and the two caps, which degrade and never cut.
- **`GET /public/regulation/requirements`** — anyone. The engine is pure and the rules it
  reads are the GLOBAL catalogue only, with the tenant context cleared explicitly (see
  `public_rules()`). No studio's own rule and no studio's own override can reach this
  answer, which is the frontier that makes the route safe to leave open — and the one
  line that could lose it is the `set_tenant_context(session, "")`.

**What is NOT opened here, and where it lives instead.** The depth a plan buys
(`geo.py::_por_plan`), the assistant (`/v1/agent/*`, metered and gated), the NOTAMs, the
weather and the terrain — the three that cost money per call and therefore need somebody
to charge. The rung in this product has always been one of DEPTH and never of access to
the safety function, and this router is the widest that rung has ever been: the regime,
the zones and the paperwork with no account at all.

## There is no new refusal, and that is deliberate

The caller is a program. Every bad input on these two routes is refused by
FastAPI's own validation (`min_length`, `ge`/`le`), which answers 422 naming the
field — strictly more useful to an agent than a Spanish sentence, and it means
these routes add nothing to `refusals.py` and nothing to the message catalogue.
The one thing that is NOT a refusal is a point outside Spain: that is an ANSWER
(`covered: false`), the shape `community.classification` already chose, because
«we do not cover this» is information and not a rejected request.
"""

from __future__ import annotations

import asyncio
import re
import time
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any

import httpx2
import structlog
from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.agent.retrieval import RetrievedChunk, retrieve
from aerset_api.auth import set_tenant_context
from aerset_api.community.classification import (
    OPEN_CATEGORY_CEILING_M,
    TIMEOUT_S,
    _nearest_aerodrome,
    _protected,
    _zones,
)
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.reservations import PlatformPaused, check_platform_budget
from aerset_api.routes.geo import ENAIRE_ATTRIBUTION, ENAIRE_VIEWER, _zone_applies
from aerset_domain.enums import Environment
from aerset_domain.location_areas import ProtectedOverlap, ZoneOverlap, derive_conditions
from aerset_domain.permits.engine import (
    ApplicableRequirement,
    Rule,
    ShootContext,
    evaluate,
)
from aerset_domain.permits.open_category import (
    open_category_profile,
    operation_subcategories,
)
from aerset_domain.persistence.models import PermitRule
from aerset_domain.rate_limits import (
    REGULATION_SEARCH_PER_HOUR,
    REGULATION_SEARCH_PER_MINUTE,
    # The zone lookup of `requirements` is a call to servAIS, so it spends the
    # MAP's budget and not a third one over the same service. Argued in that
    # endpoint's docstring.
    ZONES_ENAIRE_PER_HOUR,
    ZONES_ENAIRE_PER_MINUTE,
)
from aerset_domain.spots import COVERED_COUNTRY, maybe_in_coverage

router = APIRouter(prefix="/public/regulation", tags=["public"])
log = structlog.get_logger()


# ---------------------------------------------------------------------------
# 1 · The sentence that travels on every answer (issue #223)
# ---------------------------------------------------------------------------

#: Carried by BOTH response models, on a required field with no default, because
#: an optional disclaimer is one somebody eventually forgets to set.
#:
#: **It is a field and not a header**, and that is the whole reason it exists in
#: this shape: an MCP tool result is JSON that a language model reads, and a model
#: reads the body. A header would be stripped by every client between here and the
#: model that is about to write a sentence to a pilot.
#:
#: The wording is the destination form #223 settled on: name what our sources say
#: and with what date, hand the decision to the authority, and never predicate
#: anything of the operation. `test_public_regulation.py` crosses it against
#: `evals.bench.PERMISSION_SHAPES`, and so does every other string these two
#: routes can emit.
DISCLAIMER = (
    "Orientación con fuentes, no autorización. Aerset no concede permisos ni los "
    "tramita: lo que figura aquí es lo que consta en nuestras fuentes citadas, con la "
    "fecha de cada una. La última palabra la tienen AESA y el visor oficial de "
    "ENAIRE, y cada decisión operativa se consulta con la autoridad antes del vuelo."
)

#: What `requirements` could not look at, said in the answer itself.
#:
#: **Named one by one rather than as «parcial»**, because an agent that is told
#: «this is incomplete» can only pass the words on, while an agent that is told
#: WHICH sources were not consulted can go and ask for them. The three entries are
#: exactly the difference between this path and `GET /v1/geo/airspace`, which needs
#: a principal because two of the three cost money per call.
NOT_COVERED = (
    "NOTAM: no se consultan aquí. Un NOTAM acota una ventana temporal y esta "
    "respuesta no describe un vuelo con horas; el visor de ENAIRE los publica.",
    "Elevación del terreno: no se consulta, así que el suelo de una zona expresado "
    "en AMSL queda sin decidir y la zona CUENTA (se falla del lado restrictivo).",
    "Obstáculos, meteorología y frecuencias: fuera de esta respuesta. Viven en "
    "`/v1/geo/airspace` y `/v1/geo/weather`, que sí llevan sesión porque cada "
    "llamada cuesta dinero a un proveedor.",
)


# ---------------------------------------------------------------------------
# 2 · The cache in front of the embedding provider
# ---------------------------------------------------------------------------

#: How long an answer is served as fresh. The same ten minutes
#: `apps/web/src/pages/api/zonas.ts` and `zone_cache.py` use, and taken rather than
#: reinvented for the same reason: the corpus moves when somebody re-ingests it,
#: which is a deliberate act a few times a year, not a minute-by-minute drift.
TTL_SECONDS = 600

#: How long an expired answer is KEPT so there is a last-known one to fall back on
#: when the bucket has degraded the route. Never served as fresh. `zone_cache.py`'s
#: `STALE_SECONDS`, with its argument unchanged: the stale entry is worth most at
#: exactly the moment the fresh path is closed.
STALE_SECONDS = 3600

#: Ceiling on entries. The key space here is attacker-controlled in a way the zone
#: map's is not —a question is a string, and varying it is free, while varying a
#: viewport at least has to name a place on earth— so this cache must be bounded on
#: both axes and not only on size.
MAX_ENTRIES = 512

#: Ceiling on cached CHARACTERS of passage text, the analogue of `zone_cache`'s
#: vertex budget and for the same reason: entries differ by an order of magnitude.
#: Ten passages of a regulation are ~20.000 characters and one short answer is a
#: few hundred, so counting entries alone would let 512 of the big ones become
#: ~10 MB. Four million characters is ~8 MiB of Python `str`, i.e. a little over 1%
#: of the pod's 640Mi limit (`infra/kustomize/base/api/deployment.yaml`).
CHAR_BUDGET = 4_000_000

#: Longest question accepted. Not a guess about people: the embedding is billed per
#: token, and `costs.MEASURED_QUERY_EMBEDDING_TOKENS` measured a real query at 18.
#: 500 characters is ~125 tokens, i.e. seven times the longest question anybody has
#: asked this product, and it is the only thing standing between the two caps and a
#: caller who sends a novel per call.
MAX_QUERY_CHARS = 500

_WHITESPACE = re.compile(r"\s+")
_EMPHASIS = re.compile(r"[*_`]+")

#: Punctuation that never distinguishes one question from another, folded out of the
#: KEY. It is a FOURTH folding on top of `evals.bench.fold`'s three, and it was
#: measured rather than guessed: `test_public_regulation_corpus.py` caught
#: «¿cómo se registra un operador…?» and «COMO SE REGISTRA UN OPERADOR…» arriving as
#: two entries and paying for two embeddings — because NFD strips the accent off `ó`
#: and leaves the `¿` exactly where it was.
#:
#: That matters more here than in the bench. There the text is a model's answer and
#: punctuation is part of what is being read; here the text is a cache key in front of
#: a billed call, and an agent writes the same question with and without its question
#: marks all day. The inverted opening marks are in the list because Spanish has them
#: and a caller writing in English will not.
#:
#: **It folds only the KEY.** What reaches the provider is still the string that
#: arrived, punctuation included — `normalise`'s docstring argues why.
_PUNCTUATION = re.compile(r"[¿?¡!.,;:()\[\]«»\"'…]+")


def normalise(query: str) -> str:
    """The cache key for a question: lowercased, unaccented, unemphasised, single-spaced.

    The same three foldings as `evals.bench.fold` plus a FOURTH — punctuation, see
    `_PUNCTUATION` — and the same reasons for the first three: a caller writes
    «¿Necesito permiso de NOCHE?» and another writes «necesito permiso de noche», and
    they are one question. It is NOT imported from there: that module is the evaluation
    bench and importing it into a served route would tie the product's cache to a test
    harness, which is a dependency in the wrong direction — and this function now folds
    one thing more than it does, which is the second reason.

    **What is normalised is the KEY, never what gets embedded.** On a miss the text
    that goes to the provider is the one that arrived, accents and question marks
    included, because that is the string whose vector the passages were ranked
    against and folding it would quietly change the answer. The consequence is
    worth saying out loud: two differently-written forms of one question share an
    entry, so the second caller is served the answer computed for the first
    caller's exact wording. That is correct for a semantic search — they are the
    same question — and it is the same trade the zone map makes when it serves a
    snapped superset.
    """
    unemphasised = _EMPHASIS.sub("", query)
    decomposed = unicodedata.normalize("NFD", unemphasised.lower())
    unaccented = "".join(c for c in decomposed if not unicodedata.combining(c))
    # A space rather than nothing, so «plazo,antelacion» does not become one word that
    # matches no other spelling of the same pair.
    unpunctuated = _PUNCTUATION.sub(" ", unaccented)
    return _WHITESPACE.sub(" ", unpunctuated).strip()


@dataclass(frozen=True)
class _Entry:
    passages: tuple[RetrievedChunk, ...]
    chars: int
    stored_at: float

    def age_s(self, now: float) -> float:
        return now - self.stored_at

    def is_fresh(self, now: float) -> bool:
        return self.age_s(now) < TTL_SECONDS


class QueryCache:
    """Bounded LRU with a TTL and a stale window, per PROCESS.

    Per process and it is said rather than discovered, like `zone_cache.ZONES` and
    `geomagnetic.py`: with N replicas the ceiling is N provider calls per TTL per
    question, and a deploy empties it. What bounds the total regardless of how many
    replicas miss at once is the rate limit, which is counted in PostgreSQL and is
    therefore shared. A cache that survives a restart is a decision and a
    migration; this is neither.

    Not thread-safe and not asked to be: nothing here awaits, so a lookup and a
    store cannot interleave. Two requests missing the same question at once cost
    one extra embedding — 0,0000020 € — where a lock would make every reader of a
    popular question wait on one slow call to Gemini.
    """

    def __init__(self) -> None:
        self._entries: OrderedDict[tuple[str, int], _Entry] = OrderedDict()
        self._chars = 0
        #: For the log line, not for `/analitica`. What has a row in the database is
        #: the rate limit, and it counts the MISSES, which is what reaches Gemini.
        self.hits = 0
        self.misses = 0

    def look_up(self, key: tuple[str, int], *, now: float | None = None) -> _Entry | None:
        """The entry for this question, fresh or stale, or `None` if there is none.

        **Freshness is the CALLER's question**, asked through `_Entry.is_fresh`, for
        `zone_cache.look_up`'s reason: returning only fresh entries would throw the
        stale one away at exactly the moment it is worth most. A stale entry counts
        as a MISS, because it is one that is about to cost a call.
        """
        moment = time.monotonic() if now is None else now
        entry = self._entries.get(key)
        if entry is None:
            self.misses += 1
            return None
        if entry.age_s(moment) >= STALE_SECONDS:
            self._forget(key)
            self.misses += 1
            return None
        self._entries.move_to_end(key)
        if entry.is_fresh(moment):
            self.hits += 1
        else:
            self.misses += 1
        return entry

    def store(
        self,
        key: tuple[str, int],
        passages: tuple[RetrievedChunk, ...],
        *,
        now: float | None = None,
    ) -> None:
        """Keep this answer, evicting the least recently used until both ceilings hold."""
        chars = sum(len(p.content) for p in passages)
        if chars > CHAR_BUDGET:
            # Unreachable with today's numbers —ten passages are ~20.000
            # characters against a budget of four million— and here so that
            # raising `limit` cannot quietly turn the cache into one entry.
            return
        moment = time.monotonic() if now is None else now
        self._forget(key)
        self._entries[key] = _Entry(passages=passages, chars=chars, stored_at=moment)
        self._chars += chars
        while self._entries and (self._chars > CHAR_BUDGET or len(self._entries) > MAX_ENTRIES):
            oldest, _ = next(iter(self._entries.items()))
            if oldest == key:
                break
            self._forget(oldest)

    def clear(self) -> None:
        """Forget everything. For tests, and named for what it does — a module
        global that survives between tests is a shared fixture whether or not
        anybody admits it is one."""
        self._entries.clear()
        self._chars = 0
        self.hits = 0
        self.misses = 0

    @property
    def chars(self) -> int:
        return self._chars

    def __len__(self) -> int:
        return len(self._entries)

    def _forget(self, key: tuple[str, int]) -> None:
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._chars -= entry.chars


#: The process's cache. One instance; `clear()` is what a test calls between cases.
_QUERIES = QueryCache()


# ---------------------------------------------------------------------------
# 3 · `GET /public/regulation/search`
# ---------------------------------------------------------------------------


class Passage(BaseModel):
    """One retrieved fragment, with everything a citation needs.

    `vintage` and `url` are not decoration: a regulatory passage without its date
    and its source is worth nothing in this product, and an agent that receives
    them can tell a pilot where to go and read it. It is the same rule the
    assistant's prompt carries — every normative claim travels with its source and
    its date.
    """

    title: str
    source: str
    url: str | None = None
    doc_type: str | None = None
    vintage: str | None = None
    text: str
    #: The REAL cosine distance, never the one adjusted for how authoritative the
    #: source is. `retrieval.retrieve` argues it: quietly reporting a number that
    #: came out of a ranking tweak would make every citation a small lie. And with
    #: the mixed corpus it may be the distance to the English variant of the
    #: question, which is a real distance and is still not comparable between two
    #: different questions. **The same for the passage the glossary brings
    #: (`glossary.py`, #489): its distance is the one measured against the
    #: glossary's own sentence, and it comes last, not ranked by it.**
    distance: float


class RegulationSearch(BaseModel):
    query: str
    passages: list[Passage] = Field(default_factory=list)
    #: `False` when the search did not run — the cap is spent and there is no last
    #: known answer, or the corpus is empty. It is NEVER to be read as «our sources
    #: say nothing about this»: an empty list with `available: true` is that
    #: answer, and conflating the two is the lie this endpoint must not tell.
    available: bool = True
    #: How many documents the corpus holds today, so a caller can tell an empty
    #: answer from an empty corpus without asking twice.
    corpus_documents: int = 0
    disclaimer: str = DISCLAIMER
    #: When this answer was computed, ours and not the sources'. Each passage
    #: carries its own `vintage`, which is the date that matters about the text.
    checked_at: datetime


async def _corpus_documents(session: AsyncSession) -> int:
    """How many documents the corpus holds. `0` is a deployment state, not an answer.

    It travels on every response so that a caller can tell «our sources say nothing
    about this» from «there are no sources loaded» without asking twice. That
    distinction is not hypothetical: `retrieval.corpus_is_loaded` exists because an
    empty corpus made the assistant invent an insurance obligation attributed to a
    real regulation, and an agent reading an empty `passages` list would have
    exactly as little to go on.
    """
    try:
        return int(
            (
                await session.execute(text("SELECT count(*) FROM corpus_documents"))
            ).scalar_one_or_none()
            or 0
        )
    except Exception:
        log.warning("public_regulation_corpus_count_failed")
        return 0


def _passage(chunk: RetrievedChunk) -> Passage:
    return Passage(
        title=chunk.title,
        source=chunk.source,
        url=chunk.url,
        doc_type=chunk.doc_type,
        vintage=chunk.vintage,
        text=chunk.content,
        distance=chunk.distance,
    )


@router.get("/search", response_model=RegulationSearch)
async def search_regulation(
    response: Response,
    session: DbSession,
    q: str = Query(
        min_length=2,
        max_length=MAX_QUERY_CHARS,
        description="The question, in Spanish or English. What is embedded is this text.",
    ),
    limit: int = Query(default=6, ge=1, le=10),
) -> RegulationSearch:
    """Passages of the sourced corpus that answer a question. Retrieval only.

    ## No language model is called on this path, and that is a boundary

    What comes back is what our documents say, cut into the fragments the corpus
    was ingested as, each with its source and its date. Nothing is summarised,
    rewritten or concluded, so there is no sentence on this path that Aerset
    wrote about the caller's case — which is what makes it safe to hand to an
    anonymous agent, and it is why `apps/mcp` has no generation tool at all.

    The embedding IS a provider call and it IS billed, which is what the cache and
    the two caps are for. See the module header for the order of the three steps.

    ## Past the cap it DEGRADES, never 429

    A global cut here is the off switch of the thing this server exists to be: an
    agent that gets a 429 tells the pilot nothing, and the same argument
    `NO_LIMIT_WITH_REASON` has carried since #88 applies to the tool exactly as it
    applied to the map. So the answer is the last known one for that question when
    there is one, and `available: false` when there is not, with `Retry-After` on
    the 200 because what it says is true: this is a wait, not a fault.
    """
    served = normalise(q)
    key = (served, limit)
    now = time.monotonic()
    documents = await _corpus_documents(session)

    held = _QUERIES.look_up(key, now=now)
    if held is not None and held.is_fresh(now):
        # DEBUG because this is the ordinary case and a public tool's volume would
        # drown the log, the reason `observability.py` puts the cluster probes
        # there. What is written at INFO is the miss — `public_regulation_embedding`
        # in `retrieve()` — which is the line that says how often the provider is
        # really being asked.
        log.debug(
            "public_regulation_cache_hit",
            chars=len(served),
            limit=limit,
            age_s=round(held.age_s(now)),
            passages=len(held.passages),
        )
        return RegulationSearch(
            query=q,
            passages=[_passage(c) for c in held.passages],
            corpus_documents=documents,
            checked_at=datetime.now(UTC),
        )

    for cap in (REGULATION_SEARCH_PER_MINUTE, REGULATION_SEARCH_PER_HOUR):
        mark = await hit_limit(session, cap)
        if not mark.exceeded:
            continue
        note_excess(mark)
        response.headers["Retry-After"] = str(mark.reset_seconds)
        if held is not None:
            log.warning("public_regulation_served_stale", limit=cap.prefix)
            return RegulationSearch(
                query=q,
                passages=[_passage(c) for c in held.passages],
                corpus_documents=documents,
                checked_at=datetime.now(UTC),
            )
        return RegulationSearch(
            query=q, available=False, corpus_documents=documents, checked_at=datetime.now(UTC)
        )

    # The platform's switch and daily budget (issue #543). This search is paid by the
    # PLATFORM (nobody to charge, see below) and its spend is not a `usage_events` row, so it
    # does not feed the day's figure; what it takes from the budget is the SWITCH: closing the
    # tap closes this door too. It degrades like the rate cap above: the last known answer if
    # there is one, «not available» otherwise, never a 503 on a public page.
    try:
        await check_platform_budget(session)
    except PlatformPaused:
        if held is not None:
            return RegulationSearch(
                query=q,
                passages=[_passage(c) for c in held.passages],
                corpus_documents=documents,
                checked_at=datetime.now(UTC),
            )
        return RegulationSearch(
            query=q, available=False, corpus_documents=documents, checked_at=datetime.now(UTC)
        )

    settings = get_settings()
    try:
        chunks = await retrieve(
            session,
            q,
            # **Nobody to charge, said in writing.** `retrieve` has no default for
            # this parameter precisely so that this line has to exist; what it
            # writes instead of a `usage_events` row is the
            # `public_regulation_embedding` line. ADR-056 and the module header.
            tenant_id=None,
            # And therefore nobody to write a row either: the two go together,
            # and `retrieve()` refuses the pair that disagrees rather than
            # skipping a paid call in silence.
            on_usage=None,
            backend=settings.embeddings_backend,
            embeddings_url=settings.embeddings_url,
            api_key=settings.gemini_api_key,
            limit=limit,
        )
    except Exception:
        # Towards «I do not know» and never towards «our sources say nothing»,
        # which is the distinction `available` exists to carry. The last known
        # answer beats both when there is one.
        log.warning("public_regulation_search_failed", limit=limit)
        if held is not None:
            return RegulationSearch(
                query=q,
                passages=[_passage(c) for c in held.passages],
                corpus_documents=documents,
                checked_at=datetime.now(UTC),
            )
        return RegulationSearch(
            query=q, available=False, corpus_documents=documents, checked_at=datetime.now(UTC)
        )

    _QUERIES.store(key, tuple(chunks), now=now)
    return RegulationSearch(
        query=q,
        passages=[_passage(c) for c in chunks],
        corpus_documents=documents,
        checked_at=datetime.now(UTC),
    )


# ---------------------------------------------------------------------------
# 4 · `GET /public/regulation/requirements`
# ---------------------------------------------------------------------------


class Requirement(BaseModel):
    """One thing the catalogue says is demanded, and who demands it.

    Every field but `deadline` comes from `permit_rules` unchanged, provenance
    included (#235): a requirement whose lead time was verified as ABSENT is the
    only thing in this product that can say what the regulation does NOT demand,
    quoting its own note.
    """

    code: str
    title: str
    #: Who demands it. It is the field that makes the answer actionable and the one
    #: that keeps the sentence out of our mouth.
    authority: str
    lead_time_days: int | None = None
    #: Counted backwards from the requested date, `None` for a checklist-only rule.
    deadline: date | None = None
    #: Whether that deadline is still AHEAD of today (UTC), and `None` when there
    #: is no deadline to reach. It is the engine deciding, in the answer, the
    #: thing a reader used to have to compute from `deadline`: «¿puedo volar HOY
    #: en el Casino?» with a five-day notice is a `false` here, and a model that
    #: recites «5 días naturales» over a `false` is reciting instead of answering
    #: — the owner's critique of 2026-09-17, verbatim.
    reachable: bool | None = None
    #: The earliest flight date this requirement could still be filed for, if it
    #: were filed today: today plus the lead time. `None` without a lead time.
    #: Travels always, not only when unreachable, so the answer to «¿y cuándo
    #: podría?» is a field and not an arithmetic somebody does in prose.
    earliest_date: date | None = None
    #: An impediment and not a procedure: there is nothing to file, and the
    #: operation as planned does not meet what this rule demands. Kept apart from
    #: the paperwork so it cannot be read as one more form.
    blocking: bool = False
    checklist_label: str
    source_url: str | None = None
    reviewed_at: date | None = None
    lead_time_verified: bool = False
    lead_time_note: str | None = None


class ZoneSeen(BaseModel):
    """One published zone over the point, in `AirspaceZone`'s own field shape.

    **The vertical limits are a NUMBER and a REFERENCE, apart**, which is
    `routes/geo.py`'s answer to the same question and is not a style choice. servAIS
    returns the value, its unit and its reference as three separate fields, and
    `_limit_of` exists because every screen recomposing them its own way is how a
    NOTAM's feet were once read as metres. This route cannot call `_limit_of`: it
    reuses `classification._zones`, which keeps the parsed value and its reference and
    has already thrown the raw `uom` away.

    So the two numbers travel as numbers with their reference beside them, exactly as
    `GET /v1/geo/airspace` serves them. **Found by driving the tool end to end**: the
    first version typed these `str | None` and every real call to Santander was a 500
    — ENAIRE answers `0.0` and `900.0`, floats, and the fixtures did not — which is
    the reason that end-to-end run is in ADR-056 and not just a suite of shapes we
    invented.
    """

    name: str | None = None
    identifier: str | None = None
    kind: str | None = None
    reasons: str | None = None
    message: str | None = None
    lower: float | None = None
    lower_reference: str | None = None
    upper: float | None = None
    upper_reference: str | None = None
    #: `None` means undecidable and must be read as «check», never as «clear». It
    #: is `None` for every AMSL floor on this path, because the terrain figure is
    #: one of the three things `NOT_COVERED` says are not consulted.
    applies_at_height: bool | None = None
    updated_at: str | None = None


class ProtectedSeen(BaseModel):
    name: str | None = None
    designation: str | None = None
    #: Who authorises overflight. RD 1180/2018 art. 19.2 does not forbid flying
    #: over a protected space, it requires that space's manager's authorisation, so
    #: WHO TO ASK is the useful output.
    authority: str | None = None
    dataset_vintage: str | None = None


class Regime(BaseModel):
    """Which open-category subcategory this aircraft falls under, and what it demands.

    Straight out of `permits.open_category`, which is pure and knows exactly one
    thing: the subcategory this weight and this class marking fall into. What it
    does not know — the airspace, the protected areas, the night, the operator's
    paperwork — is what the rest of this answer is about, and `NOT_COVERED` says
    what even the rest does not reach.
    """

    summary: str
    subcategories: list[str] = Field(default_factory=list)
    near_people: str
    open_country: str
    demands: list[str] = Field(default_factory=list)


class FlightRequirements(BaseModel):
    lat: float
    lon: float
    for_date: date
    #: `False` when the point is outside the country our sources speak for. It is
    #: an answer and not a refusal: the requirement list comes back empty and this
    #: field is what says why.
    covered: bool = True
    covered_country: str = COVERED_COUNTRY
    requirements: list[Requirement] = Field(default_factory=list)
    regime: Regime | None = None
    #: The open-category subcategories THIS operation may fall under — `A1`,
    #: `A2`, `A3` — or `SPECIFIC` when the open category does not reach it, as
    #: `operation_subcategories` derives them from the aircraft AND the
    #: environment (a C2 in town can only be A2; an A3-only aircraft in town is a
    #: specific-category operation). `None` when the aircraft is unknown, and
    #: then every subcategory-conditioned rule in `requirements` fired on the
    #: closed side — which is what the reader has to be told rather than left to
    #: read as «demanded». It is the same value the engine evaluated, published.
    operation_subcategories: list[str] | None = None
    zones: list[ZoneSeen] = Field(default_factory=list)
    #: `False` when ENAIRE could not be asked. NEVER to be read as «no zone applies
    #: here»: an empty list with `True` is that answer.
    zones_available: bool = True
    protected_areas: list[ProtectedSeen] = Field(default_factory=list)
    protected_available: bool = True
    nearest_aerodrome_km: float | None = None
    #: The height every zone on this path is judged against, said in the answer
    #: because the verdict rests on it: 120 m AGL, the open-category ceiling of
    #: Regulation (EU) 2019/947, unless the caller gave `height_m` (2026-09-18).
    #: A point has no planned flight, so something has to stand in, and hiding
    #: which figure it was would make the answer unauditable.
    judged_at_height_m: int = OPEN_CATEGORY_CEILING_M
    not_covered: list[str] = Field(default_factory=lambda: list(NOT_COVERED))
    attribution: str = ENAIRE_ATTRIBUTION
    viewer_url: str = ENAIRE_VIEWER
    disclaimer: str = DISCLAIMER
    checked_at: datetime


async def public_rules(session: AsyncSession) -> list[Rule]:
    """The GLOBAL rule catalogue, and only that.

    **The tenant context is cleared EXPLICITLY, and this is the load-bearing line
    of this function.** `permit_rules`' read policy is
    `USING (tenant_id IS NULL OR tenant_id = app_current_tenant())`, and
    connections are pooled: on a connection whose last user was a studio,
    `app.tenant_id` is still set, so NOT clearing it would serve that studio's
    private house rules to an anonymous MCP caller. `set_tenant_context(session,
    "")` is the same explicitness `community.context.set_user_context(None)` exists
    for, and `app_current_tenant()` is `nullif(current_setting(...), '')`, so the
    empty string really is NULL and really does leave only the global rows.

    No `TenantRuleOverride` is consulted, for the same reason in reverse: a
    disabled code is one studio's decision about its own operation, and applying it
    to everybody would be that studio editing the public answer.
    """
    await set_tenant_context(session, "")
    rows = (
        (
            await session.execute(
                select(PermitRule)
                .where(PermitRule.active.is_(True), PermitRule.tenant_id.is_(None))
                .order_by(PermitRule.sort, PermitRule.created_at)
            )
        )
        .scalars()
        .all()
    )
    return [
        Rule(
            code=r.code,
            title=r.title,
            authority=r.authority,
            lead_time_days=r.lead_time_days,
            conditions=r.conditions,
            checklist_label=r.checklist_label,
            blocking=r.blocking,
            source_url=r.source_url,
            reviewed_at=r.reviewed_at,
            lead_time_verified=r.lead_time_verified,
            lead_time_note=r.lead_time_note,
        )
        for r in rows
    ]


#: The highest height this route judges at. 500 m is above anything the open
#: category allows and inside what a specific-category authorisation can grant;
#: what it bounds is a typo, not an operation.
MAX_JUDGED_HEIGHT_M = 500


def _judged_at(
    zones: list[dict[str, Any]] | None, height_m: int | None
) -> list[dict[str, Any]] | None:
    """The zones with `applies_at_height` re-judged at `height_m`, when one is given.

    Pure and separate from the route so a test can assert it without ENAIRE. The
    terrain is `None` here as it is for `_zones` — this route does not consult it
    — so an AMSL floor stays undecidable, and undecidable applies.
    """
    if zones is None or height_m is None:
        return zones
    return [
        {
            **z,
            "applies_at_height": _zone_applies(
                z.get("lower"), z.get("lower_reference"), height_m, None
            ),
        }
        for z in zones
    ]


def _zones_that_apply(zones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What `derive_conditions` reads: every zone that is not ruled OUT at the
    judged height. `None` (undecidable) counts, `False` does not."""
    return [z for z in zones if z.get("applies_at_height") is not False]


def _zone_overlaps(zones: list[dict[str, Any]]) -> list[ZoneOverlap]:
    """The parsed zones as what `derive_conditions` reads.

    **`derive_conditions` is reused and the CTR/aerodrome word lists are not
    copied.** `location_areas.CTR_MARKERS` and `AERODROME_MARKERS` are the product's
    one answer to «does this zone mean controlled airspace» and «does it mean an
    aerodrome is underneath», they are already crossed by a test against the studio's
    own screen, and a second copy here would be a second product decision about the
    same words — which is how the public answer and the studio's answer start
    disagreeing about the same point.

    `coverage` is 1.0 because this is a POINT that ENAIRE reported as intersecting:
    there is no area whose surface could be partly inside. `upper_m` and
    `upper_reference` stay `None` — the ceiling arithmetic is `worst_case`'s and is
    not asked for here.
    """
    return [
        ZoneOverlap(
            name=z.get("name"),
            identifier=z.get("identifier"),
            kind=z.get("kind"),
            reasons=z.get("reasons"),
            message=z.get("message"),
            authority=None,
            lower_limit=None,
            upper_limit=None,
            upper_m=None,
            upper_reference=None,
            updated_at=None,
            coverage=1.0,
        )
        for z in zones
    ]


def _requirement(applicable: ApplicableRequirement, today: date) -> Requirement:
    rule = applicable.rule
    return Requirement(
        code=rule.code,
        title=rule.title,
        authority=rule.authority,
        lead_time_days=rule.lead_time_days,
        deadline=applicable.deadline,
        # `>=`: a deadline that falls on today is still reachable today. The
        # date is UTC on both sides, which is the only clock this route reads.
        reachable=(applicable.deadline >= today) if applicable.deadline is not None else None,
        earliest_date=(
            today + timedelta(days=rule.lead_time_days) if rule.lead_time_days is not None else None
        ),
        blocking=rule.blocking,
        checklist_label=rule.checklist_label,
        source_url=rule.source_url,
        reviewed_at=rule.reviewed_at,
        lead_time_verified=rule.lead_time_verified,
        lead_time_note=rule.lead_time_note,
    )


@router.get("/requirements", response_model=FlightRequirements)
async def flight_requirements(
    session: DbSession,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    #: `Annotated` and not a `Query(...)` default, and it is not a style choice:
    #: with a `date` annotation ruff's B008 flags the call in the default, which it
    #: does not do for `int` or `str`. The modern FastAPI form puts the metadata in
    #: the annotation and leaves a plain `None` as the default, which is what the
    #: linter is asking for and what `routes/documents.py` already does.
    for_date: Annotated[
        date | None,
        Query(
            alias="date",
            description="The planned date, for the lead-time deadlines. Defaults to today.",
        ),
    ] = None,
    drone_weight_g: int | None = Query(default=None, ge=0, le=1_000_000),
    class_marking: str | None = Query(
        default=None,
        max_length=8,
        description="The EASA class marking of the UNIT (C0…C6), or LEGACY when it has none.",
    ),
    night: bool = False,
    environment: Environment = Environment.RURAL,
    height_m: int | None = Query(
        default=None,
        ge=0,
        le=MAX_JUDGED_HEIGHT_M,
        description=(
            "The planned height above ground, metres. Zones are judged at it — a CTR "
            "whose floor is 60 m AGL does not tick `in_ctr` for a 30 m flight. Absent, "
            "every zone is judged at the open-category ceiling (120 m), the restrictive "
            "default this route has always answered with."
        ),
    ),
) -> FlightRequirements:
    """What the catalogue says is demanded for a flight at this point, as ADVICE.

    ## It is the ENGINE, and the engine is the same one the studio runs

    `permits.engine.evaluate` over the global catalogue, with a context built from
    what can be looked up for a point with no session: the published UAS zones
    (ENAIRE), the protected areas (MITECO, our own PostGIS), and the nearest
    aerodrome (our own table). `derive_conditions` turns those into the three
    booleans the engine takes, using the studio's own word lists rather than a
    second copy of them.

    **What it does not say, and cannot.** Nothing here predicates anything of the
    operation: each line names a requirement, who demands it and how many days
    ahead the catalogue says it is filed, and every line carries the source and the
    review date the catalogue holds. A requirement missing from this list is a
    requirement our catalogue does not carry, which is not the same fact as a
    requirement the regulation does not impose — `not_covered` says which sources
    were not consulted at all.

    ## It fails CLOSED, in every direction

    Unknown weight keeps a weight-conditioned rule applicable (`rule_applies`'s own
    rule). An AMSL zone floor with no terrain figure is undecidable, so the zone
    counts. ENAIRE unreachable comes back as `zones_available: false` and never as
    an empty list of zones. Telling somebody less paperwork is demanded than really
    is, is the failure mode with the real downside, and it is the one this endpoint
    is arranged never to produce.

    ## Why the ENAIRE caps are the ones spent here

    The zone lookup on this path is a call to servAIS, the same third party the
    public map hammers, and what those two buckets bound is exactly «how much can
    we hammer ENAIRE». A third pair of caps over the same service would be two
    budgets for one relationship, which is how a limit stops meaning anything. Past
    the cap this path degrades the same way: no zones, `zones_available: false`, and
    the engine still runs over the protected areas and the regime.
    """
    when = for_date or datetime.now(UTC).date()

    if not maybe_in_coverage(lat, lon):
        # An ANSWER and not a refusal. The box is a cheap reject and it cannot tell
        # Spain from Portugal —only a geocoding call could, and that is a paid third
        # party this route deliberately does not reach— so `False` here means «not
        # even close», never «checked and outside».
        log.info("public_regulation_out_of_coverage")
        return FlightRequirements(
            lat=lat,
            lon=lon,
            for_date=when,
            covered=False,
            regime=_regime(drone_weight_g, class_marking),
            zones_available=True,
            protected_available=True,
            checked_at=datetime.now(UTC),
        )

    # ENAIRE first and on its own budget: the two caps below are the map's, because
    # the service on the other side is the map's. `_zones` is given no terrain
    # figure, so every AMSL floor comes back undecidable and the zone counts — the
    # second entry of `NOT_COVERED` is that sentence.
    zones: list[dict[str, Any]] | None = None
    spent = False
    for cap in (ZONES_ENAIRE_PER_MINUTE, ZONES_ENAIRE_PER_HOUR):
        mark = await hit_limit(session, cap)
        if mark.exceeded:
            note_excess(mark)
            log.warning("public_regulation_zones_degraded", limit=cap.prefix)
            spent = True
            break

    async def _from_our_database() -> tuple[list[dict[str, Any]] | None, tuple[dict | None, bool]]:
        """The two database lookups, ONE AFTER THE OTHER, and that is the whole point.

        **An `AsyncSession` cannot serve two queries at once.** Putting `_protected` and
        `_nearest_aerodrome` side by side in a `gather` raises «this session is
        provisioning a new connection; concurrent operations are not permitted», and
        because both of them catch their own exceptions the symptom is not a 500: it is
        a field that is silently `None` for ever.

        **Measured on 2026-09-13 against the local stack**, driving the tool end to end
        against Santander: `nearest_aerodrome_km` came back `None` while LEXJ sits 4,0 km
        away, and the log carried `spot_aerodromes_unavailable` with that exact SQLAlchemy
        message on every call. It was found by reading a field that should have had a
        number in it.

        So the ENAIRE fetch — which is httpx2 and touches no session — stays concurrent
        with this, and the two queries inside it are sequential. Two round trips to our
        own Postgres cost a millisecond each; the alternative costs a second session.
        """
        return (await _protected(session, lat, lon)), (await _nearest_aerodrome(session, lat, lon))

    async with httpx2.AsyncClient(timeout=TIMEOUT_S) as client:
        if spent:
            protected, aerodrome_result = await _from_our_database()
        else:
            zones, (protected, aerodrome_result) = await asyncio.gather(
                _zones(client, lat, lon, None), _from_our_database()
            )
    aerodrome, aerodrome_ok = aerodrome_result

    # The HEIGHT (2026-09-18, the owner: «sigue sin preguntar la altura… si es
    # menos de 60 m en algunas condiciones no se pide coordinación»). `_zones`
    # judges every zone at the open-category ceiling; with a height in hand each
    # zone is judged again at it, and only the zones that still apply reach
    # `derive_conditions` — so a CTR with a 60 m AGL floor stops demanding
    # coordination for a 30 m flight. Undecidable stays undecidable and counts
    # (an AMSL floor with no terrain figure), which is the restrictive side.
    # Without a height nothing changes: every zone ticks, as it always has.
    zones = _judged_at(zones, height_m)
    overlaps = _zone_overlaps(_zones_that_apply(zones or []))
    protected_overlaps = [
        ProtectedOverlap(
            source=None,
            name=p.get("name"),
            designation=p.get("designation"),
            designation_code=None,
            authority=p.get("authority"),
            region=None,
            coverage=1.0,
        )
        for p in (protected or [])
    ]
    derived = derive_conditions(overlaps, protected_overlaps)

    subcategories = operation_subcategories(drone_weight_g, class_marking, environment)
    context = ShootContext(
        environment=environment,
        in_ctr=derived.in_ctr,
        near_aerodrome=derived.near_aerodrome,
        in_protected_area=derived.in_protected_area,
        is_night=night,
        max_drone_weight_g=drone_weight_g,
        subcategory=subcategories,
        # A class marking is only LEGACY when somebody recorded that it is. An
        # absent marking is unknown and must not fire a hard stop — the engine's own
        # rule, restated here because this caller is a program and an empty string
        # is the shape an empty form field arrives in.
        unmarked_drone_over_250g=(
            (class_marking or "").strip().upper() == "LEGACY" and (drone_weight_g or 0) >= 250
        ),
    )
    applicable = evaluate(context, await public_rules(session), when)
    today = datetime.now(UTC).date()

    return FlightRequirements(
        lat=lat,
        lon=lon,
        for_date=when,
        requirements=[_requirement(a, today) for a in applicable],
        regime=_regime(drone_weight_g, class_marking),
        operation_subcategories=list(subcategories) if subcategories is not None else None,
        zones=[
            ZoneSeen(
                name=z.get("name"),
                identifier=z.get("identifier"),
                kind=z.get("kind"),
                reasons=z.get("reasons"),
                message=z.get("message"),
                lower=z.get("lower"),
                lower_reference=z.get("lower_reference"),
                upper=z.get("upper"),
                upper_reference=z.get("upper_reference"),
                applies_at_height=z.get("applies_at_height"),
                updated_at=None,
            )
            for z in (zones or [])
        ],
        zones_available=zones is not None,
        judged_at_height_m=height_m if height_m is not None else OPEN_CATEGORY_CEILING_M,
        protected_areas=[
            ProtectedSeen(
                name=p.get("name"),
                designation=p.get("designation"),
                authority=p.get("authority"),
                dataset_vintage=p.get("dataset_vintage"),
            )
            for p in (protected or [])
        ],
        protected_available=protected is not None,
        nearest_aerodrome_km=(
            round(float(aerodrome["distance_km"]), 1)
            if aerodrome_ok and aerodrome and aerodrome.get("distance_km") is not None
            else None
        ),
        checked_at=datetime.now(UTC),
    )


def _regime(weight_g: int | None, class_marking: str | None) -> Regime | None:
    """The open-category profile, renamed onto the wire.

    The domain type calls its two situational fields `city` and `field`, which read
    as a place and a crop respectively once they leave Spanish. On the wire they are
    `near_people` and `open_country`, which is what the regulation actually keys
    on — and the renaming happens here, once, instead of in whatever the caller
    writes.
    """
    profile = open_category_profile(weight_g, class_marking)
    if profile is None:
        return None
    return Regime(
        summary=profile.summary,
        subcategories=list(profile.subcategories),
        near_people=profile.city,
        open_country=profile.field,
        demands=list(profile.requirements),
    )
