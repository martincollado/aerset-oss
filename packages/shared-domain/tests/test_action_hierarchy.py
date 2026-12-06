# SPDX-License-Identifier: AGPL-3.0-or-later
"""A check that FAILS when an action goes back to being written as prose.

Wave 69. The owner's verdict, verbatim: «Los botones o acciones se confunden
muchas veces con el mismo texto: “cómo llegar”, “editar en…” son acciones que
tendrían que ir más destacadas, y pasa por toda la web. Todo lo que sea una
acción hacia algo tendría que destacar un poco más.»

The rule is `DESIGN.md`, chapter «Jerarquía de acciones»; the tool that measures
it is `scripts/action_inventory.py`; this file is what keeps the two honest.

## What is asserted, and why it is only FOUR things

The chapter has six rules and four of them cannot be checked by reading a file —
whether a control's verb names its destination, whether the actions of a section
are grouped, whether a filled action really is «the verb the screen exists for».
Those are read by opening the screen. What CAN be read is the shape of the
mistakes that produced the two verdicts:

1. **An external action wearing prose clothes**: an `<a href="https://…">` that
   is the whole of its `<p>` on a studio page, opens with a verb, and has no
   frame. That is «Fuente», «Abrir en Maps», «Cómo llegar» as an underlined
   word.
2. **Two filled actions inside one `<section>`**: a screen that has not decided
   which verb it exists for, or a list painting one primary per row.

Wave 75 added the two shapes the owner's SECOND verdict names — «es todo tan
minimalista que parece todo texto plano sin acciones» — and both are about the
RESTING state, which is the half wave 69 never measured:

3. **A navigation wearing a variant that draws nothing at rest**: a `<Button>` of
   the marketing kit with `variant="ghost"` (`border-[1.5px] border-transparent`)
   or `variant="link"` (an underline) that carries an `href`, directly or through
   `asChild`. That was five secondary calls to action on the public pages and the
   unchosen half of the billing-period switch.
4. **A control painted with the ink of the prose around it**: an `<a href>` or a
   `<button>` with `text-muted-foreground` and no frame. That level HAS a name —
   `studioButtonVariants({ variant: 'quiet' })` — so the fix is saying which
   level it is rather than hand-rolling the paint.

All four are deliberately CONSERVATIVE, because the alternative is worse than a miss.
This product cites its sources everywhere — a citation is inline in a sentence
and names a document; an action stands alone and starts with a verb — and a guard
that accused citations would be a guard somebody silences, taking the real
findings with it.

## The exceptions are written, and an entry that stops protecting anything fails

`INLINE_LINK_WITH_REASON`, `TWO_PRIMARIES_WITH_REASON`, `GHOST_NAV_WITH_REASON`
and `MUTED_PRESSABLE_WITH_REASON` live in the script, each entry with its reason. `test_every_exception_still_protects_something`
removes them one at a time and demands that the signal fires — so the list empties
itself as the screens are fixed, rather than sitting there for ever. That is the
discipline of `NO_RLS_WITH_REASON` and of `WRITES_A_FORM_WITH_REASON`.

## And the probes, because a sweep that finds nothing proves nothing

Every signal is fired ON PURPOSE against synthetic sources, in both directions:
the offending shape has to be found and the legitimate one beside it has to be
left alone. Without that, `0 findings` is indistinguishable from `0 looked at` —
the vacuity this repository has paid for twice (the tests of migration 0021 and
of 0048, and the release-path guard of #196, which had had an empty trigger list
for weeks).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "action_inventory.py"


def _load():
    """Import the tool by PATH.

    `scripts/` is not a package and must not become one: this is a tool that runs
    with the standard library alone, which is the property that lets it be run
    from a laptop with no virtualenv.
    """
    spec = importlib.util.spec_from_file_location("action_inventory", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["action_inventory"] = module
    spec.loader.exec_module(module)
    return module


inventory = _load()


# ── The four signals over the real tree ─────────────────────────────────────


def test_no_studio_action_is_written_as_prose() -> None:
    problems = inventory.check()
    assert problems == [], (
        "The action hierarchy of `apps/web` has drifted. Run\n"
        "    uv run python scripts/action_inventory.py --check\n"
        "and read DESIGN.md, «Jerarquía de acciones».\n\n" + "\n".join(problems)
    )


def test_the_inventory_still_walks_the_whole_tree() -> None:
    """The sweep is not vacuous: it looks at every page and finds controls.

    Without this, deleting one line of `check()` would leave the file above green
    for ever — and green is exactly what a broken sweep looks like.
    """
    data = inventory.inventory()
    assert len(data) >= 90, f"only {len(data)} pages walked"
    assert sum(c.primary for c in data.values()) > 40
    assert sum(c.line + c.row for c in data.values()) > 100


# ── The exception lists ─────────────────────────────────────────────────────


#: The four written lists, by the NAME of the attribute holding each one. Walked
#: by name and not by value so that a fifth list added to the script without a
#: line here is impossible to miss: `test_every_list_is_walked` counts them.
EXCEPTION_TABLES = (
    "INLINE_LINK_WITH_REASON",
    "TWO_PRIMARIES_WITH_REASON",
    "GHOST_NAV_WITH_REASON",
    "ASCHILD_IN_ASTRO_WITH_REASON",
    "MUTED_PRESSABLE_WITH_REASON",
    "UNCONFIRMED_DELETE_WITH_REASON",
)


def _entries() -> list[tuple[str, str]]:
    return [
        (table, page) for table in EXCEPTION_TABLES for page in sorted(getattr(inventory, table))
    ]


@pytest.mark.parametrize(("table", "page"), _entries())
def test_every_exception_still_protects_something(table: str, page: str) -> None:
    """Take the entry out and the signal has to fire. Otherwise, delete it."""
    original = getattr(inventory, table)
    kept = dict(original)
    del kept[page]
    setattr(inventory, table, kept)
    try:
        problems = inventory.check()
    finally:
        setattr(inventory, table, original)
    assert any(p.startswith(f"{page}:") for p in problems), (
        f"«{page}» is written as an exception in {table} and no longer protects "
        "anything. Delete the entry: a written exception that excuses nothing is "
        "a list that stops meaning anything."
    )


def test_every_exception_says_why() -> None:
    for table in EXCEPTION_TABLES:
        for page, reason in getattr(inventory, table).items():
            assert len(reason) > 40, f"«{page}» has no reason worth the name"


def test_every_list_is_walked() -> None:
    """A fifth exception list added to the script and not here would be free.

    Same failure as the release-path guard of #196: a list nobody walks is an
    exception nobody has to justify.
    """
    declared = {
        name
        for name in vars(inventory)
        if name.endswith("_WITH_REASON") and isinstance(getattr(inventory, name), dict)
    }
    assert declared == set(EXCEPTION_TABLES), (
        f"{sorted(declared ^ set(EXCEPTION_TABLES))} is an exception list of "
        "action_inventory.py that this file does not walk."
    )


# ── The probes ──────────────────────────────────────────────────────────────


PROSE_ACTION = """<section>
  <p>
    <a href="https://drones.enaire.es/" class="underline underline-offset-4">Abrir ENAIRE Drones</a>
  </p>
</section>
"""

CITATION = """<section>
  <p>
    Lo que aplica sale de <a href="https://www.boe.es/x" class="underline">ENAIRE servAIS (ED-318)</a>
    con su fecha de revisión al lado.
  </p>
</section>
"""

FRAMED_ACTION = """<section>
  <p>
    <a href="https://drones.enaire.es/" class="btn-line">Abrir ENAIRE Drones<span aria-hidden="true">↗</span></a>
  </p>
</section>
"""

TWO_PRIMARIES = """<section>
  <button type="submit" class="btn-primary">Guardar</button>
  <a href="/studio/vuelos" class="btn-primary">Importar</a>
</section>
"""

ONE_PRIMARY = """<section>
  <button type="submit" class="btn-primary">Guardar</button>
  <a href="/studio/vuelos" class="btn-line">Importar</a>
</section>
"""

PRIMARY_PLUS_ITS_PANEL = """<section>
  <ActionButton panel="nueva" label="Nueva localización" primary />
  <ActionPanel id="nueva" title="Nueva localización" closeHref="/studio/localizaciones">
    <form method="POST">
      <button type="submit" class="btn-primary">Guardar</button>
    </form>
  </ActionPanel>
</section>
"""

PROSE_NAMING_THE_CLASS = """<section>
  <p>Las clases <code>.btn-primary</code> y <code>.btn-primary</code> son el relleno.</p>
  <button type="button" class="btn-primary">Primario</button>
</section>
"""


def _fire(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str) -> list[str]:
    """Run the guard over ONE synthetic studio page and give back its findings."""
    pages = tmp_path / "pages" / "studio"
    pages.mkdir(parents=True)
    (pages / "probe.astro").write_text(source, encoding="utf-8")
    monkeypatch.setattr(inventory, "WEB", tmp_path)
    monkeypatch.setattr(inventory, "PAGES", tmp_path / "pages")
    for table in EXCEPTION_TABLES:
        monkeypatch.setattr(inventory, table, {})
    return inventory.check()


def test_the_prose_action_probe_is_caught(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    problems = _fire(tmp_path, monkeypatch, PROSE_ACTION)
    assert len(problems) == 1 and "stands alone" in problems[0]


def test_a_citation_is_not_accused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The half that matters: prose on either side means it is a CITATION."""
    assert _fire(tmp_path, monkeypatch, CITATION) == []


def test_a_framed_action_is_not_accused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _fire(tmp_path, monkeypatch, FRAMED_ACTION) == []


def test_two_primaries_are_caught(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    problems = _fire(tmp_path, monkeypatch, TWO_PRIMARIES)
    assert len(problems) == 1 and ".btn-primary inside one <section>" in problems[0]


def test_one_primary_is_not_accused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _fire(tmp_path, monkeypatch, ONE_PRIMARY) == []


def test_a_panel_is_a_section_of_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """«The screen's action plus the form it opens» is not two filled buttons.

    `ActionPanel.astro` renders a `<section>` with a name of its own, so its
    submit belongs to it. Without this the shape of fourteen screens would be
    accused, and an accusation on fourteen correct screens is how a guard gets
    switched off.
    """
    assert _fire(tmp_path, monkeypatch, PRIMARY_PLUS_ITS_PANEL) == []


def test_a_class_named_in_PROSE_is_not_a_button(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`/dev/tokens` explains the kit with `<code>.btn-primary</code>`.

    Counting the raw text rather than the `class` attributes reported the token
    bench as a screen with two filled actions, which is counting the ruler.
    """
    assert _fire(tmp_path, monkeypatch, PROSE_NAMING_THE_CLASS) == []


# ── The probes of wave 75 ───────────────────────────────────────────────────
# The kit's `ghost` is `border-[1.5px] border-transparent` and its `link` is an
# underline: at rest, both are a word. The frame is what the second verdict was
# about, so the pair that has to be told apart is «ghost with a frame written at
# the call site» against «ghost with nothing».

GHOST_NAVIGATION = """<section>
  <Button size="lg" variant="ghost" asChild>
    <a href="/precios">Ver los precios</a>
  </Button>
</section>
"""

GHOST_WITH_A_FRAME = """<section>
  <Button size="lg" variant="ghost" className="border-control-border" asChild>
    <a href="/precios">Ver los precios</a>
  </Button>
</section>
"""

GHOST_AT_RUNTIME = """<section>
  <Button asChild variant={annual ? 'ghost' : 'default'}>
    <a href="/precios">Anual</a>
  </Button>
</section>
"""

GHOST_THAT_SUBMITS = """<section>
  <form method="POST">
    <Button variant="ghost" type="submit">Guardar</Button>
  </form>
</section>
"""

MUTED_PRESSABLE = """<section>
  <button type="submit" class="font-mono text-sm uppercase text-muted-foreground">
    Activar
  </button>
</section>
"""

MUTED_ANCHOR = """<section>
  <a href="/studio/clientes" class="font-mono text-sm text-muted-foreground">Clientes</a>
</section>
"""

QUIET_SAYS_ITS_LEVEL = """<section>
  <a href="/studio/vuelos" class={studioButtonVariants({ variant: 'quiet' })}>Cancelar</a>
</section>
"""

MUTED_INSIDE_A_SENTENCE = """<section>
  <p>
    Para ampliar el equipo, <a href="/studio/soporte" class="text-muted-foreground">escríbenos</a>
    y lo vemos contigo.
  </p>
</section>
"""


ASCHILD_GHOST_IN_ASTRO = """<section>
  <Button asChild variant="ghost" className="border-control-border">
    <a href="/precios">Ver precios</a>
  </Button>
</section>
"""

ASCHILD_HYDRATED_IN_ASTRO = """<section>
  <Button size="lg" asChild client:visible>
    <a href="/lista-de-espera">Pedir acceso</a>
  </Button>
</section>
"""

ASCHILD_MERIDIAN_IN_ASTRO = """<section>
  <Button asChild variant="secondary">
    <a href="/studio/volar">Consultar tu punto</a>
  </Button>
</section>
"""

FRAMED_ACTION_IN_ASTRO = """<section>
  <MeridianAction href="/studio/volar" variant="secondary">Consultar tu punto</MeridianAction>
</section>
"""

BUTTON_WITHOUT_ASCHILD = """<section>
  <Button size="lg" client:visible>Guardar</Button>
</section>
"""


def test_an_aschild_ghost_in_an_astro_is_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one that was being served on `/precios` with the guard in green.

    Two findings, not one: it is also an unframed ghost navigation, and both are
    true at once. What this asserts is that the new signal names what the server
    WRITES, which is the half signal 3 could not see.
    """
    problems = _fire(tmp_path, monkeypatch, ASCHILD_GHOST_IN_ASTRO)
    aschild = [p for p in problems if "asChild" in p]
    assert len(aschild) == 1
    assert "BARE <a>" in aschild[0]


def test_a_client_directive_is_not_an_excuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Wave 77 read the failure as «only without a `client:`». It is not.

    The server render is un-hydrated by definition, so the anchor is written
    wrong before any JavaScript arrives — and hydration does not repair it,
    because the child is still not a React element. The finding says so out loud
    rather than staying silent on a directive that changes nothing.
    """
    problems = _fire(tmp_path, monkeypatch, ASCHILD_HYDRATED_IN_ASTRO)
    assert len(problems) == 1
    assert "client:visible` does not save it" in problems[0]


def test_an_aschild_on_a_meridian_variant_is_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shape wave 77 blessed, and it was never right.

    Wave 77 read it as framed-but-nested: `secondary` came out as a `<button>`
    with the anchor inside it, invalid HTML and two tab stops for one action.
    Wave 79 taught `MeridianButton` to honour `asChild` and the nesting went —
    but in an `.astro` the class still lands nowhere, because what `Slot` clones
    onto is the `StaticHtml` wrapper `@astrojs/react` puts around the slotted
    markup. Measured on the built `/`: `<astro-slot><a href="/lista-de-espera">…`,
    with no class. So the signal stays and the finding is now the BARE anchor for
    every variant, which is the same one `ghost` always produced.
    """
    problems = _fire(tmp_path, monkeypatch, ASCHILD_MERIDIAN_IN_ASTRO)
    assert len(problems) == 1
    assert "BARE <a>" in problems[0]
    assert "inside a <button> of the kit's own" in problems[0]


def test_the_astro_action_component_is_not_accused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The half that matters: the shape that WORKS has to pass.

    A signal that accused the fix as well as the failure would leave nothing to
    move to, and the tree would keep the `<Button asChild>` it already has.
    """
    assert _fire(tmp_path, monkeypatch, FRAMED_ACTION_IN_ASTRO) == []


def test_a_button_that_is_not_a_link_is_not_accused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`<Button>` without `asChild` renders its own `<button>` and is correct.

    The signal is about a link dressed as a button, not about the kit.
    """
    assert _fire(tmp_path, monkeypatch, BUTTON_WITHOUT_ASCHILD) == []


def _ghost_findings(problems: list[str]) -> list[str]:
    """Signal 3's findings only.

    Wave 78 added signal 5 and these probes are `.astro` with `asChild`, so they
    now trip BOTH — correctly: a ghost that navigates is unframed AND its class
    never reaches the anchor. Filtering keeps each test asserting the signal it
    was written for instead of counting the other one by accident.
    """
    return [p for p in problems if "ghost»/«link»" in p]


def test_an_unframed_ghost_navigation_is_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    problems = _ghost_findings(_fire(tmp_path, monkeypatch, GHOST_NAVIGATION))
    assert len(problems) == 1 and "ghost»/«link»" in problems[0]


def test_a_ghost_with_a_frame_is_not_accused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The half that matters: the fix is written at the CALL SITE.

    `components/ui/**` is vendored from the Meridian template and the rule about
    it is never editing the file, so the frame is added where the button is used.
    A signal that could not see that would be telling everyone to do the one
    thing the tree forbids.
    """
    assert _ghost_findings(_fire(tmp_path, monkeypatch, GHOST_WITH_A_FRAME)) == []


def test_a_ghost_chosen_at_runtime_is_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`variant={annual ? 'ghost' : 'default'}` was the billing-period switch.

    Only one of the two branches ever renders, and the one that did was the
    option you had NOT chosen — so the switch showed one button and one word.
    """
    assert len(_ghost_findings(_fire(tmp_path, monkeypatch, GHOST_AT_RUNTIME))) == 1


def test_a_ghost_that_submits_is_not_navigation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The signal is about NAVIGATION, which is what the verdict named."""
    assert _fire(tmp_path, monkeypatch, GHOST_THAT_SUBMITS) == []


def test_a_muted_pressable_is_caught(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    problems = _fire(tmp_path, monkeypatch, MUTED_PRESSABLE)
    assert len(problems) == 1 and "ink of the prose" in problems[0]


def test_a_muted_anchor_is_caught(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(_fire(tmp_path, monkeypatch, MUTED_ANCHOR)) == 1


def test_a_quiet_that_says_its_level_is_not_accused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`quiet` IS muted ink, on purpose, and it is the fourth level.

    The difference is that it says so. A guard that could not tell the two apart
    would be asking for the level to be deleted instead of named — and the level
    exists: cancel, discard and «no» answers.
    """
    assert _fire(tmp_path, monkeypatch, QUIET_SAYS_ITS_LEVEL) == []


def test_a_muted_link_inside_a_sentence_is_not_accused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same criterion as signal 1: prose on either side means it is not standing
    alone, and this product cites its sources on every screen."""
    assert _fire(tmp_path, monkeypatch, MUTED_INSIDE_A_SENTENCE) == []


# ── The two spellings of the same hierarchy ─────────────────────────────────


def test_both_spellings_of_a_level_are_counted() -> None:
    """`.btn-*` and `studioButtonVariants(...)` are the same four levels.

    They are the classes of `global.css` and the component form in
    `@/components/ui/button-studio`, pixel for pixel (see its header). A count
    that saw only the classes reported `/studio/volar` — which is written
    entirely in the second spelling — as a screen with no actions at all.
    """
    levels = inventory.count_levels(
        """
        <a class="btn-primary">a</a>
        <a class={studioButtonVariants()}>b</a>
        <a class={studioButtonVariants({ variant: 'outline' })}>c</a>
        <a class={`mt-4 ${studioButtonVariants({ variant: 'row' })}`}>d</a>
        <a class={studioButtonVariants({ variant: 'danger' })}>e</a>
        <a class={studioButtonVariants({ variant: 'quiet' })}>f</a>
        """
    )
    assert levels == {"primary": 2, "line": 1, "row": 1, "danger": 1, "quiet": 1}


def test_a_variant_chosen_at_RUNTIME_is_never_read_as_a_primary() -> None:
    """`{ variant: annual ? 'row' : 'outline' }` has no literal to read.

    Reading «no literal» as «the default» is what made `/studio/ajustes` report
    two filled actions in a section that has none — and an accusation on a
    correct screen is the first step towards nobody running this.
    """
    levels = inventory.count_levels(
        "<a class={studioButtonVariants({ variant: annual ? 'row' : 'outline' })}>x</a>"
    )
    assert levels["primary"] == 0


def test_a_capitalised_component_is_not_an_html_element() -> None:
    """`<Button asChild>` is not a `<button>`, and the match is case-sensitive.

    Case-insensitively, the marketing kit's wrapper matched the HTML element, so
    every call to action on the home page was counted as an unframed control —
    the opposite of the truth.
    """
    assert inventory.elements("<Button asChild><a href='/x'>Ir</a></Button>", "button") == []
    assert len(inventory.elements("<button type='submit'>Ir</button>", "button")) == 1


# ── Signal 6: a deletion that fires on the first press (wave 80) ────────────
#
# The five probes are the five shapes the studio writes, and all five are here
# because the guard has to be right in BOTH directions: a signal that only ever
# says yes gets switched off the first week, and one that accuses the screens
# that do stop and ask gets switched off the same day.

DELETE_ON_FIRST_PRESS = """<section>
  <li>
    <form method="POST">
      <input type="hidden" name="intent" value="borrar-pieza" />
      <button type="submit" class="btn-row btn-row-danger">QUITAR</button>
    </form>
  </li>
</section>
"""

DELETE_BEHIND_A_DETAILS = """<section>
  <li>
    <details>
      <summary class="btn-row">QUITAR</summary>
      <form method="POST">
        <input type="hidden" name="intent" value="borrar-pieza" />
        <button type="submit" class="btn-row-danger">QUITAR PIEZA</button>
      </form>
    </details>
  </li>
</section>
"""

DELETE_WITH_A_CANCEL_IN_THE_ROW = """<section>
  <li>
    <a href="/studio/spots/uno" class="btn-row">Cancelar</a>
    <form method="POST">
      <input type="hidden" name="intent" value="borrar-pieza" />
      <button type="submit" class="btn-row btn-row-danger">Sí, borrarla</button>
    </form>
  </li>
</section>
"""

DELETE_INSIDE_A_PANEL = """<section>
  <ActionButton panel="borrar" label="Borrar cliente" />
  <ActionPanel id="borrar" title="Borrar" closeHref="/studio/clientes">
    <form method="POST">
      <input type="hidden" name="intent" value="borrar-pieza" />
      <button type="submit" class="btn-danger">Borrar</button>
    </form>
  </ActionPanel>
</section>
"""

DELETE_WITH_A_NATIVE_CONFIRM = """<section>
  <li>
    <form method="POST">
      <input type="hidden" name="intent" value="borrar-pieza" />
      <button type="submit" class="btn-row-danger" onclick="return confirm('¿Seguro?')">
        QUITAR
      </button>
    </form>
  </li>
</section>
"""

SAVE_ON_FIRST_PRESS = """<section>
  <li>
    <form method="POST">
      <input type="hidden" name="intent" value="guardar" />
      <button type="submit" class="btn-row btn-row-danger">GUARDAR</button>
    </form>
  </li>
</section>
"""

_HANDLER = """---
if (Astro.request.method === 'POST') {
  if (intent === 'borrar-pieza') {
    await api.del(`/v1/repairs/${id}/parts/${part}`, token);
  }
}
---
"""


def _fire_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> list[str]:
    """The probe plus the frontmatter that makes its intent a DELETION."""
    return _fire(tmp_path, monkeypatch, _HANDLER + body)


def test_a_delete_on_the_first_press_is_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    problems = _fire_delete(tmp_path, monkeypatch, DELETE_ON_FIRST_PRESS)
    assert len(problems) == 1, problems
    assert "deletes on the first press" in problems[0]


@pytest.mark.parametrize(
    "probe",
    [
        DELETE_BEHIND_A_DETAILS,
        DELETE_WITH_A_CANCEL_IN_THE_ROW,
        DELETE_INSIDE_A_PANEL,
        DELETE_WITH_A_NATIVE_CONFIRM,
    ],
    ids=["details", "cancel-in-the-row", "action-panel", "native-confirm"],
)
def test_a_confirmed_delete_is_not_accused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, probe: str
) -> None:
    assert _fire_delete(tmp_path, monkeypatch, probe) == []


def test_a_danger_control_that_does_not_delete_is_not_accused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The half that keeps the signal honest about WHAT it is measuring.

    Danger paint is not a deletion — `/studio/vuelos` wears it on a couple of
    irreversible-but-not-deleting actions — and accusing those would make the
    guard an argument about colour.
    """
    assert _fire_delete(tmp_path, monkeypatch, SAVE_ON_FIRST_PRESS) == []


def test_a_delete_below_the_danger_level_is_the_written_blind_spot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Removing a crew assignment at HEAD, which this signal could NOT see.

    It deleted on the first press wearing `row` —the level of «Editar»— so the
    danger gate leaves it alone. Pinned as a test rather than left as a sentence
    in a docstring, because a blind spot nothing exercises is a blind spot that
    quietly becomes a bug report.
    """
    below = DELETE_ON_FIRST_PRESS.replace("btn-row btn-row-danger", "btn-row")
    assert _fire_delete(tmp_path, monkeypatch, below) == []
