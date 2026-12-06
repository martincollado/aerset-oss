# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public contract has to stay a VALID, versioned contract — issue #89.

With a client we do not ship calling the API (épica #84), the OpenAPI document is
the written contract, and this is the guard that keeps its INFRASTRUCTURE honest.
It pins the invariants that must hold no matter how the request/response shapes
churn while 52a/52e move them: the document is valid OpenAPI, `info.version` is
populated and its major matches the `/v1` every route carries, and EVERY
documented path lives under `/v1`.

**It deliberately does NOT freeze the body.** A frozen schema would be stale
within hours right now and would train whoever hits it to regenerate blindly —
the opposite of a contract (see `scripts/gen_openapi.py`). The full drift test is
a follow-up for when the schema settles; the seam it will grow from is
`validate()`, checked here in both directions with a probe.

The validation logic lives ONCE, in the generator, so this test and the
publication script cannot disagree — same discipline as
`test_docs_spots_generated.py`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from aerset_api.config import Settings
from aerset_api.contract import CONTRACT_MAJOR, CONTRACT_PREFIX, CONTRACT_VERSION

ROOT = Path(__file__).resolve().parents[3]
GENERATOR = ROOT / "scripts/gen_openapi.py"


def _load_generator() -> ModuleType:
    """`scripts/` is not a package and is not on the path — load it by file."""
    spec = importlib.util.spec_from_file_location("gen_openapi", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_generated_document_is_a_valid_contract() -> None:
    generator = _load_generator()
    schema = generator.build_schema()
    problems = generator.validate(schema)
    assert problems == [], "The OpenAPI document is not a valid contract:\n" + "\n".join(problems)


def test_the_contract_major_matches_the_route_prefix() -> None:
    # The path says `/v1`; `info.version` must not say major 0. This once shipped
    # wrong: `FastAPI(version="0.1.0")` over `/v1` routes.
    assert CONTRACT_VERSION.split(".")[0] == str(CONTRACT_MAJOR)


def test_every_documented_path_is_under_v1_and_healthz_is_not() -> None:
    generator = _load_generator()
    schema = generator.build_schema()
    paths = schema.get("paths") or {}
    assert paths, "the contract has no paths"
    assert all(p.startswith(f"{CONTRACT_PREFIX}/") for p in paths), sorted(
        p for p in paths if not p.startswith(f"{CONTRACT_PREFIX}/")
    )
    # `/healthz` is include_in_schema=False and must stay out of the contract.
    assert "/healthz" not in paths


def test_the_validation_probe_bites() -> None:
    """A validator that cannot go red proves nothing (the vacuity of #196).

    Break a valid document each way `validate` promises to catch, and confirm it
    does — a path escaping /v1, an empty version, and healthz leaking in.
    """
    generator = _load_generator()
    good = generator.build_schema()
    assert generator.validate(good) == []

    escaped = {**good, "paths": {**good["paths"], "/internal/secret": {"get": {"responses": {}}}}}
    assert any("outside" in p for p in generator.validate(escaped))

    unversioned = {**good, "info": {**good["info"], "version": ""}}
    assert any("version" in p for p in generator.validate(unversioned))

    leaked = {**good, "paths": {**good["paths"], "/healthz": {"get": {"responses": {"200": {}}}}}}
    assert any("healthz" in p for p in generator.validate(leaked))


def test_the_internal_api_serves_docs_only_on_a_laptop() -> None:
    """The exposure gate: `/openapi.json`, `/docs`, `/redoc` off outside `local`.

    The API is internal (ADR-007), so those routes have no audience in stg or pro.
    `== "local"` and not `not in (stg, pro)` so a future `sbx`/preview environment
    fails CLOSED. When #87 gives the API its own domain this becomes a deliberate
    per-environment decision — see `scripts/gen_openapi.py`.
    """
    assert Settings(environment="local").serve_openapi is True
    assert Settings(environment="stg").serve_openapi is False
    assert Settings(environment="pro").serve_openapi is False
    assert Settings(environment="sbx").serve_openapi is False

    # And the gate is actually wired: the live app (built under `local`) exposes
    # the schema route, and `app.openapi()` — what the publication script uses —
    # works regardless of whether that route is on.
    from aerset_api.main import app

    assert app.openapi_url == "/openapi.json"
    assert app.openapi() is not None
