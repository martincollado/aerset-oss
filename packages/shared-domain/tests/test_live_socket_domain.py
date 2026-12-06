# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pure half of «Rodando»'s live socket (ADR-059): the ring, the lock, the ticket key.

Named `…_domain` on purpose: `apps/api/tests/test_live_socket.py` exists, and two test
files with the same basename break pytest's collection (CLAUDE.md).
"""

from __future__ import annotations

import uuid

import pytest

from aerset_domain import live_socket as ls
from aerset_domain import turn_token


def test_the_ring_names_a_shoot_and_a_topic_and_reads_back() -> None:
    shoot = uuid.uuid4()
    for topic in ls.TOPICS:
        raw = ls.payload(shoot, topic)
        assert raw == f"{shoot}:{topic}"
        assert ls.parse(raw) == (str(shoot), topic)


def test_an_unknown_topic_is_refused_when_rung_and_unreadable_when_heard() -> None:
    with pytest.raises(ValueError):
        ls.payload(uuid.uuid4(), "sesion")
    assert ls.parse(f"{uuid.uuid4()}:sesion") is None
    assert ls.parse("not-a-uuid:session") is None
    assert ls.parse("") is None
    # The tower's own channel carries a bare session id: never mistaken for a shoot ring.
    assert ls.parse(str(uuid.uuid4())) is None


def test_the_payload_is_far_under_postgres_limit() -> None:
    # `pg_notify` refuses payloads of 8000 bytes or more; a ring is ~45.
    assert len(ls.payload(uuid.uuid4(), "checklist")) < 64


def test_the_feeder_lock_is_a_bigint_and_differs_for_shoots_born_together() -> None:
    """uuidv7s minted in the same millisecond share their first bytes: the key must not."""
    base = uuid.uuid4().hex
    siblings = [uuid.UUID(base[:16] + f"{i:016x}") for i in range(200)]
    keys = {ls.feed_lock_key(s) for s in siblings}
    assert len(keys) == len(siblings)
    for key in keys:
        assert -(2**63) <= key < 2**63
    shoot = uuid.uuid4()
    assert ls.feed_lock_key(shoot) == ls.feed_lock_key(str(shoot))


def test_the_ticket_key_is_derived_and_never_the_secret() -> None:
    assert ls.ticket_key("") == ""
    key = ls.ticket_key("s3cret")
    assert key and key != "s3cret" and key == ls.ticket_key("s3cret")
    assert ls.ticket_key("other") != key
    # A turn token signed with the secret is not a ticket, and the other way round.
    turn = turn_token.mint("s3cret", {"t": "x"})
    assert turn_token.read(key, turn) is None
    ticket = turn_token.mint(key, {"p": ls.TICKET_PURPOSE}, ttl_s=ls.TICKET_TTL_S)
    assert turn_token.read("s3cret", ticket) is None
    assert turn_token.read(key, ticket) == {"p": ls.TICKET_PURPOSE}


def test_a_ticket_lasts_a_minute() -> None:
    key = ls.ticket_key("s3cret")
    ticket = turn_token.mint(key, {"p": ls.TICKET_PURPOSE}, now=1_000.0, ttl_s=ls.TICKET_TTL_S)
    assert turn_token.read(key, ticket, now=1_000.0 + ls.TICKET_TTL_S - 1) is not None
    assert turn_token.read(key, ticket, now=1_000.0 + ls.TICKET_TTL_S + 1) is None


def test_the_clocks_keep_their_order() -> None:
    """The heartbeat beats well inside every idle cut and the presence TTL holds two beats."""
    assert ls.HEARTBEAT_S < 60  # any proxy's 60 s idle cut, and Cloudflare's 100 s
    assert ls.WATCHER_TTL_S > 2 * ls.HEARTBEAT_S
    assert ls.CLIENT_SILENT_S > 2 * ls.HEARTBEAT_S
    assert ls.TRAFFIC_FRESH_S > ls.TRAFFIC_EVERY_S
    assert ls.LIVE_FRESH_S > ls.LIVE_EVERY_S
    assert ls.TICKET_TTL_S >= ls.AUTH_TIMEOUT_S


def test_only_a_retry_proof_refusal_is_final() -> None:
    assert {ls.Close.FORBIDDEN, ls.Close.NOT_FOUND} == set(ls.FINAL_CLOSES)
    assert ls.Close.UNAUTHORIZED not in ls.FINAL_CLOSES  # a new ticket can fix it
