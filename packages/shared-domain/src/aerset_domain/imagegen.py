# SPDX-License-Identifier: AGPL-3.0-or-later
"""Drawing an image with Nano Banana.

Same split as `documents/extract.py`: this module talks to the model and returns
bytes or an explanation, and whoever calls it decides what to do with that. It
never raises — a provider failure cannot take down the request of somebody who
only wanted a sketch.

## Why it lives in the domain and not in `apps/api`

It was in `aerset_api.storyboard.sketch` while the only thing that drew was
the storyboard. Since the back office generates the blog covers there are TWO
processes that need the same thing, and `apps/backoffice-api` cannot import from
`apps/api`: it does not declare it as a dependency and the repository's hard rule
runs the other way round (the domain does not import from the apps, and the apps
do not import from each other). The alternatives were copying a hundred lines
—two Gemini clients that diverge on the first fix— or moving it up here, which is
what was done.

This is still domain despite doing network I/O, for the same reason as
`embeddings.py` and `notam.py`: it does not touch the database, it knows nothing
about tenants and it has no state. It is a provider adapter, not a business rule,
and the `import` of `google.genai` is LAZY on purpose — `aerset-domain` does
not declare it as a dependency, so whoever calls `draw` has to bring it in their
own image. Without it the call returns an error, which is exactly the same path
as a provider that is down.

## What was learned by calling for real (2026-08-05)

- **It fails transiently.** The very first test call returned
  `UNAVAILABLE: This model is currently experiencing high demand`. That is why
  the failure is a return value with a reason and why the quota is charged
  AFTERWARDS: docking somebody a sketch they never saw is the fastest way to
  make them stop trusting the counter.
- **It returns `image/jpeg`**, not PNG, even though nothing is asked about it.
  The type is read from the response and stored as it comes; taking it for
  granted would serve the file with the wrong header.
- **The response may carry text AND image**, or only text if the model refuses.
  The parts have to be walked, and the first one must not be assumed to be the
  image.
- **1484 output tokens** for a 1376x768 frame, 32% more than the «per image»
  price in Google's table. It is priced by what the response reports, not by the
  brochure.
"""

from dataclasses import dataclass

import structlog

from aerset_domain.ai_gateway import GatewayCost, GatewayRoute, cost_of_sdk_response
from aerset_domain.costs import TokenUsage, usage_from_gemini
from aerset_domain.errors import ModelWithdrawn
from aerset_domain.model_eligibility import call_or_fall_back

log = structlog.get_logger()

#: The name this surface has in `PLAN_MODELS`, in `model_choices` and in the log
#: line of a live retirement. One place, so the three cannot drift apart.
SURFACE = "storyboard"


@dataclass(frozen=True)
class Sketch:
    """The image, or the reason why there is no image."""

    image: bytes | None
    content_type: str | None
    usage: TokenUsage | None
    #: Present only when `image` is None. It goes as-is to whoever asked for it.
    error: str | None = None
    #: Which model ACTUALLY drew it, which is not always the one that was asked
    #: for: a live retirement falls back to the plan's reserve (issue #230).
    #: Whoever prices and whoever writes `storyboard_frames.sketch_model` have to
    #: use this and not the name they sent, or the row would say a dead model
    #: drew it.
    model: str = ""
    #: The provider retired the model AND its reserve. It is a different fact
    #: from «it is not available right now»: retrying does not fix it, so the
    #: caller can answer 503 instead of inviting another click.
    withdrawn: bool = False
    #: What the AI gateway said the call cost (None on the direct backend).
    gateway_cost: GatewayCost | None = None

    @property
    def ok(self) -> bool:
        return self.image is not None


async def draw(
    prompt: str,
    *,
    api_key: str,
    model: str,
    fallback_model: str | None = None,
    gateway: GatewayRoute | None = None,
) -> Sketch:
    """Ask for the image. It never raises.

    `fallback_model` is what it falls back to if the provider answers that
    `model` is retired: ONE retry, and the response comes from the substitute.
    Without it —the back office's case, which draws blog covers with the
    constant in the code and not with any plan's model— there is no second rung
    and all the mechanism adds is the shout: `model_retired_live` at ERROR.
    """
    if not api_key and gateway is None:
        return Sketch(
            None, None, None, error="La generación de imágenes no está configurada", model=model
        )

    try:
        from aerset_domain.gemini_sdk import gemini_client

        client = gemini_client(api_key, gateway=gateway)
        resp, model = await call_or_fall_back(
            lambda name: client.aio.models.generate_content(
                model=gateway.model(name) if gateway else name, contents=[prompt]
            ),
            model=model,
            fallback=fallback_model,
            surface=SURFACE,
        )
    except ModelWithdrawn as exc:
        return Sketch(None, None, None, error=str(exc), model=model, withdrawn=True)
    except Exception as exc:
        log.warning("sketch_failed", model=model, error=str(exc)[:200])
        return Sketch(
            None,
            None,
            None,
            error="El generador no está disponible ahora mismo. Vuelve a intentarlo.",
            model=model,
        )

    # Walk the parts: text may come before the image, or only text if the model
    # refuses to draw what it was asked for.
    imagen: bytes | None = None
    tipo: str | None = None
    motivo: str | None = None
    for candidato in resp.candidates or []:
        for parte in getattr(candidato.content, "parts", None) or []:
            datos = getattr(parte, "inline_data", None)
            if datos is not None and getattr(datos, "data", None):
                imagen = datos.data
                tipo = getattr(datos, "mime_type", None) or "image/jpeg"
            elif getattr(parte, "text", None):
                motivo = parte.text

    # The reader of `usage_metadata` is `costs.py`'s and not a local copy. There
    # was one here, justified by their being two modules that did not know each
    # other; now they are neighbours, and the copy had been left without
    # `costs`'s defence against a field the SDK returns with another type. What
    # must NOT be lost is counting `thoughts_token_count`, billed as output.
    usage = usage_from_gemini(resp.usage_metadata)
    if imagen is None:
        # No image but text: the model answered something instead of drawing.
        # Its explanation is logged, which is what makes it possible to
        # understand why a particular description never comes out.
        log.warning("sketch_no_image", model=model, reason=(motivo or "")[:200])
        return Sketch(
            None, None, usage, error="El generador no devolvió ninguna imagen", model=model
        )

    cost = cost_of_sdk_response(resp) if gateway else None
    return Sketch(imagen, tipo, usage, model=model, gateway_cost=cost)
