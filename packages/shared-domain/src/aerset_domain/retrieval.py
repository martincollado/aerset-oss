# SPDX-License-Identifier: AGPL-3.0-or-later
"""Semantic retrieval over the regulatory corpus.

Embeds the query with the configured backend, then a cosine search against
corpus_chunks (HNSW index). Returns chunks with enough of their document to cite
precisely — source, title, url, vintage — because a regulatory answer that does
not say where it comes from is worthless in this product.

## Embedding the question COSTS MONEY, which is why it is recorded here (issue #145)

With `EMBEDDINGS_BACKEND=gemini` —which is what runs in stg and in pro— every
query to the assistant is a billed call to `gemini-embedding-2` before the
database is touched. For months it did not go through `record_usage`, so it was
real cost that appeared in no figure: not in the cost per tenant, not in the
panel's margin, not in the worst case a plan is dimensioned with.

Two decisions that have to be read together:

- **The MOMENT is decided HERE and not in the route.** The route sees one query;
  this file sees every call to the provider, and in the chat there is one per
  `search_regulation` the model asks for. Recording above would undercount
  again, which is exactly the bug being fixed. Since wave 89 the row itself is
  written by the API through `on_usage` —see the next section for why— but the
  instant it is written at is still this one, and that is the half that was
  missing.
- **It is recorded BEFORE the vector search and without looking at whether the
  answer comes out right.** The money is already spent when the embedding comes
  back. Hanging the record off the generator's success —as `AGENT_QUERY` does,
  and there it is right because that call has not been made yet— would leave
  precisely the failing queries uncounted.

What it does NOT cover: if the whole request blows up afterwards, `get_session`
does a `rollback` and this row goes with it. Left that way knowingly — writing
it would require a separate connection, with its own RLS context, for a row
worth nanoeuros. Written down so the next person does not discover it by
counting rows.

## It lives in the DOMAIN since wave 89 lane C, and that cost one decision

The assistant is being split in two: the API keeps the wire, `apps/agent` keeps
the engine. Both sides have to run the SAME retrieval and neither may import
from the other, so this file came down here from `aerset_api/agent/`. It is a
third reader, too, and it was already one before the split: the public route
`/v1/public/regulation/search` —what `apps/mcp` serves an outside agent— has
called it since wave 83 lane c.

**What did not fit through the door is `record_usage`, and that is the whole
decision of the move.** `packages/shared-domain` must not import from `apps/*`
(hard rule), and the row it writes is `usage_events`: `tenant_id NOT NULL` with
a foreign key against `organization`, priced from `costs.price_for` and frozen
onto the row. That is authority over MONEY, it belongs to the API —it is the
same authority the SSE contract keeps there with `TurnEvent`— and moving it down
here would have meant moving the ORM, the price table's use and the tenancy
vocabulary with it.

So the spend is INJECTED: `retrieve()` takes an `on_usage` sink and calls it at
exactly the moment it used to call `record_usage`, with exactly what that
function reads. The rejected alternative was a protocol in the domain that the
API implements; it is the same coupling with a class around it, and it would
have put a second name on a thing that already has one (`record_usage`). What a
callable buys over a protocol here is that there is nothing to keep in step: the
sink's signature IS the argument list of the call it replaces.

**The two parameters have NO DEFAULT, and an inconsistent pair RAISES.**
`tenant_id` had none already (#195, ADR-056) so that a new caller cannot forget
to answer «whose money is this». `on_usage` has none for the same reason on the
other axis: whose job it is to write it. A tenant with no sink would be a paid
call nobody records — the exact hole issue #145 closed — so it is refused BEFORE
the provider is called, not silently skipped. A `None` sink is legal only
alongside `tenant_id=None`, which is the public, anonymous path.

**And what could NOT move is the guarantee that had to survive the move**: the
spend is recorded right after the embedding comes back, BEFORE the vector search
and without looking at whether an answer is ever produced. That is the rule of
`agent_embedding` and it is why the sink is awaited here and not returned to the
caller to deal with: a value handed back can be dropped on the failure path, and
the failure path is precisely the one this rule exists for.

## The corpus has TWO LANGUAGES and one query alone reaches only one (#218)

Since #36 the corpus is mixed: Spanish and European sources in Spanish, and the
specific category's AMC/GM guidance in English because EASA publishes nothing
else. Measured against the local database on 2026-08-14 (26 documents, 3.142
chunks), a Spanish query does NOT reach the English half — neither reformulated
into keywords nor written out whole. See `crosslingual.py` for the mechanism;
here is the decision about which one was chosen.

**Both mechanics the issue asked for were measured, over the same bench of 16
queries and against the real corpus. The table, and then what decided it:**

| | EASA recall (6 cases) | controls intact (6) | tokens/call | latency |
|---|---|---|---|---|
| before | 2 of 6 | — | 12,44 | 364 ms |
| **A · dictionary** | **6 of 6** | **6 of 6, byte by byte** | 14,44 (+3,56 on firing) | **372 ms** |
| B · Lite rewrite | 6 of 6 | **0 of 6** | 12,44 + 147 of the Lite | 908 ms |

B's "0 of 6" is the half that decides: it rewrites ALL the queries, including
the ones that were already being answered well, so none of them stays as it was
— and in three of the six that changed which documents enter the window.

- **Cost.** A is 3,56 more embedding tokens, and ONLY when the dictionary fires:
  0,0000007 € per query in the worst case. B is one more call to the Lite
  —measured 134,2 of input and 12,5 of output over 12 real calls—, i.e.
  **0,0000658 € per query, 94 times more**, and it is paid on ALL of them,
  including the ones that did not need it.
- **Latency.** A fits in the SAME request to the provider: `embed([es, en])` is
  a single `batchEmbedContents`, so what is added is 8 ms. B is a whole round
  before the search can even start: **+544 ms measured**, over a tool the model
  calls 1,63 times per turn.
- **And what decided it was neither of those two things: B INVENTS SCOPE.**
  «¿necesito comunicar algo para volar de noche?» —an open category question,
  and this file already has it written down that night flight demands no prior
  filing at all— it rewrote as «Do I need to submit an operational declaration
  or request an operational authorisation for night operations **in the specific
  category**?». The regime was put there by the model. With that, the specific
  category document rose to position 3 and displaced the AESA guides that did
  answer. A query rewriter sits in the path of a paperwork verdict without being
  auditable, which is exactly the boundary this product does not cross (rule
  F6): the engine decides WHAT, the agent explains HOW, and a query rewritten by
  a model decides in the shadows WHAT gets read.

So A, and the issue's suspicion is confirmed with the number: it wins on cost,
on latency and on recall at once. Restoring B requires bringing a bench where it
loses.

**A's price, written down because it is real**: it only reaches the vocabulary
somebody put in the dictionary. A question about an English concept that is not
there still does not cross, silently and with no error at all — just as today.
What is bought in exchange is that it cannot go wrong in any other way.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.costs import TokenUsage
from aerset_domain.crosslingual import english_terms
from aerset_domain.embeddings import get_embedder
from aerset_domain.glossary import MAX_PASSAGES, glossary_terms

log = structlog.get_logger()


@dataclass(frozen=True)
class EmbeddingSpend:
    """What one call to the embeddings provider cost, in the terms the biller
    needs and no more.

    `model` is `None` on the backends nobody invoices (`dev`, `bge-m3`,
    `ollama`, `tei`) and then `usage` is `None` too: the call is counted, the
    price is not invented. Same shape `record_usage` already reads, so the
    adapter on the other side is one line and cannot reinterpret anything.
    """

    model: str | None
    usage: TokenUsage | None
    #: How many texts went in one request: 1 normally, 2 when the bilingual
    #: dictionary OR the glossary fired, 3 when both did. It is what makes the log
    #: line comparable with the row.
    variants: int


#: Who writes the spend down. The domain says WHEN; this says WHERE and AT WHAT
#: PRICE, and it lives in whoever has that authority. See the module header.
EmbeddingUsageSink = Callable[[AsyncSession, str, EmbeddingSpend], Awaitable[None]]


@dataclass(frozen=True)
class RetrievedChunk:
    content: str
    source: str
    title: str
    url: str | None
    doc_type: str | None
    vintage: str | None
    distance: float


async def corpus_is_loaded(session: AsyncSession) -> bool:
    """Is there anything at all to ground an answer in?

    Not the same question as "did this query match": a full corpus returning no
    chunks for an off-topic question is normal and the model should say so. An
    EMPTY corpus is a deployment state in which grounding is impossible, and the
    grounding rule stops being enforceable by asking nicely.

    Measured, not assumed. Asked with an empty corpus and a real engine verdict,
    gemini-3.5-flash-lite refused twice and invented twice: it produced an
    insurance obligation attributed to "Reglamento UE 2019/947" that no source
    supported, and weight bands for subcategory A2 that are simply wrong. Both
    arrived in confident prose with the legal disclaimer attached, which is the
    worst possible packaging for a fabrication — it reads as diligence.
    """
    return bool(
        (await session.execute(text("SELECT EXISTS (SELECT 1 FROM corpus_chunks)"))).scalar()
    )


#: How much cosine distance each source "costs". Less is a better place.
#:
#: Similarity alone rewarded the study notes: they are written in the tone
#: people ask in, so they resemble the question more than the text of a
#: regulation does. Measured — «¿cómo se registra un operador en España?»
#: returned three chunks of the operator manager course and none of Real Decreto
#: 517/2024, which is loaded and answers exactly that.
#:
#: There is NO ordering among official sources. Putting the BOE above an AESA
#: guide would be inventing a hierarchy nobody asked for, and the guide is
#: usually the one that really explains how the filing is done. The only rung is
#: official against unofficial, which is the distinction that affects what the
#: operator sees when they read the citation.
_PENALIZACION = {
    "BOE": 0.0,
    "UE": 0.0,
    "AESA": 0.0,
    "EASA": 0.0,
    "OACI": 0.0,
    "MITECO": 0.0,
    "APUNTES": 0.06,
}

#: What a source nobody has classified is charged.
#:
#: The same as the study notes, and on purpose: adding a source to the manifest
#: without coming through here is a source nobody has vouched for. If the
#: default were zero, forgetting would silently promote it to the BOE's level;
#: this way forgetting leaves it where it was and at most costs it one place in
#: the ordering.
_PENALIZACION_DESCONOCIDA = 0.06

#: How many chunks at most from one and the same document.
#:
#: Without this a long document takes the whole answer. Measured with «¿cómo se
#: registra un operador en España?»: six of the first twelve were the same
#: cross-border operations guide, and Real Decreto 517/2024 —which is the
#: regulation that governs exactly that— was left in position 8, pushed down by
#: neighbouring chunks of the same PDF.
#:
#: Four contiguous fragments of a document are not four sources: they say almost
#: the same thing, they burn the context window and they leave the model without
#: the rest of the picture. Two per document leaves room for another voice to
#: get in without losing the good passage and the one that continues it.
#:
#: LEFTOVER OF #222, with a reason: this name does not move. It is cited by name
#: by `CLAUDE.md` (three times, in two chapters that reason about its NUMBER),
#: `apps/worker/corpus/README.md`, `apps/worker/corpus/manifest.toml` (twice)
#: and `apps/worker/.../corpus/manifest.py`. It is a constant whose value is the
#: decision, so its name is the reference it gets discussed by: moving it means
#: moving prose in two trees this pass does not touch.
_MAX_POR_DOCUMENTO = 2

#: How many chunks are fetched before reordering, as a multiple of those asked for.
#:
#: The penalty does NOT go into the ORDER BY. Any expression there takes the
#: HNSW index out of play —only a bare `ORDER BY embedding <=> :q` uses it— and
#: turns the query into a full scan with a sort. With 2.225 chunks it would not
#: even show, and for that very reason the day it does show nobody will remember
#: why. So more is asked for through the index and the reordering happens in
#: memory over a few dozen rows.
_SOBREMUESTREO = 5

#: The constant of reciprocal rank fusion (RRF). 60 is the value from the
#: original paper and it is left as it is on purpose: with two lists of a few
#: dozen rows, a high `k` flattens the scores and the fusion behaves like an
#: interleaving that rewards agreement — the passage that comes out in both
#: lists rises, and the one that comes out in only one gets in without sweeping
#: away the other language.
#:
#: **It fuses by RANK and not by distance, and that is the half that took
#: measuring.** Fusing by keeping the lower distance of the two looks like the
#: natural thing and it is wrong: against a corpus that is almost all Spanish, a
#: Spanish query has a lower distance FLOOR than the same one in English, so the
#: minimum always goes to the Spanish. Measured over «declaracion operacional
#: escenario estandar STS presentacion»: by minimum distance the Part B document
#: stays OUT of the top 6 even though its own list has it in position 1, and by
#: rank it gets in at 3. A number that is not comparable between two queries
#: cannot be used to order them together.
_RRF_K = 60


def _source_weight(source: str) -> float:
    return _PENALIZACION.get(source, _PENALIZACION_DESCONOCIDA)


_SQL_VECINOS = text(
    """
    SELECT c.id, c.content, d.source, d.title, d.url, d.doc_type, d.vintage,
           c.embedding <=> CAST(:q AS vector) AS distance
    FROM corpus_chunks c
    JOIN corpus_documents d ON d.id = c.document_id
    WHERE c.embedding IS NOT NULL
    ORDER BY c.embedding <=> CAST(:q AS vector)
    LIMIT :fetch
    """
)


async def _vecinos(
    session: AsyncSession, query_vec, fetch: int
) -> list[tuple[str, RetrievedChunk]]:
    """The `fetch` chunks closest to ONE vector, already ordered by distance
    adjusted for the source. The id is returned alongside the chunk because the
    fusion needs to know when two lists are talking about the same passage."""
    rows = (await session.execute(_SQL_VECINOS, {"q": str(query_vec), "fetch": fetch})).all()
    pairs = [
        (
            str(r[0]),
            RetrievedChunk(
                content=r[1],
                source=r[2],
                title=r[3],
                url=r[4],
                doc_type=r[5],
                vintage=r[6],
                distance=float(r[7]),
            ),
        )
        for r in rows
    ]
    pairs.sort(key=lambda p: p[1].distance + _source_weight(p[1].source))
    return pairs


def _fundir(rankings: list[list[tuple[str, RetrievedChunk]]]) -> list[tuple[str, RetrievedChunk]]:
    """Reciprocal rank fusion of several already-ordered lists.

    Each chunk keeps its **lowest real distance** of those measured for it, not
    an average nor a score: it is what whoever cites it and whoever reads a log
    have to be able to interpret. That this number comes from the English
    variant when that is the one that found it is correct and is said in
    `retrieve`.
    """
    scores: dict[str, float] = {}
    mejor: dict[str, RetrievedChunk] = {}
    for ranked in rankings:
        for rank, (cid, chunk) in enumerate(ranked):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (_RRF_K + rank + 1)
            previous = mejor.get(cid)
            if previous is None or chunk.distance < previous.distance:
                mejor[cid] = chunk
    # Tiebreak by distance: two passages with the same score are two that came
    # out in the same position of different lists, and there the order has to be
    # decided by something in the data and not by the dictionary's insertion
    # order.
    return sorted(mejor.items(), key=lambda p: (-scores[p[0]], p[1].distance))


def _choose(
    pairs: list[tuple[str, RetrievedChunk]], limit: int
) -> list[tuple[str, RetrievedChunk]]:
    """`limit` chunks, with the cap of `_MAX_POR_DOCUMENTO` per document.

    A document cannot take the whole answer. It walks in order letting through
    up to `_MAX_POR_DOCUMENTO` of each one; if diversity falls short —a small
    corpus, or almost everything from one and the same document— it is topped up
    with what had been discarded, in its order. A fourth repetitive passage is
    worth more than returning three when four were asked for: the one who
    decides what is redundant is the model, not this filter.

    It keeps the ids because `_admit` needs to know when a guest passage is
    already in the answer.
    """
    vistos: dict[str, int] = {}
    elegidos: list[tuple[str, RetrievedChunk]] = []
    descartados: list[tuple[str, RetrievedChunk]] = []
    for pair in pairs:
        c = pair[1]
        if vistos.get(c.title, 0) >= _MAX_POR_DOCUMENTO:
            descartados.append(pair)
            continue
        vistos[c.title] = vistos.get(c.title, 0) + 1
        elegidos.append(pair)
        if len(elegidos) == limit:
            return elegidos
    return elegidos + descartados[: limit - len(elegidos)]


def _recortar(pairs: list[tuple[str, RetrievedChunk]], limit: int) -> list[RetrievedChunk]:
    """`_choose`, without the ids."""
    return [c for _, c in _choose(pairs, limit)]


def _admit(
    chosen: list[tuple[str, RetrievedChunk]],
    guests: list[tuple[str, RetrievedChunk]],
    limit: int,
) -> list[RetrievedChunk]:
    """`chosen` plus the passages the glossary brings, and not one place more.

    The window is `limit` chunks and it is deliberately tight (see
    `test_night_flight_retrieval.py`: the seventh sits three ten-thousandths behind
    the sixth), so a guest that comes in takes a place from somebody. **The place
    it takes is the most REDUNDANT one, not the last**: the lowest chunk of a
    document that is in the window more than once, because two contiguous passages
    of the same guide are the cheapest to lose, which is the same argument as
    `_MAX_POR_DOCUMENTO`. Only when every document appears once does the last place
    go. Measured over the twelve questions that fire the glossary (stg and pro,
    2026-10-19), displacing the last place unconditionally took out RD 1180/2018
    art. 19 —the article that lists the restricted overflights— in six of them and
    AESA's zone guide in two; this rule takes out a second MITECO or AESA passage.

    **The guest goes LAST, and that is a decision and not a leftover.** Putting it
    where its rank would be means comparing its distance (a literal quote against
    its own chunk, ~0,22) with the distances of a user's query (~0,25-0,28), and
    chapter 008 is explicit that distances of two different queries are not
    comparable: the quote would win every time, become citation [1] in every
    answer about a ZEPA or a park, and sit in the first place exactly where the
    verdict «está prohibido volar» is most tempting. Appended, the first five are
    byte for byte the ones the answer had without the glossary and nothing is
    sorted. It is still inside the six, which is what is asked of it.

    A guest already in the answer is not added twice and displaces nobody.
    """
    answer = list(chosen)
    in_answer = {cid for cid, _ in answer}
    arrivals: list[tuple[str, RetrievedChunk]] = []
    for pair in guests:
        if pair[0] in in_answer:
            continue
        if len(answer) + len(arrivals) >= limit:
            titles = [c.title for _, c in answer]
            drop = next(
                (i for i in range(len(answer) - 1, -1, -1) if titles.count(titles[i]) > 1),
                len(answer) - 1,
            )
            in_answer.discard(answer[drop][0])
            del answer[drop]
        arrivals.append(pair)
        in_answer.add(pair[0])
    return [c for _, c in answer + arrivals]


async def retrieve(
    session: AsyncSession,
    query: str,
    *,
    tenant_id: str | None,
    on_usage: EmbeddingUsageSink | None,
    backend: str,
    embeddings_url: str = "",
    api_key: str = "",
    limit: int = 6,
) -> list[RetrievedChunk]:
    """Top-`limit` chunks, by cosine distance adjusted for how authoritative the
    source is.

    An empty corpus simply yields an empty list — the caller decides what to say
    when there is nothing to ground an answer in (the agent must not invent).

    The adjustment is a nudge, not an override: 0,06 against distances that run
    from about 0,17 to 0,37 reorders near-ties and cannot lift an irrelevant
    regulation above a study note that actually answers the question. Something
    the reader can only find in the notes still surfaces — it just stops
    outranking the law when both say the same thing.

    `distance` keeps the REAL cosine distance, not the adjusted one. It is what
    the citation and the logs show, and quietly reporting a number that came out
    of a ranking tweak would make every retrieval trace a small lie.

    **And with the glossary (`glossary.py`, #489) a protected-space question
    brings ONE passage more, the one an official source ties to it, and takes ONE
    place of the six: the lowest repeated one (`_admit`), and it goes LAST. Its
    distance is the one measured against the glossary's own sentence.**

    **And with the mixed corpus it may be the distance to the ENGLISH variant of
    the query**, which is the one that found that passage. It is still a real
    cosine distance, measured against a text this file built and that
    `crosslingual.py` puts in writing; what it is NOT, and never was, is a number
    comparable between two different queries. See `_fundir`.

    `tenant_id` has no default value on purpose: it is what makes it impossible
    for a new place that searches the corpus to forget to pay for its embedding.
    The module header explains why it is charged here.

    **`None` is a legal value and still not a default** (ADR-056, wave 83 lane c).
    It means «there is nobody to charge this to, and that was decided at the call
    site», and the only caller that may pass it is the public search
    (`routes/public_regulation.py`), which serves an anonymous MCP caller. The
    property the missing default bought is kept exactly: a new place still cannot
    forget the question, because it cannot call this function without answering it
    in writing. What it loses is the ability to answer it by accident.

    `on_usage` has no default either, and for the symmetrical reason: it is the
    answer to «who writes it down». This module cannot —`record_usage` writes a
    priced row into `usage_events`, which is the API's authority and lives in
    `apps/*`, and this package must not import from there— so the caller that
    HAS that authority hands the sink in. It is called at the instant the
    embedding comes back, before the search and regardless of whether an answer
    is ever produced, which is the rule of `agent_embedding`.

    **`None` for the sink is legal only with `tenant_id=None`**, and the pair is
    checked before anything is spent. A tenant with nobody to bill it to is not a
    case: it is the hole of issue #145 walking back in, so it is a `ValueError`
    at the top of the function and not a quiet skip halfway down.

    **Why not a platform tenant sentinel**, which is the shape that suggests itself:
    `usage_events.tenant_id` is `NOT NULL` and carries a foreign key against
    `organization`, so a sentinel is a row in `organization` — a fake studio that
    every screen counting studios would have to learn to skip, and a bill nobody
    can read. That is the same decision #195 left open for the spot
    reclassification and it is not being taken here on the way past; the ADR argues
    it in full. What replaces the row is the `public_regulation_embedding` log line
    and the two rate-limit buckets, which is the shape the public zone map already
    uses for a third-party call nobody can be charged for.
    """
    # BEFORE the provider is called, so a call site that forgot who writes the
    # spend down costs nothing but a traceback. Afterwards it would be money
    # already gone with no row and no line.
    if tenant_id is not None and on_usage is None:
        raise ValueError(
            "retrieve() got a tenant and no `on_usage`: that is a paid embedding "
            "nobody records (issue #145). Pass the API's sink, or `tenant_id=None` "
            "for the anonymous public path."
        )

    embedder = get_embedder(backend, embeddings_url, api_key=api_key)

    # The variants of this query, the query itself first. Each one is `None`
    # unless the query carries vocabulary that needs it, and `None` is the
    # normal answer: it leaves the rest of the function on the usual path — one
    # vector, one search, not one token more.
    #
    # * the English half of the corpus (`crosslingual.py`, #218), and
    # * the passage an official source ties to a Spanish term (`glossary.py`,
    #   #489). It goes LAST, and `retrieve` relies on that below.
    en_terms = english_terms(query)
    glossary = glossary_terms(query)
    texts = [query]
    if en_terms is not None:
        texts.append(en_terms)
    if glossary is not None:
        texts.append(glossary)
    # ONE single call to the provider with every text: `batchEmbedContents`
    # accepts up to 100 per request, so a variant adds no network round trip —
    # it is the 8 ms measured in the header's table.
    vectores = await embedder.embed(texts)

    # The spend, noted down the instant it exists. `billed_model` is `None` on
    # the backends that are not billed per token (`dev`, `bge-m3`, `ollama`,
    # `tei`), and then the row is left WITHOUT a model, WITHOUT tokens and
    # WITHOUT cost: the call is counted —knowing how many there are is still
    # worth something— but no price is invented for a deterministic hash. Same
    # shape as a `map_load` row.
    #
    # **With no tenant there is no row, and a LINE instead.** The money is just as
    # spent, so the call cannot go unrecorded; what it cannot do is land in a table
    # keyed on a studio, because there is no studio. The line carries the model and
    # the tokens so the volume is recoverable from the logs — which is where the
    # public map's upstream calls already live, for the same reason — and it is the
    # counter the two caps in `rate_limits.py` say they are waiting on.
    spend = EmbeddingSpend(
        model=embedder.billed_model,
        usage=embedder.last_usage if embedder.billed_model else None,
        variants=len(texts),
    )
    if tenant_id is None:
        log.info(
            "public_regulation_embedding",
            model=spend.model,
            tokens=(spend.usage.input_tokens if spend.usage else None),
            variants=spend.variants,
        )
    else:
        assert on_usage is not None  # checked at the top, before anything was spent
        await on_usage(session, tenant_id, spend)

    fetch = limit * _SOBREMUESTREO
    rankings = [await _vecinos(session, v, fetch) for v in vectores]

    # The glossary's list is the LAST one and it is not fused like the others: what
    # it brings is a guest, at most `MAX_PASSAGES` of it, and the answer to the
    # query is first computed exactly as it was without it. See `_admit` and
    # `glossary.MAX_PASSAGES`.
    guests: list[tuple[str, RetrievedChunk]] = []
    if glossary is not None:
        guests = rankings.pop()[:MAX_PASSAGES]

    # With a single variant NOTHING is fused: the list is trimmed as it is,
    # which is the usual path. It is deliberately an `if` and not a fusion of a
    # single list —they would come out the same— because what has to be
    # assertable is that a query with no English vocabulary walks EXACTLY the
    # code from before, and that is read at a glance.
    ranked = rankings[0] if len(rankings) == 1 else _fundir(rankings)
    chosen = _choose(ranked, limit)
    if not guests:
        return [c for _, c in chosen]
    return _admit(chosen, guests, limit)
