# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one way this process reaches anything: a GET to our own API.

## Why there is no database here

`apps/mcp` has no `DATABASE_URL`, imports no ORM model and never sees a row. What
it serves comes from `/v1/public/*`, which means every decision about isolation,
about rate limits and about what «public» means has already been taken in the API
and cannot be taken differently here. A second process reading the same tables
would be a second place where RLS can be got wrong — and this one faces the whole
internet with no credential, which is exactly the process that must not be able to
make that mistake.

The consequence, said plainly: **this file cannot widen what is public.** If a tool
returns something it should not, the fix is in `apps/api`, and the same fix closes
it for the web and the phone at the same time.

## Every failure is an ANSWER, and never an exception

A tool that raises hands the caller a protocol error, and an agent turns a protocol
error into «the service is broken» or, worse, into its own guess. So there is one
shape for everything that can go wrong — the upstream is down, it answered 500, it
answered 422 because the caller sent a bad argument — and that shape is a result
with `available: false` and a note saying which of the three happened. It is the
same rule the routes themselves follow: fail towards «I do not know», never towards
«there is nothing».

The only thing that travels verbatim from the API is a **422's field list**, because
that one IS the caller's fault and naming the field is what lets an agent fix its
own call instead of retrying it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx2
import structlog

log = structlog.get_logger()

#: What a caller is told when the API could not be reached or did not answer
#: usefully. It says WHERE the gap is, because an agent that knows the difference
#: between «we have no sources on this» and «we could not read our sources» can
#: report it, and one that is only told «unavailable» will paper over it.
UPSTREAM_NOTE = (
    "No se pudo leer nuestra propia fuente en este momento, así que esta respuesta "
    "no dice nada sobre la normativa: no es una ausencia en las fuentes, es una "
    "ausencia de consulta. Vuelve a intentarlo, y para una decisión de vuelo usa el "
    "visor oficial de ENAIRE y la sede de AESA."
)


#: What the studio door's refusals mean to the caller, by status. The key never appears.
KEY_REFUSALS = {
    401: (
        "La clave no es válida (inexistente, revocada, caducada o de otra persona que ya no "
        "está en el estudio). Crea una nueva en Aerset."
    ),
    402: (
        "Este estudio no incluye el MCP del estudio en su plan o edición. No es un fallo: "
        "es una capacidad que su plan no abre."
    ),
    403: "Esta clave no tiene el alcance `mcp:studio`. Crea una con ese alcance.",
    429: "Demasiadas peticiones seguidas con esta clave. Espera unos segundos y reintenta.",
}


@dataclass(frozen=True)
class Answer:
    """What an upstream call produced: the payload, or why there is none.

    `payload` is `None` exactly when `note` is not, and the two are never both set.
    A dataclass rather than a tuple so a caller cannot silently unpack it the wrong
    way round — which would read a failure as data.
    """

    payload: dict[str, Any] | list[Any] | None = None
    note: str | None = None
    #: Present only for a 422. It is the caller's own mistake, so its detail is the
    #: one thing worth passing on verbatim.
    invalid: list[Any] | None = None
    #: The API's refusal `code` when the studio door refused the key (401, 402, 403, 429).
    code: str | None = None

    @property
    def available(self) -> bool:
        return self.payload is not None


class Api:
    """A thin client over `/v1/public/*`. One instance per process.

    The `AsyncClient` is held open for the life of the server rather than created
    per call: the MCP server is long-lived and a new client per tool call throws
    away the connection pool and the TLS handshake on every question. It is closed
    by the server's lifespan.
    """

    def __init__(
        self,
        base_url: str,
        *,
        timeout_s: float,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        # `base_url` without a trailing slash and paths with a leading one, so the
        # join is unambiguous. httpx2's own base-URL join drops the last path segment
        # when the base has no trailing slash, which is the kind of thing that only
        # shows up when somebody configures `API_URL` with a path.
        self._base = base_url.rstrip("/")
        # `transport` is the test seam and it is here rather than in a monkeypatch of
        # `_client`: a substituted attribute is a test that passes when the attribute
        # is renamed, whereas a parameter is part of the contract. Production passes
        # nothing and gets httpx2's own transport.
        self._client = httpx2.AsyncClient(
            timeout=timeout_s, follow_redirects=False, transport=transport
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        bearer: str | None = None,
    ) -> Answer:
        """A GET, with every failure folded into an `Answer`.

        **`follow_redirects=False` is deliberate.** Nothing under `/v1/public/*`
        redirects, so a 3xx here means the request did not reach the route it named
        — a misconfigured `API_URL` pointing at the web, for instance, which answers
        the studio's paths with a login redirect. Following it would turn that into
        an HTML page parsed as JSON and reported as «no data», i.e. a configuration
        mistake dressed up as an empty corpus.

        `bearer` is the studio MCP's door (#295): the CALLER's own key, forwarded as it
        came and never stored or logged. The public tools pass nothing.
        """
        cleaned = {k: v for k, v in (params or {}).items() if v is not None}
        return await self._request("GET", path, params=cleaned, bearer=bearer)

    async def post(self, path: str, body: dict[str, Any], *, bearer: str | None = None) -> Answer:
        """A POST of JSON, for the studio's DRAFT door (it validates and never writes)."""
        return await self._request("POST", path, json_body=body, bearer=bearer)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        bearer: str | None = None,
    ) -> Answer:
        headers = {"Authorization": f"Bearer {bearer}"} if bearer else None
        try:
            response = await self._client.request(
                method,
                f"{self._base}{path}",
                params=params,
                json=json_body,
                headers=headers,
            )
        except Exception as exc:
            # The URL is logged and the parameters are not: a query string is
            # user-supplied text and `observability.py` says that is never written.
            log.warning("mcp_upstream_unreachable", path=path, error=str(exc))
            return Answer(note=UPSTREAM_NOTE)

        if bearer and response.status_code in KEY_REFUSALS:
            # The studio door's own answers: the key is the caller's, so what the API says
            # about it (a code, never the key) is passed on, and the note says what to do.
            code = None
            try:
                code = response.json().get("code")
            except Exception:
                code = None
            log.info("mcp_key_refused", path=path, status=response.status_code, code=code)
            return Answer(note=KEY_REFUSALS[response.status_code], code=code)

        if response.status_code == 422:
            try:
                detail = response.json().get("detail")
            except Exception:
                detail = None
            log.info("mcp_upstream_rejected_arguments", path=path)
            return Answer(
                note=(
                    "Los argumentos de esta llamada no son válidos para nuestra API. "
                    "El detalle dice qué campo; corrígelo y vuelve a llamar."
                ),
                invalid=detail if isinstance(detail, list) else None,
            )

        if response.status_code >= 400:
            log.warning("mcp_upstream_error", path=path, status=response.status_code)
            return Answer(note=UPSTREAM_NOTE)

        try:
            return Answer(payload=response.json())
        except Exception:
            log.warning("mcp_upstream_not_json", path=path, status=response.status_code)
            return Answer(note=UPSTREAM_NOTE)
