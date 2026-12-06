# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sharing a «Preguntar» answer with the crew, through the real ASGI stack (migration 0160).

The owner's decision of 2026-10-02: an answer of «Preguntar» is PRIVATE to whoever
asked (a turn of their own assistant conversation, #197) and they can SHARE it with
the crew with an explicit gesture. Measured here with two people of one studio and a
stranger of another, the app role and a real Postgres (the `tower` fixture of
`test_live_channel_route.py`):

- the asker shares by the answer's ID and the crew reads the question (without the
  live context Rodando appended), the answer in plain text, when it was answered and
  what the assistant consulted — and a reader that does not know the kind gets ONE
  line with the assistant's rule (#223);
- **the bell rings**: the other participant's stream receives it (the published
  phones' SSE), and the live socket's `tower` push carries it (`test_live_socket.py`);
- sharing twice is ONE row and the second answer is a 200 with it;
- **nobody shares somebody else's answer**: a colleague's private turn is a 404, a
  turn of a conversation they SHARED is visible and is a 403, another studio's is a
  404 — through the routes and through RLS;
- a turn that is not a Rodando answer, one from before the session opened, one too
  long, an ended session, no switch: each refused with its key; the limit cuts;
- the app role cannot edit or delete a shared answer (append-only, like the log);
- the migration's literals and the domain's vocabulary are the same.
"""

from __future__ import annotations

import ast
import asyncio
import json
import re
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
import test_live_channel_route as channel_suite
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerset_domain import session_channel as channel
from aerset_domain import shared_answer
from aerset_domain.rate_limits import SHARED_ANSWERS_PER_USER

#: The tower suite's fixtures and helpers, reused rather than copied: the same shoot,
#: session, people and the same one-client-for-several-people harness.
tower = channel_suite.tower
_short_windows = channel_suite._short_windows
crew = channel_suite.crew
events = channel_suite.events
who = channel_suite.who

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "0160_a_shared_answer_reaches_the_crew.py"
)

QUESTION = "¿Qué viento hay a 80 metros?"
CONTEXT = (
    f"{shared_answer.CONTEXT_HEADERS['es']}\nPunto: 43.43000, -4.03000; altura máxima "
    "planificada 60 m.\nViento en altura: 4,5 m/s a 80 m (Open-Meteo, 17:00)."
)
#: What the model wrote: Markdown the card never paints (`spoken_answer.plain_text`).
ANSWER_MD = "A 80 metros, **4,5 m/s** del noroeste según Open-Meteo a las 17:00."
ANSWER = "A 80 metros, 4,5 m/s del noroeste según Open-Meteo a las 17:00."
TOOLS = json.dumps(
    [
        {"name": "flight_requirements", "arguments": {"lat": 43.43}, "result": "…"},
        {"name": "flight_requirements", "arguments": {"lat": 43.44}, "result": "…"},
        {"name": "search_regulation", "arguments": {"q": "viento"}, "result": "…"},
        {"name": "Not An Identifier!", "arguments": {}, "result": "…"},
    ]
)


@pytest_asyncio.fixture
async def turns(black_box_admin_engine, tower):
    """Write assistant turns as «Preguntar» stores them, and clean them afterwards."""
    made: list[str] = []

    async def turn(
        user: str,
        *,
        tenant: str | None = None,
        asked: str = QUESTION,
        answer: str = ANSWER_MD,
        context: bool = True,
        shared: bool = False,
        hours_ago: float = 0.0,
        tool_calls: str | None = TOOLS,
    ) -> str:
        conversation = str(uuid.uuid4())
        made.append(conversation)
        stored = f"{asked}\n\n{CONTEXT}" if context else asked
        async with black_box_admin_engine.begin() as conn:
            when = (
                await conn.execute(
                    text("SELECT now() - make_interval(secs => :s)"), {"s": hours_ago * 3600}
                )
            ).scalar_one()
            await conn.execute(
                text(
                    "INSERT INTO agent_sessions (id, tenant_id, title, created_by, shared_at) "
                    "VALUES (:id, :t, 'Rodando', :u, CASE WHEN :shared THEN now() END)"
                ),
                {
                    "id": conversation,
                    "t": tenant or tower.tenant,
                    "u": user,
                    "shared": shared,
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO agent_messages (tenant_id, session_id, role, content, created_at) "
                    "VALUES (:t, :s, 'user', :c, :at)"
                ),
                {"t": tenant or tower.tenant, "s": conversation, "c": stored, "at": when},
            )
            return str(
                (
                    await conn.execute(
                        text(
                            "INSERT INTO agent_messages (tenant_id, session_id, role, content, "
                            "tool_calls, created_at) VALUES (:t, :s, 'model', :c, :calls, :at) "
                            "RETURNING id"
                        ),
                        {
                            "t": tenant or tower.tenant,
                            "s": conversation,
                            "c": answer,
                            "calls": tool_calls,
                            "at": when,
                        },
                    )
                ).scalar_one()
            )

    yield turn
    async with black_box_admin_engine.begin() as conn:
        for conversation in made:
            await conn.execute(
                text("DELETE FROM agent_sessions WHERE id = :s"), {"s": conversation}
            )
        for person in (tower.pilot, tower.observer, tower.stranger):
            await conn.execute(
                text("DELETE FROM rate_limit WHERE bucket = :b"),
                {"b": f"{SHARED_ANSWERS_PER_USER.prefix}{person}"},
            )


@pytest_asyncio.fixture
async def other_session(black_box_admin_engine, tower):
    """A shoot of the STRANGER's studio with an open session: B's own tower."""
    ids = {k: str(uuid.uuid4()) for k in ("project", "location", "shoot", "session")}
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO projects(id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'Otra torre', :slug, 'ACTIVE')"
            ),
            {"id": ids["project"], "t": tower.other, "slug": f"other-{uuid.uuid4().hex[:8]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                "VALUES (:id, :t, 'Liencres', 'RURAL', 43.45, -3.95)"
            ),
            {"id": ids["location"], "t": tower.other},
        )
        await conn.execute(
            text(
                "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                "status, max_height_m) VALUES (:id, :t, :p, :l, CURRENT_DATE, 'PLANNED', 60)"
            ),
            {"id": ids["shoot"], "t": tower.other, "p": ids["project"], "l": ids["location"]},
        )
        await conn.execute(
            text(
                "INSERT INTO shoot_sessions (id, tenant_id, shoot_id, started_by) "
                "VALUES (:id, :t, :s, :u)"
            ),
            {"id": ids["session"], "t": tower.other, "s": ids["shoot"], "u": tower.stranger},
        )
    yield f"/shoots/{ids['shoot']}/sessions/{ids['session']}"
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(text("DELETE FROM shoots WHERE id = :s"), {"s": ids["shoot"]})
        await conn.execute(text("DELETE FROM locations WHERE id = :l"), {"l": ids["location"]})
        await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": ids["project"]})


async def _rows(engine, tower) -> list[dict]:
    async with engine.begin() as conn:
        return [
            dict(r)
            for r in (
                await conn.execute(
                    text(
                        "SELECT id, kind, created_by, ask_message_id FROM shoot_session_messages "
                        "WHERE session_id = :s"
                    ),
                    {"s": tower.session},
                )
            ).mappings()
        ]


# --- the share, and what the crew reads -----------------------------------------------------


async def test_the_asker_shares_and_the_crew_reads_it(black_box_engine, tower, turns):
    answer_id = await turns(tower.pilot)
    async with crew(black_box_engine, tower.tenant_of) as http:
        shared = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": answer_id}, headers=who(tower.pilot)
        )
        log_es = await http.get(f"{tower.base}/messages", headers=who(tower.observer))
        log_en = await http.get(f"{tower.base}/messages", headers=who(tower.observer, "en"))
    assert shared.status_code == 201, shared.text
    mine = shared.json()
    assert mine["kind"] == "ask" and mine["by_me"] is True
    assert mine["sender_name"] == tower.pilot and mine["crew_role"] == "crew"
    # The question as asked — the live context stays out — and the answer as the card
    # painted it, without the model's asterisks.
    assert mine["question"] == QUESTION
    assert mine["answer"] == ANSWER
    assert "Contexto de Rodando" not in json.dumps(mine)
    # The tools, once each and identifiers only: arguments and results never travel.
    assert mine["consulted"] == ["flight_requirements", "search_regulation"]
    assert mine["answer_message_id"] == answer_id
    assert mine["answered_at"] is not None
    # Nothing of a call, a line or a note — and nothing that would be SPOKEN.
    assert mine["reason"] is None and mine["severity"] is None and mine["message"] is None
    assert mine["audio_available"] is False

    theirs = {m["id"]: m for m in log_es.json()["messages"]}[mine["id"]]
    assert theirs["by_me"] is False and theirs["answer"] == ANSWER
    # A reader that does not know the kind prints `text`: the question, the answer
    # and the assistant's rule, in the READER's language.
    assert theirs["text"] == shared_answer.fallback_line(QUESTION, ANSWER, "es")
    assert "no autoriza nada" in theirs["text"] and QUESTION in theirs["text"]
    in_english = {m["id"]: m for m in log_en.json()["messages"]}[mine["id"]]
    assert "it authorises nothing" in in_english["text"]


async def test_the_other_participant_receives_it_on_the_stream(
    black_box_engine, tower, turns, monkeypatch
):
    """The published phones' SSE: the bell a share rings wakes the other stream.

    A window of twelve seconds and not two: the share is read from the asker's
    conversation first, and on a loaded laptop that POST alone has taken four
    seconds — longer than the suite's two-second window, which then closes first.
    """
    monkeypatch.setattr(channel, "WINDOW_S", 12)
    answer_id = await turns(tower.pilot)
    async with crew(black_box_engine, tower.tenant_of) as http:

        async def listen():
            return await http.get(f"{tower.base}/channel", headers=who(tower.observer))

        stream = asyncio.create_task(listen())
        await asyncio.sleep(0.4)
        shared = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": answer_id}, headers=who(tower.pilot)
        )
        body = (await stream).text
    assert shared.status_code == 201, shared.text
    got = [e["data"] for e in events(body) if e["event"] == "message"]
    assert [m["id"] for m in got] == [shared.json()["id"]]
    assert got[0]["kind"] == "ask" and got[0]["question"] == QUESTION and got[0]["by_me"] is False


async def test_sharing_twice_is_one_row(black_box_admin_engine, black_box_engine, tower, turns):
    answer_id = await turns(tower.pilot)
    async with crew(black_box_engine, tower.tenant_of) as http:
        first = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": answer_id}, headers=who(tower.pilot)
        )
        again = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": answer_id}, headers=who(tower.pilot)
        )
    assert first.status_code == 201, first.text
    assert again.status_code == 200, again.text
    assert again.json()["id"] == first.json()["id"]
    rows = await _rows(black_box_admin_engine, tower)
    assert [r["kind"] for r in rows] == ["ask"]
    async with black_box_admin_engine.begin() as conn:
        hits = (
            await conn.execute(
                text("SELECT coalesce(sum(count), 0) FROM rate_limit WHERE bucket = :b"),
                {"b": f"{SHARED_ANSWERS_PER_USER.prefix}{tower.pilot}"},
            )
        ).scalar_one()
    # The second press is the same share, and not a second one for the limit.
    assert hits == 1


# --- nobody shares somebody else's answer -----------------------------------------------------


async def test_a_colleagues_private_answer_is_a_404_and_a_shared_one_a_403(
    black_box_admin_engine, black_box_engine, tower, turns
):
    private = await turns(tower.pilot)
    in_a_shared_thread = await turns(tower.pilot, shared=True)
    async with crew(black_box_engine, tower.tenant_of) as http:
        h = who(tower.observer)
        hidden = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": private}, headers=h
        )
        visible = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": in_a_shared_thread}, headers=h
        )
        nobody = str(uuid.uuid4())
        ghost = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": nobody}, headers=h
        )
    assert hidden.status_code == 404, hidden.text
    assert ghost.status_code == 404, ghost.text
    # «Not found» and «not yours» are told apart only where the thread IS visible (#197).
    # The same sentence for «somebody's private turn» and «no such turn»: no oracle.
    assert hidden.json()["detail"].replace(private, "?") == ghost.json()["detail"].replace(
        nobody, "?"
    )
    assert visible.status_code == 403, visible.text
    assert visible.json()["code"] == "shoot_session.answer_not_yours"
    assert await _rows(black_box_admin_engine, tower) == []


async def test_another_studio_cannot_share_into_its_tower_an_answer_of_ours(
    black_box_admin_engine, black_box_engine, tower, turns, other_session
):
    ours = await turns(tower.pilot)
    theirs = await turns(tower.stranger, tenant=tower.other)
    async with crew(black_box_engine, tower.tenant_of) as http:
        # The stranger names OUR answer from THEIR session: RLS hides it, a 404.
        across = await http.post(
            f"{other_session}/shared-answers",
            json={"message_id": ours},
            headers=who(tower.stranger),
        )
        # And into OUR session they do not even reach the door.
        into_ours = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": theirs}, headers=who(tower.stranger)
        )
        # Their own answer in their own tower works: the frontier is the studio.
        own = await http.post(
            f"{other_session}/shared-answers",
            json={"message_id": theirs},
            headers=who(tower.stranger),
        )
        # And our pilot cannot pull the stranger's answer into our tower either.
        pulled = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": theirs}, headers=who(tower.pilot)
        )
        ours_log = await http.get(f"{tower.base}/messages", headers=who(tower.pilot))
    assert across.status_code == 404, across.text
    assert into_ours.status_code == 404, into_ours.text
    assert own.status_code == 201, own.text
    assert pulled.status_code == 404, pulled.text
    assert ours_log.json()["messages"] == []
    assert await _rows(black_box_admin_engine, tower) == []


async def test_rls_hides_a_shared_answer_and_the_app_role_cannot_edit_it(
    black_box_engine, tower, turns
):
    answer_id = await turns(tower.pilot)
    async with crew(black_box_engine, tower.tenant_of) as http:
        shared = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": answer_id}, headers=who(tower.pilot)
        )
    message_id = shared.json()["id"]
    async with black_box_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": tower.other}
        )
        seen = (
            await conn.execute(
                text("SELECT count(*) FROM shoot_session_messages WHERE kind = 'ask'")
            )
        ).scalar_one()
        assert seen == 0
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": tower.tenant}
        )
        mine = (
            await conn.execute(
                text("SELECT count(*) FROM shoot_session_messages WHERE id = :id"),
                {"id": message_id},
            )
        ).scalar_one()
        assert mine == 1
        for statement in (
            "UPDATE shoot_session_messages SET ask_answer = 'otra cosa' WHERE id = :id",
            "UPDATE shoot_session_messages SET ask_question = 'otra' WHERE id = :id",
            "DELETE FROM shoot_session_messages WHERE id = :id",
        ):
            with pytest.raises(DBAPIError, match="permission denied"):
                async with conn.begin_nested():
                    await conn.execute(text(statement), {"id": message_id})


# --- what is refused, with its key ----------------------------------------------------------


async def test_a_turn_that_is_not_a_rodando_answer_old_or_long_is_refused(
    black_box_admin_engine, black_box_engine, tower, turns
):
    chat_turn = await turns(tower.pilot, context=False)
    before = await turns(tower.pilot, hours_ago=3)
    too_long = await turns(tower.pilot, answer="viento " * 400)
    async with crew(black_box_engine, tower.tenant_of) as http:
        h = who(tower.pilot)
        not_rodando = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": chat_turn}, headers=h
        )
        older = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": before}, headers=h
        )
        longer = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": too_long}, headers=h
        )
        words = await http.post(
            f"{tower.base}/shared-answers",
            json={"message_id": chat_turn, "answer": "lo que yo quiera"},
            headers=h,
        )
    assert not_rodando.status_code == 422
    assert not_rodando.json()["code"] == "shoot_session.answer_not_from_rodando"
    assert older.status_code == 422
    assert older.json()["code"] == "shoot_session.answer_before_session"
    assert longer.status_code == 422
    assert longer.json()["code"] == "shoot_session.answer_too_long"
    # The words are the server's to read: a client cannot send an answer.
    assert words.status_code == 422
    assert await _rows(black_box_admin_engine, tower) == []


async def test_an_ended_session_and_no_switch_refuse(
    black_box_admin_engine, black_box_engine, tower, turns
):
    answer_id = await turns(tower.pilot)
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM user_features WHERE user_id = :u"), {"u": tower.observer}
        )
    observers = await turns(tower.observer)
    async with crew(black_box_engine, tower.tenant_of) as http:
        switched_off = await http.post(
            f"{tower.base}/shared-answers",
            json={"message_id": observers},
            headers=who(tower.observer),
        )
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(
                text("UPDATE shoot_sessions SET ended_at = now() WHERE id = :s"),
                {"s": tower.session},
            )
        ended = await http.post(
            f"{tower.base}/shared-answers", json={"message_id": answer_id}, headers=who(tower.pilot)
        )
    assert switched_off.status_code == 403
    assert switched_off.json()["code"] == "live.not_enabled"
    assert ended.status_code == 409
    assert ended.json()["code"] == "shoot_session.already_ended"


async def test_the_share_limit_cuts_at_its_number(black_box_engine, tower, turns):
    answers = [await turns(tower.pilot) for _ in range(SHARED_ANSWERS_PER_USER.limit + 1)]
    async with crew(black_box_engine, tower.tenant_of) as http:
        codes = [
            (
                await http.post(
                    f"{tower.base}/shared-answers",
                    json={"message_id": a},
                    headers=who(tower.pilot),
                )
            ).status_code
            for a in answers
        ]
    assert codes == [201] * SHARED_ANSWERS_PER_USER.limit + [429]


# --- the vocabulary, crossed ---------------------------------------------------------------


def _literal(name: str):
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not in {MIGRATION.name}")


def test_the_migration_and_the_domain_say_the_same() -> None:
    assert _literal("_KINDS") == channel.KINDS
    assert channel.ASK in channel.KINDS
    assert _literal("_MAX_QUESTION_CHARS") == shared_answer.MAX_QUESTION_CHARS
    assert _literal("_MAX_ANSWER_CHARS") == shared_answer.MAX_ANSWER_CHARS
    assert _literal("_MAX_CONSULTED") == shared_answer.MAX_CONSULTED


def test_the_question_is_cut_at_the_context_in_both_languages() -> None:
    for header in shared_answer.CONTEXT_HEADERS.values():
        assert shared_answer.asked_part(f"  ¿Y el NOTAM?  \n\n{header}\nPunto: …") == "¿Y el NOTAM?"
    assert shared_answer.asked_part("Una pregunta del chat del estudio") is None
    assert shared_answer.asked_part(f"\n\n{shared_answer.CONTEXT_HEADERS['en']}") is None


def test_only_tool_names_travel_and_never_their_arguments() -> None:
    assert shared_answer.consulted_of(TOOLS) == ["flight_requirements", "search_regulation"]
    assert shared_answer.consulted_of(None) == []
    assert shared_answer.consulted_of("not json") == []
    assert shared_answer.consulted_of('{"name": "x"}') == []
    many = json.dumps([{"name": f"tool_{i}"} for i in range(40)])
    assert len(shared_answer.consulted_of(many)) == shared_answer.MAX_CONSULTED


def test_the_route_reads_the_context_header_from_the_domain() -> None:
    """One string, two readers: the context `live_voice` writes is the one the share cuts."""
    source = (
        Path(__file__).resolve().parents[1] / "src" / "aerset_api" / "routes" / "live_voice.py"
    ).read_text(encoding="utf-8")
    assert "shared_answer.CONTEXT_HEADERS" in source
    for header in shared_answer.CONTEXT_HEADERS.values():
        assert header not in source, f"{header!r} written twice"
    assert re.search(r"live context|contexto", shared_answer.__doc__ or "")


def test_a_shared_answer_is_never_said_by_the_voice() -> None:
    """Shown, never spoken: no announcer reason exists for it and the route rings no voice."""
    from aerset_domain import live_announcer

    assert not any(r.startswith("ask") for r in live_announcer.REASONS)
