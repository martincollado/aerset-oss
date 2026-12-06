# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's own refusals say the same thing in both languages.

Issue **#520**, owner decision of 2026-10-31, lifting what chapter 048 kept
Spanish: the team cap, the two removal brakes, Better Auth's rejections (by code),
a studio's address and an account's name now live in the catalogue
(`studioRefusals`) and are composed with the `locale` of whoever will read them.

The compiler already refuses a locale short of a KEY. What it cannot see, and
this file checks, is the other two ways for a translation to be wrong without any
error anywhere:

  - **a placeholder that did not make the trip.** `{n}`, `{plan}`, `{cap}`… are
    replaced by code, so a sentence that lost its `{cap}` in English prints the
    template or silently drops the number, and nothing is red;
  - **Spanish left inside the English half**, which is what half a translation
    looks like. The plan NAMES (Gratis, Piloto, Estudio, Productora) are not in
    this block on purpose: they are interpolated from `planes.ts`.
"""

from __future__ import annotations

import re

from test_comment_stripping import ROOT, strip_comments

I18N = ROOT / "apps" / "web" / "src" / "lib" / "i18n"

_SPANISH_MARK = re.compile(r"[áéíóúñÁÉÍÓÚÑ¿¡«»]")
_LITERAL = re.compile(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"")


def _block(name: str) -> str:
    source = strip_comments((I18N / name).read_text(encoding="utf-8"), lines="line_openers")
    start = source.index("\n  studioRefusals: {")
    end = source.index("\n  },\n", start)
    return source[start:end]


def _entries(block: str) -> dict[str, str]:
    """`path -> sentence` for every string of the block, by its dotted key path."""
    out: dict[str, str] = {}
    path: list[tuple[int, str]] = []
    lines = block.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        m = re.match(r"([A-Za-z_]+):\s*\{$", stripped)
        if m:
            while path and path[-1][0] >= indent:
                path.pop()
            path.append((indent, m.group(1)))
        else:
            m = re.match(r"([A-Za-z_]+):\s*(.*)$", stripped)
            if m:
                while path and path[-1][0] >= indent:
                    path.pop()
                key, rest = m.group(1), m.group(2)
                if not rest:  # the sentence is on the next line
                    i += 1
                    rest = lines[i].strip()
                lit = _LITERAL.search(rest)
                if lit:
                    value = lit.group(1) if lit.group(1) is not None else lit.group(2)
                    out[".".join([p[1] for p in path] + [key])] = value
        i += 1
    return out


def test_both_languages_carry_the_same_sentences() -> None:
    es, en = _entries(_block("es.ts")), _entries(_block("en.ts"))
    assert len(es) >= 64, f"the reader found only {len(es)} sentences: the shape of the block moved"
    assert set(es) == set(en), sorted(set(es) ^ set(en))


def test_every_placeholder_made_the_trip() -> None:
    es, en = _entries(_block("es.ts")), _entries(_block("en.ts"))
    lost = {
        key: (sorted(re.findall(r"\{\w+\}", es[key])), sorted(re.findall(r"\{\w+\}", en[key])))
        for key in es
        if sorted(re.findall(r"\{\w+\}", es[key])) != sorted(re.findall(r"\{\w+\}", en[key]))
    }
    assert not lost, f"a placeholder is missing on one side: {lost}"


def test_the_english_half_carries_no_spanish() -> None:
    en = _entries(_block("en.ts"))
    marked = {key: value for key, value in en.items() if _SPANISH_MARK.search(value)}
    assert not marked, f"Spanish inside the English catalogue: {marked}"


def test_nothing_was_left_untranslated() -> None:
    es, en = _entries(_block("es.ts")), _entries(_block("en.ts"))
    # `Google` is the one proper name in the block; everything else has to differ.
    same = [key for key in es if es[key] == en[key] and es[key] != "Google"]
    assert not same, f"identical in both languages: {same}"
