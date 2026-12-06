# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Antes de despegar» on the home page (issue #307): the promises the section makes.

Four properties, each one a rule the owner set for this section and each one of
the kind that breaks without anything going red:

1. **Nothing 3D, on any device.** The 3D tab is a still of the 3D screen. An
   import of three.js, MapLibre, `lib/scene3d/*` or a `.glb` here would put the
   heavy half on every phone that opens `/` (rule of 2026-09-23: 3D only in the
   desktop studio). No `client:` island either: the tabs are a plain script.
2. **No weight above the fold.** Every picture is `loading="lazy"`; the section
   sits far below the hero.
3. **Every tab has its light AND its dark capture**, switched by the `dark`
   class like the rest of the page — a tab with one of the two would paint a
   light screen on a dark page.
4. **The plan of each capability is the split of #306**, in ONE constant with its
   TODO to be derived from `capacidades.ts`. Pinned here so a drift from the
   owner's split is loud; when the lead wires the constant to `capacidades.ts`,
   this test changes with it.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SECTION = ROOT / "apps/web/src/components/sections/home/AntesDeDespegar.astro"
HOME = ROOT / "apps/web/src/components/marketing/HomePage.astro"
#: The tabs moved here on 2026-10-01, when «Rodando» needed the same idiom: the
#: pictures are painted by this file, the screens are chosen by the section.
TABS = ROOT / "apps/web/src/components/sections/home/FeatureTabs.astro"

#: The owner's split (#306, 2026-09-23). ALWAYS FREE: safety and compliance.
ALWAYS_FREE = {
    "trafficLight",
    # #313: the drafted request is part of the free compliance core.
    "permitDraft",
    "buildingDistances",
    "notam",
    "shoot3d",
    "traffic",
    "baseForecast",
    "light",
    "gnssOpenSky",
    "coverageLink",
}
#: From the second plan up (BASIC in the code, «Piloto» on screen; names are not translated).
FROM_BASIC = {"weatherExtended", "flight3d", "gnssRelief", "cadastreHeights"}

_HEAVY = re.compile(
    r"""from\s+['"][^'"]*(?:three|maplibre|scene3d|\.glb)[^'"]*['"]|import\(\s*['"][^'"]*(?:three|maplibre|scene3d)""",
    re.I,
)


def _source() -> str:
    return SECTION.read_text(encoding="utf-8")


def _capabilities(source: str) -> dict[str, str | None]:
    """The section's map from each capability to its `CAPACIDADES` column (or `null`)."""
    block = re.search(r"const PREFLIGHT_CAPABILITY = \{(.*?)\}", source, re.S)
    assert block, "PREFLIGHT_CAPABILITY is not where the section keeps it"
    return {
        name: (None if value == "null" else value.strip("'"))
        for name, value in re.findall(r"(\w+):\s*(null|'\w+')", block.group(1))
    }


def test_the_section_loads_nothing_3d_and_mounts_no_island() -> None:
    for source in (_source(), TABS.read_text(encoding="utf-8")):
        assert not _HEAVY.search(source), "the home section must not import anything 3D"
        assert "client:" not in source, "the tabs are a plain script, not a hydrated island"


def test_the_heavy_probe_bites() -> None:
    assert _HEAVY.search("import x from '@/lib/scene3d/map';")
    assert _HEAVY.search("import m from '@/assets/3d/hero-inspire-2.glb?url';")
    assert _HEAVY.search("const t = await import('three');")
    assert not _HEAVY.search("import x from '@/assets/derived/preflight-luz-dark-800.webp?url';")


def test_every_picture_is_lazy() -> None:
    imgs = re.findall(r"<img\b[^>]*>", TABS.read_text(encoding="utf-8"), re.S)
    assert imgs, "the section paints no picture at all"
    for img in imgs:
        assert 'loading="lazy"' in img, img
        assert "width=" in img and "height=" in img, img


def test_every_capture_has_its_two_themes() -> None:
    imported = set(re.findall(r"preflight-(\w+)-(light|dark)-(800|1600)\.webp\?url", _source()))
    names = {name for name, _, _ in imported}
    assert len(names) == 8, names
    for name in names:
        for theme in ("light", "dark"):
            for width in ("800", "1600"):
                assert (name, theme, width) in imported, (name, theme, width)


def test_the_plan_of_each_capability_is_the_split_of_306() -> None:
    """The plans are DERIVED from `capacidades.ts` (#306), never written here.

    The free ones carry no column (they are `ALWAYS_FREE_SAFETY` in Python, not
    `Limits` columns); the paid ones name a deferred gate, whose plan the section
    reads from the same table `/precios` prints.
    """
    source = _source()
    caps = _capabilities(source)
    assert set(caps) == ALWAYS_FREE | FROM_BASIC
    assert {k for k, v in caps.items() if v is None} == ALWAYS_FREE
    gates = (ROOT / "apps/web/src/lib/plan-gates.ts").read_text(encoding="utf-8")
    for name in FROM_BASIC:
        assert caps[name] and f"'{caps[name]}'" in gates, name
    assert "incluida(" in source, "the plan is read from `capacidades.ts`"
    assert not re.search(r"'(FREE|BASIC|PRO|EXPERT)'", source), "a plan written by hand"


def test_the_section_paints_through_the_shared_tabs() -> None:
    source = _source()
    assert "<FeatureTabs" in source, "the tabs are FeatureTabs.astro, not a second copy"
    assert "<img" not in source, "a picture painted here would be a second copy of the tabs"


def test_the_home_page_mounts_the_section() -> None:
    home = HOME.read_text(encoding="utf-8")
    assert "<AntesDeDespegar" in home
    assert "copy={t.preflight}" in home
