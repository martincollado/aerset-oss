# SPDX-License-Identifier: AGPL-3.0-or-later
import os
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from aerset_api.agent.generation import gemini_model_exists
from aerset_api.ai_route import AiGatewayDown, ai_gateway_down_handler, bind_app, build_keys
from aerset_api.config import get_settings
from aerset_api.contract import CONTRACT_TITLE, CONTRACT_VERSION
from aerset_api.fixed_lines import FixedLinesMiddleware
from aerset_api.routes import (
    account,
    agent,
    ai_keys,
    api_keys,
    authority_mail,
    battery_health,
    buildings,
    catalog,
    checklists,
    clients,
    contacto,
    crew,
    devices,
    documents,
    drone_briefing,
    equipment,
    extension,
    flight_context,
    flight_export,
    flight_media,
    flight_papers,
    flight_share,
    flight_stats,
    geo,
    invitations,
    job_board,
    lightwake_connection,
    lightwake_handoff,
    link,
    live,
    live_channel,
    live_socket,
    live_voice,
    locations,
    logbook,
    media,
    meta,
    notifications,
    occurrences,
    partners,
    permits,
    places,
    portfolio,
    preflight_video,
    preguntas,
    projects,
    public_regulation,
    public_rules,
    repairs,
    replay,
    scene,
    shoots,
    spots,
    stats,
    storyboard,
    studio_api,
    studio_mcp,
    studio_webhooks,
    support,
    tenant,
    traffic,
    waitlist,
)
from aerset_domain.entitlements import PLAN_MODELS
from aerset_domain.error_reporting import init_error_reporting
from aerset_domain.errors import DomainError, NotFoundError
from aerset_domain.extensions import get_extensions
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import not_found_sentence
from aerset_domain.model_eligibility import PROVIDER_GEMINI, is_alias, provider_of
from aerset_domain.observability import RequestLogMiddleware, setup_logging
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.persistence.storage import check_configuration

# ON IMPORT, not inside the `lifespan`: module-level `structlog.get_logger()` are
# lazy proxies that resolve on their first use, so it is enough for this to run
# before the first line written. Inside the lifespan it would be too late for any
# warning emitted while importing a route.
#
# Without this, structlog's default configuration applied —a coloured console—,
# which is unreadable for an aggregator: it was one of the two reasons a failure
# in production could only be investigated by reproducing it with `curl`.
_settings = get_settings()
setup_logging(
    service="api",
    environment=_settings.environment,
    level=_settings.log_level,
    fmt=_settings.log_format,
)
# Sentry, errors only, and only where the cluster sets SENTRY_DSN.
init_error_reporting()

log = structlog.get_logger()


EDITION_EXPECTED_ENV = "AERSET_EDITION_EXPECTED"


def _check_edition_is_the_one_expected() -> None:
    """Fails the start when a deployment that is meant to be Cloud came up as Community.

    An image built without `aerset_cloud` boots fine, with no billing routes, a 404 webhook and
    quotas nobody enforces: the worst failure is the silent one. A Cloud deployment declares
    `AERSET_EDITION_EXPECTED=cloud` and the process refuses to serve if the registry disagrees.
    """
    expected = os.environ.get(EDITION_EXPECTED_ENV, "").strip()
    actual = get_extensions().edition.name
    if expected and expected != actual:
        raise RuntimeError(
            f"{EDITION_EXPECTED_ENV}={expected!r} but the edition that loaded is {actual!r} "
            f"(plugins: {get_extensions().loaded or 'none'}): is `aerset_cloud` installed?"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # Before anything else: a misconfigured document store does not fail, it
    # accepts uploads and drops them. See storage.check_configuration.
    check_configuration(
        settings.storage_backend,
        gcs_bucket=settings.gcs_bucket,
        environment=settings.environment,
    )
    # An edition checks its own configuration (Cloud: Stripe's return URL).
    for check in get_extensions().startup_checks:
        check(settings.environment)
    _check_edition_is_the_one_expected()

    # The models are PINNED, never to a `*-latest` alias — the alias rolled from
    # 2.5 Flash to 3.6 Flash and multiplied the cost per answer by 26 with no
    # deploy, no error and no line of log. The price of pinning is that a
    # withdrawn model answers 404 (it already happens to gemini-2.5-flash), so it
    # is checked here: it turns that withdrawal into a noisy failure at start-up
    # instead of into a 500 the first time somebody asks something.
    #
    # It does not abort the start-up: the assistant and the OCR are accessories,
    # and bringing down the whole API —shoots, permits, weather— because Google
    # has retired a model would be trading a degraded function for an outage.
    #
    # **What is checked are the CODE's models, one per surface** (issue #99):
    # since the model is decided by the plan, there is no environment variable to
    # look at. The names `PLAN_MODELS` carries are walked, deduplicated —today
    # three for twelve cells— because they are the RESERVE: what answers when
    # there is no choice in the panel and what it falls back to when the choice
    # there stops being valid. A withdrawn reserve is the silent failure this
    # block exists to make noisy.
    #
    # **What this start-up CANNOT check, said here because it is the other side
    # of the deal**: what is chosen in the panel changes without a deploy, so it
    # never passes through here. That is checked at the moment of choosing,
    # against the provider, in `aerset_backoffice/model_choices.py`.
    if settings.generation_backend == "gemini" and settings.gemini_api_key:
        # Gemini's names only: the voice surfaces (#341, wave D) carry ElevenLabs
        # models, which Gemini has never heard of and would report as withdrawn.
        reserved = {
            model: surface
            for plan in PLAN_MODELS.values()
            for surface, model in plan.items()
            if provider_of(model) == PROVIDER_GEMINI
        }
        for model, usage in reserved.items():
            if is_alias(model):
                log.error(
                    "modelo_gemini_es_un_alias",
                    usage=usage,
                    model=model,
                    hint="clava una version concreta; ver entitlements.PLAN_MODELS",
                )
            elif not await gemini_model_exists(model, settings.gemini_api_key):
                log.error(
                    "modelo_gemini_no_disponible",
                    usage=usage,
                    model=model,
                    hint="lo han retirado o el nombre esta mal; cambia PLAN_MODELS",
                )

    # The development shortcut asked for OUTSIDE a laptop. It no longer does
    # anything —`dev_auth_bypass_active` has switched it off—, and that is exactly
    # why it has to be said: a shortcut disabled in silence is somebody believing
    # they have an open door, and above all it is the signal that something wrote
    # that value in an environment where nobody should have put it.
    if settings.dev_auth_bypass and not settings.dev_auth_bypass_active:
        log.error(
            "dev_auth_bypass_pedido_fuera_de_local",
            environment=settings.environment,
            hint="DEV_AUTH_BYPASS=true ignorado; quitalo del ConfigMap de este entorno",
        )

    engine = build_engine(settings.database_url)
    app.state.engine = engine
    app.state.session_factory = build_session_factory(engine)
    app.state.settings = settings
    app.state.gateway_keys = build_keys(settings, app.state.session_factory)
    bind_app(app)
    log.info(
        "api_started",
        ai_backend=settings.ai_backend,
        # The EFFECTIVE value, not the variable's: logging the raw one is how
        # somebody reads a `true` in the production log and spends half a morning
        # hunting a breach that does not exist.
        dev_auth_bypass=settings.dev_auth_bypass_active,
        storage_backend=settings.storage_backend,
    )
    yield
    # The live sockets first (ADR-059): each says `bye` and closes with RESTART, so
    # the devices reconnect at once to a pod that is not going away.
    closed = await live_socket.close_all()
    if closed:
        log.info("live_sockets_closed_on_shutdown", sockets=closed)
    # The one LISTEN connection (#372, ADR-059), if any stream or socket opened it.
    hub = getattr(app.state, "channel_hub", None)
    if hub is not None:
        await hub.close()
    await engine.dispose()


# The title and the version are the CONTRACT's, in one place (`contract.py`), and
# the version's major matches the `/v1` every route carries — not the release
# version, which the gitops pipeline suffixes with a `-sha`. See issue #89.
#
# `/openapi.json`, `/docs` and `/redoc` are served ONLY where they have an
# audience — a laptop. The API is internal (ADR-007), so outside `local` those
# routes are off (`openapi_url=None` disables the route; `app.openapi()` still
# works, which is what the publication script uses). This is the safe default the
# API's own domain (#87) will turn into a deliberate exposure decision.
app = FastAPI(
    title=CONTRACT_TITLE,
    version=CONTRACT_VERSION,
    lifespan=lifespan,
    openapi_url="/openapi.json" if _settings.serve_openapi else None,
    docs_url="/docs" if _settings.serve_openapi else None,
    redoc_url="/redoc" if _settings.serve_openapi else None,
)

# The one line per request. It goes BELOW the server's error handler and ABOVE
# the routing one, which is where it has to be: a `DomainError` already turned
# into a response is seen here with its code, and an unhandled exception passes
# through here —logged with its traceback— before becoming the 500.
app.add_middleware(RequestLogMiddleware)

# Our fixed lines (provenance, two classifier sentences) in the reader's language. Outside
# the request log (the last one added is the outermost), so it sees a finished response in
# which the handler has already stamped `request.state.locale`. See `fixed_lines.py` for
# what it does and when it does nothing.
app.add_middleware(FixedLinesMiddleware)


def _reader_locale(request: Request) -> Locale:
    """What language to answer THIS request in, from the edge.

    `current_principal` stamps `request.state.locale` with the language it just
    resolved from the account's column, so this costs no query and reads the
    same value the 402s were given (issue #226, appendix F5). A request that
    never reached that dependency —a public route, or one refused before the
    credential was resolved— has no stamp and gets the default, which is what the
    product answered before this existed.

    It is read here rather than passed down because of WHERE the 404 is decided:
    forty-three raise sites deep in the routes, and most of them through
    `_helpers.get_tenant_owned_or_404`, which is handed a model and not a
    language. The exception carries the stable key; this layer knows the reader.
    """
    return getattr(request.state, "locale", DEFAULT_LOCALE)


app.add_exception_handler(AiGatewayDown, ai_gateway_down_handler)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


@app.exception_handler(DomainError)
async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    detail = str(exc)
    # **The 404 is the one sentence composed HERE and not at the raise site.**
    # `NotFoundError` builds `"{resource} not found: {key}"` in its constructor —
    # an English LOG line that has been served to Spanish customers all along
    # (`Spot not found: …`), which is the copy bug appendix F5 found beside the
    # translation. `str(exc)` still says exactly that, so the log and every test
    # of a message are untouched; what the customer reads comes from the
    # catalogue, in their language, out of the `resource` key the exception has
    # carried since it was written.
    if isinstance(exc, NotFoundError):
        detail = not_found_sentence(exc.resource, exc.key, _reader_locale(request))
    content = {
        "type": "about:blank",
        "title": exc.title,
        "status": exc.status_code,
        "detail": detail,
        "instance": str(request.url.path),
    }
    # The STABLE KEY, wherever the exception carries one — which since issue #226
    # is every family of `refusals.py` and every domain family that inherits
    # `errors.Coded`. Until wave 69 it travelled no further than the log: the
    # sentence went out and the identifier stayed behind, so a client reading
    # `detail` could tell one refusal from another only by matching Spanish prose
    # — which is precisely what the key exists to stop, and stops working the day
    # the same refusal is served in English.
    #
    # The phone is what made it a problem rather than a wart. `apps/mobile`'s
    # recorder has to decide whether offering «Reintentar» is honest, and that is
    # a question about WHICH refusal came back and not about what it says.
    #
    # Same optional shape as the two fields below, and for their reason: a
    # refusal that carries no key is answered exactly as it always was, and no
    # client that ignores the field notices anything.
    if (code := getattr(exc, "code", None)) is not None:
        content["code"] = code
    # Only the 402 carries it: it says whether above this plan there is another
    # one that raises the cap. Without this the client paints «ver planes» next to
    # ANY cap, and for somebody already on the top plan that leads to a closed
    # door. See `QuotaExceeded` — the field is optional on purpose, so that an old
    # handler or a client that does not read it behave as they always did.
    if (upgradable := getattr(exc, "upgradable", None)) is not None:
        content["upgradable"] = upgradable
    # The 429 carries it: `Retry-After` with the seconds the window really has
    # left (migration 0080) plus the `X-RateLimit-*`. It goes here and not in
    # every place that raises it because a header one has to remember to set is a
    # header that gets forgotten — and without it the 429 says «demasiadas» and
    # does not say when, which is half of issue #88. Same optional pattern as
    # `upgradable`: an error that does not bring them behaves as it always did.
    if (retry_after := getattr(exc, "retry_after", None)) is not None:
        content["retry_after_seconds"] = retry_after
    return JSONResponse(
        status_code=exc.status_code,
        media_type="application/problem+json",
        content=content,
        headers=getattr(exc, "headers", None),
    )


@app.get("/healthz", include_in_schema=False)
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(tenant.router, prefix="/v1")
# `/v1/tenant/invitations/…` cannot shadow anything of `tenant.router`: there is
# not one route with a parameter there, so all of its addresses are literal. It is
# registered right beside it because it is the same screen — Ajustes → Miembros.
app.include_router(invitations.router, prefix="/v1")
app.include_router(geo.router, prefix="/v1")
app.include_router(api_keys.router, prefix="/v1")
app.include_router(ai_keys.router, prefix="/v1")
app.include_router(drone_briefing.router, prefix="/v1")
# The studio's public REST API and its signed webhooks, behind a per-org key (#294).
app.include_router(studio_api.router, prefix="/v1")
app.include_router(studio_webhooks.router, prefix="/v1")
app.include_router(studio_mcp.router, prefix="/v1")
app.include_router(agent.router, prefix="/v1")
app.include_router(projects.router, prefix="/v1")
app.include_router(clients.router, prefix="/v1")
app.include_router(locations.router, prefix="/v1")
app.include_router(equipment.router, prefix="/v1")
app.include_router(catalog.router, prefix="/v1")
app.include_router(partners.router, prefix="/v1")
# `crew` goes BEFORE `shoots`: it registers `/v1/crew` and `/v1/flight-operators`,
# neither of which collides, but the order of registration is what decides route
# precedence and this repository has already eaten one route shadowing.
app.include_router(crew.router, prefix="/v1")
app.include_router(shoots.router, prefix="/v1")
app.include_router(authority_mail.router, prefix="/v1")
# `/v1/shoots/{id}/buildings` (#280): three segments, so no `/shoots/{id}` route
# of the router above can shadow it; registered right after it to be read next
# to the resource it hangs from.
app.include_router(buildings.router, prefix="/v1")
# `/v1/shoots/{id}/traffic` (#296): the same three segments and the same reason as
# `buildings` above, and next to it because both hang a third party off the shoot.
app.include_router(traffic.router, prefix="/v1")
app.include_router(places.router, prefix="/v1")
# «Rodando», the live view of the day of a shoot, and its session (#341). Behind a
# switch per ACCOUNT (`user_features`, 0149): 403 `live.not_enabled` without it.
app.include_router(live.router, prefix="/v1")
# Its premium voice and push-to-talk (#341, wave D), behind the same switch.
app.include_router(live_voice.router, prefix="/v1")
# The pre-flight video of the site and its reading (#370): clips stored here, read
# by the worker, linked to the flight the session proposes.
app.include_router(preflight_video.router, prefix="/v1")
# Its TOWER (#372): the crew's channel of a session — alerts, chat, voice notes — and
# its stream (SSE over Postgres LISTEN/NOTIFY), behind the same switch.
app.include_router(live_channel.router, prefix="/v1")
# Rodando in real time (ADR-059): the ticket under the shoot, the socket under /live.
app.include_router(live_socket.router, prefix="/v1")
app.include_router(live_socket.socket_router, prefix="/v1")
# `/v1/shoots/{id}/scene` (#292): the 3D view's zones, terrain and buildings. Three
# segments again, next to the other two that hang a third party off the shoot.
app.include_router(scene.router, prefix="/v1")
app.include_router(checklists.router, prefix="/v1")
app.include_router(permits.router, prefix="/v1")
app.include_router(logbook.router, prefix="/v1")
# AFTER `logbook`, and written down rather than left to the alphabet for the reason
# the four blocks below repeat: this router lives in the `/v1/equipment/…` space
# that `equipment` and `logbook` already share (`/equipment/{id}` and
# `/equipment/{id}/hours`), and the order of registration is what decides
# precedence. Nothing can shadow `/equipment/{id}/battery-health` today — it is a
# literal at a depth where the other two have none — and this repository has
# already eaten one route shadowing (#189), so the order is stated.
app.include_router(battery_health.router, prefix="/v1")
# BEFORE the three `/v1/flights/{flight_id}/…` routers below and AFTER `logbook`,
# and the reason is the one this block repeats: `/v1/flights/stats` is a LITERAL
# address in the same space as `logbook`'s literal `/flights/export.csv` and its
# parameterised `/flights/{flight_id}`, and the order of registration is what
# decides route precedence. Nothing can shadow it today —there is no
# `GET /v1/flights/{flight_id}`— and the order is written down anyway rather than
# left to the alphabet, because this repository has already eaten one route
# shadowing (#189) and the day somebody adds that GET is the day it would matter.
app.include_router(flight_stats.router, prefix="/v1")
# AFTER `logbook`, and it is the same rule as `crew`/`shoots` above: both share
# the `/v1/flights/…` space, and the order of registration is what decides route
# precedence in the one collision that could exist — `logbook`'s literal
# `/flights/export.csv` and `/flights/import/{job_id}` against this router's
# `/flights/{flight_id}/…`. This repository has already eaten one route
# shadowing; the order is written down rather than left to the alphabet.
app.include_router(replay.router, prefix="/v1")
# The photos and videos of the CARD matched to a flight (0155): the same
# `/v1/flights/{flight_id}/…` space, AFTER `logbook` for the reason above (#189).
app.include_router(flight_media.router, prefix="/v1")
# `/v1/flights/{id}/scene` (#303): the analysis screen's 3D view — the zones and the
# take-off terrain of the square a recorded flight flew in. After `replay`, whose
# literal `/flights/…` segments must be matched first.
app.include_router(scene.flight_router, prefix="/v1")
# AFTER `logbook` and beside `replay`, and for the same reason spelled out above:
# it registers `/v1/flights/{flight_id}/papers` in the same space as `logbook`'s
# literal `/flights/export.csv` and `/flights/import/{job_id}`, and the order of
# registration is what decides route precedence. This repository has already eaten
# one route shadowing (#189).
app.include_router(flight_papers.router, prefix="/v1")
# Same space and the same reason once more: `/v1/flights/{flight_id}/context`
# and its `…/context/recompute` sit beside `replay` and `flight_papers`, all
# three AFTER `logbook`, whose literal `/flights/export.csv` and
# `/flights/import/{job_id}` a `{flight_id}` would otherwise swallow (#189).
app.include_router(flight_context.router, prefix="/v1")
# AFTER `logbook` and beside the four above, and for the reason this block keeps
# repeating: two of its addresses live in the `/v1/flights/{flight_id}/…` space
# that `logbook`'s literal `/flights/export.csv` and `/flights/import/{job_id}`
# share, and the order of registration is what decides route precedence (#189).
#
# **And its OWN two literals are registered before its own parameter**, inside the
# router: `/v1/occurrences/annex-vi` and `/v1/occurrences/handler` are literals in
# the same space as `/v1/occurrences/{occurrence_id}`, which is exactly the shape
# that shadowed a route for twelve days. `test_occurrences.py` asserts the order
# rather than leaving it to how the file happens to read.
app.include_router(occurrences.router, prefix="/v1")
# The way OUT (#248). Two routers, both AFTER `logbook` and for the reason this
# block has now repeated five times: they share the `/v1/flights/…` space with its
# literal `/flights/export.csv` and `/flights/import/{job_id}`, and the order of
# registration is what decides route precedence (#189).
#
# **There is one address here that has to be read twice and it is
# `/v1/flights/history-export`**: it is a LITERAL two segments deep, exactly where
# `logbook` has `/flights/{flight_id}` for `PATCH` and `DELETE`. Nothing collides
# today — this one is a `POST` and there is no `POST /flights/{flight_id}` — and
# the day somebody adds one is the day the order below is what saves it. The
# per-flight export is `/flights/{flight_id}/export.{fmt}`, one segment deeper
# than the book's own `/flights/export.csv`, so the two cannot shadow each other
# at any depth.
app.include_router(flight_export.router, prefix="/v1")
# And `flight_share` after `flight_export`: it registers `/v1/flights/{id}/share`
# and `/v1/flights/{id}/shares` in the same space, plus ONE address that is not in
# it at all — `/v1/public/replay/{token}`, which has no session and lives beside
# the other `/v1/public/*` routes. It is in this router and not in `portfolio` or
# `stats` because a share is created, listed and revoked here, and the public side
# of a feature belongs with the private side that mints it: two files would be two
# places to change what a shared replay is allowed to carry.
app.include_router(flight_share.router, prefix="/v1")
# «Pensar ideas en Lightwake» (#615): the button's POST and the code's public redemption.
app.include_router(lightwake_handoff.router, prefix="/v1")
app.include_router(lightwake_connection.router, prefix="/v1")
# After `logbook` and `equipment`, and for the same reason `crew` goes before
# `shoots`: it shares the `/v1/equipment/{id}/…` space with both and the order of
# registration is what decides route precedence.
app.include_router(repairs.router, prefix="/v1")
app.include_router(documents.router, prefix="/v1")
app.include_router(notifications.router, prefix="/v1")
app.include_router(extension.router, prefix="/v1")
# Right behind `extension`, and that is not alphabetical either: `link` is the
# same credential's whole life cycle (#261, carril B) — minted as a one-time code,
# exchanged for a pair, rotated, revoked — so the two families are read together
# by whoever asks what a phone is allowed to do. Its three unauthenticated routes
# live here and not in a `/v1/public/*` module on purpose: what they handle IS a
# credential, and the public surface is the one that handles none.
app.include_router(link.router, prefix="/v1")
# Right behind `extension`, and that is not alphabetical: a device push token
# hangs off an `extension_tokens` row (migration 0118), so the two families are
# read together whenever somebody asks what a phone is allowed to do.
app.include_router(devices.router, prefix="/v1")
app.include_router(portfolio.router, prefix="/v1")
# The edition's own routes (ADR-065): in Cloud, billing and the storage add-on (checkout, portal,
# the Stripe webhook). Community adds none. They sit where `billing` always was: the order of
# registration decides precedence between overlapping paths, and nothing here overlaps.
for _router_factory in get_extensions().api_routers:
    app.include_router(_router_factory(get_settings()), prefix="/v1")
app.include_router(spots.router, prefix="/v1")
app.include_router(account.router, prefix="/v1")
app.include_router(storyboard.router, prefix="/v1")
app.include_router(stats.router, prefix="/v1")
# The GLOBAL permit catalogue, with no session (wave 83). It sits next to
# `stats` on purpose: they are the two `/v1/public/*` reads the marketing web
# and the AI crawlers share, they cache the same way and they carry the same
# principal, which is none. See the header of `routes/public_rules.py` for why
# publishing the catalogue is the point of the wave rather than a side effect.
app.include_router(public_rules.router, prefix="/v1")
# The two doors the PUBLIC MCP server calls (ADR-056, wave 83 lane c): the corpus
# search and the permit engine, both sessionless. Registered beside `public_rules`
# because the three of them are the same act — putting what this product knows
# where an agent can reach it — and because all three answer with no principal.
# What separates these two is that `search` spends money on every miss, which is
# why they carry the only caps on this side of `/v1/public/*`.
app.include_router(public_regulation.router, prefix="/v1")
app.include_router(support.router, prefix="/v1")
app.include_router(waitlist.router, prefix="/v1")
app.include_router(contacto.router, prefix="/v1")
app.include_router(preguntas.router, prefix="/v1")
app.include_router(job_board.router, prefix="/v1")
# Meta's data-deletion callback (issue #228). Published to the internet by
# `infra/kustomize/base/httproute-webhook.yaml`, like Stripe's, and for the same
# reason: it is called by somebody else's server and its signature authenticates it.
app.include_router(meta.router, prefix="/v1")
app.include_router(media.router, prefix="/v1")
