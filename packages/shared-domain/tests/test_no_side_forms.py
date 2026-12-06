# SPDX-License-Identifier: AGPL-3.0-or-later
"""A studio screen does not keep a form in a column beside its list (issue #255).

Wave 61. What the owner reported is a shape, not a screen: `grid
lg:grid-cols-[1fr_360px]` with an `<aside>` in the narrow half holding «02 Nueva
localización», «02 Añadir equipo», «02 Subir documento»… **written by hand on
seventeen screens**, five of them with a `<details>` of their own on top and no
two of them agreeing on the width (360, 380, 420 px). The column competes with
the list at all times and, with the list empty, it is the only thing on the
screen — so a page you opened to READ reads as «un formulario con un hueco al
lado».

`components/ActionPanel.astro` is the one shape now: the action goes up into the
header and the form unfolds UNDER it, across the full width, in two or three
columns. This is what stops the old shape being written again — because it was
never written on purpose, it was copied, and a copied shape comes back the day
somebody adds the eighteenth screen.

## The three things it reads

1. **No `<aside>` on a studio page holds a `<form>`.** That is the shape,
   literally. It is the strongest of the three because it has no false
   positives: an `<aside>` is «complementary to the page», and a form that
   creates the very rows the page lists is not complementary to anything.
2. **No studio page splits a `1fr` + fixed-pixel column.** The `<aside>` can be
   swapped for a `<div>` in one keystroke; the column is the actual layout, and
   this is what catches that dodge.
3. **A form somebody FILLS IN lives inside an `ActionPanel`** — or is in
   `FILLED_IN_OUTSIDE_A_PANEL`, with its reason. This is the loosest of the
   three and the register is why: there are screens that ARE their form (`/mir`,
   `/cuenta`, `spots/nuevo`), and a screen with no list has no column to take the
   form out of. The register excuses ONE FORM and not a screen — the marker is
   that form's `intent` or a field only it has — so a screen already migrated
   cannot quietly grow a second side form under cover of its own exception.

## What «somebody fills in» means, and why it is measured that way

Two or more `<label>`, or a `<textarea>`. It was chosen by measuring the
alternatives over this tree, not by taste:

- `name="intent" value="create"` —the obvious one— finds **four** forms. The
  studio does not have one word for «alta»: inviting is `invitar`, a checklist
  is `checklist`, uploading a document and writing to support carry no `intent`
  at all, and the rule form of `/normativa` is the `else` of its handler. A
  signal that sees four of the twenty-eight is a green test.
- `<form method="POST">` on its own finds every row action —«borrar», «publicar»,
  «desactivar»— which are a hidden field and a button. Those are not forms
  anybody fills in and demanding a panel for them would be an accusation in
  false, which is the failure `test_empty_states.py` writes down at length.

The chosen signal has its blind spot written here: a one-field form with a
`<label>` and no textarea —a filter, a search box, «volver a pesar»— is not seen.
That is deliberate and it is the safe direction: those are exactly the forms that
must NOT be behind a disclosure.

## Anti-vacuity

`test_the_reader_finds_the_shape_it_is_looking_for` fabricates the three refused
shapes and asserts each is caught, and
`test_the_panels_of_the_migrated_screens_are_what_hold_this_green` asserts over
the REAL tree that the screens migrated in this wave are green *because of their
panel*: it takes each one, removes the `<ActionPanel>` wrapper, and requires the
file to go red. A guard that stayed green over a page with its panel taken out
would be measuring nothing — the shape of vacuity this repository has already
paid for twice (#196 and #214).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_comment_stripping import ROOT, strip_comments

#: The studio's screens. This is where the shape lived; a marketing page has no
#: list of the reader's own rows and therefore no column to put beside one.
STUDIO = ROOT / "apps/web/src/pages/studio"

#: `<aside …>…</aside>`. Non-greedy and no nesting count: nobody nests an
#: `<aside>` inside another, and if anybody ever does the match comes out SHORT,
#: which cannot turn a hit into a miss.
_ASIDE = re.compile(r"<aside\b[^>]*>.*?</aside>", re.S)

#: A `<form>` with its closing tag. Forms do not nest in valid HTML.
_FORM = re.compile(r"<form\b[^>]*>.*?</form>", re.S)

#: The panel and everything inside it.
_PANEL = re.compile(r"<ActionPanel\b.*?</ActionPanel>", re.S)

#: The column: at `lg:`, `1fr` and then **three digits or more** of pixels.
#:
#: Both halves were measured before being written. `lg:` because that is the
#: breakpoint every one of the seventeen used —below it the column stacks and
#: there is no shape to speak of— and three digits because the tree also writes
#: `md:grid-cols-[1fr_160px]` (a field and the unit beside it, in
#: `incidencias/nuevo`) and `sm:grid-cols-[1fr_260px]` (a card and its thumbnail,
#: in `catalogo`), and neither of those is a form beside a list. The widths that
#: ARE the shape are 360, 380 and 420, which is why the number is not pinned:
#: pinning `360px` would be pinning one screen's copy of the mistake.
_FIXED_COLUMN = re.compile(r"lg:grid-cols-\[1fr_\d{3,}px\]")

#: `<ActionButton panel="nueva" …>` and `<ActionPanel id="nueva" …>`, which have
#: to name each other for the disclosure to work at all.
_BUTTON_PANEL = re.compile(r'<ActionButton\b[^>]*?\bpanel="([^"]+)"', re.S)
_PANEL_ID = re.compile(r'<ActionPanel\b[^>]*?\bid="([^"]+)"', re.S)

#: `EmptyState`'s trigger names its panel in the fragment of its own `href`,
#: which is the contract wave 61 wrote between the two components.
_EMPTY_STATE_ACTION = re.compile(r"href:\s*'\?([a-z]+)=1#\1'")


# ---------------------------------------------------------------------------
# The registers. Both may only SHRINK.
# ---------------------------------------------------------------------------

#: `<aside>` blocks that hold a `<form>` and stay. **Empty, and it may only
#: shrink**: every entry would be the exact shape this file exists to remove.
ASIDE_WITH_A_FORM_WITH_REASON: dict[str, str] = {}

#: Screens that still split a fixed column off for their form, with WHO is to
#: migrate them. **Empty, and it may only shrink.**
#:
#: It was written with seven names: issue #255 counted seventeen screens carrying
#: the shape and there were **twenty-four** — the count had been taken over the
#: pages the owner had open, and those seven were not among them. They were named
#: one by one rather than left as «lo que quede», because a debt with no list is a
#: debt nobody finishes, and they were finished in wave 61d: `bolsa/[id]`,
#: `clientes/index`, `equipo/reparaciones`, `incidencias/index`,
#: `proyectos/index`, `rodajes/index` and `tripulacion/index`.
#:
#: It stays here empty, with the two lines that read it, for the same reason
#: `ASIDE_WITH_A_FORM_WITH_REASON` does: from now on the register is what an
#: eighteenth screen would have to be written into, and writing a name here is a
#: conversation, which is the whole point of a register that may only shrink.
NOT_YET_MIGRATED: dict[str, str] = {}

#: Forms somebody fills in that are NOT inside a panel: `screen → {marker:
#: reason}`. **It may only shrink.**
#:
#: The key is a SCREEN and the inner key is a **marker of the one form excused**
#: —its `intent`, or a field only it has—, and that is the whole design of this
#: register: excusing a screen wholesale would excuse the next side form somebody
#: writes on it, which on `documentos` or `equipo` is precisely the screen this
#: wave migrated. Every marker must match a loose form and every loose form must
#: carry a marker, so the register cannot drift in either direction.
#:
#: Three kinds of reason, and each entry says which:
#:
#:   - **the screen IS the form.** There is no list to hide behind a disclosure,
#:     so a panel there would be a box you open to find the only thing on the
#:     page. `/studio/mir` is the clearest: twenty-four fields and nothing else,
#:     because that screen exists to fill in one ministerial form;
#:   - **the form belongs to a ROW that is already open** — the expiry of one
#:     document, the maintenance of one aircraft, the reply in one support
#:     thread. The row is the disclosure, and putting a second one inside it
#:     would be two doors to one form;
#:   - **it is a settings block**, one of several on a screen of settings. The
#:     screen is a column of things you change, not a list you read with a form
#:     beside it.
FILLED_IN_OUTSIDE_A_PANEL: dict[str, dict[str, str]] = {
    "localizaciones/[id].astro": {
        'name="intent" value="conditions"': (
            "issue #260, oleada 65: contradecir a la medida. No es un alta y no puede "
            "vivir en el panel de esta pantalla, que es el EDITOR de un área — el "
            "formulario tiene que leerse pegado a las tres casillas que discute, y "
            "arriba de ellas está lo que la medida dice. Su disclosure es un "
            "`<details>` que se abre solo cuando ya hay un override puesto, así que "
            "quien tiene uno vigente lo ve sin buscarlo"
        ),
    },
    "catalogo/[id]/anadir.astro": {
        '<form method="POST" class="rounded-lg border border-border p-5">': (
            "the screen IS the form: añadir UNA ficha del catálogo al equipo del "
            "estudio (#276). Se llega desde la ficha o desde la tarjeta con su "
            "propia dirección, y no hay lista en esta pantalla a la que apartar"
        ),
    },
    "ajustes/index.astro": {
        'name="intent" value="public"': (
            "settings block: la dirección pública del estudio, una de las cinco "
            "secciones de una pantalla de ajustes. Lo que SÍ era un alta —invitar a "
            "alguien— es el panel `invitar` de esta misma pantalla (#255)"
        ),
    },
    "bolsa/anuncios/index.astro": {
        '<form method="POST" class="space-y-5">': (
            "the screen IS the form: publicar un anuncio. El listado de anuncios "
            "vive en `bolsa/anuncios/[id]` y en el tablón, no aquí"
        ),
    },
    "bolsa/anuncios/[id].astro": {
        'name="intent" value="editar"': (
            "the screen IS the form: la ficha de UN anuncio y su corrección, que "
            "solo se puede sobre un borrador"
        ),
        'name="intent" value="aceptar"': (
            "row: aceptar a UN candidato desde su fila de la lista de candidaturas de este anuncio"
        ),
    },
    "cuenta.astro": {
        'name="intent" value="nombre"': (
            "settings block: tu nombre, en la pantalla de tu cuenta. No hay lista"
        ),
    },
    "documentos/index.astro": {
        'name="intent" value="confirm"': (
            "row: confirmar la caducidad LEÍDA de un documento concreto, dentro de su fila"
        ),
        'name="intent" value="update"': (
            "row: corregir carpeta, tipo y caducidad de un documento concreto, "
            "dentro del `<details>` de su fila"
        ),
    },
    "equipo/index.astro": {
        "'update_maintenance' : 'maintenance'": (
            "row: anotar el mantenimiento de UNA aeronave, dentro del `<details>` "
            "de su tarjeta en el libro de mantenimiento"
        ),
    },
    "equipo/reparaciones.astro": {
        'name="intent" value="pieza"': (
            "row: anotar la pieza que entró en UNA reparación concreta, dentro del "
            "`<details>` de su fila. La reparación es la apertura, y un panel de "
            "pantalla para una fila serían dos puertas a la misma cosa. Lo que SÍ "
            "era un alta —anotar la avería— es el panel `nueva` de esta misma "
            "pantalla (oleada 61d)"
        ),
    },
    "incidencias/nuevo.astro": {
        # The marker moved with the field: F2 aligned this form with the wire and
        # `occurred_on` —a name the API never served— became `occurred_at`, which
        # is ONE instant. Same form, same reason.
        '<label for="occurred_at">': (
            "the screen IS the form: el parte de una incidencia. Tiene pantalla "
            "propia porque se rellena en caliente y se comunica a AESA"
        ),
    },
    "mir/index.astro": {
        'name="intent" value="operator"': (
            "the screen IS the form: los 24 datos que pide el Ministerio del "
            "Interior. La pantalla existe para rellenarlos"
        ),
    },
    "notificaciones/index.astro": {
        'name="intent" value="save-alerts"': (
            "settings block: qué avisos quieres y cuándo, encima de la lista de "
            "avisos. Es una preferencia, no un alta"
        ),
    },
    "soporte/[id].astro": {
        '<label for="body">': ("row: responder DENTRO de un hilo abierto. El hilo es la apertura"),
    },
    "spots/index.astro": {
        '<label for="display_name">': (
            "settings block: tu perfil público de la comunidad, en tu propia pantalla de spots"
        ),
    },
    "spots/nuevo.astro": {
        'name="name" required minlength="3"': (
            "the screen IS the form: publicar un spot, con el mapa ocupando media "
            "pantalla. No hay lista al lado de la que apartarlo"
        ),
    },
    "clientes/[id].astro": {
        '<form method="POST" class="max-w-4xl space-y-5">': (
            "the screen IS the form: la ficha de UN cliente, que se abre para "
            "corregirla. Lo que sí era un alta —añadir un contacto— es un panel "
            "de esta misma pantalla (oleada 61b)"
        ),
    },
    "proyectos/[id].astro": {
        '<form method="POST" class="space-y-5">': (
            "the screen IS the form: la ficha de UN proyecto. Los rodajes que "
            "cuelgan de él se planifican desde su propio panel (61b). Desde #311 "
            "comparte fila con la tarjeta de su storyboard, que no es un formulario"
        ),
    },
    "tripulacion/[id].astro": {
        '<form method="POST" class="max-w-4xl space-y-5">': (
            "the screen IS the form: la ficha de UNA persona de la tripulación, y "
            "es la pantalla que la #211 abrió precisamente para poder corregir un "
            "teléfono mal tecleado. No hay lista al lado de la que apartarla"
        ),
    },
    # #338: the operation's slot and height went with the airspace to «Sitio y
    # espacio aéreo», beside the map whose verdicts they decide.
    "rodajes/[id]/sitio.astro": {
        'name="intent" value="details"': (
            "settings block: la franja horaria y la altura de ESTE rodaje, pegadas "
            "al mapa y a los NOTAM que deciden. No es un alta"
        ),
    },
    # #338: «Equipo y tripulación» of one shoot. The screen IS the form: the
    # record kept these three forms folded behind three buttons, and on this
    # screen they are the work.
    "rodajes/[id]/equipo.astro": {
        'name="intent" value="crew-add"': (
            "the screen IS the form: asignar gente a ESTE rodaje, en la pantalla "
            "que existe para eso, bajo la lista del reparto que cambia"
        ),
    },
    "rodajes/[id]/operaciones.astro": {
        'name="intent" value="permit"': (
            "row: anotar la referencia y la fecha de UN trámite concreto, dentro "
            "de su fila del checklist de permisos"
        ),
    },
    "spots/[slug].astro": {
        'name="intent" value="rate"': (
            "row: valorar ESTE spot desde su propia ficha. La reseña es sobre lo "
            "que la pantalla ya está enseñando, no un alta de otra cosa"
        ),
    },
    "spots/[slug]/editar.astro": {
        'name="name" required minlength="3"': (
            "the screen IS the form: el gemelo de `spots/nuevo` para corregir. Las "
            "dos llevan la misma columna numerada a propósito"
        ),
    },
}


# ---------------------------------------------------------------------------
# Reading a screen
# ---------------------------------------------------------------------------


def _screens() -> list[Path]:
    return sorted(STUDIO.rglob("*.astro"))


def _relative(path: Path) -> str:
    return str(path.relative_to(STUDIO))


def source(path: Path) -> str:
    """The screen with its comments taken out.

    Not cosmetic: this very file's prose names `<aside>` and
    `grid-cols-[1fr_360px]`, and so does the comment left beside each fix on the
    screens themselves — a sweep that could not tell prose from markup would
    accuse the sentence explaining the fix. It is the discipline of #214, and the
    stripper is the one shared by the nine guards.

    `lines="none"`: in an `.astro` template a `//` is CONTENT — the studio's
    kickers are written literally `// 02` — so the line comments are left in.
    They cannot produce a false hit here: neither `<aside`, nor `<form`, nor the
    column's class name is a thing anybody writes in a kicker.
    """
    return strip_comments(path.read_text(encoding="utf-8"), lines="none")


def asides_with_a_form(text: str) -> list[str]:
    return [m.group(0) for m in _ASIDE.finditer(text) if "<form" in m.group(0)]


def filled_in_forms(text: str) -> list[str]:
    """The `<form method="POST">` blocks somebody fills in. See the header."""
    found = []
    for m in _FORM.finditer(text):
        block = m.group(0)
        if 'method="POST"' not in block:
            continue
        if block.count("<label") >= 2 or "<textarea" in block:
            found.append(block)
    return found


def inside_a_panel(text: str) -> str:
    """Everything the screen's panels contain, concatenated."""
    return "".join(m.group(0) for m in _PANEL.finditer(text))


# ---------------------------------------------------------------------------
# The probes, first
# ---------------------------------------------------------------------------


def test_the_reader_finds_the_shape_it_is_looking_for():
    """The three refused shapes, fabricated. A reader that stopped recognising
    one of them would leave the whole sweep green over the thing it chases."""
    aside = '<aside class="p-6"><form method="POST"><input name="x" /></form></aside>'
    assert asides_with_a_form(aside) == [aside]

    assert _FIXED_COLUMN.search('<div class="mt-10 grid gap-10 lg:grid-cols-[1fr_360px]">')
    assert _FIXED_COLUMN.search('<div class="grid lg:grid-cols-[1fr_420px]">')
    # And the two shapes that are NOT it, both real and both in the tree today.
    assert _FIXED_COLUMN.search('<div class="grid gap-5 md:grid-cols-[1fr_160px]">') is None
    assert _FIXED_COLUMN.search('<div class="mt-6 grid gap-8 sm:grid-cols-[1fr_260px]">') is None

    two_labels = (
        '<form method="POST"><label for="a">A</label><input id="a" />'
        '<label for="b">B</label><input id="b" /></form>'
    )
    one_textarea = '<form method="POST"><label for="a">A</label><textarea id="a" /></form>'
    row_action = (
        '<form method="POST"><input type="hidden" name="id" /><button>Borrar</button></form>'
    )
    assert filled_in_forms(two_labels) == [two_labels]
    assert filled_in_forms(one_textarea) == [one_textarea]
    assert filled_in_forms(row_action) == []


def test_the_reader_does_not_accuse_the_prose_that_explains_the_fix():
    """The comment beside a fix names the shape. That cannot be a finding."""
    text = source_of(
        "---\n---\n"
        "{/* It was an <aside> with a <form> inside, in a\n"
        "    grid-cols-[1fr_360px]. It is a panel now. */}\n"
        '<ActionPanel id="nueva" title="Nueva" closeHref="/x">\n'
        '  <form method="POST"><label for="a">A</label><textarea id="a" /></form>\n'
        "</ActionPanel>\n"
    )
    assert asides_with_a_form(text) == []
    assert _FIXED_COLUMN.search(text) is None


def source_of(text: str) -> str:
    """`source()` for a fabricated screen, so the probes go through the same
    stripper as the sweep and not through a second reading of their own."""
    return strip_comments(text, lines="none")


def test_the_sweep_looks_at_the_whole_studio():
    """Anti-vacuity: a zero findings is not a zero problems."""
    screens = _screens()
    assert len(screens) >= 35, (
        f"only {len(screens)} studio screens found under {STUDIO}. Either half the "
        "studio was deleted or this file is reading the wrong tree."
    )
    panels = [f for f in screens if "<ActionPanel" in source(f)]
    assert len(panels) >= 8, (
        f"only {len(panels)} screens mount an `ActionPanel`. Wave 61 migrated ten "
        "list screens and the detail cards; a number this low means the component "
        "was renamed and this sweep is measuring thin air."
    )


# ---------------------------------------------------------------------------
# The three things it reads
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("screen", _screens(), ids=_relative)
def test_no_aside_holds_a_form(screen: Path):
    found = asides_with_a_form(source(screen))
    name = _relative(screen)
    if name in ASIDE_WITH_A_FORM_WITH_REASON:
        assert found, (
            f"`{name}` is in ASIDE_WITH_A_FORM_WITH_REASON and no longer has one. "
            "Take the entry out: a register that keeps decisions about things that "
            "are gone is a register nobody trusts."
        )
        return
    assert not found, (
        f"`{name}` keeps a `<form>` inside an `<aside>`, which is the shape issue "
        "#255 removed from seventeen screens: a column of form beside the list, "
        "competing with it always and being the only thing on screen when the list "
        "is empty. Put the action in `PageHeader`'s `acciones` slot with "
        "`ActionButton` and the form in an `ActionPanel` underneath — "
        "`localizaciones/index.astro` is the shortest example."
    )


@pytest.mark.parametrize("screen", _screens(), ids=_relative)
def test_no_screen_splits_a_fixed_column_off_for_its_form(screen: Path):
    name = _relative(screen)
    hit = _FIXED_COLUMN.search(source(screen))
    if name in NOT_YET_MIGRATED:
        assert hit, (
            f"`{name}` is in NOT_YET_MIGRATED and no longer carries the column. "
            f"Take the entry out ({NOT_YET_MIGRATED[name]}): the register may only "
            "shrink, and one that names a screen already fixed is decoration."
        )
        return
    assert hit is None, (
        f"`{name}` splits a fixed column off with `{hit.group(0) if hit else ''}`, "
        "which is the layout half of the shape issue #255 removed. The form goes "
        "full width in an `ActionPanel` under the header; the list keeps the page."
    )


@pytest.mark.parametrize("screen", _screens(), ids=_relative)
def test_a_form_somebody_fills_in_lives_in_a_panel(screen: Path):
    name = _relative(screen)
    text = source(screen)
    panels = inside_a_panel(text)
    loose = [f for f in filled_in_forms(text) if f not in panels]

    if name in NOT_YET_MIGRATED:
        # The column is still there, so of course the form is outside a panel. It
        # is ONE debt and it is written ONCE, in `NOT_YET_MIGRATED`; repeating it
        # here as a second register would mean two lists to empty on the day that
        # screen is migrated, and the one nobody remembers is the one that stays.
        # No assertion in this direction: the presence of the column is what that
        # register affirms, and it is affirmed by the check above.
        return

    excused = FILLED_IN_OUTSIDE_A_PANEL.get(name, {})
    unexplained = [f for f in loose if not any(marker in f for marker in excused)]
    assert not unexplained, (
        f"`{name}` carries {len(unexplained)} form(s) somebody fills in outside an "
        "`ActionPanel`. Either put it in one —the action in `PageHeader`'s "
        "`acciones` slot, the form below at full width— or add it to "
        "FILLED_IN_OUTSIDE_A_PANEL with a marker of THAT form and its reason, "
        "which has to be one of the three the register lists: the screen IS the "
        "form, the form belongs to a row already open, or it is a settings block."
    )

    dead = [marker for marker in excused if not any(marker in f for f in loose)]
    assert not dead, (
        f"`{name}` has entries in FILLED_IN_OUTSIDE_A_PANEL that match no loose "
        f"form any more: {dead}. Take them out — the register may only shrink, and "
        "a marker that matches nothing is a hole the next side form slips through."
    )


# ---------------------------------------------------------------------------
# The two halves of the component have to name each other
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("screen", _screens(), ids=_relative)
def test_every_trigger_names_a_panel_that_exists(screen: Path):
    """A button whose `panel` names nothing is a button that does nothing, and it
    fails IN SILENCE: with no JavaScript it navigates to `?nueva=1`, the server
    paints the same screen, and whoever pressed it is left looking at the page
    they were already on. Nothing throws and nothing is logged."""
    text = source(screen)
    panels = set(_PANEL_ID.findall(text))
    triggers = set(_BUTTON_PANEL.findall(text)) | set(_EMPTY_STATE_ACTION.findall(text))
    orphans = sorted(triggers - panels)
    assert not orphans, (
        f"`{_relative(screen)}` has triggers naming panels that are not on the "
        f"page: {orphans}. The `panel` of an `ActionButton` —and the fragment of "
        "an `EmptyState`'s action— is the `id` of the `ActionPanel` it opens."
    )


@pytest.mark.parametrize("screen", _screens(), ids=_relative)
def test_every_panel_has_something_that_opens_it(screen: Path):
    """And the other way round: a panel nobody can open is a form that only
    exists for whoever knows the URL by heart."""
    text = source(screen)
    panels = set(_PANEL_ID.findall(text))
    triggers = set(_BUTTON_PANEL.findall(text)) | set(_EMPTY_STATE_ACTION.findall(text))
    unreachable = sorted(panels - triggers)
    assert not unreachable, (
        f"`{_relative(screen)}` mounts panels nothing opens: {unreachable}. Give "
        'each one an `ActionButton panel="…"` in the header\'s `acciones` slot.'
    )


# ---------------------------------------------------------------------------
# Anti-vacuity over the real tree
# ---------------------------------------------------------------------------

#: The screens wave 61 migrated, and the panel each one hangs its form on. If one
#: of these went green with its panel taken out, this whole file would be
#: measuring nothing on the very screens it was written for.
MIGRATED: dict[str, str] = {
    "localizaciones/index.astro": "nueva",
    # The seven of `NOT_YET_MIGRATED`, wave 61d — minus two, and the two absences
    # are the point of this register rather than an oversight:
    #
    #   - `incidencias/index` hangs a form with ONE label off its panel (naming
    #     who manages the reports), and `filled_in_forms` does not see a form
    #     with one label. Taking its panel out would leave this sweep green, so
    #     naming it here would be claiming a measurement that is not made;
    #   - `equipo/reparaciones` carries a loose form of its own with every right
    #     —«añadir pieza», inside each repair's row— which is in
    #     `FILLED_IN_OUTSIDE_A_PANEL`. With the panel removed that one is still
    #     found, so the assertion below would pass whatever happened to the
    #     panel: green for the wrong reason, which is what this file calls
    #     vacuity.
    "clientes/index.astro": "nueva",
    "proyectos/index.astro": "nueva",
    "rodajes/index.astro": "nueva",
    "tripulacion/index.astro": "persona",
    "bolsa/[id].astro": "postular",
    "equipo/index.astro": "nueva",
    "equipo/proponer.astro": "nueva",
    "piezas/index.astro": "nueva",
    "documentos/index.astro": "nueva",
    "normativa/index.astro": "regla",
    "ajustes/index.astro": "invitar",
    "soporte/index.astro": "nueva",
    "vuelos/index.astro": "nueva",
}


@pytest.mark.parametrize("name", sorted(MIGRATED), ids=sorted(MIGRATED))
def test_the_panels_of_the_migrated_screens_are_what_hold_this_green(name: str):
    """Take the panel out of the real file and the real file has to go red.

    Not a fabricated example: the screen as it is served today, with its
    `<ActionPanel>` opening and closing tags removed so the form is left loose in
    the page. `test_a_form_somebody_fills_in_lives_in_a_panel` has to catch it.
    """
    screen = STUDIO / name
    text = source(screen)
    assert f'id="{MIGRATED[name]}"' in text, (
        f"`{name}` no longer mounts the panel `{MIGRATED[name]}`. If the panel was "
        "renamed, rename it here; if the screen stopped using one, this register is "
        "the place that says so."
    )

    without = re.sub(r"<ActionPanel\b[^>]*>", "", text)
    without = without.replace("</ActionPanel>", "")
    panels = inside_a_panel(without)
    loose = [f for f in filled_in_forms(without) if f not in panels]
    assert loose, (
        f"`{name}` passes with its `ActionPanel` REMOVED, so the panel is not what "
        "is holding it green — this guard is not measuring that screen. Most likely "
        "the form stopped matching `filled_in_forms` (it lost its labels or its "
        "textarea), which means the sweep can no longer see the shape it chases."
    )


def test_the_registers_name_screens_that_exist():
    """A register entry pointing at a file that is gone is decoration, and
    decoration is what a register turns into just before somebody deletes it."""
    for register, label in (
        (ASIDE_WITH_A_FORM_WITH_REASON, "ASIDE_WITH_A_FORM_WITH_REASON"),
        (NOT_YET_MIGRATED, "NOT_YET_MIGRATED"),
        (FILLED_IN_OUTSIDE_A_PANEL, "FILLED_IN_OUTSIDE_A_PANEL"),
        (MIGRATED, "MIGRATED"),
    ):
        for name in register:
            assert (STUDIO / name).exists(), f"{label} names `{name}`, which is not there."
