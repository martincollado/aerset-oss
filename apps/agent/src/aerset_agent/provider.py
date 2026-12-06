# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which model answers a turn, and what happens when the provider retired it.

**The module is `provider.py` and NOT `model.py`, and the rename is a measurement.**
`packages/shared-domain/tests/test_prose_citations.py` indexes the tree by file
STEM and crosses every backticked citation in prose against it, so a module whose
stem is `model` turns `` `model.__name__` `` in `aerset_domain/messages/shapes.py`
— an attribute of a local variable, never a module — into an accusation. The fix
is not an exception in that guard (a list that grows to hide false positives is a
list somebody ends up silencing) and not rewriting somebody else's prose to fit:
it is a name that does not collide, and `provider` says what is inside better
than `model` did.

**The agent does not choose a model.** The plan does, from the panel and with no
deploy (issue #99, migration 0075): `served_model_for` resolves it in the API and
it travels in `TurnRequest.model`, with the code's own reserve in
`.fallback_model`. There is no second table of models here and there must not be
— two places that answer «which model serves this plan» is how a turn gets billed
against a tariff nobody chose.

## The live retirement, by CODE and never by the sentence

`model_eligibility.RETIRED_MODELS` is a photograph of retirements somebody
measured; a model Google retires tomorrow answers 404 to every turn until a human
writes it down. The distinguisher is the STATUS CODE and not the wording:
measured on 2026-08-19, the same fact arrives as «no longer available to new
users» for one model and «is not found for API version v1beta» for another, so a
match on the phrase would miss the second and go blind the day Google rewrites
the first — which is the day this is needed.

Under Pydantic AI the provider's `ClientError` is already mapped to
`ModelHTTPError` by `models/google.py::_map_api_error`, so the predicate is
`isinstance(exc, ModelHTTPError) and exc.status_code == 404` — the same question
`is_a_retired_model` asks of the raw SDK error, asked one layer up.

## What `FallbackModel` gives and what it does NOT

It gives the retry and it gives the accounting for free: `ModelResponse.model_name`
carries the model that ANSWERED, so a substituted turn is priced with the
substitute's tariff without anybody remembering to reassign anything. That is the
half `call_or_fall_back` had to do by hand (`self._model = answered_with`).

What it does not give is the LOG LINE. `model_retired_live` at ERROR is the only
trace a degraded turn leaves — the user was served, so nothing else in the system
will ever mention it — so the fallback predicate is a recorder as well as a
predicate. It is measured that `fallback_on` is called once per failing model,
including the last one, which is what lets the same recorder answer both «it fell
back» and «there was no second rung».

**`_report_a_live_retirement` is imported PRIVATE on purpose.** Its own docstring
is the argument: one event name for the three outcomes, «so a single search finds
every live retirement instead of two searches finding two halves of one fact». A
second copy of that line written here is exactly the split it forbids. Promoting
it to a public name belongs to whoever owns `aerset_domain`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import structlog
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from pydantic_ai.models import Model
from pydantic_ai.models.fallback import FallbackModel

from aerset_domain.ai_gateway import GatewayRoute
from aerset_domain.byok import ByokKeyMissing, ByokRoute
from aerset_domain.errors import ModelWithdrawn
from aerset_domain.model_eligibility import (
    PROVIDER_OPENAI,
    WITHDRAWN_NOTICE,
    _report_a_live_retirement,
    provider_of,
)

log = structlog.get_logger()

#: The name this surface has in `PLAN_MODELS`, in `model_choices` and in the log
#: line of a live retirement — and, since wave 89, the agent's name in the OTel
#: spans. Written once so the string that ties them together cannot be typed
#: differently in two of them.
SURFACE = "asistente"

#: The status the provider answers about a RESOURCE it will not serve. A 5xx is
#: not this, a 429 is not this and a timeout is not this: those are outages and
#: they must keep travelling as themselves.
RETIRED_MODEL_STATUS = 404


#: What the `fallback_on` predicate answers, per failing model.
RETIRED = "retired"
OUTAGE = "outage"


def should_fall_back(exc: BaseException) -> str | None:
    """Why the reserve gets the turn, or `None` when the error travels as itself.

    Two reasons and they are reported under two different words, because their
    remedies differ: a **retirement** (404, `RETIRED_MODEL_STATUS`, the same code
    on both providers) sends somebody to write the model into `RETIRED_MODELS`;
    an **outage** — a 5xx, a 429, or a failure that never became an HTTP status
    (`ModelAPIError` without a code: a connection refused, a read timeout the SDK
    surfaced) — sends nobody anywhere, it is the other provider doing its job.
    **Since 2026-09-20 (#272, form 4) the reserve is on the OTHER provider**, so an
    outage IS served by it; before, the rung behind a Gemini model was another
    Gemini model and a 503 on both was one outage read twice, which is why it
    used to travel as itself.

    What does NOT fall over: any other 4xx. A 400 is our request being wrong and
    would be wrong on the reserve too, and hiding it behind a second provider is
    hiding a bug.
    """
    if isinstance(exc, ModelHTTPError):
        if exc.status_code == RETIRED_MODEL_STATUS:
            return RETIRED
        if exc.status_code >= 500 or exc.status_code == 429:
            return OUTAGE
        return None
    if isinstance(exc, ModelAPIError):
        return OUTAGE
    return None


@dataclass
class Degradation:
    """What the fallback predicate saw, for one turn: which models were retired
    and which were down, in the order they were tried.

    Built per turn because the models are per turn: the plan's choice travels in
    the request, so an `Agent` reused between requests cannot carry the models
    and cannot carry this either. Called once per failing model, including the
    last — measured, which is what lets it report the «no second rung» case.
    """

    retired: list[str] = field(default_factory=list)
    outages: list[tuple[str, int | None]] = field(default_factory=list)

    def __call__(self, exc: Exception) -> bool:
        reason = should_fall_back(exc)
        name = getattr(exc, "model_name", "") or ""
        if reason == RETIRED:
            self.retired.append(name)
        elif reason == OUTAGE:
            self.outages.append((name, getattr(exc, "status_code", None)))
        return reason is not None

    @property
    def happened(self) -> bool:
        return bool(self.retired or self.outages)

    def report_served(self, *, requested: str, substitute: str) -> None:
        """The reserve answered. ERROR either way, because the degraded case has
        no other symptom — but under the word of what happened."""
        if requested in self.retired:
            _report_a_live_retirement(SURFACE, requested, substitute, served=True)
        else:
            log.error(
                "provider_outage_served_by_reserve",
                surface=SURFACE,
                requested=requested,
                substitute=substitute,
                statuses=[status for _, status in self.outages],
                hint="el proveedor servido tuvo un mal minuto; la reserva cruzada contestó",
            )

    def report_withdrawn(self, *, requested: str, substitute: str | None) -> ModelWithdrawn:
        """Both rungs gone. The 503 that deliberately does not read like the
        empty-turn notice: sending it again cannot work until somebody changes
        the model."""
        _report_a_live_retirement(SURFACE, requested, substitute, served=False)
        return ModelWithdrawn(WITHDRAWN_NOTICE, retired=requested, substitute=substitute)


def model_for(
    name: str,
    *,
    api_key: str = "",
    gateway: GatewayRoute | None = None,
    byok: ByokRoute | None = None,
) -> Model:
    """ONE model name into a `Model`. The single provider configuration.

    It exists as its own function because there are two callers and two
    reserves: the chat turn builds its `FallbackModel` here with the recorder
    that leaves the ERROR line, and the briefing builds its own with its own
    predicate (`briefing.py::fallback_over_retirement`). What must NOT be two is
    how a name becomes a model — two builders would be two provider
    configurations, and the second one is always the one nobody checks.

    `GoogleModel` over `google-genai`, which the owner accepted explicitly on
    2026-09-17 and which is what `apps/agent/pyproject.toml` brings in through
    `pydantic-ai-slim[google]`.

    The key defaults to the environment so a caller that has no opinion — the
    briefing's lazy import — does not have to carry one. It is never logged and
    never travels in a request.

    **Two providers since 2026-09-19 (#272), one seam.** A name whose prefix is
    OpenAI's (`model_eligibility.provider_of`) becomes an `OpenAIResponsesModel`
    — see `_openai_model` — and everything else a `GoogleModel`. Which names a
    plan may carry is decided one layer up, per SURFACE
    (`SURFACES_A_PROVIDER_CAN_SERVE`): this function does not ask, because the
    second place answering «may this plan use that model» is the one that
    drifts. `api_key` is the Gemini key and is not forwarded to the other branch.
    """
    if byok is not None:
        return _byok_model(name, byok)
    if _is_openai(name):
        return _openai_model(name, gateway=gateway)
    from pydantic_ai.models.google import GoogleModel
    from pydantic_ai.providers.google import GoogleProvider

    from aerset_domain.gemini_sdk import gemini_client

    # OUR client, not a provider built from the bare key: that one builds its own
    # without an API version, and `google-genai` 3 moved that default to `v1`.
    # 20 minutes is the timeout Pydantic AI pins on the clients it builds.
    if gateway is not None:
        # The studio's virtual key on the proxy's native Gemini route (aerset#610).
        return GoogleModel(
            gateway.model(name),
            provider=GoogleProvider(client=gemini_client(gateway=gateway, timeout_s=20 * 60)),
        )
    return GoogleModel(
        name,
        provider=GoogleProvider(client=gemini_client(api_key or _api_key(), timeout_s=20 * 60)),
    )


def _byok_model(name: str, byok: ByokRoute) -> Model:
    """A model paid by the STUDIO'S OWN key (#612, D5/D6): a direct call to the provider.

    Only a banked model, only with the key of its provider, and never the environment's key:
    when either is missing this raises `ByokKeyMissing`, which `build_model` does not catch
    (it catches `ProviderKeyMissing`, the one answered with the reserve and OUR key).
    """
    key = byok.key_for(name)
    if key is None:
        raise ByokKeyMissing("the model is not one the studio's own key can pay")
    secret = key.reveal()
    if _is_openai(name):
        from openai import AsyncOpenAI
        from pydantic_ai.models.openai import OpenAIResponsesModel
        from pydantic_ai.providers.openai import OpenAIProvider

        client = AsyncOpenAI(api_key=secret, max_retries=MAX_RETRIES, timeout=TIMEOUT_S)
        return OpenAIResponsesModel(name, provider=OpenAIProvider(openai_client=client))
    from pydantic_ai.models.google import GoogleModel
    from pydantic_ai.providers.google import GoogleProvider

    from aerset_domain.gemini_sdk import gemini_client

    return GoogleModel(
        name, provider=GoogleProvider(client=gemini_client(secret, timeout_s=20 * 60))
    )


def _api_key() -> str:
    """`GEMINI_API_KEY`, read at call time and never at import.

    At call time so a test that never reaches a provider does not need one, and
    so it is not a module-level value somebody can print.
    """
    import os

    return os.environ.get("GEMINI_API_KEY", "")


def _is_openai(name: str) -> bool:
    return provider_of(name) == PROVIDER_OPENAI


#: How many times the OpenAI SDK retries ONE request in a POD, and how long it
#: may wait for it. Module attributes and not constants on purpose: the bench
#: (`scripts/eval_agent.py`) overrides them for a pass, where ten retries turn a
#: rate-limited run into a slow one instead of a broken one.
#:
#: **A pod keeps them short because of the cable.** `agent_link.TIMEOUT` reads
#: the stream with a 90-second gap allowance; a turn that spent that on the
#: SDK's own back-off would be cut by the API as unreachable while the agent was
#: still retrying, and the person would read an outage that was a queue. Two
#: attempts inside one minute keeps the retry under the relay's read window.
MAX_RETRIES = 2
TIMEOUT_S = 60.0


def _openai_model(name: str, *, gateway: GatewayRoute | None = None) -> Model:
    """`OpenAIResponsesModel`: the OpenAI half of the seam (#272).

    `pydantic-ai-slim[openai]` is in `apps/agent/pyproject.toml` for this branch.
    The retirement recorder above reads `ModelHTTPError.status_code`, which
    `models/openai.py` maps the same way as `models/google.py` — and the status
    is the same 404 on both providers, measured (`RETIRED_MODEL_STATUS`), so a
    `FallbackModel` over one of these records a retirement with no branch.
    """
    from openai import AsyncOpenAI
    from pydantic_ai.models.openai import OpenAIResponsesModel
    from pydantic_ai.providers.openai import OpenAIProvider

    # The RESPONSES API and not chat completions, and that is MEASURED (2026-09-18,
    # the first paid pass): `gpt-5.6-terra` answers 400 «Function tools with
    # reasoning_effort are not supported … in /v1/chat/completions. To use
    # function tools, use /v1/responses or set reasoning_effort to 'none'» on
    # every case — these models reason by default and this agent is eleven
    # tools. Reasoning tokens land in `details["reasoning_tokens"]` either way.
    # The SDK's own client and its own retries: this service is httpx2-only
    # (`test_one_http_client.py`) and the SDK is the one place a v1 client
    # legitimately lives. It honours `retry-after` on a 429 and backs off
    # exponentially otherwise.
    if gateway is not None:
        # Through the proxy the studio's key pays and counts; the operator's OpenAI key is
        # never used. Off until the proxy registers the model (`litellm_reserve_enabled`).
        from aerset_agent.config import get_settings

        if not get_settings().litellm_reserve_enabled:
            raise ProviderKeyMissing(
                "the AI gateway has no OpenAI reserve registered (LITELLM_RESERVE_ENABLED)"
            )
        client = AsyncOpenAI(
            api_key=gateway.key,
            base_url=gateway.openai_base,
            max_retries=MAX_RETRIES,
            timeout=TIMEOUT_S,
        )
        return OpenAIResponsesModel(
            gateway.model(name), provider=OpenAIProvider(openai_client=client)
        )
    client = AsyncOpenAI(api_key=_openai_api_key(), max_retries=MAX_RETRIES, timeout=TIMEOUT_S)
    return OpenAIResponsesModel(name, provider=OpenAIProvider(openai_client=client))


class ProviderKeyMissing(RuntimeError):
    """A plan named a provider this pod holds no key for."""


def _openai_api_key() -> str:
    """`OPENAI_API_KEY`, read at call time like `_api_key` and never at import.

    The environment first — it is what the pod mounts (`secretKeyRef`) and what
    a bench exports — and `Settings` behind it, which is what reads `.env` on a
    laptop. Raises `ProviderKeyMissing` naming the variable instead of letting
    the SDK look for it: `build_model` turns that into the reserve plus an ERROR
    line, and a shell running the bench sees which variable to export.
    """
    import os

    key = os.environ.get("OPENAI_API_KEY", "")
    if not key:
        from aerset_agent.config import get_settings

        key = get_settings().openai_api_key
    if not key:
        raise ProviderKeyMissing(
            "OPENAI_API_KEY is not set: the plan names an OpenAI model and this "
            "process holds no key for that provider (secretKeyRef in the agent's "
            "Deployment; `.env` on a laptop; exported in the shell for the bench)."
        )
    return key


#: Keys reported missing by THIS process already, so the line is written once
#: and not once per turn (the shape of `tracing._warn_once`).
_reported_missing: set[str] = set()


def build_model(
    served: str,
    fallback: str | None,
    *,
    on_degradation: Degradation,
    api_key: str = "",
    gateway: GatewayRoute | None = None,
    byok: ByokRoute | None = None,
) -> Model:
    """The model for one turn, with its reserve behind it.

    **When the reserve IS the served model there is no `FallbackModel` at all**,
    and that is not an optimisation: a second identical call would 404 again,
    cost a round trip and answer the same thing. Measured on 2026-08-19, all four
    plans carry the same three models in `PLAN_MODELS`, so the served model
    differs from the reserve ONLY where somebody chose another one in the panel —
    that is the whole population this can rescue, and it says so rather than
    pretending the cover is wider.

    `api_key` defaults to the environment (`GEMINI_API_KEY`) through `model_for`,
    so the caller does not have to hold one. It is never logged and never travels
    in a request.
    """
    try:
        principal = model_for(served, api_key=api_key, gateway=gateway, byok=byok)
    except ProviderKeyMissing:
        # **A key this pod does not hold is served by the reserve, and it
        # SHOUTS** (#272). The panel can point a plan at an OpenAI model before
        # the owner has put `OPENAI_API_KEY` in the Secret — the key is optional
        # in the manifest for exactly that reason — and the person asking must
        # not read a 500 for a provisioning gap. The reserve is the code's Gemini
        # model, so it always has a key; when the reserve is ALSO missing its
        # key there is nothing to serve, and the error names the variable.
        if not fallback or fallback == served or _is_openai(fallback):
            raise
        log.error(
            "provider_key_missing",
            requested=served,
            model=fallback,
            hint="OPENAI_API_KEY en aerset-secrets; hasta entonces sirve la reserva",
        )
        return model_for(fallback, api_key=api_key, gateway=gateway, byok=byok)
    if not fallback or fallback == served:
        return principal
    try:
        reserve = model_for(fallback, api_key=api_key, gateway=gateway, byok=byok)
    except ProviderKeyMissing:
        # **The RESERVE's key is missing: serve with no second rung, and say it
        # ONCE.** Since form 4 (#272) the reserve is `gpt-5.6-terra` behind every
        # Gemini plan, and until the owner puts `OPENAI_API_KEY` in the Secret
        # this is every turn of every tenant — an ERROR per turn would be the
        # log drowning the thing it exists to show, and a 500 would be the
        # provisioning gap of a feature that has not fired taking the assistant
        # down. What is lost is exactly what the key buys: an outage at the
        # served provider travels as an error instead of being answered.
        if fallback not in _reported_missing:
            _reported_missing.add(fallback)
            log.error(
                "reserve_key_missing",
                reserve=fallback,
                served=served,
                hint="OPENAI_API_KEY en aerset-secrets; hasta entonces no hay reserva cruzada",
            )
        return principal
    return FallbackModel(principal, reserve, fallback_on=on_degradation)
