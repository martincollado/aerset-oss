# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which model serves THIS request (issue #99).

One function, and calling it is the only thing anybody needs to know. What sits
behind it is a two-rung ladder, written here and nowhere else:

    1. what the panel chose for (surface, plan)   -> the `model_choices` table
    2. what the code carries for that plan        -> `PLAN_MODELS`

There is no third rung and `GEMINI_MODEL` is no longer one of them: see the
header of `config.py`.

## There is no cache, and that is deliberate

The issue's promise is «the model is changed from the panel, WITHOUT deploying».
A minute of cache turns that into «almost without deploying» and, above all,
makes testing the change give a different result depending on when you look —
which is how somebody ends up thinking it does not work and setting it twice. It
is the same criterion as the founders' offer seat counter, re-read LIVE because
it is a decision about money. It costs one indexed query against a table with as
many rows as changes have been made, inside a request that is already going to
wait close to a second on the model.

## If the read fails, the CODE is used — and that is what the SAVEPOINT is for

`get_session` wraps the whole request in a transaction, and in PostgreSQL an
error leaves that transaction aborted: everything after it fails with
`InFailedSQLTransactionError`. Without `begin_nested()`, an `except` around this
would be decoration — it would return the fallback value and the request would
die anyway three lines further down. With the SAVEPOINT, a table that is not
there (an unapplied migration) or a query that blows up cost one ERROR line and
the assistant goes on answering with the code's model.

**What may NEVER happen is that an undefined model means the most expensive one.**
`costs.price_for` prices the unknown at the fallback because, for COUNTING,
overshooting is the safe way; here the same would be really overspending. See
`model_eligibility.resolve_choice`.
"""

from dataclasses import dataclass

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.entitlements import model_for, reserve_for
from aerset_domain.enums import Plan
from aerset_domain.model_eligibility import resolve_choice

log = structlog.get_logger()


@dataclass(frozen=True)
class ChosenModel:
    """The model this request calls, and the one it falls back to.

    **They travel together on purpose.** The fallback is not a new decision: it
    is `fallback` below, the value this function already computed to resolve
    the choice. Returning only the first half would make every caller recompute
    `model_for(plan, superficie)` beside its own copy of the surface name, and
    the day one of the two drifts a request would fall back to a model no
    ladder ever chose — with no error anywhere, which is this file's whole
    subject.

    `served` is what the provider is called with; `fallback` is the SECOND RUNG
    the agent turns to when the served provider retires the model or has a bad
    minute. **Since 2026-09-20 (#272, form 4) that rung is the CROSS-PROVIDER
    reserve** (`entitlements.RESERVE_MODELS`, `gpt-5.6-terra` for the
    assistant) and not the code's own default — unless the served model IS the
    reserve, in which case the rung behind it is the code's Gemini default, so
    the reserve is always on the other provider whichever one serves.

    `code_default` is the plan's own default for the surface — the rung the
    product had before form 4 — and it travels because the IN-PROCESS engines
    cannot reach the other provider: `routes/agent.py::_in_process_gemini`
    keeps them on a Gemini rung by reading it here instead of recomputing
    `model_for` beside a second copy of the surface name (the drift this class
    exists to prevent). Measured the day form 4 landed: without it the briefing
    — in process everywhere — answered 503 to a live retirement it used to
    survive.
    """

    served: str
    fallback: str
    code_default: str = ""


async def served_model_for(session: AsyncSession, surface: str, plan: Plan) -> ChosenModel:
    """The model that serves `plan` on `surface`.

    The plan is passed in rather than resolved here because the caller has
    already resolved it a moment earlier to check the gate and the quota
    (`enforce_agent_query`, `enforce_storyboard`, `document_ocr_allowed`), and
    reading it twice in the same request is how it ends up answering two
    different things one day.
    """
    fallback = model_for(plan, surface)
    try:
        async with session.begin_nested():
            chosen = (
                await session.execute(
                    text(
                        # The `id` tiebreak is not spare: `now()` is the
                        # TRANSACTION's time, so two rows written together tie
                        # to the microsecond and without it «the last one»
                        # would be decided by the query plan (issue #76).
                        "SELECT model FROM model_choices "
                        "WHERE plan = :plan AND surface = :superficie "
                        "ORDER BY created_at DESC, id DESC LIMIT 1"
                    ),
                    {"plan": plan.value, "superficie": surface},
                )
            ).scalar_one_or_none()
    except Exception:
        log.error(
            "modelo_elegido_no_se_pudo_leer",
            surface=surface,
            plan=plan.value,
            model=fallback,
            hint="se sigue con el modelo del código; ¿está aplicada la migración 0075?",
        )
        return ChosenModel(served=fallback, fallback=fallback, code_default=fallback)

    model, reason = resolve_choice(surface, chosen, fallback)
    reserve = reserve_for(surface)
    rung = reserve if reserve and reserve != model else fallback
    if reason is not None:
        # At ERROR and not at WARNING: it means what somebody set in the panel is
        # NOT being applied, and the symptom on its own would be none at all.
        log.error(
            "modelo_elegido_descartado",
            surface=surface,
            plan=plan.value,
            chosen=chosen,
            reason=reason,
            model=model,
        )
    return ChosenModel(served=model, fallback=rung, code_default=fallback)
