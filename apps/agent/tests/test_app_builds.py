# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ASGI app of this service BUILDS, and its lifespan runs.

Written on 2026-09-19, the day starlette went 0.52 → 1.6 and the agent landed in
stg in `CrashLoopBackOff` with 7.930 tests green: Starlette 1.x removed the
`on_shutdown=` constructor argument, `build_app` still passed it, and the
`TypeError` fired at import inside granian's worker — a place no test reached,
because none of them built the app. The rule of the house, one floor down: a
framework bump is checked by starting the process that gets deployed. This is the
cheapest thing that stands in for that start.
"""

from __future__ import annotations

from starlette.routing import Route

from aerset_agent.config import Settings
from aerset_agent.server import build_app


async def test_the_app_builds_and_its_lifespan_opens_and_closes() -> None:
    app = build_app(Settings())

    paths = sorted(r.path for r in app.routes if isinstance(r, Route))
    assert paths == ["/healthz", "/internal/briefing", "/internal/chat/stream"]
    assert app.state.settings is not None
    # The lifespan is what replaced `on_shutdown`: it has to open and close
    # without a database, because the probe path never touches one.
    async with app.router.lifespan_context(app):
        pass


def test_the_removed_constructor_arguments_are_not_used_anywhere() -> None:
    """Textual, on purpose: the failure was a keyword, and a keyword that comes
    back in a second `Starlette(...)` would fail the same way at the same place."""
    from pathlib import Path

    tree = Path(__file__).resolve().parents[1] / "src"
    for file in tree.rglob("*.py"):
        text = file.read_text(encoding="utf-8")
        assert "on_shutdown=" not in text and "on_startup=" not in text, file
