# SPDX-License-Identifier: AGPL-3.0-or-later
"""LangSmith traces for the agent.

`costs.py` already answers *what did this cost*, down to the nanoeuro and with
reasoning tokens counted separately. This answers a different question: *why did
the answer come out like that* — which corpus chunks were retrieved, which tools
the model asked for, how many rounds the loop took, and what the prompt actually
looked like once the deterministic verdict was folded in.

**Tracing never decides whether the operator gets an answer.** Same discipline as
`aerset_domain.mail`: the wrapper is applied inside a `try`, an unusable
LangSmith degrades to an untraced client, and the failure is logged once instead
of on every request. A telemetry vendor being down is not a reason for the
assistant to stop working.

## What leaves the building

A trace carries the operator's question, the retrieved corpus text and the
model's answer. That is customer content going to a third party, so this is OFF
unless someone turns it on. `LANGSMITH_TRACING=true` plus a key is a deliberate
act, taken per environment.

**And a trace says who asked.** Environment, tenant, user and role travel with
every one, because a trace nobody can attribute cannot answer the question these
exist to answer — which operator hit this, in which environment, doing what.
That was a deliberate call, not a default: the alternative, anonymous traces,
was tried first and is useless for understanding usage.

The email travels too, by an explicit decision taken on 2026-08-07. An id alone
is a pseudonym and needs a database lookup to mean anything; the point of these
traces is to understand usage while looking at them, and a lookup per trace is
friction that makes nobody look. The id is kept alongside it because it is what
joins back to our own tables.

**That makes LangSmith a processor of personal data, not just of content.** It
already held the questions; it now also holds who asked them. Two consequences
worth stating where they cannot be missed: the vendor belongs in the record of
processing, and deleting an account here does not delete their traces there.

**And that second consequence is now MEASURED, not assumed** (issue #139,
2026-08-11): the LangSmith SDK has no per-run delete at all. Version 0.10.16
exposes `delete_project`, `delete_feedback`, `delete_dataset`, `delete_example`
— and nothing that removes one run. So deleting a conversation in the studio
deletes OUR copy and leaves the trace where it is, until the vendor's retention
takes it. That is written here rather than papered over with a best-effort call
that would look like a promise and keep none of it.

**And "their retention" is 14 DAYS, measured against the account on 2026-08-13
(issue #203).** Until today that sentence was all that was written, here and in
`/legal/privacidad`, and nobody had looked at the number — i.e. a commitment
about third parties' personal data resting on an unchecked setting. Asked of the
LangSmith API with the production key:

  - `GET /api/v1/info` → `instance_flags.trace_tier_duration_days` =
    `{"longlived": 400, "shortlived": 14}`
  - `GET /api/v1/sessions` → the `Aerset` project
    (`1fa1e904-424f-4dd0-ba35-af42f5e7f19c`) carries `trace_tier: "shortlived"`

So the effective retention is NOT a setting of the account nor of the plan
(`developer_07_2026`): it is a property of the PROJECT, and it is 14 days from
the moment each trace is written. What measures it is the reading above and not a
price table, which is what separates this from a claim.

**It cannot be shortened, and that is an answer and not a gap.** The vendor
offers only those two rungs —14 and 400— and the project is already on the short
one. There is no configurable number of days at all, so "drop it to 7" is not an
option that exists. The only lever below 14 is to stop sending the trace.

**And that is why `delete_project` as a periodic sweep is NOT built.** It would
take the whole project — including what we do want to look at — to bring forward
by at most thirteen days an expiry that already happens on its own. Measured the
same day: the project has **6 runs in its entire history**, all of them from
2026-08-06 at 23:17 UTC, so as of today there is nothing to sweep and what there
is goes on its own on 2026-08-20. When that volume stops being six, the number to
look at again is this one, not the sweep's.

## The turn's own run, and the thumb that hangs off it

`traced` wraps the Gemini client, so what LangSmith sees is one run per model
call — three of them for a turn that used tools twice, and no single thing to
attach a score to. `root_run` opens ONE chain run per turn, with an id we
generate, and the model calls nest inside it. That id is what gets stored on the
answer's row, and what `send_feedback` scores when somebody presses a thumb.

Both follow the same rule as everything else here: **a vendor problem is not an
answer lost, and it is not a vote lost either**. With tracing off, `root_run`
yields `None` and the turn goes on untraced; a vote on an untraced answer is
still written to our own table, and simply has nowhere to travel.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import structlog

log = structlog.get_logger(__name__)

#: The name the thumb travels under. Just one, so that in LangSmith it can be
#: filtered with one click and compared across environments.
FEEDBACK_KEY = "useful"


@dataclass(frozen=True)
class Tracing:
    """Everything a trace needs to be findable afterwards.

    One object rather than six keyword arguments threaded through two
    constructors and three call sites: adding a field here does not touch the
    signature of anything in between.

    Built per request, because that is where the caller lives — the whole point
    is that a trace can be traced back to WHO asked and in WHICH environment.
    """

    enabled: bool = False
    api_key: str = ""
    #: `local` | `stg` | `pro`. Both environments report to the same LangSmith
    #: project on purpose: separate projects would make the two impossible to
    #: compare, and comparing them is how a regression in stg gets noticed
    #: before it ships. This is what keeps them apart inside the one project.
    environment: str = "local"
    #: The organization and the person. The id is what joins back to our own
    #: tables; the email is what makes a trace readable without a lookup.
    tenant_id: str = ""
    user_id: str = ""
    #: The operator's address, sent on purpose (2026-08-07). It is the field that
    #: turns this from telemetry into personal data at the vendor — see the
    #: module docstring. Kept LAST in the metadata so it reads as what it is.
    email: str = ""
    #: `owner` | `admin` | `member`. Segmentation that names nobody.
    role: str = ""

    def metadata(self, *, surface: str, model: str) -> dict[str, str]:
        # Empty values are dropped rather than sent as "": a field that is
        # present and blank reads as "we know it is nothing", and here it means
        # "nobody filled this in".
        fields = {
            "surface": surface,
            "model": model,
            "environment": self.environment,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "role": self.role,
            "email": self.email,
        }
        return {k: v for k, v in fields.items() if v}

    def tags(self, *, surface: str) -> list[str]:
        # Tags are what the LangSmith UI filters on with one click; metadata
        # needs a query. The two that get filtered constantly are these.
        return ["aerset", f"env:{self.environment}", f"surface:{surface}"]


#: Logged once per process, not once per request. A vendor outage would
#: otherwise fill the log with the same line at the rate of the traffic and bury
#: whatever else was happening.
_warned = False


def _warn_once(event: str, **fields: Any) -> None:
    global _warned
    if _warned:
        return
    _warned = True
    log.warning(event, **fields)


def traced[C](client: C, *, surface: str, model: str, tracing: Tracing) -> C:
    """Return `client`, patched to report to LangSmith when that is configured.

    `surface` separates the two ways the agent is used — `answer` for the
    single-shot generator, `chat` for the function-calling loop — because they
    have different shapes and mixing them makes both harder to read.

    Returns the client UNCHANGED, and never raises, when tracing is off, the
    package is missing, or the wrapper itself fails. The caller does not branch:
    it always calls this and always gets something it can use.
    """
    if not tracing.enabled:
        return client

    # Tracing on with no key is the one case worth a log line: it is somebody
    # who meant to enable this and will otherwise sit waiting for traces that
    # were never going to arrive. The SDK reads the key from the environment
    # itself; we check it here only so that silence has a reason attached.
    if not tracing.api_key:
        _warn_once(
            "langsmith_tracing_without_key", note="LANGSMITH_TRACING=true sin LANGSMITH_API_KEY"
        )
        return client

    try:
        from langsmith import wrappers
    except ImportError:  # pragma: no cover - opt-in dependency
        _warn_once("langsmith_not_installed")
        return client

    try:
        return wrappers.wrap_gemini(
            client,
            tracing_extra={
                "metadata": tracing.metadata(surface=surface, model=model),
                "tags": tracing.tags(surface=surface),
            },
        )
    except Exception as exc:  # the wrapper is documented as BETA; treat it as such
        _warn_once("langsmith_wrap_failed", error=str(exc)[:200])
        return client


@contextmanager
def root_run(
    tracing: Tracing, *, surface: str, model: str, question: str
) -> Generator[uuid.UUID | None]:
    """One chain run for the whole turn, with an id we can hand a score to later.

    Yields the run id, or `None` when there is no trace — tracing off, no key,
    package missing, or the run could not be opened. `None` is not an error
    condition for the caller: it means "this answer has no trace", which the
    feedback path already knows how to handle.

    The id is generated HERE rather than read back afterwards, because the run
    only exists inside the `with` and the row that needs it is written after.

    Never swallows the caller's exception. A failure closing the run is logged
    on the once-per-process latch, exactly like a failure opening it: the turn
    already happened and the operator already has the answer.
    """
    if not tracing.enabled or not tracing.api_key:
        yield None
        return

    try:
        from langsmith import run_helpers
    except ImportError:  # pragma: no cover - opt-in dependency
        _warn_once("langsmith_not_installed")
        yield None
        return

    run_id = uuid.uuid4()
    try:
        ctx = run_helpers.trace(
            name="agent_turn",
            run_type="chain",
            run_id=run_id,
            # The question, which is what makes the root readable. It adds
            # nothing that was not already travelling: the model calls, which
            # nest inside this one, have carried it whole since day one.
            inputs={"question": question},
            metadata=tracing.metadata(surface=surface, model=model),
            tags=tracing.tags(surface=surface),
        )
        ctx.__enter__()
    except Exception as exc:
        _warn_once("langsmith_root_run_failed", error=str(exc)[:200])
        yield None
        return

    try:
        yield run_id
    except BaseException as exc:
        _close(ctx, (type(exc), exc, exc.__traceback__))
        raise
    else:
        _close(ctx, (None, None, None))


def _close(ctx: Any, info: tuple) -> None:
    try:
        ctx.__exit__(*info)
    except Exception as exc:  # pragma: no cover - defensive, same latch
        _warn_once("langsmith_root_run_failed", error=str(exc)[:200])


def send_feedback(
    tracing: Tracing, *, run_id: uuid.UUID | str, useful: bool, comment: str = ""
) -> bool:
    """Hang the operator's thumb on that turn's run. Returns whether it landed.

    **Called from a background task, and synchronous on purpose**: this is an
    HTTP round trip to a third party and the person who clicked has already been
    answered. FastAPI runs a plain `def` background task in a thread, so the
    event loop is not blocked by the vendor's latency.

    Failures are logged EVERY time, not on the once-per-process latch that the
    tracing path uses. The reason is volume: a trace happens on every request,
    so one line per failure would bury the log; a thumb is a click, so there are
    a handful a day and each one that did not arrive is worth a line.

    Each vote is sent as its own feedback under the same key rather than
    overwriting: LangSmith keeps them all, so a run whose vote changed reads as
    what it is — somebody who pressed up and then down. Retracting is not
    offered here, and the studio does not offer it either; the two would have to
    change together.
    """
    if not tracing.enabled or not tracing.api_key:
        return False

    try:
        from langsmith import Client
    except ImportError:  # pragma: no cover - opt-in dependency
        _warn_once("langsmith_not_installed")
        return False

    try:
        Client().create_feedback(
            run_id=str(run_id),
            key=FEEDBACK_KEY,
            # 1 / 0 and not 1 / -1: LangSmith plots scores over [0, 1], and a -1
            # is drawn off the axis.
            score=1.0 if useful else 0.0,
            comment=comment or None,
            # Three attempts and not the default ten. This runs behind an answer
            # that has already been given; insisting for a whole minute over a
            # thumb is occupying a thread for nothing.
            stop_after_attempt=3,
        )
    except Exception as exc:
        log.warning("langsmith_feedback_failed", run=str(run_id), error=str(exc)[:200])
        return False
    return True
