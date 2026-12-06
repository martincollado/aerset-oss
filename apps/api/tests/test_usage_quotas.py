# SPDX-License-Identifier: AGPL-3.0-or-later
"""Monthly quotas for the metered AI capabilities.

The gate (is it in the plan) is unit-tested in shared-domain; this is the
*counting*, which only means something against a real database:

- the agent's monthly cap counts usage_events and blocks at the limit;
- OCR is a boolean allowance, never a raise — the upload is not gated, only the
  reading, and being over the cap skips OCR rather than rejecting the document;
- a call that failed before it spent money must not count;
- and a call that DID spend money and delivered nothing does not count either —
  it is billed under `AGENT_EMPTY_TURN`, which is outside the cap. The quota
  measures value delivered, not calls attempted.

Requires the local stack. Skipped (never silently passed) when the database is
unreachable.
"""

import os
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.tenancy import (
    AGENT_EMPTY_TURN,
    AGENT_QUERY,
    DOCUMENT_OCR,
    document_ocr_allowed,
    enforce_agent_query,
    monthly_usage,
    record_usage,
)
from aerset_domain.entitlements import limits_for
from aerset_domain.enums import Plan
from aerset_domain.errors import QuotaExceeded
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.persistence.models import Document

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def tenant_on():
    """A tenant on a given plan, dropped afterwards. Yields a setter."""
    made: list[str] = []
    engine = build_engine(ADMIN_URL)

    async def make(plan: str) -> str:
        tid = f"t-usg-{uuid.uuid4().hex[:8]}"
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                    {"id": tid},
                )
                await conn.execute(
                    text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,:p)"),
                    {"t": tid, "p": plan},
                )
        except Exception as exc:  # pragma: no cover - environment guard
            await engine.dispose()
            pytest.skip(f"database not available: {exc}")
        made.append(tid)
        return tid

    yield make
    # Guarded on `made`: with no database this fixture already skipped above and
    # never inserted anything, but `engine.begin()` still opens a connection
    # regardless of whether there is anything to delete. Unconditionally, that
    # turned a graceful skip into an unhandled OSError during teardown — the sibling
    # `session_factory` fixture skipping first was enough to trigger it here too.
    if made:
        async with engine.begin() as conn:
            for tid in made:
                await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


async def _bind(session, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def test_free_plan_never_runs_ocr(tenant_on, session_factory) -> None:
    tid = await tenant_on("FREE")
    async with session_factory() as session:
        await _bind(session, tid)
        assert await document_ocr_allowed(session, tid, NOW) is False


async def test_ocr_cap_skips_the_extra_but_a_failed_read_does_not_count(
    tenant_on, session_factory
) -> None:
    """The OCR quota counts PAID READS, not stored documents.

    Since issue #118 the counter is the rows of `usage_events`, and what is
    checked here is that changing the source did not change what gets counted: a
    read that failed spends no quota, because `record_usage(DOCUMENT_OCR)` is
    only written when the extraction comes out `DONE` (`routes/documents.py`).
    """
    # BASIC caps OCR at 20/month.
    tid = await tenant_on("BASIC")
    async with session_factory() as session:
        await _bind(session, tid)

        # 19 real reads. One that fails leaves no row, so 19 < 20 and OCR is
        # still allowed.
        for _ in range(19):
            await record_usage(session, tid, DOCUMENT_OCR)
        session.add(_doc(tid, "FAILED", 99))
        await session.flush()
        assert await document_ocr_allowed(session, tid, NOW) is True

        # The 20th real read reaches the cap; the 21st upload skips OCR.
        await record_usage(session, tid, DOCUMENT_OCR)
        assert await document_ocr_allowed(session, tid, NOW) is False

        await session.rollback()


async def test_the_ocr_quota_is_not_reset_by_deleting_documents(tenant_on, session_factory) -> None:
    """**The reason the counter stopped being the `documents` table.**

    `DELETE /v1/documents/{id}` is a hard delete, so counting rows of
    `documents` turned the monthly cap into a suggestion: upload twenty, delete
    them and upload another twenty. The money at Gemini was already spent both
    times. `usage_events` has no route that deletes it.
    """
    tid = await tenant_on("BASIC")  # 20 reads a month
    async with session_factory() as session:
        await _bind(session, tid)

        documents = [_doc(tid, "DONE", i) for i in range(20)]
        for doc in documents:
            session.add(doc)
            await record_usage(session, tid, DOCUMENT_OCR)
        await session.flush()
        assert await document_ocr_allowed(session, tid, NOW) is False

        # The twenty documents are deleted. The quota does NOT come back.
        for doc in documents:
            await session.delete(doc)
        await session.flush()
        assert await document_ocr_allowed(session, tid, NOW) is False, (
            "deleting the documents gave the OCR quota back: the counter is once again "
            "a table the user can empty themselves"
        )

        await session.rollback()


async def test_agent_cap_blocks_at_the_pro_limit(tenant_on, session_factory) -> None:
    tid = await tenant_on("PRO")  # 100 agent queries / month
    async with session_factory() as session:
        await _bind(session, tid)

        # 99 used: the 100th is still allowed.
        for _ in range(99):
            await record_usage(session, tid, AGENT_QUERY)
        await enforce_agent_query(session, tid, NOW)

        # 100 used: the 101st is refused.
        await record_usage(session, tid, AGENT_QUERY)
        with pytest.raises(QuotaExceeded, match="consultas al asistente"):
            await enforce_agent_query(session, tid, NOW)

        await session.rollback()


async def test_an_empty_turn_is_billed_and_does_not_spend_a_query(
    tenant_on, session_factory
) -> None:
    """The counting half of `AGENT_EMPTY_TURN`, against a real database.

    `test_agent_empty_turn.py` pins the ROUTE: that a turn with no text is
    written under this kind. This pins what that buys, which is a different
    fact and lives with the other quota arithmetic: FREE's ten queries survive
    a month made entirely of empty turns.

    Both directions on purpose. Only the second half — «the empty ones do not
    block» — would still pass if `enforce_agent_query` stopped counting
    altogether, which is the vacuous pass this repository has paid for twice.
    """
    tid = await tenant_on("FREE")  # 10 agent queries / month
    cap = limits_for(Plan.FREE).agent_queries_per_month
    assert cap is not None, "FREE lost its assistant ceiling"

    async with session_factory() as session:
        await _bind(session, tid)

        # Twice the cap in empty turns, each one carrying its cost the way the
        # route writes it. Not one of them counts.
        for _ in range(cap * 2):
            await record_usage(session, tid, AGENT_EMPTY_TURN)
        await enforce_agent_query(session, tid, NOW)
        assert await monthly_usage(session, tid, AGENT_QUERY, NOW) == 0
        assert await monthly_usage(session, tid, AGENT_EMPTY_TURN, NOW) == cap * 2, (
            "the empty turns were not recorded: a spend that leaves no row cannot be counted"
        )

        # And the counter still works: the real queries fill it and it refuses.
        for _ in range(cap):
            await record_usage(session, tid, AGENT_QUERY)
        with pytest.raises(QuotaExceeded, match="consultas al asistente"):
            await enforce_agent_query(session, tid, NOW)

        await session.rollback()


async def test_expert_has_a_ceiling_and_its_message_does_not_offer_an_upgrade(
    tenant_on, session_factory
) -> None:
    """**This used to be called `test_expert_agent_is_unlimited` until issue #118.**

    EXPERT had the assistant with no ceiling, and not because anybody had decided
    that. Now it has one, deliberately high (5.000/month). What is pinned here is
    not the number —that lives in `entitlements.py` and is dimensioned by
    `test_money_authority.py`— but the two properties that reach a person:

    1. the cap really exists and refuses;
    2. **the message does not offer an upgrade to somebody already at the very
       top**, and the 402 says so to a machine too (`upgradable=False`) so that
       the panel does not paint a link to a closed door. A plan limit
       communicated as a failure reads as a broken product.
    """
    tid = await tenant_on("EXPERT")
    cap = limits_for(Plan.EXPERT).agent_queries_per_month
    assert cap is not None, "EXPERT is left with no assistant ceiling again: see #118"

    async with session_factory() as session:
        await _bind(session, tid)
        # One query below the cap still gets through.
        await session.execute(
            text(
                "INSERT INTO usage_events (tenant_id, kind) "
                "SELECT :t, :k FROM generate_series(1, :n)"
            ),
            {"t": tid, "k": AGENT_QUERY, "n": cap - 1},
        )
        await enforce_agent_query(session, tid, NOW)

        await record_usage(session, tid, AGENT_QUERY)
        with pytest.raises(QuotaExceeded) as caida:
            await enforce_agent_query(session, tid, NOW)

        message = str(caida.value)
        assert "600" in message, "the message has to say what the ceiling is"
        assert "mejor" not in message.lower() and "mejora" not in message.lower(), (
            f"an EXPERT, who is already at the top, is offered a plan upgrade: {message}"
        )
        assert caida.value.upgradable is False

        await session.rollback()


async def test_free_agent_has_a_small_allowance_and_a_hard_stop(tenant_on, session_factory) -> None:
    """FREE gained the assistant on 2026-08-03 (the hobbyist funnel) — but with
    a small allowance (9 queries/month since 2026-12-04, #610), and the next must
    refuse. The refusal is the product decision here: a free tier whose cap does
    not hold is not a free tier."""
    tid = await tenant_on("FREE")
    async with session_factory() as session:
        await _bind(session, tid)
        for _ in range(8):
            await record_usage(session, tid, AGENT_QUERY)
        await enforce_agent_query(session, tid, NOW)  # the 9th is allowed
        await record_usage(session, tid, AGENT_QUERY)
        with pytest.raises(QuotaExceeded, match="consultas al asistente"):
            await enforce_agent_query(session, tid, NOW)
        await session.rollback()


def _doc(tenant_id: str, ocr_status: str, n: int) -> Document:
    return Document(
        tenant_id=tenant_id,
        category="PILOT",
        kind="INSURANCE",
        title=f"doc {n}",
        storage_key=f"k/{n}",
        filename=f"{n}.pdf",
        ocr_status=ocr_status,
    )
