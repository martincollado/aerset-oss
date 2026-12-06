# SPDX-License-Identifier: AGPL-3.0-or-later
"""Our fixed lines, in the language of the account that receives them (issue #521).

The audit of 2026-10-31 found a family of sentences that are ours, are not regulation, and
reached an English studio in Spanish: the provenance of a figure («Previsión: Open-Meteo»,
«Zonas y NOTAM: ENAIRE. La última palabra la tiene su visor oficial.», «Fuente: © Ministerio
… (MITECO)») and the two fixed sentences of the spot classifier. They are written in
~17 places as module constants, Pydantic field defaults and `ctx.Source(...)` — and the
classifier's are FROZEN into `spots.classification` — so there is no single place where a
language is known when they are made.

## What this does, and what it does not

For an account whose language is not the default, a JSON response is read once on the way
out, and every string that IS EXACTLY one of `messages.FIXED_LINES` is replaced by its
translation. Nothing is rewritten at rest: the producers, the stored snapshots, the flight
sheet, the PDFs and the authority mails keep printing the Spanish text, which is what
`test_fixed_lines.py` crosses against the real constants.

It is a whole-string match against a closed list, never a substring or a fuzzy one, so it
cannot touch a sentence that merely resembles one (a zone's own words, a rule's text, a
citation: those are the regulation and are never in the list).

## Cases where it does nothing, on purpose

  - No stamped language (`request.state.locale` is set by `current_principal`; a public
    route has none) or the default language.
  - Not `application/json`, or compressed already: SSE, files, images, PDFs pass untouched.
  - A `HEAD` request (no body to rewrite).
  - **`Cache-Control: public`**: a shared cache would keep the first reader's language for
    everybody. Those responses stay as the route made them.
  - A body that contains none of the lines (checked as bytes before any JSON is parsed),
    so a large GeoJSON for an English reader costs a substring scan, not a round trip
    through `json`.
"""

from __future__ import annotations

import json
from typing import Any

from aerset_domain.language import DEFAULT_LOCALE
from aerset_domain.messages import fixed_lines_for


def _replace(value: Any, lines: dict[str, str]) -> Any:
    if isinstance(value, str):
        return lines.get(value, value)
    if isinstance(value, list):
        return [_replace(v, lines) for v in value]
    if isinstance(value, dict):
        return {k: _replace(v, lines) for k, v in value.items()}
    return value


def speak_fixed_lines(body: bytes, locale: str) -> bytes:
    """`body` (a JSON document) with our fixed lines in this language, or `body` as it was."""
    lines = fixed_lines_for(locale)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    if not lines:
        return body
    # Cheap pre-check, in the two spellings a JSON encoder may have produced (raw UTF-8, or
    # `\\uXXXX` escapes): most responses carry none of the lines and are not parsed.
    if not any(
        spanish.encode() in body or json.dumps(spanish).encode() in body for spanish in lines
    ):
        return body
    try:
        document = json.loads(body)
    except ValueError:
        return body
    return json.dumps(_replace(document, lines), ensure_ascii=False, separators=(",", ":")).encode()


class FixedLinesMiddleware:
    """Pure ASGI: holds a JSON response, replaces our fixed lines, fixes `content-length`."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start: dict | None = None
        chunks: list[bytes] = []
        holding = False

        async def wrapper(message) -> None:
            nonlocal start, holding
            if message["type"] == "http.response.start":
                # **Decided HERE, at the start, from the language the handler stamped.**
                # A Spanish (or unstamped) reader — nearly every response — is passed
                # through untouched and unbuffered, so any route that streams a JSON body
                # keeps streaming for them; only an account that reads another language
                # holds the body, and only a JSON one that no shared cache may keep.
                locale = (scope.get("state") or {}).get("locale", DEFAULT_LOCALE)
                headers = {k.lower(): v for k, v in message.get("headers", [])}
                holding = (
                    locale != DEFAULT_LOCALE
                    and scope.get("method") != "HEAD"
                    and headers.get(b"content-type", b"").startswith(b"application/json")
                    and b"content-encoding" not in headers
                    and b"public" not in headers.get(b"cache-control", b"")
                )
                if holding:
                    start = message
                    return
            elif message["type"] == "http.response.body" and holding:
                chunks.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                body = speak_fixed_lines(
                    b"".join(chunks), (scope.get("state") or {}).get("locale", DEFAULT_LOCALE)
                )
                assert start is not None
                headers = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
                headers.append((b"content-length", str(len(body)).encode()))
                await send({**start, "headers": headers})
                await send({"type": "http.response.body", "body": body})
                return
            await send(message)

        await self.app(scope, receive, wrapper)
