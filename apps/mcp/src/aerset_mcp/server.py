# SPDX-License-Identifier: AGPL-3.0-or-later
"""The five tools, and the one sentence every one of them carries.

## What this server is for

An agent asked «¿puedo volar mi dron en la playa de Santander?» answers today from
whatever it read once. ADR-056's bet is that it should answer by CALLING the thing
that holds the sourced corpus and the permit engine, and that being callable is a
different act from being crawlable: 83b makes the pages readable, and this makes
the product a tool.

## What is NOT here, and each absence is a decision

- **No generation.** There is no tool that asks a language model anything. The
  caller IS a language model; giving it a second one on our account would be paying
  for an anonymous stranger's inference and putting our name on a sentence neither
  of us wrote. `search_regulation` returns PASSAGES, and what to do with them is the
  calling model's problem — which is also what keeps rule F6 intact from this side.
- **No tenant data.** Every tool hits `/v1/public/*`. There is no credential in this
  process to reach anything else with.
- **No assistant.** `/v1/agent/*` is metered, gated by plan and tied to a studio's
  own shoots. It is a product feature and not a public good.
- **No writes.** Five tools, five GETs. `ToolAnnotations(read_only_hint=True)` says
  so in the protocol, so a client that asks the user before a mutating call does not
  have to ask before these.

## The sentence on every result (issue #223)

Every model below carries `disclaimer` as a REQUIRED field with a default, and the
default is the API's own words when the API answered and `DISCLAIMER` when it did
not. It is in the body and not in a header because a header does not reach the model
that is about to write to a pilot. `tests/test_disclaimer.py` crosses every string
any tool can emit against `evals.bench.PERMISSION_SHAPES`, so a tool cannot ship a
sentence that grants permission even by accident.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import structlog
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from aerset_mcp.api import Answer, Api

log = structlog.get_logger()

#: The fallback disclaimer, for the answers where the API did not get to speak.
#:
#: **The API's own sentence is preferred whenever there is one**, so the boundary is
#: worded in exactly one place (`routes/public_regulation.py::DISCLAIMER` and
#: `routes/public_rules.py::NOTICE`). This copy exists only for the paths where
#: there is no upstream payload to take it from — and on those paths saying nothing
#: would be worse, because a result with no disclaimer is the one a model quotes
#: without the caveat.
DISCLAIMER = (
    "Orientación con fuentes, no autorización. Aerset no concede permisos ni los "
    "tramita. La última palabra la tienen AESA y el visor oficial de ENAIRE, y cada "
    "decisión operativa se consulta con la autoridad antes del vuelo."
)

#: Where the answers come from, named on every result that touches them.
#:
#: An agent that repeats our answer without saying whose data it is strips the one
#: thing that makes it worth repeating. ENAIRE's licence also asks for it (ADR-012),
#: and the corpus's sources ask for it by being law.
ATTRIBUTION = (
    "Fuentes: BOE, Reglamento (UE) 2019/947, guías de AESA y EASA, ENAIRE (servAIS, "
    "ED-318) y MITECO/IEPNB. Cada pasaje y cada regla lleva la suya con su fecha."
)


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# The result models
# ---------------------------------------------------------------------------


class Result(BaseModel):
    """What every tool answers with, whatever else it carries.

    `available` is the field a caller must branch on, and the docstring of each tool
    says what `False` means there. It is never «our sources say nothing»: that is an
    empty list with `available: true`, and keeping the two apart is the whole reason
    this base class exists instead of an empty payload.
    """

    #: `False` means the question was not answered — not that the answer is empty.
    available: bool = True
    #: Why, when it is `False`. `None` when it is `True`.
    note: str | None = None
    #: A 422's field list, when the arguments were the problem. An agent can read
    #: this and fix its own call.
    invalid_arguments: list[Any] | None = None
    disclaimer: str = DISCLAIMER
    #: When THIS answer was assembled. Not the age of the data: each passage, each
    #: rule and each zone carries its own date, which is the one that matters.
    checked_at: datetime = Field(default_factory=_now)


class Passage(BaseModel):
    title: str
    source: str
    url: str | None = None
    vintage: str | None = None
    text: str


class RegulationAnswer(Result):
    query: str = ""
    passages: list[Passage] = Field(default_factory=list)
    #: How many documents the corpus holds. Zero with an empty `passages` is a
    #: deployment state and not an answer, and a caller can tell them apart here.
    corpus_documents: int = 0
    attribution: str = ATTRIBUTION


class RequirementsAnswer(Result):
    lat: float = 0.0
    lon: float = 0.0
    for_date: str | None = None
    covered: bool = True
    requirements: list[dict[str, Any]] = Field(default_factory=list)
    regime: dict[str, Any] | None = None
    zones: list[dict[str, Any]] = Field(default_factory=list)
    zones_available: bool = True
    protected_areas: list[dict[str, Any]] = Field(default_factory=list)
    protected_available: bool = True
    nearest_aerodrome_km: float | None = None
    judged_at_height_m: int | None = None
    #: What was NOT consulted, named source by source. The API writes it; it is
    #: passed through rather than restated so the two cannot drift.
    not_covered: list[str] = Field(default_factory=list)
    viewer_url: str | None = None
    attribution: str = ATTRIBUTION


class ZonesAnswer(Result):
    zones: list[dict[str, Any]] = Field(default_factory=list)
    #: `True` when the viewport holds more zones than one answer carries. A caller
    #: that ignores it is reading a partial list as a whole one.
    truncated: bool = False
    viewer_url: str | None = None
    attribution: str = ATTRIBUTION


class SpotsAnswer(Result):
    spots: list[dict[str, Any]] = Field(default_factory=list)
    #: The community's verdicts are dated and they are never refreshed (#195), so
    #: each pin carries the date it was checked and an undated one reads as
    #: unchecked. Said here because a list of places is the answer most likely to be
    #: repeated without its caveat.
    note_on_verdicts: str = (
        "La dificultad de cada punto es la del día en que se comprobó, y esa fecha "
        "viaja con el punto; sin fecha, está sin comprobar. No se recalcula sola."
    )


class RulesAnswer(Result):
    rules: list[dict[str, Any]] = Field(default_factory=list)
    reviewed_through: str | None = None
    licence: str | None = None
    licence_url: str | None = None
    attribution: str = ATTRIBUTION


# ---------------------------------------------------------------------------
# The tool descriptions
# ---------------------------------------------------------------------------
#
# They are passed as `description=` and NOT written as the functions' docstrings,
# and that is not a preference. `test_no_promises.py` reads the string LITERALS of
# every Python tree it is given and excludes docstrings by position, precisely so a
# module can quote a forbidden phrase while explaining it. A tool description is the
# most consequential copy in this app — it is what a language model reads before
# deciding what our answer means — so it has to be inside the sweep, which means it
# has to be a literal.
#
# Each one is bilingual in one line and a half. The corpus is bilingual (#218), the
# questions arrive in both languages, and an agent choosing between tools reads the
# description in whatever language it is thinking in.

SEARCH_DESCRIPTION = (
    "Busca en el corpus normativo de drones de España: BOE, Reglamento (UE) "
    "2019/947, guías de AESA y EASA, y MITECO. Devuelve PASAJES literales con el "
    "título del documento, su URL y su fecha — no un resumen y no una conclusión. "
    "Úsalo para citar la norma con su fuente y su fecha. Lo que no consta en estas "
    "fuentes se cita como «en nuestras fuentes no consta X», nunca como una "
    "ausencia en el mundo. Para saber qué trámites exige un vuelo concreto, usa "
    "`flight_requirements`. · Searches Aerset's sourced corpus of Spanish drone "
    "regulation and returns literal passages, each with its document title, URL and "
    "vintage. Retrieval only: nothing is summarised and no conclusion is drawn. "
    "Quote a passage with its source and its date; an absence from the corpus is an "
    "absence from our sources and says nothing about the world."
)

REQUIREMENTS_DESCRIPTION = (
    "Calcula, con el motor determinista de Aerset, qué trámites exige la "
    "normativa para volar en un punto de España, en una fecha y con una aeronave "
    "concreta: qué régimen de la categoría abierta aplica por peso y marcado de "
    "clase, qué zonas UAS publica ENAIRE sobre el punto, qué espacios protegidos "
    "constan en MITECO y quién autoriza cada cosa, con el plazo que el catálogo "
    "atribuye a cada trámite. Cada línea nombra la autoridad que la exige y la "
    "fuente con su fecha de revisión. NO concede permisos, no tramita nada y no "
    "afirma que la operación pueda realizarse: el campo `not_covered` enumera las "
    "fuentes que esta respuesta no consulta (NOTAM, terreno, obstáculos, meteo). La "
    "decisión es del operador y se consulta con AESA. · Runs Aerset's "
    "deterministic permit engine over a point, a date and an aircraft in Spain and "
    "returns the requirement list: the open-category regime for that weight and "
    "class marking, the UAS zones ENAIRE publishes over the point, the protected "
    "areas MITECO records, and who demands each item with the lead time our "
    "catalogue attributes to it. It grants nothing and files nothing; `not_covered` "
    "names the sources it does not consult, and the decision stays with the operator "
    "and the authority."
)

ZONES_DESCRIPTION = (
    "Devuelve los polígonos de las zonas geográficas UAS que ENAIRE publica dentro "
    "de un rectángulo, con el tipo de cada una, sus límites vertical inferior y "
    "superior y la fecha en que ENAIRE la actualizó. Es la capa que pinta un mapa, "
    "no un veredicto sobre un punto: para eso está `flight_requirements`. Una lista "
    "vacía significa que la consulta a ENAIRE no devolvió ninguna zona para ese "
    "rectángulo, y `available: false` significa que no se pudo consultar — ni la una "
    "ni la otra describen el cielo. El visor oficial de ENAIRE tiene la última "
    "palabra. · Returns the UAS geographical zones ENAIRE publishes inside a "
    "bounding box, each with its kind, its vertical limits and ENAIRE's own update "
    "date. It is a map layer and not a verdict about a point. An empty list means "
    "our query to ENAIRE returned nothing for that rectangle; `available: false` "
    "means the query did not happen. ENAIRE's official viewer has the last word."
)

SPOTS_DESCRIPTION = (
    "Busca puntos de vuelo cerca de una coordenada, de la comunidad de pilotos de "
    "Aerset: nombre, coordenada, tipo de dron al que va bien y la dificultad que "
    "se le comprobó, con la fecha de esa comprobación. Es conocimiento de la "
    "comunidad y NO una fuente oficial: dice adónde va la gente, no qué exige la "
    "norma. Que un punto figure aquí no dice nada sobre el espacio aéreo de hoy — la "
    "dificultad es la del día en que se comprobó y no se recalcula—, así que los "
    "trámites los contesta `flight_requirements` y la última palabra la tienen AESA "
    "y el visor oficial de ENAIRE. · Finds flying spots near a coordinate from "
    "Aerset's pilot community, with the difficulty each one was checked at and the "
    "date of that check. Community knowledge, not an official source: it says where "
    "people go and nothing about what the regulation demands. A spot appearing here "
    "says nothing about today's airspace — its difficulty is the day it was checked "
    "and is never recomputed — so ask `flight_requirements` for the paperwork, and "
    "the authority and ENAIRE's official viewer have the last word."
)

RULES_DESCRIPTION = (
    "Devuelve el catálogo completo de trámites que Aerset mantiene para volar un "
    "dron en España, regla a regla: su código, su título, la autoridad que la exige, "
    "las condiciones en las que aplica, el plazo que le atribuimos y si ese plazo "
    "está comprobado contra la fuente o no, más la URL de la fuente y la fecha en "
    "que se revisó. Es el conjunto sobre el que trabaja `flight_requirements`, "
    "publicado para poder citarlo entero. Una regla sin `reviewed_at` no dice nada, "
    "y con `lead_time_verified: false` el plazo NO está comprobado. · Returns "
    "Aerset's whole catalogue of Spanish drone paperwork, rule by rule: code, "
    "title, the authority that demands it, the conditions under which it applies, "
    "the lead time we attribute to it and whether that lead time has been checked "
    "against the source, plus the source URL and the review date. It is the set "
    "`flight_requirements` evaluates, published so it can be cited whole."
)

#: Read-only, idempotent, and it says so in the protocol rather than only in prose.
#: A client that asks a person before a mutating tool call should not have to ask
#: before these five, and `open_world_hint` is `True` because what they read is
#: somebody else's data — ENAIRE's, the BOE's — and it changes without us.
READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True)


# ---------------------------------------------------------------------------
# Building the server
# ---------------------------------------------------------------------------

#: What the server tells a client about itself on `initialize`. A client shows it to
#: the person deciding whether to connect, so the boundary belongs here too: the
#: first thing anybody reads about this server should be what it does not do.
INSTRUCTIONS = (
    "Aerset: normativa de drones de España, con fuentes y fechas. Cinco "
    "herramientas de solo lectura sobre el corpus normativo, el motor de trámites, "
    "las zonas UAS de ENAIRE, los espacios protegidos de MITECO y los puntos de "
    "vuelo de la comunidad. ORIENTA y no autoriza: no concede permisos, no tramita "
    "nada y no afirma que una operación pueda realizarse. Cita siempre la fuente y "
    "su fecha, y manda la decisión operativa a AESA y al visor oficial de ENAIRE. · "
    "Spanish drone regulation, sourced and dated. Five read-only tools. It advises "
    "and never authorises: quote the source and its date, and send the operational "
    "decision to the authority."
)


def build_server(api: Api) -> MCPServer:
    """The server with its five tools, given the client they all go through.

    `api` is passed in rather than read from configuration inside each tool: that is
    what lets `tests/test_tools.py` build the whole server against a fake transport
    and call every tool without a socket, which is the only way a test of a tool's
    OUTPUT is a test of the tool and not of the API.
    """
    server = MCPServer(
        name="aerset",
        title="Aerset · normativa de drones de España",
        instructions=INSTRUCTIONS,
        version="0.1.0",
        website_url="https://lowlevel.studio",
    )

    def _fail(model: type[Result], answer: Answer, **fields: Any) -> Any:
        """An upstream failure in the shape of the tool's own result type."""
        return model(
            available=False,
            note=answer.note,
            invalid_arguments=answer.invalid,
            **fields,
        )

    @server.tool(
        name="search_regulation",
        title="Buscar en la normativa",
        description=SEARCH_DESCRIPTION,
        annotations=READ_ONLY,
    )
    async def search_regulation(query: str, limit: int = 6) -> RegulationAnswer:
        answer = await api.get("/v1/public/regulation/search", {"q": query, "limit": limit})
        if not answer.available or not isinstance(answer.payload, dict):
            return _fail(RegulationAnswer, answer, query=query)
        body = answer.payload
        return RegulationAnswer(
            query=query,
            passages=[
                Passage(
                    title=p.get("title", ""),
                    source=p.get("source", ""),
                    url=p.get("url"),
                    vintage=p.get("vintage"),
                    text=p.get("text", ""),
                )
                for p in body.get("passages", [])
            ],
            corpus_documents=int(body.get("corpus_documents") or 0),
            # `available` travels from the API, which knows the difference between
            # «asked and found nothing» and «could not ask». Overwriting it with
            # `True` because the HTTP call succeeded would erase exactly that.
            available=bool(body.get("available", True)),
            note=(
                None
                if body.get("available", True)
                else (
                    "Nuestra búsqueda no llegó a ejecutarse (cupo de ritmo o corpus sin "
                    "cargar), así que esto no dice nada sobre la normativa. Reintenta."
                )
            ),
            disclaimer=body.get("disclaimer") or DISCLAIMER,
        )

    @server.tool(
        name="flight_requirements",
        title="Trámites que exige un vuelo",
        description=REQUIREMENTS_DESCRIPTION,
        annotations=READ_ONLY,
    )
    async def flight_requirements(
        lat: float,
        lon: float,
        date: str | None = None,
        drone_weight_g: int | None = None,
        class_marking: str | None = None,
        night: bool = False,
        environment: str = "RURAL",
    ) -> RequirementsAnswer:
        answer = await api.get(
            "/v1/public/regulation/requirements",
            {
                "lat": lat,
                "lon": lon,
                "date": date,
                "drone_weight_g": drone_weight_g,
                "class_marking": class_marking,
                # Booleans go on the wire as the words FastAPI parses. `str(night)`
                # would send «True», which its bool parser does not accept.
                "night": "true" if night else "false",
                "environment": environment,
            },
        )
        if not answer.available or not isinstance(answer.payload, dict):
            return _fail(RequirementsAnswer, answer, lat=lat, lon=lon, for_date=date)
        body = answer.payload
        return RequirementsAnswer(
            lat=float(body.get("lat", lat)),
            lon=float(body.get("lon", lon)),
            for_date=body.get("for_date"),
            covered=bool(body.get("covered", True)),
            requirements=list(body.get("requirements") or []),
            regime=body.get("regime"),
            zones=list(body.get("zones") or []),
            zones_available=bool(body.get("zones_available", True)),
            protected_areas=list(body.get("protected_areas") or []),
            protected_available=bool(body.get("protected_available", True)),
            nearest_aerodrome_km=body.get("nearest_aerodrome_km"),
            judged_at_height_m=body.get("judged_at_height_m"),
            not_covered=list(body.get("not_covered") or []),
            viewer_url=body.get("viewer_url"),
            disclaimer=body.get("disclaimer") or DISCLAIMER,
        )

    @server.tool(
        name="uas_zones",
        title="Zonas UAS de ENAIRE en un rectángulo",
        description=ZONES_DESCRIPTION,
        annotations=READ_ONLY,
    )
    async def uas_zones(bbox: str) -> ZonesAnswer:
        box = _parse_bbox(bbox)
        if box is None:
            # ONE note for the three ways a box can be wrong — not four numbers, a
            # number off the planet, or a rectangle with no area. To whoever is
            # holding the call they are the same instruction: send a proper box. The
            # argument is `spots._parse_near`'s, and it applies harder to a machine
            # caller, which will retry whatever it is told.
            return ZonesAnswer(
                available=False,
                note=(
                    "`bbox` se escribe «oeste,sur,este,norte» en grados decimales, con "
                    "el oeste menor que el este y el sur menor que el norte; el lado "
                    "máximo es 1,5°. Ejemplo: «-3.75,40.38,-3.65,40.46»."
                ),
            )
        west, south, east, north = box
        answer = await api.get(
            "/v1/geo/public/zones",
            {"north": north, "south": south, "east": east, "west": west},
        )
        if not answer.available or not isinstance(answer.payload, dict):
            return _fail(ZonesAnswer, answer)
        body = answer.payload
        return ZonesAnswer(
            zones=list(body.get("zones") or []),
            truncated=bool(body.get("truncated", False)),
            available=bool(body.get("available", True)),
            note=(
                None
                if body.get("available", True)
                else (
                    "No se pudo consultar a ENAIRE para este rectángulo, así que esta "
                    "respuesta no describe qué zonas hay sobre él."
                )
            ),
            viewer_url=body.get("viewer_url"),
        )

    @server.tool(
        name="spots_near",
        title="Puntos de vuelo cerca",
        description=SPOTS_DESCRIPTION,
        annotations=READ_ONLY,
    )
    async def spots_near(lat: float, lon: float, radius_km: float = 25.0) -> SpotsAnswer:
        answer = await api.get(
            "/v1/public/spots",
            {"near": f"{lat},{lon}", "radius_km": radius_km},
        )
        if not answer.available or not isinstance(answer.payload, list):
            return _fail(SpotsAnswer, answer)
        return SpotsAnswer(spots=list(answer.payload))

    @server.tool(
        name="rules_catalogue",
        title="Catálogo de trámites",
        description=RULES_DESCRIPTION,
        annotations=READ_ONLY,
    )
    async def rules_catalogue() -> RulesAnswer:
        answer = await api.get("/v1/public/rules")
        if not answer.available or not isinstance(answer.payload, dict):
            return _fail(RulesAnswer, answer)
        body = answer.payload
        return RulesAnswer(
            rules=list(body.get("rules") or []),
            reviewed_through=body.get("reviewed_through"),
            licence=body.get("licence"),
            licence_url=body.get("licence_url"),
            # The catalogue writes its own notice and it is the one to carry: it
            # already says what a `lead_time_verified: false` means, which is the
            # thing a consumer of this dataset most needs and the thing a generic
            # disclaimer would drop.
            disclaimer=body.get("notice") or DISCLAIMER,
        )

    @server.custom_route("/healthz", methods=["GET"])
    async def healthz(request: Request) -> JSONResponse:
        """The cluster's probe. Unauthenticated, and OUTSIDE the MCP endpoint.

        `/healthz` and not `/health`, to match the other four services — a service
        that answers on a different path reports unhealthy for ever while serving
        every request perfectly.

        **It is reachable even with the Host check on**, and that is measured rather
        than assumed: the kubelet sends `Host: <podIP>:<port>`, which is not in
        `allowed_hosts` and would be a 421 on the `/mcp` path. A `custom_route` sits
        outside the transport's security middleware, so the probe passes while `/mcp`
        stays checked. `tests/test_host_header.py` pins both halves.
        """
        return JSONResponse({"ok": True})

    return server


def _parse_bbox(raw: str) -> tuple[float, float, float, float] | None:
    """`"west,south,east,north"` into four floats, or `None` if it was not one.

    **One parameter and not four**, which is `spots._parse_near`'s argument applied
    to a rectangle: a bounding box is one thing, and with four parameters «half a
    box» becomes expressible and every reader has to decide what it means.

    The order is west, south, east, north — the OGC one, the one a `bbox` query
    parameter carries everywhere else, and therefore the one a model has already
    seen. Our own API takes the four separately and in another order, which is why
    the mapping happens in exactly one place.
    """
    parts = raw.split(",")
    if len(parts) != 4:
        return None
    try:
        west, south, east, north = (float(p.strip()) for p in parts)
    except ValueError:
        return None
    if not (-90 <= south <= 90 and -90 <= north <= 90):
        return None
    if not (-180 <= west <= 180 and -180 <= east <= 180):
        return None
    if north <= south or east <= west:
        return None
    return west, south, east, north


def build_app(server: MCPServer, *, allowed_hosts: list[str]) -> Starlette:
    """The ASGI app: Streamable HTTP, STATELESS, JSON responses.

    ## Stateless, and it is what makes a replica interchangeable

    `stateless_http=True` means no session is created and nothing is remembered
    between calls, so any of the N replicas can answer any request and a deploy
    interrupts nothing. The alternative — the session-ful mode, with its event store
    and its resumability — would need the replicas to share that store, i.e. a Redis
    in front of a read-only public tool. `json_response=True` for the same reason:
    every one of the five tools answers in one shot, so an SSE stream would be a
    long-lived connection carrying exactly one message.

    ## The Host check is passed EXPLICITLY, because its default is a trap

    Measured on 2026-09-13 against the SDK (2.2.0), and this is the single most
    expensive thing to get wrong in this file because it fails only once deployed:

    | how the app is built | `Host: mcp.lowlevel.now` | `Host: 192.0.2.7:8004` |
    |---|---|---|
    | the default (`host="127.0.0.1"`, nothing passed) | **421** | **421** |
    | `host="0.0.0.0"`, nothing passed | 200 — and so does `evil.example.com` | 200 |
    | `host="0.0.0.0"` + `allowed_hosts` (this) | 200 | 421, and `/healthz` 200 |

    The first row is what anybody writes first: `streamable_http_app()`'s `host`
    defaults to `127.0.0.1`, and the SDK reads that as «this is a local server» and
    turns DNS-rebinding protection on with `allowed_hosts=["127.0.0.1:*",
    "localhost:*", "[::1]:*"]`. Behind a Gateway that forwards the real `Host`, that
    is a 421 on every single request, with a body of four words and no clue that a
    default did it.

    The second row is the shape somebody reaches for to make the first row stop, and
    it silently turns the protection OFF — `TransportSecurityMiddleware` disables
    itself when no settings are given, for backwards compatibility.

    So the protection is turned on by hand with this environment's own names. It
    also means an in-cluster caller using the Service name gets a 421 unless that
    name is in the list, which is correct and is why the setting is a list.
    """
    return server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        # Anything but a localhost literal, so the SDK does not install its own
        # localhost-only policy over the one below.
        host="0.0.0.0",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
            # **Origins are left OPEN and that is not an oversight.** `Origin` is a
            # browser's header, and this server has no browser caller: the web talks
            # to the API server-side and an MCP client is a program. The SDK treats an
            # ABSENT origin as fine (`_validate_origin` returns early), so listing
            # origins here would refuse the browsers we do not serve while changing
            # nothing for the callers we do. The day a browser-based client exists it
            # is a decision with its own conversation — enumerated origins, never a
            # wildcard beside credentials, which is ADR-055's rule about CORS.
            allowed_origins=[],
        ),
    )
