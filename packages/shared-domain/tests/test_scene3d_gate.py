# SPDX-License-Identifier: AGPL-3.0-or-later
"""The phone never downloads the 3D view (issue #292, the owner's rule of 2026-09-23).

«En móvil nada de 3D y cosas así, solo en la web; en el móvil lo más sencillo
posible y la información que aporte.» The page serves the same facts as text to
everybody and DRAWS only on a computer or a tablet. What makes «a phone downloads
nothing of it» true is not a sentence in a docstring, it is three properties of
the tree, and this file pins them:

1. **Nothing imports the heavy modules statically.** `lib/scene3d/map.ts`
   (MapLibre, the terrain, the extrusions) and `lib/scene3d/aircraft-layer.ts`
   (three.js) are reached only through `import()`: a static import anywhere would
   put them in a chunk the page loads whatever the device.
2. **The dynamic import sits behind the gate**: in `Scene3dView.astro` the call to
   `canDraw3d(` comes before the `import('@/lib/scene3d/map')`.
3. **The section is `hidden md:block`**, so below `md` it is never laid out —
   no box appearing and vanishing, no layout shift — and the script's first
   check (`offsetParent === null`) returns before anything else.

**Extended to the analysis screen by #303** («el mapa 3D lo quiero en el análisis
de vuelo»; on a phone, the analysis stays as it was). The flight's drawing
(`flight-map.ts`, `flight-layer.ts`) and the pieces both views share
(`layers.ts`, with its stylesheet) join the heavy set; `FlightScene3D.tsx` asks
the gate before its `import()`, and `AnalysisScreen.tsx` renders the switch —
and the view — only when the gate said `draw`.

The heavy set is a set of FILES, and an import is resolved to the file it names
(`@/…`, `./…`, `../…`), so a heavy module may import another heavy one statically
— they all arrive together, behind the gate — and a light one may not.

The signal is textual, over the source with its comments stripped by the house
lexer (#214), so a comment that explains the rule beside the code does not accuse
itself. The probes at the bottom are what stop it passing vacuously.
"""

from __future__ import annotations

import re
from pathlib import Path

from test_comment_stripping import ROOT, strip_comments

WEB = ROOT / "apps" / "web" / "src"
VIEW = WEB / "components" / "scene3d" / "Scene3dView.astro"
FLIGHT_VIEW = WEB / "components" / "replay" / "FlightScene3D.tsx"
ANALYSIS = WEB / "components" / "replay" / "AnalysisScreen.tsx"
HEAVY = (
    "scene3d/map",
    "scene3d/aircraft-layer",
    "scene3d/flight-map",
    "scene3d/flight-layer",
    "scene3d/layers",
    "scene3d/zone-volumes",
    "scene3d/scene3d.css",
)
#: The same set as FILES (without extension), to tell a heavy importer apart.
HEAVY_FILES = {WEB / "lib" / h.replace(".css", "") for h in HEAVY}

#: `import … from '…scene3d/map'`, `import '…scene3d/map'` and `export … from` —
#: every static shape. `import(` with a parenthesis is the dynamic one and is
#: exactly what is allowed.
STATIC = re.compile(
    r"""(?:^|[;\s])(?:import|export)\s+(?:[^'"()]*?\s+from\s+)?['"]([^'"]+)['"]""",
    re.MULTILINE,
)
DYNAMIC = re.compile(r"""import\(\s*['"]([^'"]+)['"]\s*\)""")


def _static_heavy_imports(source: str) -> list[str]:
    return [spec for spec in STATIC.findall(source) if any(spec.endswith(h) for h in HEAVY)]


def _resolve(path: Path, spec: str) -> Path | None:
    """The file an import names, without its extension, or None for a package."""
    if spec.startswith("@/"):
        target = WEB / spec[2:]
    elif spec.startswith("."):
        target = (path.parent / spec).resolve()
    else:
        return None
    return target.with_suffix("") if target.suffix in {".ts", ".tsx", ".css"} else target


def _static_heavy_imports_of(path: Path) -> list[str]:
    """Every static import in a file that lands on a heavy module, resolved."""
    source = strip_comments(path.read_text(encoding="utf-8"))
    return [spec for spec in STATIC.findall(source) if _resolve(path, spec) in HEAVY_FILES]


def _sources() -> list[Path]:
    return [
        p
        for p in WEB.rglob("*")
        if p.suffix in {".ts", ".tsx", ".astro"} and "node_modules" not in p.parts
    ]


def test_nothing_imports_the_3d_modules_statically() -> None:
    offenders = []
    for path in _sources():
        if path.with_suffix("") in HEAVY_FILES:
            continue  # a heavy module arrives with the others, behind the gate
        found = _static_heavy_imports(strip_comments(path.read_text(encoding="utf-8")))
        found += [f for f in _static_heavy_imports_of(path) if f not in found]
        if found:
            offenders.append(f"{path.relative_to(ROOT)}: {found}")
    assert not offenders, (
        "the 3D view's heavy modules must only be reached through import(), behind "
        "the gate — a static import ships MapLibre and three.js to every phone:\n  "
        + "\n  ".join(offenders)
    )


def test_the_dynamic_import_comes_after_the_gate() -> None:
    source = strip_comments(VIEW.read_text(encoding="utf-8"))
    gate = source.find("canDraw3d(")
    imports = [m.start() for m in DYNAMIC.finditer(source) if m.group(1).endswith("scene3d/map")]
    assert gate != -1, "Scene3dView no longer asks canDraw3d"
    assert imports, "Scene3dView no longer imports the drawing dynamically"
    assert all(i > gate for i in imports), "the drawing is imported before the gate answers"


def test_the_section_is_not_laid_out_below_md() -> None:
    source = strip_comments(VIEW.read_text(encoding="utf-8"))
    section = re.search(r"<section\b[^>]*data-scene3d\b[^>]*>", source, re.DOTALL)
    assert section, "the 3D section is gone from Scene3dView"
    classes = re.search(r'class="([^"]*)"', section.group(0))
    assert classes and {"hidden", "md:block"} <= set(classes.group(1).split())
    assert "offsetParent === null" in source


def test_the_aircraft_is_only_imported_dynamically_from_the_map() -> None:
    source = strip_comments((WEB / "lib" / "scene3d" / "map.ts").read_text(encoding="utf-8"))
    assert any(m.group(1).endswith("aircraft-layer") for m in DYNAMIC.finditer(source))


def test_the_flight_view_imports_its_drawing_after_the_gate() -> None:
    source = strip_comments(FLIGHT_VIEW.read_text(encoding="utf-8"))
    gate = source.find("canDraw3d(")
    imports = [
        m.start() for m in DYNAMIC.finditer(source) if m.group(1).endswith("scene3d/flight-map")
    ]
    assert gate != -1, "FlightScene3D no longer asks canDraw3d"
    assert imports, "FlightScene3D no longer imports the flight's drawing dynamically"
    assert all(i > gate for i in imports), "the flight's drawing is imported before the gate"
    # And the scene (ENAIRE, Open-Meteo behind it) is asked at the same moment,
    # never before the gate either.
    ask = source.find("/studio/api/vuelos/escena")
    assert ask > gate, "the flight's scene is asked for before the gate answers"


def test_the_analysis_screen_offers_the_view_only_where_the_gate_said_draw() -> None:
    source = strip_comments(ANALYSIS.read_text(encoding="utf-8"))
    assert "canDraw3d(" in source, "AnalysisScreen no longer asks the gate"
    assert "setCan3d(answer === 'draw')" in source
    # The view is mounted only behind BOTH the gate and the person's switch...
    assert re.search(r"can3d\s*&&\s*show3d\s*\?\s*\(\s*<FlightScene3D", source)
    # ...and the switch itself only behind the gate, and not laid out below md.
    # The class list may be a template literal or a `cn(...)` call (since
    # 2026-09-23 the switch is a framed studio button), so read the whole button.
    toggle = re.search(r"\{can3d && \(\s*<button\b(.*?)</button>", source, re.S)
    assert toggle, "the 3D switch is no longer behind `can3d`"
    classes = set(
        re.findall(r"[\w:-]+", " ".join(re.findall(r"['`]([^'`]*)['`]", toggle.group(1))))
    )
    assert {"hidden", "md:inline-flex"} <= classes
    # The switch is never remembered: reopening the page must not spend a call.
    assert "show3d" not in (WEB / "lib" / "replay" / "analysis-view.ts").read_text(encoding="utf-8")


# --- Probes -----------------------------------------------------------------------


def test_the_detector_sees_every_static_shape() -> None:
    for line in (
        "import { mountScene } from '@/lib/scene3d/map';",
        "import '@/lib/scene3d/map';",
        "import * as scene from '../scene3d/map';",
        "export { mountScene } from '@/lib/scene3d/map';",
        'import type { SceneHandle } from "@/lib/scene3d/map";',
        "import { createAircraftLayer } from './aircraft-layer';\nconst x = 1;".replace(
            "./aircraft-layer", "./scene3d/aircraft-layer"
        ),
    ):
        assert _static_heavy_imports(line), line


def test_the_resolver_sees_a_relative_import_of_a_heavy_module() -> None:
    light = WEB / "components" / "replay" / "X.tsx"
    assert _resolve(light, "../../lib/scene3d/flight-layer") in HEAVY_FILES
    assert _resolve(light, "@/lib/scene3d/layers") in HEAVY_FILES
    assert _resolve(WEB / "lib" / "scene3d" / "x.ts", "./scene3d.css") in HEAVY_FILES
    assert _resolve(light, "@/lib/scene3d/flight-view") not in HEAVY_FILES
    assert _resolve(light, "maplibre-gl") is None


def test_the_detector_lets_the_dynamic_import_and_the_prose_through() -> None:
    assert not _static_heavy_imports("const { mountScene } = await import('@/lib/scene3d/map');")
    assert not _static_heavy_imports(
        strip_comments("// never `import x from '@/lib/scene3d/map'` here\nconst a = 1;")
    )
