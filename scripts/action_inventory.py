#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inventory of the ACTION HIERARCHY of `apps/web`, and the guard that keeps it.

Written for wave 69 (the owner's verdict: «los botones o acciones se confunden
muchas veces con el mismo texto … todo lo que sea una acción hacia algo tendría
que destacar un poco más»). It is a TOOL for the next audit, not a one-off: run
it before touching a screen and after, and paste the two tables.

    uv run python scripts/action_inventory.py            # the table
    uv run python scripts/action_inventory.py --check    # the guard (exit 1)
    uv run python scripts/action_inventory.py --json     # machine-readable

WHAT IT COUNTS, per page (the page plus every component it mounts, resolved
transitively through the import graph inside `apps/web/src`):

    prim      the filled action the screen exists for
    line      framed secondary
    row       the quieter framed action that belongs to a ROW of a list
    dang      destructive
    quiet     text only — reserved for cancel / discard / «no» answers
    bare-a    an `<a>` styled underline-only that carries an ACTION VERB or a
              glyph (→ ↗ ↓) — i.e. an action wearing the clothes of prose
    bare-ctl  a `<button>` (or an `<a>` acting as one) with no frame at all

**The four levels are written TWO ways in this tree and both are counted**: the
`.btn-*` classes of `global.css` and `studioButtonVariants(...)` of
`@/components/ui/button-studio`, which is the same pixels in component form. A
count that saw only the classes reported `/studio/volar` — written entirely in
the second spelling — as a screen with no actions at all.

The SHELL is not counted per page (`layouts/**`, `components/layout/**`,
`components/ui/**`): the navbar, the account menu and the footer are mounted by
all 94 pages, so counting them adds the same six controls to every row and the
table stops discriminating, which is the one thing it exists to do.

HOW «ACTION» IS DECIDED, and where the heuristic is blind
---------------------------------------------------------
The copy of this product does not live in the markup: it lives in
`src/lib/i18n/{es,en}.ts` and reaches a template as `{copy.some.key}`. So the
inner text of an element is resolved in two steps — a literal is read as it is,
and a `{copy.a.b.c}` is looked up by its LEAF NAME (`c`) in a flattened map
built from `es.ts`. Leaf names collide across the catalogue (there are several
`edit`), which is fine for an inventory and is why `--check` never decides
anything on that alone.

Blind spots, written because a guard that hides them is a guard nobody trusts:

  * **a class held in a `const`** (`className={button}`, which is how three of
    the replay islands are written) is read as the identifier, not its value, so
    those controls look unframed and are not;
  * copy composed at runtime (`` `${a} ${b}` ``) is not resolved;
  * a control drawn by a React island from a prop is counted where the class
    literal is, i.e. in the island and not in the page that passes the prop;
  * `class:list={[...]}` is read as text, so a conditional frame counts as a
    frame;
  * the signal is TEXTUAL, so two branches of a ternary look like two controls
    even though only one is ever rendered. That is what the entries of
    `TWO_PRIMARIES_WITH_REASON` are for;
  * a CITATION is not an action, and the two are told apart the way DESIGN.md
    says: a citation is INLINE in a sentence (there are words around it on the
    same line) and names a document; an action STANDS ALONE and opens with a
    verb. `--check` only accuses anchors that stand alone.

WHAT `--check` FAILS ON (kept deliberately conservative)

  1. a studio page with an `<a href="https://…">` that stands alone inside a
     `<p>` and carries an action verb, without `.btn-line`;
  2. more than one filled action inside a single `<section>` — with a nested
     `<ActionPanel>` counted as a section of its own, because it renders one:
     «the screen's action plus the form it opens» is the shape of fourteen
     screens and is not two filled buttons side by side.

Wave 75 added the two the owner's SECOND verdict names («es todo tan minimalista
que parece todo texto plano sin acciones»), and both are about the RESTING state
— which is the half wave 69 never measured:

  3. a `<Button>` of the marketing kit that NAVIGATES (it carries an `href`, or
     wraps one through `asChild`) wearing `variant="ghost"` or `variant="link"`
     with no frame of its own. Read the kit: `ghost` is
     `border-[1.5px] border-transparent`, i.e. a word, and `link` is an
     underline. Five secondary calls to action on the public pages were written
     that way, plus the unchosen half of the billing-period switch;
  4. an `<a href>` or a `<button>` painted `text-muted-foreground` with no frame
     — a control wearing the exact ink of the prose around it. The legitimate
     shape of that level exists and has a NAME: `studioButtonVariants({
     variant: 'quiet' })`, which `has_frame` recognises, so the fix is to say
     which level it is instead of hand-rolling the paint. An anchor that sits
     INSIDE a sentence is left alone by the same criterion as (1): prose on
     either side means citation, not action.

Wave 78 added the fifth, and it is the one that catches what the other four
cannot see, because it is not about what the source SAYS but about what the
server WRITES:

  5. a `<Button asChild>` inside an `.astro`. The kit honours `asChild` only in
     the branch that has no Meridian theme (`ghost`, `link`), where it mounts
     radix's `Slot.Root`; and children coming from an `.astro` are never React
     elements, so `Slot` has nobody to clone the class onto and the server
     writes a BARE `<a>`. The other variants take the Meridian branch, which
     ignored `asChild` until wave 79 and wrapped the link in its own `<button>` —
     an interactive element inside another one, two tab stops for one action.
     **A `client:` directive does not save either half**, measured: the server
     render is un-hydrated by definition and after hydration the child is still
     not a React element, so `/`'s closing secondary CTA was served —and stayed—
     as `<astro-slot><a href="/precios">Ver precios</a></astro-slot>`.

     **Wave 79 made `MeridianButton` honour `asChild` and this signal stayed**,
     because the kit's fix cannot reach an `.astro`: what `Slot` gets to clone
     onto is the `StaticHtml` wrapper `@astrojs/react` puts around the slotted
     markup, which ignores props, so honouring `asChild` turns the nested anchor
     into a BARE one — the wave-69 anti-pattern, strictly worse. The shapes that
     work are `components/MeridianAction.astro`, which writes the kit's classes
     onto a real anchor with no React at all, and `components/MeridianAction.tsx`
     when the action has to keep its shader ring: that one takes the destination
     and the label as PROPS, because props cross the island boundary and children
     do not.

     This signal is the reason the wave-75 fix took three years of guard to be
     believed: the frame was in the source, `--check` read the source, and the
     screen never got it. The other half of it reads the BUILT HTML and lives in
     `apps/web/src/components/action-frames.test.ts` — a source guard cannot see
     an output failure, so there are two.

Wave 80 added the sixth, and it is the only one that is not about how a control
is PAINTED but about what happens when it is pressed:

  6. a danger control inside a `<form method="POST">` whose `intent` names a
     handler branch that calls `api.del()`, with no second step around it. The
     four shapes that count as a second step are the four this tree actually
     uses — a `<details>`, an `<ActionPanel>` (which cannot be reached without
     its `?<id>=` in the URL), a `Cancelar` inside the same row, or a native
     `confirm()` on the control — and nothing else, because a signal that
     accepted «a warning somewhere nearby» would pass everything.

     **Measured against HEAD before wave 80's fixes, it caught five of the six
     deletions `borrado-dossier.md` §6.3 had found by hand**: the repair part,
     the checklist point, the flight operator, a spot's photograph and its
     route. The sixth — removing a crew assignment — it did NOT catch, and that
     is this signal's written blind spot: that button was painted `row`, the
     level of «Editar», so a signal that only looks at danger controls cannot
     see it. **A deletion wearing the wrong level is invisible here by
     construction**, and what catches that is the `dang` column of the table and
     a pair of eyes, not this.

     The native `confirm()` is accepted on purpose even though `DESIGN.md`
     argues against it: this signal asks whether anybody is asked at all, and
     the argument about HOW belongs to the levels. Three controls of the studio
     still confirm that way (`normativa`'s two and `localizaciones`'s area) and
     turning this signal into an argument about them would mean firing it on
     screens that do stop and ask.

The six lists of written exceptions below carry a REASON each, and
`packages/shared-domain/tests/test_action_hierarchy.py` removes them one at a
time and fails on any that no longer protects anything — so they empty
themselves instead of sitting there for ever. That same file fires every signal
on purpose, in both directions, so none can pass vacuously.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "apps" / "web" / "src"
PAGES = WEB / "pages"

# ── Written exceptions ──────────────────────────────────────────────────────
# Each entry says WHY. Both lists may only shrink; `test_action_hierarchy.py`
# fails on an entry that no longer protects anything.

INLINE_LINK_WITH_REASON: dict[str, str] = {}
"""Studio pages allowed to keep a bare external link that reads as an action."""

TWO_PRIMARIES_WITH_REASON: dict[str, str] = {
    "pages/dev/tokens.astro": (
        "the token bench, dev-only and 404 in a PROD build. Its whole job is "
        "showing the four levels of the hierarchy side by side, so counting them "
        "against the rule is counting the ruler."
    ),
    "pages/studio/bolsa/anuncios/[id].astro": (
        "the two pairs it holds are the two branches of a ternary — «publicar» "
        "against the confirmation that replaces it, and «aceptar» against its "
        "form — so only one of each pair is ever rendered. The signal is TEXTUAL "
        "and cannot see that; this entry is where that blind spot is written."
    ),
}
"""Files allowed to draw two filled actions inside one `<section>`."""

GHOST_NAV_WITH_REASON: dict[str, str] = {}
"""Files allowed to navigate with an UNFRAMED `variant="ghost"` / `"link"`.

**Empty, and the emptiness is the statement.** `/dev/tokens` looked like the
obvious entry — it shows the marketing kit's five variants side by side, `link`
and `ghost` included — and it is not one: its bench buttons carry no `href` and
wrap no anchor, so they are not NAVIGATION and the signal already leaves them
alone. Written as an exception it would have excused nothing, which is what
`test_every_exception_still_protects_something` removes entries for.
"""

ASCHILD_IN_ASTRO_WITH_REASON: dict[str, str] = {}
"""`.astro` files allowed to keep a `<Button asChild>`.

**Empty since wave 79, and the emptiness is the point.** It held TWO entries —
`sections/home/CtaFinal.astro`'s primary and `sections/home/Comunidad.astro`'s —
and both excused the SAME defect, which was the kit's and not the call site's:
the Meridian branch ignored `asChild` and nested the anchor inside a `<button>`
of its own. They were written down instead of fixed because fixing them at the
call site cost the shader ring while the eight `.tsx` call sites with the
identical defect kept theirs, and a page with one ringed CTA and one bare is
worse than a page with two that share a bug.

Wave 79 made `MeridianButton` honour `asChild`, which settled the eight `.tsx`
sites outright, and both entries went — because the fix does NOT reach an
`.astro`: `@astrojs/react` hands the island a `StaticHtml` wrapper instead of the
anchor, so radix's `Slot` clones the class onto a component that ignores it and
the server writes a BARE `<a>`. So an `asChild` in an `.astro` is still wrong,
and now it is wrong with no excuse available: the ringless form is
`components/MeridianAction.astro` and the ringed one is
`components/MeridianAction.tsx`, which takes the destination and the label as
PROPS because props cross the boundary and children do not.
"""

MUTED_PRESSABLE_WITH_REASON: dict[str, str] = {
    "pages/studio/ajustes/index.astro": (
        "the «escríbenos» of the plan list is the other branch of a ternary "
        "whose first branch is a `<span>` of prose, so on screen it reads as the "
        "tail of the sentence in its `<li>` rather than as a control — and the "
        "page it lives on is being rewritten in this same wave. It is the one "
        "entry of this list and it is meant to go: the day that anchor takes a "
        "level, the test below deletes the entry for whoever forgets."
    ),
}
"""Files allowed to keep a pressable painted with `text-muted-foreground`."""

UNCONFIRMED_DELETE_WITH_REASON: dict[str, str] = {}
"""Studio pages allowed to DELETE from a danger control in one press.

**Empty, and the emptiness is the whole of wave 80's screen half.** The five
that would have been written here were fixed instead (`borrado-dossier.md`
§6.3): the repair part, the checklist point, the flight operator, a spot's
photograph and its route. There is no shape of deletion in this product that
earns an exception — what earns one is a deletion that is not a deletion, and
that has a different level to wear.
"""

# ── The vocabulary of an ACTION ─────────────────────────────────────────────

GLYPHS = "→↗↓"

VERBS = {
    # es
    "abrir",
    "abre",
    "ver",
    "editar",
    "edita",
    "descargar",
    "descarga",
    "ir",
    "llegar",
    "crear",
    "crea",
    "añadir",
    "anadir",
    "subir",
    "sube",
    "publicar",
    "publica",
    "enviar",
    "envia",
    "guardar",
    "guarda",
    "generar",
    "genera",
    "volver",
    "vuelve",
    "entrar",
    "entra",
    "gestionar",
    "gestiona",
    "invitar",
    "invita",
    "cambiar",
    "cambia",
    "marcar",
    "marca",
    "revisar",
    "revisa",
    "consultar",
    "consulta",
    "comprobar",
    "comprueba",
    "importar",
    "importa",
    "exportar",
    "exporta",
    "reproducir",
    "analizar",
    "analiza",
    "planificar",
    "buscar",
    "busca",
    "elegir",
    "elige",
    "seleccionar",
    "empezar",
    "empieza",
    "continuar",
    "continua",
    "contactar",
    "escribir",
    "escribe",
    "solicitar",
    "pedir",
    "pide",
    "calcular",
    "calcula",
    "conectar",
    "conecta",
    "instalar",
    "instala",
    "copiar",
    "copia",
    "compartir",
    "comparte",
    "recargar",
    "recarga",
    "actualizar",
    "actualiza",
    "retirar",
    "retira",
    "borrar",
    "borra",
    "cancelar",
    "cancela",
    "salir",
    "sal",
    "cerrar",
    "cierra",
    "apuntarme",
    "apuntarse",
    "probar",
    "prueba",
    "mirar",
    "mira",
    "leer",
    "lee",
    "rellenar",
    "rellena",
    "asignar",
    "asigna",
    "verificar",
    "verifica",
    "aceptar",
    "acepta",
    "rechazar",
    "rechaza",
    "postularme",
    "postularse",
    "grabar",
    "graba",
    "anotar",
    "anota",
    "corregir",
    "corrige",
    "duplicar",
    "hazte",
    "empezamos",
    "hablemos",
    "mandar",
    "manda",
    # en
    "open",
    "view",
    "edit",
    "download",
    "go",
    "get",
    "create",
    "add",
    "upload",
    "publish",
    "send",
    "save",
    "generate",
    "back",
    "manage",
    "invite",
    "change",
    "check",
    "import",
    "export",
    "replay",
    "analyse",
    "analyze",
    "start",
    "continue",
    "contact",
    "write",
    "request",
    "connect",
    "install",
    "copy",
    "share",
    "refresh",
    "update",
    "withdraw",
    "delete",
    "cancel",
    "sign",
    "log",
    "see",
    "read",
    "browse",
    "explore",
    "book",
    "apply",
    "directions",
    "assign",
    "verify",
    "accept",
    "reject",
    "record",
    "fix",
}

BTN_CLASSES = ("btn-primary", "btn-line", "btn-row", "btn-danger", "btn-access")
"""`btn-access` is the access panel's own filled button (`layouts/Access.astro`).

It is a fifth NAME and not a fifth level: white on the dark access screen, i.e.
that register's primary. It is listed here so the sign-in buttons are not
reported as bare text, and `count_levels` counts it as a primary.
"""


# ── A very small, quote-aware scanner ───────────────────────────────────────


def strip_comments(src: str, *, keep_line_comments: bool) -> str:
    """Blank out comments without ever eating a glob.

    Same criterion as `packages/shared-domain/tests/test_comment_stripping.py`
    (which this script deliberately does NOT import — a `scripts/` tool has to
    run with the standard library alone): a `/*` opens a comment only in code
    state and only when it is not glued to a path character, because nobody
    writes `x/* comment */` and everybody writes `/v1/spots/me/*`.
    """
    out: list[str] = []
    i, n = 0, len(src)
    quote: str | None = None
    while i < n:
        ch = src[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "'\"`":
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            prev = src[i - 1] if i else ""
            if prev and (prev.isalnum() or prev in "_-./~:"):
                out.append(ch)
                i += 1
                continue
            end = src.find("*/", i + 2)
            if end == -1:  # not a comment: an unterminated block is left visible
                out.append(ch)
                i += 1
                continue
            # Blanked, but the NEWLINES survive: this tool reports line numbers,
            # and a comment collapsed to spaces shifts every line after it.
            out.append("".join(c if c == "\n" else " " for c in src[i : end + 2]))
            i = end + 2
            continue
        if keep_line_comments is False and ch == "/" and i + 1 < n and src[i + 1] == "/":
            end = src.find("\n", i)
            end = n if end == -1 else end
            out.append(" " * (end - i))
            i = end
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _end_of_open_tag(src: str, start: int) -> int:
    """Index just past the `>` that closes the open tag starting at `start`."""
    i, n = start, len(src)
    quote: str | None = None
    depth = 0
    while i < n:
        ch = src[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "'\"`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == ">" and depth <= 0:
            return i + 1
        i += 1
    return n


@dataclass
class Element:
    tag: str
    attrs: str
    inner: str
    start: int
    end: int
    self_closing: bool


def elements(src: str, tag: str) -> list[Element]:
    """Every `<tag …>…</tag>` in `src`, nesting-aware."""
    found: list[Element] = []
    # CASE-SENSITIVE, and that is load-bearing: JSX components are capitalised
    # and HTML elements are not, so an ignore-case `<button` also matches
    # `<Button asChild>` — the marketing kit's wrapper — and every CTA of the
    # home page came out counted as an unframed control.
    pattern = re.compile(rf"<{tag}(?=[\s/>])")
    for m in pattern.finditer(src):
        open_end = _end_of_open_tag(src, m.start())
        attrs = src[m.end() : open_end - 1]
        if attrs.rstrip().endswith("/"):
            found.append(Element(tag, attrs, "", m.start(), open_end, True))
            continue
        depth = 1
        i = open_end
        inner_end = len(src)
        end = len(src)
        opener = re.compile(rf"<{tag}(?=[\s/>])")
        closer = re.compile(rf"</{tag}\s*>")
        while i < len(src) and depth:
            nc = closer.search(src, i)
            if not nc:
                break
            no = opener.search(src, i)
            if no and no.start() < nc.start():
                depth += 1
                i = _end_of_open_tag(src, no.start())
                continue
            depth -= 1
            if depth == 0:
                inner_end, end = nc.start(), nc.end()
            i = nc.end()
        found.append(Element(tag, attrs, src[open_end:inner_end], m.start(), end, False))
    return found


# ── The i18n catalogue, flattened by leaf name ──────────────────────────────

_LEAF = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(['\"])(.*?)\2\s*,?\s*$")
_LEAF_WRAPPED = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*$")


def catalogue() -> dict[str, list[str]]:
    """leaf name → every literal string the Spanish catalogue gives it."""
    out: dict[str, list[str]] = {}
    path = WEB / "lib" / "i18n" / "es.ts"
    if not path.exists():
        return out
    lines = path.read_text(encoding="utf-8").splitlines()
    for n, line in enumerate(lines):
        m = _LEAF.match(line)
        if m:
            out.setdefault(m.group(1), []).append(m.group(3))
            continue
        w = _LEAF_WRAPPED.match(line)
        if w and n + 1 < len(lines):
            nxt = lines[n + 1].strip()
            q = re.match(r"^(['\"])(.*?)\1\s*,?$", nxt)
            if q:
                out.setdefault(w.group(1), []).append(q.group(2))
    return out


CATALOGUE = catalogue()

_COPY_REF = re.compile(
    r"\{[^{}]*?\b(?:copy|c|t|texto|copia)\.((?:[A-Za-z0-9_]+\.)*)([A-Za-z0-9_]+)"
)


def resolve_text(inner: str) -> str:
    """The words a human would read inside an element, best effort."""
    words = [re.sub(r"<[^>]*>", " ", inner)]
    for m in _COPY_REF.finditer(inner):
        words.extend(CATALOGUE.get(m.group(2), []))
    text = " ".join(words)
    text = re.sub(r"\{[^{}]*\}", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def is_action(text: str) -> bool:
    if any(g in text for g in GLYPHS):
        return True
    tokens = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", text.lower())
    return any(tok in VERBS for tok in tokens[:4])


_CLASS_START = re.compile(r"""class(?::list)?(?:Name)?\s*=\s*""", re.IGNORECASE)


def class_values(src: str) -> list[str]:
    """Every `class` / `className` / `class:list` VALUE in `src`, verbatim.

    The `{…}` form is scanned with a brace counter and never with a regex: this
    tree writes `` class={`mt-4 ${studioButtonVariants({ variant: 'row' })}`} ``,
    which is three levels of nesting, and a one-level pattern reports those
    controls as having no frame at all — the opposite of the truth.
    """
    out: list[str] = []
    for m in _CLASS_START.finditer(src):
        i = m.end()
        if i >= len(src):
            continue
        ch = src[i]
        if ch in "\"'":
            end = src.find(ch, i + 1)
            out.append(src[i + 1 : end if end != -1 else len(src)])
        elif ch == "{":
            depth, j = 0, i
            while j < len(src):
                if src[j] == "{":
                    depth += 1
                elif src[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            out.append(src[i + 1 : j])
    return out


def classes_of(attrs: str) -> str:
    return " ".join(class_values(attrs))


# The SAME four levels are written two ways in this tree, and both have to be
# counted or the table lies: the `.btn-*` classes of `global.css` and
# `studioButtonVariants(...)` of `@/components/ui/button-studio`, which is the
# component form of exactly the same pixels (see its header). A count that only
# saw the classes reported `/studio/volar` as a screen with no primary action.
_VARIANT = re.compile(
    r"studioButtonVariants\(\s*(?:(\))|\{\s*variant:\s*'([a-zA-Z]+)')?",
)
"""`studioButtonVariants(…)`, in the three forms this tree writes.

Group 1 matches the EMPTY call —which is the primary, by `defaultVariants`— and
group 2 the literal variant. **Anything else is a variant chosen at runtime**
(`{ variant: annual ? 'row' : 'outline' }`) and is counted as a framed secondary,
never as a primary: reading «no literal» as «default» is what made `/studio/ajustes`
report two filled actions in the section where it has none.
"""
_ACTION_BUTTON = re.compile(r"<(?:ActionButton|EmptyState)\b((?:[^<>]|\{[^{}]*\})*?)/?>", re.DOTALL)

LEVEL_OF_VARIANT = {
    "default": "primary",
    "outline": "line",
    "row": "row",
    "rowDanger": "row",
    "danger": "danger",
    "quiet": "quiet",
}


def _level_of(m: re.Match[str]) -> str:
    if m.group(1):  # studioButtonVariants()
        return "primary"
    return LEVEL_OF_VARIANT.get(m.group(2) or "", "line")


def count_levels(src: str) -> dict[str, int]:
    """The four levels plus `quiet`, counted over BOTH spellings.

    A class name written in PROSE does not count — `/dev/tokens` explains the kit
    with `<code>.btn-primary</code>` — so the classes are read out of `class`
    attributes and never off the raw text.
    """
    out = {"primary": 0, "line": 0, "row": 0, "danger": 0, "quiet": 0}
    for cls in class_values(src):
        if "btn-primary" in cls or "btn-access" in cls:
            out["primary"] += 1
        if "btn-line" in cls:
            out["line"] += 1
        if "btn-row" in cls:
            out["row"] += 1
        if "btn-danger" in cls:
            out["danger"] += 1
    # One CALL of `studioButtonVariants` is one control, whether it sits inside
    # a `class` attribute or in a `const` above the markup. A const reused twice
    # therefore counts once; it is an inventory, and the alternative is
    # resolving identifiers.
    for m in _VARIANT.finditer(src):
        out[_level_of(m)] += 1
    for m in _ACTION_BUTTON.finditer(src):
        out["primary" if re.search(r"\bprimary\b", m.group(1)) else "line"] += 1
    return out


def has_frame(cls: str) -> bool:
    """Whether this control is drawn as a control at all.

    `studioButtonVariants` counts because it IS the frame in component form —
    including inside a template literal (`` class={`mt-4 ${studioButtonVariants(
    …)}`} ``), which is how half the studio writes it and which a `class`
    attribute reads as one opaque string.
    """
    return any(b in cls for b in BTN_CLASSES) or "studioButtonVariants" in cls or "border" in cls


# ── The import graph ────────────────────────────────────────────────────────

_IMPORT = re.compile(r"""(?:import\s[^'";]*?from\s*|import\s*)['"]([^'"]+)['"]""")


def resolve_import(spec: str, origin: Path) -> Path | None:
    if spec.startswith("@/"):
        base = WEB / spec[2:]
    elif spec.startswith("."):
        base = (origin.parent / spec).resolve()
    else:
        return None
    readable = {".astro", ".tsx", ".ts", ".jsx", ".js", ".mjs"}
    for cand in (
        base,
        *(base.with_suffix(s) for s in (".astro", ".tsx", ".ts", ".jsx", ".js")),
        base / "index.astro",
        base / "index.tsx",
        base / "index.ts",
    ):
        if cand.is_file() and cand.suffix in readable:
            return cand
    return None


CHROME = ("layouts/", "components/layout/", "components/ui/")
"""Not counted per page: the shell every screen wears, and the vendored kit.

The navbar, the account menu and the footer are mounted by all 94 pages, so
counting them per page adds the same six controls to every row and the table
stops discriminating — which is the one thing it exists to do. `components/ui/**`
is vendored from the Meridian template and its fix is never editing the file.
"""


def is_chrome(path: Path) -> bool:
    r = rel(path)
    return any(r.startswith(c) for c in CHROME)


def graph(page: Path, limit: int = 8) -> list[Path]:
    """The page plus every non-chrome file inside `apps/web/src` it mounts."""
    seen: dict[Path, None] = {page: None}
    frontier = [(page, 0)]
    while frontier:
        cur, depth = frontier.pop()
        if depth >= limit:
            continue
        try:
            src = cur.read_text(encoding="utf-8")
        except OSError:
            continue
        for m in _IMPORT.finditer(src):
            target = resolve_import(m.group(1), cur)
            if target and target not in seen and WEB in target.parents and not is_chrome(target):
                seen[target] = None
                frontier.append((target, depth + 1))
    return list(seen)


# ── Counting ────────────────────────────────────────────────────────────────


@dataclass
class Counts:
    primary: int = 0
    line: int = 0
    row: int = 0
    danger: int = 0
    quiet: int = 0
    bare_a: int = 0
    bare_ctl: int = 0

    def add(self, other: Counts) -> None:
        for f in ("primary", "line", "row", "danger", "quiet", "bare_a", "bare_ctl"):
            setattr(self, f, getattr(self, f) + getattr(other, f))

    @property
    def actions(self) -> int:
        return self.primary + self.line + self.row + self.danger + self.bare_a + self.bare_ctl


def count_file(path: Path) -> Counts:
    raw = path.read_text(encoding="utf-8")
    src = strip_comments(raw, keep_line_comments=path.suffix == ".astro")
    c = Counts(**count_levels(src))
    for tag in ("a", "button"):
        for el in elements(src, tag):
            cls = classes_of(el.attrs)
            # Marketing wraps its CTAs as `<Button asChild><a …/></Button>`, so
            # the anchor carries no class of its own and the frame comes from the
            # parent. Counting those as unframed reported the home page's two
            # calls to action as bare text, which is the opposite of the truth.
            if "asChild" in src[max(0, el.start - 160) : el.start]:
                continue
            text = resolve_text(el.inner)
            if not is_action(text):
                continue
            if tag == "a" and "underline" in cls and not has_frame(cls):
                c.bare_a += 1
            elif not has_frame(cls):
                c.bare_ctl += 1
    return c


def rel(p: Path) -> str:
    return str(p.relative_to(WEB))


def inventory() -> dict[str, Counts]:
    out: dict[str, Counts] = {}
    for page in sorted(PAGES.rglob("*.astro")):
        total = Counts()
        for f in graph(page):
            total.add(count_file(f))
        out[rel(page)] = total
    return out


# ── The two signals of `--check` ────────────────────────────────────────────


def sections_of(src: str) -> list[str]:
    """Every `<section>` of a file, with the nested `ActionPanel`s taken out.

    `ActionPanel.astro` renders a `<section id={id}>` of its own — it is a
    landmark with a name — so its submit button is NOT a second filled action of
    the section the panel happens to be written inside. Blanking it out and
    counting it separately is what tells «the screen's action plus the form it
    opens» (correct, and the shape of fourteen screens) apart from «two filled
    buttons side by side» (a screen that has not decided).
    """
    panels = elements(src, "ActionPanel")
    blanked = list(src)
    for p in panels:
        for i in range(p.start, p.end):
            if blanked[i] != "\n":
                blanked[i] = " "
    outer = "".join(blanked)
    return [s.inner for s in elements(outer, "section")] + [p.inner for p in panels]


def _standalone(inner_of_p: str, anchor: Element) -> bool:
    """True when the anchor is the whole of its paragraph, i.e. an ACTION.

    A CITATION sits inside a sentence: there are words on both sides of it. A
    `{copy.something}` sibling COUNTS as prose and is not stripped — it is the
    normal way a sentence is written in this tree, and stripping it turned every
    citation into an accusation.
    """
    before = re.sub(r"<[^>]*>|\s", "", inner_of_p[: anchor.start])
    after = re.sub(r"<[^>]*>|\s", "", inner_of_p[anchor.end :])
    return len(before) + len(after) <= 2


MUTED_INK = "text-muted-foreground"
"""The paint of the PROSE. A control wearing it is a control nobody can see.

It is the measurement `DESIGN.md` already carried and wave 69 read as a note
instead of as a finding: `--muted-foreground` is the ink of most of the copy in
the product, so an action painted with it and framed with nothing is, pixel for
pixel, the sentence beside it.
"""

_GHOST_OR_LINK = re.compile(r"""['"](?:link|ghost)['"]""")
"""`variant` of the marketing kit that draws NO resting frame.

Searched over the attributes of a `<Button …>` open tag and never over the raw
file, which is what keeps a `//` comment naming the variant from being reported
as a control. It deliberately matches the RUNTIME form too
(`variant={annual ? 'ghost' : 'default'}`): the unchosen half of the billing
switch was a ghost, and a switch whose other option is invisible is the shape
this signal exists for.
"""


_ASCHILD = re.compile(r"\basChild\b")
"""The kit's prop that says «render my child instead of a `<button>`».

Searched over the attributes of a `<Button …>` open tag, like `_GHOST_OR_LINK`
and for the same reason: a comment naming the prop is not a control.
"""

_CLIENT_DIRECTIVE = re.compile(r"\bclient:[a-z]+\b")
"""Astro's hydration directive, reported in the finding and never an excuse.

Wave 77 read the failure as «only without a `client:`». Measured on the served
build, `client:visible` fails the same way: the server render is un-hydrated by
definition, and after hydration the child is still the same non-React node.
"""


# ── Signal 6: a deletion that happens on the first press ────────────────────

_API_DELETE = re.compile(r"\bapi\.del\(")
_INTENT_BRANCH = re.compile(r"intent\s*===\s*'([^']+)'")
_FORM_INTENT = re.compile(r'name="intent"\s+value="([^"]+)"')
_NATIVE_CONFIRM = re.compile(r"\bconfirm\(")
_DANGER_LEVEL = re.compile(r"btn-danger|btn-row-danger|variant:\s*'(?:danger|rowDanger)'")
_CANCEL_WORD = re.compile(r"\b(cancelar|cancel|dejarlo|volver)\b", re.IGNORECASE)

#: The tags a row of this studio is built out of. Used to find the SMALLEST
#: element that contains a destructive form, which is the «sibling» an in-place
#: confirmation puts its `Cancelar` in.
_ROW_TAGS = ("li", "td", "figure", "span", "p", "article", "div")


def _deleting_intents(src: str) -> set[str]:
    """The `intent` values whose handler branch calls `api.del(`.

    Read backwards from each `api.del(` to the nearest `intent === '…'` above
    it, which is how every POST handler in this tree is written. It is a
    heuristic and it is a conservative one: a branch this cannot attribute
    yields no intent and therefore accuses nothing.
    """
    found: set[str] = set()
    for m in _API_DELETE.finditer(src):
        branches = _INTENT_BRANCH.findall(src[: m.start()])
        if branches:
            found.add(branches[-1])
    return found


def _innermost_containing(src: str, tags: tuple[str, ...], el: Element) -> Element | None:
    """The smallest element of `tags` that wholly contains `el`."""
    best: Element | None = None
    for tag in tags:
        for candidate in elements(src, tag):
            if (
                candidate.start < el.start
                and el.end < candidate.end
                and (best is None or (candidate.end - candidate.start) < (best.end - best.start))
            ):
                best = candidate
    return best


def _confirms(src: str, form: Element) -> bool:
    """Whether this destructive form takes a SECOND press before it fires.

    The four shapes this tree actually uses, and nothing else — a guard that
    accepted «something that looks like a warning nearby» would pass anything:

      * `<details>`: the in-place two-step, the summary being the trigger;
      * `<ActionPanel>`: the screen's own panel, which only exists once its
        `?<id>=` is in the URL, so the form cannot be reached in one press;
      * a `Cancelar` in the same ROW — the URL-state confirmation, whose whole
        visible form is «the destructive button plus the cancel that took the
        slot the trigger was in» (`DESIGN.md`);
      * a native `confirm()` on the control. `DESIGN.md` argues against it —it
        gets crossed with Enter without being read— and it IS a step, so it is
        accepted here: this signal asks whether anybody is asked, and signal 4
        and the levels table are what argue about how.
    """
    if _NATIVE_CONFIRM.search(form.inner):
        return True
    for tag in ("details", "ActionPanel"):
        if any(el.start < form.start and form.end < el.end for el in elements(src, tag)):
            return True
    row = _innermost_containing(src, _ROW_TAGS, form)
    return bool(row and _CANCEL_WORD.search(resolve_text(row.inner)))


def _navigates(el: Element) -> bool:
    """Whether this `<Button>` takes you somewhere.

    Two forms, both written in this tree: the `href` on the element itself, and
    the kit's `asChild`, which renders the `<a href>` it WRAPS. A `<Button>` that
    submits a form is not navigation and is not this signal's business.
    """
    return "href" in el.attrs or "href" in el.inner


def _prose_anchors(src: str) -> set[str]:
    """The attributes of every anchor that sits INSIDE a sentence.

    Same criterion as signal 1 and for the same reason: this product cites its
    sources everywhere, a citation is inline and an action stands alone, and a
    guard that accuses citations is a guard somebody switches off — taking the
    real findings with it. The attribute string carries the href and the class,
    which is identity enough to match the anchor again on the second pass.
    """
    inline: set[str] = set()
    for para in elements(src, "p"):
        for a in elements(para.inner, "a"):
            if not _standalone(para.inner, a):
                inline.add(a.attrs)
    return inline


def check() -> list[str]:
    problems: list[str] = []
    files = sorted({f for page in PAGES.rglob("*.astro") for f in graph(page)})
    for path in files:
        name = rel(path)
        src = strip_comments(
            path.read_text(encoding="utf-8"), keep_line_comments=path.suffix == ".astro"
        )

        # 1 · a studio action wearing prose clothes
        studio = name.startswith("pages/studio/") or "/studio/" in name
        if studio and name not in INLINE_LINK_WITH_REASON:
            for para in elements(src, "p"):
                for a in elements(para.inner, "a"):
                    href = re.search(r'href\s*=\s*(?:"([^"]*)"|\{`?([^`}"\']*)`?\})', a.attrs)
                    target = (href.group(1) or href.group(2) or "") if href else ""
                    if not target.startswith("https://"):
                        continue
                    if "source_url" in a.attrs:  # a citation, not an action
                        continue
                    cls = classes_of(a.attrs)
                    if "btn-line" in cls:
                        continue
                    if not is_action(resolve_text(a.inner)):
                        continue
                    if not _standalone(para.inner, a):
                        continue
                    problems.append(
                        f"{name}: an external action that stands alone inside a <p> "
                        f"and is not framed — «{resolve_text(a.inner)[:48]}». "
                        f"DESIGN.md «Jerarquía de acciones» (b): it takes .btn-line "
                        f"and its glyph."
                    )

        # 3 · a navigation wearing a variant that draws no frame at rest
        if name not in GHOST_NAV_WITH_REASON:
            for btn in elements(src, "Button"):
                if not _GHOST_OR_LINK.search(btn.attrs) or not _navigates(btn):
                    continue
                if has_frame(classes_of(btn.attrs)):
                    continue
                problems.append(
                    f"{name}: a <Button> that navigates with variant "
                    f"«ghost»/«link» and no frame of its own. In the kit that is "
                    f"`border-transparent` (or an underline), i.e. an action "
                    f"written as a word. DESIGN.md «Jerarquía de acciones» (b)."
                )

        # 5 · a `<Button asChild>` in an `.astro`, which never reaches the screen
        if path.suffix == ".astro" and name not in ASCHILD_IN_ASTRO_WITH_REASON:
            for btn in elements(src, "Button"):
                if not _ASCHILD.search(btn.attrs):
                    continue
                directive = _CLIENT_DIRECTIVE.search(btn.attrs)
                where = f" (and `{directive.group(0)}` does not save it)" if directive else ""
                # Every variant writes the SAME thing since wave 79, and that is
                # measured: the kit honours `asChild` now, so `Slot` clones the
                # class onto the `StaticHtml` wrapper `@astrojs/react` puts around
                # the slotted markup — and that wrapper ignores props. Before wave
                # 79 the Meridian variants nested the anchor inside a `<button>` of
                # their own instead of leaving it bare. Both are wrong; the bare
                # one is the worse of the two, because it has no frame at all.
                problems.append(
                    f"{name}: a <Button asChild> inside an .astro{where}. What the "
                    f"server writes is a BARE <a>, without a single class: the class "
                    f"never reaches the anchor because children coming from an .astro "
                    f"are not React elements — `Slot` clones onto the StaticHtml "
                    f"wrapper @astrojs/react puts around them. Until wave 79 a "
                    f"Meridian variant nested it inside a <button> of the kit's own "
                    f"instead, an interactive element inside another one; the kit no "
                    f"longer does that, and an .astro gains nothing by it. Use "
                    f"components/MeridianAction.astro, or components/MeridianAction.tsx "
                    f"if the action has to keep its shader ring. "
                    f"DESIGN.md «Jerarquía de acciones» (b)."
                )

        # 4 · a control painted with the ink of the prose around it
        if name not in MUTED_PRESSABLE_WITH_REASON:
            inline = _prose_anchors(src)
            for tag in ("a", "button"):
                for el in elements(src, tag):
                    cls = classes_of(el.attrs)
                    if MUTED_INK not in cls or has_frame(cls):
                        continue
                    if tag == "a" and ("href" not in el.attrs or el.attrs in inline):
                        continue
                    problems.append(
                        f"{name}: a <{tag}> painted `{MUTED_INK}` with no frame — "
                        f"«{resolve_text(el.inner)[:48]}». That is the ink of the "
                        f"prose it sits in. Give it a level: `row` if it does "
                        f"something, `quiet` if it cancels or answers «no». "
                        f"DESIGN.md «Jerarquía de acciones» (c)."
                    )

        # 6 · a deletion that happens on the FIRST press
        if name not in UNCONFIRMED_DELETE_WITH_REASON:
            deleting = _deleting_intents(src)
            if deleting:
                for form in elements(src, "form"):
                    hidden = _FORM_INTENT.search(form.inner)
                    if not hidden or hidden.group(1) not in deleting:
                        continue
                    if not _DANGER_LEVEL.search(form.inner):
                        continue
                    if _confirms(src, form):
                        continue
                    problems.append(
                        f"{name}: «{hidden.group(1)}» deletes on the first press — "
                        f"a danger control whose handler calls api.del() with no "
                        f"second step anywhere around it. The shapes that count are "
                        f"a <details>, an <ActionPanel>, a `Cancelar` in the same "
                        f"row, or a confirm() on the control. CLAUDE.md «El "
                        f"borrado, medido» and DESIGN.md: nothing that cannot be "
                        f"undone fires on one press."
                    )

        # 2 · two filled actions inside one section
        if name in TWO_PRIMARIES_WITH_REASON:
            continue
        for sec in sections_of(src):
            n = count_levels(sec)["primary"]
            if n > 1:
                problems.append(
                    f"{name}: {n} .btn-primary inside one <section>. "
                    f"DESIGN.md «Jerarquía de acciones» (a): one filled action per "
                    f"section — the rest are .btn-line."
                )
    return problems


# ── Output ──────────────────────────────────────────────────────────────────


def table(data: dict[str, Counts]) -> str:
    head = ("page", "prim", "line", "row", "dang", "quiet", "bare-a", "bare-ctl")
    rows = [
        (
            p,
            str(c.primary),
            str(c.line),
            str(c.row),
            str(c.danger),
            str(c.quiet),
            str(c.bare_a),
            str(c.bare_ctl),
        )
        for p, c in data.items()
    ]
    widths = [max(len(r[i]) for r in (head, *rows)) for i in range(len(head))]

    def fmt(cells: tuple[str, ...]) -> str:
        return " · ".join(
            c.ljust(w) if i == 0 else c.rjust(w)
            for i, (c, w) in enumerate(zip(cells, widths, strict=True))
        )

    out = [fmt(head), "-" * (sum(widths) + 3 * (len(head) - 1))]
    out += [fmt(r) for r in rows]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--check", action="store_true", help="run the guard and exit non-zero on a finding"
    )
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    if args.check:
        problems = check()
        for p in problems:
            print(p)
        print(f"\n{len(problems)} finding(s).")
        return 1 if problems else 0

    data = inventory()
    if args.json:
        print(json.dumps({p: vars(c) | {"actions": c.actions} for p, c in data.items()}, indent=2))
        return 0

    print(table(data))
    print()
    more = [p for p, c in data.items() if c.primary > 1]
    none = [p for p, c in data.items() if c.primary == 0 and c.actions]
    print(f"PAGES WITH MORE THAN ONE PRIMARY ({len(more)}):")
    for p in more:
        print(f"  {p}  ({data[p].primary})")
    print(f"\nPAGES WITH NO PRIMARY BUT ACTIONS PRESENT ({len(none)}):")
    for p in none:
        print(f"  {p}  ({data[p].actions} actions)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
