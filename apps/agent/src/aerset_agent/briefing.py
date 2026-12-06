# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shoot briefing, as ONE structured generation on Pydantic AI.

Wave 89, lane E (2026-09-17). It replaces
``apps/api/src/aerset_api/agent/generation.py`` for the briefing path: the
route there built a deterministic context, retrieved corpus passages, chose a
backend and called Gemini through ``GeminiGenerator``. Everything that decided
something in that file is conserved here and named below; what changed is the
mechanism, and each change says why.

The API keeps identity, the quota, the transcript and **the authority over
price**: this function returns a :class:`BriefingUsage` and never writes a usage
row. See ``docs/decisiones/agente-pydantic-ai-dossier.md`` §3 and §10.

## Why ``Briefing`` did NOT widen

The contract allows the model to grow typed sections beside ``text``, and it
does not, for three reasons that are about readers and not about effort.

1. **Nothing reads a second field.** The API serves ``BriefingResponse.answer``,
   a string; the studio paints it; the phone paints it. A typed field no screen
   reads is the second copy of the cable — the ``/modelos`` incident's lesson,
   where a shape agreed with whoever wrote it last and with nobody else.
2. **``text`` has to stay COMPLETE**, because it is what the API serves today.
   So a typed ``warnings`` list would hold the SAME sentence twice, in two
   places that can drift, and the #223 validator below would have to sweep both
   — or sweep one and leave the other unguarded. One string with one sweep over
   it is strictly safer for the rule the owner marked as legal.
3. **The one candidate that WOULD buy something cannot be produced honestly.**
   A typed «where I disagreed with the engine» field (frontier F6) is asking the
   thing we do not trust to audit itself. The discrepancy is shown the way it is
   shown today: the engine's verdict travels beside the text — the API serves it
   as ``BriefingResponse.context`` — so a reader sees both and the engine's list
   is never replaced by prose.

So ``Briefing`` stays at ``text`` and this paragraph is the argument. It is
still ``output_type=NativeOutput(Briefing)`` and not ``str``: the validator, the
retry budget and the refusal to let plain text end a run are what the structured
mode buys, and they apply to a one-field model exactly as well.

## The tools: NONE, and that is the list

A briefing is one shot over facts the caller already fixed, so:

* **The engine's verdict is read BEFORE the run and goes into the prompt as
  settled fact**, exactly as ``build_prompt`` did. As a tool the model could
  decline to call it, and a briefing composed without the engine's verdict is
  frontier F6 crossed by omission — the one failure this whole path exists to
  prevent.
* **The corpus passages are retrieved once, from the operator's question.** The
  chat's ``search_regulation`` is right for a conversation, where the model
  refines its query over rounds (#218 measured 1,63 embeddings per turn); here
  the question is fixed and its embedding is already paid for by the retrieval
  below. A tool would let the model spend more and would make the briefing's
  measured cost — one model request, one embedding (``costs.py``) — stop being
  true.
* **The six tenant tools reach projects, clients, equipment and documents.** A
  briefing is about ONE shoot; letting it wander the studio widens what a
  briefing may say without widening what it was asked.

Zero tools also means exactly ONE model request per briefing, which is what the
money authority prices a briefing as.

## What is conserved from ``generation.py``, with its reason

* **The rules of #223**, word for word in :data:`INSTRUCTIONS`: never grant
  permission, name the regime and who demands it, source AND vintage on every
  normative claim, an absence in the corpus is a GAP and not an absence in the
  world, hand every operational decision back to the authority, close saying
  this is not legal advice.
* **Frontier F6**: the engine decided WHAT paperwork is needed and the model
  neither contradicts it nor adds to it.
* **The citation rule switches with the reader**, because with no source list on
  screen a text peppered with ``[1]`` reads as truncated.
* **An EMPTY corpus does not reach the model at all.** ``choose_backend``
  measured it: with the corpus unloaded the model invented an insurance
  obligation and wrong A2 weight bands, both wrapped in the legal disclaimer.
  That downgrade is conserved as :data:`NO_CORPUS_BRIEFING` — see
  :func:`generate_briefing`.
* **One retry with the plan's reserve over a 404**, by CODE and never by the
  phrase, and the retirement still gets its ERROR line.
* **The usage travels whole**, reasoning apart.

## What behaves DIFFERENTLY, and why

* **An empty generation is no longer served.** ``generation.py`` returned
  ``resp.text or ""``; the chat learned better in #230 and the briefing never
  did. It now retries once and then serves :data:`EMPTY_BRIEFING_NOTICE`, which
  carries the ``request_id``, is logged at ERROR, and matches no shape in
  ``REFUSAL_FORMS`` — a broken briefing must not tell an operator that our
  sources say nothing when nobody looked.
* **A permission sentence is REJECTED at runtime, not only in the bench.** The
  #223 catalogue was a test-time sweep over literals; what the model composes at
  run time was never swept. That half is :func:`_no_permission_and_not_empty`.
* **The reader's language is honoured — as far as the #223 guard can read it.**
  ``generation.py`` was Spanish-only, so the bench's Spanish catalogue was
  complete coverage; writing the briefing in the reader's language is what opens
  an English hole, and it is closed by :data:`GUARDED_LOCALES` rather than
  written down as a caveat. Normative terms and corpus quotations are NOT
  translated (frontier of #226): a passage is quoted in the language its
  authority published it in.
* **Tracing is not wired here.** ``generation.py`` wrapped the client with
  ``traced``; on Pydantic AI that is ``instrument_all()`` + OTel, and it belongs
  to lane 89d.

## What the CONTRACT does not carry, and this lane cannot add

``BriefingRequest`` is fixed and has no ``question``. The route it replaces
takes one (``POST /v1/agent/shoot/{id}/briefing`` with ``{"question": …}``, and
``apps/web``'s ``rodajes/[id]/briefing.ts`` sends it), so as the contract stands
today every briefing is composed from :data:`DEFAULT_QUESTION` and an operator's
own question is dropped at the cable. :func:`generate_briefing` keeps a
``question=`` keyword so the capability stays reachable the moment the field
travels; growing the wire is not this lane's file to change.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib import import_module
from typing import Any

import structlog
from pydantic import BaseModel
from pydantic_ai import (
    Agent,
    ModelRetry,
    RunContext,
    UnexpectedModelBehavior,
    capture_run_messages,
)
from pydantic_ai.models import Model
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.output import NativeOutput
from pydantic_ai.settings import ModelSettings

from aerset_agent.deps import AgentDeps
from aerset_domain import language
from aerset_domain.errors import ModelWithdrawn
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.model_eligibility import (
    RETIRED_MODEL_STATUS,
    RETIRED_MODELS,
    SURFACES,
    WITHDRAWN_NOTICE,
)
from aerset_domain.retrieval import (
    EmbeddingUsageSink,
    RetrievedChunk,
    corpus_is_loaded,
    retrieve,
)

log = structlog.get_logger()

#: The surface this generation is billed and chosen under — the same one the
#: chat uses (``chat.py::SURFACE`` today, ``engine.py``'s when lane 89b lands,
#: at which point this must become ONE constant and not two).
#:
#: Asserted against the domain's registry at import rather than trusted: a typo
#: here would resolve no model choice and no price, silently.
SURFACE = "asistente"
assert SURFACE in SURFACES, f"{SURFACE!r} is not a surface of model_eligibility.SURFACES"

#: What the briefing agent is called in the traces.
BACKEND = "pydantic-ai"

#: Model settings, carried over from ``generation.py`` unchanged. A briefing
#: explains settled facts; 0.2 is the temperature that path has always run at
#: and the bench's numbers were measured with it.
SETTINGS = ModelSettings(temperature=0.2)


# ---------------------------------------------------------------------------
# The contract (fixed for lane 89a's server and the API's cable)
# ---------------------------------------------------------------------------


class BriefingRequest(BaseModel):
    tenant_id: str
    user_id: str
    locale: str
    model: str
    fallback_model: str
    shoot_id: str
    request_id: str
    #: What the operator asked, if they asked anything. **It was missing from
    #: this contract and the omission was not neutral**: the route this replaces
    #: accepts `question` (`routes/agent.py::BriefingRequest`) and the web sends
    #: it (`studio/rodajes/[id]/briefing.ts`), so a contract without it would have
    #: composed every briefing from :data:`DEFAULT_QUESTION` and dropped what the
    #: operator wrote — silently, under a plausible briefing.
    #:
    #: `None` and not `""`, and the name is `question` because that is the name
    #: that travels today on both ends. `generate_briefing` applies
    #: `(question or DEFAULT_QUESTION).strip()`, which is verbatim what the API
    #: does, so a request without it behaves exactly as today.
    question: str | None = None


class Briefing(BaseModel):
    """The briefing as it is served.

    ``text`` is the WHOLE briefing, because that is what the API serves and what
    the screen paints. See this module's header for why nothing was added
    beside it.
    """

    text: str


@dataclass(frozen=True)
class BriefingUsage:
    """What this briefing consumed, for the API to price.

    ``reasoning`` is separate because the vendor bills it as OUTPUT and folding
    it in at the call site is how it gets forgotten — counting it as answer
    tokens once understated a cost by 99%. Through Gemini's OpenAI-compatible
    endpoint it is measured at ZERO (dossier §1.2: that mode reports
    ``completion_tokens`` with no breakdown), and it is still read and still
    reported, so the day the provider starts publishing it the number appears
    instead of being silently absent.

    ``model`` is the model that ANSWERED, which is not always the one asked for:
    a live retirement falls back to the plan's reserve, and the API prices the
    row by this name. Empty means no model answered at all — the corpus was
    empty, so nothing was called and every count is zero.
    """

    input: int
    output: int
    reasoning: int
    cached: int
    model: str


# ---------------------------------------------------------------------------
# The copy
# ---------------------------------------------------------------------------

#: The rules, carried over from ``generation.py::SYSTEM_PROMPT``. `instructions`
#: and not a system prompt: they are re-evaluated per run and are not persisted
#: into any history.
INSTRUCTIONS = """\
Eres el asistente normativo de Aerset, una plataforma para operadores de dron \
en España. Tu tarea es EXPLICAR y AYUDAR, nunca decidir qué trámites son \
obligatorios: esa determinación ya la ha hecho el motor de reglas de la \
plataforma y te llega en el contexto como hecho establecido. No la contradigas \
ni añadas requisitos que no estén ni en ese contexto ni en las FUENTES.

Reglas:
- Fundaméntate SOLO en las FUENTES numeradas y en el CONTEXTO del vuelo. Si algo \
no está ahí, dilo con claridad en vez de inventarlo.
- NUNCA concedas permiso. Prohibido escribir que algo «se puede hacer», «está \
permitido», «es legal», «no necesitas nada» o «cumples». Describe el RÉGIMEN que \
aplica y quién lo exige: «el régimen que aplica es…», «el Real Decreto 517/2024 \
exige…», «la autorización la concede el órgano gestor». Quien autoriza es la \
autoridad, nunca esta plataforma ni tú.
- Toda afirmación normativa lleva SU FUENTE Y SU FECHA, las que van entre \
paréntesis junto a cada fuente. Si una fuente no trae fecha, dilo en vez de \
citarla como si fuera vigente.
- Lo que no esté en las fuentes es un HUECO, no una ausencia en el mundo: «en \
nuestras fuentes no consta…», nunca «no hay…» ni «no existe…». Nuestro corpus no \
es el mundo, y no saber algo no significa que no aplique.
- Para cualquier decisión operativa —volar o no volar, presentar o no un \
trámite— remite a verificar con la autoridad competente (AESA, ENAIRE o el \
órgano gestor del espacio) antes del vuelo.
- Cierra recordando que esto NO es asesoramiento legal y que el operador es el \
responsable de verificar la normativa vigente.
- Sin rodeos comerciales: directo y conciso.\
"""

#: With the source list on screen: they are numbered and the reader can follow
#: them.
CITE_NUMBERED = "- Cita cada afirmación con el número de fuente entre corchetes, p. ej. [2]."

#: Without a source list: numbering is FORBIDDEN. Leaving the numbers in
#: produces a text peppered with [1] and [3] that point nowhere — the reader
#: looks for the sources, does not find them, and concludes something is broken.
#: The grounding rule does NOT change; only the citation apparatus is hidden.
CITE_WITHOUT_NUMBERS = (
    "- NO uses números de fuente ni corchetes como [1]: al lector no se le está "
    "mostrando la lista de fuentes y quedarían colgando. Si necesitas atribuir "
    "algo, nómbralo en la frase (por ejemplo «según el Real Decreto 517/2024»)."
)

#: What language the briefing is WRITTEN in, and the one frontier that language
#: does not cross.
#:
#: Normative terms and corpus quotations stay in the language their authority
#: published them in (#226): German regulation is ANOTHER regulation, not a
#: translation of this one, and a quotation rewritten into the reader's language
#: is a sentence no regulator ever signed.
LANGUAGE_RULE = {
    "es": (
        "- Escribe el briefing en ESPAÑOL. Los términos normativos y las citas "
        "textuales del corpus se dejan tal y como los publicó su autoridad; no "
        "los traduzcas ni los reformules."
    ),
    "en": (
        "- Write the briefing in ENGLISH. Normative terms and literal quotations "
        "from the corpus stay in the language their authority published them in "
        "(Spanish, for Spanish regulation): quote them as they are and gloss "
        "them if you must, never translate them."
    ),
}

#: The locales the #223 guard can actually READ, which is not the same question
#: as which locales the product serves.
#:
#: **Measured on 2026-09-17**, over the catalogue this module sweeps with: the
#: bench's replica is EXACTLY the 25 Spanish shapes of
#: ``test_no_promises.FORBIDDEN_BY_LOCALE['es']`` and ZERO of its 23 English
#: ones. Its own comment says so — «only the shapes a chat answer can produce
#: are copied», because the bench judges an assistant that answers in Spanish.
#: So ``you can fly here, no restrictions`` walks straight past it.
#:
#: That gap did not exist before this lane, because ``generation.py`` was
#: Spanish-only; writing the briefing in the reader's language is what opens it,
#: so it is closed here rather than written down as a caveat. A briefing is the
#: document a sentence of permission does the most damage in.
#:
#: **The shape of the answer is ``language.mail_locale``'s**, and the precedent
#: is written out over there: somebody who chose English gets Spanish,
#: deliberately and visibly, rather than a translated shell around content
#: nothing can check. The direction is the product's: a briefing in the wrong
#: language is recoverable — the person reads Spanish, or asks again — and an
#: unguarded permission sentence is not.
#:
#: **Growing this set IS the act of shipping the English guard**, and nothing
#: else has to be told: :func:`briefing_locale` starts answering the new
#: language on the same commit. Which is also why it may not grow ahead of the
#: catalogue — ``test_briefing.py`` probes every locale with a canonical
#: permission sentence and crosses the two in BOTH directions.
GUARDED_LOCALES: frozenset[Locale] = frozenset({"es"})


def briefing_locale(locale: Locale) -> Locale:
    """The language a briefing is really going to be written in.

    Two different questions, and keeping them apart is what makes this honest:
    ``language.resolve`` answers *what did this person ask for*, and this
    answers *what can we guard*. They do not collapse into one the day they
    coincide: the next language the account screen offers will be offered before
    its shapes are written, and this is where that gap is held.
    """
    return locale if locale in GUARDED_LOCALES else DEFAULT_LOCALE


#: What is served when the generation came back with nothing.
#:
#: Three things it has to be at once, and each one rules out an obvious wording:
#:
#: * NOT the empty string, because a briefing of silence is what the API would
#:   store and serve as if the assistant had answered.
#: * NOT a refusal. It may match no shape in ``evals/bench.py::REFUSAL_FORMS``:
#:   telling an operator that our sources say nothing, when nobody looked, is a
#:   lie in the direction that gets somebody airborne.
#: * NOT ``model_eligibility.WITHDRAWN_NOTICE`` either — that one means no model
#:   answered and retrying cannot work, and this one means retrying is exactly
#:   the right thing to do.
EMPTY_BRIEFING_NOTICE = (
    "No hemos podido componer el briefing de este rodaje. La petición no se ha "
    "perdido: vuelve a intentarlo y, si se repite, escríbenos a soporte."
)

#: Appended when there IS a request id to quote. There always is one on this
#: path — the contract carries it — but a caller that leaves it empty gets the
#: notice without an invented reference, because a reference that appears in no
#: log sends somebody looking for nothing.
EMPTY_BRIEFING_REFERENCE = " Referencia para soporte: `{request_id}`."

#: What is served when there is no corpus to ground anything in.
#:
#: This is ``generation.py::StubGenerator`` conserved, and the reason is
#: measured rather than cautious: asked with an empty corpus and a real engine
#: verdict, the model refused twice and INVENTED twice — an insurance obligation
#: attributed to a regulation that says no such thing, and wrong weight bands
#: for subcategory A2 — both delivered in confident prose with the legal
#: disclaimer attached, which is the worst possible packaging for a fabrication.
#: The deterministic verdict and the honest label cannot lie.
NO_CORPUS_BRIEFING = (
    "· Briefing preliminar: el corpus normativo de Aerset todavía no tiene "
    "documentos cargados, así que no hay fuentes que citar y no se ha generado "
    "ninguna explicación.\n\n"
    "Esto es lo que el motor de la plataforma ha determinado para este rodaje:\n"
    "{context}\n\n"
    "Esto NO es asesoramiento legal. El operador es responsable de verificar la "
    "normativa vigente ante AESA, ENAIRE y el organismo que corresponda."
)


# ---------------------------------------------------------------------------
# The #223 catalogue, IMPORTED and never copied
# ---------------------------------------------------------------------------

#: Where the forbidden shapes live, in the order they are looked for.
#:
#: **There are already two copies of that table** — the original in
#: ``packages/shared-domain/tests/test_no_promises.py`` and the bench's replica
#: in ``apps/api/src/aerset_api/evals/bench.py``, held together by a third
#: test reading one as text. A third copy would be the one that drifts, so this
#: module imports and declares nothing of its own.
#:
#: **It is ONE entry, and the second one is gone on purpose (wave 89).** While
#: the catalogue still lived in ``apps/api`` this carried the bench as a
#: fallback. It does not any more, and the reason is not tidiness: this process
#: is its own image, ``uv sync --package aerset-agent`` does not put
#: ``apps/api`` in it, and a fallback that can never resolve is not a safety
#: net — it is a SECOND legal rule that would quietly take over the day the
#: first import failed, in the one validator the owner marked as legal.
#:
#: It was also code the guard could not see: ``test_agent_service_boundary.py``
#: walks imports with ``ast`` and a module named inside a STRING is invisible to
#: it, so the boundary was green and vacuous at the same time. The guard learned
#: to read strings; this learned to name one home.
SHAPE_SOURCES: tuple[tuple[str, str], ...] = (("aerset_domain.no_promises", "PERMISSION_SHAPES"),)


@lru_cache(maxsize=1)
def forbidden_shapes() -> tuple[str, ...]:
    """The shapes of permission and of completeness, loaded from their home.

    Raises rather than degrading, and asserts the catalogue is NOT EMPTY. A
    validator sweeping an empty tuple is green for ever and guards nothing,
    which is the failure #196 shipped: eleven constructions that matched nothing
    and a suite that said so in green.
    """
    for module_name, attribute in SHAPE_SOURCES:
        try:
            module = import_module(module_name)
        except ImportError:
            continue
        shapes = tuple(getattr(module, attribute, ()) or ())
        if len(shapes) > 10:
            return shapes
        raise RuntimeError(
            f"{module_name}.{attribute} holds {len(shapes)} shapes; the #223 catalogue moved"
        )
    raise RuntimeError(
        "the #223 catalogue is reachable from none of "
        + ", ".join(f"{m}.{a}" for m, a in SHAPE_SOURCES)
    )


def offending_fragments(text: str) -> list[str]:
    """The FRAGMENTS of `text` that grant permission or close a set of ours.

    The fragment and not the pattern's name, which is ``test_no_promises.py``'s
    own argument for keeping the patterns unnamed: what has to reach a reader —
    and the model, in the retry — is what was actually written.
    """
    return [
        found.group(0)
        for shape in forbidden_shapes()
        if (found := re.search(shape, text, re.IGNORECASE))
    ]


# ---------------------------------------------------------------------------
# The agent
# ---------------------------------------------------------------------------

agent = Agent(
    deps_type=AgentDeps,
    output_type=NativeOutput(Briefing),
    name="briefing",
    instructions=INSTRUCTIONS,
    model_settings=SETTINGS,
    # ONE retry of the OUTPUT and none of the tools, because there are no tools.
    # One is what a rejected shape needs: the rule travels back with the
    # fragment the model wrote, which is a correctable mistake. More than one is
    # a second and third billed request on a path the shipping model does not
    # walk — the measurement behind #230's «there is NO retry» — and the exit
    # when it does not correct itself is the notice, not another attempt.
    retries={"output": 1},
)


@agent.instructions
def language_of_the_reader(ctx: RunContext[AgentDeps]) -> str:
    """The reader's language, and the frontier it does not cross.

    Taken from ``deps`` and from nowhere else. The fact enters through
    ``BriefingRequest.locale`` and :func:`generate_briefing` resolves it into
    the deps it passes to this run, so there is ONE carrier inside the run and
    no second path for a screen or a tool to disagree with.
    """
    return LANGUAGE_RULE[ctx.deps.locale]


@agent.instructions
def citation_apparatus(ctx: RunContext[AgentDeps]) -> str:
    """Whether the reader is being shown the numbered source list."""
    return CITE_NUMBERED if ctx.deps.show_citations else CITE_WITHOUT_NUMBERS


#: What a rejected output is rejected FOR, by the name the log line carries.
EMPTY = "empty"
PERMISSION = "permission"


def rejection_for(text: str) -> tuple[str, list[str]] | None:
    """Why this text is not servable, or ``None`` when it is.

    PURE, and separate from the validator that wires it, for one reason: this is
    the #223 rule and a rule that can only be exercised by standing up an agent
    and a model is a rule nobody re-checks — the argument ``choose_backend``
    already carries in ``generation.py``. The validator below is the wiring.

    Returns ``(reason, fragments)``: the FRAGMENTS and never the pattern's name,
    which is ``test_no_promises.py``'s own argument — what has to reach a reader,
    and the model in the retry, is what was actually written.
    """
    stripped = text.strip()
    if not stripped:
        return EMPTY, []
    if offences := offending_fragments(stripped):
        return PERMISSION, offences
    return None


#: What the model is told when it came back with nothing.
RETRY_EMPTY = (
    "La respuesta ha llegado vacía. Compón el briefing completo en el campo "
    "`text`, fundamentado en el CONTEXTO y en las FUENTES."
)

#: What the model is told when it granted permission: the rule AND the
#: destination form, because a ban shipped without its replacement is a retry
#: with nowhere to go.
RETRY_PERMISSION = (
    "Has escrito una frase de permiso o de completitud, y esta plataforma no "
    "concede permiso: {offences}. Reescríbelo nombrando el RÉGIMEN que aplica y "
    "quién lo exige («el régimen que aplica es…», «el Real Decreto 517/2024 "
    "exige…»), y di los huecos como huecos de nuestras fuentes («en nuestras "
    "fuentes no consta…»), nunca como ausencias en el mundo."
)


@agent.output_validator
def _no_permission_and_not_empty(ctx: RunContext[AgentDeps], output: Briefing) -> Briefing:
    """The half of #223 that a literal sweep cannot reach.

    ``test_no_promises.py`` reads the string literals of the tree, so a
    forbidden phrase TYPED into this repository is caught there. What it cannot
    see is what the model COMPOSES at run time, and a briefing is the document
    where a sentence of permission does the most damage: it is read by somebody
    about to fly. So the same catalogue runs over the answer, and a hit comes
    back to the model as a correctable mistake with the destination form
    attached.

    Empty text is rejected by the same validator, and it being one function is
    the decision: both mean «this is not servable», both get one retry, and both
    end in the same notice. Two validators would be two retry budgets over one
    output.
    """
    verdict = rejection_for(output.text)
    if verdict is None:
        return Briefing(text=output.text.strip())
    reason, offences = verdict
    log.error(
        "briefing_rejected",
        reason=reason,
        # The fragments and never the whole briefing: this line is what a person
        # reads to decide whether the answer was really wrong, and a transcript
        # is the most sensitive thing this product holds.
        wrote=offences[:5],
        request_id=ctx.deps.request_id,
        tenant_id=ctx.deps.tenant_id,
    )
    raise ModelRetry(RETRY_EMPTY if reason == EMPTY else RETRY_PERMISSION.format(offences=offences))


# ---------------------------------------------------------------------------
# The retired model, by CODE
# ---------------------------------------------------------------------------


def is_a_live_retirement(exc: BaseException) -> bool:
    """Did the provider answer «this model cannot be used»?

    **By the STATUS CODE and never by the phrase**, because the phrase is not
    one: the same fact arrives as «is no longer available to new users» and as
    «is not found for API version v1beta», and matching either would go blind
    the day the wording changes — which is precisely the day this is needed.

    Typed, and never a wide ``except``: a 5xx, a 429 and a timeout are the
    provider having a bad minute and must keep travelling as themselves.

    ``model_eligibility.is_a_retired_model`` asks the same question of the
    ``google-genai`` SDK's ``ClientError``. Pydantic AI raises
    ``ModelHTTPError``, which that function does not recognise, so the question
    is asked here in the shape this engine produces — and the STATUS is imported
    from there rather than written as ``404``, so there is one number.
    """
    from pydantic_ai.exceptions import ModelHTTPError

    return isinstance(exc, ModelHTTPError) and exc.status_code == RETIRED_MODEL_STATUS


def falls_to_the_reserve(exc: BaseException) -> bool:
    """`provider.should_fall_back`, as a plain predicate: a retirement OR an
    outage of the served provider hands the briefing to the reserve — since
    2026-09-20 (#272, form 4) the reserve is on the other provider, which is what
    makes an outage worth falling over for. A 400 still travels as itself."""
    from aerset_agent.provider import should_fall_back

    return should_fall_back(exc) is not None


def fallback_over_retirement(primary: Model, reserve: Model) -> FallbackModel:
    """The two models, with the reserve behind the served one.

    Exposed rather than inlined so a test can build it over doubles: what has to
    be exercised is this predicate and this wiring, not a copy of them written
    in a test file. The name keeps its first reason (a live retirement); the
    predicate has grown the outage since form 4.
    """
    return FallbackModel(primary, reserve, fallback_on=falls_to_the_reserve)


def _answering_model(messages: Sequence[Any], served: str, fallback: str) -> str:
    """Which of the two names to bill, read from what came back.

    The API prices a usage row by this name, so getting it wrong does not fail
    loudly: the row still looks like a row and the substitute's tokens carry the
    dead model's tariff.

    Four answers, in order: the provider echoed the served name; it echoed the
    reserve; it echoed something else, which is billed AS ITSELF because
    ``costs.price_for`` overshoots on an unknown model and overshooting is the
    safe direction for counting a spend; or it echoed nothing at all, in which
    case the only name left is the one we asked with.
    """
    echoed = ""
    for message in reversed(list(messages)):
        name = getattr(message, "model_name", None)
        if isinstance(name, str) and name:
            echoed = name
            break
    if not echoed:
        return served
    if echoed == served:
        return served
    if echoed == fallback:
        return fallback
    return echoed


def _report_a_live_retirement(retired: str, substitute: str) -> None:
    """The line that gets a retirement written down.

    ERROR, always: the degraded case has NO other symptom — the reader was
    served — so nothing else in the system will ever mention it, and the action
    is the same either way. The event name and the fields are
    ``model_eligibility._report_a_live_retirement``'s, deliberately, so one
    search finds every live retirement of the product instead of two searches
    finding two halves of one fact.

    That function is private to another package, so this is a second WRITER of
    one line and it is written down in the report as such: when the catalogue
    and the detector move (see :data:`SHAPE_SOURCES` and
    :func:`is_a_live_retirement`), this should call it instead.
    """
    log.error(
        "model_retired_live",
        surface=SURFACE,
        retired=retired,
        substitute=substitute,
        served=True,
        already_written=retired in RETIRED_MODELS,
        hint="añade el modelo a RETIRED_MODELS con su fecha (aerset_domain/model_eligibility.py)",
    )


# ---------------------------------------------------------------------------
# The collaborators this lane does not own
# ---------------------------------------------------------------------------
#
# Each is a keyword argument WITH a default, so the call the contract fixes —
# `generate_briefing(request, deps)` — is what lane 89a's server writes, and a
# test injects a double without reaching into module globals. A default that
# reaches another lane's module imports LAZILY, so this module loads before that
# lane has landed and the failure, when it comes, names the symbol.

#: `(session, tenant_id, shoot_id) -> (context text, structured summary)`.
ShootContextOf = Callable[[Any, str, str], Awaitable[tuple[str, dict]]]

#: `(session, question, tenant_id, ...) -> the corpus passages to ground on`.
PassagesOf = Callable[..., Awaitable[list[RetrievedChunk]]]


async def _default_shoot_context(session: Any, tenant_id: str, shoot_id: str) -> tuple[str, dict]:
    """The deterministic verdict about the shoot, read by the ONE reader of it.

    It is not rebuilt here, and that is the decision: the mapping from a shoot
    to the engine's facts decides ``unverified_specs``, which feeds a caveat
    about who typed a weight, and a second copy of it would be a second answer
    to a question with one correct one.

    ``aerset_agent.context`` is ``aerset_api/agent/context.py`` moved across
    (dossier §10, wave 90 lane G, «el motor se muda entero»); it does not exist
    yet and the report says so.
    """
    module = import_module("aerset_agent.context")
    return await module.build_shoot_context(session, tenant_id, shoot_id)


async def _default_passages(
    session: Any, question: str, *, tenant_id: str, **kwargs: Any
) -> list[RetrievedChunk]:
    """The corpus passages, through the one retrieval and its six guards.

    Nothing about the corpus, its bilingual fusion, its source penalty or its
    charging is re-implemented here: ``aerset_domain.retrieval`` is where lane
    89c brought it down precisely so both sides of the split run the SAME one.
    """
    return await retrieve(session, question, tenant_id=tenant_id, **kwargs)


async def _default_corpus_is_loaded(session: Any) -> bool:
    """Is there ANYTHING to ground a briefing in?

    Not the same question as «did this query match»: a full corpus returning
    nothing for an off-topic question is normal and the model should say so. An
    EMPTY corpus is a deployment state in which grounding is impossible.
    """
    return await corpus_is_loaded(session)


def _format_sources(sources: Sequence[RetrievedChunk]) -> str:
    """The numbered source list, in ``generation.py``'s shape unchanged.

    The number the model sees is the number the reader sees: the same ``[2]`` on
    both sides.
    """
    if not sources:
        return "(no hay fuentes en el corpus todavía)"
    lines = []
    for i, s in enumerate(sources, start=1):
        tag = " · ".join(x for x in (s.source, s.doc_type, s.vintage) if x)
        lines.append(f"[{i}] {s.title} ({tag})\n{s.content}")
    return "\n\n".join(lines)


def build_prompt(*, context: str, sources: Sequence[RetrievedChunk], question: str) -> str:
    """The run's user message, byte for byte the shape ``generation.py`` sent."""
    return (
        f"CONTEXTO DEL VUELO (determinado por el motor, no lo contradigas):\n{context}\n\n"
        f"FUENTES:\n{_format_sources(sources)}\n\n"
        f"PREGUNTA DEL OPERADOR:\n{question}"
    )


#: The question a briefing answers when the caller asks nothing in particular.
DEFAULT_QUESTION = "¿Qué necesito para este vuelo y cómo lo tramito?"


def notice_for_an_empty_briefing(request_id: str) -> str:
    """The notice, with its reference when there is one to give."""
    if not request_id:
        return EMPTY_BRIEFING_NOTICE
    return EMPTY_BRIEFING_NOTICE + EMPTY_BRIEFING_REFERENCE.format(request_id=request_id)


def _usage_from_messages(messages: Sequence[Any], model: str) -> BriefingUsage:
    """The run's tokens, WHOLE, summed response by response.

    **Per ``ModelResponse`` and not from one total**, which is the dossier's own
    rule (§3) and the only shape that survives the two cases this path has: a
    live retirement means TWO model requests and the first one was billed too,
    and a rejected output means two as well. Money spent is counted whether or
    not an answer arrived — the rule ``agent_embedding`` already writes down one
    floor below, and the reason the failing path reads the same function as the
    happy one is that a second summer would be a second answer to «what did this
    cost».

    ``reasoning`` is separate because the vendor bills it as OUTPUT and folding
    it in at the call site is how it gets forgotten: counting it as answer
    tokens once understated a cost by 99%.
    """
    input_tokens = output_tokens = reasoning = cached = 0
    for message in messages:
        usage = getattr(message, "usage", None)
        if usage is None:
            continue

        def n(name: str, _usage: Any = usage) -> int:
            value = getattr(_usage, name, None)
            return int(value) if isinstance(value, int) else 0

        input_tokens += n("input_tokens")
        output_tokens += n("output_tokens")
        cached += n("cache_read_tokens")
        # Three spellings because three providers spell it three ways, and the
        # day one of them starts reporting it this field has to stop being zero
        # on its own. Measured through Gemini's OpenAI-compatible endpoint
        # (dossier §1.2): that mode reports `completion_tokens` with no
        # breakdown, so today this is always 0. It is NOT subtracted from
        # `output`, so a provider that folds reasoning into its completion count
        # would be billed for it twice — an overcount, which is the safe
        # direction for counting a spend and the point at which somebody
        # re-measures.
        details = getattr(usage, "details", None) or {}
        for key in ("reasoning_tokens", "thoughts_token_count", "reasoning"):
            value = details.get(key)
            if isinstance(value, int) and value:
                reasoning += value
                break

    return BriefingUsage(
        input=input_tokens,
        output=output_tokens,
        reasoning=reasoning,
        cached=cached,
        model=model,
    )


async def generate_briefing(
    request: BriefingRequest,
    deps: AgentDeps,
    *,
    model: Model | None = None,
    shoot_context_of: ShootContextOf | None = None,
    passages_of: PassagesOf | None = None,
    corpus_loaded_of: Callable[[Any], Awaitable[bool]] | None = None,
    on_usage: EmbeddingUsageSink | None = None,
    question: str | None = None,
) -> tuple[Briefing, BriefingUsage]:
    """One briefing: the engine's verdict, the corpus passages, one generation.

    The keyword arguments all have defaults, so the call the contract fixes —
    ``generate_briefing(request, deps)`` — is what the server writes.

    Raises :class:`~aerset_domain.errors.ModelWithdrawn` (a 503) when BOTH the
    served model and the plan's reserve answer 404, which is the one case where
    retrying cannot work until a person changes the model. Everything else that
    is servable is served.
    """
    asked_for: Locale = language.resolve(request.locale, where="briefing")
    locale = briefing_locale(asked_for)
    if locale != asked_for:
        # INFO and not ERROR: this is the designed state of a language whose
        # guard is not written yet, not a fault. It is logged at all because
        # «the assistant answered me in Spanish» is otherwise a support mystery
        # with nothing behind it.
        log.info(
            "briefing_language_downgraded",
            asked_for=asked_for,
            written_in=locale,
            why="the #223 shapes are not readable in that language yet",
            request_id=request.request_id,
        )
    # ONE carrier inside the run. `deps` is frozen, so this is a copy with the
    # resolved locale rather than a second value the instructions could read
    # from somewhere else.
    run_deps = replace(deps, locale=locale)

    read_context = shoot_context_of or _default_shoot_context
    read_passages = passages_of or _default_passages
    corpus_loaded = corpus_loaded_of or _default_corpus_is_loaded

    asked = (question or DEFAULT_QUESTION).strip()
    context_text, _summary = await read_context(deps.session, request.tenant_id, request.shoot_id)

    # With NO corpus the model is not called at all, however configured. The
    # measurement is in `NO_CORPUS_BRIEFING`: it invented regulation, wrapped in
    # a disclaimer. Nothing was called, so every count is zero and no model is
    # named — an empty `model` is what «nobody answered» looks like on a row.
    if not await corpus_loaded(deps.session):
        log.info(
            "briefing_without_a_corpus",
            request_id=request.request_id,
            tenant_id=request.tenant_id,
            shoot_id=request.shoot_id,
        )
        return (
            Briefing(text=NO_CORPUS_BRIEFING.format(context=context_text)),
            BriefingUsage(input=0, output=0, reasoning=0, cached=0, model=""),
        )

    sources = await read_passages(
        deps.session,
        asked,
        tenant_id=request.tenant_id,
        # WHO writes the embedding spend down, which is the API and never this
        # pod: `record_usage` prices a row, and price is the API's authority.
        # Passing `None` here with a tenant is not a quiet skip — `retrieve`
        # REFUSES it before the provider is called, which is lane 89c's decision
        # and the hole #145 closed. So a server that forgets the sink gets a
        # loud failure and not an unbilled call.
        on_usage=on_usage,
        backend=deps.embeddings_backend,
        embeddings_url=deps.embeddings_url,
        api_key=deps.embeddings_api_key,
    )

    run_model = model or _model_for(request.model, request.fallback_model, deps.gateway, deps.byok)

    # `capture_run_messages` is how the exchange is recovered when the run
    # RAISES, and it is the whole reason the two exits below can report a spend
    # instead of a zero. `agent.run` gives the same list back through
    # `all_messages()` on the happy path, so both read one summer.
    with capture_run_messages() as exchange:
        try:
            result = await agent.run(
                build_prompt(context=context_text, sources=sources, question=asked),
                deps=run_deps,
                model=run_model,
            )
        except UnexpectedModelBehavior as exc:
            # The output retry budget is spent: the model either kept coming
            # back empty or kept granting permission, and the validator logged
            # which at ERROR. Neither is servable, and neither is an empty
            # string.
            answered = _answering_model(exchange, request.model, request.fallback_model)
            log.error(
                "briefing_not_served",
                request_id=request.request_id,
                tenant_id=request.tenant_id,
                shoot_id=request.shoot_id,
                model=answered,
                detail=str(exc)[:200],
            )
            return (
                Briefing(text=notice_for_an_empty_briefing(request.request_id)),
                # Reported WHOLE even though nothing was delivered: the money
                # left whether or not an answer arrived. It is the API that
                # decides this does not count against the monthly quota — a cap
                # measures value delivered, not calls attempted.
                _usage_from_messages(exchange, answered),
            )
        except Exception as exc:
            if not _every_failure_is_a_retirement(exc):
                raise
            _report_both_models_gone(request)
            raise ModelWithdrawn(
                WITHDRAWN_NOTICE, retired=request.model, substitute=request.fallback_model
            ) from exc

    messages = result.all_messages()
    answered = _answering_model(messages, request.model, request.fallback_model)
    if answered != request.model:
        _report_a_live_retirement(request.model, answered)
    return result.output, _usage_from_messages(messages, answered)


def _model_for(served: str, fallback: str, gateway=None, byok=None) -> Model:
    """The two models, wired for a live retirement.

    ``aerset_agent.provider`` is lane 89b's: it owns how a model NAME becomes a
    ``Model`` (Gemini through its OpenAI-compatible endpoint, dossier §1.2 and
    §2 variant A), because the chat needs exactly the same thing and two
    builders would be two provider configurations. What is NOT delegated is the
    ``FallbackModel``: the reserve, its predicate and the billed name are this
    path's decision and the whole of the retirement rule.

    **When the reserve IS the model being served there is no reserve at all**,
    and that is not an optimisation: a second identical call would 404 again,
    cost a round trip and answer the same thing. The exit is then
    ``ModelWithdrawn``, which is what the caller gets from ``agent.run``.
    """
    module = import_module("aerset_agent.provider")
    kwargs = {"gateway": gateway} if gateway is not None else {}
    if byok is not None:
        kwargs["byok"] = byok
    primary = module.model_for(served, **kwargs)
    if not fallback or fallback == served:
        return primary
    return fallback_over_retirement(primary, module.model_for(fallback, **kwargs))


def _every_failure_is_a_retirement(exc: BaseException) -> bool:
    """Both rungs gone, and nothing else mistaken for it.

    ``FallbackModel`` raises a group holding one exception per model it tried,
    so «both are retired» is «every one of them is a 404» and an outage mixed in
    keeps travelling as itself — the ``ObjetoAusente`` rule: a provider having a
    bad minute is still an error.
    """
    if is_a_live_retirement(exc):
        return True
    inner = getattr(exc, "exceptions", None)
    return bool(inner) and all(_every_failure_is_a_retirement(e) for e in inner)


def _report_both_models_gone(request: BriefingRequest) -> None:
    """The retirement line for the case nobody was served."""
    log.error(
        "model_retired_live",
        surface=SURFACE,
        retired=request.model,
        substitute=request.fallback_model or None,
        served=False,
        already_written=request.model in RETIRED_MODELS,
        hint="añade el modelo a RETIRED_MODELS con su fecha (aerset_domain/model_eligibility.py)",
    )
