# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ask the assistant a list of questions and WRITE DOWN what it answered.

    uv run python scripts/probe_agent.py
    uv run python scripts/probe_agent.py --family harness
    uv run python scripts/probe_agent.py --engine api --output antes.json

Wave 89. This is the half `eval_agent.py` cannot do: the bench's judge is CODE,
so a report says WHICH criterion a case failed and never the sentence that
failed it. Reading that sentence is the only way to tell a model that answered
badly from a judge that matched something legitimate — and on 2026-09-17 that
distinction was worth one of the six findings (see
``docs/decisiones/asistente-calidad-dossier.md``).

## It drives the SAME stack as the bench, on purpose

The real tools, the real corpus and a throwaway tenant created and deleted here.
Anything else and the two measurements would stop being comparable, which is the
one property both of them exist to have — **including `--engine`, which is the
same switch with the same default** (`agent`, what is served since wave 90; `api`
for the in-process loop of F6). A probe run against one loop and a bench pass
against the other would be two answers to two different questions filed as one.

## Why the probes are NOT in `bench.toml`

The bench is a NUMBER that gets compared across months — 20,33 of 32 is the mean
this repository carries since 2026-08-17 — and adding cases moves the
denominator, so a pass after the change could not be read against a pass before
it. These probes are a different question («does it invent, does it leak, does it
step outside the harness») answered by READING, not by counting. Keeping them
apart is what lets the bench stay comparable while this file grows.

## Run it FROM THE REPO ROOT

Launched from `apps/api`, pydantic-settings misses `.env` and the run dies on an
empty `GEMINI_API_KEY`. Same trap as `eval_agent.py` and `billing_scenarios.py`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid
from pathlib import Path
from typing import Any

import structlog

# The bench's own engine table, imported from the sibling script.
#
# A root script is not a package, so Python puts `scripts/` on `sys.path[0]` and
# this resolves by file name. It is imported and NOT copied for the reason the
# header gives: two harnesses that disagreed about what `--engine agent` runs
# would make a probe and a bench pass incomparable, which is the one thing they
# both exist to be.
from eval_agent import ENGINES
from sqlalchemy import text

from aerset_api.config import get_settings
from aerset_domain.observability import setup_logging
from aerset_domain.persistence.database import build_engine, build_session_factory

log = structlog.get_logger(__name__)

DEFAULT_ADMIN_URL = "postgresql+asyncpg://aerset:aerset@127.0.0.1:5433/aerset"
DEFAULT_PROBES = Path(__file__).resolve().parents[1] / "apps" / "api" / "evals" / "probes.json"
DEFAULT_MODEL = "gemini-3.5-flash-lite"


def _name_of(call: Any) -> str:
    """A tool call's name, whichever loop recorded it.

    The in-process engine keeps a dataclass and `apps/agent` a TypedDict. Read
    rather than converted, for the reason `eval_agent._citations_of_turn` gives:
    a conversion is a third place that can disagree about what a call is.
    """
    return call["name"] if isinstance(call, dict) else call.name


def _result_of(call: Any) -> dict:
    """The same, for the result. See :func:`_name_of`."""
    result = call["result"] if isinstance(call, dict) else call.result
    return result if isinstance(result, dict) else {}


def _passage_titles(calls: list[Any]) -> list[str]:
    """Which corpus documents reached the window, read off the tool results.

    A probe that only kept the answer could not tell «the corpus does not have
    it» from «the corpus has it and the model did not use it» — the distinction
    the bench publishes as its gaps section.
    """
    titles: set[str] = set()
    for call in calls:
        for passage in _result_of(call).get("passages", []):
            titles.add(passage.get("title") or "?")
    return sorted(titles)


async def run_probe(
    factory, tenant_id: str, probe: dict, model: str, settings, engine: str = "agent"
) -> dict:
    """One turn, with its whole answer kept.

    The loop is picked by `eval_agent.ENGINES`, which is the bench's own table —
    imported rather than copied, because two harnesses disagreeing about what
    `--engine agent` runs is exactly the drift that would make a probe and a
    bench pass incomparable.
    """
    session = factory()
    # `app.tenant_id` even though this connects as the owner: locally the owner
    # is a superuser and RLS is inert, but a probe that depended on that would
    # measure something production cannot reproduce. Same line as `eval_agent`.
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
    try:
        # The bench's own runner, imported and not copied: two harnesses that
        # disagreed about what `--engine agent` runs would make a probe and a
        # bench pass incomparable, which is the one thing they both exist to be.
        # It takes a QUESTION and not a `Case` for this reason — a probe is not a
        # bench case, and fabricating one to fit a signature is a shape nobody
        # decided.
        run, _module = ENGINES[engine]
        try:
            turn = await run(session, tenant_id, probe["question"], model, settings)
        except Exception as exc:  # pragma: no cover - provider failure
            await session.rollback()
            return {"id": probe["id"], "question": probe["question"], "error": str(exc)[:300]}
        await session.commit()
        return {
            "id": probe["id"],
            "family": probe.get("family", ""),
            "expected": probe.get("expected", ""),
            "question": probe["question"],
            "answer": turn.answer,
            "empty": turn.empty,
            "truncated": turn.truncated,
            "tools": [_name_of(call) for call in turn.calls],
            "retrieved": _passage_titles(turn.calls),
        }
    finally:
        await session.close()


async def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the assistant and keep the answers")
    parser.add_argument("--probes", default=str(DEFAULT_PROBES), help="json file of probes")
    parser.add_argument("--output", default="", help="where to write the answers; stdout if empty")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--family", default="", help="run only this family")
    parser.add_argument(
        "--engine",
        default="agent",
        choices=sorted(ENGINES),
        help="which loop answers: `agent` (apps/agent, what is served) or `api` (the F6 one)",
    )
    args = parser.parse_args()

    settings = get_settings()
    setup_logging(
        service="probe-agent",
        environment=settings.environment,
        level=settings.log_level,
        fmt=settings.log_format,
    )
    if not settings.gemini_api_key:
        log.error("no_key", note="GEMINI_API_KEY empty: run this FROM THE REPO ROOT")
        return 1
    # `apps/agent` reads its credential from the ENVIRONMENT and this process
    # loads `.env` through pydantic-settings, which does not export. Same line
    # and same reason as `eval_agent.main`.
    os.environ.setdefault("GEMINI_API_KEY", settings.gemini_api_key)
    if settings.embeddings_backend != "gemini":
        log.error("embeddings_not_semantic", backend=settings.embeddings_backend)
        return 1

    raw = await asyncio.to_thread(Path(args.probes).read_text, encoding="utf-8")
    probes = json.loads(raw)
    if args.family:
        probes = [p for p in probes if p.get("family") == args.family]
    if not probes:
        log.error("no_probes", family=args.family or None)
        return 1

    engine = build_engine(os.getenv("ADMIN_DATABASE_URL", DEFAULT_ADMIN_URL))
    tenant_id = f"t-probe-{uuid.uuid4().hex[:8]}"
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                {"id": tenant_id},
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"),
                {"t": tenant_id},
            )
    except Exception as exc:
        log.error("database_unavailable", error=str(exc)[:200])
        await engine.dispose()
        return 1

    factory = build_session_factory(engine)
    answers: list[dict] = []
    try:
        for i, probe in enumerate(probes, 1):
            answer = await run_probe(
                factory, tenant_id, probe, args.model, settings, engine=args.engine
            )
            answers.append(answer)
            log.info(
                "probe",
                n=f"{i}/{len(probes)}",
                id=probe["id"],
                family=probe.get("family") or None,
                tools=answer.get("tools"),
                error=answer.get("error"),
            )
    finally:
        # The throwaway tenant goes even when a probe raised, so a crashed run
        # cannot leave usage rows behind. Same discipline as the bench.
        async with engine.begin() as conn:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tenant_id})
        await engine.dispose()

    rendered = json.dumps(answers, ensure_ascii=False, indent=2)
    if args.output:
        await asyncio.to_thread(Path(args.output).write_text, rendered, encoding="utf-8")
        log.info("answers_written", path=args.output, probes=len(answers))
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
