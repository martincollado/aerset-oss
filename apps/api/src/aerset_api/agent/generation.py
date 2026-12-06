# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answer generation.

The generator explains and cites; it never decides what paperwork a flight
needs. That is the deterministic engine's job and it has already run — its
verdict arrives as part of the prompt, framed as settled fact the model must not
contradict. The model's freedom is limited to explaining the how, grounded only
in the retrieved corpus sources.

And since issue #223 the prompt forbids the other half explicitly: the model may
never GRANT permission. Explaining what the engine decided is our job; saying
that a flight "is legal" or "is allowed" is a verdict only the authority signs.
So the rules spell out the destination form — name the regime and who demands
it, cite source AND vintage, call an absence in the corpus a gap ("no consta en
nuestras fuentes") rather than an absence in the world, and send any operational
decision to the authority before the flight. Grounding alone did not cover this:
a model can ground a sentence in a real source and still phrase the conclusion
as a permission.

Two backends behind one interface:
  stub    deterministic, no key, no network. Produces an honest placeholder that
          still surfaces the deterministic requirements and cites the retrieved
          sources, so the endpoint and the UI work before the key exists.
  gemini  Gemini Flash via google-genai (lazy import; needs GEMINI_API_KEY).
"""

import importlib.util
from dataclasses import dataclass
from typing import Protocol

from aerset_api.agent.chat import SURFACE
from aerset_api.agent.retrieval import RetrievedChunk
from aerset_api.agent.tracing import Tracing, traced
from aerset_domain.costs import TokenUsage, usage_from_gemini
from aerset_domain.gemini_sdk import gemini_client
from aerset_domain.model_eligibility import call_or_fall_back

# Re-export, wave 89 lane C: `gemini_model_exists` went down to
# `aerset_domain.model_eligibility`, where `RETIRED_MODELS`, `is_a_retired_model`
# and `call_or_fall_back` already live — it is the same question («does this model
# exist for this provider») asked from a fourth angle, and the API is no longer the
# only application that asks it. `main.py` still imports it from HERE and is the
# only importer left (measured over the tree on 2026-09-17). Goes away in wave 90.
from aerset_domain.model_eligibility import gemini_model_exists as gemini_model_exists

SYSTEM_PROMPT = """\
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
{citation_rule}
- Responde en español, directo y conciso. Sin rodeos comerciales.
- Para cualquier decisión operativa —volar o no volar, presentar o no un \
trámite— remite a verificar con la autoridad competente (AESA, ENAIRE o el \
órgano gestor del espacio) antes del vuelo.
- Cierra recordando que esto NO es asesoramiento legal y que el operador es el \
responsable de verificar la normativa vigente.
"""

#: With the source list on screen: they are numbered and the reader can follow them.
_CITE_NUMBERED = "- Cita cada afirmación con el número de fuente entre corchetes, p. ej. [2]."

#: Without a source list: numbering is FORBIDDEN.
#:
#: Dropping the list and leaving the prompt as it was produces a text peppered
#: with [1] and [3] that point nowhere. That is not "cleaner", it is an answer
#: that reads as truncated — the reader looks for the sources, does not find
#: them, and concludes something is broken. The grounding rule does NOT change:
#: the model still cannot assert what the sources do not say; the only thing
#: that changes is whether the citation apparatus is shown.
_CITE_WITHOUT_NUMBERS = (
    "- NO uses números de fuente ni corchetes como [1]: al lector no se le está "
    "mostrando la lista de fuentes y quedarían colgando. Si necesitas atribuir "
    "algo, nómbralo en la frase (por ejemplo «según el Real Decreto 517/2024»)."
)


def system_prompt(*, show_citations: bool) -> str:
    return SYSTEM_PROMPT.format(
        citation_rule=_CITE_NUMBERED if show_citations else _CITE_WITHOUT_NUMBERS
    )


@dataclass(frozen=True)
class GeneratedAnswer:
    text: str
    backend: str


class Generator(Protocol):
    name: str

    async def generate(
        self, *, context: str, sources: list[RetrievedChunk], question: str
    ) -> str: ...


def _format_sources(sources: list[RetrievedChunk]) -> str:
    if not sources:
        return "(no hay fuentes en el corpus todavía)"
    lines = []
    for i, s in enumerate(sources, start=1):
        tag = " · ".join(x for x in (s.source, s.doc_type, s.vintage) if x)
        lines.append(f"[{i}] {s.title} ({tag})\n{s.content}")
    return "\n\n".join(lines)


def build_prompt(*, context: str, sources: list[RetrievedChunk], question: str) -> str:
    return (
        f"CONTEXTO DEL VUELO (determinado por el motor, no lo contradigas):\n{context}\n\n"
        f"FUENTES:\n{_format_sources(sources)}\n\n"
        f"PREGUNTA DEL OPERADOR:\n{question}"
    )


class StubGenerator:
    """No key, no network: echoes the deterministic context and lists the
    sources it *would* ground an answer in, honestly labelled as a placeholder."""

    name = "stub"
    #: The stub calls no model, so it costs nothing — and says so explicitly
    #: rather than leaving the attribute missing for the caller to guess at.
    last_usage = TokenUsage()

    async def generate(self, *, context: str, sources: list[RetrievedChunk], question: str) -> str:
        cited = (
            "\n".join(f"[{i}] {s.title}" for i, s in enumerate(sources, start=1))
            if sources
            else "El corpus normativo aún no tiene documentos cargados."
        )
        return (
            "· Respuesta preliminar (generador sin conectar; se activará al "
            "configurar el modelo).\n\n"
            f"Según el motor de la plataforma, para este vuelo:\n{context}\n\n"
            f"Fuentes que se usarían para explicar el cómo:\n{cited}\n\n"
            "Esto no es asesoramiento legal; el operador es responsable de "
            "verificar la normativa vigente."
        )


class GeminiGenerator:
    """Gemini Flash via google-genai. Lazy import so the API needs the package
    only when this backend is selected."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        fallback_model: str | None = None,
        show_citations: bool = True,
        tracing: Tracing | None = None,
    ) -> None:
        #: Token usage of the most recent call, so the caller can price it. A
        #: generator is constructed per request, so there is no cross-request
        #: bleed — but it is still read immediately after `generate`, never later.
        self.last_usage = TokenUsage()
        #: The model that ACTUALLY answered, which is not always the one asked
        #: for: a live retirement falls back to the plan's reserve. Read next to
        #: `last_usage` and for the same reason — `record_usage` prices a row by
        #: the model it is given, and billing the dead one would put the wrong
        #: tariff on the substitute's tokens.
        self.last_model = model
        #: It decides the prompt, not only the answer: with no source list on
        #: screen the model has to stop numbering, or the text ends up peppered
        #: with brackets that point nowhere.
        self._system = system_prompt(show_citations=show_citations)
        if importlib.util.find_spec("google.genai") is None:  # pragma: no cover - opt-in dependency
            raise RuntimeError("GENERATION_BACKEND=gemini needs google-genai installed")
        if not api_key:
            raise ValueError("GENERATION_BACKEND=gemini needs GEMINI_API_KEY")
        # `traced` returns the client untouched when tracing is off or LangSmith
        # is unusable, so there is no second code path to keep in step: this is
        # always the client, traced or not.
        self._client = traced(
            gemini_client(api_key),
            surface="answer",
            model=model,
            tracing=tracing or Tracing(),
        )
        self._model = model
        self._fallback = fallback_model

    async def generate(self, *, context: str, sources: list[RetrievedChunk], question: str) -> str:
        prompt = build_prompt(context=context, sources=sources, question=question)
        # One retry with the plan's reserve if the provider says this model has
        # been retired (issue #230, live half). Same mechanism as the chat loop;
        # here there is a single call, so the whole of it is the attempt.
        resp, self.last_model = await call_or_fall_back(
            lambda name: self._client.aio.models.generate_content(
                model=name,
                contents=prompt,
                config={"system_instruction": self._system, "temperature": 0.2},
            ),
            model=self._model,
            fallback=self._fallback,
            surface=SURFACE,
        )
        # Stashed rather than returned, so the signature the Protocol declares
        # and both backends share stays a plain string. The caller reads it right
        # after the await; nothing else touches this instance in between, because
        # a generator is built per request.
        self.last_usage = usage_from_gemini(resp.usage_metadata)
        return resp.text or ""


def choose_backend(configured: str, *, corpus_loaded: bool) -> str:
    """Which generator actually runs, which is not always the configured one.

    **An empty corpus downgrades any backend to `stub`.** The grounding rule —
    assert only what the sources say — lives in the system prompt, and a prompt
    is a request, not a limit. Measured against the real state of stg and pro
    (no corpus ingested, the engine's verdict present) over four questions, the
    model refused twice and invented twice: an insurance obligation attributed
    to "Reglamento UE 2019/947", which says no such thing, and weight bands for
    subcategory A2 that are wrong. Both came with the legal disclaimer attached,
    which is the worst possible packaging for a fabrication — it reads as care,
    to a reader who is about to fly.

    The stub cannot lie: it repeats the deterministic verdict and says the
    corpus is empty. So while there is nothing to cite, the stub IS the correct
    answer — and the day a corpus is ingested the agent turns itself on with no
    configuration change.

    Pure on purpose: this is the rule, and a rule that can only be exercised by
    standing up a database is a rule nobody re-checks.
    """
    return configured if corpus_loaded else "stub"


def get_generator(
    backend: str,
    *,
    gemini_api_key: str = "",
    gemini_model: str = "",
    gemini_fallback_model: str | None = None,
    show_citations: bool = True,
    tracing: Tracing | None = None,
) -> Generator:
    match backend:
        case "stub":
            return StubGenerator()
        case "gemini":
            return GeminiGenerator(
                gemini_api_key,
                gemini_model,
                fallback_model=gemini_fallback_model,
                show_citations=show_citations,
                tracing=tracing,
            )
        case _:
            raise ValueError(f"Unknown GENERATION_BACKEND: {backend!r}")
