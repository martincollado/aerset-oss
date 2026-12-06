# SPDX-License-Identifier: AGPL-3.0-or-later
"""«PREGUNTAR» STREAMED SAYS THE SAME WORDS AT EVERY END.

`POST /v1/live/voice/ask/stream` (the owner, 2026-10-01: «que por streaming te diga
qué está haciendo en ese momento como lo hace el asistente») has its vocabulary in
`aerset_domain/voice_ask_events.py`, and the same discipline as the chat's stream
(`test_agent_sse_vocabulary.py`, whose readers this file reuses rather than copies):

1. **The route** (`routes/live_voice.py`) writes exactly the seven frames, each with
   exactly the fields the vocabulary declares — read with `ast` off its `sse({...})`
   literals, so a `**` splat is a red test, not an invisible field.
2. **The `call` IS the assistant's**: the vocabulary imports `agent_events.CallEvent`
   and does not redeclare it, so the cockpit's progress and the chat panel's are one
   event. A second `CallEvent` here would be the «second machinery» the brief forbade.
3. **`done` carries what `AskOut` carries**, field for field: the JSON route and the
   stream hand the screen the same object.
4. **The reader** (`packages/live-core/ask-progress.ts::readAskFrame`, shared by the
   web's island and the phone) handles the seven and reads nothing undeclared.
5. **Every tool of the agent has a step label key** (`STEP_KEYS`), so no raw
   identifier reaches a pilot mid-flight; a tool born tomorrow is a red test here,
   not «flight_requirements» printed on the card.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from test_agent_sse_vocabulary import _keys, _segments, _type_of
from test_comment_stripping import strip_comments

from aerset_domain import agent_events, voice_ask_events
from aerset_domain.voice_ask_events import VOICE_ASK_EVENT_TYPES

ROOT = Path(__file__).resolve().parents[3]
VOCABULARY = ROOT / "packages/shared-domain/src/aerset_domain/voice_ask_events.py"
ROUTE = ROOT / "apps/api/src/aerset_api/routes/live_voice.py"
READER = ROOT / "packages/live-core/ask-progress.ts"
AGENT_TOOLS = ROOT / "apps/agent/src/aerset_agent/tools.py"


def _typed_dicts(tree: ast.Module) -> dict[str, set[str]]:
    """`{event type: fields}` of the TypedDicts a module DECLARES."""
    out: dict[str, set[str]] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        fields = {
            s.target.id
            for s in node.body
            if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)
        }
        for s in node.body:
            if (
                isinstance(s, ast.AnnAssign)
                and isinstance(s.target, ast.Name)
                and s.target.id == "type"
                and isinstance(s.annotation, ast.Subscript)
                and isinstance(s.annotation.slice, ast.Constant)
            ):
                out[s.annotation.slice.value] = fields
    return out


def _vocabulary() -> dict[str, set[str]]:
    declared = _typed_dicts(ast.parse(VOCABULARY.read_text(encoding="utf-8")))
    # `call` is imported, never declared here: its fields are the assistant's.
    assert "call" not in declared, "voice_ask_events.py redeclares the assistant's `call`"
    declared["call"] = set(agent_events.CallEvent.__annotations__)
    return declared


def _route() -> dict[str, set[str]]:
    written: dict[str, set[str]] = {}
    for node in ast.walk(ast.parse(ROUTE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sse":
            assert len(node.args) == 1, "`sse()` takes one frame"
            kind = _type_of(node.args[0], ROUTE.name)
            assert kind is not None, f"{ROUTE.name}: an `sse()` frame without a literal type"
            written.setdefault(kind, set()).update(_keys(node.args[0], ROUTE.name))
    assert written, f"{ROUTE.name}: no `sse({{...}})` frame found — the reader must follow it"
    return written


def _ask_out_fields() -> set[str]:
    tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AskOut")
    return {
        s.target.id
        for s in cls.body
        if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)
    }


def test_the_vocabulary_lists_the_seven_frames_it_declares() -> None:
    assert set(_vocabulary()) == set(VOICE_ASK_EVENT_TYPES)


def test_the_call_frame_IS_the_assistants() -> None:
    assert voice_ask_events.CallEvent is agent_events.CallEvent


def test_the_route_writes_exactly_the_vocabulary() -> None:
    declared = _vocabulary()
    written = _route()
    assert set(written) == set(VOICE_ASK_EVENT_TYPES), sorted(written)
    for kind, fields in sorted(written.items()):
        assert fields == declared[kind], (
            f"`{kind}`: live_voice.py writes {sorted(fields)}, the vocabulary declares "
            f"{sorted(declared[kind])}"
        )


def test_done_carries_what_ask_out_carries() -> None:
    assert _vocabulary()["done"] - {"type"} == _ask_out_fields()


def _reader() -> dict[str, set[str]]:
    code = strip_comments(READER.read_text(encoding="utf-8"), lines="all")
    start = code.find("switch (event.type)")
    assert start != -1, f"{READER.name}: the `switch (event.type)` reader is gone"
    end = code.find("export function parseAskFrames", start)
    return {
        name: set(re.findall(r"\bevent\.(\w+)", body))
        for name, body in _segments(code[start:end], "case '", READER).items()
    }


def test_the_shared_reader_handles_the_seven_and_reads_nothing_undeclared() -> None:
    declared = _vocabulary()
    read = _reader()
    assert set(read) == set(VOICE_ASK_EVENT_TYPES), sorted(read)
    for kind, fields in read.items():
        unknown = fields - declared[kind] - {"type"}
        assert not unknown, f"ask-progress.ts reads {sorted(unknown)} off `{kind}`"
    # The answer frame and `done` are read WHOLE: a field the reader drops is a
    # field the card never shows.
    assert read["done"] == declared["done"] - {"type"}


def _agent_tools() -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(AGENT_TOOLS.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.AsyncFunctionDef):
            continue
        for deco in node.decorator_list:
            target = deco.func if isinstance(deco, ast.Call) else deco
            if (
                isinstance(target, ast.Attribute)
                and target.attr == "tool"
                and isinstance(target.value, ast.Name)
                and target.value.id in {"knowledge_tools", "tenant_tools"}
            ):
                names.add(node.name)
    assert names, f"{AGENT_TOOLS.name}: no tool found — this reader must follow the module"
    return names


def test_every_tool_of_the_agent_has_a_step_label() -> None:
    code = READER.read_text(encoding="utf-8")
    table = code[code.index("export const STEP_KEYS") : code.index("} as const;")]
    keyed = set(re.findall(r"^\s+(\w+):", table, flags=re.MULTILINE))
    missing = _agent_tools() - keyed
    assert not missing, (
        f"the agent can call {sorted(missing)} and Rodando's card has no label for it: "
        "add it to STEP_KEYS and to the two catalogues (web and phone)"
    )
