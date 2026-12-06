# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answer of «Preguntar» as it is HEARD: plain text, and units said in full (#341).

The assistant's chat answers in Markdown because the chat paints it. «Preguntar», in
«Rodando», does not paint: it prints the answer as plain text on a card and reads it
aloud. The owner's capture of 2026-10-01 is what happens when the two meet — the card
showed «de **1,97 m/s** con rachas máximas de **3,8 m/s**», asterisks and all, and the
voice read the same string.

The cause is fixed where it starts: the turn goes to the assistant in VOICE mode and
the prompt asks for spoken prose (`apps/agent/src/aerset_agent/prompt.py`). This
module is the DEFENCE behind it, run by the API before the text is returned and before
it is synthesised, because a model told «no Markdown» still writes a `**` now and then
and a pilot mid-flight is the wrong reader to find out on.

Two pure functions, no I/O:

* `plain_text` takes the Markdown out and KEEPS THE WORDS: `**x**` → «x», `[x](y)` →
  «x», a list item → a sentence, a fence → its content. It never rewrites a figure and
  never drops a sentence: what the model said is what is shown, minus the markup.
* `speakable` spells the units after a number («10,7 m/s» → «10,7 metros por
  segundo»), so the synthesiser does not say «eme barra ese». It is applied to what is
  SPOKEN only; the card keeps the text as written.

`apps/web/src/lib/spoken-text.ts` is the same pair for the browser's own voice and
for the card, and `test_spoken_answer.py` pins this one.
"""

from __future__ import annotations

import re

# --- Markdown out --------------------------------------------------------------------

_FENCE = re.compile(r"^\s*(?:```|~~~).*$", re.MULTILINE)
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_REF_LINK = re.compile(r"\[([^\]]+)\]\[[^\]]*\]")
_AUTOLINK = re.compile(r"<((?:https?|mailto):[^>\s]+)>")
#: A citation number of the chat («[2]», «[1, 3]»): it points at a list nobody hears.
_CITATION = re.compile(r"\s?\[\d+(?:\s*[,\u2013-]\s*\d+)*\]")
_INLINE_CODE = re.compile(r"`+([^`]*)`+")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_QUOTE = re.compile(r"^\s{0,3}>\s?", re.MULTILINE)
_RULE = re.compile(r"^\s{0,3}(?:[-*_]\s*){3,}$", re.MULTILINE)
_BULLET = re.compile(r"^\s*(?:[-*+•·]|\d{1,3}[.)])\s+", re.MULTILINE)
_TABLE_DIVIDER = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$", re.MULTILINE)
_STRONG = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", re.DOTALL)
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~", re.DOTALL)
_EM_STAR = re.compile(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])")
_EM_UNDER = re.compile(r"(?<![\w_])_(?=\S)([^_\n]+?)(?<=\S)_(?![\w_])")
#: What survives the pairs: a lone `**`, a stray `*`, a `#` glued to a word.
_LEFTOVER = re.compile(r"\*+|(?<!\S)#+(?=\S)|~~")
#: An identifier's underscore (`flight_requirements`) is read as a space.
_SNAKE = re.compile(r"(?<=\w)_(?=\w)")
_SENTENCE_END = re.compile(r"[.!?…:;»”)]$")


def _table_row(line: str) -> str:
    """`| Viento | 5 m/s |` → «Viento, 5 m/s»."""
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    return ", ".join(c for c in cells if c)


def plain_text(text: str) -> str:
    """The same words with no Markdown, as ONE paragraph of prose.

    Lines (list items, table rows, headings) become sentences: a line that does not
    end in punctuation gets a full stop, so «Viento medio 5 m/s» and «Rachas 7» are
    not read as one run-on clause. Whitespace is collapsed. Idempotent.
    """
    if not text:
        return ""
    out = text.replace("\r\n", "\n")
    out = _FENCE.sub("", out)
    out = _TABLE_DIVIDER.sub("", out)
    out = "\n".join(_table_row(line) if line.count("|") >= 2 else line for line in out.split("\n"))
    out = _IMAGE.sub(r"\1", out)
    out = _LINK.sub(r"\1", out)
    out = _REF_LINK.sub(r"\1", out)
    out = _AUTOLINK.sub(r"\1", out)
    out = _CITATION.sub("", out)
    out = _INLINE_CODE.sub(r"\1", out)
    out = _RULE.sub("", out)
    out = _HEADING.sub("", out)
    out = _QUOTE.sub("", out)
    out = _BULLET.sub("", out)
    # Pairs until none is left: `***x***` is a strong inside an emphasis.
    for _ in range(3):
        before = out
        out = _STRONG.sub(r"\2", out)
        out = _STRIKE.sub(r"\1", out)
        out = _EM_STAR.sub(r"\1", out)
        out = _EM_UNDER.sub(r"\1", out)
        if out == before:
            break
    out = _LEFTOVER.sub("", out)
    out = _SNAKE.sub(" ", out)

    sentences: list[str] = []
    for raw in out.split("\n"):
        line = " ".join(raw.split())
        if not line:
            continue
        if sentences and not _SENTENCE_END.search(sentences[-1]):
            sentences[-1] += "."
        sentences.append(line)
    joined = " ".join(sentences)
    return re.sub(r"\s+([,.;:!?])", r"\1", joined).strip()


# --- Units in full -------------------------------------------------------------------

#: `(pattern after the number, singular, plural)` per language. Longest first: `m/s`
#: before `m`, `km/h` before `km`.
_UNITS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "es": (
        (r"m/s", "metro por segundo", "metros por segundo"),
        (r"km/h", "kilómetro por hora", "kilómetros por hora"),
        (r"kts?|kn|nudos?", "nudo", "nudos"),
        (r"km", "kilómetro", "kilómetros"),
        (r"h", "hora", "horas"),
        (r"ft", "pie", "pies"),
        (r"hPa", "hectopascal", "hectopascales"),
        (r"MHz", "megahercio", "megahercios"),
        (r"min", "minuto", "minutos"),
        (r"°C|ºC", "grado", "grados"),
        (r"%", "por ciento", "por ciento"),
        (r"m", "metro", "metros"),
    ),
    "en": (
        (r"m/s", "metre per second", "metres per second"),
        (r"km/h", "kilometre per hour", "kilometres per hour"),
        (r"kts?|kn|knots?", "knot", "knots"),
        (r"km", "kilometre", "kilometres"),
        (r"h", "hour", "hours"),
        (r"ft", "foot", "feet"),
        (r"hPa", "hectopascal", "hectopascals"),
        (r"MHz", "megahertz", "megahertz"),
        (r"min", "minute", "minutes"),
        (r"°C|ºC", "degree", "degrees"),
        (r"%", "percent", "percent"),
        (r"m", "metre", "metres"),
    ),
}

_NUMBER = r"(?<![\w.,])(\d+(?:[.,]\d+)?)"


def _unit_pattern(unit: str) -> re.Pattern[str]:
    # `%` and `°C` are not word characters, so the trailing guard is «not followed
    # by a letter, a digit or a slash» rather than `\b`.
    return re.compile(_NUMBER + r"\s?(?:" + unit + r")(?![\w/])")


_COMPILED = {
    locale: tuple((_unit_pattern(u), one, many) for u, one, many in units)
    for locale, units in _UNITS.items()
}


def speakable(text: str, locale: str = "es") -> str:
    """`text` with the units after a number spelled out, for a voice to read.

    Only a unit glued to (or one space after) a NUMBER is touched: «m» alone, «min» in
    a word, «km» in a sentence about kilometres stay as they are. «1 m/s» is singular.
    """
    out = text
    for pattern, one, many in _COMPILED.get(locale, _COMPILED["es"]):
        out = pattern.sub(
            lambda m, one=one, many=many: (
                f"{m.group(1)} {one if m.group(1) in {'1', '1,0', '1.0'} else many}"
            ),
            out,
        )
    return out
