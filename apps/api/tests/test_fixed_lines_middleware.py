# SPDX-License-Identifier: AGPL-3.0-or-later
"""The middleware swaps our fixed lines for an English account and for nobody else (#521)."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from starlette.testclient import TestClient

from aerset_api.fixed_lines import FixedLinesMiddleware, speak_fixed_lines
from aerset_domain.forecast_models import MODELS

LINE = MODELS["best_match"].attribution  # "Previsión: Open-Meteo"
ZONE_WORDS = "Zona prohibida · Datos NO AIP"


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(FixedLinesMiddleware)

    def stamp(request: Request, locale: str | None) -> None:
        if locale:
            request.state.locale = locale

    @app.get("/{locale}/json")
    def as_json(locale: str, request: Request):
        stamp(request, None if locale == "none" else locale)
        return {
            "attribution": LINE,
            "sources": [{"name": LINE}],
            "zone": ZONE_WORDS,
            "note": f"{LINE} (and more)",
        }

    @app.get("/{locale}/public")
    def public(locale: str, request: Request):
        stamp(request, locale)
        return JSONResponse({"attribution": LINE}, headers={"Cache-Control": "public, max-age=60"})

    @app.get("/{locale}/stream")
    def stream(locale: str, request: Request):
        stamp(request, locale)

        def parts():
            yield b'{"attribution":'
            yield json.dumps(LINE, ensure_ascii=False).encode()
            yield b"}"

        return StreamingResponse(parts(), media_type="application/json")

    @app.get("/{locale}/text")
    def text(locale: str, request: Request):
        stamp(request, locale)
        return PlainTextResponse(LINE)

    return app


@pytest.fixture
def client() -> TestClient:
    return TestClient(_app())


def test_an_english_account_gets_the_line_in_english(client: TestClient) -> None:
    body = client.get("/en/json").json()
    assert body["attribution"] == "Forecast: Open-Meteo"
    assert body["sources"] == [{"name": "Forecast: Open-Meteo"}]


def test_only_a_whole_string_is_swapped_never_a_substring(client: TestClient) -> None:
    body = client.get("/en/json").json()
    assert body["note"] == f"{LINE} (and more)"
    assert body["zone"] == ZONE_WORDS, "a zone's own words are never ours to translate"


def test_a_spanish_or_unstamped_reader_is_untouched(client: TestClient) -> None:
    assert client.get("/es/json").json()["attribution"] == LINE
    assert client.get("/none/json").json()["attribution"] == LINE


def test_content_length_follows_the_new_body(client: TestClient) -> None:
    response = client.get("/en/json")
    assert int(response.headers["content-length"]) == len(response.content)


def test_a_shared_cache_response_is_left_alone(client: TestClient) -> None:
    assert client.get("/en/public").json()["attribution"] == LINE


def test_a_streamed_json_body_is_swapped_for_english_and_untouched_for_spanish(
    client: TestClient,
) -> None:
    assert client.get("/en/stream").json() == {"attribution": "Forecast: Open-Meteo"}
    assert client.get("/es/stream").json() == {"attribution": LINE}


def test_a_head_request_is_not_touched(client: TestClient) -> None:
    response = client.head("/en/json")
    assert response.status_code in (200, 405) and response.content == b""


def test_non_json_is_left_alone(client: TestClient) -> None:
    assert client.get("/en/text").text == LINE


def test_the_pre_check_catches_both_spellings_of_the_line() -> None:
    raw = json.dumps({"a": LINE}, ensure_ascii=False).encode()
    escaped = json.dumps({"a": LINE}).encode()
    assert LINE.encode() in raw and b"\\u" in escaped, "the probe needs an accent to bite"
    for body in (raw, escaped):
        assert json.loads(speak_fixed_lines(body, "en")) == {"a": "Forecast: Open-Meteo"}
    assert speak_fixed_lines(b'{"a": 1}', "en") == b'{"a": 1}'
    assert speak_fixed_lines(b"not json " + LINE.encode(), "en") == b"not json " + LINE.encode()
