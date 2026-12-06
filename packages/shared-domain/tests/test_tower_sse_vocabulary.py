# SPDX-License-Identifier: AGPL-3.0-or-later
"""RODANDO'S TOWER STREAM SAYS THE SAME FIVE WORDS AT BOTH ENDS IT STILL HAS (#372).

`aerset_domain/session_channel.EVENTS` declares the crew channel's Server-Sent
Events once — `hello`, `message`, `transcript`, `presence`, `ended` — and
`apps/api/src/aerset_api/routes/live_channel.py` writes them, every
`_sse("<event>", …)` call, read with `ast`.

**Since ADR-059 (2026-10-02) no client of this tree opens that stream any more**: the
web and the phone take the tower's news from «Rodando»'s live WebSocket, and only
while it is down do they poll the log. The stream stays on the API for the phone
builds already published (5 and 6), so its two server-side ends are still crossed —
and the other half of this file pins the decision: the current clients do NOT read
it (the owner's rule: WebSocket first, polling as the only fallback, no SSE plan B).

The reader RAISES on what it cannot follow — an `_sse` whose first argument is not
a literal — because a reader that skips what it does not understand is the vacuity
of #196 moved into the tooling.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from test_comment_stripping import strip_comments

from aerset_domain import session_channel

ROOT = Path(__file__).resolve().parents[3]
ROUTE = ROOT / "apps" / "api" / "src" / "aerset_api" / "routes" / "live_channel.py"
WEB = ROOT / "apps" / "web" / "src" / "lib" / "tower.ts"
MOBILE = ROOT / "apps" / "mobile" / "src" / "live" / "tower.ts"

#: What a client reading the SSE stream would have to say: the route's address, or a
#: browser `EventSource`. Neither may appear in the clients of this tree any more.
_STREAM_READER = re.compile(r"/channel\b|EventSource|TOWER_EVENTS|text/event-stream.*channel")


def emitted_by_the_route() -> set[str]:
    """Every event name the route writes, from its `_sse(...)` calls."""
    tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_sse"):
            continue
        first = node.args[0] if node.args else None
        if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
            raise AssertionError(
                f"{ROUTE.name}:{node.lineno}: an `_sse` whose event is not a literal — "
                "the guard cannot read it, so it refuses instead of skipping it"
            )
        found.add(first.value)
    assert found, f"{ROUTE.name} emits no `_sse` event at all — the reader is lost"
    return found


def test_the_route_emits_exactly_the_declared_events() -> None:
    assert emitted_by_the_route() == set(session_channel.EVENTS)


def _readers_in(source: Path) -> list[str]:
    # The prose may say why the stream is gone; only the CODE may not open it.
    text = strip_comments(source.read_text(encoding="utf-8"), lines="all")
    return [m.group(0) for m in _STREAM_READER.finditer(text)]


def test_the_browser_no_longer_opens_the_stream() -> None:
    assert _readers_in(WEB) == [], "the web reads the tower from the live socket (ADR-059)"


def test_the_phone_no_longer_opens_the_stream() -> None:
    assert _readers_in(MOBILE) == [], "the phone reads the tower from the live socket (ADR-059)"


def test_probe_a_stream_reader_is_seen(tmp_path: Path) -> None:
    """The reader must SEE a client that opens the stream, or the tests above are vacuous."""
    drifted = tmp_path / "tower.ts"
    drifted.write_text(
        "const s = new EventSource(`/studio/api/torre/canal?after=${id}`);\n",
        encoding="utf-8",
    )
    assert _readers_in(drifted)
