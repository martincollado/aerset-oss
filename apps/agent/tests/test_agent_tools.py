# SPDX-License-Identifier: AGPL-3.0-or-later
"""The nine tools, their two families, and the identity that is never an argument.

**The file is `test_agent_tools.py` and not `test_tools.py`, and that is a
collision and not a preference.** `apps/mcp/tests/test_tools.py` already exists,
neither directory is a package, and pytest imports a test module by its BASENAME
— so two files called `test_tools` make the whole run stop at collection with
«import file mismatch», which is a failure of the suite and not of a test. A
unique basename is the repository's own hint about it.

These assert the SHAPE of the toolsets: what a tool declares, what the provider
is shown, and which side of the data boundary each one is on. What the tools DO
to a database — the SAVEPOINT and the tenant frontier — is measured against a
real Postgres in `test_tools_against_the_database.py`, because a double there
would prove that the double behaves like the double.
"""

from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from typing import Any

from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import RunUsage

from aerset_agent.tools import (
    ALL_TOOL_NAMES,
    DIALOGUE_TOOL_NAMES,
    FORBIDDEN_TOOL_ARGS,
    KNOWLEDGE_TOOL_NAMES,
    TENANT_TOOL_NAMES,
    SavepointPerTool,
    dialogue_tools,
    knowledge_tools,
    tenant_tools,
)

#: The nine the product shipped, by name, plus the tenth of wave 91
#: (`flight_requirements`, dossier `agente-localizacion-dossier.md` §10.1) and
#: the eleventh of wave 92 (`ask_user`, the question with options). Written out
#: rather than derived from the toolsets, because a test that derived its
#: expectation from the thing it checks passes on a toolset that lost three tools.
THE_NINE = {
    "list_projects",
    "list_shoots",
    "list_equipment",
    "operator_profile",
    "expiring_documents",
    "flight_hours",
    "flight_lookup",
    "search_regulation",
    "find_aerodromes",
    "drone_specs",
    "flight_requirements",
    "ask_user",
}


def _functions() -> dict[str, Any]:
    """Every tool's underlying function, by name."""
    found: dict[str, Any] = {}
    for toolset in (tenant_tools, knowledge_tools, dialogue_tools):
        for name, tool in toolset.tools.items():
            found[name] = tool.function
    return found


class TestTheNineAreAllThere:
    def test_six_of_tenant_and_three_of_knowledge(self) -> None:
        assert sorted(TENANT_TOOL_NAMES) == [
            "expiring_documents",
            "flight_hours",
            "flight_lookup",
            "list_equipment",
            "list_projects",
            "list_shoots",
            "operator_profile",
        ]
        assert sorted(KNOWLEDGE_TOOL_NAMES) == [
            "drone_specs",
            "find_aerodromes",
            "flight_requirements",
            "search_regulation",
        ]
        # The third family reads NOTHING, which is why it is neither of the two.
        assert sorted(DIALOGUE_TOOL_NAMES) == ["ask_user"]
        assert sorted(ALL_TOOL_NAMES) == sorted(THE_NINE)

    def test_the_families_are_disjoint(self) -> None:
        """A tool in both buckets would be a tenant tool the `call` event
        announces as shared, which is the one label a reader cannot check."""
        assert not TENANT_TOOL_NAMES & KNOWLEDGE_TOOL_NAMES
        assert not DIALOGUE_TOOL_NAMES & (TENANT_TOOL_NAMES | KNOWLEDGE_TOOL_NAMES)

    def test_they_are_three_toolsets_and_not_one(self) -> None:
        """Two data frontiers, two toolsets: it is what lets `shared` be derived
        per call instead of read off a list somebody has to remember to edit.
        The third touches no data and is announced as neither."""
        assert tenant_tools is not knowledge_tools
        assert tenant_tools.id == "tenant"
        assert knowledge_tools.id == "knowledge"
        assert dialogue_tools.id == "dialogue"


class TestIdentityIsNeverAnArgument:
    """The only layer that depends on this file being written right.

    If no tool accepts a tenant identifier, «list the projects of tenant X» is
    not a sentence the model can turn into a call — there is nowhere to put X.
    """

    def test_no_tool_declares_an_identity_parameter(self) -> None:
        offenders = []
        for name, fn in _functions().items():
            params = set(inspect.signature(fn).parameters) - {"ctx"}
            offenders.extend(f"{name}({bad})" for bad in params & FORBIDDEN_TOOL_ARGS)
        assert offenders == [], (
            "A tool takes an identity argument, so the model can aim it at another "
            f"tenant: {offenders}"
        )

    def test_the_PUBLISHED_schema_has_no_identity_either(self) -> None:
        """Stronger than the signature walk, and it is what Pydantic AI added:
        the JSON schema the provider receives is DERIVED, so an identity
        parameter would have to be published for the model to be able to send
        one. This reads the schema itself."""
        for toolset in (tenant_tools, knowledge_tools, dialogue_tools):
            for name, tool in toolset.tools.items():
                published = set(tool.tool_def.parameters_json_schema.get("properties", {}))
                assert not published & FORBIDDEN_TOOL_ARGS, name

    def test_every_tool_takes_the_run_context_first(self) -> None:
        """The context is where the tenant lives. A tool that did not take it
        would be reaching for a session from somewhere else."""
        for name, fn in _functions().items():
            params = list(inspect.signature(fn).parameters)
            assert params[0] == "ctx", name
            assert inspect.signature(fn).parameters["ctx"].annotation in (
                RunContext,
                "RunContext[AgentDeps]",
            ), name

    def test_the_rule_is_written_in_every_tenant_tool_DOCSTRING(self) -> None:
        """The parent lane asked for it in writing where the next person reads
        it. It rides in a trailing `Note:` section, which is measured NOT to be
        published to the model — see this module's twin note in `tools.py`."""
        for name in TENANT_TOOL_NAMES:
            doc = _functions()[name].__doc__ or ""
            assert "TENANT IS NEVER AN ARGUMENT" in doc, name


class TestWhatTheModelIsSHOWN:
    def test_the_description_is_the_measured_declaration_and_not_the_whole_docstring(
        self,
    ) -> None:
        """MEASURED on 2026-09-17: everything before the first `Args:` becomes the
        `description`, i.e. tokens paid on every request of every turn, and a
        section after it is not published at all. The summaries are therefore the
        declaration texts `chat.py` carried word for word — that text is what
        decides whether the model picks the right tool — and the identity rule
        costs nothing."""
        descriptions = {
            name: tool.tool_def.description or ""
            for toolset in (tenant_tools, knowledge_tools, dialogue_tools)
            for name, tool in toolset.tools.items()
        }
        assert descriptions["list_projects"] == (
            "Los proyectos del usuario. Filtra por estado si se indica."
        )
        assert descriptions["flight_hours"] == (
            "Horas y número de vuelos registrados en el libro del usuario."
        )
        for name, text in descriptions.items():
            assert "TENANT IS NEVER AN ARGUMENT" not in text, name
            assert "Note:" not in text, name
            assert "Args:" not in text, name

    def test_the_parameter_descriptions_survive(self) -> None:
        """They are what the old `TOOL_DECLARATIONS` spelled out by hand, and
        they are what stops a model guessing the shape of a status or a date."""
        schema = tenant_tools.tools["flight_lookup"].tool_def.parameters_json_schema
        assert "AAAA-MM-DD" in schema["properties"]["flown_on"]["description"]
        status = tenant_tools.tools["list_projects"].tool_def.parameters_json_schema
        assert "PUBLISHED" in status["properties"]["status"]["description"]

    def test_no_tool_description_grants_permission(self) -> None:
        """A tool DESCRIPTION is read by a language model deciding what our
        answer means, so #223 reaches it too. The catalogue is imported."""
        from aerset_agent.prompt import permission_offences

        for toolset in (tenant_tools, knowledge_tools, dialogue_tools):
            for name, tool in toolset.tools.items():
                assert permission_offences(tool.tool_def.description or "") == [], name


class TestTheBELTOverTheSchema:
    """The identity strip, which the schema makes unreachable — and is kept anyway.

    A model cannot send `tenant_id` to a tool that does not declare it: the JSON
    schema is derived and `additionalProperties` is false. What this exercises is
    the day somebody adds one by hand, which is the only way the strip can ever
    fire — and an untested defence is a defence nobody can say still works.
    """

    async def test_an_identity_argument_is_STRIPPED_before_the_tool_sees_it(self) -> None:
        ctx = _a_context()
        wrapped = SavepointPerTool(_probe_toolset)
        tool = (await _probe_toolset.get_tools(ctx))["echo"]

        _echoed.clear()
        out = await wrapped.call_tool(
            "echo",
            {"query": "x", "tenant_id": "SOMEBODY-ELSE"},
            ctx,
            tool,
        )

        assert out == {"query": "x"}
        assert _echoed == [{"query": "x"}]


# --- scaffolding for the belt test, at module level so the annotations resolve ---

_echoed: list[dict[str, Any]] = []
_probe_toolset = FunctionToolset(docstring_format="google")


@_probe_toolset.tool
async def echo(ctx: RunContext[Any], query: str) -> dict:
    """Echoes what it was given.

    Args:
        query: anything
    """
    _echoed.append({"query": query})
    return {"query": query}


class _FakeSession:
    @asynccontextmanager
    async def _nothing(self) -> Any:
        yield

    def begin_nested(self) -> Any:
        return self._nothing()


class _FakeDeps:
    session = _FakeSession()
    tenant_id = "dev-tenant"


def _a_context() -> RunContext[Any]:
    """A REAL `RunContext`, with the narrowest deps that call needs.

    Built rather than faked: `FunctionToolset.get_tools` reads half a dozen of
    its fields and a hand-rolled stand-in turns this test into a game of adding
    attributes until it stops complaining — which proves nothing about the strip.
    """
    return RunContext(deps=_FakeDeps(), model=TestModel(), usage=RunUsage())


class TestAskUser:
    """The question tool validates as DATA and records for the engine (wave 92)."""

    async def test_it_records_the_question_with_its_options_deduplicated(self) -> None:
        from agent_harness import a_deps
        from pydantic_ai.models.test import TestModel
        from pydantic_ai.usage import RunUsage

        deps = a_deps()
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        tool = dialogue_tools.tools["ask_user"]
        out = await tool.function(
            ctx, question=" ¿Entorno? ", options=["Urbano", " Campo ", "Urbano"], free_text=True
        )
        assert out["asked"] is True and "TERMINA" in out["next"]
        [ask] = deps.asks
        assert ask["question"] == "¿Entorno?"
        assert [o["value"] for o in ask["options"]] == ["Urbano", "Campo"]
        assert ask["free_text"] is True

    async def test_too_few_or_too_many_options_are_refused_as_data(self) -> None:
        from agent_harness import a_deps
        from pydantic_ai.models.test import TestModel
        from pydantic_ai.usage import RunUsage

        deps = a_deps()
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        tool = dialogue_tools.tools["ask_user"]
        assert "error" in await tool.function(ctx, question="¿?", options=["una"])
        assert "error" in await tool.function(ctx, question="¿?", options=list("abcdefg"))
        assert "error" in await tool.function(ctx, question="  ", options=["a", "b"])
        assert deps.asks == []

    def test_its_description_grants_nothing_and_says_one_per_turn(self) -> None:
        from aerset_agent.prompt import permission_offences

        text = dialogue_tools.tools["ask_user"].tool_def.description or ""
        assert permission_offences(text) == []
        assert "Una sola pregunta por turno" in text
