# SPDX-License-Identifier: AGPL-3.0-or-later
"""The web's plan table, against `entitlements.py` (issue #142).

This test exists for the same reason as `test_brand.py` and `test_web_tokens.py`,
and with the same method: reading the web's tree from Python, which is the only
place that has both sides in front of it. What can drift here is not a colour, it is
a NUMBER PEOPLE ARE CHARGED BY.

And since #142 that number stopped being only the text of the pricing page: the
member cap that refuses a real invitation comes from `planes.ts`
(`lib/membership.ts::memberCap`), on purpose, so that what is announced and
what is refused cannot be two different figures. The authority is still
`entitlements.py`; this is what stops the copy parting ways with it.

What is NOT checked here, said so nobody looks for it: the wording of the «incluye»
lists of each ticket. They are prose, they change with marketing and they refuse
nothing — and since issue #226 they are not even in `planes.ts` any more, they are
in the message catalogue. What is checked is the limits table, which is the one
that turns into a 402.

## WHY THIS FILE HAD TO MOVE BEFORE `/precios` COULD BE TRANSLATED (issue #226)

Three of its sentinels were SPANISH WORDS wearing the costume of data: «/mes»,
«Ilimitado» and «—». They were written into the assertions, so the pages phase
would have broken this file blind — and the cheap way out of a broken guard is
to loosen the comparison, which is exactly the cross that may never be loosened:
`entitlements.py` says a plan seats five people and this is what stops the page
saying fifteen.

**So the cross did not move at all.** A cell in `planes.ts` is still the canonical
datum, still Spanish, still read by a `parseInt` in `membership.ts`, and still
compared here against `entitlements.py` character for character. What changed is
that the FORMS are now declared per language, in `planes.ts::LIMIT_FORMS`, and
this file reads them from there instead of carrying its own copy of three of
them. Two properties come out of that, and both are checked below:

1. **The Spanish forms ARE the canonical sentinels.** That equality is what
   makes the cross above a statement about what the Spanish page prints, rather
   than a statement about an internal token nobody sees.
2. **Every locale the site serves has all four forms.** A language with a hole
   there would print a Spanish word inside an English table, with no error
   anywhere — the failure mode this whole migration exists to make loud.

And the probe is the third: a de-synchronised figure still has to fall. A guard
that was rewritten during a migration and cannot be shown to bite is a guard
that was deleted (#196).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from aerset_domain.entitlements import FREE_TRIAL_TURNS, PLAN_INFO, limits_for
from aerset_domain.enums import Plan

#: `packages/shared-domain/tests/` → repository root.
ROOT = Path(__file__).resolve().parents[3]
PLANES_TS = ROOT / "apps" / "web" / "src" / "lib" / "planes.ts"
I18N_INDEX_TS = ROOT / "apps" / "web" / "src" / "lib" / "i18n" / "index.ts"

#: The three canonical cell values, read from the file that exports them. They
#: are constants (`UNLIMITED`, `NO`, `PER_MONTH`) and not literals here for the
#: reason this whole file exists: a copy written into a test is a second truth
#: that ages with nobody watching.
_CONSTANTES = re.compile(r"export const (UNLIMITED|NO|PER_MONTH) = '([^']*)'")

#: Each entry of `PLANES`: its key and its `limits` block.
_BLOCK = re.compile(
    r"key:\s*'(FREE|BASIC|PRO|EXPERT)'.*?limits:\s*\{(.*?)\n    \},",
    re.DOTALL,
)

#: `es: { unlimited: UNLIMITED, no: NO, yes: 'Sí', perMonth: PER_MONTH },`
_FORMS_BLOCK = re.compile(
    r"LIMIT_FORMS:\s*Record<Locale,\s*LimitForms>\s*=\s*\{(.*?)\n\};", re.DOTALL
)
_FORMS_LINE = re.compile(r"^\s*([a-z]{2}):\s*\{(.*?)\},\s*$", re.M)

#: The four names `printLimit` needs. Missing one is a hole, not a default.
FORM_NAMES = ("unlimited", "no", "yes", "perMonth")


def _read_planes_ts() -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    source = PLANES_TS.read_text(encoding="utf-8")
    constants = dict(_CONSTANTES.findall(source))
    planes: dict[str, dict[str, str]] = {}
    for key, body in _BLOCK.findall(source):
        fields: dict[str, str] = {}
        for line in body.splitlines():
            matched = re.match(r"\s*(\w+):\s*(.+?),\s*$", line)
            if not matched:
                continue
            name, value = matched.groups()
            # `UNLIMITED` / `NO` travel as an identifier, not as a literal.
            fields[name] = constants.get(value, value.strip("'"))
        planes[key] = fields
    return planes, constants


def _read_limit_forms(constants: dict[str, str]) -> dict[str, dict[str, str]]:
    """`LIMIT_FORMS`, with the identifiers resolved to the value they carry."""
    source = PLANES_TS.read_text(encoding="utf-8")
    block = _FORMS_BLOCK.search(source)
    assert block, (
        "`LIMIT_FORMS` is no longer in `planes.ts` in the shape this file reads. "
        "It is what says how each language writes «Ilimitado», «—», «Sí» and "
        "«/mes»; if it moved, point this here rather than dropping the check"
    )
    forms: dict[str, dict[str, str]] = {}
    for locale, body in _FORMS_LINE.findall(block.group(1)):
        fields: dict[str, str] = {}
        for name, value in re.findall(r"(\w+):\s*('(?:[^'\\]|\\.)*'|\w+)", body):
            fields[name] = constants.get(value, value.strip("'"))
        forms[locale] = fields
    return forms


def _served_locales() -> list[str]:
    """`LOCALES` of `lib/i18n/index.ts` — the languages the site can serve."""
    source = I18N_INDEX_TS.read_text(encoding="utf-8")
    declared = re.search(r"export const LOCALES = \[(.*?)\] as const;", source, re.DOTALL)
    assert declared, "`LOCALES` moved: this check cannot enumerate the languages any more"
    return re.findall(r"'([a-z]{2})'", declared.group(1))


@pytest.fixture(scope="module")
def web() -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    if not PLANES_TS.exists():  # pragma: no cover - only if the file is moved
        pytest.skip(f"No está {PLANES_TS}")
    return _read_planes_ts()


def test_the_webs_table_has_the_four_plans(web):
    planes, _ = web
    assert set(planes) == {p.name for p in Plan}


def test_the_plan_names_are_the_same(web):
    """The member cap message names the plan with THIS name, and whoever reads it
    compares it with their invoice.

    It is also why a plan name is NOT translated on `/precios` (issue #226): the
    English page prints «Estudio» because that is what the 402, the invoice and
    the end-of-trial mail call it. A translated name would be a word the customer
    never meets again."""
    source = PLANES_TS.read_text(encoding="utf-8")
    for plan in Plan:
        assert f"name: '{PLAN_INFO[plan]['name']}'" in source


@pytest.mark.parametrize(
    "field",
    ["projects", "locations", "equipment", "portfolio_pieces", "clients", "members"],
)
def test_the_numeric_caps_match(web, field):
    planes, constants = web
    for plan in Plan:
        expected = getattr(limits_for(plan), field)
        written = planes[plan.name][field]
        if expected is None:
            assert written == constants["UNLIMITED"], (
                f"{plan.name}.{field}: entitlements.py says unlimited and planes.ts «{written}»"
            )
        else:
            assert written == str(expected), (
                f"{plan.name}.{field}: entitlements.py says {expected} and planes.ts «{written}»"
            )


# `custom_domain` used to be in this list and left on 2026-08-12 (issue #157) along
# with the whole offer; the same day the two plan levers of issues #66 and #98 came
# in. What stops one being forgotten is not this list, it is
# `test_plan_capabilities_web.py`, which crosses the columns of `Limits` with
# `capacidades.ts` in both directions.
# The September split (#306) adds five: what the table PRINTS is the plan they
# will be on when the beta ends, so it is crossed like any other door. Whether a
# door is shut TODAY is not this file's question (`test_plan_gates_switch.py`).
@pytest.mark.parametrize(
    "field",
    [
        "custom_permit_rules",
        "unbranded_storyboards",
        "extended_forecast",
        "job_postings",
        "advanced_weather",
        "flight_3d",
        "gnss_terrain",
        "cadastre_heights",
        "equipment_labels",
    ],
)
def test_the_boolean_features_match(web, field):
    planes, _ = web
    for plan in Plan:
        assert planes[plan.name][field] == str(getattr(limits_for(plan), field)).lower()


@pytest.mark.parametrize(
    ("field", "cap"),
    [
        ("agent", "agent_queries_per_month"),
        ("storyboards", "storyboard_generations_per_month"),
        ("document_ocr", "document_ocr_per_month"),
    ],
)
def test_the_monthly_quotas_match(web, field, cap):
    """The canonical cell is «25/mes», «Ilimitado» or «—» (not included).

    Those three forms are the ones the SPANISH page prints, and they are read out
    of `planes.ts` rather than written here — see the header. What the English
    page prints is the same cell run through `printLimit`, which is checked below
    rather than here: this assertion is about the FIGURE, and the figure does not
    have a language."""
    planes, constants = web
    for plan in Plan:
        limits = limits_for(plan)
        written = planes[plan.name][field]
        if not getattr(limits, field) or getattr(limits, cap) == 0:
            assert written == constants["NO"], f"{plan.name}.{field}: «{written}» is announced"
        elif getattr(limits, cap) is None:
            assert written == constants["UNLIMITED"], f"{plan.name}.{field}: «{written}»"
        else:
            assert written == f"{getattr(limits, cap)}{constants['PER_MONTH']}", (
                f"{plan.name}.{field}: «{written}»"
            )


def test_the_premium_voice_minutes_match(web):
    """«Rodando»'s premium voice (#341): the minutes `/precios` prints are the ones
    the voice routes refuse with — `Limits.premium_voice_minutes_per_month`. It has
    no boolean gate beside it (0 already means «not included»), so the cross is
    its own and not a row of `test_the_monthly_quotas_match`."""
    planes, constants = web
    for plan in Plan:
        minutes = limits_for(plan).premium_voice_minutes_per_month
        written = planes[plan.name]["premium_voice"]
        expected = constants["NO"] if minutes == 0 else f"{minutes}{constants['PER_MONTH']}"
        assert written == expected, f"{plan.name}.premium_voice: «{written}», expected «{expected}»"


def test_the_live_view_is_in_every_plan(web):
    """«Rodando» is NOT a column of `Limits`: it is in every plan and its door is a
    per-ACCOUNT switch while it is in trials (`user_features`, 0149). The table
    prints «Sí» on the four; a plan that dropped it here would be a closed door
    nobody decided."""
    planes, _ = web
    assert not hasattr(limits_for(Plan.FREE), "live_view"), (
        "a `live_view` column appeared in entitlements.py: cross it here instead"
    )
    for plan in Plan:
        assert planes[plan.name]["live_view"] == "true", plan.name


def test_the_member_cap_is_a_readable_integer_in_every_plan(web):
    """`membership.ts::memberCap` does a `parseInt` of this cell and BLOWS UP if
    it cannot read it. An unreadable cap there is not a graceful degradation: it is a
    500 in the only door that stops a FREE seating fifteen people.

    It is also the reason the CELL is not what got translated in issue #226: a
    cell that changed with the language would hand this `parseInt` the word
    «Unlimited» and take that door down in the language nobody tests in."""
    planes, constants = web
    for plan in Plan:
        cell = planes[plan.name]["members"]
        assert cell == constants["UNLIMITED"] or cell.isdigit(), (
            f"{plan.name}.members = «{cell}» is neither an integer nor {constants['UNLIMITED']}"
        )


# ---------------------------------------------------------------------------
# The forms, per language (issue #226)
# ---------------------------------------------------------------------------


def test_every_served_language_writes_all_four_forms(web):
    """A language short of a form prints a Spanish word inside its own table.

    And it does it with no error anywhere, which is why it is checked from the
    side that rots: the list of languages comes from `lib/i18n/index.ts`, so
    adding one and forgetting its forms fails HERE instead of on the page."""
    _, constants = web
    forms = _read_limit_forms(constants)
    for locale in _served_locales():
        assert locale in forms, (
            f"«{locale}» is served (`LOCALES` in lib/i18n/index.ts) and has no entry in "
            "`LIMIT_FORMS`: its pricing table would print the Spanish words"
        )
        missing = [name for name in FORM_NAMES if not forms[locale].get(name)]
        assert not missing, f"«{locale}» is missing the forms {missing} in `LIMIT_FORMS`"


def test_the_spanish_forms_are_the_canonical_cells(web):
    """The equality that makes the cross above a statement about the PAGE.

    A cell is the datum and the Spanish word at the same time. If Spanish ever
    stops printing the canonical value, every assertion in this file would still
    pass while the Spanish page printed something else — the guard would go on
    checking a token nobody sees."""
    _, constants = web
    forms = _read_limit_forms(constants)
    spanish = forms["es"]
    assert spanish["unlimited"] == constants["UNLIMITED"]
    assert spanish["no"] == constants["NO"]
    assert spanish["perMonth"] == constants["PER_MONTH"]


#: Files allowed TODAY to write one of the forms as a literal, with the reason.
#: **It may only shrink**, like `NO_RLS_WITH_REASON` and `EXCEPTIONS_WITH_REASON`,
#: and a second test below deletes an entry that stops protecting anything.
WRITES_A_FORM_WITH_REASON: dict[str, dict[str, str]] = {
    "apps/web/src/lib/i18n/es.ts": {
        "/mes": "it is the suffix of an AMOUNT («29 € /mes») in `/studio/ajustes`'s "
        "list of plan offers, not a cell of the limits table — a different fact that "
        "happens to be spelled the same. The entry MOVED here from that screen on "
        "2026-08-21 when the studio's phase 1 of #226 took its copy into the "
        "catalogue: the literal moved, so the exception moves with it. The English "
        "half needs no entry, because «/mo» is not a canonical Spanish form",
    },
}


def _forms_written_outside(wanted: set[str]) -> list[str]:
    """(file, form) for every literal of `apps/web/src` that is one of them."""
    web_src = ROOT / "apps" / "web" / "src"
    offenders: list[str] = []
    for path in sorted(web_src.rglob("*")):
        if path.suffix not in {".ts", ".tsx", ".astro"} or path == PLANES_TS:
            continue
        rel = path.relative_to(ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        literals = set(re.findall(r"'((?:[^'\\\n]|\\.)*)'", source))
        for hit in sorted(wanted & literals):
            if hit in WRITES_A_FORM_WITH_REASON.get(rel, {}):
                continue
            offenders.append(f"{rel}: «{hit}»")
    return offenders


def test_no_other_file_writes_the_spanish_forms(web):
    """`printLimit` is the only door a cell is printed through.

    The forms are three short strings, so the cheapest way to translate a table
    is to write them again in the page — and then the Spanish page has two
    sources for «Ilimitado» and the English one has a word nobody can find. The
    signal is textual, so a file that has to NAME a form in its prose has to name
    it differently; that discipline is the same one `test_money_authority.py`
    imposes."""
    _, constants = web
    offenders = _forms_written_outside({constants["UNLIMITED"], constants["PER_MONTH"]})
    assert not offenders, (
        "these files write a canonical cell form as a literal instead of going "
        "through `planes.ts::printLimit`:\n  - " + "\n  - ".join(offenders)
    )


def test_the_probe_still_bites(web):
    """A guard rewritten during a migration has to be shown to still fall.

    The de-synchronisation this file exists for is a FIGURE that stops matching,
    so that is what is fabricated: the parsed table with one cap moved by one.
    If this passes, the rewrite turned the cross into decoration (#196)."""
    planes, constants = web
    tampered = {plan: dict(fields) for plan, fields in planes.items()}
    real = limits_for(Plan.PRO).members
    assert real is not None, "PRO stopped having a member cap: rewrite this probe"
    tampered["PRO"]["members"] = str(real + 1)

    def crosses(table: dict[str, dict[str, str]]) -> bool:
        for plan in Plan:
            expected = limits_for(plan).members
            written = table[plan.name]["members"]
            if expected is None:
                if written != constants["UNLIMITED"]:
                    return False
            elif written != str(expected):
                return False
        return True

    assert crosses(planes), "the real table does not cross: this probe cannot say anything"
    assert not crosses(tampered), "a moved cap goes unnoticed: the cross is decoration"


def test_an_exception_that_protects_nothing_must_be_deleted(web):
    """An exception that is no longer needed is an open door with no reason.

    Checked from the side that rots: if the excepted file no longer writes the
    form, the line is slack and has to go — which is what makes the list empty
    itself instead of sitting there for ever."""
    _, constants = web
    known = {constants["UNLIMITED"], constants["PER_MONTH"]}
    for rel, allowed in WRITES_A_FORM_WITH_REASON.items():
        path = ROOT / rel
        assert path.exists(), f"{rel} no longer exists: drop its exception"
        literals = set(re.findall(r"'((?:[^'\\\n]|\\.)*)'", path.read_text(encoding="utf-8")))
        for form, reason in allowed.items():
            assert form in known, f"{rel}: «{form}» is not a form of `LIMIT_FORMS` any more"
            assert form in literals, (
                f"{rel} no longer writes «{form}»: delete the exception ({reason})"
            )


# ---------------------------------------------------------------------------
# The media library (ADR-060, epic #383)
# ---------------------------------------------------------------------------


def _bytes_cell(n: int) -> str:
    """How the table writes a byte count: whole GB when it is one, else whole MB.

    Decimal units (10⁹, like every screen of the product) and never a decimal
    point: «0,5 GB» would need a comma in Spanish and a point in English inside a
    cell that `printLimit` does not translate, so the table says «500 MB».
    """
    from aerset_domain.entitlements import GB, MB

    if n % GB == 0:
        return f"{n // GB} GB"
    assert n % MB == 0, f"{n} bytes is neither whole GB nor whole MB: the table cannot print it"
    return f"{n // MB} MB"


def test_the_media_cells_match(web):
    """What `/precios` prints about storage is what the upload and download refuse with."""
    from aerset_domain.entitlements import MEDIA_FILE_LIMITS

    planes, constants = web
    for plan in Plan:
        limits = limits_for(plan)
        cells = planes[plan.name]
        assert cells["media_storage"] == _bytes_cell(limits.media_storage_bytes), plan.name
        assert cells["media_downloads"] == (
            f"{_bytes_cell(limits.media_download_bytes_per_month)}{constants['PER_MONTH']}"
        ), plan.name
        assert cells["media_photo_max"] == _bytes_cell(MEDIA_FILE_LIMITS[plan].photo_max_bytes)
        assert cells["media_video_max"] == _bytes_cell(MEDIA_FILE_LIMITS[plan].video_max_bytes)


def test_the_media_probe_bites(web):
    """A capacity moved by one gigabyte has to fall (#196)."""
    planes, _ = web
    real = limits_for(Plan.PRO).media_storage_bytes
    assert planes["PRO"]["media_storage"] == _bytes_cell(real)
    assert _bytes_cell(real + 1_000_000_000) != planes["PRO"]["media_storage"]


def test_the_free_trial_the_pages_print_is_the_one_the_gate_spends():
    """«10 consultas de prueba» is printed by hand in six strings (the Gratis ticket, the
    sign-up list and the note under the assistant cap in the table and the calculator, es and en). The number comes from `entitlements.FREE_TRIAL_TURNS` and
    nowhere else: this reads each string and compares, so a change of the constant that
    forgets the pages is red instead of a promise the gate does not keep."""
    root = Path(__file__).resolve().parents[3] / "apps/web/src/lib/i18n"
    for name, pattern in (
        ("es.ts", r"(\d+) consultas de prueba"),
        ("en.ts", r"(\d+) trial queries"),
    ):
        found = re.findall(pattern, (root / name).read_text(encoding="utf-8"))
        assert len(found) == 3, f"{name}: the Gratis ticket, the sign-up list and the table note"
        assert {int(n) for n in found} == {FREE_TRIAL_TURNS}, name
