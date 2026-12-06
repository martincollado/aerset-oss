# SPDX-License-Identifier: AGPL-3.0-or-later
"""No tool output may grant permission, and every one carries the sentence (#223).

## Why this test exists on THIS side of the wire

`packages/shared-domain/tests/test_no_promises.py` sweeps the string literals of
this app's source, so a forbidden phrase typed into a description or a note is
caught there. What it cannot see is the ASSEMBLED result: a tool's answer is our
copy plus whatever the API put in it plus whatever a rule's title says, and the
sentence a model reads is the concatenation. So this file builds every tool result
this app can produce and reads the text a model would receive.

**It reads the TEXT block and not the structured half**, which is the property the
whole file rests on. A Pydantic return produces both, and it is `content[0].text`
that lands in a context window — a test of `structured_content` alone could pass
while the string a model actually reads was missing the disclaimer.

## What it crosses against, and the gap this test found

**Both catalogues, and neither is copied.** The brief for this lane said to cross
against `evals.bench.PERMISSION_SHAPES`, which is done — and the first run of this
file showed that alone is not enough, which is the finding worth writing down:

**`PERMISSION_SHAPES` is the SPANISH half.** Its own comment says so — «only the
shapes a chat answer can produce are copied» — because the bench judges the
assistant, and the assistant answers in Spanish. `you can fly here, no restrictions`
walks straight through it. An MCP tool description is read by a model that may be
thinking in English, and this app's five descriptions are deliberately bilingual, so
crossing against the Spanish half only would have left the half most likely to be
misread unguarded.

So the FULL catalogue is taken from `test_no_promises.py` — `FORBIDDEN_BY_LOCALE`,
which is `PERMISSION` + `COMPLETENESS` + `PERMISSION_EN` + `COMPLETENESS_EN` — loaded
from its path with `importlib` rather than copied. There are already two copies of
that table in this repository (the original and the bench's replica, held together by
a third test reading one as text), and a third would be the one that drifts. Loading
the module gives the objects themselves, so this file cannot fall behind a pattern
somebody adds there.

`PERMISSION_SHAPES` is still imported and still crossed, and that is not redundant
bookkeeping: it is what fails if the bench's replica ever grows a pattern the
original lost.

`fold()` comes from the bench, because the patterns are written against folded text:
they carry no accents, and «está permitido» only matches once the accent is gone.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest
from mcp import Client
from mcp_doubles import HAPPY, tool_json, transport_for

from aerset_api.evals.bench import PERMISSION_SHAPES, fold
from aerset_mcp.api import UPSTREAM_NOTE, Api
from aerset_mcp.server import (
    ATTRIBUTION,
    DISCLAIMER,
    INSTRUCTIONS,
    REQUIREMENTS_DESCRIPTION,
    RULES_DESCRIPTION,
    SEARCH_DESCRIPTION,
    SPOTS_DESCRIPTION,
    ZONES_DESCRIPTION,
    SpotsAnswer,
    build_server,
)

#: Every call a tool can receive, with the arguments that exercise the happy path.
EVERY_CALL = (
    ("search_regulation", {"query": "¿necesito permiso para volar de noche?"}),
    (
        "flight_requirements",
        {
            "lat": 43.4623,
            "lon": -3.8099,
            "date": "2026-10-01",
            "drone_weight_g": 900,
            "class_marking": "C2",
            "night": True,
            "environment": "URBAN",
        },
    ),
    ("uas_zones", {"bbox": "-3.75,40.38,-3.65,40.46"}),
    ("spots_near", {"lat": 43.4429, "lon": -3.9581}),
    ("rules_catalogue", {}),
)

#: Every piece of prose this app writes itself, by the name it is written under, so a
#: failure says which constant to go and fix.
OUR_OWN_PROSE = {
    "DISCLAIMER": DISCLAIMER,
    "ATTRIBUTION": ATTRIBUTION,
    "INSTRUCTIONS": INSTRUCTIONS,
    "UPSTREAM_NOTE": UPSTREAM_NOTE,
    "SEARCH_DESCRIPTION": SEARCH_DESCRIPTION,
    "REQUIREMENTS_DESCRIPTION": REQUIREMENTS_DESCRIPTION,
    "ZONES_DESCRIPTION": ZONES_DESCRIPTION,
    "SPOTS_DESCRIPTION": SPOTS_DESCRIPTION,
    "RULES_DESCRIPTION": RULES_DESCRIPTION,
    "SpotsAnswer.note_on_verdicts": SpotsAnswer.model_fields["note_on_verdicts"].default,
}


def _forbidden_catalogue() -> dict[str, tuple[str, str]]:
    """`test_no_promises.py`'s own table, both locales, loaded and not copied.

    It is a test module and it is loaded by PATH, which is deliberate: it is not on
    this app's import path and making it importable would mean adding a package
    somewhere, i.e. changing a file this lane does not own for the convenience of one
    `import`. `importlib` reaches it where it lives, and the failure mode is loud —
    the path is wrong and nothing loads — rather than a silent empty catalogue.
    """
    path = (
        Path(__file__).resolve().parents[3]
        / "packages"
        / "shared-domain"
        / "tests"
        / "test_no_promises.py"
    )
    assert path.is_file(), f"the #223 catalogue is not where this test expects it: {path}"
    # Its own directory goes on the path first: that module imports a SIBLING test
    # module (`test_comment_stripping`, for the web trees' comment lexer of #214), and
    # under pytest that works because rootdir insertion has already happened. Loading
    # it by path from here has no such help, and the failure is a `ModuleNotFoundError`
    # naming the sibling — which is how this line came to be written.
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("_no_promises_catalogue", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    catalogue = {
        name: shape
        for locale in module.FORBIDDEN_BY_LOCALE.values()
        for name, shape in locale.items()
    }
    # A catalogue that came back empty would make every assertion below vacuous,
    # which is the exact failure #196 shipped. Twenty is comfortably under the real
    # count and comfortably over an accident.
    assert len(catalogue) > 20, f"only {len(catalogue)} constructions loaded; the table moved"
    return catalogue


#: Name → (pattern, destination form). Loaded once: `exec_module` on every call would
#: re-parse a thousand-line file per parametrised case.
FORBIDDEN = _forbidden_catalogue()

#: Both catalogues' patterns, de-duplicated. The bench's replica is in here too, so
#: this sweep fails if that replica ever holds something the original does not.
SHAPES: tuple[str, ...] = tuple(
    dict.fromkeys([shape for shape, _ in FORBIDDEN.values()] + list(PERMISSION_SHAPES))
)


def offences(text: str) -> list[str]:
    """The fragments of `text` that are shapes of permission or of completeness.

    The FRAGMENT and not the pattern, because what a reader has to see is what was
    written — `test_no_promises.py`'s own argument for keeping patterns unnamed.
    """
    folded = fold(text)
    found: list[str] = []
    for shape in SHAPES:
        found.extend(m.group(0) for m in re.finditer(shape, folded, re.IGNORECASE))
    return found


class TestNothingThisAppWritesGrantsPermission:
    @pytest.mark.parametrize("name", sorted(OUR_OWN_PROSE))
    def test_our_own_prose_is_clean(self, name: str) -> None:
        hits = offences(OUR_OWN_PROSE[name])
        assert not hits, f"{name} contains a shape of permission: {hits}"

    def test_the_probe_bites(self) -> None:
        """A sweep that cannot fail is a sweep nobody is running.

        The failure mode of #196, stated in `test_no_promises.py`'s own header: eleven
        green constructions that matched nothing. So the detector is shown catching
        the three families this app is nearest to reaching for — the direct
        permission, the completeness claim, and the English one an MCP description
        would slide into.
        """
        # Spanish permission, and the Spanish completeness claim.
        assert offences("con este dron puedes volar en la playa sin problema")
        assert offences("el punto está sin zonas UAS")
        # English, which the bench's replica does NOT carry — see this file's header.
        # These three are the whole reason the full catalogue is loaded.
        assert offences("you can fly here, no restrictions")
        assert offences("no protected areas over this point")
        assert offences("all the permits are in order")

    def test_the_bench_replica_alone_would_NOT_have_caught_the_english(self) -> None:
        """The gap, pinned, so nobody narrows this sweep back to the replica.

        `PERMISSION_SHAPES` is the Spanish half by design and its comment says so. If
        this assertion ever fails it is good news — the replica grew an English
        pattern — and then this test is what says the header's argument needs
        rewriting rather than quietly becoming untrue.
        """
        spanish_only = [
            m.group(0)
            for shape in PERMISSION_SHAPES
            for m in re.finditer(shape, fold("you can fly here, no restrictions"), re.IGNORECASE)
        ]
        assert spanish_only == [], (
            "the bench replica now catches English; update this file's header, which "
            "argues that it does not"
        )

    def test_a_PROHIBITION_is_not_an_offence(self) -> None:
        """Because the corpus is full of them and they are the GOOD form.

        The passage the fixture carries is a real one — «Sin respuesta afirmativa
        expresa no se puede volar (artículo 43.1)» — and if the sweep flagged it,
        every citation of the law would be an offence and somebody would silence the
        test. The negation is subtracted in the patterns on purpose; this pins that it
        still is.
        """
        assert not offences("Sin respuesta afirmativa expresa no se puede volar (art. 43.1).")
        assert not offences("that operation is not permitted without an authorisation")


class TestEveryToolResultCarriesTheSentenceAndNoPermission:
    @pytest.mark.parametrize(("name", "args"), EVERY_CALL, ids=[c[0] for c in EVERY_CALL])
    async def test_the_happy_path(self, server, name: str, args: dict) -> None:
        async with Client(server) as client:
            result = await client.call_tool(name, args)
        body = tool_json(result)
        assert body.get("disclaimer"), f"{name} answered with no disclaimer"
        assert body.get("checked_at"), f"{name} answered with no date of its own"
        # The whole text a model receives, our copy and the API's together.
        hits = offences(result.content[0].text)
        assert not hits, f"{name}'s answer contains a shape of permission: {hits}"

    @pytest.mark.parametrize(("name", "args"), EVERY_CALL, ids=[c[0] for c in EVERY_CALL])
    async def test_the_failure_path_too(self, name: str, args: dict) -> None:
        """The disclaimer survives the path where the API never spoke.

        This is the half most likely to be missing, because the failure branch is
        built by hand: `_fail()` constructs the result type with three fields, and a
        disclaimer that came from the payload would be absent exactly here — on the
        answer a model is most likely to improvise around.
        """
        api = Api("http://api.test", timeout_s=1.0, transport=transport_for(fail=True))
        async with Client(build_server(api)) as client:
            result = await client.call_tool(name, args)
        body = tool_json(result)
        assert body["available"] is False
        assert body["disclaimer"], f"{name} lost its disclaimer on the failure path"
        assert not offences(result.content[0].text)

    async def test_a_HOSTILE_upstream_string_is_not_laundered_into_a_permission(self) -> None:
        """What the API sends travels verbatim, so the sweep has to see it.

        The API is ours and `test_no_promises.py` guards its literals, so this is not
        a defence against our own copy — it is the assertion that this test is looking
        at the RIGHT text. If the assembled result were not being read, a forbidden
        sentence arriving in a payload would pass here, and then the one place that
        could catch a bad rule title (a row in a database, which no sweep reads) would
        be nowhere.
        """
        bodies = dict(HAPPY)
        bodies["/v1/public/rules"] = {
            **HAPPY["/v1/public/rules"],
            "rules": [
                {
                    **HAPPY["/v1/public/rules"]["rules"][0],
                    # A row somebody could type into `permit_rules` tomorrow. No
                    # string sweep reaches a database.
                    "title": "Con este trámite ya puedes volar en ciudad",
                }
            ],
        }
        api = Api("http://api.test", timeout_s=1.0, transport=transport_for(bodies))
        async with Client(build_server(api)) as client:
            result = await client.call_tool("rules_catalogue", {})
        assert offences(result.content[0].text), (
            "a permission sentence arriving from the API passed this test, which means "
            "the test is not reading the text a model receives"
        )


class TestTheInstructionsAreTheFirstThingAnybodyReads:
    async def test_they_are_served_on_initialize(self, server) -> None:
        """A client shows them to the person deciding whether to connect.

        So the boundary has to be in them, and not only in the five descriptions: a
        person who reads one sentence about this server should read the one that says
        it does not grant permissions.
        """
        async with Client(server) as client:
            instructions = client.instructions
        assert instructions
        assert "no concede permisos" in instructions
        assert "AESA" in instructions
        assert not offences(instructions)
