#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write the colour and contrast tables of `DESIGN.md` from `global.css`.

## Why this exists

`DESIGN.md` is the short, reliable source of the design system, and its token
table is the part people copy from. A table typed by hand is exactly the failure
this repository has paid for twice: the mail wore the dead palette for a year
while its header said it came from `global.css`, and the old `DESIGN.md` kept
quoting contrast ratios measured against a red that had already moved (#200).
So the table is not written: it is GENERATED between two markers, and
`packages/shared-domain/tests/test_design_tokens_table.py` fails when the file
on disk and a fresh render disagree.

## Where each number comes from

- The `oklch()` values: parsed from the `:root` and `.dark` blocks of
  `apps/web/src/styles/global.css`, in the order they are declared there.
- The hexadecimals and the ratios: `aerset_domain.brand` (Ottosson's
  conversion, clipped per channel like the browser, and the WCAG 2.x formula).
  Imported, never reimplemented — `test_brand.py` already pins that module
  against the same stylesheet, so the hexadecimals printed here are the ones the
  mail and the flight manual draw with.
- What is written by hand here is only WHICH pairs are measured and against
  which minimum. That is a decision (which background a text sits on), not a
  datum, and it lives in `PAIRS` below.

    uv run python scripts/gen_design_tokens.py          # rewrite DESIGN.md's block
    uv run python scripts/gen_design_tokens.py --check  # what the test does
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from aerset_domain.brand import Oklch, a_rgb, componer, ratio_contraste

ROOT = Path(__file__).resolve().parents[1]
CSS = ROOT / "apps/web/src/styles/global.css"
TARGET = ROOT / "DESIGN.md"

BEGIN = "<!-- tokens:begin · generado por scripts/gen_design_tokens.py, no editar a mano -->"
END = "<!-- tokens:end -->"

#: Tokens of `global.css` left out of the table, each with its reason. The render
#: fails on any other token it does not print, so a new token cannot vanish from
#: `DESIGN.md` without somebody deciding it. **May only shrink.**
EXCLUDED_PREFIXES: dict[str, str] = {
    "sidebar": "la piel del raíl lateral (estudio y panel), copia de la de shadcn",
}

#: WCAG 2.2 AA: 4,5:1 for text, 3:1 for what is not text (1.4.11).
TEXT = 4.5
NON_TEXT = 3.0


@dataclass(frozen=True)
class Pair:
    """One measured pair. `fg_alpha` composes the ink over the surface first (what
    the browser does with `text-x/70`); `bg_tint` composes the SURFACE as a tint
    of the ink over `--background` (the product's error notice)."""

    label: str
    fg: str
    bg: str
    minimum: float
    fg_alpha: float | None = None
    bg_tint: float | None = None


#: The pairs where a rule depends on the number. Chosen by hand, measured by code.
PAIRS: tuple[Pair, ...] = (
    Pair("`--foreground` sobre `--background` (tinta)", "foreground", "background", TEXT),
    Pair("`--muted-foreground` sobre `--background`", "muted-foreground", "background", TEXT),
    Pair(
        "`--muted-foreground` sobre `--muted` (hover, `<code>`)", "muted-foreground", "muted", TEXT
    ),
    Pair(
        "`--primary-foreground` sobre `--primary` (`.btn-primary`)",
        "primary-foreground",
        "primary",
        TEXT,
    ),
    Pair("`--foreground` sobre `--control` (`.btn-line`)", "foreground", "control", TEXT),
    Pair(
        "`--control-border` sobre `--background` (marco)", "control-border", "background", NON_TEXT
    ),
    Pair("`--control-border` sobre `--muted`", "control-border", "muted", NON_TEXT),
    Pair(
        "`--control-border` sobre `--control` (su relleno)", "control-border", "control", NON_TEXT
    ),
    Pair("`--destructive` sobre `--background`", "destructive", "background", TEXT),
    Pair("`--destructive` sobre su tinte `/5`", "destructive", "background", TEXT, bg_tint=0.05),
    Pair("`--warn` sobre `--background`", "warn", "background", TEXT),
    Pair("`--warn` sobre `--muted` (tierra del mapa)", "warn", "muted", TEXT),
    Pair("`--info` sobre `--background`", "info", "background", TEXT),
    Pair("`--info` sobre `--muted`", "info", "muted", TEXT),
    Pair("`--ok` sobre `--background`", "ok", "background", TEXT),
    # The three that SUSTAIN a prohibition: they are measured so the rule cannot
    # outlive its number. Written split (`/70` in the label, not the whole class)
    # so the textual contrast guards of the repo do not read them as a use.
    Pair(
        "PROHIBIDO: `--muted-foreground` al 70 % sobre `--background`",
        "muted-foreground",
        "background",
        TEXT,
        fg_alpha=0.70,
    ),
    Pair(
        "PROHIBIDO: `--destructive` sobre su tinte `/10`",
        "destructive",
        "background",
        TEXT,
        bg_tint=0.10,
    ),
    Pair("Marco viejo: `--input` sobre `--background`", "input", "background", NON_TEXT),
)

_BLOCK = r"^{selector} \{{(.*?)^\}}"
_DECL = re.compile(r"--([a-z0-9-]+):\s*oklch\(([^)]*)\)\s*;")


def read_tokens(css: str, selector: str) -> dict[str, Oklch]:
    """The `--token: oklch(...)` of one block, in declaration order.

    Regular expressions and not a CSS parser, as `test_brand.py` does: we write
    the file, and if it ever stops being flat this finds fewer tokens than the
    table needs and the checks below fail instead of guessing.
    """
    block = re.search(_BLOCK.format(selector=re.escape(selector)), css, re.S | re.M)
    if not block:
        raise SystemExit(f"No encuentro el bloque `{selector}` en {CSS.relative_to(ROOT)}.")
    out: dict[str, Oklch] = {}
    for name, values in _DECL.findall(block.group(1)):
        parts = values.replace("/", " ").split()
        luz, croma, tono = (float(p) for p in parts[:3])
        alfa = float(parts[3].rstrip("%")) / 100 if len(parts) > 3 else None
        out[name] = Oklch(luz, croma, tono, alfa)
    return out


def _num(value: float) -> str:
    return f"{value:g}"


def _written(token: Oklch) -> str:
    numbers = " ".join(_num(v) for v in (token.luz, token.croma, token.tono))
    if token.alfa is None:
        return f"`oklch({numbers})`"
    return f"`oklch({numbers} / {_num(token.alfa * 100)}%)`"


def _flat(token: Oklch, paper: Oklch) -> tuple[float, float, float]:
    """sRGB with any alpha flattened over the theme's `--background`."""
    rgb = a_rgb(token)
    if token.alfa is None:
        return rgb
    return componer(rgb, a_rgb(paper), token.alfa)


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{round(c * 255):02x}" for c in rgb)


def _comma(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def _excluded(name: str) -> bool:
    return any(name == p or name.startswith(p + "-") for p in EXCLUDED_PREFIXES)


def _ratio(pair: Pair, theme: dict[str, Oklch]) -> float:
    paper = theme["background"]
    fg = _flat(theme[pair.fg], paper)
    bg = _flat(theme[pair.bg], paper)
    if pair.bg_tint is not None:
        bg = componer(fg, bg, pair.bg_tint)
    if pair.fg_alpha is not None:
        fg = componer(fg, bg, pair.fg_alpha)
    return ratio_contraste(fg, bg)


def render(css: str | None = None) -> str:
    """The whole generated block, markers included."""
    text = CSS.read_text(encoding="utf-8") if css is None else css
    light = read_tokens(text, ":root")
    dark = read_tokens(text, ".dark")

    missing = sorted(set(light) ^ set(dark))
    if missing:
        raise SystemExit(f"Tokens declarados en un solo tema: {', '.join(missing)}.")
    for pair in PAIRS:
        for name in (pair.fg, pair.bg):
            if name not in light:
                raise SystemExit(f"PAIRS mide `--{name}`, que ya no está en global.css.")

    shown = [n for n in light if not _excluded(n)]
    hidden = [n for n in light if _excluded(n)]
    lines = [
        BEGIN,
        "",
        "| Token | Claro · oklch | Claro | Oscuro · oklch | Oscuro |",
        "|---|---|---|---|---|",
    ]
    for name in shown:
        lt, dk = light[name], dark[name]
        lhex = _hex(_flat(lt, light["background"])) + (" †" if lt.alfa is not None else "")
        dhex = _hex(_flat(dk, dark["background"])) + (" †" if dk.alfa is not None else "")
        lines.append(f"| `--{name}` | {_written(lt)} | `{lhex}` | {_written(dk)} | `{dhex}` |")
    lines += [
        "",
        "† Lleva alfa: el hexadecimal va aplanado sobre el `--background` de su tema.",
    ]
    for prefix, reason in EXCLUDED_PREFIXES.items():
        count = sum(1 for n in hidden if n == prefix or n.startswith(prefix + "-"))
        lines.append(f"Fuera de la tabla: `--{prefix}-*` ({count} tokens), {reason}.")
    lines += [
        "",
        "**Contrastes medidos** (WCAG 2.x sobre el sRGB de arriba; ✗ = por debajo del mínimo):",
        "",
        "| Par | Claro | Oscuro | Mínimo |",
        "|---|---|---|---|",
    ]
    for pair in PAIRS:
        cells = []
        for theme in (light, dark):
            ratio = _ratio(pair, theme)
            mark = "" if ratio >= pair.minimum else " ✗"
            cells.append(f"{_comma(ratio)}:1{mark}")
        lines.append(f"| {pair.label} | {cells[0]} | {cells[1]} | {_comma(pair.minimum)}:1 |")
    lines += ["", END]
    return "\n".join(lines)


#: The YAML front matter of `DESIGN.md` (the DESIGN.md format: tokens a machine
#: reads on top, rules a person reads below). Colours, families and the radius
#: scale are READ from `global.css`; the rest are the measures `DESIGN.md` writes
#: in prose (container widths, targets, the meta register), kept here so the two
#: halves of the file cannot drift. Token references use `{group.token}`.
FRONT_OPEN = "---\n"
FRONT_CLOSE = "\n---\n"

_FONT = re.compile(r"--font-(display|sans|mono):\s*'([^']+)'")
_WEIGHT = re.compile(r"--(display|text)-weight:\s*(\d+)\s*;")
_RADIUS = re.compile(r"^\s*--radius:\s*([0-9.]+)rem\s*;", re.M)
_RADIUS_STEP = re.compile(
    r"--radius-([a-z0-9]+):\s*(?:calc\(var\(--radius\)\s*\*\s*([0-9.]+)\)|var\(--radius\))\s*;"
)

#: Measures `DESIGN.md` states in prose (sections 3 and 4); one place, rendered.
TYPE_SCALE: tuple[tuple[str, dict[str, str]], ...] = (
    (
        "display-hero",
        {
            "fontFamily": "{fonts.display}",
            "fontWeight": "{weights.display}",
            "fontSize": "clamp(3rem, 8vw, 6rem)",
            "lineHeight": "0.95",
            "letterSpacing": "-0.025em",
        },
    ),
    (
        "display-section",
        {
            "fontFamily": "{fonts.display}",
            "fontWeight": "{weights.display}",
            "fontSize": "clamp(2.25rem, 5vw, 3.75rem)",
            "lineHeight": "1",
            "letterSpacing": "-0.025em",
        },
    ),
    (
        "body",
        {
            "fontFamily": "{fonts.sans}",
            "fontWeight": "{weights.text}",
            "fontSize": "1rem",
            "lineHeight": "1.5",
        },
    ),
    (
        "meta",
        {
            "fontFamily": "{fonts.mono}",
            "fontSize": "0.6875rem",
            "letterSpacing": "0.1em",
            "textTransform": "uppercase",
        },
    ),
    (
        "meta-xs",
        {
            "fontFamily": "{fonts.mono}",
            "fontSize": "0.55rem",
            "letterSpacing": "0.1em",
            "textTransform": "uppercase",
        },
    ),
    (
        "meta-2xs",
        {
            "fontFamily": "{fonts.mono}",
            "fontSize": "0.5rem",
            "letterSpacing": "0.1em",
            "textTransform": "uppercase",
        },
    ),
    ("data", {"fontFamily": "{fonts.mono}", "fontVariantNumeric": "tabular-nums"}),
)

LAYOUT: tuple[tuple[str, str], ...] = (
    ("container-marketing", "80rem"),
    ("container-studio", "1400px"),
    ("container-public", "1200px"),
    ("gutter", "1.5rem"),
    ("section-y", "4rem / 6rem / 8rem"),
    ("breakpoint-md", "768px"),
    ("breakpoint-lg", "1024px"),
    ("breakpoint-xl", "1280px"),
    ("audit-viewports", "375, 768, 1194x834, 1440"),
    ("target-action", "36px"),
    ("target-row", "32px"),
    ("target-coarse", "44px"),
)

COMPONENTS: tuple[tuple[str, dict[str, str]], ...] = (
    # Label of every studio action: mono, 0.75rem, uppercase, tracked (global.css .btn-*).
    (
        "button-label",
        {
            "fontFamily": "{fonts.mono}",
            "fontSize": "0.75rem",
            "letterSpacing": "0.08em",
            "textTransform": "uppercase",
        },
    ),
    (
        "button-primary",
        {
            "backgroundColor": "{colors.primary}",
            "textColor": "{colors.primary-foreground}",
            "rounded": "calc({rounded.base} - 2px)",
            "height": "{layout.target-action}",
            "rule": "one filled action per screen or major section",
        },
    ),
    (
        "button-line",
        {
            "backgroundColor": "{colors.control}",
            "borderColor": "{colors.control-border}",
            "textColor": "{colors.foreground}",
            "rounded": "calc({rounded.base} - 2px)",
            "height": "{layout.target-action}",
            "rule": "every other action: framed AND filled, never plain text",
        },
    ),
    (
        "button-row",
        {
            "backgroundColor": "transparent",
            "borderColor": "{colors.control-border}",
            "textColor": "{colors.foreground}",
            "rounded": "{rounded.sm}",
            "height": "{layout.target-row}",
            "rule": "an action that belongs to a row; 44px under pointer coarse",
        },
    ),
    (
        "button-danger",
        {
            "backgroundColor": "transparent",
            "borderColor": "{colors.destructive} at 45%",
            "textColor": "{colors.destructive}",
            "rounded": "calc({rounded.base} - 2px)",
            "rule": "never where the previous click landed",
        },
    ),
    (
        "button-quiet",
        {
            "textColor": "{colors.muted-foreground}",
            "rule": "only cancel, dismiss, withdraw, answer no",
        },
    ),
    (
        "card",
        {
            "backgroundColor": "{colors.card}",
            "borderColor": "{colors.border}",
            "rounded": "{rounded.lg}",
        },
    ),
    (
        "field",
        {
            "borderColor": "{colors.input}",
            "rounded": "{rounded.md}",
            "rule": "type=text + inputmode, never native validation",
        },
    ),
    ("chip", {"rounded": "{rounded.full}"}),
    ("focus-ring", {"width": "3px", "color": "{colors.ring}", "opacity": "0.5"}),
    (
        "notice-error",
        {
            "textColor": "{colors.destructive}",
            "backgroundColor": "{colors.destructive} at 5%",
            "rule": "never /10 behind destructive text",
        },
    ),
    (
        "plan-notice",
        {
            "borderColor": "{colors.border}",
            "textColor": "{colors.muted-foreground}",
            "rule": "grey hairline, no fill, never destructive",
        },
    ),
)


def _yaml_value(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_front_matter(css: str | None = None) -> str:
    """The whole YAML front matter, `---` lines included."""
    text = CSS.read_text(encoding="utf-8") if css is None else css
    light = read_tokens(text, ":root")
    dark = read_tokens(text, ".dark")
    fonts = dict(_FONT.findall(text))
    weights = dict(_WEIGHT.findall(text))
    base = _RADIUS.search(text)
    if not base or set(fonts) != {"display", "sans", "mono"} or set(weights) != {"display", "text"}:
        raise SystemExit("No encuentro las familias, los pesos o el radio en global.css.")
    radius = float(base.group(1))
    steps = {
        name: radius * float(mult) if mult else radius for name, mult in _RADIUS_STEP.findall(text)
    }
    if not steps:
        raise SystemExit("No encuentro la escala de radios en global.css.")

    shown = [n for n in light if not _excluded(n)]
    lines = [
        "# GENERADO por scripts/gen_design_tokens.py desde apps/web/src/styles/global.css.",
        "# No se edita a mano: cambia global.css y regenera. Las REGLAS de debajo sí.",
        "version: alpha",
        "name: Aerset",
        "description: >-",
        "  Consola de operaciones de vuelo para creadores de audiovisual aéreo: neutros",
        "  oklch que se invierten con el tema, un único color cálido (destructive) para",
        "  lo que impide volar, display Space Grotesk 600, registro meta en mono versal.",
        "  Tailwind v4 + shadcn (radix-nova) + shadcnblocks pro. Los colores van por ROL.",
        "colors:",
    ]
    lines += [f"  {n}: {_yaml_value(_hex(_flat(light[n], light['background'])))}" for n in shown]
    lines += ["themes:", "  dark:", "    selector: .dark", "    colors:"]
    lines += [f"      {n}: {_yaml_value(_hex(_flat(dark[n], dark['background'])))}" for n in shown]
    lines += ["fonts:"]
    lines += [f"  {k}: {_yaml_value(fonts[k])}" for k in ("display", "sans", "mono")]
    lines += ["weights:"]
    lines += [f"  {k}: {weights[k]}" for k in ("display", "text")]
    lines += ["typography:"]
    for name, props in TYPE_SCALE:
        lines.append(f"  {name}:")
        lines += [f"    {k}: {_yaml_value(v)}" for k, v in props.items()]
    lines += ["rounded:", f"  base: {_yaml_value(_num(radius) + 'rem')}"]
    lines += [f"  {k}: {_yaml_value(_num(round(v, 4)) + 'rem')}" for k, v in steps.items()]
    lines += ['  full: "9999px"', "layout:"]
    lines += [f"  {k}: {_yaml_value(v)}" for k, v in LAYOUT]
    lines += ["components:"]
    for name, props in COMPONENTS:
        lines.append(f"  {name}:")
        lines += [f"    {k}: {_yaml_value(v)}" for k, v in props.items()]
    return FRONT_OPEN + "\n".join(lines) + FRONT_CLOSE


def splice_front(document: str, front: str) -> str:
    """Replace the leading front matter of `document` (or put it on top)."""
    if document.startswith(FRONT_OPEN):
        end = document.find(FRONT_CLOSE, len(FRONT_OPEN))
        if end == -1:
            raise SystemExit(f"{TARGET.name} abre una cabecera YAML que no cierra.")
        return front + document[end + len(FRONT_CLOSE) :]
    return front + document


def splice(document: str, block: str) -> str:
    """Replace the generated block of `document`; the markers must be there once."""
    if document.count(BEGIN) != 1 or document.count(END) != 1:
        raise SystemExit(
            f"{TARGET.name} tiene que llevar UNA vez cada marcador del bloque de tokens."
        )
    head, rest = document.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    return head + block + tail


def main() -> int:
    document = TARGET.read_text(encoding="utf-8")
    fresh = splice_front(splice(document, render()), render_front_matter())
    if "--check" in sys.argv[1:]:
        if fresh != document:
            print(
                "La tabla de tokens de DESIGN.md no coincide con global.css.\n"
                "Regenera con: uv run python scripts/gen_design_tokens.py",
                file=sys.stderr,
            )
            return 1
        return 0
    TARGET.write_text(fresh, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
