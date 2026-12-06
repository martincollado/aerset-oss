# SPDX-License-Identifier: AGPL-3.0-or-later
"""The phone's generated client against the LIVE contract — issue #261.

`apps/mobile` never writes a type that copies the wire: `src/api/schema.ts` is
produced by `openapi-typescript` from the document `scripts/gen_openapi.py`
builds out of `app.openapi()`. That is the rule (`CLAUDE.md`, the `/modelos`
lesson) and this is what keeps it true, because a generator cannot notice that
nobody ran it.

## Where it lives, and it is the only place it CAN live

In `apps/api/tests`, so it runs in the `python` job of CI — **the one job with no
path filter**. The `mobile` job is filtered by `apps/mobile/**`, so a commit that
renames a field in `routes/logbook.py` skips it entirely; if the guard lived
there, the client would go stale on exactly the commits that stale it, and CI
would be green. That is #196's vacuity with a different shirt on.

## What it compares, and what it deliberately does NOT

It compares the operations the app really uses —read from
`apps/mobile/src/api/operations.ts`, so the list is the app's own and not a
second copy— and the schemas those operations reach through `$ref`, following
references transitively.

It does NOT compare the whole document, and that is a decision with a cost
written down. `scripts/gen_openapi.py` argues against freezing the body: a frozen
schema goes stale in hours while the API moves and trains whoever hits the red
test to regenerate without reading. Freezing all 200 paths would also make every
agent touching any unrelated route run a `pnpm` command to get CI green again.
Restricting it to what the phone reads keeps the bite where the damage is: a
field the app paints that the API stopped sending.

## The blind spot, named

The comparison is by property NAME, by whether it is REQUIRED, and by the scalar
type of plain scalars. A field that changes from `string` to a `$ref` of a new
enum, or a `format` change, is not caught here — `openapi-typescript` would emit
a different TypeScript type and `tsc` in the `mobile` job would see it, but only
on a commit that touches `apps/mobile`. Widening this to the full type text is
possible and was not done, because the property/required check is what covers the
two failures that actually happen (a renamed field, an optional turned required).
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[3]
GENERATOR = ROOT / "scripts/gen_openapi.py"
OPERATIONS = ROOT / "apps/mobile/src/api/operations.ts"
CLIENT = ROOT / "apps/mobile/src/api/schema.ts"

#: `openapi-typescript` writes a scalar as this TypeScript token.
SCALAR_TYPES = {
    "string": "string",
    "integer": "number",
    "number": "number",
    "boolean": "boolean",
}


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_openapi", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


#: One entry of `operations.ts`: its verb, its path, and whatever else the app
#: wrote inside the same braces — which today is only `pending`.
_OPERATION = re.compile(r"method:\s*'([a-z]+)',\s*\n?\s*path:\s*'([^']+)',?([^}]*)\}")


def used_operations() -> list[tuple[str, str]]:
    """The `(method, path)` pairs `operations.ts` declares AND already reads.

    **An empty read is an ERROR and never «nothing to check»**: if the file
    changes shape, this guard has to fall rather than pass by finding nothing,
    which is the failure mode this repository has already paid for twice.

    ## `pending: true` is skipped, and that is not a hole

    The app declares an address before the generated client carries it, so that
    a route landing in the same wave is watched by this guard from the first day
    rather than from whenever somebody remembers. An entry marked that way is by
    definition one the app CANNOT be painting — there is no generated type for it
    — so comparing the committed client against it would fail for the one reason
    this file is not about: not «a field the app paints that the API stopped
    sending», but «the generator has not been run yet».

    The marker is not silence, and it is not cleared here either.
    `apps/mobile/src/api/operations.test.ts` asserts the ABSENCE of each pending
    address from the client, so the day somebody regenerates against an API that
    serves it, the app's own suite goes red and the flag has to come off — a
    marker that does not clear itself is a marker that outlives what it marked.
    """
    assert OPERATIONS.is_file(), f"{OPERATIONS} does not exist: the app moved its operation list."
    source = OPERATIONS.read_text(encoding="utf-8")
    found = _OPERATION.findall(source)
    assert found, (
        f"{OPERATIONS.name}: not one `{{ method, path }}` could be read. Either the "
        "file changed shape or the app stopped naming its operations — and a "
        "cross-check with no left-hand side always passes."
    )
    return [(method, path) for method, path, rest in found if "pending" not in rest]


def reachable_schemas(document: dict, roots: list[dict]) -> set[str]:
    """Every `components.schemas` name the given fragments reach, transitively."""
    pending = list(roots)
    seen: set[str] = set()
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            reference = node.get("$ref")
            if isinstance(reference, str) and reference.startswith("#/components/schemas/"):
                name = reference.rsplit("/", 1)[-1]
                if name not in seen:
                    seen.add(name)
                    pending.append(document["components"]["schemas"][name])
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
    return seen


def typescript_block(client: str, name: str) -> str:
    """The body `openapi-typescript` emitted for one schema, braces balanced."""
    opening = re.search(rf"^        {re.escape(name)}: \{{$", client, re.M)
    assert opening, (
        f"`{name}` is reachable from an operation the app uses and the generated "
        "client does not declare it. Run `pnpm --filter mobile generate:api`."
    )
    start = opening.end()
    depth = 1
    index = start
    while depth and index < len(client):
        if client[index] == "{":
            depth += 1
        elif client[index] == "}":
            depth -= 1
        index += 1
    return client[start:index]


@pytest.fixture(scope="module")
def document() -> dict:
    return _load_generator().build_schema()


@pytest.fixture(scope="module")
def client() -> str:
    assert CLIENT.is_file(), (
        f"{CLIENT} does not exist. The phone's client is GENERATED and committed: "
        "run `pnpm --filter mobile generate:api`."
    )
    return CLIENT.read_text(encoding="utf-8")


def test_the_app_names_the_operations_it_uses() -> None:
    """The left side of the cross has to exist, or the cross asserts nothing."""
    assert len(used_operations()) >= 5


@pytest.mark.parametrize("method,path", used_operations(), ids=lambda value: str(value))
def test_every_operation_the_app_uses_still_exists(method: str, path: str, document: dict) -> None:
    """A route renamed or withdrawn is a screen that 404s, silently, on a phone."""
    paths = document.get("paths") or {}
    assert path in paths, (
        f"the app calls `{method.upper()} {path}` and the contract no longer serves that "
        "address. Either the route moved —and then `apps/mobile/src/api/operations.ts` "
        "and the screen calling it have to move with it— or it was withdrawn, and a "
        "published app would be calling it for months."
    )
    assert method in paths[path], (
        f"`{path}` exists but no longer answers `{method.upper()}` "
        f"(it answers {sorted(paths[path])})."
    )


def test_the_committed_client_matches_what_those_operations_carry(
    document: dict, client: str
) -> None:
    """Field by field, over the schemas the phone's screens actually read."""
    roots = [
        document["paths"][path][method]
        for method, path in used_operations()
        if path in document.get("paths", {}) and method in document["paths"][path]
    ]
    names = reachable_schemas(document, roots)
    assert names, "no operation of the app reaches a single schema — the reader is broken."

    complaints: list[str] = []
    for name in sorted(names):
        schema = document["components"]["schemas"][name]
        properties = schema.get("properties")
        if not isinstance(properties, dict):
            # An enum or a plain scalar: it has no fields to compare and its
            # values are checked nowhere here. Said out loud rather than skipped.
            continue
        block = typescript_block(client, name)
        required = set(schema.get("required") or [])
        for field, definition in properties.items():
            declaration = re.search(
                rf'^ *(?:"{re.escape(field)}"|{re.escape(field)})(\??): (.+?);?$',
                block,
                re.M,
            )
            if not declaration:
                complaints.append(f"{name}.{field} is in the contract and not in the client")
                continue
            optional = declaration.group(1) == "?"
            # A field with a DEFAULT is not optional in the answer, and
            # `openapi-typescript` is right about that: FastAPI leaves it out of
            # `required` because a REQUEST need not send it, but the response
            # model always serialises it. Measured against eight fields of this
            # very contract (`FlightOut.has_telemetry`, `ShootDetailOut.status`,
            # …), which is what turned this comparison from wrong into right.
            guaranteed = field in required or "default" in definition
            if optional == guaranteed:
                complaints.append(
                    f"{name}.{field} is "
                    f"{'guaranteed' if guaranteed else 'optional'} in the contract and "
                    f"{'optional' if optional else 'guaranteed'} in the client"
                )
            # An enum is emitted as a union of literals, which is STRICTER than
            # the scalar and is the answer we want; comparing it against
            # `string` would accuse the generator of doing its job.
            if "enum" in definition or "const" in definition:
                continue
            expected = SCALAR_TYPES.get(definition.get("type"))
            if expected and expected not in declaration.group(2):
                complaints.append(
                    f"{name}.{field} is `{definition['type']}` in the contract and the client "
                    f"says `{declaration.group(2)}`"
                )

    assert not complaints, (
        "the phone's generated client no longer matches the contract:\n  "
        + "\n  ".join(complaints)
        + "\n\nRun `pnpm --filter mobile generate:api` and read the diff before committing it: "
        "a field that disappeared from the wire is a screen that paints nothing, and a "
        "published app keeps calling the old shape for months."
    )


def test_the_probe_sees_a_field_the_client_does_not_have() -> None:
    """The probe in RED, without which everything above is green by coincidence.

    The reader is fed a client that is missing a field, and it has to say so by
    the same route a real drift would.
    """
    mutilated = "\n".join(
        line
        for line in CLIENT.read_text(encoding="utf-8").splitlines()
        if "duration_min" not in line
    )
    block = typescript_block(mutilated, "FlightOut")
    assert "duration_min" not in block
    assert re.search(r"^ *flown_on\??: ", block, re.M), (
        "the probe could not find a neighbouring field, so it is not reading the "
        "block it thinks it is reading."
    )


def test_the_reader_refuses_a_schema_that_is_not_there() -> None:
    with pytest.raises(AssertionError, match="generate:api"):
        typescript_block("export interface paths {}\n", "InventedOut")
