# SPDX-License-Identifier: AGPL-3.0-or-later
"""«RODANDO»'S LIVE SOCKET SAYS THE SAME WORDS AT EVERY END (ADR-059).

The live WebSocket's vocabulary is declared once, in `aerset_domain/live_socket.py`,
and spoken by ends that do not import each other:

1. the declaration — `TOPICS`, `SERVER_MESSAGES`, `CLIENT_MESSAGES`, `DEVICES`, `Close`;
2. `apps/api/src/aerset_api/routes/live_socket.py` — the frames it really sends (the
   `type: Literal[...]` of its models) and the client frames it really reads;
3. every WRITER of «Rodando» — each `ring_shoot(…, "<topic>")` in the API and the
   worker's `live_socket.payload(…, "<topic>")` — which may only ring a declared topic;
4. `packages/live-core/socket.ts` — the connection both clients run;
5. the two screens' dispatchers (`useLiveSocket.ts`, web and phone), which must handle
   every frame the server sends (an unhandled `type` is dropped in silence);
6. migration 0159's literals (the devices and the languages a presence row may hold);
7. the hand-written `LiveWatcher` of BOTH clients against `WatcherOut` (the web's other
   frames are paired in `test_wire_field_names.py`; the phone's nest generated types).

The failure this exists for is the SSE one `test_tower_sse_vocabulary.py` was written
after, moved to a socket: a renamed frame is not an error anywhere — the server keeps
sending it, the socket stays open, and the screen simply never changes. A session
started on the phone that the tablet never sees, with every test green.

Every reader RAISES on what it cannot follow, because a reader that skips what it does
not understand is the vacuity of #196 built into the tooling.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from test_comment_stripping import strip_comments

from aerset_domain import live_socket

ROOT = Path(__file__).resolve().parents[3]
ROUTE = ROOT / "apps" / "api" / "src" / "aerset_api" / "routes" / "live_socket.py"
API_ROUTES = ROOT / "apps" / "api" / "src" / "aerset_api" / "routes"
WORKER = ROOT / "apps" / "worker" / "src" / "aerset_worker"
CORE = ROOT / "packages" / "live-core" / "socket.ts"
WEB_HOOK = ROOT / "apps" / "web" / "src" / "components" / "live" / "useLiveSocket.ts"
PHONE_HOOK = ROOT / "apps" / "mobile" / "src" / "live" / "useLiveSocket.ts"
WEB_LIVE = ROOT / "apps" / "web" / "src" / "lib" / "live.ts"
PHONE_MODEL = ROOT / "apps" / "mobile" / "src" / "live" / "model.ts"
MIGRATION = ROOT / "apps" / "api" / "alembic" / "versions" / "0159_rodando_lives_on_a_socket.py"

#: Frames the live-core connection answers itself and never hands to a screen.
HANDLED_BY_THE_CONNECTION = {"ping", "bye"}
#: Topics rung by the socket module or the feeder, not by a write route.
RUNG_BY_THE_SOCKET = {"live", "traffic", "presence"}


def _ts_list(source: Path, name: str) -> list[str]:
    match = re.search(
        rf"export const {name}\s*=\s*\[([^\]]*)\]\s*as const", source.read_text("utf-8")
    )
    assert match, f"{source.relative_to(ROOT)} no longer exports {name} ... as const"
    return re.findall(r"'([a-z_]+)'", match.group(1))


def _literal_types(tree: ast.Module) -> set[str]:
    """Every `type: Literal["x", …]` declared on a model of the route."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "type"
        ):
            continue
        annotation = node.annotation
        if not (
            isinstance(annotation, ast.Subscript)
            and getattr(annotation.value, "id", None) == "Literal"
        ):
            raise AssertionError(f"{ROUTE.name}:{node.lineno}: a `type` that is not a Literal")
        values = (
            annotation.slice.elts if isinstance(annotation.slice, ast.Tuple) else [annotation.slice]
        )
        for v in values:
            if not (isinstance(v, ast.Constant) and isinstance(v.value, str)):
                raise AssertionError(
                    f"{ROUTE.name}:{node.lineno}: a `type` value that is not a literal"
                )
            found.add(v.value)
    return found


def _rung(source: Path) -> list[str]:
    """Every topic a module rings: `ring_shoot(…, "<topic>")` and `payload(…, "<topic>")`."""
    tree = ast.parse(source.read_text(encoding="utf-8"))
    topics: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = (
            node.func.attr
            if isinstance(node.func, ast.Attribute)
            else getattr(node.func, "id", None)
        )
        if name not in {"ring_shoot", "payload"} or len(node.args) < 2:
            continue
        topic = node.args[-1] if name == "payload" else node.args[2] if len(node.args) > 2 else None
        if topic is None:
            continue
        if not (isinstance(topic, ast.Constant) and isinstance(topic.value, str)):
            # The socket module rings the feed's kinds from a loop variable; everything
            # else must be a literal the guard can read.
            if source.name in {"live_socket.py", "channel_hub.py"}:
                continue
            raise AssertionError(
                f"{source.relative_to(ROOT)}:{node.lineno}: a topic that is not a literal"
            )
        topics.append(topic.value)
    return topics


def _interface_fields(source: Path, name: str) -> set[str]:
    """The TOP-LEVEL field names of an `interface` or an object `type`, one line or many."""
    text = strip_comments(source.read_text(encoding="utf-8"), lines="all")
    match = re.search(rf"export (?:interface|type) {name}\b[^{{]*\{{", text)
    assert match, f"{source.relative_to(ROOT)} has no {name}"
    depth, i, start = 1, match.end(), match.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    body = text[start : i - 1]
    fields: set[str] = set()
    depth = 0
    for m in re.finditer(r"[{}]|(?:^|[;{\n])\s*([a-z_]+)\??:", body):
        if m.group(0) == "{":
            depth += 1
        elif m.group(0) == "}":
            depth -= 1
        elif depth == 0 and m.group(1):
            fields.add(m.group(1))
    return fields


def _model_fields(name: str) -> set[str]:
    tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == name:
            return {
                s.target.id
                for s in node.body
                if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)
            }
    raise AssertionError(f"{ROUTE.name} has no {name}")


# --- the declaration and the route ---------------------------------------------------------


def test_the_route_sends_exactly_the_declared_frames() -> None:
    sent = _literal_types(ast.parse(ROUTE.read_text(encoding="utf-8")))
    assert sent == set(live_socket.SERVER_MESSAGES)


def _function_source(name: str) -> str:
    text = ROUTE.read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node) or ""
    raise AssertionError(f"{ROUTE.name} has no {name}()")


def test_the_route_reads_only_declared_client_frames() -> None:
    # The client's frames are read in two places: the first one (`auth`) and the rest.
    read = set(re.findall(r'kind == "([a-z_]+)"', _function_source("_receive"))) | set(
        re.findall(r'get\("type"\) != "([a-z_]+)"', _function_source("live_socket"))
    )
    assert read, "the reader found no client frame in the route — it is lost"
    assert read <= set(live_socket.CLIENT_MESSAGES)


# --- every writer rings a declared topic ------------------------------------------------------


def test_every_writer_rings_a_declared_topic() -> None:
    rung: dict[str, list[str]] = {}
    for source in [*API_ROUTES.glob("*.py"), *WORKER.rglob("*.py")]:
        for topic in _rung(source):
            rung.setdefault(topic, []).append(source.name)
    assert rung, "no writer rings the live socket at all — the reader is lost"
    unknown = set(rung) - set(live_socket.TOPICS)
    assert not unknown, f"rung but not declared: {unknown}"
    # Every topic a WRITE produces is rung by some write; the rest by the socket module.
    silent = set(live_socket.TOPICS) - set(rung) - RUNG_BY_THE_SOCKET
    assert not silent, f"declared and never rung by a write: {silent}"


def test_the_owners_case_is_rung_where_it_happens() -> None:
    """Starting and ending the day ring `session` — the tablet must see it at once."""
    live_py = (API_ROUTES / "live.py").read_text(encoding="utf-8")
    for route in ("async def start_session", "async def end_session", "async def record_event"):
        body = live_py.split(route, 1)[1].split("\n@router", 1)[0]
        assert 'ring_shoot(session, shoot_id, "session")' in body, route


# --- the connection and the screens --------------------------------------------------------------


def test_live_core_speaks_the_declared_words() -> None:
    assert _ts_list(CORE, "SERVER_MESSAGES") == list(live_socket.SERVER_MESSAGES)
    assert _ts_list(CORE, "CLIENT_MESSAGES") == list(live_socket.CLIENT_MESSAGES)
    assert _ts_list(CORE, "DEVICES") == list(live_socket.DEVICES)


def test_live_core_has_the_same_close_codes() -> None:
    text = CORE.read_text(encoding="utf-8")
    block = re.search(r"export const CLOSE = \{(.*?)\} as const", text, re.S)
    assert block, "live-core no longer exports CLOSE"
    pairs = dict(re.findall(r"([A-Z_]+):\s*(\d+)", block.group(1)))
    assert {k: int(v) for k, v in pairs.items()} == {c.name: int(c) for c in live_socket.Close}
    finals = re.search(r"FINAL_CLOSES[^=]*=\s*new Set\(\[([^\]]*)\]", text)
    assert finals, "live-core no longer declares FINAL_CLOSES"
    named = set(re.findall(r"CLOSE\.([A-Z_]+)", finals.group(1)))
    assert {live_socket.Close[n] for n in named} == set(live_socket.FINAL_CLOSES)


def test_both_screens_handle_every_frame_the_server_sends() -> None:
    expected = set(live_socket.SERVER_MESSAGES) - HANDLED_BY_THE_CONNECTION
    for hook in (WEB_HOOK, PHONE_HOOK):
        handled = set(re.findall(r"case '([a-z_]+)':", hook.read_text(encoding="utf-8")))
        assert handled == expected, f"{hook.relative_to(ROOT)} handles {sorted(handled)}"


def test_the_watcher_is_read_with_the_same_fields_on_both_clients() -> None:
    fields = _model_fields("WatcherOut")
    assert _interface_fields(WEB_LIVE, "LiveWatcher") == fields
    assert _interface_fields(PHONE_MODEL, "LiveWatcher") == fields


def test_the_phone_s_envelopes_carry_the_server_s_fields() -> None:
    for model, interface in (
        ("HelloOut", "SocketHello"),
        ("SessionPushOut", "SocketSessionPush"),
        ("TowerPushOut", "SocketTowerPush"),
        ("VideosPushOut", "SocketVideosPush"),
        ("FeedPushOut", "SocketFeedPush"),
        ("PresencePushOut", "SocketPresencePush"),
    ):
        assert _interface_fields(PHONE_MODEL, interface) == _model_fields(model), interface


# --- the migration --------------------------------------------------------------------------------


def test_the_migration_holds_the_declared_devices_and_languages() -> None:
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    literals: dict[str, tuple[str, ...]] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Tuple)
        ):
            literals[node.targets[0].id] = tuple(
                e.value for e in node.value.elts if isinstance(e, ast.Constant)
            )
    assert literals["_DEVICES"] == live_socket.DEVICES
    from aerset_domain.language import LOCALES

    assert set(literals["_LOCALES"]) == set(LOCALES)


# --- the probes: each reader must SEE a drift ------------------------------------------------------


def test_probe_a_renamed_frame_is_seen(tmp_path: Path) -> None:
    drifted = tmp_path / "socket.ts"
    drifted.write_text(
        "export const SERVER_MESSAGES = ['hello', 'sesion', 'checklist'] as const;\n",
        encoding="utf-8",
    )
    assert _ts_list(drifted, "SERVER_MESSAGES") != list(live_socket.SERVER_MESSAGES)


def test_probe_an_undeclared_topic_is_seen(tmp_path: Path) -> None:
    writer = tmp_path / "writer.py"
    writer.write_text('async def f(s, shoot):\n    await ring_shoot(s, shoot, "sesion")\n', "utf-8")
    assert set(_rung(writer)) - set(live_socket.TOPICS) == {"sesion"}
