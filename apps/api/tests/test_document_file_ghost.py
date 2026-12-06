# SPDX-License-Identifier: AGPL-3.0-or-later
"""A `documents` row whose object is gone, and the identifier of an unhandled 500.

Two properties that only exist together, and they are checked in one file because
one request measures both: the download of a document is where a ghost was
answered with a bare **500**, and that same 500 is the response that came out
with no `x-request-id` — i.e. the two halves of «something broke and there is no
way to say which request it was».

Measured against the local stack on 2026-08-14, before touching anything:

    GET /v1/documents/{ghost}/file
    HTTP/1.1 500 Internal Server Error
    content-length: 21
    content-type: text/plain; charset=utf-8
    server: granian
    (no x-request-id)

    {"_msg": "http_request_failed", "status": 500,
     "request_id": "5ae9ba3794144091bdf2a301645daa20", ...}

The identifier existed in the log and the client never got it.

## Why through the REAL ASGI stack and with the application's role

Because what has to be assertable is not that a `try` catches — that is one line
— but the two things a unit test cannot see:

  1. **The 404 comes out where the store says «not there» and the 500 stays where
     the store says nothing at all.** A `except Exception` there would turn a GCS
     outage into a reassuring «no such file», which is the shape of bug this
     repository has already paid for in the catalog photo (#129) and in the
     corpus (#172).
  2. **The header on the 500 depends on WHERE the middleware is mounted.**
     Starlette puts `ServerErrorMiddleware` outermost, so the layer that writes
     that 500 sits ABOVE the observability middleware and never goes through the
     wrapper that adds the header. A test with a hand-written ASGI app cannot see
     that ordering; `packages/shared-domain/tests/test_observability.py` checks
     the mechanism, and this file checks it in the stack that actually ships.

It needs the local stack: `docker compose up -d postgres` and `alembic upgrade
head`. It skips (never passes silently) when unreachable.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.observability import REQUEST_ID_HEADER
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: The tenant the development shortcut maps to, and the one `seed.py` seeds.
DEV_TENANT = "dev-tenant"

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def ghost(owner):
    """A document row pointing at a key nothing ever wrote.

    Seeded with the OWNER role, like the rest of this suite: what is under test
    is the route, not who may write a row. The key carries a fresh uuid so two
    runs cannot collide, and so it can never accidentally name a real object.
    """
    key = f"{DEV_TENANT}/documentos/{uuid.uuid4()}.pdf"
    async with owner.begin() as conn:
        document_id = (
            await conn.execute(
                text(
                    "INSERT INTO documents(tenant_id, category, kind, title, filename, "
                    "content_type, size_bytes, storage_key, ocr_status, confirmed) "
                    "VALUES (:t, 'PILOT', 'INSURANCE', 'Póliza fantasma', 'p.pdf', "
                    "'application/pdf', 1, :k, 'SKIPPED', true) RETURNING id"
                ),
                {"t": DEV_TENANT, "k": key},
            )
        ).scalar_one()
    yield {"id": document_id, "key": key}
    async with owner.begin() as conn:
        await conn.execute(text("DELETE FROM documents WHERE id = :i"), {"i": document_id})


@pytest.fixture
def client(monkeypatch):
    """The real ASGI stack with the development shortcut switched on.

    Same two rules as `test_crew_edit.py`: `ENVIRONMENT` goes with the flag
    because `dev_auth_bypass_active` requires both, and both are set with
    `monkeypatch` so a leaked `DEV_AUTH_BYPASS=true` cannot turn red the file
    that checks the default is off.

    `raise_server_exceptions=False` is what makes the blackout observable at all:
    with the default, the test client re-raises and there is no response to look
    at — which is precisely the response this file exists to inspect.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("ENVIRONMENT", "local")
    get_settings.cache_clear()
    with TestClient(app, raise_server_exceptions=False) as c:
        c.headers["Authorization"] = "Bearer dev-bypass-token"
        yield c
    monkeypatch.undo()
    get_settings.cache_clear()


def log_lines(caplog) -> list[dict]:
    """The structured lines this request wrote, as dictionaries.

    Through `caplog` and not through stdout, and that is not a preference:
    `setup_logging` binds its handler to whatever `sys.stdout` was at IMPORT
    time, which under pytest is already the global capture object — so neither
    `capsys` nor `capfd` sees a single line (measured: both come back empty while
    pytest's own report prints them). What every line does go through is the
    standard library, because that is the whole point of this setup, and there
    the event dictionary rides untouched on `record.msg`.

    The key here is `event` and not `_msg`: the rename to what the aggregator
    searches happens in the FORMATTER, one step after this.
    """
    return [r.msg for r in caplog.records if isinstance(r.msg, dict)]


class Blackout:
    """A store that is reachable for nothing.

    It raises a plain `RuntimeError`, which is what a bucket refusing to answer
    looks like from here: NOT `ObjetoAusente`. The whole point of the type is
    that this case must keep coming out as a 500.
    """

    async def get(self, key: str) -> bytes:
        raise RuntimeError("el almacén no contesta")


async def test_a_ghost_answers_404_and_says_so_in_its_own_words(ghost, client):
    """The row exists, the file does not. That is not «we are broken»."""
    response = client.get(f"/v1/documents/{ghost['id']}/file")

    assert response.status_code == 404, response.text
    detail = response.json()["detail"]
    assert "almacén" in detail
    # It offers the way out. A 404 that only says «no» leaves whoever reads it
    # with nothing to do about a file they can simply upload again.
    assert "subir" in detail


async def test_the_ghost_is_logged_with_the_word_the_sweep_uses(ghost, client, caplog):
    """The same fact the worker reports in bulk, seen from the other side.

    The key AND the document: the key alone sends whoever reads it hunting in a
    bucket for an object that is not there, and the `store` is what lets one
    search find both this line and the sweep's `storage_ghosts_found`.
    """
    client.get(f"/v1/documents/{ghost['id']}/file")

    ghosts = [line for line in log_lines(caplog) if line.get("event") == "document_file_ghost"]
    assert len(ghosts) == 1, ghosts
    (line,) = ghosts
    assert line["level"] == "error"
    assert line["key"] == ghost["key"]
    assert line["document"] == str(ghost["id"])
    assert line["store"] == "documents"


async def test_a_document_that_does_not_exist_says_something_ELSE(ghost, client):
    """Two problems, two sentences, and this is the half that is easy to get wrong.

    One message covering both is how an incident ends up hidden behind the
    ordinary case — the bug issue #129 found in the back office, where the only
    message was the one for the normal state of almost the whole catalog.
    """
    ausente = client.get(f"/v1/documents/{uuid.uuid4()}/file")
    fantasma = client.get(f"/v1/documents/{ghost['id']}/file")

    assert ausente.status_code == 404
    assert fantasma.status_code == 404
    assert ausente.json()["detail"] != fantasma.json()["detail"]


async def test_a_blackout_is_still_a_500(ghost, client, monkeypatch):
    """The narrow `except` is the whole decision, and this is what pins it.

    Widening it to `Exception` would answer «that file is not there» to a bucket
    that is on fire: reassuring, wrong, and it invites the one fix that fixes
    nothing. Verified by hand on 2026-08-14 by widening it — this test goes red
    with a 404 while every other test in this file stays green.
    """
    from aerset_api.routes import documents

    monkeypatch.setattr(documents, "_storage", lambda: Blackout())
    response = client.get(f"/v1/documents/{ghost['id']}/file")

    assert response.status_code == 500, response.text
    assert response.text == "Internal Server Error"


async def test_that_500_carries_the_identifier_of_its_own_log_line(
    ghost, client, monkeypatch, caplog
):
    """The response somebody pastes into a ticket, and the line it points at.

    Before this, an unhandled 500 in this stack came out with three headers and
    none of them was `x-request-id`, because `ServerErrorMiddleware` sits ABOVE
    the observability middleware and writes straight to the server's `send`. The
    identifier is only worth anything if the two halves match, so the assertion
    is the equality and not the mere presence of the header.
    """
    from aerset_api.routes import documents

    monkeypatch.setattr(documents, "_storage", lambda: Blackout())
    response = client.get(f"/v1/documents/{ghost['id']}/file")

    assert response.status_code == 500
    request_id = response.headers.get(REQUEST_ID_HEADER)
    assert request_id, dict(response.headers)

    failures = [line for line in log_lines(caplog) if line.get("event") == "http_request_failed"]
    assert [line["request_id"] for line in failures] == [request_id], failures


async def test_a_download_that_works_is_untouched(owner, client):
    """A document whose object IS there still comes down.

    Cheap, and it is what stops the fix from being «answer 404 to everything»:
    the two branches above only mean something if the ordinary path never enters
    them. The row and the object are this test's own, written through the same
    store the route reads: it used to borrow «the oldest seeded document», which a
    freshly seeded database —the CI's— does not have, so it skipped there (#285).
    """
    from aerset_api.routes import documents

    store = documents._storage()
    key = f"{DEV_TENANT}/documentos/{uuid.uuid4()}.pdf"
    body = b"%PDF-1.4 a document that is really there"
    await store.put(key, body, "application/pdf")
    async with owner.begin() as conn:
        document_id = (
            await conn.execute(
                text(
                    "INSERT INTO documents(tenant_id, category, kind, title, filename, "
                    "content_type, size_bytes, storage_key, ocr_status, confirmed) "
                    "VALUES (:t, 'PILOT', 'INSURANCE', 'Póliza presente', 'p.pdf', "
                    "'application/pdf', :n, :k, 'SKIPPED', true) RETURNING id"
                ),
                {"t": DEV_TENANT, "k": key, "n": len(body)},
            )
        ).scalar_one()
    try:
        response = client.get(f"/v1/documents/{document_id}/file")
        assert response.status_code == 200, response.text
        assert response.content == body
    finally:
        async with owner.begin() as conn:
            await conn.execute(text("DELETE FROM documents WHERE id = :i"), {"i": document_id})
        await store.delete(key)
