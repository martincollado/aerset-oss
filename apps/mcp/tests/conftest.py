# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixtures for the MCP server's tests: a whole server against a fake API, no socket.

Two things make that possible and both are worth knowing before writing a test here:

- **`httpx2.MockTransport`** answers `Api`'s requests from a handler `mcp_doubles` holds, so
  a tool can be exercised against any payload — including the shapes that are hard to
  produce on purpose, like a 422 or a route answering `available: false`.
- **`mcp.Client(server)`** connects to an `MCPServer` INSTANCE in process. So what a test
  calls is the real tool, through the real protocol, with the real schema generation and the
  real serialisation — the same `CallToolResult` a client on the other side of the internet
  would get — and none of it needs a port.

What is deliberately NOT faked is the MCP layer. A test that called the Python function
directly would pass while the tool was mis-declared, which is precisely the failure this app
can have: a tool is a schema plus a description, and both are built by the SDK from the
signature.

**Only FIXTURES live here.** The payloads and the helpers are in `mcp_doubles.py`, and that
split is not tidiness: `from conftest import …` resolves to whichever `conftest` is first on
`sys.path`, so running this tree beside `apps/api/tests` imported the API's. That module's
header carries the measured error.
"""

from __future__ import annotations

import httpx2
import pytest
from mcp_doubles import transport_for

from aerset_mcp.api import Api
from aerset_mcp.server import build_server


@pytest.fixture
def seen() -> list[httpx2.Request]:
    return []


@pytest.fixture
def api(seen: list[httpx2.Request]) -> Api:
    return Api("http://api.test", timeout_s=5.0, transport=transport_for(seen=seen))


@pytest.fixture
def server(api: Api):
    return build_server(api)
