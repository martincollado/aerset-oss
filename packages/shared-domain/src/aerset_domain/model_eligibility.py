# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which Gemini model can be CHOSEN, and which one is used in the end (issue #99).

`costs.py` says what each model costs. This says which ones can be put in front
of a person in the panel, and how a choice that no longer holds is resolved. They
are two different questions and that is why they are two files: there is not a
single price here, and not a single product decision there.

## Why a list of ELIGIBLE models exists and the whole price table will not do

Four exclusions, and each one avoids a concrete failure this repository has
already paid for or written down:

1. **Aliases cannot be chosen.** `gemini-flash-latest` resolved to 2.5 Flash when
   the price table was written and to 3.6 Flash on 2026-08-01 — 5x the input and
   3x the output, **with no deployment, no error and no line of log**, with every
   margin calculated in between wrong by ~26x and looking fine. They are in
   `MODEL_PRICES` so that a stray one is priced honestly, and `CLAUDE.md` says
   they are not a supported value. A dropdown that offered them would plant that
   mine again, and now **with one click and no deployment**, which is worse than
   before.
2. **A model with no known price cannot be chosen.** `price_for` prices the
   unknown at the fallback —the dearest known, on purpose— so `/analitica`'s cost
   per action would still come out, but it would be a number that is not one. A
   panel showing a false figure is worse than one not showing it.
3. **An UNVERIFIED price cannot either.** `PRICES_UNVERIFIED` is the list of what
   this repository cannot assert, and `gemini-2.5-flash-image` is there for a
   reason that bites right here: Google bills it PER IMAGE and this table only
   knows how to express per token. Choosing it would price every frame in the
   wrong unit.
4. **A model the provider no longer SERVES cannot either.** See `RETIRED_MODELS`:
   the dropdown was offering three closed doors, and the check against Gemini that
   #99 does on save **cannot see it**.
5. **A model priced ONLY for the bench cannot either.** See `BENCH_ONLY_MODELS`:
   the OpenAI rows exist so a benchmark report carries an honest euro, and the
   product cannot serve them — its provider seam, retirement detection and
   OCR/image paths are Gemini-only.

## And the classification by surface is DERIVED, with its net underneath

An image model in the assistant is not a pricing error, it is a 400 from the
provider. The family is deduced from the name (`-image`, `embedding`) so that a
new model in the price table shows up only in the dropdown it belongs to — but
the deduction is a Google convention, not a contract, so `test_eligible_models.py`
pins the exact list that comes out today. If Google changes how it names its
models, what breaks is a test and not a screen.

## And the retirement that is discovered LIVE

`RETIRED_MODELS` is a photograph, so it can only describe what somebody has
already measured and written. Whatever Google retires tomorrow answers 404 in
somebody's request, and that is caught by `call_or_fall_back`, at the end of this
module: it retries ONCE with the plan's reserve, logs `model_retired_live` at
ERROR and serves the substitute's answer. They are two layers of the same decision
and neither replaces the other — the list closes the door before calling anybody,
the other can only act after paying the 404.

## What this module does NOT decide

It does not decide which model each plan uses — that is `entitlements.PLAN_MODELS`,
which is the only thing the API obeys — nor where a panel choice is stored, which
is the `model_choices` table (migration 0075). Here there is only the frontier of
what is eligible and the resolution, which have to be the same in the three
applications: if the panel offered something the API rejects, saving would look
like it worked and would change nothing.
"""

import importlib.util
from collections.abc import Awaitable, Callable

import structlog

from aerset_domain.costs import MODEL_PRICES, PRICES_UNVERIFIED, VOICE_PRICES
from aerset_domain.errors import ModelWithdrawn
from aerset_domain.gemini_sdk import gemini_client

log = structlog.get_logger()

#: The three things that call a model, with the name that is read in the panel.
#: The keys are the ones that travel to the database and the ones the API names;
#: the value is copy and only copy.
#:
#: They are the three of issue #99 and there is no fourth one by accident: the
#: corpus embedding is deliberately NOT here. Changing it forces a re-embed of the
#: 2.225 chunks (the dimension is nailed into migration 0003), so it is not a
#: switch, it is a data migration — and offering it in a dropdown would be
#: promising it can be changed without deploying when it cannot.
SURFACES: dict[str, str] = {
    "asistente": "Asistente normativo",
    "ocr": "OCR de documentos",
    "storyboard": "Bocetos de storyboard",
    # The premium voice of «Rodando» (#341, wave D): the alerts and reports, and the
    # spoken answers of the push-to-talk. Two surfaces so each can be tuned on its
    # own from `/modelos`. Since 2026-10-01 both are `eleven_v4` on the top two plans
    # (the answers were `eleven_v4_turbo`; the owner heard the difference and 1,2 s is
    # acceptable for an answer); Piloto keeps `eleven_flash_v2_5` on both.
    "voice_alerts": "Voz de los avisos (Rodando)",
    "voice_answers": "Voz de las respuestas (Rodando)",
    # The pre-flight video of «Rodando» (#370): a Gemini model that reads VIDEO.
    # Gemini only — no other provider has a seam for it (`SURFACES_A_PROVIDER_CAN_SERVE`).
    "preflight_video": "Lectura del vídeo antes de despegar (Rodando)",
}

#: The surfaces a TEXT-TO-SPEECH model serves. Their eligible models come from
#: `costs.VOICE_PRICES`, priced per character, and never from `MODEL_PRICES`: a
#: language model cannot speak and a voice model cannot answer a question.
VOICE_SURFACES: frozenset[str] = frozenset({"voice_alerts", "voice_answers"})


def is_alias(model: str) -> bool:
    """Is it a name that MOVES under your feet?

    The signal is the suffix and not a hand-written list, so that a new alias in
    the price table stays out without anybody having to remember. It is also what
    `main.py` already checks at startup, with the same four letters: two places,
    one rule.
    """
    return model.endswith("-latest")


def _is_image_model(model: str) -> bool:
    """Gemini names its image models with a `-image` SUFFIX (`gemini-3.1-flash-
    lite-image`); OpenAI with a `gpt-image-` PREFIX (`gpt-image-2`,
    `gpt-image-2.5-flare`). Both are the storyboard's surface and neither can be
    the assistant's."""
    return model.endswith("-image") or model.startswith("gpt-image-")


def _is_embeddings_model(model: str) -> bool:
    return "embedding" in model


def _is_priceable(model: str) -> bool:
    """Can an honest number be put beside a call of its own?"""
    return model in MODEL_PRICES and model not in PRICES_UNVERIFIED


#: Models the PROVIDER no longer serves, with the date and the reason for each.
#:
#: They stay in `MODEL_PRICES` and they have to: an old `usage_events` row is
#: priced by the model that served it, and taking them out of the price table
#: would price July's spend at the fallback —the dearest known— and `/analitica`
#: would give a number that is not one. **Retired and untariffed are NOT the same
#: thing**: the first means it can no longer be chosen, the second that what it
#: cost can no longer be counted.
#:
#: ## Why it is a written list and not a check
#:
#: Because the check there is DOES NOT SEE THEM, and that was measured before
#: anything was written. `_warn_if_missing` (#99's guard, on save) calls
#: `models.get`, and on 2026-08-17, with this environment's key, `models.get`
#: answers **200 with its `displayName`** for all three. What answers the truth is
#: a GENERATION call: `generateContent` gives **404 NOT_FOUND — «This model … is
#: no longer available to new users»** on all three, and 200 on the five controls
#: of the same pass (3.7 Flash, 3.6 Flash, 3.5 Flash, 3.5 Flash-Lite, 3.1
#: Flash-Lite). So the model EXISTS in the provider's catalogue and cannot be
#: USED — two different questions with two different answers.
#:
#: The guard is not switched to `generateContent`: it would spend a real
#: generation every time somebody saves, and this list closes the door before
#: asking the provider anything. What does need to be known is that the guard is
#: blind to this shape of retirement, and that is why it is written here and not
#: in a commit.
#:
#: ## What it fixes, in both halves
#:
#: Offering a dead model in a dropdown is `DESIGN.md`'s rule the wrong way round
#: —a CTA to a closed door—, and choosing it left the assistant answering 404
#: until somebody looked at it. With the model here, `eligible_models` stops
#: offering it AND `resolve_choice` discards an already stored row pointing at it,
#: with `modelo_elegido_descartado` at ERROR and falling back to the code's model.
#:
#: **What this list CANNOT cover is TOMORROW's retirement**, and that half is no
#: longer unattended: a model Google retires and that nobody writes here keeps
#: answering 404 live, and what catches it is `call_or_fall_back` at the end of
#: this module. Both layers stay and do different things — this one is the
#: photograph and closes the door BEFORE calling anybody (the dropdown does not
#: offer it and `resolve_choice` discards a row pointing at it); that one is the
#: live turn and can only act AFTER the 404, paying one extra call. Writing here
#: what that one discovers is what returns the case to the cheap path, and
#: `model_retired_live` at ERROR is the only thing that warns it is time to.
#:
#: Measured on 2026-08-17 against `generativelanguage.googleapis.com/v1beta` with
#: the local key. Google's retirement is «for new users», so a different key could
#: answer something else; the safe side is the same either way, because what is
#: retired is the OFFER and not the tariff.
RETIRED_MODELS: dict[str, str] = {
    "gemini-2.5-flash-lite": (
        "2026-08-17 · 404 NOT_FOUND en generateContent, «no longer available to new "
        "users». Encontrado por el banco de la #230: contestó 404 en los 32 casos."
    ),
    "gemini-2.5-flash": (
        "2026-08-17 · 404 NOT_FOUND en generateContent, «no longer available to new "
        "users». Misma retirada de la familia 2.5, medida en la misma pasada."
    ),
    "gemini-2.5-pro": (
        "2026-08-17 · 404 NOT_FOUND en generateContent, «no longer available to new "
        "users». Misma retirada de la familia 2.5, medida en la misma pasada."
    ),
}


def _is_retired(model: str) -> bool:
    """Is the provider still serving it? See `RETIRED_MODELS`."""
    return model in RETIRED_MODELS


#: Which provider a name belongs to, and which surfaces that provider can SERVE.
#:
#: Since 2026-09-19 (#272) the product has TWO providers, by the owner's
#: decision («no quiero cambiar el proveedor: quiero usar los 2 y lo mejor de
#: cada uno»), and the border is per SURFACE and not per model: the assistant
#: has a provider seam (`apps/agent/provider.py::model_for`, one name into one
#: `Model`, Gemini or OpenAI), while the OCR (`documents/extract.py`) and the
#: storyboard (`imagegen.py`) call `google-genai` directly and have no seam at
#: all — a plan pointed at an OpenAI model on those two would never reach the
#: provider. So `eligible_models` asks this table, and a provider that gains a
#: seam on a surface gains the surface HERE, in one line and with its date.
#:
#: The provider is read from the PREFIX: OpenAI names every model `gpt-…` and
#: Google every model `gemini-…`. A third vendor is a third prefix and a third
#: row here, never a guess.
PROVIDER_GEMINI = "gemini"
PROVIDER_OPENAI = "openai"
#: The third provider, since 2026-10-01 (#341, wave D): ElevenLabs names every
#: model `eleven_…` and serves only the two voice surfaces.
PROVIDER_ELEVENLABS = "elevenlabs"


def provider_of(model: str) -> str:
    if model.startswith("eleven_"):
        return PROVIDER_ELEVENLABS
    return PROVIDER_OPENAI if model.startswith("gpt-") else PROVIDER_GEMINI


SURFACES_A_PROVIDER_CAN_SERVE: dict[str, frozenset[str]] = {
    PROVIDER_GEMINI: frozenset(SURFACES) - VOICE_SURFACES,
    # The assistant only (#272, 2026-09-19). The three text rows of
    # `MODEL_PRICES` are choosable from `/modelos` for that surface and for no
    # other; the image rows stay priced for `scripts/eval_sketch.py` and
    # choosable nowhere (`BENCH_ONLY_MODELS`).
    PROVIDER_OPENAI: frozenset({"asistente"}),
    PROVIDER_ELEVENLABS: VOICE_SURFACES,
}


#: Models that are in `MODEL_PRICES` ONLY so a bench can carry an honest euro,
#: because NO surface can serve them.
#:
#: Since 2026-09-19 (#274) these are OpenAI's IMAGE models, priced so
#: `scripts/eval_sketch.py` can put a euro beside a frame. `_is_image_model`
#: reads their `gpt-image-` prefix, so they belong to the storyboard's family —
#: and the storyboard is a surface OpenAI cannot serve
#: (`SURFACES_A_PROVIDER_CAN_SERVE`), because `imagegen.draw` speaks
#: `google-genai` and nothing else. **That table is what keeps them out of the
#: dropdown**; this set is the LIST the sketch bench admits, written once and
#: cross-checked against the table by `test_eligible_models.py`, so a row that
#: one day gains a surface has to leave here in the same commit.
#:
#: The three TEXT rows (`gpt-5.6-terra`, `gpt-5.6-luna`, `gpt-5.4-mini`) were
#: here from 2026-09-18 to 2026-09-19 and are not any more: #272 gave the
#: assistant its seam, so they are eligible for that surface like any Gemini
#: row — priced, verified, not an alias, not retired.
BENCH_ONLY_MODELS: frozenset[str] = frozenset(
    {
        "gpt-image-2",
        "gpt-image-2.5-flare",
        "gpt-image-2.5-sunburst",
        "gpt-image-1.5",
        "gpt-image-1-mini",
    }
)


def eligible_models(surface: str) -> tuple[str, ...]:
    """The models the panel may offer for that surface.

    In the order they are written in `MODEL_PRICES`, which goes from newest to
    oldest within each family: the dropdown reads like the price table and not
    like a `sorted()` that mixes generations.
    """
    if surface not in SURFACES:
        raise KeyError(surface)
    if surface in VOICE_SURFACES:
        return tuple(model for model in VOICE_PRICES if not _is_retired(model))
    wants_image = surface == "storyboard"
    return tuple(
        model
        for model in MODEL_PRICES
        if _is_priceable(model)
        and not is_alias(model)
        and not _is_retired(model)
        and surface in SURFACES_A_PROVIDER_CAN_SERVE[provider_of(model)]
        and not _is_embeddings_model(model)
        and _is_image_model(model) == wants_image
    )


def is_eligible(surface: str, model: str) -> bool:
    return model in eligible_models(surface)


#: Why a stored choice was discarded. It travels all the way to the log because
#: «what I put in the panel was ignored» has to be searchable by its reason.
REASON_ALIAS = "es_un_alias"
REASON_NOT_ELIGIBLE = "no_es_elegible_para_esta_superficie"


def resolve_choice(surface: str, chosen: str | None, fallback: str) -> tuple[str, str | None]:
    """The model that actually gets used, and why the chosen one was discarded.

    Returns `(model, reason)`; `reason` is `None` when nothing was discarded.

    **The reserve is the CODE's value, never the dearest known**, and that is the
    important half of this function. `price_for` prices the unknown at the
    fallback because for COUNTING a spend the safe thing is to overshoot; for
    CHOOSING a model, the same would be really spending more. So a stored value
    that no longer holds —because the price table changed underneath it, which is
    the only thing that can happen to it without anybody touching it— falls back
    to the model `entitlements.py` brings written: pinned, measured, reviewed and
    in git's history.

    `chosen` at `None` is the normal case: there is no row in the panel for that
    surface and that plan, so the code rules. It is not a failure and it is not
    logged as one.
    """
    if chosen is None or chosen == fallback:
        return fallback, None
    if is_alias(chosen):
        return fallback, REASON_ALIAS
    if not is_eligible(surface, chosen):
        return fallback, REASON_NOT_ELIGIBLE
    return chosen, None


# ---------------------------------------------------------------------------
# The LIVE half: a model retired after the list above was written
# ---------------------------------------------------------------------------
#
# `RETIRED_MODELS` is a photograph, so it can only ever describe retirements
# somebody has already measured and typed. A model Google retires tomorrow keeps
# answering 404 to every request until a human notices, and the failure is at its
# worst exactly there: measured on 2026-08-19 against the local stack with the
# provider's own `ClientError`, `POST /v1/agent/chat` answered **500 text/plain,
# «Internal Server Error»**, which says our code broke when what happened is that
# a dependency stopped serving. This is the half that turns that into service.


#: HTTP status the provider uses for «this model cannot be used».
#:
#: **Measured against `generativelanguage.googleapis.com/v1beta` on 2026-08-19,
#: and the reason this is a CODE and not a phrase is that the phrase is not
#: one.** The same fact arrives with two different messages:
#:
#:   gemini-2.5-flash-lite  404 NOT_FOUND «This model models/… is no longer
#:                          available to new users. Please update your code…»
#:   gemini-inventado-9.9   404 NOT_FOUND «models/… is not found for API version
#:                          v1beta, or is not supported for generateContent.»
#:
#: Matching on «no longer available» would have missed the second and — worse —
#: would go blind the day Google rewords the first, which is precisely the day
#: this mechanism is needed. The status code is HTTP's, not the body's.
#:
#: **And OpenAI answers the SAME code, measured on 2026-09-19 (#272) against
#: `/v1/responses` with the local key**: a name that never existed
#: (`gpt-no-such-model-xyz`) and five retired ones (`gpt-4-32k`,
#: `gpt-3.5-turbo-0301`, `text-davinci-003`, `gpt-4-vision-preview`,
#: `o1-preview`) all come back **404** with `type: invalid_request_error`,
#: `code: model_not_found` and one sentence, «The model `…` does not exist or
#: you do not have access to it». So `is_a_retired_model` below and the agent's
#: `Retirement` read both providers on the status alone — the status is the
#: contract and the sentence is not, on either side.
RETIRED_MODEL_STATUS = 404


def is_a_retired_model(exc: BaseException) -> bool:
    """Did the provider answer «this model cannot be used»?

    **Typed, and never a wide `except`** — the ObjetoAusente rule: a provider
    outage is still an error and must keep travelling as one. A `ServerError`
    (5xx) is not this, a 429 is not this and a timeout is not this; only a
    `ClientError` carrying a 404 is, because that is the answer the provider
    gives about the RESOURCE it was asked for.

    **The blind spot, written because it is real:** `generateContent` can in
    principle 404 about a resource that is not the model — an expired File API
    handle, a cached-content name, a tuned model. It cannot here: the three call
    sites of this repository send inline text (`chat.py`), inline bytes
    (`documents/extract.py`) and a prompt string (`imagegen.py`), so the ONLY
    named resource in the request is the model. A fourth call site that uploads a
    file re-opens this question, and the cost of getting it wrong is bounded: one
    retry with the reserve, which fails the same way, and then the honest error.

    Returns `False` when the SDK is not installed, which is the same answer as
    «not this»: `aerset-domain` does not declare `google-genai` (see the header
    of `imagegen.py`), so the import is lazy and its absence must not degrade
    anything — a caller without the SDK never made a provider call to begin with.
    """
    try:
        from google.genai import errors
    except ImportError:  # pragma: no cover - opt-in dependency
        errors = None
    if errors is not None and isinstance(exc, errors.ClientError):
        return exc.code == RETIRED_MODEL_STATUS
    try:
        from openai import APIStatusError
    except ImportError:  # pragma: no cover - opt-in dependency
        return False
    # OpenAI's SDK raises `NotFoundError`, a subclass of `APIStatusError` with
    # `status_code == 404` — the SAME shape for a retired model and for a name
    # that never existed (measured 2026-09-19, see `RETIRED_MODEL_STATUS`). A
    # 429 or a 5xx is an `APIStatusError` too and is deliberately NOT this.
    return isinstance(exc, APIStatusError) and exc.status_code == RETIRED_MODEL_STATUS


async def gemini_model_exists(model: str, api_key: str) -> bool:
    """Is this model still served to this key?

    Domain since wave 89 lane C, next to the two layers it belongs with: the
    question «does this model exist for this provider» is the same question
    `RETIRED_MODELS` and `is_a_retired_model` answer from the other two angles,
    and the API is no longer the only application that asks it.

    Called once at start-up so that a retired model is a log line on boot instead
    of a 500 the first time somebody asks a question. Models DO get retired:
    `gemini-2.5-flash` already 404s here.

    **And what it CANNOT catch is measured, not assumed — do not "improve" it
    here.** `models.get` is BLIND to a model retired for new users: measured on
    2026-08-19 it answers 200 with the `displayName` of all three retired models.
    So this check only ever catches a name that does not exist at all. The live
    retirement is caught one layer down, by `call_or_fall_back`, after paying the
    404. That is why both layers exist and neither replaces the other.

    Any failure returns True — "I could not check" must not be reported as "the
    model is gone". A network blip at boot is far likelier than a retirement, and
    an alarm that cries wolf on every restart gets ignored on the day it is
    right.
    """
    if importlib.util.find_spec("google.genai") is None:  # pragma: no cover - opt-in dependency
        return True
    try:
        await gemini_client(api_key).aio.models.get(model=model)
    except Exception as exc:  # any SDK error shape means "not usable"
        return "NOT_FOUND" not in str(exc) and "404" not in str(exc)
    return True


async def openai_model_exists(model: str, api_key: str) -> bool:
    """`gemini_model_exists` for the other provider (#272): `models.retrieve`.

    **NOT blind the way Gemini's is, and that is measured (2026-09-19)**:
    `GET /v1/models/{id}` answers 404 `model_not_found` for a name that never
    existed and for the retired ones probed (`gpt-4-32k`, `text-davinci-003`,
    `o1-preview`), the same answer `/v1/responses` gives them — so on this
    provider the check at save time and the live turn agree. Any failure that
    is not an explicit 404 returns True, for the twin's reason: «I could not
    check» must not be reported as «the model is gone».
    """
    try:
        from openai import APIStatusError, AsyncOpenAI
    except ImportError:  # pragma: no cover - opt-in dependency
        return True
    try:
        await AsyncOpenAI(api_key=api_key, max_retries=1, timeout=15.0).models.retrieve(model)
    except APIStatusError as exc:
        return exc.status_code != RETIRED_MODEL_STATUS
    except Exception:  # a blip at boot is likelier than a retirement
        return True
    return True


#: What is served, and what has to be read, when both models are gone.
#:
#: **It may not read like the empty-turn notice of issue #230.** That one says
#: «send it again»; here sending it again cannot work until somebody changes the
#: model, so telling a person to retry is sending them round a loop that has no
#: exit. It also may not read like a refusal (`evals/bench.py::REFUSAL_FORMS`):
#: a refusal claims we looked and our sources say nothing, and here nobody
#: looked.
WITHDRAWN_NOTICE = (
    "El proveedor ha retirado el modelo con el que se atiende a este plan, así "
    "que ahora mismo esta función está sin servicio. Ya ha quedado registrado "
    "por nuestro lado; escríbenos a soporte si te bloquea."
)


async def call_or_fall_back[T](
    attempt: Callable[[str], Awaitable[T]],
    *,
    model: str,
    fallback: str | None,
    surface: str,
) -> tuple[T, str]:
    """Run `attempt(model)`, and on a live retirement retry ONCE with `fallback`.

    Returns `(result, the model that answered)`. **That second half is the point
    and not a convenience**: `record_usage` prices a row by the model it is
    given, so a caller that kept billing the name it asked for would charge the
    dead model's tariff for the substitute's tokens. Everything downstream —
    the usage row, `storyboard_frames.sketch_model`, `ChatTurn.model` — takes
    the returned name.

    ## Why ONE retry and why the reserve

    The reserve is `entitlements.PLAN_MODELS` through `model_for`, i.e. what the
    code brings written for this plan and this surface: pinned, measured,
    reviewed and in git's history. Never «the dearest known», which is what
    `costs.price_for` falls back to — for COUNTING a spend, overshooting is the
    safe direction; for CHOOSING a model it is real money.

    **When the reserve IS the model being served there is no retry at all**, and
    that is not an optimisation: a second identical call would 404 again, cost a
    round trip and answer the same thing. Measured on 2026-08-19: all four plans
    carry the same three models in `PLAN_MODELS`, so today the served model
    differs from the reserve ONLY where somebody chose another one in the panel.
    That is the whole population this can rescue, and it says so out loud rather
    than pretending the cover is wider.

    ## What is NOT caught here

    A failure of the substitute that is not a retirement — an outage, a 429 —
    travels as itself. The retirement is still logged, because it happened and it
    still has to be written into `RETIRED_MODELS`.
    """
    try:
        return await attempt(model), model
    except Exception as first:
        if not is_a_retired_model(first):
            raise
        substitute = fallback if fallback and fallback != model else None
        if substitute is None:
            _report_a_live_retirement(surface, model, None, served=False)
            raise ModelWithdrawn(WITHDRAWN_NOTICE, retired=model) from first
        try:
            answer = await attempt(substitute)
        except Exception as second:
            _report_a_live_retirement(surface, model, substitute, served=False)
            if is_a_retired_model(second):
                raise ModelWithdrawn(
                    WITHDRAWN_NOTICE, retired=model, substitute=substitute
                ) from second
            raise
        _report_a_live_retirement(surface, model, substitute, served=True)
        return answer, substitute


def _report_a_live_retirement(
    surface: str, retired: str, substitute: str | None, *, served: bool
) -> None:
    """The one line that gets the retirement written down.

    **ERROR, always, and one event name for the three outcomes.** ERROR because
    the action somebody has to take is the same in all three — add `retired` to
    `RETIRED_MODELS` with its date — and because the degraded case has no other
    symptom: the user was served, so nothing else in the system will ever
    mention it. One name so a single search finds every live retirement instead
    of two searches finding two halves of one fact; `served` is what tells them
    apart.

    `already_written` is not a mistake in the caller's favour: reaching here with
    the model already in the list means it got past `resolve_choice`, which is a bug in
    the read path and not a new retirement.
    """
    log.error(
        "model_retired_live",
        surface=surface,
        retired=retired,
        substitute=substitute,
        served=served,
        already_written=retired in RETIRED_MODELS,
        hint="añade el modelo a RETIRED_MODELS con su fecha (aerset_domain/model_eligibility.py)",
    )
