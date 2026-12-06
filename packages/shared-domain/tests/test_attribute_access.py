# SPDX-License-Identifier: AGPL-3.0-or-later
"""pyright's «Cannot access attribute», institutionalised against a BASELINE.

The tool that enumerated the whole of the f4.4 damage in one minute, turned into
a ratchet. CLAUDE.md's amendment to the CABLE chapter says it in as many words:

> la herramienta que enumeró el daño completo en un minuto fue pyright […] los
> dataclasses ya están anotados, así que un renombrado a medias sobre ellos es un
> error de tipos que **nada en el CI mira hoy**. […] tras un barrido de
> renombrado, los handlers sin test son donde vive el daño, y pyright sobre el
> árbol tocado es más barato que encontrarlo en producción.

«Nada en el CI mira hoy» is what this file changes, and only for that ONE rule.

## Why only «Cannot access attribute», and not pyright wholesale

Measured 2026-08-20 over the three trees: **162 diagnostics**, of which
`reportArgumentType` 89, `reportAttributeAccessIssue` 28, `reportCallIssue` 28,
and a tail. Turning all 162 into a gate would be adopting a type checker across
three applications in one commit — a decision with its own ADR, not a guard rail.
What this file adopts is the single rule that catches the half-rename: reading
`r.key` when the dataclass now spells it `r.clave` is an attribute that does not
exist, and it is an `AttributeError` **in production, in a handler nobody drives**.

## The BASELINE, and why it is a set of (file, message) and not of (file, line)

25 of those 162 are attribute-access diagnostics and every one of them is known
noise — the eight families CLAUDE.md's amendment already enumerates:

| family | where | why it is noise |
|---|---|---|
| `bytes.get` | `billing.py`, `courtesy.py` | a Stripe payload typed as `bytes` by the stubs |
| `Result.rowcount` | eight modules | SQLAlchemy's `Result` declares it on a subclass |
| `Product.get` / `Price.get` | `courtesy.py` | Stripe objects are mappings at runtime |
| `UUID.isoformat` | `agent/tools.py` | guarded by `hasattr` three lines up |
| `type[object]*` | `routes/_helpers.py` | a generic model parameter |
| `Generator.last_model` | `routes/agent.py` | our own attribute on a vendor class |
| `pymupdf` list/str | `worker/extract.py` | the extractor returns either |

*(2026-10-30: the `run_sync` family left with anyio 4.15, which types
`to_thread.run_sync` properly. Seven families and 17 pairs remain; the figures
above are the 2026-08-20 measurement.)*

**17 distinct (file, message) pairs cover all 25.** The key is deliberately NOT
the line number and NOT the count:

- **Line numbers** churn on every insertion above, so the baseline would need
  editing on commits that changed nothing about types — and a list people edit
  by reflex is a list they stop reading.
- **Counts** churn the same way: refactoring one of `courtesy.py`'s four
  `bytes.get` into a helper would turn this red over an improvement. The guard's
  job is to catch a NEW KIND of attribute error, not to freeze an arithmetic.

The cost of that choice is written down rather than hidden, and it comes in two
shapes, both seen within an hour of writing this file:

- A **second** `.get` on `bytes` in `courtesy.py` is invisible to this guard.
  Accepted — the family is already known, and what has to be visible is a family
  that is not.
- **The message text moves when the surrounding typing IMPROVES.** While this
  file was being written, `routes/support.py` went from
  `Result[Unknown]` to `Result[Any]` because a neighbouring pass annotated
  something: identical noise, identical line, new wording — so the guard reported
  one new finding and one stale entry for a change that made the code better. The
  remedy is a one-line edit and the failure names both halves, which is the right
  trade against a line-number key that would churn on every insertion above. But
  it means **a red here is not automatically a bug**; read the message before
  reaching for the code.

`BASELINE` **may only shrink**, and `test_the_baseline_may_only_shrink` enforces
it: an entry that no longer appears in pyright's real output has to leave the
list. Without that, this becomes a graveyard of assertions about a tree that
moved on, which is the exact shape of the checks that went green for months
around migrations 0021 and 0048.

## The vacuity guard, which is the one that matters most here

This whole file filters on a message that starts with `Cannot access attribute`.
The day pyright rewords that string — and it is a human-readable message, not an
API — the filter matches nothing, the baseline ratchet reports 17 stale entries
and somebody «fixes» it by emptying the list. Then the guard is green for ever
over a rule it stopped applying. So `test_the_probe_pyright_still_says_it`
compiles a throwaway file with a deliberate `bytes.get` in a temporary directory
and asserts pyright still emits that exact phrasing. If it does not, this file
fails **saying so**, instead of quietly turning into decoration.

## What it costs, measured, and what was decided with the number

Measured 2026-08-20 on this machine over the three trees: **9,8 s wall clock**,
126 files analysed, of which pyright's own self-reported analysis is 8,8 s. The
brief said to decide at ~60 s. At ten seconds there is nothing to decide: **no
`slow` marker and no opt-in**, it runs on every `uv run pytest` like everything
else. A marker would have been the wrong trade twice over — it needs registering
in `pyproject.toml`, and CI runs `uv run pytest -q` with no `-m` selection, so a
marker meant to make it optional locally would have kept it running in CI while
hiding it from the person editing the code, which is backwards. The run is
cached module-wide so the three tests pay for it once.

## If pyright is not there, this SKIPS OUT LOUD — it never passes quietly

CI runs `uv run pytest -q`, and `-q` does not print skip reasons: a plain
`pytest.skip` here would be an `s` in a wall of dots, i.e. exactly the silent
pass the brief forbids. So the skip is preceded by a `warnings.warn`, which
pytest's warnings summary prints even under `-q`.

**What it would take to run in CI**, written down because a skip with no remedy
is a skip for ever: the `python` job in `.github/workflows/ci.yaml` already does
`uv sync --frozen`, so `.venv/bin/python` is there. What is missing is pyright
itself — `uv tool run --from pyright pyright` resolves the package from PyPI and
then downloads a Node runtime into its cache on first use, so the self-hosted
`aerset-amd64` runner needs egress to PyPI **and** to the Node distribution,
plus a warm cache to keep it near the ten seconds measured here. Pinning it
(`--from pyright==<version>`) is the other half: pyright's rules change between
minors, so an unpinned tool turns a green pipeline red on a commit that touched
nothing — the exact reasoning `pyproject.toml` already gives for capping ruff.
Neither is done here: adding a network dependency to that job is a decision for
whoever owns the pipeline, not a side effect of a test file.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import warnings
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

#: The three trees the amendment names: the two APIs and the worker. Not
#: `packages/shared-domain/src` — its dataclasses are the PRODUCERS of the wire,
#: and the half-rename bites in the CONSUMERS, which is where the handlers are.
#: Adding it later is one line and a re-measured baseline.
TREES = (
    "apps/api/src",
    "apps/worker/src",
)

#: The interpreter pyright resolves imports against. `uv sync` puts it here.
PYTHONPATH = ROOT / ".venv/bin/python"

#: The rule this file institutionalises, verbatim as pyright phrases it. The
#: probe at the bottom asserts pyright still says exactly this.
RULE = "Cannot access attribute"

#: Known noise, measured 2026-08-20. (path relative to the repo, first line of
#: the message). 17 pairs covering 25 diagnostics. **May only shrink.**
BASELINE: frozenset[tuple[str, str]] = frozenset(
    {
        # `hasattr` guards it three lines up; pyright does not narrow through it.
        (
            "apps/api/src/aerset_api/agent/tools.py",
            'Cannot access attribute "isoformat" for class "UUID"',
        ),
        # A generic model parameter: the bound is `object`, the callers pass ORM rows.
        (
            "apps/api/src/aerset_api/routes/_helpers.py",
            'Cannot access attribute "id" for class "type[object]*"',
        ),
        (
            "apps/api/src/aerset_api/routes/_helpers.py",
            'Cannot access attribute "tenant_id" for class "type[object]*"',
        ),
        # Our own attribute stamped on the vendor's generator (issue #234's
        # `call_or_fall_back` returns the model that answered).
        (
            "apps/api/src/aerset_api/routes/agent.py",
            'Cannot access attribute "last_model" for class "Generator"',
        ),
        # SQLAlchemy declares `rowcount` on `CursorResult`, not on `Result`.
        # Eight modules, one fact.
        (
            "apps/api/src/aerset_api/routes/agent.py",
            'Cannot access attribute "rowcount" for class "Result[*tuple[Any, ...]]"',
        ),
        (
            "apps/api/src/aerset_api/routes/notifications.py",
            'Cannot access attribute "rowcount" for class "Result[*tuple[Any, ...]]"',
        ),
        (
            "apps/api/src/aerset_api/routes/preguntas.py",
            'Cannot access attribute "rowcount" for class "Result[*tuple[Any, ...]]"',
        ),
        # The eighth, #239: `PATCH /occurrences/{id}` and `PUT …/handler` both read
        # the row count, because 0109's policy — not a check in Python — is what
        # decides whether a report is this person's to write on. Same one fact.
        (
            "apps/api/src/aerset_api/routes/occurrences.py",
            'Cannot access attribute "rowcount" for class "Result[*tuple[Any, ...]]"',
        ),
        (
            "apps/api/src/aerset_api/routes/support.py",
            'Cannot access attribute "rowcount" for class "Result[*tuple[Any, ...]]"',
        ),
        # pymupdf4llm returns markdown or a list of page dicts depending on flags.
        (
            "apps/worker/src/aerset_worker/extract.py",
            'Cannot access attribute "strip" for class "List[Dict[Unknown, Unknown]]"',
        ),
    }
)


@dataclass(frozen=True)
class Finding:
    """One attribute-access diagnostic, addressed the way a human reads it."""

    file: str
    line: int
    message: str

    @property
    def key(self) -> tuple[str, str]:
        """What the baseline is keyed on: no line number, no count."""
        return (self.file, self.message)

    def __str__(self) -> str:
        return f"{self.file}:{self.line}  {self.message}"


class PyrightUnavailable(RuntimeError):
    """pyright could not be run at all. Never confused with «pyright found nothing»."""


@cache
def pyright_findings() -> tuple[Finding, ...]:
    """Run pyright once per session over the three trees; return the RULE's hits.

    Raises `PyrightUnavailable` when the tool cannot be run — which is a
    different fact from an empty result and must never be reported as one.
    """
    if not PYTHONPATH.exists():
        raise PyrightUnavailable(
            f"{PYTHONPATH.relative_to(ROOT)} is not there: run `uv sync` first"
        )
    if shutil.which("uv") is None:
        raise PyrightUnavailable("`uv` is not on PATH")

    command = [
        "uv",
        "tool",
        "run",
        "--from",
        "pyright",
        "pyright",
        "--pythonpath",
        str(PYTHONPATH),
        "--outputjson",
        *TREES,
    ]
    try:
        done = subprocess.run(  # fixed argv, no shell
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:  # pragma: no cover - environment
        raise PyrightUnavailable(f"could not run pyright: {exc}") from exc

    try:
        report = json.loads(done.stdout)
    except json.JSONDecodeError as exc:
        # pyright exits non-zero when it finds errors, which is NORMAL here; what
        # is not normal is stdout that is not the JSON we asked for. That means
        # the tool never ran (no network to fetch it, a broken cache), and it is
        # unavailability, never «no findings».
        raise PyrightUnavailable(
            f"pyright produced no JSON (exit {done.returncode}). "
            f"stderr: {done.stderr.strip()[:400] or '(empty)'} "
            f"stdout: {done.stdout.strip()[:200] or '(empty)'}"
        ) from exc

    return tuple(
        Finding(
            file=str(Path(item["file"]).resolve().relative_to(ROOT)),
            line=item["range"]["start"]["line"] + 1,
            message=item["message"].splitlines()[0],
        )
        for item in report["generalDiagnostics"]
        if item["message"].startswith(RULE)
    )


def findings_or_skip() -> tuple[Finding, ...]:
    """The findings, or a skip that is IMPOSSIBLE to mistake for a pass.

    `-q` swallows skip reasons, so the warning is the channel that survives: it
    lands in pytest's warnings summary, which `-q` still prints.
    """
    try:
        return pyright_findings()
    except PyrightUnavailable as exc:
        message = (
            f"ATTRIBUTE-ACCESS GUARD DID NOT RUN — {exc}. "
            "Nothing was checked: a half-rename that reads a field the dataclass "
            "no longer has would go through unseen. See this file's header for "
            "what CI needs in order to run it."
        )
        warnings.warn(message, stacklevel=2)
        pytest.skip(message)


def test_no_new_attribute_access_error():
    """The guard. A finding outside the baseline is red, naming file:line."""
    findings = findings_or_skip()
    new = [item for item in findings if item.key not in BASELINE]
    assert not new, (
        f"{len(new)} attribute access(es) pyright cannot justify and the baseline does "
        "not know about.\n"
        "This is the shape of the f4.4 half-rename: reading a field the dataclass no "
        "longer has, which is an AttributeError in a handler nobody drives.\n"
        "Fix it, or — if it is one more piece of known noise — add it to BASELINE "
        "with its reason.\n  " + "\n  ".join(str(item) for item in new)
    )


def test_the_baseline_may_only_shrink():
    """An entry that stopped appearing has to LEAVE the list.

    Without this the baseline becomes a set of assertions about a tree that moved
    on, and a stale entry silently forgives a finding at the same file with the
    same message that came back for a different reason.
    """
    findings = findings_or_skip()
    produced = {item.key for item in findings}
    stale = sorted(BASELINE - produced)
    if importlib.util.find_spec("stripe") is None:
        # No Stripe stubs in the Community core env, so what pyright said about Stripe
        # payloads cannot be reproduced there; the Cloud job still checks these entries.
        stale = [
            (path, message)
            for path, message in stale
            if "stripe" not in (ROOT / path).read_text(encoding="utf-8").lower()
        ]
    assert not stale, (
        f"{len(stale)} BASELINE entr(y/ies) no longer appear in pyright's output. "
        "Delete them: this list may only shrink.\n  "
        + "\n  ".join(f"{path}  {message}" for path, message in stale)
    )


def test_the_measurement_still_holds():
    """The numbers this file's decisions were taken on, so they cannot rot quietly.

    Measured 2026-08-20: 25 diagnostics over 17 distinct pairs. The bound is
    loose on purpose — this is not a second baseline, it is a check that the run
    is still examining the tree rather than silently examining nothing.
    """
    findings = findings_or_skip()
    assert len(findings) >= 10, (
        f"pyright reported only {len(findings)} attribute-access findings against the "
        "25 measured on 2026-08-20. Either a lot got fixed — in which case shrink "
        "BASELINE — or the run is no longer seeing the tree."
    )


def test_the_probe_pyright_still_says_it():
    """The vacuity guard: does pyright still PHRASE it the way we filter on?

    `Cannot access attribute` is a human-readable message, not an API. If it is
    reworded, every test above goes green over a rule it stopped applying. So a
    throwaway file with a deliberate `bytes.get` is compiled in a temporary
    directory — nothing in the shared tree is touched — and the phrasing is
    asserted against reality.
    """
    if not PYTHONPATH.exists() or shutil.which("uv") is None:
        findings_or_skip()  # raises the same loud skip

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        probe = Path(tmp) / "probe.py"
        probe.write_text("def f(x: bytes) -> object:\n    return x.get('k')\n")
        done = subprocess.run(  # fixed argv, no shell
            [
                "uv",
                "tool",
                "run",
                "--from",
                "pyright",
                "pyright",
                "--pythonpath",
                str(PYTHONPATH),
                "--outputjson",
                str(probe),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=600,
        )
        try:
            report = json.loads(done.stdout)
        except json.JSONDecodeError:
            findings_or_skip()
            raise

    messages = [item["message"].splitlines()[0] for item in report["generalDiagnostics"]]
    assert any(message.startswith(RULE) for message in messages), (
        f"pyright no longer phrases it {RULE!r} — it said {messages}. "
        "Every test in this file filters on that prefix, so as things stand they are "
        "all passing over nothing. Update RULE and re-measure the baseline."
    )
    assert any('"get"' in message and '"bytes"' in message for message in messages), (
        f"the probe did not produce the expected diagnostic: {messages}"
    )
