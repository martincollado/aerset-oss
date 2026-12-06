# SPDX-License-Identifier: AGPL-3.0-or-later
"""Static type checking as a RATCHET: pyright and ty may only get better (ADR-062).

    uv run python scripts/type_ratchet.py pyright            # check (CI)
    uv run python scripts/type_ratchet.py ty                 # check (CI)
    uv run python scripts/type_ratchet.py pyright --update   # rewrite the baseline
    uv run python scripts/type_ratchet.py ty --update

Why a script of our own: Microsoft's pyright has no baseline (`--writebaseline`
is a basedpyright flag and a Pylance feature), and ty has none either. Both tools
exit non-zero on ANY diagnostic, so wiring them straight into CI means either a
red pipeline for ~1,500 findings the repository already carries or a global
suppression. This script is the third way: it runs the tool, counts diagnostics
per (file, rule) and compares them with the committed baseline in `.typecheck/`.

What fails:

* a (file, rule) pair that is NOT in the baseline (a new error);
* a count that RISES;
* a count that DROPS or a pair that disappears — «run --update». That one is on
  purpose: if a fix did not shrink the baseline, somebody could later add errors
  back up to the old number and nothing would notice.
* the tool crashing, a timeout, or output that cannot be parsed. The script decides
  pass/fail itself and never trusts an exit code alone: a misconfigured tool that
  prints nothing must not look like «0 errors, the baseline shrank».

The key has no line numbers, so moving code around does not move the baseline.
The cost is that an error fixed and another introduced in the same file and rule
cancel out; the guard test in `packages/shared-domain/tests/test_type_baseline.py`
and review cover that, and the alternative (line-keyed) churns on every edit.

`--update` is for the person who FIXED errors. The guard test refuses a baseline
that grows beyond its ceiling, so refreshing it to hide a regression is visible
in review and fails CI.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import NoReturn

ROOT = Path(__file__).resolve().parents[1]
BASELINE_DIR = ROOT / ".typecheck"
NO_RULE = "(no-rule)"
#: Cold pyright is ~40 s here; a runner under load can be several times that.
TIMEOUT_SECONDS = 900

Counts = dict[str, dict[str, int]]


def _timed_out(tool: str) -> NoReturn:
    sys.exit(f"{tool} timed out after {TIMEOUT_SECONDS}s")


def _relative(path: str) -> str:
    candidate = Path(path)
    try:
        return candidate.resolve().relative_to(ROOT).as_posix() if candidate.is_absolute() else path
    except ValueError:
        return path


def _tally(rows: list[tuple[str, str]]) -> Counts:
    counted = Counter(rows)
    out: Counts = {}
    for (path, rule), n in sorted(counted.items()):
        out.setdefault(path, {})[rule] = n
    return out


def collect_pyright() -> Counts:
    # The PyPI wrapper; it needs Node (the `nodejs` extra ships one, so the runner's
    # system npm is never involved). `uv run` puts the venv's `bin/` first on PATH.
    # The command is a STATIC list on purpose: nothing here is built from input, and
    # a literal is what lets the security scanner see that at a glance.
    try:
        done = subprocess.run(
            ["pyright", "--outputjson"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        _timed_out("pyright")
    if done.returncode not in (0, 1):
        sys.exit(
            f"pyright crashed (exit {done.returncode}):\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}"
        )
    try:
        report = json.loads(done.stdout)
        diagnostics = report["generalDiagnostics"]
        analysed = report["summary"]["filesAnalyzed"]
    except (ValueError, KeyError) as exc:
        sys.exit(f"pyright output is not the JSON report ({exc}):\n{done.stdout[-1500:]}")
    if analysed < 500:
        # ~1,080 files today. A config that suddenly includes nothing is the quiet
        # way for this gate to pass while checking nothing.
        sys.exit(
            f"pyright analysed only {analysed} files; the configuration is not seeing the tree"
        )
    rows = [
        (_relative(d["file"]), d.get("rule", NO_RULE))
        for d in diagnostics
        if d["severity"] in ("error", "warning")
    ]
    return _tally(rows)


def collect_ty() -> Counts:
    try:
        done = subprocess.run(
            ["ty", "check", "--output-format", "gitlab"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        _timed_out("ty")
    # ty: 0 clean, 1 diagnostics, 2 usage/config error or panic.
    if done.returncode not in (0, 1):
        sys.exit(
            f"ty crashed (exit {done.returncode}):\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}"
        )
    try:
        diagnostics = json.loads(done.stdout)
    except ValueError as exc:
        sys.exit(f"ty output is not the gitlab JSON report ({exc}):\n{done.stdout[-1500:]}")
    if not isinstance(diagnostics, list):
        sys.exit("ty output is not a list of diagnostics")
    # Warnings count as well: `deprecated` and `redundant-condition` are real
    # signal, and a ratchet that lets them grow unnoticed is not one.
    rows = [(_relative(d["location"]["path"]), d.get("check_name") or NO_RULE) for d in diagnostics]
    if not rows and done.returncode == 1:
        sys.exit("ty exited 1 with no parseable diagnostics")
    return _tally(rows)


COLLECTORS = {"pyright": collect_pyright, "ty": collect_ty}


def total(counts: Counts) -> int:
    return sum(n for rules in counts.values() for n in rules.values())


def per_rule(counts: Counts) -> Counter[str]:
    out: Counter[str] = Counter()
    for rules in counts.values():
        out.update(rules)
    return out


def per_package(counts: Counts) -> Counter[str]:
    out: Counter[str] = Counter()
    for path, rules in counts.items():
        parts = path.split("/")
        group = "/".join(parts[:2]) if parts[0] in ("apps", "packages") else parts[0]
        out[group] += sum(rules.values())
    return out


def baseline_path(tool: str) -> Path:
    return BASELINE_DIR / f"{tool}.json"


def load_baseline(tool: str) -> Counts:
    path = baseline_path(tool)
    if not path.exists():
        sys.exit(f"{path.relative_to(ROOT)} does not exist: run with --update once")
    return json.loads(path.read_text(encoding="utf-8"))["errors"]


def write_baseline(tool: str, counts: Counts) -> None:
    BASELINE_DIR.mkdir(exist_ok=True)
    payload = {"tool": tool, "total": total(counts), "errors": counts}
    baseline_path(tool).write_text(
        json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def compare(old: Counts, new: Counts) -> tuple[list[str], list[str]]:
    worse, better = [], []
    for path in sorted(set(old) | set(new)):
        for rule in sorted(set(old.get(path, {})) | set(new.get(path, {}))):
            before = old.get(path, {}).get(rule, 0)
            after = new.get(path, {}).get(rule, 0)
            if after > before:
                worse.append(f"  {path}  {rule}: {before} -> {after}")
            elif after < before:
                better.append(f"  {path}  {rule}: {before} -> {after}")
    return worse, better


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("tool", choices=sorted(COLLECTORS))
    parser.add_argument("--update", action="store_true", help="rewrite the baseline")
    parser.add_argument("--summary", action="store_true", help="print counts per package and rule")
    args = parser.parse_args()

    current = COLLECTORS[args.tool]()
    print(f"{args.tool}: {total(current)} diagnostics in {len(current)} files")
    if args.summary:
        for label, tally in (("package", per_package(current)), ("rule", per_rule(current))):
            print(f"-- per {label}")
            for key, n in tally.most_common():
                print(f"  {n:5d}  {key}")

    if args.update:
        write_baseline(args.tool, current)
        print(f"wrote {baseline_path(args.tool).relative_to(ROOT)}")
        return 0

    worse, better = compare(load_baseline(args.tool), current)
    if worse:
        print(f"\nNEW {args.tool} errors (not in the baseline):", file=sys.stderr)
        print("\n".join(worse[:60]), file=sys.stderr)
        if len(worse) > 60:
            print(f"  ... and {len(worse) - 60} more", file=sys.stderr)
        print(
            f"\nFix them (preferred) or, if the error is a false positive, suppress it with "
            f"`# {args.tool}: ignore[rule]` naming the rule. Never grow the baseline.",
            file=sys.stderr,
        )
        return 1
    if better:
        print(f"\n{args.tool} got BETTER than the baseline — lock it in:", file=sys.stderr)
        print("\n".join(better[:60]), file=sys.stderr)
        print(
            f"\nRun `uv run python scripts/type_ratchet.py {args.tool} --update` and commit "
            f".typecheck/{args.tool}.json (and lower the ceiling in test_type_baseline.py).",
            file=sys.stderr,
        )
        return 1
    print("matches the baseline")
    return 0


if __name__ == "__main__":
    sys.exit(main())
