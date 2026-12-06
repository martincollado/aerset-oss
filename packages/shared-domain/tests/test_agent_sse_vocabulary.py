# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE ASSISTANT'S STREAM SAYS THE SAME WORDS AT ALL FOUR ENDS.

`aerset_domain/agent_events.py` declares the vocabulary once: six PUBLIC events
—`session`, `call`, `sources`, `delta`, `done`, `error`— and one INTERNAL one,
`turn`, that the agent hands the API and the API never forwards. Its header says
the clients are read as TEXT so a renamed field goes red here before it goes
silent in a browser. This is that reading.

Four ends, and none of them may drift from the others:

1. `apps/api/src/aerset_api/routes/agent.py` — what really goes on the wire.
2. `apps/api/src/aerset_api/agent/chat.py` — the engine, whose `sources` and
   `delta` the route relays untouched. Without it «the route emits exactly six»
   could not be asserted: two of the six are not written in the route at all.
3. `apps/web/src/components/agent/AgentPanel.tsx`.
4. `apps/mobile/src/assistant/stream.ts`.

**`apps/agent` IS crossed since wave 92, as a FIFTH end**, and the two engines are
read together: `apps/api/.../agent/chat.py` is what an empty `AGENT_URL` runs (a
laptop, `pytest`, the bench) and `apps/agent/.../engine.py` is what the cable
serves in stg and pro. What the route can emit is the union of what the two
yield, minus what it intercepts. The second reader follows `SomethingEvent(type=
"…", …)` calls rather than dict literals, because that engine constructs the
`TypedDict`s of the vocabulary by name — and it RAISES on a constructor whose
`type` is not a literal, exactly as the first one does on a dict.

## THE CLIENT AND THE ROUTE WIN, and the two lists are why

The vocabulary is a declaration; the route and the two clients are what is in
production. So a disagreement is read in one direction only — the declaration is
what gets corrected — and it is split in two lists because the two halves hurt in
opposite ways, the discipline `test_wire_field_names.py` already pays for:

* **Read and not declared** is the shape of the incident: a client reaches for a
  field the vocabulary does not know about, so a rename in `agent_events.py`
  leaves the browser reading `undefined`. It is a hard failure and it names the
  field and the file.
* **Declared and not read** costs bytes, never a screen. Every one of them is
  written down below WITH WHO DOES read it, and the list is a RATCHET: an entry
  that stops being a discrepancy turns the file red asking to be deleted, so it
  empties itself instead of sitting there forever.

## What the reader knows how to follow, and what makes it RAISE

It follows: the `ev.type === '…'` chain of the panel and the `switch (event.type)`
of the phone (each segment's `ev.`/`event.` accesses belong to that event), the
hand-written type literal each file carries next to its reader, and on the Python
side the `sse({...})` literals and the `yield {...}` of the engine, by `ast`.

Anything else **raises**, naming the file: a reader that skips in silence what it
does not understand is the vacuity of #196 moved into the tooling. That is also
why the comments are stripped first, with the repository's single stripper
(`test_comment_stripping.py`) and never a naive regex — the one that once ate
7.006 characters of real markup out of `Studio.astro`.

## The blind spots, written because they are real

* It compares NAMES, never types. A `str` and a `number` are the same thing on
  the wire, which is the rule `test_wire_field_names.py` states.
* It cannot tell whether an event is emitted at the right MOMENT, only whether it
  can be emitted at all. `sources` before the text that cites it is asserted by
  the route's own tests.
* The phone's citation shape is `components['schemas']['TranscriptCitation']`,
  GENERATED from the API's OpenAPI. There is nothing hand-written to compare, and
  that is the point — it is checked here that it is still the generated one, not
  a copy that has drifted.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from test_comment_stripping import strip_comments

from aerset_domain.agent_events import PUBLIC_EVENT_TYPES

ROOT = Path(__file__).resolve().parents[3]
VOCABULARY = ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "agent_events.py"
ROUTE = ROOT / "apps" / "api" / "src" / "aerset_api" / "routes" / "agent.py"
ENGINE = ROOT / "apps" / "api" / "src" / "aerset_api" / "agent" / "chat.py"
#: The service the cable relays (wave 90), which is the emitter production runs.
AGENT_ENGINE = ROOT / "apps" / "agent" / "src" / "aerset_agent" / "engine.py"
PANEL = ROOT / "apps" / "web" / "src" / "components" / "agent" / "AgentPanel.tsx"
PHONE = ROOT / "apps" / "mobile" / "src" / "assistant" / "stream.ts"
#: THE SECOND HALF OF THE PANEL'S READER, since wave 93.
#:
#: `AgentPanel.tsx` hands a whole `call` frame to `applyCall`, so the fields of
#: that event are read THERE and not beside `ev.type === 'call'`. The sweep
#: follows the reader instead of being loosened: a guard that stops looking where
#: the reading moved is the vacuity of #196, and it would have gone quiet on the
#: very event this wave added fields to.
PANEL_ACTIVITY = ROOT / "packages" / "agent-ui" / "activity-core.ts"

#: The internal event. It exists so the API can price and persist a turn before
#: telling anybody it happened, so finding it in a client would mean the split
#: leaked.
INTERNAL = "turn"

#: Declared in `agent_events.py`, not read by that client — with WHO does read
#: it. A ratchet: an entry that stops being true turns this file red.
UNREAD: dict[tuple[str, str, str], str] = {
    ("web", "call", "shared"): (
        "the panel paints the tool's NAME while it runs and never says whether it "
        "read community data; the phone does read it, and the route emits it"
    ),
    ("web", "done", "session_id"): (
        "the panel already pinned the thread on the `session` event, which arrives "
        "first precisely so it can; the phone re-reads it here"
    ),
    ("web", "done", "backend"): (
        "nobody reads it in either client: it is for the API's own row and for "
        "whoever reads a stream by hand. See the phone's entry"
    ),
    ("web", "done", "calls"): (
        "the panel accumulates the `call` events itself as the turn runs, so by "
        "the `done` it already has the list; the phone takes it from here instead"
    ),
    ("phone", "call", "id"): (
        "the phone does not paint live activity yet: it prints the tool NAME and "
        "moves on, so it has no list to key on. The web reads it through "
        "`applyCall`. Wave 93 left the phone deliberately untouched — its chrome "
        "is React Native and shares no markup with either web"
    ),
    ("phone", "call", "state"): "same as `id`: no live list on the phone yet",
    ("phone", "call", "ms"): "same as `id`: no live list on the phone yet",
    ("phone", "done", "backend"): (
        "same as the web's: no screen shows which engine answered. It is declared "
        "because the route emits it, and the route emits it because `ChatResponse` "
        "has carried it since before the stream existed"
    ),
    ("web", "sources", "doc_type"): (
        "the panel's own `Cite` stops at five fields: it prints title, source, "
        "vintage and link, and `doc_type` is what the CITATION list on the phone "
        "and the transcript use. Declared because the route sends it"
    ),
}


def _code(path: Path) -> str:
    return strip_comments(path.read_text(encoding="utf-8"), lines="all")


# --- the vocabulary ----------------------------------------------------------


def _vocabulary() -> tuple[dict[str, set[str]], set[str]]:
    """`{event type: field names}` for the seven events, plus `Source`'s fields.

    Read off the `TypedDict`s by `ast` and never by importing and poking at
    `__annotations__`: the file is the declaration, and a reader that runs it
    would follow a `from __future__` or a conditional the same way Python does
    instead of the way a person does.
    """
    tree = ast.parse(VOCABULARY.read_text(encoding="utf-8"))
    by_event: dict[str, set[str]] = {}
    source_fields: set[str] = set()
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        fields = {
            stmt.target.id
            for stmt in node.body
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
        }
        if node.name == "Source":
            source_fields = fields
            continue
        kind = _literal_of(node)
        if kind is not None:
            by_event[kind] = fields
    missing = set(PUBLIC_EVENT_TYPES) | {INTERNAL} - set(by_event)
    if missing - set(by_event):
        raise AssertionError(f"{VOCABULARY.name}: no TypedDict declares {sorted(missing)}")
    if not source_fields:
        raise AssertionError(f"{VOCABULARY.name}: `Source` no longer declares any field")
    return by_event, source_fields


def _literal_of(node: ast.ClassDef) -> str | None:
    """The constant a class pins its `type` field to, e.g. `Literal["done"]`."""
    for stmt in node.body:
        if not (isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)):
            continue
        if stmt.target.id != "type":
            continue
        annotation = stmt.annotation
        if isinstance(annotation, ast.Subscript) and isinstance(annotation.slice, ast.Constant):
            return annotation.slice.value
        raise AssertionError(
            f'{VOCABULARY.name}: `{node.name}.type` is not a `Literal["…"]` any more, '
            "so this reader cannot say which event it declares"
        )
    return None


# --- the Python ends ---------------------------------------------------------


def _type_of(node: ast.AST, where: str) -> str | None:
    """The `"type"` a dict literal pins itself to, or `None` if it has none."""
    if not isinstance(node, ast.Dict):
        return None
    for key, value in zip(node.keys, node.values, strict=True):
        if isinstance(key, ast.Constant) and key.value == "type":
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                return value.value
            raise AssertionError(
                f"{where}: an event's `type` is computed, not a literal — this "
                "reader cannot say which event it is"
            )
    return None


def _keys(node: ast.Dict, where: str) -> set[str]:
    names: set[str] = set()
    for key in node.keys:
        if key is None:
            raise AssertionError(f"{where}: an event dict is built with `**`, which cannot be read")
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
            raise AssertionError(f"{where}: an event dict has a key that is not a literal string")
        names.add(key.value)
    return names


def _route() -> tuple[dict[str, set[str]], set[str]]:
    """What the route WRITES itself, and which types it intercepts on the way.

    The intercepted set is what makes the relay readable: everything the engine
    yields whose type the route does not name goes out untouched.
    """
    tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
    written: dict[str, set[str]] = {}
    intercepted: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sse":
            if len(node.args) != 1:
                raise AssertionError(
                    f"{ROUTE.name}: `sse()` called with {len(node.args)} arguments"
                )
            kind = _type_of(node.args[0], ROUTE.name)
            if kind is None:
                continue  # `sse(event)`: the relay, resolved through the engine
            written.setdefault(kind, set()).update(_keys(node.args[0], ROUTE.name))
        if isinstance(node, ast.Compare) and isinstance(node.left, ast.Subscript):
            index = node.left.slice
            if isinstance(index, ast.Constant) and index.value == "type":
                for other in node.comparators:
                    if not (isinstance(other, ast.Constant) and isinstance(other.value, str)):
                        raise AssertionError(
                            f"{ROUTE.name}: an event's type is compared against something "
                            "that is not a literal string"
                        )
                    intercepted.add(other.value)
    if not written or not intercepted:
        raise AssertionError(
            f"{ROUTE.name}: the stream no longer looks like `sse({{...}})` plus a relay — "
            "this reader has to be rewritten before it can be believed again"
        )
    return written, intercepted


def _engine() -> dict[str, set[str]]:
    """What the TWO engines YIELD, which is what the route relays or intercepts.

    Union, field for field: an event either engine can emit is an event the route
    can relay, and a field either writes is a field the vocabulary has to declare.
    """
    yielded = _in_process_engine()
    for kind, fields in _agent_engine().items():
        yielded.setdefault(kind, set()).update(fields)
    return yielded


def _in_process_engine() -> dict[str, set[str]]:
    """`apps/api/.../agent/chat.py`: dict literals, `yield {'type': …}`."""
    tree = ast.parse(ENGINE.read_text(encoding="utf-8"))
    yielded: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Yield) or not isinstance(node.value, ast.Dict):
            continue
        kind = _type_of(node.value, ENGINE.name)
        if kind is not None:
            yielded.setdefault(kind, set()).update(_keys(node.value, ENGINE.name))
    if not yielded:
        raise AssertionError(
            f"{ENGINE.name}: no `yield {{'type': …}}` found. The in-process engine moved "
            "and this reader has to follow it"
        )
    return yielded


def _agent_engine() -> dict[str, set[str]]:
    """`apps/agent/.../engine.py`: `XxxEvent(type="…", field=…)` constructor calls.

    Every keyword of the call is a field the event carries. A call with a `**` or
    a `type` that is not a literal RAISES: the reader does not guess. Two shapes
    are followed and a third is refused on purpose — `AskEvent(**deps.asks[-1])`
    is read through the vocabulary itself, because the dict it splats is built by
    `tools.py` from `AskEvent(type="ask", …)`, which this walk reaches by name
    in that file.
    """
    yielded: dict[str, set[str]] = {}
    for path in (AGENT_ENGINE, AGENT_ENGINE.parent / "tools.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if not node.func.id.endswith("Event"):
                continue
            keywords = {k.arg: k.value for k in node.keywords}
            if None in keywords:
                if len(node.keywords) == 1 and node.func.id == "AskEvent":
                    continue  # the splat of the recorded ask, read from tools.py
                raise AssertionError(
                    f"{path.name}: `{node.func.id}(**…)` cannot be read field by field"
                )
            kind_node = keywords.get("type")
            if kind_node is None:
                continue  # not an event of the vocabulary (e.g. a Pydantic AI event)
            if not (isinstance(kind_node, ast.Constant) and isinstance(kind_node.value, str)):
                raise AssertionError(
                    f"{path.name}: `{node.func.id}.type` is computed, not a literal"
                )
            yielded.setdefault(kind_node.value, set()).update(k for k in keywords if k)
    if not yielded:
        raise AssertionError(
            f"{AGENT_ENGINE.name}: no `…Event(type='…')` constructor found. The agent's "
            "engine changed shape and this reader has to follow it"
        )
    return yielded


# --- the two clients ---------------------------------------------------------


def _segments(code: str, opener: str, path: Path) -> dict[str, str]:
    """The file cut into one piece per event, keyed by the event it handles.

    `opener` is the text that introduces each branch — `ev.type === '` in the
    panel, `case '` inside the phone's `switch`. Each piece runs to the next
    opener, so what it reads belongs to that event and to no other.
    """
    pieces = code.split(opener)
    if len(pieces) < 2:
        raise AssertionError(f"{path.name}: «{opener}» is nowhere in the file any more")
    found: dict[str, str] = {}
    for piece in pieces[1:]:
        end = piece.find("'")
        if end == -1:
            raise AssertionError(f"{path.name}: an event branch has no closing quote")
        name = piece[:end]
        if not name.isidentifier():
            raise AssertionError(f"{path.name}: «{name}» is not an event name this reader can use")
        found[name] = found.get(name, "") + piece[end + 1 :]
    return found


def _declared_literal(code: str, opener: str, closer: str, path: Path) -> set[str]:
    """The field names of a hand-written TypeScript object/union next to a reader.

    A type copied by hand cannot CHECK the wire —it can only agree with whoever
    wrote it last, which is the `/modelos` incident— so it is read here for one
    purpose: to be compared against what the same file actually reads. The two
    disagreeing is that copy having gone stale.
    """
    start = code.find(opener)
    if start == -1:
        raise AssertionError(f"{path.name}: «{opener}» is nowhere in the file any more")
    end = code.find(closer, start)
    if end == -1:
        raise AssertionError(f"{path.name}: «{opener}» is never closed by «{closer}»")
    return set(re.findall(r"(?:^|[{;\n])\s*(\w+)\??\s*:", code[start : end + len(closer)]))


def _web() -> tuple[dict[str, set[str]], set[str], set[str]]:
    """What the panel READS per event, the type literal beside its reader, and
    the fields of its own citation shape."""
    code = _code(PANEL)
    per_event = {
        name: set(re.findall(r"\bev\.(\w+)", body))
        for name, body in _segments(code, "ev.type === '", PANEL).items()
    }
    # The `call` frame travels whole into `applyCall`, so its fields are read in
    # the shared module. Read as `call.<field>`, which is that function's own
    # parameter name — if it is renamed this raises rather than quietly counting
    # nothing, because the assertion below would then report every field as
    # unread and name them.
    activity = set(re.findall(r"\bcall\.(\w+)", _code(PANEL_ACTIVITY)))
    assert activity, f"{PANEL_ACTIVITY.name}: `applyCall` no longer reads a `call.<field>`"
    per_event.setdefault("call", set()).update(activity)
    declared = _declared_literal(code, "let ev: {", "};", PANEL)
    cite = _declared_literal(code, "type Cite = {", "};", PANEL)
    return per_event, declared, cite


def _phone() -> tuple[dict[str, set[str]], set[str]]:
    """What the phone READS per event, and the union it declares beside it."""
    code = _code(PHONE)
    switch = code.find("switch (event.type)")
    if switch == -1:
        raise AssertionError(f"{PHONE.name}: the `switch (event.type)` reader is gone")
    per_event = {
        name: set(re.findall(r"\bevent\.(\w+)", body))
        for name, body in _segments(code[switch:], "case '", PHONE).items()
    }
    declared = _declared_literal(code, "export type ChatEvent =", "message: string };", PHONE)
    return per_event, declared


# --- the crosses -------------------------------------------------------------


def test_the_route_can_emit_exactly_the_six_and_not_one_more() -> None:
    """Everything that leaves the route, counted from both halves of it.

    The route writes four events by hand and RELAYS the engine's, so neither half
    answers this on its own: `sources` and `delta` do not appear in
    `routes/agent.py` at all, and `turn` does appear in the engine.
    """
    written, intercepted = _route()
    relayed = set(_engine()) - intercepted
    emitted = set(written) | relayed
    assert emitted == set(PUBLIC_EVENT_TYPES), (
        f"the route can emit {sorted(emitted)}, the vocabulary declares "
        f"{sorted(PUBLIC_EVENT_TYPES)}: written={sorted(written)}, relayed={sorted(relayed)}"
    )


def test_the_internal_turn_never_reaches_the_wire() -> None:
    """`turn` carries the whole turn — answer, usage, model, tool results.

    It is what keeps the authority over persistence and price in the API, so it
    being relayable would not be a cosmetic slip: it would put a tenant's tool
    results and token counts in a browser.
    """
    written, intercepted = _route()
    assert INTERNAL not in written, "the route writes a `turn` event of its own"
    assert INTERNAL in _engine(), "the engine no longer yields a `turn`: the split moved"
    assert INTERNAL in intercepted, (
        "the route no longer intercepts `turn` by name, so it would be relayed "
        "straight to the client with everything inside it"
    )


def test_the_route_and_the_vocabulary_write_the_same_fields() -> None:
    """Field for field, on the four events the route composes itself.

    This is the cross the vocabulary exists for: it is a declaration, and a
    declaration nothing compares against is a comment.
    """
    declared, _ = _vocabulary()
    written, _ = _route()
    for kind, fields in sorted(written.items()):
        assert fields == declared[kind], (
            f"`{kind}`: routes/agent.py writes {sorted(fields)} and agent_events.py "
            f"declares {sorted(declared[kind])}"
        )


def test_the_engine_and_the_vocabulary_write_the_same_fields() -> None:
    """Same cross for the two events the route relays without touching."""
    declared, _ = _vocabulary()
    _, intercepted = _route()
    for kind, fields in sorted(_engine().items()):
        if kind in intercepted:
            continue  # rewritten by the route; checked against the route instead
        assert fields == declared[kind], (
            f"`{kind}`: the engines yield {sorted(fields)} and agent_events.py "
            f"declares {sorted(declared[kind])}"
        )


@pytest.mark.parametrize("client", ["web", "phone"])
def test_a_client_reads_no_field_the_vocabulary_does_not_declare(client: str) -> None:
    """The dangerous direction, and the one the header promises.

    A field renamed in `agent_events.py` (or in the route, which this file
    already ties to it) leaves the client reaching for a name nobody sends. In a
    browser that is `undefined` and no error at all; here it is a red test that
    names the field and the file.
    """
    declared, source_fields = _vocabulary()
    per_event = _web()[0] if client == "web" else _phone()[0]
    path = PANEL if client == "web" else PHONE
    for kind, read in sorted(per_event.items()):
        assert kind in declared, f"{path.name} handles a `{kind}` event nobody declares"
        # `type` is the discriminator and every branch reads it.
        unknown = read - declared[kind] - {"type"}
        assert not unknown, (
            f"{path.name} reads {sorted(unknown)} off a `{kind}` event and "
            f"agent_events.py declares only {sorted(declared[kind])}"
        )
    assert set(per_event) == set(PUBLIC_EVENT_TYPES), (
        f"{path.name} handles {sorted(per_event)}, the vocabulary declares "
        f"{sorted(PUBLIC_EVENT_TYPES)}"
    )
    assert source_fields  # read above; a `Source` with no fields already raised


@pytest.mark.parametrize("client", ["web", "phone"])
def test_the_internal_turn_is_in_neither_client(client: str) -> None:
    """Textual, over the whole file with its comments gone.

    Not «the reader does not handle it» but «the word is not in there»: a client
    that so much as mentions it is a client somebody is preparing to feed it to.
    """
    path = PANEL if client == "web" else PHONE
    hits = re.findall(rf"\b{INTERNAL}\b", _code(path))
    assert not hits, (
        f"{path.name} names `{INTERNAL}`, which is the INTERNAL event the API "
        "never forwards (it carries usage, model and raw tool results)"
    )


def test_what_is_declared_and_not_read_is_a_ratchet() -> None:
    """The benign list, exact in both directions.

    An entry that stops being a discrepancy has to be DELETED, not left behind:
    a list of stale exceptions is a list somebody eventually stops reading. The
    other direction is the hard failure above.
    """
    declared, _ = _vocabulary()
    actual: set[tuple[str, str, str]] = set()
    for client, per_event in (("web", _web()[0]), ("phone", _phone()[0])):
        for kind, read in per_event.items():
            for field in declared[kind] - read - {"type"}:
                actual.add((client, kind, field))
    # The panel's own citation shape, which is the nested half of `sources`.
    for field in _vocabulary()[1] - _web()[2]:
        actual.add(("web", "sources", field))

    stale = sorted(set(UNREAD) - actual)
    assert not stale, f"these are no longer discrepancies and have to be deleted: {stale}"
    new = sorted(actual - set(UNREAD))
    assert not new, (
        f"declared and read by nobody in that client: {new}. Add each one to "
        "UNREAD saying WHO does read it, or take it out of agent_events.py"
    )


# --- the copies each client keeps next to its reader --------------------------


def test_the_panels_hand_written_type_agrees_with_what_the_panel_reads() -> None:
    """A type copied by hand cannot check the wire; it can only go stale.

    That is the `/modelos` incident (`astro check` was green because the
    hand-written interface agreed with the page and both were wrong). So it is
    not trusted here — it is compared against what the very same file reads, and
    the two disagreeing is the copy having drifted.
    """
    per_event, declared, _ = _web()
    read = {field for fields in per_event.values() for field in fields}
    assert read <= declared, (
        f"AgentPanel.tsx reads {sorted(read - declared)} off `ev` and its own type "
        "literal does not declare them"
    )
    assert declared - read <= {"type"}, (
        f"AgentPanel.tsx declares {sorted(declared - read - {'type'})} in the type "
        "beside its reader and reads none of them: the copy has gone stale"
    )


def test_the_phones_union_agrees_with_what_the_phone_reads() -> None:
    """Same for `ChatEvent`, which the screens are typed against."""
    per_event, declared = _phone()
    read = {field for fields in per_event.values() for field in fields}
    assert read <= declared, (
        f"stream.ts reads {sorted(read - declared)} and its `ChatEvent` union does "
        "not declare them, so the screens are typed against something else"
    )
    assert declared - read <= {"type"}, (
        f"`ChatEvent` declares {sorted(declared - read - {'type'})} that `readEvent` "
        "never fills: a field of that union is always undefined"
    )


def test_the_phone_takes_its_citation_from_the_GENERATED_schema() -> None:
    """The one shape that is not hand-written, and it must stay that way.

    `components['schemas']['TranscriptCitation']` comes out of the API's own
    OpenAPI, so it cannot drift from the server. Copying it out by hand would put
    a sixth hand-written wire type in the tree, which is the thing this file is
    about.
    """
    code = _code(PHONE)
    assert "components['schemas']['TranscriptCitation']" in code, (
        "stream.ts no longer types its citation off the generated schema"
    )


# --- the reader refuses what it cannot follow ---------------------------------


def test_the_reader_RAISES_on_a_computed_event_type() -> None:
    """Rather than skipping it, which is the vacuity of #196 in a tool."""
    tree = ast.parse("sse({'type': kind, 'session_id': x})")
    call = tree.body[0].value
    with pytest.raises(AssertionError, match="computed"):
        _type_of(call.args[0], "synthetic")


def test_the_reader_RAISES_on_a_splatted_event() -> None:
    tree = ast.parse("sse({'type': 'done', **extra})")
    call = tree.body[0].value
    with pytest.raises(AssertionError, match=r"\*\*"):
        _keys(call.args[0], "synthetic")


def test_the_reader_RAISES_when_a_branch_shape_disappears() -> None:
    with pytest.raises(AssertionError, match="nowhere in the file"):
        _segments("nothing that looks like a reader", "ev.type === '", PANEL)
    with pytest.raises(AssertionError, match="nowhere in the file"):
        _declared_literal("no such type here", "let ev: {", "};", PANEL)
