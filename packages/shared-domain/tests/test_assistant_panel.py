# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two assistant-panel properties that only exist in the tree.

Findings H2 and H3 of review #163. What actually tokenizes a citation is
exercised by `node --test` over `apps/web/src/lib/citations.ts`, which is pure
code with no imports; this file is the other half — the decisions of the `.tsx`,
which no bundler-free test can import and which produce no error at all when
they are undone:

* **One citation grammar.** H2 (`[1 (AESA, Ed.02)]` falling through to plain
  text) survived reopening a conversation from the history, and not because the
  history had a path of its own: the citations are stored correctly and what
  failed was painting them. That path is still ONE, and this file is what stops
  it becoming two.
* **A plan cap does not wear an outage's frame.** H3. `DESIGN.md` already said
  the assistant's cap message is painted like `PlanNotice` — grey, hairline, no
  fill and no `destructive`; what was missing was the code doing it. It is the
  fourth time this repository pays for «un límite de plan comunicado como un
  fallo se lee como un producto roto», and the first time in the frame rather
  than in the words.

This directory belongs to `shared-domain` and reads from `apps/*`. The hard
repository rule is about the package's CODE — what ships in the wheel — not its
tests; it is the same permission `test_plan_limits_web.py`,
`test_invitations_web.py` and `test_web_tokens.py` already take, and for the
same reason: this is the only place with the whole tree in front of it.
"""

from __future__ import annotations

import re
from pathlib import Path

from test_comment_stripping import strip_comments

ROOT = Path(__file__).resolve().parents[3]
PANEL = ROOT / "apps" / "web" / "src" / "components" / "agent" / "AgentPanel.tsx"
CITATIONS = ROOT / "apps" / "web" / "src" / "lib" / "citations.ts"


def _code(path: Path) -> str:
    """The file with its comments removed.

    Mandatory here: the header of `AgentPanel.tsx` explains the bug next to its
    fix — it names `border-destructive` and the old citation shape — and without
    stripping it the sweep would accuse the file of saying exactly the right
    thing. That is the `CamposVolar` case of #211.
    """
    return strip_comments(path.read_text(encoding="utf-8"), lines="all")


# --- H2 · the citation -------------------------------------------------------


def test_a_citation_shape_is_written_once() -> None:
    """The panel may not carry its own copy of the bracket.

    With two copies, widening the recognition in one leaves the other where it
    was — and the one left behind raises nothing: it paints plain text, which is
    exactly the symptom of H2. The shape lives in `lib/citations.ts` because
    `node --test` can run it there; the panel IMPORTS it and builds its grammar
    from it.
    """
    code = _code(PANEL)
    assert "CITATION_SOURCE" in code, "the panel no longer builds its grammar from the one shape"
    # A bracket followed by digits hand-written into a regex is the copy this
    # test hunts. Both ways of writing it are checked.
    for copy in (r"\[\d", r"\[\\d"):
        assert copy not in code, (
            f"«{copy}» is back in AgentPanel.tsx: the shape of a citation has "
            "been hand-written again instead of imported from lib/citations.ts"
        )


def test_one_tokenizer_is_why_the_history_is_fixed_too() -> None:
    """A single place reads a citation, so streaming and history cannot diverge.

    H2 was measured in both: the answer as it was written and the same
    conversation reopened. Two fixes are not needed because there are not two
    paths — and this is what keeps it that way. The other half is that reopening
    still recovers the sources: without them a number has nothing to resolve
    against.
    """
    code = _code(PANEL)
    calls = code.count("citationNumbers(")
    assert calls == 1, (
        f"there are {calls} calls to citationNumbers(): with more than one, "
        "widening the recognition in one place leaves the other painting plain text"
    )
    assert re.search(r"citations:\s*r\.citations", code), (
        "the history no longer recovers the sources from the transcript: without "
        "them a reopened citation has nothing to resolve against"
    )


def test_the_markdown_link_is_tried_BEFORE_the_citation() -> None:
    """`[1](https://…)` is a link, not citation 1 followed by a parenthesis.

    The order of the alternatives IS the grammar, and now that a citation admits
    a trailing parenthesis, swapping them would turn every numbered link into a
    citation with its URL clipped off. Checked both in how `INLINE` is assembled
    and in the order `inline()` tries the two.
    """
    code = _code(PANEL)
    grammar = code[code.index("const INLINE") : code.index("const RE_LINK")]
    # `[^)\s]+` is the one fragment that appears only in the link alternative.
    link = grammar.find(r"[^)\\s]+")
    citation = grammar.find("CITATION_SOURCE")
    assert link != -1 and citation != -1, (
        f"INLINE no longer carries both recognisable alternatives: link={link}, citation={citation}"
    )
    assert link < citation, "the citation is tried before the link: a [1](url) would stop being one"
    assert code.index("RE_LINK.exec(") < code.index("citationNumbers("), (
        "inline() tries the citation before the link"
    )


# --- H3 · the plan cap -------------------------------------------------------


def _frames(code: str) -> tuple[str, str]:
    """The two class lists of a system message: plan cap, then outage."""
    ternary = re.search(
        r"m\.tone === 'planCap'\s*\?\s*'([^']*)'\s*:\s*'([^']*)'",
        code,
    )
    assert ternary, (
        "the ternary that decides a system message's frame is gone: either "
        "`tone` was renamed, or the cap is painted like an outage again"
    )
    return ternary.group(1), ternary.group(2)


def test_a_plan_cap_does_NOT_wear_the_outage_frame() -> None:
    """Grey with a hairline, like `PlanNotice`. Never the red.

    `DESIGN.md`: the only warm colour in the system means «esto está mal o te
    impide volar», and an exhausted allowance is neither — nothing is broken,
    a door is closed. It also inherits the tightest contrast pair in the system,
    which is the one #200 had to retune.
    """
    cap, outage = _frames(_code(PANEL))
    assert "destructive" not in cap, f"the plan cap is painted with an outage's red: «{cap}»"
    assert "border-l-2" in cap and "border-border" in cap, (
        f"the plan cap has lost PlanNotice's grey hairline: «{cap}»"
    )
    # An outage still carries it, and that half has to stay true: with both
    # branches grey this sweep would pass vacuously.
    assert "destructive" in outage, (
        "an assistant outage stopped being painted in destructive, so both "
        "branches say the same thing and this test measures nothing"
    )


def test_only_the_402_is_painted_as_a_cap() -> None:
    """The STATUS decides the tone, never the text the body happens to carry.

    The other `failLast` calls are real breakdowns — the assistant does not
    answer, the stream is cut, the connection drops — and must keep inviting a
    retry. One of them marked as a cap would send somebody to `/precios` when
    all they had to do was press again.
    """
    code = _code(PANEL)
    calls = [m.start() for m in re.finditer(r"failLast\(", code)]
    assert len(calls) >= 3, "failure paths have disappeared from the panel"
    as_cap = [p for p in calls if "'planCap'" in code[p : p + 400]]
    assert len(as_cap) == 1, (
        f"{len(as_cap)} failLast() calls ask for the cap tone; only the 402 may"
    )
    assert "res.status === 402" in code, "the panel no longer tells a 402 from any other failure"


def test_the_cap_offers_the_door_that_EXISTS() -> None:
    """/precios while there is a rung above; Soporte when there is none.

    It is the decision of `QuotaExceeded.upgradable` and of `PlanNotice` at both
    ends of the same road: offering «ver planes con más consultas» to somebody
    already on the top plan turns a deliberate ceiling into a dead end. The
    top-plan message says «escríbenos» and until now had no door to say it
    through.
    """
    code = _code(PANEL)
    assert 'href="/precios"' in code, "a cap with a rung above has lost its way out"
    support = code.index('href="/studio/soporte"')
    condition = code[max(0, support - 300) : support]
    assert "!m.upgrade" in condition, (
        "the Soporte exit is not tied to there being NO plan above: either it is "
        "offered to everybody, or both doors are offered at once"
    )


def test_the_counter_is_not_written_in_the_screen() -> None:
    """The figure travels inside the 402 message, written by whoever REFUSES.

    `tenancy.py` composes «Has usado las 10 consultas al asistente de este mes»
    from the very cap that just said no. A copy in the panel is a number that
    drifts from the one that refuses, and then the screen lies about what it is
    counting — the lesson this repository has already paid for three times.
    """
    code = _code(PANEL)
    assert "consultas al asistente" not in code, (
        "the panel has written its own copy of the quota message: the figure has "
        "to come from the 402"
    )
    assert re.search(r"err\.detail", code), (
        "the panel no longer paints the 402's `detail`, which is where the counter travels"
    )


def test_the_shared_shape_captures_nothing() -> None:
    """A capturing group in there breaks the panel's `split` in silence.

    `String.split` with a regex emits EVERY captured group, so a capturing
    parenthesis inside `CITATION_SOURCE` would inject phantom runs into the node
    list. `citations.test.ts` exercises it; this is the half that reads it.
    """
    source = CITATIONS.read_text(encoding="utf-8")
    shape = re.search(r"export const CITATION_SOURCE = String\.raw`([^`]+)`", source)
    assert shape, "CITATION_SOURCE has changed shape or name"
    # Compiled rather than counted by eye: character classes carry parentheses
    # inside (`[^()\n]`) and a textual count would accuse them falsely. This
    # syntax subset is the same in JavaScript and in Python.
    assert re.compile(shape.group(1)).groups == 0, (
        f"CITATION_SOURCE has gained capturing groups: {shape.group(1)}"
    )
