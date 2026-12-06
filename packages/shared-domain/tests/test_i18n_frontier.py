# SPDX-License-Identifier: AGPL-3.0-or-later
r"""The i18n of the INTERFACE does not translate what the interface AFFIRMS.

Issue **#226**, decision 3 of the owner (2026-08-17), verbatim: «se fija con test
que el i18n NO traduce el catálogo normativo ni las citas del corpus — la
normativa alemana es OTRA normativa». The rule, in one sentence:

> **The INTERFACE is translated. What the interface affirms about the REGULATION
> is not.**

Translating a Spanish rule into German produces a perfectly readable sentence
that describes nobody's obligation in Germany. German regulation is another
catalogue — other rules, other lead times, other authority — which is what issue
#225 has to decide. A translated catalogue is the fastest way for somebody to fly
in Bavaria on AESA's deadlines.

## The four surfaces that stay out, and what each one is

  1. **The normative catalogue** (`scripts/seed.py::GLOBAL_RULES`, i.e. the rows
     of `permit_rules`). Its texts quote articles of RD 517/2024 and of Reg. (EU)
     2019/947, each with its `source_url` and its `reviewed_at`, and some with a
     lead time verified one by one against the BOE (migration 0064).
  2. **The corpus and the assistant's citations.** The corpus is ALREADY
     bilingual, for a measured reason (#218): Spanish sources and the EU
     regulations in Spanish, EASA's specific-category AMC/GM in English because
     EASA publishes nothing else **and translating it ourselves would be
     inventing a source**. That sentence is the whole rule: *a passage is quoted
     in the language its authority published it in.* The assistant's ANSWER may
     be translated; the CITATION may not.
  3. **`regime.py`'s constants**, which are literal fragments transcribed by hand
     from EUR-Lex and verified on 2026-08-20. A citation with a comma of ours in
     it has stopped being a citation; a citation in another language stopped
     being one earlier than that.
  4. **The permit engine's verdicts.** Translating a rule's LABEL is interface
     and is legitimate; translating its TEXT — the one that quotes the article —
     is not.

## Four signals, and only one of them is textual

  - **Mechanical, and the one that generalises**: no module of those surfaces may
    import a message catalogue. It has no language blind spot, which is why the
    dossier recommended exactly this shape.
  - **Mechanical**: the catalogue files import nothing but each other, so no rule
    text can be pulled in from the other side either. The Python catalogue's half
    of that lives in `test_message_catalogue.py`, beside the package it guards.
  - **Textual**: no catalogue KEY may name one of those surfaces. A key called
    `ruleText`, `rule_text` or `articleQuote` is somebody starting.
  - **Textual**: no catalogue STRING may look like a citation, nor reproduce one.

## And since 2026-08-21 there are TWO catalogues (issue #226)

The import guard was written forward — the header used to say «today there is no
message catalogue in Python at all» — and now there is: `aerset_domain.messages`
holds the copy of the nine customer mails, in Spanish and in English. The two
textual signals run over it as well, because the frontier is about what the
product AFFIRMS and not about which runtime composed the sentence: **a rule
quoted into a mail is a rule quoted**, and a mail is the one surface that leaves
the building and cannot be corrected afterwards.

## The import sweep matched PROSE, and that is fixed rather than loosened

Found on 2026-08-24 while closing #226. The second signal matched the bare word
`from`, some whitespace and a quoted string, anywhere in the file — so a
catalogue sentence ending in the word «from» —`'The CSV this was exported
from '`— was followed by a quote, a
comma and the next key's quote, i.e. by the exact shape of an import. It went
red at a file that imports nothing, which is the dangerous direction: the cheap
repair for a guard that accuses honest copy is to widen it, and widening this
one is how the catalogue quietly gains a domain import. The sweep is now
anchored at the start of a statement and forbids a quote between the keyword and
`from`; `test_the_catalogue_import_detector_bites_in_both_directions` fires at
both halves.

## THE BLIND SPOT, written because it is real

The content check crosses SHINGLES of the Spanish normative texts, so it catches
the way this actually starts — the rule text copied into `es.ts` — and **not** a
translation of it into `en.ts`, which shares no Spanish word with the original.
What covers that case is the key check and the citation-shape check (a German
translation of RD 517/2024 still has to name the decree it is translating), and,
underneath both, the import check: a translated rule can only get on screen if
something reads it from somewhere.

Measured on 2026-08-21: **zero** findings on all four signals, over 2.329
catalogue strings — 2.000 of the web's and 329 of the Python one — and the
citations of `regime.py` plus the global rules of the seed. The probes below are what stop that zero from being a zero because
nothing was looked at.
"""

from __future__ import annotations

import ast
import re
import unicodedata
from itertools import pairwise
from pathlib import Path

import pytest
from test_comment_stripping import ROOT, strip_comments

WEB = ROOT / "apps" / "web"
I18N = WEB / "src" / "lib" / "i18n"
CATALOGUE_FILES = (I18N / "es.ts", I18N / "en.ts", I18N / "messages.ts")

REGIME = ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "regime.py"
#: The literal RD 517/2024 quotes of #280 (art. 40) and #286 (arts. 38-39),
#: `LegalQuote` constants the API serves in Spanish. Their text joins the shingle
#: corpus below: a catalogue string that reproduced eight words of them would be
#: the article translated or pasted into the interface.
LEGAL_QUOTE_MODULES = (
    ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "buildings.py",
    ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "infrastructure.py",
)
SEED = ROOT / "apps" / "api" / "src" / "aerset_api" / "scripts" / "seed.py"

#: The PYTHON catalogue (issue #226). It did not exist when this file was
#: written — the header said so and called the import guard «forward-looking» —
#: and now the copy the SERVER composes has a catalogue too. Its strings go
#: through the same two textual signals as the web's: a mail is served copy in
#: exactly the way a page is, and a rule quoted into a mail is a rule quoted.
PY_CATALOGUE = (
    ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "messages" / "es.py",
    ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "messages" / "en.py",
)

#: The modules that hold, compute or serve what the product AFFIRMS about the
#: regulation. A file added to any of these trees is covered without anyone
#: remembering to add it here — the discipline of the catalog walk in
#: `test_tenant_isolation.py`, applied to paths.
NORMATIVE_SURFACES = (
    "packages/shared-domain/src/aerset_domain/regime.py",
    "packages/shared-domain/src/aerset_domain/permits",
    "packages/shared-domain/src/aerset_domain/on_record.py",
    # Added 2026-08-24 with the NOTAM refactor. It decides whether a published
    # NOTAM can reach a planned flight, and until that refactor it decided it IN
    # SPANISH — it returned finished sentences, which made it the one place in
    # the engine layer where a verdict and a language were welded together. It
    # now answers with facts and the key of each reason, and `notam_notes.py`
    # composes the words. **`notam_notes.py` is deliberately NOT on this list**:
    # it is the edge and its whole job is to import a catalogue. The frontier is
    # between the two files, which is what makes it checkable at all.
    "packages/shared-domain/src/aerset_domain/notam.py",
    # Added 2026-09-23 with the shoot's viability (#278), in the same shape as
    # `notam.py`: it decides which of five states our sources put a shoot in and
    # answers with keys and facts, and `viability_notes.py` — the edge, NOT on this
    # list — composes the words. A state that moved with the reader's language
    # would be a verdict about a country nobody chose.
    "packages/shared-domain/src/aerset_domain/viability.py",
    # Added 2026-09-23 with #280/#286: they hold the literal RD 517/2024 quotes
    # and decide which distance and which zone apply, answering with keys and
    # facts — the words are the web's catalogue and `viability_notes.py`'s.
    # Added 2026-10-01 with «Rodando» (#341), in the shape of `viability.py`: the
    # alert engine decides which alerts our sources raise NOW and answers with keys
    # and facts; `live_alert_notes.py` — the edge, NOT on this list — composes the
    # words. `live_state.py` judges a NOTAM at an instant through `notam.py`.
    "packages/shared-domain/src/aerset_domain/live_alerts.py",
    "packages/shared-domain/src/aerset_domain/live_state.py",
    "packages/shared-domain/src/aerset_domain/buildings.py",
    "packages/shared-domain/src/aerset_domain/infrastructure.py",
    "apps/api/src/aerset_api/scripts/seed.py",
    "apps/api/src/aerset_api/agent/retrieval.py",
    "apps/worker/src/aerset_worker/corpus",
    "apps/worker/src/aerset_worker/ingest.py",
)

#: What a message catalogue is called, in every shape one could reasonably take
#: in this repository. `gettext` and `babel` are in the list because the dossier
#: costed them as the two alternatives to a table of our own (§3.3): whichever
#: wins, it may not be imported from a normative module.
#:
#: **`language` is in the list even though `aerset_domain/language.py` holds no
#: copy** (issue #226, migration 0096). It holds the locale vocabulary and the
#: resolver, and that is exactly what a normative module must never have: a
#: verdict that could differ by the reader's language would be a verdict about a
#: country nobody chose. The engine decides what the paperwork is; who is reading
#: is none of its business.
CATALOGUE_NAMES = (
    "i18n",
    "messages",
    "mensajes",
    "translations",
    "traducciones",
    "gettext",
    "babel",
    "language",
    "idioma",
)


# ---------------------------------------------------------------------------
# 1 · Mechanical: a normative module may not reach a message catalogue
# ---------------------------------------------------------------------------


def _python_files() -> list[Path]:
    out: list[Path] = []
    for surface in NORMATIVE_SURFACES:
        path = ROOT / surface
        if path.is_dir():
            out.extend(p for p in sorted(path.rglob("*.py")) if "__pycache__" not in p.parts)
        elif path.is_file():
            out.append(path)
    return out


def _imports(source: str) -> list[str]:
    """Every dotted name a module imports, `from x import y` included."""
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            names.append(base)
            names.extend(f"{base}.{alias.name}" if base else alias.name for alias in node.names)
    return names


def _catalogue_imports(source: str) -> list[str]:
    return [
        name
        for name in _imports(source)
        if any(part in CATALOGUE_NAMES for part in name.split("."))
    ]


def test_the_surfaces_this_file_guards_actually_exist():
    """A path that stops existing turns the sweep below into a green nothing.

    It is the failure of `test_release_paths.py` (#196) applied here: a walk over
    a directory that was renamed reports zero findings and looks clean.
    """
    missing = [surface for surface in NORMATIVE_SURFACES if not (ROOT / surface).exists()]
    assert not missing, (
        f"{missing} no longer exist. This file was sweeping them for the i18n "
        "frontier of #226: point it at wherever they moved, never delete the entry"
    )
    assert _python_files(), "the walk found no module at all"


@pytest.mark.parametrize("path", _python_files(), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_normative_module_imports_a_message_catalogue(path: Path):
    """The signal the dossier asked for, and the only one with no language blind spot.

    It was forward-looking until 2026-08-21 — there was no Python catalogue for a
    normative module to import — and the probe below is what kept it from being
    vacuous in the meantime. **It is not forward-looking any more**:
    `aerset_domain.messages` exists, it is reachable from every service, and
    `messages` is in `CATALOGUE_NAMES`, so this is now a real fence around a real
    thing. A verdict that changed with the reader's language would be a verdict
    about a country nobody chose.
    """
    found = _catalogue_imports(path.read_text(encoding="utf-8"))
    assert not found, (
        f"{path.relative_to(ROOT)} imports {found}. The interface is translated; "
        "what it affirms about the regulation is not — read the header of this "
        "file before deciding this one is an exception"
    )


def test_the_import_probe_bites():
    """A sweep whose query finds nothing is green for ever."""
    for line in (
        "from aerset_domain.i18n import CATALOGUE",
        "import gettext",
        "from aerset_api.messages import t",
        "from babel.dates import format_date",
        "from aerset_domain.language import DEFAULT_LOCALE",
    ):
        assert _catalogue_imports(line), f"the detector stopped seeing «{line}»"
    for allowed in (
        "from aerset_domain.permits.open_category import open_category_profile",
        "from datetime import date",
    ):
        assert not _catalogue_imports(allowed), f"«{allowed}» was accused"


# ---------------------------------------------------------------------------
# 2 · Mechanical: the catalogue reaches nothing either
# ---------------------------------------------------------------------------

#: What a catalogue file may import. Nothing else: a catalogue that imports a
#: domain module is a catalogue that can hold a rule's text without anybody
#: pasting it.
CATALOGUE_MAY_IMPORT = frozenset({"./messages", "./index", "./en", "./es"})

#: An import or a re-export, ANCHORED at the start of a statement.
#:
#: **It used to be a bare `from\s+['"]…['"]` over the whole file, and that
#: matched PROSE.** A catalogue entry whose sentence ends in the word «from»
#: —`'The CSV this was exported from '`— is followed by the closing quote, a
#: comma, a newline and the next key's opening quote, which is `from` + space +
#: `'…'` exactly as an import is. Measured on 2026-08-24: that one string makes
#: this sweep report an import of `,\n  b: ` and go red at a file that imports
#: nothing. It is a FALSE POSITIVE and therefore the dangerous kind — the fix
#: for a guard that accuses honest copy is always to loosen it, and loosening
#: this one is how the catalogue quietly gains a domain import.
#:
#: So it is tightened rather than loosened, in the two ways that cost nothing:
#:
#:   - it only starts at the beginning of a line, on `import` or `export`;
#:   - **no quote may appear between the keyword and `from`**, which is what
#:     separates a statement from a sentence: a real import never carries one
#:     there, and prose can only reach a `from` by going through the quote that
#:     opened it.
#:
#: `export … from` stays in because a re-export reaches just as far as an
#: import does, and it is the shape somebody would use to «just forward» a
#: domain constant through the catalogue.
_IMPORT_STATEMENT = re.compile(
    r"""^[ \t]*(?:import|export)\s[^;'"`]*?\bfrom\s*(['"])([^'"]+)\1""",
    re.M,
)

#: `import './something';` — no bindings, so no `from`. It resolves a module all
#: the same, which is the only thing this guard is about.
_BARE_IMPORT = re.compile(r"""^[ \t]*import\s*(['"])([^'"]+)\1""", re.M)


def _module_specifiers(source: str) -> set[str]:
    """Every module a catalogue file resolves: imports and re-exports."""
    return {
        match.group(2)
        for pattern in (_IMPORT_STATEMENT, _BARE_IMPORT)
        for match in pattern.finditer(source)
    }


@pytest.mark.parametrize("path", CATALOGUE_FILES, ids=lambda p: p.name)
def test_the_message_catalogue_imports_only_itself(path: Path):
    source = strip_comments(path.read_text(encoding="utf-8"), lines="line_openers")
    imports = _module_specifiers(source)
    outside = sorted(imports - CATALOGUE_MAY_IMPORT)
    assert not outside, (
        f"{path.name} imports {outside}. The catalogue holds INTERFACE copy and "
        "nothing else; reaching a domain module is how a rule's text ends up in "
        "it without anybody having pasted one"
    )


def test_the_catalogue_import_detector_bites_in_both_directions():
    """The two halves, and the second one is the reason this was rewritten.

    A guard that accuses honest copy gets loosened by whoever it stops, and this
    one is loosened by deleting the anchor — after which the catalogue can import
    the permit engine and nothing says so. So the probe fires in both directions
    on purpose: it has to keep SEEING a real reach, and it has to keep letting a
    sentence through.
    """
    for reach, expected in (
        ("import { LEVELS } from '@/lib/niveles';", "@/lib/niveles"),
        ('import type { Rule } from "../domain/permits";', "../domain/permits"),
        ("export * from '@/lib/quotations';", "@/lib/quotations"),
        ("export { RULES } from '../seed';", "../seed"),
        ("import './side-effect.css';", "./side-effect.css"),
        ("import {\n  Messages,\n} from './messages';", "./messages"),
    ):
        assert expected in _module_specifiers(reach), f"the detector stopped seeing «{reach}»"

    # And the prose. Every one of these is a legitimate catalogue line; the old
    # sweep reported an import for the first three of them.
    for prose in (
        "  exportedFrom: 'The CSV this was exported from ',\n  next: 'x',\n",
        '  copiedFrom: "Copied from ",\n  next: "x",\n',
        "  note: 'Where you took the reading from ',\n  other: 'Fine',\n",
        "  plain: 'Nothing to see',\n",
    ):
        assert not _module_specifiers(prose), (
            f"«{prose.strip()[:60]}» is copy and the detector called it an import. "
            "Tighten the anchor, never widen CATALOGUE_MAY_IMPORT"
        )


# ---------------------------------------------------------------------------
# 3 · Textual: no key may name a normative surface
# ---------------------------------------------------------------------------

#: Single camelCase segments that name one of the four surfaces. Deliberately
#: short: `lead` and `source` are NOT here, because `headingLead` and a source
#: note are ordinary interface copy — they are caught as PAIRS below instead.
FORBIDDEN_KEY_SEGMENTS = frozenset(
    {
        "rule",
        "rules",
        "regla",
        "reglas",
        "norma",
        "normas",
        "normativa",
        "regulation",
        "regulations",
        "article",
        "articulo",
        "boe",
        "eurlex",
        "corpus",
        "citation",
        "cita",
        "citas",
        "quote",
        "passage",
        "chunk",
        "regime",
        "regimen",
        "verdict",
        "veredicto",
        "dictamen",
        "plazo",
        "plazos",
    }
)

#: Pairs of consecutive segments. This is how `leadTime` and `sourceUrl` are
#: caught without accusing `headingLead`.
FORBIDDEN_KEY_PAIRS = frozenset(
    {
        ("lead", "time"),
        ("source", "url"),
        ("reviewed", "at"),
        ("permit", "rule"),
        ("permit", "rules"),
    }
)


def _segments(key: str) -> list[str]:
    """`connectLinkLabel` → `['connect', 'link', 'label']`, and `rule_text` too.

    The underscore is a separator like a capital is, which is what lets one
    forbidden list cover the TypeScript catalogue and the Python one.
    """
    return [part.lower() for part in re.findall(r"[A-Z]?[a-z0-9]+", key.replace("_", " "))]


def _catalogue_keys() -> list[str]:
    """Every field name declared in the catalogue's interfaces and objects.

    Both catalogues since #226. A Python key uses `snake_case` and a TypeScript
    one `camelCase`; `_segments` folds either into words, so the same forbidden
    list catches `rule_text` and `ruleText` without a second table.
    """
    keys: list[str] = []
    for path in CATALOGUE_FILES:
        source = strip_comments(path.read_text(encoding="utf-8"), lines="line_openers")
        keys.extend(re.findall(r"^\s{2,}([a-zA-Z][a-zA-Z0-9]*)\s*[?:]", source, re.M))
    keys.extend(_python_catalogue_keys())
    return keys


def test_no_catalogue_key_names_a_normative_surface():
    keys = _catalogue_keys()
    assert keys, "no key was read: the shape of the catalogue changed"
    offenders = []
    for key in keys:
        parts = _segments(key)
        hits = set(parts) & FORBIDDEN_KEY_SEGMENTS
        pairs = set(pairwise(parts)) & FORBIDDEN_KEY_PAIRS
        if hits or pairs:
            offenders.append(f"{key} ({sorted(hits) or sorted(pairs)})")
    assert not offenders, (
        "These catalogue keys name something the i18n does not translate: "
        f"{offenders}. A rule's label is interface and may be translated; its "
        "TEXT, its article, its lead time and its source are not"
    )


def test_the_key_probe_bites_and_does_not_accuse_what_is_there_today():
    offenders = ("ruleText", "articleQuote", "leadTimeNote", "sourceUrl", "corpusCitation")
    for key in offenders:
        parts = _segments(key)
        assert set(parts) & FORBIDDEN_KEY_SEGMENTS or set(pairwise(parts)) & FORBIDDEN_KEY_PAIRS, (
            f"«{key}» is no longer caught"
        )
    for legit in ("headingLead", "storeNote", "connectLinkLabel", "draftNotice", "disclaimer"):
        parts = _segments(legit)
        assert not set(parts) & FORBIDDEN_KEY_SEGMENTS, legit
        assert not set(pairwise(parts)) & FORBIDDEN_KEY_PAIRS, legit


# ---------------------------------------------------------------------------
# 4 · Textual: no catalogue STRING may be, or quote, a norm
# ---------------------------------------------------------------------------

#: What a citation LOOKS like, in the three languages this could arrive in. A
#: translated rule still has to name the decree it is translating, which is what
#: makes this the half that survives a translation.
CITATION_SHAPES: dict[str, str] = {
    "RD nnn/aaaa": r"\bRD\s*\d+\s*/\s*\d{4}\b|\bReal\s+Decreto\b",
    "Reglamento (UE)": (
        r"\b(?:Reglamento|Reg\.)\s*\((?:UE|CE)\)|\bRegulation\s*\(EU\)"
        r"|\bVerordnung\s*\(EU\)|\bR[eè]glement\s*\(UE\)"
    ),
    "UAS.OPEN": r"\bUAS\.(?:OPEN|SPEC|STS)\b",
    "artículo N": r"\bart[íi]culos?\s+\d+|\bart\.\s*\d+|\barticles?\s+\d+\b",
    "Anexo": r"\bAnexo\s+[IVX]|\bAnnex\s+[IVX]",
    "BOE / EUR-Lex": r"\bBOE\b|\bEUR-?Lex\b|\bDOUE\b",
}


def _python_catalogue_strings() -> list[tuple[str, str]]:
    """(file, string) for every literal of `messages/es.py` and `messages/en.py`.

    Read through `ast` and with the docstrings dropped by position, the same way
    `test_no_promises.py` reads a Python module: those files explain their own
    rules in prose, and a file that describes a frontier must not be accused by
    it.
    """
    out: list[tuple[str, str]] = []
    for path in PY_CATALOGUE:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = {
            id(body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
            for body in [node.body]
            if body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and node.value.strip()
            ):
                out.append((path.name, node.value))
    return out


def _python_catalogue_keys() -> list[str]:
    """Every field name the Python catalogue declares or fills in.

    Both sides: the `shapes.py` annotations and the keyword each locale passes.
    A key is a key wherever it is written, and a translator handed
    `ruleText=` reads it the same in either file.
    """
    keys: list[str] = []
    shapes = PY_CATALOGUE[0].parent / "shapes.py"
    for node in ast.walk(ast.parse(shapes.read_text(encoding="utf-8"))):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            keys.append(node.target.id)
    for path in PY_CATALOGUE:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                keys.extend(kw.arg for kw in node.keywords if kw.arg)
    return keys


def _catalogue_strings() -> list[tuple[str, str]]:
    """(file, string) for every literal of the catalogue, in BOTH languages.

    The TypeScript catalogue and the Python one, because the frontier is about
    what the product AFFIRMS and not about which runtime composed the sentence:
    a rule quoted into a mail is a rule quoted (issue #226).
    """
    literal = re.compile(r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""")
    out: list[tuple[str, str]] = []
    for path in (I18N / "es.ts", I18N / "en.ts"):
        source = strip_comments(path.read_text(encoding="utf-8"), lines="line_openers")
        source = "\n".join(
            line for line in source.splitlines() if not line.lstrip().startswith("import ")
        )
        for match in literal.finditer(source):
            value = (match.group(1) or match.group(2) or "").replace("\\'", "'")
            if value.strip():
                out.append((path.name, value))
    out.extend(_python_catalogue_strings())
    return out


def test_no_catalogue_string_quotes_a_norm():
    findings = [
        f"{name} · «{shape}» · {value[:90]}"
        for name, value in _catalogue_strings()
        for shape, pattern in CITATION_SHAPES.items()
        if re.search(pattern, value, re.IGNORECASE)
    ]
    assert not findings, (
        "The message catalogue is naming a norm:\n  - "
        + "\n  - ".join(findings)
        + "\nThe catalogue holds interface copy. What quotes an article lives in "
        "`permit_rules`, in `regime.py` or in the corpus, each with its source "
        "and its date — and none of the three is translated."
    )


def test_the_citation_shape_probe_bites():
    probes = {
        "RD nnn/aaaa": "según el RD 517/2024, el operador…",
        "Reglamento (UE)": "Regulation (EU) 2019/947, Article 20",
        "UAS.OPEN": "UAS.OPEN.030, punto 1",
        "artículo N": "artículo 43 del decreto",
        "Anexo": "parte A del Anexo I",
        "BOE / EUR-Lex": "publicado en el BOE",
    }
    assert set(probes) == set(CITATION_SHAPES), "every shape needs its probe"
    for shape, phrase in probes.items():
        assert re.search(CITATION_SHAPES[shape], phrase, re.IGNORECASE), shape
    # And the copy that is alive today has to keep passing.
    for legit in (
        "Rellena el formulario del Ministerio del Interior",
        "Esto no es asesoramiento legal.",
        "cumplir la normativa vigente",
        "Browser extension for the Spanish Ministry of the Interior",
    ):
        for shape, pattern in CITATION_SHAPES.items():
            assert not re.search(pattern, legit, re.IGNORECASE), f"«{legit}» ← {shape}"


# ---------------------------------------------------------------------------
# 5 · Textual: no catalogue string may REPRODUCE a normative text
# ---------------------------------------------------------------------------

#: How many consecutive words have to coincide before it counts. Eight is long
#: enough that no ordinary sentence collides by chance and short enough that
#: pasting half a rule is caught.
SHINGLE = 8


def _fold(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", plain)


def _shingles(text: str) -> set[tuple[str, ...]]:
    words = _fold(text)
    return {tuple(words[i : i + SHINGLE]) for i in range(len(words) - SHINGLE + 1)}


def _normative_texts() -> list[str]:
    """The literal citations of `regime.py`, the RD 517 quotes and the seeded rule catalogue."""
    texts: list[str] = []
    for module, constructor in (
        (REGIME, "Citation"),
        *((path, "LegalQuote") for path in LEGAL_QUOTE_MODULES),
    ):
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == constructor
            ):
                texts.extend(
                    ast.literal_eval(kw.value)
                    for kw in node.keywords
                    if kw.arg in {"text", "reference"}
                )
    seed_tree = ast.parse(SEED.read_text(encoding="utf-8"))
    for node in ast.walk(seed_tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values, strict=False):
            if (
                isinstance(key, ast.Constant)
                and key.value in {"description_md", "title", "checklist_label"}
                and isinstance(value, ast.Constant | ast.JoinedStr | ast.BinOp)
            ):
                try:
                    texts.append(ast.literal_eval(value))
                except ValueError, TypeError:
                    continue
    return [t for t in texts if isinstance(t, str) and t.strip()]


def test_the_normative_texts_are_actually_read():
    """The measurement this file's header quotes, kept honest."""
    texts = _normative_texts()
    assert len(texts) >= 20, f"only {len(texts)} normative texts were read: the walk broke"
    assert any("517/2024" in t or "2019/947" in t for t in texts), (
        "none of the texts read names a norm: this is no longer the catalogue"
    )
    # The RD 517 quotes of #280/#286 are read too, not only regime's Citations.
    assert any("infraestructuras lineales" in t for t in texts), "arts. 38-39 are not read"
    assert any("al menos 5 metros de edificios" in t for t in texts), "art. 40 is not read"


def test_no_catalogue_string_reproduces_a_normative_text():
    normative: set[tuple[str, ...]] = set()
    for text in _normative_texts():
        normative |= _shingles(text)
    findings = [
        f"{name} · {value[:90]}"
        for name, value in _catalogue_strings()
        if _shingles(value) & normative
    ]
    assert not findings, (
        "These catalogue strings reproduce a text of the normative catalogue or of "
        "`regime.py`:\n  - " + "\n  - ".join(findings)
    )


def test_the_shingle_probe_bites():
    """Fired at a real citation, not at an invented sentence.

    An invented probe proves that the arithmetic works; this one proves that it
    works over the very text it has to recognise.
    """
    normative: set[tuple[str, ...]] = set()
    for text in _normative_texts():
        normative |= _shingles(text)
    longest = max(_normative_texts(), key=len)
    assert _shingles(longest) & normative, "the detector no longer sees its own corpus"
    assert not _shingles("Añadir a Chrome") & normative
