# SPDX-License-Identifier: AGPL-3.0-or-later
"""The logging setup, one only, for the three services.

## Why this file exists

structlog was already in the three applications and was used in 36 files. What
was missing was not adopting it: it was everything that makes it worth anything.

- **The API and the back office never configured it.** With no
  `structlog.configure()` the default configuration applies, which is
  `ConsoleRenderer`: coloured text for a human with a terminal in front of them.
  In a pod that is a line no aggregator knows how to split into fields, and
  filtering by tenant is impossible.
- **The worker did configure it, and still emitted TWO formats.** Its own came
  out in JSON, but Asyncz, uvicorn and httpx2 write through the standard
  library's `logging`, which went another way and with another look
  (`[2026-08-11 08:09:50,353] INFO in base: ...`). A stream with two formats
  parses badly both times.
- **Nobody logged the requests.** That is the hole that cost hours: when
  something failed in production there was no way to know what had been asked
  for, so the only way out was reproducing it with `curl` by hand against
  production.

## What it mounts

`setup_logging()` leaves ONE output, in JSON, on stdout, with the same fields in
the three processes — and **puts the standard library's `logging` through the
same pipe**, so a line from Asyncz or from uvicorn comes out with the same
format and the same context fields as one of ours. That is what fixes the
worker's mixed stream, and it is not cosmetic: the day uvicorn spits out an
error, that error will carry the `request_id` of the request that caused it.

`RequestLogMiddleware` is pure ASGI, importing neither Starlette nor FastAPI.
That is what lets this live here: `packages/shared-domain` may not import from
`apps/*` and has no reason to carry a web framework. It serves the API, the back
office and the worker's panel alike, which are three different ASGI
applications.

## Where it lives and why here

In `shared-domain` because the three applications already depend on this package
and already declare `structlog`; putting it in a fourth package would be one more
`pyproject.toml` for 300 lines that import nothing of ours. This module only uses
the standard library and structlog, so it does not break the rule that the domain
must not depend on the applications.

## What is NEVER logged, decided and not by oversight

1. **Secrets.** `censor_sensitive` redacts the value of any field whose name
   sounds like a credential (`token`, `secret`, `cookie`, `authorization`,
   `password`, `api_key`, `credential`, `signature`, `private_key`). It only
   redacts **strings**: a secret is always text, and `revoked=3` or
   `input_tokens=184` are counts that have to stay readable. It is a safety net,
   not the plan: the plan is not to write them, and this is here for the day
   somebody does it by accident.
2. **The query string.** Never. The path is logged and only the path. A
   `?token=...` in the URL ends up in everybody's access log, and this
   repository has already seen credentials travelling by querystring (the
   extension's `redirect_uri`). And whatever looks like an email address is
   scrubbed from the path, because there is at least one endpoint that carries it
   there (`DELETE /v1/invites/{email}`, in the back office).
3. **The headers and the bodies.** Neither of the request nor of the response.
   The body of a request to this API carries a client's documents, a shoot's
   coordinates and questions to the assistant.
4. **The caller's IP.** It is personal data and it is not needed for what these
   logs solve, which is «qué le pasó a ESTA petición».
5. **The email, in the automatic context.** And here there is an explicit
   decision that departs from LangSmith on purpose. A LangSmith trace carries the
   email (see `agent/tracing.py`) because there are few of them, they are opt-in
   and they are read by hand. An application log is the opposite: it comes out on
   EVERY line of EVERY request, it is retained and anybody with access to the
   aggregator reads it. With the email in the context, the log store becomes a
   complete file of personal data. `tenant_id` and `user_id` are what join with
   our tables, and the email comes out of there with one query when it is really
   needed.

   This does NOT withdraw the emails somebody wrote by hand on a specific line
   —`studio_invite_added`, `catalog_proposal_approved`, `by=admin.email`—: those
   are few, deliberate and are the trace of who moved money or accesses. The rule
   is about the automatic context, which is the one that multiplies.

## Two things the AGGREGATOR imposes, and both were measured against production

Writing JSON is not enough: it has to be written with the names whoever stores it
expects. These two came out of looking in VictoriaLogs at what had really arrived
the day after the setup (issue #93), not out of reading documentation.

1. **The message goes in `_msg`, not in `event`.** VictoriaLogs calls the message
   field `_msg` and free-text search goes against it and only against it.
   structlog's `JSONRenderer` writes `event`, so **every line of ours arrived
   with `_msg` set to the literal `missing _msg field; see …`** and searching for
   `http_request` found nothing. It could all be seen with a filter by field
   (`event:="http_request"`), which is what nobody writes when they are looking
   at an incident. `EventRenamer` puts it where it belongs, and only in the
   `json` branch: `ConsoleRenderer` needs `event` to paint the line in the
   terminal.

2. **`env` and not `environment`, because `environment` is already taken.** The
   collector adds its own Kubernetes labels to the record —`cluster`,
   `namespace`, `pod`, `container`, `node`, `job`… and `environment`—, and
   production's are worth `production` while ours are worth `pro`. Two sources
   writing the SAME name with DIFFERENT values: measured in the same pod and in
   the same minute, one line arrived with `environment=pro` and the next with
   `environment=production`. Which one wins is not defined, so filtering by
   environment returned an arbitrary subset — the worst possible result, which is
   the one that looks like it works. Nobody else writes `env`.

   Careful when adding new fields for this same reason: `job` is the collector's,
   and that is why the worker binds `job_id` and not `job`.

## The cost, which is a requirement and not a detail

One log per turn of a loop fills a disk. The rules:

- **One line per request**, at the end, not two. A `request_started` doubles the
  volume to say something the final line already says.
- **The probes are not logged at INFO.** `/healthz` every few seconds by two
  replicas is most of the volume of a quiet service. It goes to DEBUG.
- **Asyncz goes down to WARNING.** It wrote two lines per heartbeat, every
  minute: 2.880 a day to say the heartbeat beat, a fact that is in
  `worker_heartbeat` anyway. In exchange, `recorded()` logs the start and the end
  of every real job: 12 lines a day instead of 2.880.
"""

from __future__ import annotations

import logging
import re
import sys
import time
import uuid
from collections.abc import Generator, MutableMapping
from contextlib import contextmanager
from typing import Any

import structlog

__all__ = [
    "MSG_FIELD",
    "REQUEST_ID_HEADER",
    "UNHANDLED_500_BODY",
    "RequestLogMiddleware",
    "bind_principal",
    "censor_sensitive",
    "current_request_id",
    "job_context",
    "new_request_id",
    "setup_logging",
]

#: The header the request identifier comes in and goes out by.
#:
#: It is ACCEPTED if it comes from outside and it is always RETURNED in the
#: response. The first is what will let a request be followed across several
#: services the day one calls another (today it does not happen: the web is the
#: only client and it does not propagate it yet). The second is what lets
#: somebody paste the identifier of their error into a ticket and go straight to
#: its line.
REQUEST_ID_HEADER = "x-request-id"

#: The field the message goes in on the JSON output.
#:
#: `_msg` because it is the one VictoriaLogs uses for free-text search, which is
#: the first thing somebody types in an incident. With structlog's `event` the
#: lines arrived with `_msg` filled in by the store with its own warning that the
#: field was missing, and searching for `http_request` returned nothing with
#: thousands of them in front of it. Measured in production on 2026-08-11.
MSG_FIELD = "_msg"

#: Field names whose value is redacted. Compared by SUBSTRING and in lower case,
#: so that `session_token`, `stripe_webhook_secret` and `authorization` fall
#: without having to enumerate them.
SENSITIVE_KEY_PARTS = (
    "apikey",
    "api_key",
    "authorization",
    # The studio's own provider key (#612): `byok_key`, `x-aerset-byok-key` and the reserve's.
    # Headers are never logged, but a field written by hand under that name must not leak.
    "byok_key",
    "byok-key",
    "byok_reserve_key",
    "cookie",
    "credential",
    "passwd",
    "password",
    "private_key",
    "secret",
    "signature",
    "token",
)

REDACTED = "<censurado>"

#: Libraries that talk too much. `httpx2`/`httpcore2` write one line per outgoing
#: HTTP request, and the corpus ingestion does hundreds in a row. `asyncz` writes
#: two per job run, the heartbeat of every minute included. See the note on cost
#: in the module docstring.
#:
#: **The v1 names stay and that is not leftovers.** Our own code moved to `httpx2`
#: (2026-09-17), but `google-genai` and `huggingface-hub` still import `httpx`, so
#: both loggers can emit inside the same process. Dropping `httpx`/`httpcore` here
#: would bring that back one line per call, silently: nothing fails, the log store
#: just grows. Measured the same day: `httpx2` logs under `logging.getLogger("httpx2")`
#: and `httpcore2` under `httpcore2.<module>`, so the v2 names are NOT covered by
#: the v1 entries -- a prefix match is what `logging` does, and `httpx` is not a
#: prefix of `httpx2` in that hierarchy (the separator is a dot).
NOISY_LOGGERS = (
    "asyncz",
    "botocore",
    "boto3",
    "google",
    "httpcore",
    "httpcore2",
    "httpx",
    "httpx2",
    "multipart",
    "python_multipart",
    "sqlalchemy.engine",
    # The Stripe SDK writes TWO lines at INFO per call, with the URL and its
    # parameters. The panel makes four calls to paint one screen, so that was
    # eight lines per request from one person looking at a table.
    "stripe",
    "urllib3",
)

#: What goes in front of every line without anybody asking for it. Kept in module
#: variables and NOT in contextvars on purpose: the middleware clears the
#: contextvars at the start of every request, and this has to survive that.
_service = "desconocido"
_environment = "local"


def _add_service(_logger: Any, _method: str, event_dict: MutableMapping[str, Any]) -> Any:
    """Who writes and where it runs. Without this, three services in the same
    aggregator are one indistinguishable stream.

    **`env` and not `environment`**: the Kubernetes collector already writes a
    field with that name and with ANOTHER value (`production` against our `pro`).
    See section 2 of the module docstring — it is measured, not assumed.
    """
    event_dict.setdefault("service", _service)
    event_dict.setdefault("env", _environment)
    return event_dict


def censor_sensitive(_logger: Any, _method: str, event_dict: MutableMapping[str, Any]) -> Any:
    """Redacts the value of the fields that sound like a credential.

    It only touches **strings**. A secret is always text, and respecting the
    numbers is what stops `revoked=3` or `input_tokens=184` —counts that have to
    stay readable— disappearing for being called what they are called.
    """
    for key, value in event_dict.items():
        if not isinstance(value, str):
            continue
        lowered = key.lower()
        if any(part in lowered for part in SENSITIVE_KEY_PARTS):
            event_dict[key] = REDACTED
    return event_dict


def _shared_processors() -> list[Any]:
    return [
        # The context of the request (or of the job) first: whatever is bound
        # there has to come out on ALL the lines inside it, ours or a library's.
        structlog.contextvars.merge_contextvars,
        _add_service,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        # UTC and not local time: the pods run in Europe/Madrid and the
        # aggregator does not, and two zones in the same stream order the events
        # wrong.
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        # Last of the shared chain, so it also redacts whatever the previous
        # processors have added.
        censor_sensitive,
    ]


def setup_logging(
    *,
    service: str,
    environment: str = "local",
    level: str = "INFO",
    fmt: str = "json",
) -> None:
    """Leaves the process writing JSON on stdout, structlog and `logging` together.

    Idempotent: it replaces the root handlers instead of adding to them, so
    calling it twice (or granian's reloader, which reimports the module) does not
    duplicate every line.

    `fmt="console"` gives back the readable renderer, and it exists only for a
    human with a terminal in front of them. **In stg and pro it has to be
    `json`**: the default value already is, so a deployment that forgets the
    variable fails towards the right thing.
    """
    global _service, _environment
    _service = service
    _environment = environment

    numeric_level = logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
    shared = _shared_processors()

    consola = fmt.lower() == "console"
    renderer: Any = (
        structlog.dev.ConsoleRenderer() if consola else structlog.processors.JSONRenderer()
    )
    # The message under the name the aggregator looks for, and ONLY in JSON:
    # `ConsoleRenderer` paints the line out of `event` and with the field renamed
    # it would produce the timestamp, the level and no text at all. See section 1
    # of the module docstring.
    rename_message: list[Any] = [] if consola else [structlog.processors.EventRenamer(MSG_FIELD)]

    structlog.configure(
        processors=[
            *shared,
            structlog.processors.UnicodeDecoder(),
            # It does not render: it packs the dictionary so the
            # `ProcessorFormatter` below finishes processing it. That is what
            # makes our lines and `logging`'s end up in the SAME formatter.
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        # What is applied to a record that does NOT come from structlog (uvicorn,
        # Asyncz, SQLAlchemy). Without this those lines would come out in JSON
        # but with no `service`, no `environment` and —what matters— no
        # `request_id`.
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            # Here and not in `structlog.configure`: the standard library's
            # `logging` lines go through this formatter TOO, and a uvicorn line
            # has to come out with the message in the same field as one of ours
            # or the search finds half an incident.
            *rename_message,
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(numeric_level)

    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(max(numeric_level, logging.WARNING))

    # Let the startup itself be written down: it is the first line of every pod
    # and it is what confirms, by looking at the log, that this setup was applied
    # at all.
    structlog.get_logger(__name__).info(
        "logging_configured", level=level.upper(), fmt=fmt.lower(), noisy_muted=len(NOISY_LOGGERS)
    )


# --- Context ----------------------------------------------------------------


def new_request_id() -> str:
    """A new identifier. `uuid4` in hexadecimal, with no hyphens.

    With no hyphens because it is what gets copied and pasted into a log search,
    and a hyphen splits the word in some of them (Loki among them).
    """
    return uuid.uuid4().hex


def current_request_id() -> str:
    """The identifier of the request being served, or the empty string.

    It exists because the `request_id` does not only go to the log: there are
    responses that have to CARRY IT WRITTEN so whoever receives them can paste it
    into a ticket, and what gets painted on a screen cannot come out of somebody
    remembering to generate it again. It lives here and not in whoever uses it
    because this module is the owner of the concept: it mints it, accepts it by
    header, returns it and binds it.

    **Empty is a legitimate answer and not a failure**: outside a request —the
    worker, a script, the evaluation bench— there is no unit of work with an
    identifier, and whoever reads it has to decide what to do without it instead
    of receiving an invented one that appears in no log.
    """
    bound = structlog.contextvars.get_contextvars().get("request_id", "")
    return bound if isinstance(bound, str) else ""


#: What is admitted of an identifier arriving from outside. A header is written
#: by the caller, so without bounding it every log line can be inflated with
#: 8 kB, or control characters can be pushed into the stream. Whatever does not
#: match is thrown away and one of ours is generated.
_ID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def _clean_request_id(raw: str | None) -> str:
    return raw if raw and _ID_OK.match(raw) else new_request_id()


#: An email address inside a PATH. It is not hypothetical: the back office has
#: `DELETE /v1/invites/{email}`, so logging the path as it comes would put an
#: invitee's address into everybody's access log. It is substituted instead of
#: throwing the whole path away, so which endpoint it was is not lost.
_EMAIL_IN_PATH = re.compile(r"[^/@\s]+@[^/@\s]+\.[^/@\s]+")


def _scrub_path(path: str) -> str:
    return _EMAIL_IN_PATH.sub("<email>", path)


def bind_principal(*, user_id: str, tenant_id: str = "", role: str = "") -> None:
    """Binds who the caller is to the rest of the lines of this request.

    **Identifiers, never the email.** The why is in the module docstring,
    section 5: it is the difference between a log and a file of personal data.

    Empty ones are not bound, same criterion as `Tracing.metadata` in
    `agent/tracing.py`: a field that is present and blank reads as «sabemos que
    no hay nada», and here it would mean «nadie lo rellenó». The back office does
    not bind `tenant_id` because it has none — it reads across tenants on purpose
    (ADR-016), and faking a tenant there would be lying on the line that is used
    to audit.
    """
    fields = {"user_id": user_id, "tenant_id": tenant_id, "role": role}
    structlog.contextvars.bind_contextvars(**{k: v for k, v in fields.items() if v})


@contextmanager
def job_context(job_id: str, run_id: int | None) -> Generator[None]:
    """Binds a worker job and its concrete run.

    The `request_id`'s equivalent for the worker: in the API the unit of work is
    the request, here it is the run. `run_id` IS the `job_runs` row, so the log
    line and the table row join by themselves.

    It is `None` when the record in the database failed, and the job carries on
    anyway — see `recording.py`. Then only `job_id` is bound: better a less
    precise unit than none.
    """
    fields: dict[str, Any] = {"job_id": job_id}
    if run_id is not None:
        fields["run_id"] = run_id
    with structlog.contextvars.bound_contextvars(**fields):
        yield


# --- Middleware ASGI --------------------------------------------------------


#: The body of the last-ditch 500. Byte for byte Starlette's own
#: `PlainTextResponse("Internal Server Error", 500)`, so a client cannot tell
#: which of the two wrote it — measured against the local stack: 21 bytes,
#: `text/plain; charset=utf-8`.
UNHANDLED_500_BODY = b"Internal Server Error"


class RequestLogMiddleware:
    """One line per request, with its identifier bound to everything inside it.

    Pure ASGI and with no framework dependency, so it serves the API, the back
    office and the worker's panel alike, which are three different applications.

    **It observes, and it only intervenes when nobody has answered.** It does not
    swallow the exception: it logs it and re-raises it untouched, so the
    framework's error handling behaves exactly as it does without this in front.
    What it adds to the response is the `x-request-id` header — and, in the one
    case where that header would not arrive at all, the whole response.

    ## Why a 500 came out WITHOUT the identifier, measured before touching it

    Starlette mounts `ServerErrorMiddleware` as the OUTERMOST layer
    (`build_middleware_stack`: `[ServerErrorMiddleware] + user_middleware +
    [ExceptionMiddleware]`), so an `app.add_middleware(RequestLogMiddleware)`
    lands INSIDE it. An unhandled exception rises up to there and that layer
    writes its own 500 straight to the server's `send`, **never through the
    wrapper that adds the header**. Measured on the local compose on 2026-08-14
    against the real API: a 200 comes out with `x-request-id` and the 500 comes
    out with three headers, none of them that one — precisely the response
    somebody needs to paste into a ticket, and with the `http_request_failed`
    line already written under that very identifier.

    ## Why the fix is here and not three times

    The three applications mount this in one of TWO positions, and one change
    covers both:

    - **Inside `ServerErrorMiddleware`** (the API and the back office, via
      `add_middleware`). The response is written through the `send` we were
      given, which **is** that layer's `_send`, so its `response_started` flips
      to `True` and it does not answer again: no double response, and the
      exception is still re-raised so the server can log it.
    - **Outermost** (the worker's panel, which wraps the Lilya application by
      hand). There is nobody above it there, so without this the exception
      reaches the ASGI server and the client is left with no response at all, or
      with whatever the server makes up.

    ## What it costs, written down because it is real

    The response written here is Starlette's own, copied, so with `debug` on its
    traceback page would be lost, and an application registering a global handler
    for `Exception` would see its response preempted. Neither is the case in any
    of the three today (measured: zero `debug=` and zero
    `add_exception_handler(Exception`). It intervenes ONLY when no response has
    started, which is exactly the case where the client currently gets something
    written by somebody else and with no header.
    """

    def __init__(self, app: Any, *, quiet_prefixes: tuple[str, ...] = ("/healthz",)) -> None:
        self.app = app
        #: Paths that are logged at DEBUG. The Kubernetes probes call every few
        #: seconds and per replica; at INFO they would be almost all the volume.
        self.quiet_prefixes = quiet_prefixes
        self._log = structlog.get_logger("aerset.request")

    @staticmethod
    async def _answer_500(send: Any, request_id: str) -> None:
        """The 500 nobody else wrote, carrying the identifier of its log line.

        Same status, same body and same content type as Starlette's default, so
        what the client sees does not change — only that it can now name the
        request that failed.

        It writes through the raw `send` and not through `send_wrapper`: the
        header is spelled out here anyway, and going around the wrapper keeps the
        two paths that add it from ever being able to add it twice.

        A failure of `send` itself is swallowed on purpose. It means the client
        is already gone, and the exception that matters is the one this is about
        to re-raise — masking it with a broken socket would lose the incident.
        """
        headers = [
            (b"content-type", b"text/plain; charset=utf-8"),
            (b"content-length", str(len(UNHANDLED_500_BODY)).encode()),
            (REQUEST_ID_HEADER.encode(), request_id.encode()),
        ]
        try:
            await send({"type": "http.response.start", "status": 500, "headers": headers})
            await send({"type": "http.response.body", "body": UNHANDLED_500_BODY})
        except Exception:  # pragma: no cover - the client hung up
            pass

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v for k, v in scope.get("headers", [])}
        incoming = headers.get(REQUEST_ID_HEADER)
        request_id = _clean_request_id(incoming.decode("latin-1") if incoming else None)

        path = _scrub_path(scope.get("path", ""))
        method = scope.get("method", "")

        # Clear BEFORE binding. Every request runs in its own task and inherits a
        # copy of the context of whoever created it; without this, whatever one
        # request bound could show up in the next one.
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=method,
            # The path, and ONLY the path: the query string is never logged.
            path=path,
        )

        status = 500
        started = time.perf_counter()
        answered = False

        async def send_wrapper(message: Any) -> None:
            nonlocal status, answered
            if message["type"] == "http.response.start":
                status = message["status"]
                answered = True
                # Returning the identifier is what lets somebody paste it into a
                # ticket and go straight to its line.
                message["headers"] = [
                    *message.get("headers", []),
                    (REQUEST_ID_HEADER.encode(), request_id.encode()),
                ]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            self._log.error(
                "http_request_failed",
                status=500,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
                exc_info=True,
            )
            if not answered:
                # The one intervention, and only where the header would
                # otherwise never reach the client. See the class docstring for
                # why writing it through `send` is what keeps the layer above
                # from answering a second time.
                await self._answer_500(send, request_id)
            # Re-raised untouched either way. This is observability: the server
            # still gets to log the traceback, and a test client still gets to
            # see the real exception instead of a tidy 500.
            raise

        quiet = any(path.startswith(p) for p in self.quiet_prefixes)
        nivel = "error" if status >= 500 else ("debug" if quiet else "info")
        getattr(self._log, nivel)(
            "http_request",
            status=status,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
