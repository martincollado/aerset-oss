# SPDX-License-Identifier: AGPL-3.0-or-later
"""The signed-webhook sender (#294), against PostgreSQL and a fake transport.

The job runs as a role shaped like PRODUCTION's owner (`NOSUPERUSER NOBYPASSRLS`, a member of
the owner): a local owner is a superuser, bypasses `FORCE` and would pass with the platform
claim and the tenant context both missing. Seeding goes through the real owner, which bypasses
RLS and can write both studios' rows.

Pinned: the claim crosses tenants through its DEFINER function (and a direct query still sees
zero); a verifiable signature and the headers; the request goes to the RESOLVED ADDRESS with the
name as `Host`/TLS name; the guard runs on EVERY attempt (a name that now points at a private
address is not called, and counts as a failure); redirects are not followed; backoff follows the
schedule; the last attempt closes the delivery; ten failures in a row disable the endpoint and
close what was queued; a success resets the counter; a claim is a lease; pruning keeps pending
and recent rows.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
import pytest_asyncio
from aerset_worker.jobs.webhook_delivery import deliver_webhooks, prune_webhook_deliveries
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from aerset_domain import webhooks as wh

ADMIN_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
PROBE_PASSWORD = "probe"
SECRET = "whsec_unit_test_secret"
URL = "https://hooks.example.com/aerset?x=1"

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def owner():
    engine = create_async_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM webhook_deliveries LIMIT 0"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"Postgres no disponible: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def probe(owner):
    name = f"wh_probe_{uuid.uuid4().hex[:8]}"
    async with owner.begin() as conn:
        who = (await conn.execute(text("SELECT current_user"))).scalar_one()
        await conn.execute(
            text(
                f"CREATE ROLE \"{name}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await conn.execute(text(f'GRANT "{who}" TO "{name}"'))
    url = make_url(ADMIN_URL).set(username=name, password=PROBE_PASSWORD)
    engine = create_async_engine(url.render_as_string(hide_password=False))
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()
    async with owner.begin() as conn:
        await conn.execute(text(f'DROP ROLE IF EXISTS "{name}"'))


@pytest_asyncio.fixture
async def studios(owner):
    made: list[str] = []

    async def make() -> str:
        tenant = f"wh-{uuid.uuid4().hex[:10]}"
        made.append(tenant)
        async with owner.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization" (id, name, slug) VALUES (:t, :t, :t)'),
                {"t": tenant},
            )
        return tenant

    yield make
    async with owner.begin() as conn:
        for tenant in made:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": tenant})


async def _endpoint(owner, tenant: str, *, url: str = URL, failures: int = 0) -> uuid.UUID:
    eid = uuid.uuid4()
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await conn.execute(
            text(
                "INSERT INTO webhook_endpoints (id, tenant_id, url, secret, events, "
                "consecutive_failures) VALUES (:i, :t, :u, :s, "
                "ARRAY['shoot.updated','flight.logged','webhook.test'], :f)"
            ),
            {"i": eid, "t": tenant, "u": url, "s": SECRET, "f": failures},
        )
    return eid


async def _delivery(
    owner, tenant: str, endpoint: uuid.UUID, *, attempts: int = 0, due: str = "now()"
) -> uuid.UUID:
    did, event = uuid.uuid4(), uuid.uuid4()
    payload = wh.build_envelope(str(event), "shoot.updated", {"shoot": {"id": "s1"}})
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await conn.execute(
            text(
                "INSERT INTO webhook_deliveries (id, tenant_id, endpoint_id, event_id, "
                "event_type, payload, attempts, next_attempt_at) VALUES (:i, :t, :e, :ev, "
                f"'shoot.updated', CAST(:p AS jsonb), :a, {due})"
            ),
            {
                "i": did,
                "t": tenant,
                "e": endpoint,
                "ev": event,
                "p": json.dumps(payload),
                "a": attempts,
            },
        )
    return did


async def _row(owner, tenant: str, table: str, row_id: uuid.UUID):
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        return (
            await conn.execute(text(f"SELECT * FROM {table} WHERE id = :i"), {"i": row_id})
        ).one()


def resolver_for(table: dict[str, list[str]]):
    async def resolve(host: str, port: int) -> list[str]:
        if host not in table:
            raise OSError("no such host")
        return table[host]

    return resolve


PUBLIC = resolver_for({"hooks.example.com": ["93.184.216.34"]})


class Recorder:
    """A fake network: records what was sent and answers with `status` (or raises)."""

    def __init__(self, status: int = 200, raises: Exception | None = None) -> None:
        self.status = status
        self.raises = raises
        self.seen: list[httpx2.Request] = []

    def transport(self) -> httpx2.MockTransport:
        def handler(request: httpx2.Request) -> httpx2.Response:
            self.seen.append(request)
            if self.raises is not None:
                raise self.raises
            return httpx2.Response(self.status, headers={"Location": "https://169.254.169.254/"})

        return httpx2.MockTransport(handler)


async def _run(probe, net: Recorder, resolver=PUBLIC, **kw):
    return await deliver_webhooks(probe, resolver=resolver, transport=net.transport(), **kw)


class TestSending:
    async def test_a_delivery_is_signed_and_sent_to_the_resolved_address(
        self, owner, probe, studios
    ):
        tenant = await studios()
        ep = await _endpoint(owner, tenant)
        did = await _delivery(owner, tenant, ep)
        net = Recorder(200)
        summary = await _run(probe, net)
        assert summary["succeeded"] >= 1
        (request,) = [r for r in net.seen if r.headers.get("x-aerset-delivery")]
        # The address, not the name: no second resolution for a rebinding answer to win.
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "hooks.example.com"
        assert request.url.path == "/aerset" and request.url.query == b"x=1"
        assert request.extensions.get("sni_hostname") == "hooks.example.com"
        assert request.method == "POST"
        body = request.content
        assert wh.verify(SECRET, request.headers[wh.SIGNATURE_HEADER], body)
        envelope = json.loads(body)
        assert request.headers[wh.EVENT_HEADER] == "shoot.updated"
        assert request.headers[wh.DELIVERY_HEADER] == envelope["id"]
        assert envelope["data"] == {"shoot": {"id": "s1"}}
        row = await _row(owner, tenant, "webhook_deliveries", did)
        assert (row.status, row.attempts, row.last_status_code) == ("succeeded", 1, 200)
        assert row.completed_at is not None and row.last_error is None

    async def test_a_redirect_is_a_failed_attempt_and_is_not_followed(self, owner, probe, studios):
        tenant = await studios()
        ep = await _endpoint(owner, tenant)
        did = await _delivery(owner, tenant, ep)
        net = Recorder(302)
        await _run(probe, net)
        assert len([r for r in net.seen if r.headers.get("x-aerset-delivery")]) == 1
        assert all(r.url.host != "169.254.169.254" for r in net.seen)
        row = await _row(owner, tenant, "webhook_deliveries", did)
        assert (row.status, row.last_status_code, row.last_error) == ("pending", 302, "http_302")

    async def test_the_guard_runs_again_on_every_attempt(self, owner, probe, studios):
        """A name that pointed at the internet yesterday points at the metadata service today."""
        tenant = await studios()
        ep = await _endpoint(owner, tenant)
        did = await _delivery(owner, tenant, ep)
        net = Recorder(200)
        rebound = resolver_for({"hooks.example.com": ["93.184.216.34", "169.254.169.254"]})
        await _run(probe, net, resolver=rebound)
        assert [r for r in net.seen if r.headers.get("x-aerset-delivery")] == []
        row = await _row(owner, tenant, "webhook_deliveries", did)
        assert row.last_error == "unsafe:webhook.url_private" and row.last_status_code is None
        assert (row.status, row.attempts) == ("pending", 1)

    async def test_a_network_error_and_a_timeout_are_failures_with_a_short_code(
        self, owner, probe, studios
    ):
        tenant = await studios()
        ep = await _endpoint(owner, tenant)
        a = await _delivery(owner, tenant, ep)
        await _run(probe, Recorder(raises=httpx2.ReadTimeout("slow")))
        assert (await _row(owner, tenant, "webhook_deliveries", a)).last_error == "timeout"
        b = await _delivery(owner, tenant, ep)
        await _run(probe, Recorder(raises=httpx2.ConnectError("refused")))
        row = await _row(owner, tenant, "webhook_deliveries", b)
        assert row.last_error.startswith("connect_error")
        assert "refused" not in row.last_error  # nothing the receiver (or the library) said

    async def test_the_claim_crosses_tenants(self, owner, probe, studios):
        a, b = await studios(), await studios()
        da = await _delivery(owner, a, await _endpoint(owner, a))
        db = await _delivery(owner, b, await _endpoint(owner, b))
        # The probe, with no context, sees nothing in the table directly (FORCE)…
        async with probe() as session:
            assert (
                await session.execute(text("SELECT count(*) FROM webhook_deliveries"))
            ).scalar() == 0
        # …and the job still reaches both studios' deliveries.
        await _run(probe, Recorder(200))
        for tenant, did in ((a, da), (b, db)):
            assert (await _row(owner, tenant, "webhook_deliveries", did)).status == "succeeded"


class TestRetries:
    async def test_the_backoff_follows_the_schedule_and_the_last_attempt_closes_it(
        self, owner, probe, studios
    ):
        tenant = await studios()
        ep = await _endpoint(owner, tenant)
        now = datetime.now(UTC)
        for made in range(wh.MAX_ATTEMPTS):
            # Failures accumulate on the endpoint: keep it enabled so only the delivery moves.
            async with owner.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant}
                )
                await conn.execute(
                    text("UPDATE webhook_endpoints SET consecutive_failures = 0 WHERE id = :i"),
                    {"i": ep},
                )
            did = await _delivery(owner, tenant, ep, attempts=made)
            await _run(probe, Recorder(500), now=now)
            row = await _row(owner, tenant, "webhook_deliveries", did)
            assert row.attempts == made + 1
            if made + 1 < wh.MAX_ATTEMPTS:
                assert row.status == "pending"
                assert row.next_attempt_at == now + timedelta(seconds=wh.RETRY_DELAYS_S[made])
            else:
                assert row.status == "failed" and row.completed_at is not None

    async def test_ten_failures_in_a_row_disable_the_endpoint_and_close_what_is_queued(
        self, owner, probe, studios
    ):
        tenant = await studios()
        ep = await _endpoint(owner, tenant, failures=wh.MAX_CONSECUTIVE_FAILURES - 1)
        first = await _delivery(owner, tenant, ep)
        queued = await _delivery(owner, tenant, ep, due="now() + interval '1 hour'")
        await _run(probe, Recorder(500))
        endpoint = await _row(owner, tenant, "webhook_endpoints", ep)
        assert endpoint.enabled is False
        assert endpoint.disabled_reason == "consecutive_failures"
        assert endpoint.disabled_at is not None
        # What was queued is closed, without a send, the next time it is due.
        async with owner.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            await conn.execute(
                text("UPDATE webhook_deliveries SET next_attempt_at = now() WHERE id = :i"),
                {"i": queued},
            )
        net = Recorder(200)
        await _run(probe, net)
        assert [r for r in net.seen if r.headers.get("x-aerset-delivery")] == []
        closed = await _row(owner, tenant, "webhook_deliveries", queued)
        assert (closed.status, closed.last_error) == ("failed", "endpoint_disabled")
        assert (await _row(owner, tenant, "webhook_deliveries", first)).status == "pending"

    async def test_a_success_resets_the_counter(self, owner, probe, studios):
        tenant = await studios()
        ep = await _endpoint(owner, tenant, failures=7)
        await _delivery(owner, tenant, ep)
        await _run(probe, Recorder(204))
        endpoint = await _row(owner, tenant, "webhook_endpoints", ep)
        assert endpoint.consecutive_failures == 0 and endpoint.last_success_at is not None
        assert endpoint.enabled is True

    async def test_a_claim_is_a_lease_so_two_runs_do_not_send_it_twice(self, owner, probe, studios):
        tenant = await studios()
        ep = await _endpoint(owner, tenant)
        did = await _delivery(owner, tenant, ep)
        async with probe() as session:
            first = (
                await session.execute(
                    text("SELECT delivery_id FROM app_platform_webhook_claim(50, 600)")
                )
            ).all()
            await session.commit()
        assert did in [r[0] for r in first]
        async with probe() as session:
            second = (
                await session.execute(
                    text("SELECT delivery_id FROM app_platform_webhook_claim(50, 600)")
                )
            ).all()
            await session.commit()
        assert did not in [r[0] for r in second]
        row = await _row(owner, tenant, "webhook_deliveries", did)
        assert row.next_attempt_at > datetime.now(UTC) + timedelta(seconds=500)


class TestPruning:
    async def test_it_deletes_old_finished_rows_and_keeps_pending_and_recent_ones(
        self, owner, probe, studios
    ):
        tenant = await studios()
        ep = await _endpoint(owner, tenant)
        old_done = await _delivery(owner, tenant, ep)
        recent_done = await _delivery(owner, tenant, ep)
        old_pending = await _delivery(owner, tenant, ep, due="now() + interval '1 day'")
        async with owner.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            await conn.execute(
                text(
                    "UPDATE webhook_deliveries SET status = 'succeeded', completed_at = "
                    "now() - interval '40 days' WHERE id = :i"
                ),
                {"i": old_done},
            )
            await conn.execute(
                text(
                    "UPDATE webhook_deliveries SET status = 'succeeded', completed_at = now() "
                    "WHERE id = :i"
                ),
                {"i": recent_done},
            )
            await conn.execute(
                text(
                    "UPDATE webhook_deliveries SET created_at = now() - interval '90 days' "
                    "WHERE id = :i"
                ),
                {"i": old_pending},
            )
        result = await prune_webhook_deliveries(probe, days=30)
        assert result["deleted"] >= 1
        async with owner.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            left = {
                r[0]
                for r in await conn.execute(
                    text("SELECT id FROM webhook_deliveries WHERE tenant_id = :t"), {"t": tenant}
                )
            }
        assert left == {recent_done, old_pending}


class TestTheEdges:
    async def test_a_receiver_that_never_answers_is_cut_at_the_total_timeout(
        self, owner, probe, studios, monkeypatch
    ):
        import asyncio

        from aerset_worker.jobs import webhook_delivery as job

        monkeypatch.setattr(job, "TOTAL_TIMEOUT_S", 0.2)
        tenant = await studios()
        ep = await _endpoint(owner, tenant)
        did = await _delivery(owner, tenant, ep)

        async def slow(request: httpx2.Request) -> httpx2.Response:
            await asyncio.sleep(5)
            return httpx2.Response(200)

        net = httpx2.MockTransport(slow)
        await deliver_webhooks(probe, resolver=PUBLIC, transport=net)
        row = await _row(owner, tenant, "webhook_deliveries", did)
        assert (row.status, row.last_error, row.attempts) == ("pending", "timeout", 1)

    async def test_the_lease_covers_a_whole_batch_of_the_slowest_sends(self):
        from aerset_worker.jobs.webhook_delivery import BATCH, LEASE_S

        from aerset_domain.webhooks import TOTAL_TIMEOUT_S

        assert LEASE_S >= BATCH * TOTAL_TIMEOUT_S

    async def test_neither_the_secret_nor_the_url_reach_the_logs(self, owner, probe, studios):
        from structlog.testing import capture_logs

        tenant = await studios()
        ep = await _endpoint(owner, tenant)
        await _delivery(owner, tenant, ep)
        with capture_logs() as logs:
            await _run(probe, Recorder(500))
        assert logs
        dump = json.dumps(logs, default=str)
        assert SECRET not in dump
        assert "hooks.example.com" not in dump and "93.184.216.34" not in dump

    async def test_the_application_role_cannot_run_the_platform_functions(self, owner):
        async with owner.connect() as conn:
            for fn in (
                "app_platform_webhook_claim(integer, integer)",
                "app_platform_webhook_prune(integer)",
            ):
                allowed = (
                    await conn.execute(
                        text("SELECT has_function_privilege('aerset_app', :f, 'EXECUTE')"),
                        {"f": fn},
                    )
                ).scalar()
                assert allowed is False, fn
