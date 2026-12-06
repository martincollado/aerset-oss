# SPDX-License-Identifier: AGPL-3.0-or-later
"""The house checklists have ONE content, and the two copies of it cannot drift.

Issue #229. The catalogue is written twice on purpose and there is no way around
it: a migration may not import from the domain (the rule this repository already
applies in 0084), and the domain may not import from a migration. So
`aerset_domain/checklists.py` holds the readable copy and migration 0094 holds
the one that is actually seeded, and this file reads the MIGRATION with `ast` and
crosses the two in both directions — the shape of `test_one_click_questions.py`.

What is pinned here, and each one is a decision somebody could undo by accident:

- the two copies are the same list, key by key and word by word;
- every house line is `OPERATIONAL`, because these are one operator's criteria and
  not regulation — and the one that is not would have to carry a source and a date;
- the generalisations survive: no `modo N`, no `Airdata`;
- the keys are unique and namespaced by moment, which is what
  `checklist_items.item_key` relies on to tell the three apart;
- the sentence a ticked list is allowed to say does not grant permission (#223),
  **in every language it exists in**;
- and, since issue #248, the ENGLISH half: every house point has a translation,
  the two copies of THAT are crossed as well (migration **0119** holds the seeded
  one, keyed by the item's stable key), the owner's figures survive the crossing
  and so do the two generalisations of 0094 — «modo N» and «Airdata» must not
  come back in through a translation.

The probes at the bottom are what stop this passing vacuously, which is the
failure this repository has already paid for twice (the empty `on.push.paths` of
#196, the blind comment stripper of #214).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from test_no_promises import CONSTRUCTIONS

from aerset_domain.checklists import (
    HOUSE_LABELS,
    HOUSE_TEMPLATES,
    LABEL_I18N_KEY,
    PREFIX_BY_MOMENT,
    SUGGESTS_THE_LOGBOOK,
    ChecklistSummary,
    house_label,
    is_house_key,
    label_from_item,
    moment_of,
    summarise,
)
from aerset_domain.enums import ChecklistBacking, ChecklistKind

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps/api/alembic/versions/0094_checklists_declare_their_backing.py"
#: The ENGLISH half, seeded by its own migration (issue #248). Two files and not
#: one because 0094 already ran everywhere: an environment cannot be asked to
#: re-run it, so the translation arrives as an additive migration keyed on the
#: stable `key` of every point.
MIGRATION_EN = ROOT / "apps/api/alembic/versions/0119_the_house_points_speak_english.py"


def _migration_catalogue() -> dict[str, list[tuple[str, str, str]]]:
    """Read 0094's `HOUSE_TEMPLATES` as data, without importing Alembic.

    `ast.literal_eval` and not a regex: the migration's copy is a nested literal,
    and a regex over it would silently stop matching the day somebody reflows it.
    """
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    blocks: dict[str, object] = {}
    house: object = None
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name):
            continue
        if target.id in ("_PRESHOOT", "_PREFLIGHT", "_POSTFLIGHT"):
            blocks[target.id] = ast.literal_eval(node.value)
        elif target.id == "HOUSE_TEMPLATES":
            # The list references the three names above, so it is walked by hand
            # rather than literal_eval'd.
            assert isinstance(node.value, ast.List)
            house = node.value

    assert house is not None, "0094 does not declare HOUSE_TEMPLATES"
    out: dict[str, list[tuple[str, str, str]]] = {}
    for element in house.elts:
        assert isinstance(element, ast.Tuple)
        kind = ast.literal_eval(element.elts[0])
        block_name = element.elts[4]
        assert isinstance(block_name, ast.Name)
        flat: list[tuple[str, str, str]] = []
        for section, lines in blocks[block_name.id]:
            for key, label in lines:
                flat.append((key, section, label))
        out[kind] = flat
    return out


def _migration_english() -> dict[str, str]:
    """Read 0119's `LABELS_EN` as data, without importing Alembic.

    Same `ast` route as the Spanish half above and for the same reason: a regex
    over a reflowed literal stops matching in silence, and a catalogue that comes
    back empty leaves every cross below green for ever. The probe at the bottom
    is what stops that.
    """
    tree = ast.parse(MIGRATION_EN.read_text(encoding="utf-8"))
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "LABELS_EN"
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("0119 does not declare LABELS_EN")


@pytest.fixture(scope="module")
def from_migration() -> dict[str, list[tuple[str, str, str]]]:
    return _migration_catalogue()


@pytest.fixture(scope="module")
def english_from_migration() -> dict[str, str]:
    return _migration_english()


def test_the_migration_seeds_exactly_what_the_domain_declares(from_migration):
    """Both directions. A line added to one copy and not the other is a template
    that reads one way in `/studio/normativa` and seeds another in production."""
    from_domain = {
        template.kind: [(i.key, i.section, i.label) for i in template.items]
        for template in HOUSE_TEMPLATES
    }
    assert set(from_domain) == set(from_migration)
    for kind in from_domain:
        assert from_domain[kind] == from_migration[kind], (
            f"the {kind} template differs between aerset_domain/checklists.py and 0094"
        )


def test_every_house_point_has_an_ENGLISH_label():
    """The bug of issue #248 stated over the data.

    A point with no translation is not a compile error at the boundary the
    dataclass guards — `label_en` has no default, so a line added with no English
    is a `TypeError` at import — but a point translated to the EMPTY STRING would
    walk past that and print nothing at all inside an English studio. This is the
    half the type cannot hold.
    """
    for template in HOUSE_TEMPLATES:
        for item in template.items:
            assert item.label_en.strip(), item.key
            assert item.label_en != item.label, (
                f"{item.key} has the Spanish in its English slot; an identical "
                "translation is the only mechanical signal a forgotten one leaves"
            )


def test_the_english_of_the_migration_is_the_english_of_the_domain(english_from_migration):
    """Both directions, key by key and word by word.

    The failure this catches is the one the Spanish cross already catches on the
    other half: a point re-worded in one copy and not the other seeds one text in
    production and shows another in `/studio/normativa`.
    """
    from_domain = {i.key: i.label_en for t in HOUSE_TEMPLATES for i in t.items}
    assert set(from_domain) == set(english_from_migration), (
        "the set of translated keys differs between aerset_domain/checklists.py and 0119"
    )
    for key, english in from_domain.items():
        assert english == english_from_migration[key], key


def test_the_translation_table_is_keyed_by_a_key_that_exists(english_from_migration):
    """0119 is keyed on `key` and not on position, which is the whole point of
    0094. A key in the table that nobody publishes is a translation that never
    reaches a screen and that nothing ever cleans up."""
    published = {i.key for t in HOUSE_TEMPLATES for i in t.items}
    assert set(english_from_migration) <= published, sorted(set(english_from_migration) - published)


def test_the_generalisations_of_0094_survive_the_TRANSLATION():
    """«modo N» and «Airdata» were generalised out of the Spanish for reasons that
    do not stop applying in English — one names a manufacturer's label, the other
    a paid third party we have no relationship with. A translator working from the
    Spanish would not put them back; a translator working from the owner's
    original scan would."""
    english = " ".join(i.label_en for t in HOUSE_TEMPLATES for i in t.items)
    assert not re.search(r"\bairdata\b", english, re.IGNORECASE)
    assert not re.search(r"\bmode\s+N\b", english)
    assert "manufacturer's normal flight mode" in english
    assert "extract the flight LOG and analyse it" in english


def test_the_owners_figures_survive_the_translation():
    """The 8 and the 14 are the owner's criterion. A translation that rounded them
    into «plenty of satellites» would be rewriting somebody's operating criterion,
    which is exactly what the backing class exists to make unnecessary."""
    english = [i.label_en for t in HOUSE_TEMPLATES for i in t.items]
    assert any("8 as a minimum, 14 or more" in label for label in english)


def test_a_label_resolves_by_KEY_and_falls_back_to_the_spanish():
    """The rule an instantiated row is served with (`_item_out` in the API).

    The three `None` cases are the other two classes of text: a tenant's own line,
    a line typed by hand into a shoot, and a house key we have retired. All three
    fall back to what is stored, which is what the pilot actually ticked.
    """
    key = "preflight.safety.satellites"
    assert house_label(key, "en") == HOUSE_LABELS[key]["en"]
    assert house_label(key, "es") == HOUSE_LABELS[key]["es"]
    assert house_label("own.3", "en") is None
    assert house_label(None, "en") is None
    assert house_label("preflight.retired.point", "en") is None
    assert is_house_key(key) and not is_house_key("own.3") and not is_house_key(None)


def test_a_template_item_resolves_off_the_ROW_it_is_served_from():
    """The rule the templates listing is served with (`_template_out`).

    A tenant's own item carries no `label_i18n`, so the third class of text comes
    out as typed with no branch naming it. That is the property, not a side
    effect: the day a tenant writes an English template, it stays English for a
    Spanish reader, because it is theirs.
    """
    house = {"key": "preflight.setup.pad", "label": "Preparar el landing pad", "sort": 0}
    house[LABEL_I18N_KEY] = {"en": "Set up the landing pad"}
    assert label_from_item(house, "en") == "Set up the landing pad"
    assert label_from_item(house, "es") == "Preparar el landing pad"

    own = {"key": "own.0", "label": "Revisar el trípode", "sort": 0}
    assert label_from_item(own, "en") == "Revisar el trípode"
    assert label_from_item(own, "es") == "Revisar el trípode"

    # JSONB is hand-editable, and this is where a hand-edited row reaches a
    # screen. Anything that is not a non-empty string is the stored label.
    assert label_from_item({"label": "X", LABEL_I18N_KEY: {"en": ""}}, "en") == "X"
    assert label_from_item({"label": "X", LABEL_I18N_KEY: "en"}, "en") == "X"
    assert label_from_item({LABEL_I18N_KEY: {"en": "Y"}}, "es") == ""


def test_the_three_moments_are_the_three_kinds():
    assert {t.kind for t in HOUSE_TEMPLATES} == {k.value for k in ChecklistKind}
    assert set(PREFIX_BY_MOMENT) == {k.value for k in ChecklistKind}


def test_every_house_line_is_an_OPERATING_CRITERION_and_says_so():
    """Not one of the owner's lines is presented as a legal requirement.

    The other half is the one that costs: a line that DID claim a source would
    have to carry it, and the database refuses it otherwise (migration 0094). So
    the failure this catches is the cheap one — somebody marking a line `SOURCED`
    here and leaving the source for later.
    """
    for template in HOUSE_TEMPLATES:
        for item in template.items:
            assert item.backing is ChecklistBacking.OPERATIONAL, item.key
            assert item.source_url is None and item.reviewed_at is None, item.key


def test_a_sourced_line_would_have_to_carry_its_source_and_its_date():
    """The rule stated over the data, so it holds for whatever gets added later.

    This is what the DB `CHECK` enforces; here it is asserted over the catalogue
    itself, because the catalogue is what a person edits.
    """
    for template in HOUSE_TEMPLATES:
        for item in template.items:
            if item.backing is ChecklistBacking.SOURCED:
                assert item.source_url, item.key
                assert item.reviewed_at, item.key


def test_the_owners_ecosystem_specific_wording_stays_generalised():
    """«modo N» and «Airdata» name one manufacturer and one paid third party.

    Textual, so it has the usual blind spot — a new way of naming a brand walks
    past it. What it does hold is the two that were actually generalised, which
    is what a well-meaning revert would put back.
    """
    labels = " ".join(i.label for t in HOUSE_TEMPLATES for i in t.items)
    assert not re.search(r"\bairdata\b", labels, re.IGNORECASE)
    assert not re.search(r"\bmodo\s+N\b", labels)
    assert "modo de vuelo normal del fabricante" in labels
    assert "extraer el LOG del vuelo y analizarlo" in labels


def test_the_owners_own_figures_are_not_rewritten():
    """The 8/14 satellites are the owner's criterion and stay his.

    Rewriting somebody's operating criterion to sound more official is exactly
    what the backing class exists to make unnecessary.
    """
    labels = [i.label for t in HOUSE_TEMPLATES for i in t.items]
    assert any("8 como mínimo, 14 o más" in label for label in labels)


def test_keys_are_unique_and_namespaced_by_moment():
    """`checklist_items.item_key` tells the three moments apart by prefix, and
    the tenant's per-item switch keys on this string. A duplicate would switch off
    two lines at once; a stray prefix would put a line in the wrong moment."""
    seen: set[str] = set()
    for template in HOUSE_TEMPLATES:
        prefix = PREFIX_BY_MOMENT[template.kind]
        for item in template.items:
            assert item.key.startswith(prefix), item.key
            assert item.key not in seen, item.key
            assert len(item.key) <= 80, item.key
            seen.add(item.key)
            assert moment_of(item.key) == template.kind


def test_the_logbook_pointer_names_a_line_that_exists():
    """A constant naming a key nobody publishes is a pointer that never fires,
    and it fails silently — the shoot screen would simply stop offering it."""
    keys = {i.key for t in HOUSE_TEMPLATES for i in t.items}
    assert SUGGESTS_THE_LOGBOOK in keys
    assert moment_of(SUGGESTS_THE_LOGBOOK) == "POSTFLIGHT"


def test_a_hand_written_line_belongs_to_no_moment():
    assert moment_of(None) is None
    assert moment_of("own.3") is None


# ---------------------------------------------------------------------------
# The sentence
# ---------------------------------------------------------------------------


#: IMPORTED from `test_no_promises.py` rather than transcribed. That sweep
#: already covers `aerset_domain` as a tree, so the labels are protected either
#: way; what is checked here is the SENTENCE with every real pattern, built by
#: hand rather than read off disk — and importing means the two can never
#: disagree about what a forbidden shape is.
class _Row:
    def __init__(self, state: str, item_key: str | None = None):
        self.state = state
        self.item_key = item_key


@pytest.mark.parametrize("locale", ["es", "en"])
def test_a_completed_checklist_states_the_TICKS_and_never_the_flight(locale):
    """Issue #223 at its sharpest: the moment every line is ticked is exactly when
    a product is tempted to say something it cannot know.

    Run over EVERY language the sentence exists in (issue #248). `CONSTRUCTIONS`
    is the flat merge of the per-language catalogues, so every shape of both
    languages runs over both sentences — which is the sweep's own rule, and it is
    what makes the English half cost nothing to guard.
    """
    done = summarise([_Row("DONE", "preflight.setup.pad"), _Row("DONE", "preflight.setup.props")])
    assert done.pending == 0 and done.percent == 100
    sentence = done.sentence_in(locale)
    for name, (pattern, _) in CONSTRUCTIONS.items():
        assert not re.search(pattern, sentence, re.IGNORECASE), (
            f"the {locale} sentence of a completed checklist falls into «{name}»"
        )
    assert ("recorded as ticked by you" if locale == "en" else "marcados por ti") in (
        sentence.lower()
    )


def test_the_two_wordings_of_the_sentence_are_two_wordings():
    """A language that answered the Spanish would be a translation nobody wrote,
    and it would look exactly like a working one from the outside."""
    done = summarise([_Row("DONE", "preflight.setup.pad")])
    assert done.sentence_in("en") != done.sentence_in("es")
    assert summarise([]).sentence_in("en") != summarise([]).sentence_in("es")


def test_a_language_we_do_not_serve_falls_to_spanish():
    """The direction the whole product takes (`language.resolve`): a sentence in
    the wrong language is recoverable, half a sentence in each is not."""
    done = summarise([_Row("DONE", "preflight.setup.pad")])
    assert done.sentence_in("de") == done.sentence_in("es")  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


def test_the_summary_counts_and_names_the_moments_it_saw():
    state = summarise(
        [
            _Row("DONE", "preflight.setup.pad"),
            _Row("TODO", "postflight.home.card"),
            _Row("TODO", None),
        ]
    )
    assert (state.total, state.ticked, state.pending) == (3, 1, 2)
    assert state.moments == ("PREFLIGHT", "POSTFLIGHT")
    assert state.percent == 33


def test_an_empty_shoot_says_it_is_empty_and_divides_by_nothing():
    empty = summarise([])
    assert empty.percent == 0
    assert "no tiene ninguna checklist" in empty.sentence_in("es")
    assert "no operational checklist" in empty.sentence_in("en")


# ---------------------------------------------------------------------------
# Probes — a sweep that cannot go red proves nothing
# ---------------------------------------------------------------------------


def test_the_cross_with_the_migration_would_notice_a_changed_line(from_migration):
    """Break one label in the copy read from the migration and the comparison has
    to fail. Without this, a parser that quietly returned an empty catalogue
    would leave the drift check green for ever."""
    tampered = {k: list(v) for k, v in from_migration.items()}
    key, section, label = tampered["PREFLIGHT"][0]
    tampered["PREFLIGHT"][0] = (key, section, label + " (editado)")
    from_domain = {t.kind: [(i.key, i.section, i.label) for i in t.items] for t in HOUSE_TEMPLATES}
    assert from_domain["PREFLIGHT"] != tampered["PREFLIGHT"]


def test_the_permission_sweep_would_catch_a_sentence_that_granted_it():
    """A check over an empty pattern set passes for ever. This synthesises the
    sentence somebody would be tempted to write when everything is ticked, and
    requires the imported catalogue to see it."""
    tempting = "Todo en regla: ya puedes volar."
    assert any(
        re.search(pattern, tempting, re.IGNORECASE) for pattern, _ in CONSTRUCTIONS.values()
    ), "the catalogue imported from test_no_promises stopped recognising a concession"
    real = ChecklistSummary(total=1, ticked=1, pending=0, moments=())
    for locale in ("es", "en"):
        assert not any(
            re.search(pattern, real.sentence_in(locale), re.IGNORECASE)
            for pattern, _ in CONSTRUCTIONS.values()
        )


def test_the_english_probe_bites_too():
    """The English half of the probe above. Without it the per-language catalogue
    could lose its English block and this file would keep passing on a sentence
    nobody was checking any more — the vacuity of #196, one language at a time."""
    tempting = "All set: you are free to fly."
    assert any(
        re.search(pattern, tempting, re.IGNORECASE) for pattern, _ in CONSTRUCTIONS.values()
    ), "the catalogue imported from test_no_promises stopped recognising an English concession"


def test_the_english_cross_would_notice_a_changed_line(english_from_migration):
    """The probe for the second `ast` reader. A parser that quietly returned an
    empty table would leave `test_the_english_of_the_migration_is_the_english_of_the_domain`
    green for ever — which is the failure this file already pays a probe for on
    the Spanish half."""
    assert english_from_migration, "0119's LABELS_EN came back empty"
    tampered = dict(english_from_migration)
    key = next(iter(tampered))
    tampered[key] = tampered[key] + " (edited)"
    from_domain = {i.key: i.label_en for t in HOUSE_TEMPLATES for i in t.items}
    assert from_domain[key] != tampered[key]
