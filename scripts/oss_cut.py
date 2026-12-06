#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the clean public tree of the Aerset core (F3, issue #613, option C of the open core).

    scripts/oss_cut.py --out ~/build/aerset-oss-cut [--relock] [--gate] [--push martincollado/aerset-oss]

What it does, deterministically (the same source commit gives the same tree):

1. Takes the tracked files of the working tree (`git ls-files`; the tree must be clean).
2. Drops what `scripts/oss/exclude.txt` lists and every directory holding a `CLOUD` marker file
   (backoffice-*, agent-admin and packages/aerset-cloud are Cloud).
3. Copies `scripts/oss/overlay/**` over the result (public README, CLAUDE.md, CI, issue templates).
4. Removes the dropped workspace members from the root `pyproject.toml`.
5. Replaces instance values by markers with the PRIVATE map `<private>/markers.tsv`
   (`real<TAB>marker`, one per line; the map is never committed).
6. Adds the SPDX header to source files that lack one.
7. With `--relock`, regenerates `uv.lock`; with `--gate`, runs `scripts/oss_gate.sh` with the
   private denylist `<private>/denylist.txt` on the result.
8. With `--push OWNER/REPO` creates ONE commit and force-pushes it to that PRIVATE repo. The script
   refuses a repository that is not private and never touches the visibility of any repo. Making the
   result public is the owner's decision (see docs/open-core/F3-corte.md). This is only for the first
   import: once the repo is public, history and release tags must never be rewritten.
9. With `--sync OWNER/REPO` (public or private) puts the cut on top of that repo's `main` as ONE new
   commit on a branch `sync/aerset-<sha7>` and opens a pull request; never a force-push. Its title is
   the conventional commit the Community versions are computed from (`--sync-title`, default
   `chore(sync): ...`; use `feat: ...` when the sync brings features). Private commit messages never
   reach the public repo: the body is `--sync-body FILE` (written by hand) plus a `Source-Commit`
   trailer. `--no-pr` makes the commit and stops (prints the diff stat, pushes nothing).

The private folder defaults to `~/Documents/aerset-privado` (override with `--private` or
`AERSET_PRIVATE`). Nothing from it is ever written into the output except the substituted markers.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OVERLAY = ROOT / "scripts" / "oss" / "overlay"
EXCLUDE_FILE = ROOT / "scripts" / "oss" / "exclude.txt"
SPDX = "AGPL-3.0-or-later"

# Source files that get the SPDX header: extension -> comment prefix.
SPDX_COMMENT = {
    ".py": "#",
    ".sh": "#",
    ".ts": "//",
    ".tsx": "//",
    ".mjs": "//",
    ".js": "//",
    ".astro": None,
    ".yaml": "#",
    ".yml": "#",
    ".toml": "#",
}
TEXT_EXT = tuple(
    [
        ".py",
        ".sh",
        ".ts",
        ".tsx",
        ".mjs",
        ".js",
        ".cjs",
        ".astro",
        ".json",
        ".md",
        ".mdx",
        ".yaml",
        ".yml",
        ".toml",
        ".txt",
        ".css",
        ".html",
        ".sql",
        ".env",
        ".example",
        ".cfg",
        ".ini",
        ".tsv",
        ".csv",
        ".svg",
        ".xml",
        ".gradle",
        ".kts",
        ".swift",
        ".kt",
        ".properties",
        ".plist",
        ".conf",
        ".lock",
    ]
)


def run(*cmd: str, cwd: Path | None = None, check: bool = True, capture: bool = False, env=None):
    return subprocess.run(cmd, cwd=cwd, check=check, text=True, capture_output=capture, env=env)


def load_excludes(extra: Path | None) -> list[str]:
    rules: list[str] = []
    for src in (EXCLUDE_FILE, extra):
        if src and src.is_file():
            for raw in src.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if line and not line.startswith("#"):
                    rules.append(line)
    return rules


def _matches(path: str, rule: str) -> bool:
    if rule.endswith("/"):
        return path.startswith(rule) or path == rule.rstrip("/")
    return fnmatch.fnmatch(path, rule) or path == rule


def excluded(path: str, rules: list[str], cloud_dirs: list[str]) -> bool:
    """Rules apply in order; a `!rule` re-includes what an earlier rule dropped (not Cloud dirs)."""
    for d in cloud_dirs:
        if path == d or path.startswith(d + "/"):
            return True
    drop = False
    for r in rules:
        if r.startswith("!"):
            if _matches(path, r[1:]):
                drop = False
        elif _matches(path, r):
            drop = True
    return drop


def tracked_files() -> list[str]:
    out = run("git", "ls-files", "-z", cwd=ROOT, capture=True).stdout
    return [f for f in out.split("\0") if f and (ROOT / f).is_file()]


def load_markers(private: Path) -> list[tuple[str, str]]:
    f = private / "markers.tsv"
    if not f.is_file():
        print(f"warning: {f} not found: no value is replaced by a marker", file=sys.stderr)
        return []
    pairs = []
    for raw in f.read_text(encoding="utf-8").splitlines():
        if raw.strip() and not raw.startswith("#"):
            real, _, marker = raw.partition("\t")
            if real and marker:
                pairs.append((real, marker.strip()))
    # Longest first so that a value containing another is replaced whole.
    return sorted(pairs, key=lambda p: -len(p[0]))


def is_text(path: Path) -> bool:
    if path.suffix.lower() in TEXT_EXT or path.name in (
        "Dockerfile",
        "LICENSE",
        "NOTICE",
        ".gitignore",
    ):
        data = path.read_bytes()[:8192]
        return b"\0" not in data
    return False


def add_spdx(path: Path) -> None:
    ext = path.suffix.lower()
    if ext not in SPDX_COMMENT:
        return
    text = path.read_text(encoding="utf-8")
    if "SPDX-License-Identifier" in text[:600]:
        return
    if ext == ".astro":
        header = (
            f"{{/* SPDX-License-Identifier: {SPDX} */}}\n" if not text.startswith("---") else None
        )
        if header is None:
            # Frontmatter first: put the header inside it, as a comment.
            text = text.replace("---\n", f"---\n// SPDX-License-Identifier: {SPDX}\n", 1)
            path.write_text(text, encoding="utf-8")
            return
        path.write_text(header + text, encoding="utf-8")
        return
    prefix = SPDX_COMMENT[ext]
    header = f"{prefix} SPDX-License-Identifier: {SPDX}\n"
    if text.startswith("#!"):
        first, _, rest = text.partition("\n")
        text = f"{first}\n{header}{rest}"
    elif (
        text.startswith('"use client"')
        or text.startswith("'use client'")
        or text.startswith("// @ts-")
    ):
        text = header + text
    elif ext == ".py" and re.match(r"\s*(#.*coding[:=])", text.splitlines()[0] if text else ""):
        first, _, rest = text.partition("\n")
        text = f"{first}\n{header}{rest}"
    else:
        text = header + text
    path.write_text(text, encoding="utf-8")


def drop_workspace_members(out: Path, dropped_dirs: list[str]) -> list[str]:
    """Remove excluded uv workspace members from the root pyproject.toml. Returns removed names."""
    names: list[str] = []
    for d in dropped_dirs:
        p = ROOT / d / "pyproject.toml"
        if p.is_file():
            m = re.search(r'^name\s*=\s*"([^"]+)"', p.read_text(encoding="utf-8"), re.M)
            if m:
                names.append(m.group(1))
    pp = out / "pyproject.toml"
    lines = pp.read_text(encoding="utf-8").splitlines(keepends=True)
    kept: list[str] = []
    for ln in lines:
        stripped = ln.strip()
        if any(
            re.match(rf'^"{re.escape(n)}"\s*,?\s*(#.*)?$', stripped)
            or re.match(rf"^{re.escape(n)}\s*=", stripped)
            for n in names
        ):
            _strip_trailing_comments(kept)
            continue
        if any(stripped == f'"{d}",' for d in dropped_dirs):
            _strip_trailing_comments(kept)
            continue
        kept.append(ln)
    text = "".join(kept)
    # Tool search paths into a dropped member's sources (`extraPaths` / `extra-paths`) point nowhere
    # in the cut, and ty refuses to run with a path that is not a directory.
    for d in dropped_dirs:
        text = re.sub(rf',\s*"{re.escape(d)}/src"', "", text)
        text = re.sub(rf'"{re.escape(d)}/src"\s*,\s*', "", text)
    pp.write_text(text, encoding="utf-8")
    return names


def _strip_trailing_comments(kept: list[str]) -> None:
    """The comment block right above a removed entry belongs to it."""
    while kept and kept[-1].lstrip().startswith("#"):
        kept.pop()


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--out", required=True, type=Path, help="output directory (emptied first)")
    ap.add_argument(
        "--private",
        type=Path,
        default=Path(os.environ.get("AERSET_PRIVATE", "~/Documents/aerset-privado")).expanduser(),
    )
    ap.add_argument("--relock", action="store_true", help="regenerate uv.lock in the output")
    ap.add_argument("--gate", action="store_true", help="run scripts/oss_gate.sh on the output")
    ap.add_argument(
        "--push", metavar="OWNER/REPO", help="single commit + force-push to this PRIVATE repo"
    )
    ap.add_argument(
        "--sync",
        metavar="OWNER/REPO",
        help="one commit on top of the repo's main, on a branch, and a pull request (never force)",
    )
    ap.add_argument(
        "--sync-title",
        help="conventional title of the sync commit and PR (default: chore(sync): core from aerset)",
    )
    ap.add_argument(
        "--sync-body", type=Path, help="file with the PR body (hand-written public notes)"
    )
    ap.add_argument(
        "--no-pr", action="store_true", help="with --sync: commit locally, push nothing"
    )
    ap.add_argument(
        "--allow-dirty", action="store_true", help="skip the clean-tree check (tests only)"
    )
    args = ap.parse_args()
    if args.push and args.sync:
        print("--push and --sync are exclusive", file=sys.stderr)
        return 2
    if args.sync and not args.gate:
        print("--sync requires --gate", file=sys.stderr)
        return 2
    title = args.sync_title or ""
    if args.sync and title and not CONVENTIONAL.match(title):
        print(f"--sync-title is not a conventional commit header: {title!r}", file=sys.stderr)
        return 2

    if (
        not args.allow_dirty
        and run("git", "status", "--porcelain", cwd=ROOT, capture=True).stdout.strip()
    ):
        print(
            "the working tree is not clean: commit first (the cut is built from tracked files)",
            file=sys.stderr,
        )
        return 2
    out: Path = args.out.expanduser().resolve()
    if out == ROOT or ROOT in out.parents:
        print("--out must be outside the repository", file=sys.stderr)
        return 2
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    files = tracked_files()
    cloud_dirs = sorted(
        {
            str(Path(f).parent)
            for f in files
            if Path(f).name == "CLOUD" and str(Path(f).parent) != "."
        }
    )
    rules = load_excludes(args.private / "exclude.extra.txt")
    kept = [f for f in files if not excluded(f, rules, cloud_dirs)]
    dropped_dirs = [
        r.rstrip("/")
        for r in rules
        if r.endswith("/")
        and not r.startswith("!")
        and (ROOT / r.rstrip("/") / "pyproject.toml").is_file()
    ] + cloud_dirs
    for f in kept:
        dst = out / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, dst, follow_symlinks=False)
    print(f"{len(files)} tracked, {len(files) - len(kept)} excluded, {len(kept)} copied")

    if OVERLAY.is_dir():
        for src in sorted(OVERLAY.rglob("*")):
            if src.is_file():
                dst = out / src.relative_to(OVERLAY)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

    removed = drop_workspace_members(out, sorted(set(dropped_dirs)))
    print("workspace members removed:", ", ".join(removed) or "none")

    markers = load_markers(args.private)
    spdx_done = 0
    for p in sorted(out.rglob("*")):
        if not p.is_file() or ".git" in p.parts or not is_text(p):
            continue
        text = p.read_text(encoding="utf-8", errors="surrogateescape")
        new = text
        for real, marker in markers:
            new = new.replace(real, marker)
        if new != text:
            p.write_text(new, encoding="utf-8", errors="surrogateescape")
        if p.relative_to(out).parts[0] != "node_modules":
            before = p.read_bytes()
            add_spdx(p)
            spdx_done += before != p.read_bytes()
    print(f"{len(markers)} markers applied, SPDX header added to {spdx_done} files")

    # Markers and headers change line lengths: format the Python files again with the repo's own ruff.
    pys = sorted(
        str(p) for p in out.rglob("*.py") if ".git" not in p.parts and "node_modules" not in p.parts
    )
    if pys:
        run(
            "uv",
            "run",
            "--no-sync",
            "ruff",
            "format",
            "--config",
            str(out / "ruff.toml"),
            "-q",
            *pys,
            cwd=ROOT,
        )

    if args.relock:
        env = {**os.environ, "UV_NO_PROGRESS": "1"}
        run("uv", "lock", cwd=out, env=env)
        # The ratchet baselines count diagnostics in files the cut drops: regenerate them for
        # what is left (the cut can only have fewer, never new, errors).
        run("uv", "sync", "--frozen", "-q", cwd=out, env=env)
        for tool in ("pyright", "ty"):
            run(
                "uv", "run", "python", "scripts/type_ratchet.py", tool, "--update", cwd=out, env=env
            )

    run("git", "init", "-q", "-b", "main", cwd=out)
    run("git", "add", "-A", cwd=out)

    if args.gate:
        denylist = args.private / "denylist.txt"
        if not denylist.is_file():
            print(f"denylist {denylist} not found", file=sys.stderr)
            return 2
        res = run(str(ROOT / "scripts" / "oss_gate.sh"), str(denylist), cwd=out, check=False)
        if res.returncode:
            print("the gate failed on the cut tree: nothing was pushed", file=sys.stderr)
            return res.returncode

    if args.push:
        meta = json.loads(
            run(
                "gh", "repo", "view", args.push, "--json", "visibility,isPrivate", capture=True
            ).stdout
        )
        if not meta["isPrivate"]:
            print(f"{args.push} is not private: refusing to push", file=sys.stderr)
            return 2
        if not args.gate:
            print("--push requires --gate", file=sys.stderr)
            return 2
        run(
            "git",
            "-c",
            "user.name=Martin Collado",
            "-c",
            "user.email=noreply@users.noreply.github.com",
            "commit",
            "-q",
            "-m",
            "Initial public import of the Aerset core",
            cwd=out,
        )
        run("git", "remote", "add", "origin", f"https://github.com/{args.push}.git", cwd=out)
        run("git", "push", "--force", "-u", "origin", "main", cwd=out)
        print(f"pushed one commit to {args.push} (private)")
    if args.sync:
        return sync(out, args.sync, title, args.sync_body, push=not args.no_pr)
    return 0


CONVENTIONAL = re.compile(r"^[a-z]+(\([^)]*\))?!?: \S")


def sync(out: Path, repo: str, title: str, body_file: Path | None, *, push: bool) -> int:
    """Put the cut tree on top of `repo`'s main as one commit on a branch; open a PR."""
    src = run("git", "rev-parse", "HEAD", cwd=ROOT, capture=True).stdout.strip()
    clone = out.parent / f"{out.name}.sync-clone"
    if clone.exists():
        shutil.rmtree(clone)
    run("gh", "repo", "clone", repo, str(clone), "--", "-q", "--depth", "1", "--branch", "main")
    shutil.rmtree(out / ".git")
    shutil.move(str(clone / ".git"), str(out / ".git"))
    shutil.rmtree(clone)
    run("git", "add", "-A", cwd=out)
    if run("git", "diff", "--cached", "--quiet", cwd=out, check=False).returncode == 0:
        print(f"{repo} main already has this tree: nothing to sync")
        return 0
    branch = f"sync/aerset-{src[:7]}"
    title = title or f"chore(sync): core from aerset {src[:7]}"
    notes = body_file.read_text(encoding="utf-8").strip() if body_file else ""
    body = (notes + "\n\n" if notes else "") + f"Source-Commit: {src}"
    run("git", "switch", "-q", "-c", branch, cwd=out)
    run(
        "git",
        "-c",
        "user.name=Martin Collado",
        "-c",
        "user.email=noreply@users.noreply.github.com",
        "commit",
        "-q",
        "-m",
        title,
        "-m",
        body,
        cwd=out,
    )
    print(run("git", "show", "--stat", "--format=%s", "HEAD", cwd=out, capture=True).stdout[-3000:])
    if not push:
        print(f"committed on {branch} in {out}; nothing pushed (--no-pr)")
        return 0
    run("git", "push", "-q", "-u", "origin", branch, cwd=out)
    run(
        "gh",
        "pr",
        "create",
        "--repo",
        repo,
        "--base",
        "main",
        "--head",
        branch,
        "--title",
        title,
        "--body",
        body,
        cwd=out,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
