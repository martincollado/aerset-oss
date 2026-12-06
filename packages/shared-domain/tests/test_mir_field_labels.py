# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Ministry's field names are written ONCE, and the English display is composed.

Issue **#520**, owner decision of 2026-10-31: the MIR form is Spanish-only, so an
English reader gets OUR English label with the form's own wording beside it —
«Operator registration no. (Nº de registro de operador)» — and the prose after
the dash translated.

## Where each half lives, and what crosses them

  - `apps/web/src/lib/mir.ts` holds `etiqueta`, the form's wording, in Spanish.
    It is a constant of the FORM: the dossier, the authority mails and the
    extension's notes read the same names in Spanish by design, and a translation
    of it would stop matching the box somebody is looking for on the Ministry's
    page.
  - The catalogue holds, by `campo`, our `label` and our `why`. The Spanish `label`
    is that same wording and the English one is ours.
  - The display for any other language is `label (etiqueta)`.

So what has to be true, and is checked here, is: the two languages describe the
same fifteen data; the Spanish label IS the form's wording (otherwise a Spanish
reader would see a different name from the one the Ministry prints); the English
label is not the Spanish one (a copy nobody translated is the failure this sweep
exists for); and the English half carries no Spanish — the Ministry's wording
reaches an English screen only through `etiqueta`, never through `en.ts`.
"""

from __future__ import annotations

import re

from test_comment_stripping import ROOT

WEB = ROOT / "apps" / "web" / "src"
MIR = WEB / "lib" / "mir.ts"
ES = WEB / "lib" / "i18n" / "es.ts"
EN = WEB / "lib" / "i18n" / "en.ts"

_SPANISH_MARK = re.compile(r"[áéíóúñÁÉÍÓÚÑ¿¡]")


def _constants() -> dict[str, str]:
    """`campo -> etiqueta` of both lists of `mir.ts` (keyed by the datum)."""
    source = MIR.read_text(encoding="utf-8")
    pairs = re.findall(r"campo:\s*'([a-z_]+)',\s*etiqueta:\s*'((?:[^'\\]|\\.)*)'", source)
    return dict(pairs)


def _studio_mir_block(path) -> str:
    source = path.read_text(encoding="utf-8")
    start = source.index("  studioMir: {")
    end = source.index("\n    title: 'MIR',", start)
    return source[start:end]


def _fields(path) -> dict[str, tuple[str, str]]:
    """`campo -> (label, why)` out of the `fields` block of a catalogue."""
    block = _studio_mir_block(path)
    out: dict[str, tuple[str, str]] = {}
    pattern = re.compile(
        r"([a-z_]+):\s*\{\s*label:\s*'((?:[^'\\]|\\.)*)',\s*why:\s*'((?:[^'\\]|\\.)*)',?\s*\}",
        re.S,
    )
    for key, label, why in pattern.findall(block):
        out[key] = (label.replace("\\'", "'"), why.replace("\\'", "'"))
    return out


def test_the_form_constants_are_read() -> None:
    constants = _constants()
    assert len(constants) == 15, (
        "`lib/mir.ts` no longer lists fifteen fields in the shape this sweep reads "
        f"(`campo`, `etiqueta`): {len(constants)}"
    )


def test_both_languages_describe_the_same_fifteen_data() -> None:
    constants = _constants()
    es, en = _fields(ES), _fields(EN)
    assert set(es) == set(constants), (
        "the Spanish catalogue and `lib/mir.ts` disagree on which data exist: "
        f"{sorted(set(es) ^ set(constants))}"
    )
    assert set(en) == set(constants), (
        "the English catalogue and `lib/mir.ts` disagree on which data exist: "
        f"{sorted(set(en) ^ set(constants))}"
    )


def test_the_spanish_label_is_the_wording_of_the_ministry_form() -> None:
    constants, es = _constants(), _fields(ES)
    drifted = {
        key: (label, constants[key]) for key, (label, _why) in es.items() if label != constants[key]
    }
    assert not drifted, (
        "the Spanish `label` is not the form's own wording (`etiqueta` of "
        f"`lib/mir.ts`), so a Spanish reader would see a name the Ministry does not "
        f"print: {drifted}"
    )


def test_the_english_half_is_translated_and_carries_no_spanish() -> None:
    constants, en = _constants(), _fields(EN)
    for key, (label, why) in en.items():
        assert label and why, f"{key}: an empty English field"
        assert label != constants[key], f"{key}: the English label is the Spanish one"
        assert not _SPANISH_MARK.search(label + why), (
            f"{key}: Spanish in the English catalogue. The Ministry's wording "
            "reaches an English screen through `etiqueta` alone."
        )


def test_the_why_is_translated_for_every_datum() -> None:
    es, en = _fields(ES), _fields(EN)
    untranslated = [key for key in es if es[key][1] == en[key][1]]
    assert not untranslated, f"the `why` of {untranslated} is identical in both languages"
