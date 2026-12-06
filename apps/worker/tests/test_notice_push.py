# SPDX-License-Identifier: AGPL-3.0-or-later
"""The push sweep, against a real database and a fake Expo (issue #263).

Sibling of `test_notice_mail.py`, and the reasons a double could not do this work
are that file's plus one of its own:

  - `device_push_tokens` is `FORCE ROW LEVEL SECURITY` with a PERSON policy and no
    grant for the application role (migration 0118), so «who can be rung» is a
    `SECURITY DEFINER` and not a query. A double would test the one thing that
    cannot fail;
  - `pushed_at` is the whole of the idempotency, and idempotency is a property of
    what is in the table after the SECOND run;
  - `notices_by_push` is a column of `"user"`, so «one push per notice for whoever
    wants them» needs accounts with two different answers;
  - and the JOIN that drops a REVOKED credential is invisible from outside the
    definer: revoking does not delete the row, so a phone whose access was taken
    away this morning would keep buzzing and nothing would go red.

**Expo is faked at the transport and not at our function.** `httpx2.MockTransport`
answers the real URL, so what is exercised is the request body this job composes
and the positional reading of the answer — which is where `DeviceNotRegistered`
and a misaligned answer are decided. Patching `_send_batch` would leave both
untested.

**It skips, never silently passes, when Postgres is absent.**

## What this file does to the shared database, said out loud

The sweep is global by construction —it starts from every registered handset— so
these tests stamp `pushed_at` on the fresh bells of the accounts they create, and
on nothing else: no other account in a development database has a handset, so
none of them is ever looked at. That is the structural difference from the mail's
suite, which has to walk every account to find anybody.
"""

from __future__ import annotations

import json
import os
import uuid

import httpx2
import pytest
from aerset_worker.jobs import notice_push
from aerset_worker.jobs.notice_push import (
    EXPO_PUSH_URL,
    NOTICE_PUSH_HORIZON_HOURS,
    expo_message,
    push_notices,
    push_title,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)


class FakeExpo:
    """Expo's push endpoint, with the answer a test decides.

    It keeps every batch it was handed, because half of what is worth asserting is
    what LEAVES: that the notice's own title never travels, that the `href` does,
    and that a batch is at most a hundred messages.
    """

    def __init__(self) -> None:
        self.batches: list[list[dict]] = []
        #: token -> the status object Expo answers for it. Anything not named here
        #: comes back `ok`.
        self.answers: dict[str, dict] = {}
        #: When set, the answer carries this many statuses whatever was sent —
        #: the misalignment case.
        self.truncate_to: int | None = None
        self.fail = False

    def transport(self) -> httpx2.MockTransport:
        def handle(request: httpx2.Request) -> httpx2.Response:
            assert str(request.url) == EXPO_PUSH_URL
            messages = json.loads(request.content)
            self.batches.append(messages)
            if self.fail:
                return httpx2.Response(502, json={"errors": [{"code": "SERVER_ERROR"}]})
            data = [
                self.answers.get(message["to"], {"status": "ok", "id": uuid.uuid4().hex})
                for message in messages
            ]
            if self.truncate_to is not None:
                data = data[: self.truncate_to]
            return httpx2.Response(200, json={"data": data})

        return httpx2.MockTransport(handle)

    @property
    def sent(self) -> list[dict]:
        return [message for batch in self.batches for message in batch]


@pytest.fixture
def expo(monkeypatch):
    """The fake, wired in by making every `AsyncClient` this job opens use it."""
    fake = FakeExpo()
    original = httpx2.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = fake.transport()
        return original(*args, **kwargs)

    monkeypatch.setattr(notice_push.httpx2, "AsyncClient", client)
    return fake


@pytest.fixture(autouse=True)
def push_is_on(monkeypatch):
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("EXPO_PUSH_ENABLED", "true")
    monkeypatch.delenv("EXPO_ACCESS_TOKEN", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
async def factory():
    engine = create_async_engine(URL, poolclass=None)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        pytest.skip("Postgres no está disponible")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def world(factory):
    """A studio, two people in it and one handset each.

    Ana wants pushes and Bruno has turned them off, which is the only way to prove
    the switch is read rather than assumed. Both hold an `extension_tokens` row,
    because a handset that is not bound to a credential cannot exist (0118).
    """
    sfx = uuid.uuid4().hex[:10]
    d = {
        "tenant": f"push-{sfx}",
        "ana": f"push-ana-{sfx}",
        "bruno": f"push-bruno-{sfx}",
        "ana_phone": f"ExponentPushToken[ana-{sfx}]",
        "bruno_phone": f"ExponentPushToken[bruno-{sfx}]",
    }
    async with factory() as session:
        await session.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        for who, wants, phone, role in (
            (d["ana"], True, d["ana_phone"], "owner"),
            (d["bruno"], False, d["bruno_phone"], "member"),
        ):
            await session.execute(
                text('INSERT INTO "user"(id,name,email,notices_by_push) VALUES (:u,:u,:e,:wants)'),
                {"u": who, "e": f"{who}@ejemplo.test", "wants": wants},
            )
            await session.execute(
                text(
                    'INSERT INTO member(id,"organizationId","userId",role,"createdAt") '
                    "VALUES (:m,:t,:u,:r,now())"
                ),
                {"m": f"member-{who}", "t": d["tenant"], "u": who, "r": role},
            )
            credential = (
                await session.execute(
                    text(
                        "INSERT INTO extension_tokens(tenant_id,user_id,token_hash,name) "
                        "VALUES (:t,:u,:h,'Teléfono') RETURNING id"
                    ),
                    {"t": d["tenant"], "u": who, "h": uuid.uuid4().hex * 2},
                )
            ).scalar_one()
            d[f"{who}_credential"] = str(credential)
            await session.execute(
                text("SELECT app_register_push_token(:c, :p, 'ios', '0.1.0')"),
                {"c": credential, "p": phone},
            )
        await session.commit()
    yield d
    async with factory() as session:
        await session.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await session.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [d["ana"], d["bruno"]]}
        )
        await session.commit()


async def _person_bell(factory, user_id: str, kind: str = "FLIGHT_IMPORT", *, hours_old: int = 0):
    """One person's bell, through the ONE door of 0099, optionally backdated."""
    async with factory() as session:
        wrote = (
            await session.execute(
                text("SELECT app_platform_notify_user(:u,:k,'INFO',:t,:b,:h,:key)"),
                {
                    "u": user_id,
                    "k": kind,
                    "t": "Un titulo que jamas debe viajar",
                    "b": "Un cuerpo que jamas debe viajar",
                    "h": "/studio/vuelos",
                    "key": f"{kind}:{uuid.uuid4().hex}",
                },
            )
        ).scalar_one()
        assert wrote == 1
        if hours_old:
            await session.execute(
                text(
                    "UPDATE user_notifications "
                    "SET created_at = now() - make_interval(hours => :h) "
                    "WHERE user_id = :u AND pushed_at IS NULL "
                    "  AND created_at > now() - interval '1 minute'"
                ),
                {"u": user_id, "h": hours_old},
            )
        await session.commit()


async def _studio_bell(factory, tenant: str, kind: str = "HISTORY_EXPORT"):
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO notifications(tenant_id,kind,severity,title,body,href,dedupe_key) "
                "VALUES (:t,:k,'INFO',:ti,:b,:h,:key)"
            ),
            {
                "t": tenant,
                "k": kind,
                "ti": "El archivo del estudio, con su nombre propio",
                "b": "Un cuerpo del estudio",
                "h": "/studio/vuelos",
                "key": f"{kind}:{uuid.uuid4().hex}",
            },
        )
        await session.commit()


async def _pushed(factory, user_id: str) -> int:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id})
        return (
            await session.execute(
                text(
                    "SELECT count(*) FROM user_notifications "
                    "WHERE user_id = :u AND pushed_at IS NOT NULL"
                ),
                {"u": user_id},
            )
        ).scalar_one()


# ──────────────────────────────────────────────────────────── what travels ──


async def test_the_notices_own_words_never_travel(factory, world, expo):
    """The class's sentence and the `href`, and nothing the row holds.

    This is the rule of `NoticeKindMessages` applied to the surface where it
    matters most: a lock screen is read without a session, by whoever is holding
    the phone.
    """
    await _person_bell(factory, world["ana"])
    report = await push_notices(factory)

    assert report["sent"] == 1
    message = next(m for m in expo.sent if m["to"] == world["ana_phone"])
    assert message["title"] == push_title("FLIGHT_IMPORT")
    assert "Un titulo que jamas debe viajar" not in json.dumps(message)
    assert "Un cuerpo que jamas debe viajar" not in json.dumps(message)
    assert message["data"]["href"] == "/studio/vuelos"
    assert message["data"]["kind"] == "FLIGHT_IMPORT"


def test_the_title_carries_no_brand_prefix():
    """iOS and Android already draw the app's name above the line. Asserted
    against the catalogue rather than against a literal, so the day the subject
    changes this stays true."""
    for kind in ("FLIGHT_IMPORT", "HISTORY_EXPORT", "OCCURRENCE"):
        title = push_title(kind)
        assert title
        assert not title.startswith("LOWLEVEL")


def test_an_unknown_class_is_dropped_and_never_printed_raw():
    assert push_title("A_TWELFTH_KIND") is None


def test_the_message_names_androids_default_channel():
    """An unknown `channelId` is dropped SILENTLY by Android, which is the worst
    failure a push can have — so the value is asserted rather than trusted."""
    push = notice_push.Push(
        handset=notice_push.Handset(user_id="u", tenant_id="t", push_token="tok"),
        notification_id="n",
        studio=None,
        title="x",
        href=None,
        kind="FLIGHT_IMPORT",
    )
    assert expo_message(push)["channelId"] == "default"


# ─────────────────────────────────────────────────────────── who gets one ──


async def test_the_switch_is_read_and_not_assumed(factory, world, expo):
    """Bruno has turned pushes off, so his phone is never handed to Expo — and his
    bell is NOT marked, because the mark means «this left»."""
    await _person_bell(factory, world["bruno"])
    report = await push_notices(factory)

    assert all(message["to"] != world["bruno_phone"] for message in expo.sent)
    assert await _pushed(factory, world["bruno"]) == 0
    assert report["sent"] == 0


async def test_the_studio_half_reaches_every_handset_of_that_studio(factory, world, expo):
    """The mail narrows the studio's bells to the owner and the admins; this does
    not, because the panel's bell is visible to any member and a handset is only
    registered by somebody who linked the app to that studio.

    Bruno is a `member` with the switch OFF, so only Ana's phone is rung here —
    which is the switch biting on the studio half too.
    """
    await _studio_bell(factory, world["tenant"])
    await push_notices(factory)

    rung = {message["to"] for message in expo.sent}
    assert world["ana_phone"] in rung
    assert world["bruno_phone"] not in rung


async def test_a_revoked_credential_stops_the_buzzing(factory, world, expo):
    """Revoking a credential does NOT delete its row, so this is the only thing
    between a phone whose access was taken away and a push it should not get."""
    async with factory() as session:
        await session.execute(
            text("UPDATE extension_tokens SET revoked_at = now() WHERE id = CAST(:c AS uuid)"),
            {"c": world[f"{world['ana']}_credential"]},
        )
        await session.commit()
    await _person_bell(factory, world["ana"])
    report = await push_notices(factory)

    assert all(message["to"] != world["ana_phone"] for message in expo.sent)
    assert await _pushed(factory, world["ana"]) == 0
    assert report["handsets"] == 0 or world["ana_phone"] not in {m["to"] for m in expo.sent}


# ────────────────────────────────────────────────────── the mark, and twice ──


async def test_a_bell_is_pushed_once_and_only_once(factory, world, expo):
    await _person_bell(factory, world["ana"])
    first = await push_notices(factory)
    second = await push_notices(factory)

    assert first["sent"] == 1
    assert second["sent"] == 0
    assert len([m for m in expo.sent if m["to"] == world["ana_phone"]]) == 1
    assert await _pushed(factory, world["ana"]) == 1


async def test_expo_not_answering_marks_nothing(factory, world, expo):
    """A 502 is not a verdict on a handset: nothing is marked and the next pass
    tries again. The opposite —marking anyway— is the one lie this job may not
    tell, and it is the reason the order is send, then mark."""
    expo.fail = True
    await _person_bell(factory, world["ana"])
    report = await push_notices(factory)

    assert report["sent"] == 0
    assert await _pushed(factory, world["ana"]) == 0

    expo.fail = False
    again = await push_notices(factory)
    assert again["sent"] == 1


async def test_a_misaligned_answer_marks_nothing(factory, world, expo):
    """Expo answers one status per message, in order. A different length means the
    positional reading is unsafe, and a mark on the wrong row is a bell that never
    rings again."""
    expo.truncate_to = 0
    await _person_bell(factory, world["ana"])
    report = await push_notices(factory)

    assert report["sent"] == 0
    assert await _pushed(factory, world["ana"]) == 0


async def test_a_bell_beyond_the_horizon_is_never_pushed(factory, world, expo):
    """Six hours, against the mail's seven days, and the number is in the job's
    header: a push from Tuesday is a phone buzzing about something already dealt
    with, and it arrives with no way to tell how old it is."""
    await _person_bell(factory, world["ana"], hours_old=NOTICE_PUSH_HORIZON_HOURS + 2)
    report = await push_notices(factory)

    assert report["sent"] == 0
    assert expo.sent == []
    # NOT marked instead: writing a timestamp for a message nobody sent would be
    # the same lie as marking before sending.
    assert await _pushed(factory, world["ana"]) == 0


# ───────────────────────────────────────────── the handset Expo has buried ──


async def test_a_dead_handset_is_forgotten(factory, world, expo):
    """`DeviceNotRegistered` is the app uninstalled or the token rotated, and it is
    acted on at once: a dead token in that table is a message sent for ever to
    nobody."""
    expo.answers[world["ana_phone"]] = {
        "status": "error",
        "message": "is not a registered push notification recipient",
        "details": {"error": "DeviceNotRegistered"},
    }
    await _person_bell(factory, world["ana"])
    report = await push_notices(factory)

    assert report["forgotten"] == 1
    assert report["sent"] == 0
    async with factory() as session:
        left = (
            await session.execute(
                text("SELECT count(*) FROM device_push_tokens WHERE push_token = :p"),
                {"p": world["ana_phone"]},
            )
        ).scalar_one()
    assert left == 0
    # The bell is NOT marked: nothing was delivered, and the phone that comes back
    # tomorrow should hear about it.
    assert await _pushed(factory, world["ana"]) == 0


async def test_any_other_refusal_leaves_the_handset_alone(factory, world, expo):
    """A `MessageTooBig` or a 429 is Expo's problem and not the handset's. The row
    stays, the bell stays NULL, and the next pass retries."""
    expo.answers[world["ana_phone"]] = {
        "status": "error",
        "message": "Message too big",
        "details": {"error": "MessageTooBig"},
    }
    await _person_bell(factory, world["ana"])
    report = await push_notices(factory)

    assert report["forgotten"] == 0
    async with factory() as session:
        left = (
            await session.execute(
                text("SELECT count(*) FROM device_push_tokens WHERE push_token = :p"),
                {"p": world["ana_phone"]},
            )
        ).scalar_one()
    assert left == 1
    assert await _pushed(factory, world["ana"]) == 0


# ─────────────────────────────────────────────────────────── the switch off ──


async def test_the_channel_can_be_turned_off_in_one_place(factory, world, expo, monkeypatch):
    """`EXPO_PUSH_ENABLED=false` sends nothing and marks nothing, and says so at
    WARNING: somebody turned a channel off and the only way anybody finds out is
    by reading the log."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("EXPO_PUSH_ENABLED", "false")
    get_settings.cache_clear()
    await _person_bell(factory, world["ana"])
    report = await push_notices(factory)

    assert report == {"handsets": 0, "pushes": 0, "sent": 0, "forgotten": 0, "disabled": 1}
    assert expo.sent == []
    assert await _pushed(factory, world["ana"]) == 0


async def test_a_pass_with_no_handset_at_all_does_nothing(factory, expo):
    """The structural difference from the mail's sweep: this one starts from the
    handsets, so a cluster where nobody installed the app does one query and
    stops — which is what makes a two-minute period affordable."""
    report = await push_notices(factory)
    assert report["pushes"] == 0
    assert expo.batches == []


async def test_the_access_token_travels_when_there_is_one(factory, world, monkeypatch):
    """Empty degrades to «send without it», which is how Expo Go works today. With
    a token, Expo refuses unsigned sends for the project, so the header has to be
    there or the whole channel goes dark the day the owner mints one."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("EXPO_ACCESS_TOKEN", "expo-token-for-the-project")
    get_settings.cache_clear()

    seen: list[str | None] = []
    original = httpx2.AsyncClient

    def client(*args, **kwargs):
        def handle(request: httpx2.Request) -> httpx2.Response:
            seen.append(request.headers.get("authorization"))
            messages = json.loads(request.content)
            return httpx2.Response(
                200, json={"data": [{"status": "ok", "id": "1"} for _ in messages]}
            )

        kwargs["transport"] = httpx2.MockTransport(handle)
        return original(*args, **kwargs)

    monkeypatch.setattr(notice_push.httpx2, "AsyncClient", client)
    await _person_bell(factory, world["ana"])
    await push_notices(factory)
    assert seen == ["Bearer expo-token-for-the-project"]
