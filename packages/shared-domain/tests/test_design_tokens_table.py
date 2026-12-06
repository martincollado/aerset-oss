# SPDX-License-Identifier: AGPL-3.0-or-later
"""The token table of `DESIGN.md` is the one `global.css` declares, byte for byte.

`DESIGN.md` is the short source of the design system, and its colour table is
the part people copy from. It is not written by hand: `scripts/gen_design_tokens.py`
renders it between two markers from `apps/web/src/styles/global.css`, with the
hexadecimals and contrast ratios computed by `aerset_domain.brand`. This test is
what makes regenerating mandatory: move a token, forget the table, and `pytest`
goes red instead of `DESIGN.md` quoting the previous colour — which is what the
old, hand-written file did for weeks after issue #200 moved two tokens.

It closes the same chain as `test_brand.py` (global.css → brand.py) and
`test_docs_brand_generated.py` (global.css → the panel's brand manual), one more
reader over the same source.

No `skip` on purpose: it compares files of the repository, so it can always run.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[3]
GENERATOR = ROOT / "scripts/gen_design_tokens.py"


def _load_generator() -> ModuleType:
    """`scripts/` is not a package and is not on the path — it is loaded by file."""
    spec = importlib.util.spec_from_file_location("gen_design_tokens", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_table_in_design_md_is_the_one_global_css_renders() -> None:
    generator = _load_generator()
    document = generator.TARGET.read_text(encoding="utf-8")
    assert generator.splice(document, generator.render()) == document, (
        "The token table of DESIGN.md does not match apps/web/src/styles/global.css.\n"
        "Regenerate with: uv run python scripts/gen_design_tokens.py"
    )


def test_the_front_matter_of_design_md_is_the_one_global_css_renders() -> None:
    """The YAML tokens on top of `DESIGN.md` (the DESIGN.md format that agents and
    tools read) are GENERATED too. A hand-edited hexadecimal there would be the
    copy that drifts — the failure this generator exists to prevent."""
    generator = _load_generator()
    document = generator.TARGET.read_text(encoding="utf-8")
    assert document.startswith(generator.FRONT_OPEN), "DESIGN.md lost its YAML front matter."
    assert generator.splice_front(document, generator.render_front_matter()) == document, (
        "The YAML front matter of DESIGN.md does not match apps/web/src/styles/global.css.\n"
        "Regenerate with: uv run python scripts/gen_design_tokens.py"
    )


def test_every_token_is_printed_or_excluded_with_a_reason() -> None:
    """The table cannot lose a token in silence: each one of `:root` is a row,
    unless its prefix is written down in `EXCLUDED_PREFIXES` with its reason."""
    generator = _load_generator()
    css = generator.CSS.read_text(encoding="utf-8")
    block = generator.render()
    tokens = generator.read_tokens(css, ":root")
    assert len(tokens) > 20, "the parser found almost nothing: global.css changed shape"
    for name in tokens:
        if generator._excluded(name):
            continue
        assert f"| `--{name}` |" in block, f"--{name} is in global.css and not in the table"


def test_the_probe_a_moved_token_changes_the_table() -> None:
    """A guard that could pass vacuously is not a guard. Moving one lightness in
    the CSS text has to change the rendered block — both the oklch and its hex."""
    generator = _load_generator()
    css = generator.CSS.read_text(encoding="utf-8")
    moved = css.replace(
        "--muted-foreground: oklch(0.541 0 0);", "--muted-foreground: oklch(0.556 0 0);", 1
    )
    assert moved != css, "the probe no longer finds the light --muted-foreground declaration"
    before, after = generator.render(css), generator.render(moved)
    assert before != after
    assert "`#737373`" in after.split("`--muted-foreground`", 1)[1].split("\n", 1)[0]


def test_the_measured_prohibitions_still_fail() -> None:
    """The rows marked PROHIBIDO sustain a rule of `DESIGN.md`. If one of them
    stops failing in light, the rule has lost the number that justifies it and
    somebody has to read it again before trusting either."""
    generator = _load_generator()
    for line in generator.render().splitlines():
        if line.startswith("| PROHIBIDO"):
            light = line.split("|")[2]
            assert "✗" in light, f"a measured prohibition passes now: {line}"
