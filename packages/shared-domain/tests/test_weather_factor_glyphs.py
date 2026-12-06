# SPDX-License-Identifier: AGPL-3.0-or-later
"""The weather factor is a JOIN KEY, and it is now spelled like one.

Issue **#226**. `flight_conditions.assess` emits a `factor` and THREE things
downstream read it: `WeatherIcon.astro` looks a GLYPH up by it, and the two shoot
screens look a HEADING up by it in the message catalogue.

    const FACTOR_GLYPH: Record<string, Glyph> = { WIND: 'wind', … };
    …(factor ? (FACTOR_GLYPH[factor] ?? null) : null)

**`?? null` is the whole reason this file exists.** A factor the map does not
carry produces no icon and no error: the concern still paints, one glyph short,
and nothing anywhere goes red.

## What changed on 2026-08-24, and why it was one commit

The values used to be the Spanish words themselves — `Viento`, `Rachas`, `Frío`
— so the same string was the lookup key AND the caption. That is the shape this
file was originally written to lock: a translation wave that edited those six
strings in place would have blanked the icons silently.

Re-keying them to `WIND`/`GUSTS`/… is a **WIRE** change, so it moved with the
payload, with `api.ts::WeatherFactor`, with `FACTOR_GLYPH` and with the two
screens that print the heading — half of that is `undefined` rendering as a
heading in production. This file moved with it, in the same step, and it now
crosses THREE vocabularies instead of one:

  1. the enum against `FACTOR_GLYPH` (both directions),
  2. the enum against `WeatherMessages.factors` in **every** locale (both
     directions) — the direction the enum alone cannot see is a factor with a
     glyph and no word, which paints an icon with nothing beside it,
  3. **the Spanish words against a baseline transcribed from the enum's old
     values**, so «lo que pinta la pantalla no cambia una letra en es» is an
     assertion and not a claim.

## Why the two web files are read TEXTUALLY

The same reason `test_plan_limits_web.py` and `test_rate_limits.py` read theirs:
nothing can import a `.astro` component or a `.ts` catalogue from Python, the
vocabularies live in runtimes that cannot see each other, and the copies are the
price. Both readers take the declaration and not the whole file, so a factor name
appearing in a comment cannot make this pass — and both have a probe that fails
if the reader stops finding anything at all (#196).
"""

from __future__ import annotations

import re

import pytest
from test_comment_stripping import ROOT, strip_comments

from aerset_domain.flight_conditions import Factor

ICON = ROOT / "apps" / "web" / "src" / "components" / "WeatherIcon.astro"
I18N = ROOT / "apps" / "web" / "src" / "lib" / "i18n"

#: Every locale catalogue the studio can be served in. Read from the directory
#: rather than listed, so a language added without its six factor names is red
#: here instead of being an icon with nothing beside it on somebody's screen.
LOCALE_FILES = sorted(p for p in I18N.glob("*.ts") if p.stem in {"es", "en"})

#: The six Spanish words, transcribed by hand from `flight_conditions.Factor` as
#: it stood BEFORE the re-key — when they were the enum's own values. This is the
#: «Castellano SERVIDO byte a byte» half: the screen prints these through the
#: catalogue now, and it has to print exactly what it printed before.
SPANISH_BASELINE = {
    "WIND": "Viento",
    "GUSTS": "Rachas",
    "RAIN": "Lluvia",
    "VISIBILITY": "Visibilidad",
    "COLD": "Frío",
    "HEAT": "Calor",
}

#: The two factors issue #287 added. They never had a Spanish enum value to be
#: transcribed from, so their baseline is the word they were born with.
SPANISH_ADDED_BY_287 = {
    "WIND_ALOFT": "Viento en altura",
    "SHEAR": "Cizalladura",
}


def _glyph_map() -> dict[str, str]:
    """The `FACTOR_GLYPH` object, as declared.

    Read with the comments stripped: the block above that declaration explains
    which glyph each factor borrows and names all six of them in prose, so a
    reader that did not strip would find every key whatever the map said.
    """
    source = strip_comments(ICON.read_text(encoding="utf-8"), lines="line_openers")
    match = re.search(r"const FACTOR_GLYPH: Record<string, Glyph> = \{(.*?)\}", source, re.S)
    assert match, "`FACTOR_GLYPH` is no longer declared as an object literal in WeatherIcon.astro"
    return dict(re.findall(r"([A-Z_]+)\s*:\s*'([a-z]+)'", match.group(1)))


def _factor_labels(locale: str) -> dict[str, str]:
    """The `factors:` block of one locale's `weather` section.

    Anchored on the block and not on the file: `es.ts` is 2.000-odd lines of copy
    and several other blocks carry a `WIND`-shaped key nowhere near this one.
    """
    path = I18N / f"{locale}.ts"
    source = strip_comments(path.read_text(encoding="utf-8"), lines="line_openers")
    match = re.search(r"\n    factors: \{(.*?)\n    \},", source, re.S)
    assert match, f"`factors` is no longer declared as an object literal in {path.name}"
    return dict(re.findall(r"([A-Z_]+)\s*:\s*'([^']*)'", match.group(1)))


class TestTheReadersAreNotLookingAtNothing:
    """A regex that matches nothing is green for ever (#196)."""

    def test_the_glyph_map_reader_finds_six(self) -> None:
        found = _glyph_map()
        assert len(found) >= 6, f"only {len(found)} factors read from the map: {sorted(found)}"

    @pytest.mark.parametrize("path", LOCALE_FILES, ids=lambda p: p.stem)
    def test_the_catalogue_reader_finds_six(self, path) -> None:
        found = _factor_labels(path.stem)
        assert len(found) >= 6, f"{path.name}: only {len(found)} read: {sorted(found)}"

    def test_the_locale_sweep_found_the_catalogues(self) -> None:
        assert {p.stem for p in LOCALE_FILES} == {"es", "en"}


class TestEveryFactorHasAGlyph:
    def test_every_factor_the_engine_emits_has_one(self) -> None:
        """The direction that goes silently wrong: a factor with no icon.

        `FACTOR_GLYPH[factor] ?? null` answers `null` and the concern paints one
        glyph short, with nothing in the console and nothing in the network tab.
        """
        found = _glyph_map()
        missing = sorted(f.value for f in Factor if f.value not in found)
        assert not missing, (
            f"these factors are emitted and have no glyph: {missing}. The factor is "
            "a join key: it moves with the payload, `api.ts`, this map and the two "
            "screens that print its heading, or not at all"
        )

    def test_the_map_carries_no_glyph_for_a_factor_nothing_emits(self) -> None:
        """The other direction, which rots rather than breaks.

        A key nothing sends is a line somebody maintains and a reader trusts. It
        is also how a stale spelling survives a rename: the old key sits there
        looking like it works.
        """
        emitted = {f.value for f in Factor}
        orphans = sorted(k for k in _glyph_map() if k not in emitted)
        assert not orphans, f"glyphs for factors the engine does not emit: {orphans}"


class TestEveryFactorHasAWordInEveryLanguage:
    @pytest.mark.parametrize("path", LOCALE_FILES, ids=lambda p: p.stem)
    def test_every_factor_the_engine_emits_has_a_label(self, path) -> None:
        """The half the glyph cross cannot see: an icon with nothing beside it.

        `copy.factors[c.factor]` on a key the catalogue does not carry renders as
        the empty string — a bare glyph in a `<span>` sized for a heading, with
        no error anywhere.
        """
        found = _factor_labels(path.stem)
        missing = sorted(f.value for f in Factor if not found.get(f.value))
        assert not missing, f"{path.name}: emitted with no label: {missing}"

    @pytest.mark.parametrize("path", LOCALE_FILES, ids=lambda p: p.stem)
    def test_the_catalogue_carries_no_label_nothing_emits(self, path) -> None:
        emitted = {f.value for f in Factor}
        orphans = sorted(k for k in _factor_labels(path.stem) if k not in emitted)
        assert not orphans, f"{path.name}: labels for factors nothing emits: {orphans}"


class TestTheSpanishScreenDidNotMove:
    def test_the_six_words_are_the_enums_old_values(self) -> None:
        """«lo que pinta la pantalla no cambia una letra en es», asserted.

        The words moved from the engine's values to the interface catalogue.
        What a Spanish reader sees under a concern is the same six strings, and
        this is the only place that says so — comparing the catalogue with the
        enum would now compare it with `WIND`.
        """
        assert _factor_labels("es") == SPANISH_BASELINE | SPANISH_ADDED_BY_287

    def test_the_baseline_is_not_comparing_a_catalogue_with_itself(self) -> None:
        """The probe: the two languages have to actually differ.

        Without it, an English catalogue transcribed out of the Spanish would
        pass every assertion above while the product answered Spanish to
        everybody — the mistake a tired reviewer makes, and the one with no other
        symptom.
        """
        english = _factor_labels("en")
        for key, word in SPANISH_BASELINE.items():
            assert english[key] != word, key


class TestTheVocabularyItself:
    def test_the_eight_are_still_eight_and_still_distinct(self) -> None:
        """Two members sharing a value would collapse two concerns into one lookup.

        Six until #287 added the wind at the shoot's height and the shear.
        """
        values = [f.value for f in Factor]
        assert len(values) == len(set(values)) == 8, values

    def test_the_value_is_the_member_name(self) -> None:
        """The asymmetry `Factor`'s docstring used to write down, now resolved.

        A member name is an IDENTIFIER (#222) and the value used to be the
        Spanish caption, which made the same string do two jobs. They are the
        same string now and it is an identifier: `WIND`, not `Viento`.
        """
        for factor in Factor:
            assert factor.value == factor.name, factor
            assert factor.value.isascii() and factor.value.isupper(), factor.value
