# SPDX-License-Identifier: AGPL-3.0-or-later
"""The One Tap console guide names the origins the overlays really serve from.

Same discipline as `test_apple_meta_console.py`: every address the owner types
into Google's console has to resolve in this tree. Google answers a One Tap
prompt from an origin it was not told about with an error in the browser console
and NOTHING on screen, so the failure is invisible and shows up days later.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
GUIDE = REPO / "docs" / "decisiones" / "google-one-tap-consola.md"
KUSTOMIZE = REPO / "infra" / "kustomize" / "overlays"
LOCAL_ORIGINS = {"http://localhost", "http://localhost:3000", "http://localhost:4321"}


def _read(path: Path) -> str:
    if not path.is_file():
        pytest.skip(f"no está {path}")
    return path.read_text(encoding="utf-8")


def _overlay_origins() -> set[str]:
    """`BETTER_AUTH_URL` from the FIRST assignment in each overlay (the web's ConfigMap)."""
    origins = set()
    for environment in ("pro", "stg"):
        text = _read(KUSTOMIZE / environment / "kustomization.yaml")
        found = re.search(r"^\s*-\s*BETTER_AUTH_URL=(\S+)\s*$", text, re.M)
        assert found, f"no está `BETTER_AUTH_URL` en el overlay de {environment}"
        origins.add(found.group(1).rstrip("/"))
    return origins


def _guide_origins() -> set[str]:
    """Every origin written as an inline code span in the guide's table."""
    table = re.search(r"\| Cliente \|.+?\n\n", _read(GUIDE), re.S)
    assert table, "the origins table of the guide has changed shape"
    return set(re.findall(r"`(https?://[^`\s]+)`", table.group(0)))


def test_the_guide_lists_exactly_the_overlay_origins_plus_localhost() -> None:
    guide = _guide_origins()
    overlays = _overlay_origins()
    assert overlays <= guide, (
        f"the guide does not name {sorted(overlays - guide)}: that overlay's login would "
        "get no One Tap prompt and no error on screen"
    )
    stray = guide - overlays - LOCAL_ORIGINS
    assert not stray, (
        f"the guide names {sorted(stray)}, which no overlay serves the login from: a "
        "copied address from an old environment authorizes nothing"
    )


def test_the_guide_asks_for_googleapis_egress() -> None:
    assert "https://www.googleapis.com/oauth2/v3/certs" in _read(GUIDE)
