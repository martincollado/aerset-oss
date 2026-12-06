# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two doors to the community's spots, and which one carries the viewer.

App Review guideline 1.2, 2026-09-30: a block (0121) only applies when the API
knows who is looking, and the web's map asked the API with NO credential — so a
blocked author's pins stayed on the studio map. The fix is two doors with one
rule each (`apps/web/src/lib/spots-proxy.ts`):

  - `/api/spots` and `/api/spots/[slug]` are PUBLIC: they forward no credential
    and answer a shared cache (`public, …, s-maxage=60`), which Cloud CDN stores
    at the edge. Forwarding a cookie there would let the edge serve one person's
    filtered list to another, or the public list to the person who blocked.
  - `/studio/api/spots` and `/studio/api/spots/panel/[slug]` sit behind the
    session gate, forward the session token, and answer `private, no-store`.

And the studio's map and card must ask the STUDIO door — the half that would
silently undo the fix if a later edit pointed them back at the public one.

Textual, over the source with its comments stripped by the house lexer (#214),
so a header that explains the old door does not accuse itself.
"""

from __future__ import annotations

import re

import pytest
from test_comment_stripping import ROOT, strip_comments

WEB = ROOT / "apps" / "web" / "src"

PUBLIC_DOORS = (
    WEB / "pages" / "api" / "spots.ts",
    WEB / "pages" / "api" / "spots" / "[slug].ts",
)
STUDIO_DOORS = (
    WEB / "pages" / "studio" / "api" / "spots" / "index.ts",
    WEB / "pages" / "studio" / "api" / "spots" / "panel" / "[slug].ts",
)

#: The studio's islands that read community spots, and the door each must ask.
STUDIO_READERS = {
    WEB / "components" / "spots" / "SpotsMap.tsx": "/studio/api/spots?",
    WEB / "components" / "spots" / "SpotPanel.tsx": "/studio/api/spots/panel/",
}

_CREDENTIAL = re.compile(r"Authorization|locals\.session|getSession\(|\.token\b|cookie", re.I)


def _code(path) -> str:
    return strip_comments(path.read_text(encoding="utf-8"), lines="all")


@pytest.mark.parametrize("path", PUBLIC_DOORS, ids=lambda p: p.name)
def test_the_public_doors_forward_no_credential(path) -> None:
    hits = _CREDENTIAL.findall(_code(path))
    assert not hits, (
        f"{path.relative_to(ROOT)} touches a credential ({hits}). It answers a SHARED "
        "cache that Cloud CDN stores by URL; a personalised answer there reaches the "
        "wrong person. The viewer's door is /studio/api/spots"
    )


@pytest.mark.parametrize("path", STUDIO_DOORS, ids=lambda p: p.name)
def test_the_studio_doors_forward_the_session_and_are_never_shared(path) -> None:
    code = _code(path)
    assert "Authorization" in code and "locals.session.token" in code, (
        f"{path.relative_to(ROOT)} does not forward the session: the API cannot apply "
        "this person's blocks"
    )
    assert "private, no-store" in code, (
        f"{path.relative_to(ROOT)} answers a list filtered for one person without "
        "`private, no-store`"
    )
    assert "public" not in re.sub(r"/v1/public/", "", code), path.name


@pytest.mark.parametrize("path", list(STUDIO_READERS), ids=lambda p: p.name)
def test_the_studio_map_and_card_ask_the_studio_door(path) -> None:
    code = _code(path)
    door = STUDIO_READERS[path]
    assert door in code, f"{path.name} does not ask {door}"
    public = re.findall(r"""[`'"]/api/spots(?:\?|/\$\{)""", code)
    assert not public, (
        f"{path.name} asks the PUBLIC spot door ({public}): the authors this person "
        "blocked would be back on the studio map"
    )


def test_the_studio_doors_are_behind_the_session_gate() -> None:
    """`/studio/**` is `zonaPrivada` in the middleware and `PRIVATE_AREA` in the
    security headers: that is what resolves `locals.session` and adds `no-store`."""
    middleware = (WEB / "middleware.ts").read_text(encoding="utf-8")
    security = (WEB / "lib" / "security.ts").read_text(encoding="utf-8")
    assert "path.startsWith('/studio')" in middleware
    assert "'/studio'" in security
    for path in STUDIO_DOORS:
        assert path.is_file(), path


def test_the_probe_sees_a_credential_and_a_public_door() -> None:
    """Both regexes have to catch the shape they exist for, or they pass by vacuity."""
    assert _CREDENTIAL.search("headers: { Authorization: `Bearer ${t}` }")
    assert _CREDENTIAL.search("const s = await getSession(context);")
    assert _CREDENTIAL.search("request.headers.get('cookie')")
    assert re.findall(r"""[`'"]/api/spots(?:\?|/\$\{)""", "fetch(`/api/spots?${params}`)")
    assert re.findall(r"""[`'"]/api/spots(?:\?|/\$\{)""", "fetch(`/api/spots/${pin.slug}`)")
    assert not re.findall(r"""[`'"]/api/spots(?:\?|/\$\{)""", "fetch(`/studio/api/spots?${p}`)")
    assert not re.findall(r"""[`'"]/api/spots(?:\?|/\$\{)""", "src={`/api/spots/foto/${id}`}")
