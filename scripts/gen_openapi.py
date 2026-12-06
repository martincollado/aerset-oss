#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regenerate the API's OpenAPI document from the LIVE app, and validate it.

## Why this exists (issue #89, foundation of the épica #84)

With a client we do not ship installed on someone else's phone, the API can no
longer change whenever it likes: a written, versioned, PUBLISHED contract is what
lets an old app keep working. The OpenAPI document is that contract — and it is
already the tool this project trusts to answer "does this route really exist"
(`test_route_precedence`'s lineage), so its value is proven.

**The contract is a MECHANISM, not a frozen file.** The document is produced from
`app.openapi()` — the one live source — every time it is needed, so it can never
drift from the code the way a hand-maintained copy would. This is the same
discipline as `scripts/gen_docs_spots.py`: derive, never transcribe.

**Why no committed `openapi.json` with a drift test, today.** The obvious next
step — freeze the generated document and fail a test when it changes — is
deliberately NOT taken yet, and the reason is measured, not aesthetic: the schema
is moving under our feet as this ships. A frozen body would be stale within hours
and would train whoever hits the red test to regenerate it without reading it,
which is the opposite of a contract. So what ships now is the INFRASTRUCTURE — a
generator plus a STRUCTURAL guard (`apps/api/tests/test_openapi_contract.py`) that
pins the invariants which must hold through the churn: the document is valid
OpenAPI, `info.version` is populated and its major equals the `/v1` prefix, and
EVERY documented path lives under `/v1`. The frozen-body drift test is a follow-up
for when the schema settles; `validate()` here is the seam it will grow from.

## The versioning policy, in one paragraph

`/v1` in the path is the BREAKING boundary. Removing a field, changing a type,
renaming or removing a route, making an optional field required, or changing what
a status code means requires a `/v2` router mounted beside `/v1` — never an edit
to `/v1`. Additive changes (a new endpoint, a new OPTIONAL field, a new enum
value a client can ignore) stay in `/v1`. `info.version` is the contract's SemVer,
distinct from the release version, and its major equals the `/v1`. The single
source for all of this is `aerset_api/contract.py`.

## How the contract gets EXPOSED (design, because it waits on #87)

Today the API is internal (ADR-007): the browser never reaches it, the web
proxies it server-side, and only two `Exact` webhook paths face the internet. So
`/openapi.json`, `/docs` and `/redoc` are served ONLY in `local`
(`Settings.serve_openapi`) and the contract is published as an ARTIFACT by this
script — it calls `app.openapi()` directly, so it works with the HTTP routes off.
When #87 gives the API its own domain, exposing the contract becomes a deliberate
decision, and the shape it should take is:

- The **schema** (`/openapi.json`) can be public and read-only — a contract is not
  a secret, and external clients need it. Serve it behind the API's own domain,
  cached, with the same rate limit as any unauthenticated route (#88); it lists
  only paths and shapes, never data.
- The **interactive docs** (`/docs`, `/redoc`) execute requests against the live
  API, so they are NOT a read-only surface. They stay off in production, or go
  behind the token auth of #85 — never public, because a public "try it out" over
  authenticated endpoints is an invitation.
- Flip `Settings.serve_openapi` from `== "local"` to an explicit, per-environment
  decision at that point — never a bare `not in (...)`, which fails open on the
  next new environment.

## Usage

    uv run --project apps/api python scripts/gen_openapi.py            # to stdout (eyeballing)
    uv run --project apps/api python scripts/gen_openapi.py --out o.json   # clean artifact
    uv run --project apps/api python scripts/gen_openapi.py --check    # validate only

Use `--out` to PUBLISH: the app's one-time JSON startup log line is written to
stdout at import, so `> file` would prepend it; `--out` writes the schema alone.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def build_schema() -> dict[str, Any]:
    """The OpenAPI document, straight from the live app. The one source."""
    # Imported inside the function so `--help` and a bad env do not pay for the
    # whole app just to print usage.
    from aerset_api.main import app

    return app.openapi()


def validate(schema: dict[str, Any]) -> list[str]:
    """Return the STRUCTURAL problems with a generated document, or `[]`.

    These are the invariants of the contract's infrastructure — the things that
    must hold no matter how the request/response shapes churn. It deliberately
    does NOT compare the body: freezing the shapes while they move would rot in
    hours (see the module docstring). `test_openapi_contract.py` is the single
    caller that turns this list into a red test, and it also drives a probe that
    breaks a document on purpose to prove this catches it.
    """
    from aerset_api.contract import (
        CONTRACT_MAJOR,
        CONTRACT_PREFIX,
        CONTRACT_TITLE,
        CONTRACT_VERSION,
    )

    problems: list[str] = []

    if not str(schema.get("openapi", "")).strip():
        problems.append("the `openapi` version field is missing or empty")

    info = schema.get("info") or {}
    if info.get("title") != CONTRACT_TITLE:
        problems.append(f"info.title is {info.get('title')!r}, expected {CONTRACT_TITLE!r}")
    version = str(info.get("version", "")).strip()
    if not version:
        problems.append("info.version is missing or empty")
    elif version != CONTRACT_VERSION:
        problems.append(f"info.version is {version!r}, expected {CONTRACT_VERSION!r}")
    elif version.split(".")[0] != str(CONTRACT_MAJOR):
        # The path says `/v1` (major 1); info.version must not say major 0.
        problems.append(
            f"info.version {version!r} major does not match the {CONTRACT_PREFIX} routes"
        )

    paths = schema.get("paths") or {}
    if not paths:
        problems.append("the document has no paths")
    stray = sorted(p for p in paths if not p.startswith(f"{CONTRACT_PREFIX}/"))
    if stray:
        # A public path that is not under /v1 is outside the versioned contract:
        # it has no breaking-change boundary, so it must not exist by accident.
        problems.append(f"paths outside {CONTRACT_PREFIX}/: {stray}")

    # `/healthz` is `include_in_schema=False`; if it appears, the contract just
    # started advertising an operational probe as part of its public surface.
    if "/healthz" in paths:
        problems.append("/healthz leaked into the documented contract")

    for path, methods in paths.items():
        for method, op in methods.items():
            if method in {"parameters", "servers", "summary", "description"}:
                continue
            if not (op or {}).get("responses"):
                problems.append(f"{method.upper()} {path} declares no responses")

    return problems


def main() -> int:
    args = sys.argv[1:]
    schema = build_schema()

    problems = validate(schema)
    if problems:
        print("The generated OpenAPI document is not a valid contract:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1

    if "--check" in args:
        n = len(schema.get("paths", {}))
        print(f"Contract OK: {n} paths, all under /v1, version {schema['info']['version']}.")
        return 0

    body = json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True)
    if "--out" in args:
        out = Path(args[args.index("--out") + 1])
        out.write_text(body + "\n", encoding="utf-8")
        print(f"Wrote {out} ({len(schema.get('paths', {}))} paths).")
    else:
        print(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
