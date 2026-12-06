# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Python message catalogue, crossed against everything it duplicates.

Issue **#226**. `aerset_domain.messages` is the second half of appendix A6's
order — first the column, then the catalogue — and it is what lets the nine
customer mails exist in English.

## What the interpreter already guarantees, and what it cannot

The shapes are frozen keyword-only dataclasses with **no defaults**, so a
language that forgets a field or invents one raises `TypeError` at IMPORT time:
the service does not start rather than sending half a mail. That is the property
`Record<Locale, Messages>` gives the web catalogue by not compiling, brought over
as far as Python can bring it.

What the interpreter cannot see is a field that is present and WRONG, and every
test in this file is one of those:

  - a string that is there and **empty** — a mail with a blank paragraph;
  - a template that **dropped a placeholder** — a mail whose date is simply
    missing and which reads perfectly well;
  - a field **copied across untranslated** — the failure that is invisible in a
    review because the diff shows a value in every language;
  - the vocabulary of languages **drifting** between the three files that hold
    it and cannot import each other. That is the shape of the 0084 test, and of
    `preguntas.ts` against the domain, and of `planes.ts` against
    `entitlements.py`: the copies are the price, and something crossing them is
    what keeps them honest.

## And the consent sentences, which are the hole this file used to hold open

They are not in `MailMessages` on purpose: every field of that dataclass is
compulsory in every language, and these must be able to be ABSENT. They are
stored with the row as the evidence of what somebody agreed to, so a second
language is a different legal text that a person has to sign (appendix E2, and
§1.6 of the dossier).

Until **2026-08-21** this section held
`test_the_consent_sentence_has_no_english_until_the_owner_signs_one`, worded as
an instruction: the registry was Spanish-only, and the commit that added English
was the commit that deleted the guard — one without the other, no. That is what
happened. The owner signed two sentences and they went in verbatim, so what
stands here now is `test_the_english_consent_is_the_one_the_owner_signed`,
pinning them LITERALLY with the date of the signature. The danger did not end
when the sentence arrived; it changed shape, from «a translation slips in as a
catalogue entry» to «somebody tidies a signed legal text inside a diff about
something else».
"""

from __future__ import annotations

import ast
from dataclasses import fields, is_dataclass
from pathlib import Path
from string import Formatter

import pytest
from test_comment_stripping import ROOT

from aerset_domain.contacto import CONSENTIMIENTO as CONSENT_CONTACTO
from aerset_domain.contacto import PROPOSITO as PURPOSE_CONTACTO
from aerset_domain.language import DEFAULT_LOCALE, LOCALES, MAIL_LOCALES
from aerset_domain.messages import CATALOGUE, CONSENT, consent_messages, mail_messages
from aerset_domain.waitlist import CONSENTIMIENTO as CONSENT_WAITLIST
from aerset_domain.waitlist import PROPOSITO as PURPOSE_WAITLIST

PACKAGE = ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "messages"


def _strings(node: object, path: str = "") -> list[tuple[str, str]]:
    """Every `(dotted name, value)` a `MailMessages` tree holds."""
    out: list[tuple[str, str]] = []
    for field in fields(node):  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        value = getattr(node, field.name)
        where = f"{path}.{field.name}" if path else field.name
        if is_dataclass(value):
            out.extend(_strings(value, where))
        else:
            out.append((where, value))
    return out


def _placeholders(template: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(template) if name}


# ---------------------------------------------------------------------------
# 1 · The vocabulary, crossed where it cannot import itself
# ---------------------------------------------------------------------------


def test_the_catalogue_and_the_mail_vocabulary_are_the_same_fact() -> None:
    """Two files stating one thing, and the day they disagree nothing goes red.

    `MAIL_LOCALES` is what `mail_locale` narrows a person's preference through,
    and `CATALOGUE` is what a builder then asks for the words. A language in the
    first with no entry in the second is a `KeyError` inside a nightly job; a
    language in the second that never reaches the first is a translation nobody
    receives, which leaves no trace at all.
    """
    assert set(MAIL_LOCALES) == set(CATALOGUE), (
        f"MAIL_LOCALES holds {sorted(MAIL_LOCALES)} and the catalogue holds {sorted(CATALOGUE)}"
    )


def test_a_mail_language_is_a_language_we_serve() -> None:
    """The catalogue cannot invent a locale the rest of the product does not know.

    `LOCALES` is the vocabulary of `/studio/cuenta`, of the `CHECK` of 0096 and
    of the web's routing. Writing mails in a language nobody can choose is copy
    that will never be read; the door is the account screen, not this package.
    """
    assert set(CATALOGUE) <= set(LOCALES), (
        f"{sorted(set(CATALOGUE) - set(LOCALES))} are not languages this product "
        "serves — a mail catalogue is not the place a locale gets born"
    )
    assert DEFAULT_LOCALE in CATALOGUE


# ---------------------------------------------------------------------------
# 2 · No field is present-and-wrong
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("code", sorted(CATALOGUE))
def test_no_string_is_empty(code: str) -> None:
    """An empty field is the failure the dataclass cannot see.

    A missing one is a `TypeError` at import; an empty one is a mail with a blank
    paragraph, a button with no label, or a subject line that arrives as nothing
    at all — and it passes every type check there is.
    """
    empty = [name for name, value in _strings(CATALOGUE[code]) if not str(value).strip()]
    assert not empty, f"{code} has empty copy: {empty}"


@pytest.mark.parametrize("code", sorted(CATALOGUE))
def test_every_template_keeps_the_placeholders_of_the_default(code: str) -> None:
    """A translation that DROPS a placeholder never raises.

    `"Expires on {expires}, in {days} days."` losing `{days}` produces a sentence
    that reads perfectly well and is missing the fact it was written to carry.
    `str.format` ignores the arguments it was not asked for, so the only symptom
    is somebody not being told when their certificate lapses.

    Crossed against the DEFAULT locale rather than pairwise, because Spanish is
    the original: every other language is a translation of it, and a placeholder
    it does not have is a placeholder that should not appear.
    """
    reference = dict(_strings(CATALOGUE[DEFAULT_LOCALE]))
    findings = []
    for name, value in _strings(CATALOGUE[code]):
        expected = _placeholders(reference[name])
        got = _placeholders(str(value))
        if expected != got:
            findings.append(
                f"{name}: {DEFAULT_LOCALE} has {sorted(expected)}, {code} {sorted(got)}"
            )
    assert not findings, (
        "these templates do not carry the same facts in every language:\n  - "
        + "\n  - ".join(findings)
    )


#: Fields that are legitimately the SAME string in two languages.
#:
#: **The list may only shrink**, like `NO_RLS_WITH_REASON` and
#: `EXCEPTIONS_WITH_REASON`: whoever finds a real translation for one deletes the
#: line. Every entry here is a word that is the same in both languages, a pure
#: template with no words in it, or a NAME — and a name translated is a thing the
#: reader then cannot find.
IDENTICAL_ON_PURPOSE: dict[str, str] = {
    "trial_end.row_plan": "«Plan» is the same word in both, and it is also the label of the "
    "column on the settings screen",
    "payment_failed.row_plan": "the same label as above",
    "expiry.plain_line": "a pure template: a dash, the title and the sentence, no words of ours",
    "expiry.html_bullet": "the same, with an em dash",
    "job_alert.plain_line": "a pure template: a dash and the notice sentence, no words of ours",
    "job_alert.html_bullet": "the bullet IS the notice sentence, no wording of its own",
    "notice_mail.plain_line": "a pure template: a dash and the class sentence, no words of ours",
    "notice_mail.html_bullet": "the bullet IS the class sentence, no wording of its own",
}


def test_no_field_is_left_untranslated_by_accident() -> None:
    """The failure a review cannot see: a value present in every language and
    identical in all of them.

    Copy is pasted between locales while a translation is in flight —
    `test_no_promises.py` says so in its own header and runs every language over
    every file for exactly that reason— and a block copied and not edited shows a
    diff full of green. The only mechanical signal is coincidence, so coincidence
    is what is listed, with a reason beside each one.
    """
    if len(CATALOGUE) < 2:
        pytest.skip("one language: nothing to cross")
    reference = dict(_strings(CATALOGUE[DEFAULT_LOCALE]))
    findings = []
    for code, messages in CATALOGUE.items():
        if code == DEFAULT_LOCALE:
            continue
        for name, value in _strings(messages):
            if name in IDENTICAL_ON_PURPOSE:
                continue
            if str(value) == str(reference[name]):
                findings.append(f"{code} · {name}: «{str(value)[:70]}»")
    assert not findings, (
        "these fields are byte for byte the Spanish one — either they were copied "
        "and never translated, or they coincide on purpose and belong in "
        "IDENTICAL_ON_PURPOSE with the reason written out:\n  - " + "\n  - ".join(findings)
    )


def test_an_exception_that_protects_nothing_must_be_deleted() -> None:
    """Checked from the side that rots, like the exception list of #223.

    An entry that no longer describes a coincidence is a licence nobody needs,
    and the day the field IS translated the line has to go with it.
    """
    reference = dict(_strings(CATALOGUE[DEFAULT_LOCALE]))
    slack = []
    for name, reason in IDENTICAL_ON_PURPOSE.items():
        assert name in reference, f"{name} is not a field of the catalogue any more"
        assert len(reason) > 20, f"{name}: the reason has to explain something"
        still = [
            code
            for code, messages in CATALOGUE.items()
            if code != DEFAULT_LOCALE and dict(_strings(messages))[name] == reference[name]
        ]
        if not still:
            slack.append(f"{name} ({reason})")
    assert not slack, (
        "these fields are translated now, so their exception protects nothing — "
        "delete them from IDENTICAL_ON_PURPOSE:\n  - " + "\n  - ".join(slack)
    )


# ---------------------------------------------------------------------------
# 3 · One wording, two languages: the sentence that is also a database row
# ---------------------------------------------------------------------------


def test_the_expiry_wording_did_not_move_in_spanish() -> None:
    """The mail rebuilds a sentence `notifications` already holds.

    That is the only way an English reader gets an English mail all the way down
    instead of an English frame around a Spanish sentence — but it means the
    catalogue is now the source of a string that is ALSO in the database, so if
    the Spanish wording moves, the panel and every row written before it disagree
    with every row written after.

    Pinned literally, and it has to stay literal: a test that compared the
    catalogue against itself would pass whatever the copy said.
    """
    from datetime import date

    from aerset_worker.jobs.document_expiry import expiry_sentence

    lapses = date(2026, 8, 15)
    clash = date(2026, 8, 31)
    assert (
        expiry_sentence(expires_on=lapses, days_left=4, clash=None)
        == "Caduca el 15/08/2026, en 4 días."
    )
    assert expiry_sentence(expires_on=lapses, days_left=-2, clash=None) == "Caducó el 15/08/2026."
    assert expiry_sentence(expires_on=lapses, days_left=4, clash=clash) == (
        "Caduca el 15/08/2026 y no cubre el rodaje del 31/08/2026. "
        "Renuévalo antes o el rodaje se queda sin cobertura."
    )


def test_a_missing_date_gives_an_ugly_sentence_and_never_an_exception() -> None:
    """A nightly job writes this and there is nobody to catch anything.

    The in-app notice is the source of truth and is already written by the time
    the mail is reached, so a broken row has to cost the mail's looks and not the
    warning itself.
    """
    from aerset_worker.jobs.document_expiry import expiry_sentence

    for code in CATALOGUE:
        said = expiry_sentence(expires_on=None, days_left=0, clash=None, locale=code)
        assert said.strip()


# ---------------------------------------------------------------------------
# 4 · The consent sentences: the hole, held open
# ---------------------------------------------------------------------------


#: The English consent, **word for word as the owner signed it on 2026-08-21**,
#: re-signed on 2026-09-29 with the product's new name, Aerset (#317) and
#: nothing else changed.
#:
#: This is the test-side copy of `messages/en.py::CONSENT`, and the duplication
#: is the point: a test that read the catalogue and compared it against itself
#: would pass whatever the sentence said, which is the failure
#: `test_the_expiry_wording_did_not_move_in_spanish` exists to avoid one block
#: further up. Here it costs more than looks — the string is what the two public
#: forms paint and what `consent_text` freezes into every row written from
#: `/en/…`, so an edit to it is not a copy change, it is a second legal text.
#:
#: The signature is dated in this comment on purpose. Anybody who finds these
#: two blocks disagreeing has one question to answer and it is not «which one is
#: newer»: it is **who signed the other one**.
SIGNED_EN_2026_08_21 = {
    "waitlist": (
        "I consent to Aerset storing my email address for one purpose only: "
        "to let me know when beta places open. I will receive one email to confirm it "
        "and another when there is room. I can unsubscribe with one click from either."
    ),
    "contact_form": (
        "By sending this, Aerset stores your name, your address and your message for "
        "one purpose only: to read your message and reply to you. We will send you an "
        "email to validate that the address is yours; until you click it, nobody reads "
        "the message. If you do not validate it, it deletes itself."
    ),
}


def test_the_english_consent_is_the_one_the_owner_signed() -> None:
    """The test that REPLACED the lock, in the commit that opened it.

    Until 2026-08-21 this section held
    `test_the_consent_sentence_has_no_english_until_the_owner_signs_one`, a
    guard worded as an instruction: the registry was Spanish-only, and the
    commit that added English was the commit that deleted the guard. That is
    what happened, and this is what stands in its place — because the danger
    does not end when the sentence arrives, it changes shape. Before, it was a
    translation slipping in as a routine catalogue entry; now it is somebody
    tidying a signed legal text inside a diff about something else.

    So the English is pinned LITERALLY, with the date of the signature beside
    it, and both fields are checked: an edit for a typo, for house style, or to
    follow a Spanish wording that moved is red here rather than invisible in the
    rows it would start writing.
    """
    assert set(CONSENT) == {"es", "en"}, (
        f"the consent registry holds {sorted(CONSENT)}. Every key here is a "
        "SIGNED sentence, never a translated one: read `shapes.ConsentMessages`"
    )
    english = CONSENT["en"]
    assert english.waitlist == SIGNED_EN_2026_08_21["waitlist"]
    assert english.contact_form == SIGNED_EN_2026_08_21["contact_form"]


def test_the_purpose_is_bounded_by_the_consent_that_was_signed() -> None:
    """The small print may not describe a use the consent does not cover.

    Both pages paint the purpose TWICE: inside the consent sentence, and again
    on its own in the «what we do with your address» list. In Spanish that is
    one string interpolated into the other (`waitlist.PROPOSITO`), so the two
    cannot disagree; in any other language they are two fields, and two fields
    drift.

    Drifting here is not cosmetic. The row freezes the consent, and the list is
    what the person actually reads afterwards to find out what was agreed to —
    so a purpose that is not INSIDE the sentence is a use nobody consented to,
    written in prose that reads perfectly well.
    """
    findings = []
    for code, consent in CONSENT.items():
        for sentence, purpose in (
            ("waitlist", consent.waitlist_purpose),
            ("contact_form", consent.contact_form_purpose),
        ):
            if purpose not in getattr(consent, sentence):
                findings.append(f"{code} · {sentence}: «{purpose}» is not inside the sentence")
    assert not findings, (
        "these purposes are not bounded by the consent that was signed:\n  - "
        + "\n  - ".join(findings)
    )


def test_an_unsigned_language_gets_no_consent_and_never_somebody_elses() -> None:
    """The one place `consent_messages` may NOT behave like `mail_messages`.

    Its neighbour falls back to Spanish, deliberately: a mail in the wrong
    language is recoverable because the person can write back. A consent is not
    — the sentence painted beside the button is the sentence the row freezes, so
    a Spanish fallback under an English page would record that somebody agreed
    to a text they never read, which is the failure appendix E2 found and the
    whole reason this block sits outside `MailMessages`.

    Probed with a locale the product does not serve rather than with one it
    does: every language in `LOCALES` today has a signed sentence, so asking one
    of those would assert nothing about the branch that matters.
    """
    assert consent_messages("es") is CONSENT["es"]
    assert consent_messages("en") is CONSENT["en"]
    assert consent_messages("de") is None  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


def test_the_spanish_consent_in_the_catalogue_is_the_one_that_is_stored() -> None:
    """Two copies of one sentence, crossed — the shape of the 0084 test.

    The catalogue may not import `waitlist.py` or `contacto.py`: a catalogue that
    reaches a domain module is how a rule's text ends up inside one without
    anybody pasting it (`test_i18n_frontier.py`). So the sentence is written out
    twice and this is what stops the two drifting — and here drifting is not a
    cosmetic problem, it is the catalogue claiming somebody consented to
    something the database does not hold.
    """
    assert CONSENT[DEFAULT_LOCALE].waitlist == CONSENT_WAITLIST
    assert CONSENT[DEFAULT_LOCALE].contact_form == CONSENT_CONTACTO
    # The purposes are the same two copies for the same reason: in Spanish they
    # are what the domain module interpolates INTO the sentence, so a drift here
    # would be the catalogue bounding the use differently from the row.
    assert CONSENT[DEFAULT_LOCALE].waitlist_purpose == PURPOSE_WAITLIST
    assert CONSENT[DEFAULT_LOCALE].contact_form_purpose == PURPOSE_CONTACTO


# ---------------------------------------------------------------------------
# 5 · The catalogue reaches nothing, and nothing reaches into it
# ---------------------------------------------------------------------------

#: What a module of this package may import. Anything else and the catalogue can
#: hold a rule's text without anybody having pasted one — the mechanical half of
#: the i18n frontier, which `test_i18n_frontier.py` already enforces on the
#: TypeScript side and which had no Python side to enforce until now.
#:
#: `aerset_domain.language` is in because the catalogue is keyed BY locale and
#: that is where the vocabulary lives; `structlog` because the fallback says so
#: out loud; `dataclasses` and `typing` because that is what the shapes are made
#: of. Nothing from `apps/`, nothing normative, nothing that computes anything.
CATALOGUE_MAY_IMPORT = frozenset(
    {
        "__future__",
        "dataclasses",
        "typing",
        "structlog",
        "aerset_domain.language",
        "aerset_domain.messages",
        "aerset_domain.messages.shapes",
        "aerset_domain.messages.es",
        "aerset_domain.messages.en",
    }
)


def _module_imports(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
    return names


def _catalogue_modules() -> list[Path]:
    return sorted(p for p in PACKAGE.rglob("*.py") if "__pycache__" not in p.parts)


def test_the_catalogue_package_is_actually_there() -> None:
    """A walk over a directory that was renamed reports zero findings and looks
    clean. The failure of `test_release_paths.py` (#196), applied here."""
    found = _catalogue_modules()
    assert len(found) >= 4, f"only {len(found)} catalogue modules were read: the walk broke"
    assert {p.name for p in found} >= {"__init__.py", "shapes.py", "es.py", "en.py"}


@pytest.mark.parametrize("path", _catalogue_modules(), ids=lambda p: p.name)
def test_a_catalogue_module_imports_only_itself(path: Path) -> None:
    outside = sorted(_module_imports(path.read_text(encoding="utf-8")) - CATALOGUE_MAY_IMPORT)
    assert not outside, (
        f"{path.name} imports {outside}. The catalogue holds INTERFACE copy and "
        "nothing else; reaching a domain module is how a rule's text ends up in it "
        "without anybody having pasted one"
    )


def test_the_import_detector_bites() -> None:
    """The probe, so the sweep above cannot be green because it saw nothing."""
    assert _module_imports("from aerset_domain.regime import Citation") == {"aerset_domain.regime"}
    assert _module_imports("import gettext") == {"gettext"}
    assert not _module_imports("from aerset_domain.language import Locale") - CATALOGUE_MAY_IMPORT


# ---------------------------------------------------------------------------
# 6 · The fallback, which should never fire and is here because it is silent
# ---------------------------------------------------------------------------


def test_an_unknown_locale_falls_back_to_spanish_and_does_not_raise() -> None:
    """It should never fire — `mail_locale` narrows first, and the two
    vocabularies are crossed above.

    It is here because of what firing would cost: a `KeyError` raised inside a
    Stripe webhook or a nightly job, i.e. at the worst possible moment and out of
    sight. The direction is the product's: a mail in the wrong language is
    recoverable, and no mail at all is not.
    """
    assert mail_messages("de") is CATALOGUE[DEFAULT_LOCALE]  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


# ---------------------------------------------------------------------------
# 6 · THE NOTICE REGISTRIES, which nothing crossed until wave 64
# ---------------------------------------------------------------------------
#
# `CATALOGUE` above is the nine MAILS, and everything in sections 2 and 3 walks
# it. Beside it this package holds a second family with a different shape — the
# blocks whose payload is a `dict[str, str]` of templates keyed by a string the
# CALLER writes: `BATTERY_HEALTH.notices`, `FLEET_ALERTS.notices`,
# `TRAINING.notices`, `AGENT_FLIGHT.notes` and, since #249,
# `SPOT_SUGGESTIONS.notices`.
#
# **Nothing crossed those, and the interpreter cannot**: their shapes declare one
# field, a `dict`, so a language missing half its keys imports perfectly and the
# accessor answers WITH THE KEY (`training_notice`, `fleet_alert_notice`,
# `spot_suggestion_notice` all do, deliberately, because their caller is a nightly
# job with nobody to catch anything). The symptom of a missing key is therefore a
# bell notice reading `spot_suggestion.body`, at ERROR in a log, in one language
# only. Same for a dropped placeholder, which is the failure section 2 already
# describes for the mails: the sentence reads perfectly and is missing the figure
# it was written to carry.
#
# The registries are DISCOVERED and not listed, for the reason `test_error_codes`
# discovers its families: a list is what somebody forgets to extend, and the block
# added next month would be crossed by nothing while this file looked green.


def _notice_registries() -> dict[str, dict[str, dict[str, str]]]:
    """`registry name → {locale → {key → template}}`, found by walking the module.

    A registry qualifies when it is a `dict` keyed by the locales we serve whose
    values are dataclasses declaring exactly one field and that field is a `dict`.
    `CATALOGUE`, `CONSENT` and `QUOTA` do not qualify — they are trees of named
    strings, and sections 2 and 3 already walk them.
    """
    import aerset_domain.messages as catalogue_module

    found: dict[str, dict[str, dict[str, str]]] = {}
    for name in dir(catalogue_module):
        if not name.isupper():
            continue
        registry = getattr(catalogue_module, name)
        if not isinstance(registry, dict) or DEFAULT_LOCALE not in registry:
            continue
        block = registry[DEFAULT_LOCALE]
        if not is_dataclass(block):
            continue
        declared = fields(block)
        if len(declared) != 1:
            continue
        payload = getattr(block, declared[0].name)
        if not isinstance(payload, dict):
            continue
        found[name] = {
            locale: getattr(value, declared[0].name) for locale, value in registry.items()
        }
    return found


def test_the_registry_walk_is_not_looking_at_nothing() -> None:
    """A discovery that matches nothing is green for ever (#196)."""
    found = _notice_registries()
    assert len(found) >= 4, f"only {sorted(found)} qualified: the walk stopped seeing them"
    assert "SPOT_SUGGESTIONS" in found
    assert "TRAINING" in found


def test_every_notice_registry_carries_the_same_keys_in_every_language() -> None:
    """A key the default locale has and another does not answers WITH THE KEY.

    Not with an exception and not with the Spanish sentence: the three accessors
    fall back to the code itself, on purpose, because they are called from nightly
    jobs. So the only symptom is somebody's bell reading `spot_suggestion.body`,
    and only in the language nobody on this team is reading.
    """
    findings = []
    for name, by_locale in sorted(_notice_registries().items()):
        reference = set(by_locale[DEFAULT_LOCALE])
        for locale, notices in sorted(by_locale.items()):
            missing = sorted(reference - set(notices))
            extra = sorted(set(notices) - reference)
            if missing or extra:
                findings.append(f"{name}[{locale}]: missing {missing}, unexpected {extra}")
    assert not findings, (
        "these notice registries do not carry the same keys in every language:\n  - "
        + "\n  - ".join(findings)
    )


def test_every_notice_keeps_the_placeholders_of_the_default() -> None:
    """Crossed against the default locale, like section 2 and for the same reason.

    Spanish is the original; a placeholder a translation does not have is one that
    should not be there, and one it dropped is a figure that silently stops being
    said. `str.format` ignores what it was not asked for, so nothing goes red.
    """
    findings = []
    for name, by_locale in sorted(_notice_registries().items()):
        reference = by_locale[DEFAULT_LOCALE]
        for locale, notices in sorted(by_locale.items()):
            if locale == DEFAULT_LOCALE:
                continue
            for key, template in sorted(notices.items()):
                if key not in reference:
                    continue
                expected = _placeholders(reference[key])
                got = _placeholders(template)
                if expected != got:
                    findings.append(
                        f"{name}.{key}: {DEFAULT_LOCALE} has {sorted(expected)}, "
                        f"{locale} {sorted(got)}"
                    )
    assert not findings, (
        "these notices do not carry the same facts in every language:\n  - "
        + "\n  - ".join(findings)
    )


def test_no_notice_is_empty() -> None:
    """An empty template is a bell row with a title and no body."""
    empty = [
        f"{name}[{locale}].{key}"
        for name, by_locale in sorted(_notice_registries().items())
        for locale, notices in sorted(by_locale.items())
        for key, template in sorted(notices.items())
        if not str(template).strip()
    ]
    assert not empty, f"empty notices: {empty}"
