# SPDX-License-Identifier: AGPL-3.0-or-later
"""The authenticated studio MCP (issue #295, ADR-067): a studio's own data, by chat.

Complements ADR-056's PUBLIC server and does not touch it: that one has no credential and no
tenant data; this one is a SECOND `MCPServer` in the same process, at `/studio/mcp`, and every
call carries the caller's own key.

## How it is authenticated

The caller sends `Authorization: Bearer aek_…`, the studio API key (scope `mcp:studio`). This
process **holds no credential and validates nothing itself**: `build_studio_app` refuses (401,
`WWW-Authenticate: Bearer`) a request with no bearer of the key's shape, and every tool forwards
the bearer to `/v1/studio-mcp/*`, where `auth.api_key_principal` checks the key, the scope, the
`studio_mcp` capability of the studio's edition, the tenant context (RLS) and the per-key pace on
EVERY call. A key revoked a second ago is a refused tool call, not a cached session: the server is
stateless. The key is never logged and never appears in a result.

## What is here, and the absences

Read tools: shoots (list, one), the viability of a shoot, the fleet. **And one DRAFT tool**,
`draft_shoot_proposal`, which validates a shoot somebody would like to plan against the studio's
projects and locations and returns it with `persisted: false`: it NEVER writes, there is no tool
that writes, and each tool says `read_only_hint`. Creating the shoot is a person's act in the
studio. There is no generation, no tool for other tenants and none for the assistant.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any

import structlog
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount

from aerset_domain.api_keys import looks_like_api_key
from aerset_mcp.api import Answer, Api

log = structlog.get_logger()

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

NO_KEY_NOTE = (
    "Falta la clave del estudio: este servidor pide `Authorization: Bearer aek_…` con el "
    "alcance `mcp:studio`."
)

BOUNDARY = (
    "Datos de TU estudio, leídos con tu clave. Orientación con fuentes, no autorización: "
    "la última palabra la tienen AESA y ENAIRE. · Data from YOUR studio, read with your key. "
    "Guidance with sources, not authorization: AESA and ENAIRE decide."
)

INSTRUCTIONS = (
    "Aerset · tu estudio. Herramientas de LECTURA sobre los rodajes, la viabilidad y la flota "
    "del estudio dueño de la clave, y una herramienta de BORRADOR que valida un rodaje sin "
    "guardarlo (`persisted: false`): crear el rodaje lo confirma una persona en el estudio. · "
    "Aerset · your studio. READ tools over the shoots, viability and fleet of the studio that "
    "owns the key, and a DRAFT tool that validates a shoot without saving it."
)


class StudioResult(BaseModel):
    """What every studio tool answers with. `available: false` = the question was not answered."""

    available: bool = True
    note: str | None = None
    #: The API's refusal code when the key was refused (`api_key.invalid`, ...).
    code: str | None = None
    invalid_arguments: list[Any] | None = None
    data: Any = None
    next_cursor: str | None = None
    #: Never a permission, on every result (the rule of #223 applied to the studio's data).
    disclaimer: str = BOUNDARY
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def _bearer(ctx: Context) -> str | None:
    """The caller's key from THIS request's headers, or `None`. Never logged."""
    headers = ctx.headers
    if not headers:
        return None
    raw = headers.get("authorization", "")
    token = raw[7:].strip() if raw.lower().startswith("bearer ") else ""
    return token if looks_like_api_key(token) else None


def _result(answer: Answer) -> StudioResult:
    if not answer.available:
        return StudioResult(
            available=False,
            note=answer.note,
            code=answer.code,
            invalid_arguments=answer.invalid,
        )
    payload = answer.payload
    if isinstance(payload, dict) and "items" in payload:
        return StudioResult(data=payload["items"], next_cursor=payload.get("next_cursor"))
    return StudioResult(data=payload)


def build_studio_server(api: Api) -> MCPServer:
    """The studio server, given the client every tool goes through (the test seam)."""
    server = MCPServer(
        name="aerset-studio",
        title="Aerset · tu estudio",
        instructions=INSTRUCTIONS,
        version="0.1.0",
        website_url="https://aerset.com",
    )

    async def call(ctx: Context, fetch: Callable[[str], Awaitable[Answer]]) -> StudioResult:
        bearer = _bearer(ctx)
        if bearer is None:
            return StudioResult(available=False, note=NO_KEY_NOTE, code="api_key.invalid")
        return _result(await fetch(bearer))

    @server.tool(
        name="list_shoots",
        title="Rodajes del estudio",
        description=(
            "Lista los rodajes del estudio, el más reciente primero (paginado con `cursor`). · "
            "Lists the studio's shoots, newest first. Read only; it is not an authorization."
        ),
        annotations=READ_ONLY,
    )
    async def list_shoots(
        ctx: Context,
        status: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> StudioResult:
        return await call(
            ctx,
            lambda b: api.get(
                "/v1/studio-mcp/shoots",
                {
                    "status": status,
                    "date_from": date_from.isoformat() if date_from else None,
                    "date_to": date_to.isoformat() if date_to else None,
                    "limit": limit,
                    "cursor": cursor,
                },
                bearer=b,
            ),
        )

    @server.tool(
        name="get_shoot",
        title="Un rodaje",
        description=(
            "Un rodaje del estudio por su id. · One shoot of the studio by id. Read only."
        ),
        annotations=READ_ONLY,
    )
    async def get_shoot(ctx: Context, shoot_id: str) -> StudioResult:
        if not _is_uuid(shoot_id):
            return _bad_id()
        return await call(
            ctx, lambda b: api.get(f"/v1/studio-mcp/shoots/{_uuid(shoot_id)}", bearer=b)
        )

    @server.tool(
        name="shoot_viability",
        title="Viabilidad de un rodaje",
        description=(
            "El estado de viabilidad de un rodaje, capa a capa (espacio aéreo, NOTAM, "
            "meteorología, trámites…). `NOTHING_FLAGGED` no es un permiso: la última palabra "
            "es de AESA y ENAIRE. · A shoot's viability, layer by layer. Never a permission."
        ),
        annotations=READ_ONLY,
    )
    async def shoot_viability(ctx: Context, shoot_id: str) -> StudioResult:
        if not _is_uuid(shoot_id):
            return _bad_id()
        return await call(
            ctx,
            lambda b: api.get(f"/v1/studio-mcp/shoots/{_uuid(shoot_id)}/viability", bearer=b),
        )

    @server.tool(
        name="list_fleet",
        title="Flota del estudio",
        description=(
            "El equipo del estudio (aeronaves y demás), paginado. · The studio's equipment, "
            "paged. Read only."
        ),
        annotations=READ_ONLY,
    )
    async def list_fleet(ctx: Context, limit: int = 50, cursor: str | None = None) -> StudioResult:
        return await call(
            ctx,
            lambda b: api.get("/v1/studio-mcp/fleet", {"limit": limit, "cursor": cursor}, bearer=b),
        )

    @server.tool(
        name="draft_shoot_proposal",
        title="Borrador de rodaje (no se guarda)",
        description=(
            "Valida un rodaje que se quiere planificar contra los proyectos y localizaciones del "
            "estudio y devuelve el borrador con sus incidencias. NO guarda nada "
            "(`persisted: false`): lo confirma una persona en el estudio. · Validates a shoot "
            "somebody would like to plan and returns the draft with its issues. It NEVER writes."
        ),
        annotations=READ_ONLY,
    )
    async def draft_shoot_proposal(
        ctx: Context,
        project_id: str,
        location_id: str,
        scheduled_date: date,
        start_time: str | None = None,
        end_time: str | None = None,
        is_night: bool = False,
        max_height_m: int | None = None,
        operation_type: str | None = None,
    ) -> StudioResult:
        body = {
            "project_id": project_id,
            "location_id": location_id,
            "scheduled_date": scheduled_date.isoformat(),
            "start_time": start_time,
            "end_time": end_time,
            "is_night": is_night,
            "max_height_m": max_height_m,
            "operation_type": operation_type,
        }
        return await call(ctx, lambda b: api.post("/v1/studio-mcp/shoots/draft", body, bearer=b))

    return server


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _uuid(value: str) -> str:
    """An id travels into a path: only a UUID's characters may, so a model cannot steer the
    request to another route (`../`, `?`, `#`). Callers check `_is_uuid` first."""
    return str(uuid.UUID(value))


def _bad_id() -> StudioResult:
    return StudioResult(
        available=False, note="`shoot_id` tiene que ser un UUID (el `id` de list_shoots)."
    )


class RequireBearer(BaseHTTPMiddleware):
    """401 with `WWW-Authenticate: Bearer` when the request carries no key of the right shape.

    It checks the SHAPE only; the API checks the key on every tool call (see the module).
    """

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]):
        raw = request.headers.get("authorization", "")
        token = raw[7:].strip() if raw.lower().startswith("bearer ") else ""
        if not looks_like_api_key(token):
            log.info("mcp_studio_no_bearer")
            return JSONResponse(
                {"error": "unauthorized", "note": NO_KEY_NOTE},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="aerset-studio"'},
            )
        return await call_next(request)


def build_studio_app(server: MCPServer, *, allowed_hosts: list[str]) -> Starlette:
    """The studio server's ASGI app at `/mcp` (mounted under `/studio`), stateless and JSON,
    with the same Host check as `server.build_app` (read its table before changing it)."""
    from mcp.server.transport_security import TransportSecuritySettings

    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        host="0.0.0.0",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
            allowed_origins=[],
        ),
    )
    app.add_middleware(RequireBearer)
    return app


def combine(public: Starlette, studio: Starlette) -> Starlette:
    """One ASGI app: `/studio/*` is the studio server, everything else the public one.

    Each SDK app brings a lifespan that runs its session manager, and a Starlette `Mount` does
    not run a sub-app's, so the two are entered here, in order, and left in reverse.
    """
    from contextlib import AsyncExitStack, asynccontextmanager

    @asynccontextmanager
    async def lifespan(_app: Starlette):
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(public.router.lifespan_context(public))
            await stack.enter_async_context(studio.router.lifespan_context(studio))
            yield

    return Starlette(
        routes=[Mount("/studio", app=studio), Mount("/", app=public)],
        lifespan=lifespan,
    )
