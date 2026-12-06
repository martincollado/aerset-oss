# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Python message catalogue: what the SERVER writes, per language.

Issue **#226**, and the second half of the order appendix A6 of
`docs/decisiones/i18n-dossier.md` set in capitals — **first the column, then the
catalogue**. Migration 0096 put the account's language column in place and
`recipients.py` is the one module allowed to read it; this package is what turns
that answer into words. (The column is not named here on purpose:
`test_account_language_web.py` keeps a list of the Python files that may say it
out loud, and that list may only shrink.)

## What is in here, and what is deliberately not

In: the copy of the **nine customer mails**. Out, and each absence is a decision:

  - **`build_platform_alert_email`.** It goes to whoever operates Aerset, not
    to a customer. A6 wrote the exception and this is where it is kept.
  - **Anything the product AFFIRMS about the regulation.** The permit catalogue,
    the corpus citations, `regime.py` and the engine's verdicts stay out for
    ever: German regulation is another regulation and not a translation of this
    one. `test_i18n_frontier.py` is the guard, and this package is exactly what
    it was written forward for — until today there was no Python catalogue for
    it to point at.
  - **The consent sentences of the two public forms.** They are in `CONSENT`
    below and NOT in `MailMessages`, because they are stored with the row and a
    translation of one is a different legal text somebody has to sign. Spanish
    and English (signed 2026-08-21) are there; a language the product serves and
    has no signature for is served no public form rather than somebody else's
    sentence — see `consent_messages` and `shapes.ConsentMessages`.

## How to reach it

    from aerset_domain.messages import mail_messages

    copy = mail_messages(mail_locale(recipient.locale))

**Always through `mail_locale` and never with the raw preference.** `resolve`
answers *what did this person ask for*; `mail_locale` answers *what can we
actually write*, and it is the one that knows whether the catalogue has that
language. A builder handed a locale this package does not carry falls back to
Spanish here as well, with a line at ERROR — the same direction as everywhere
else in the product: a mail in the wrong language is recoverable, half a mail in
each language is not.

## Adding a language, in order

1. A module beside `es.py` and `en.py` with a complete `MESSAGES`. Until every
   field is there the interpreter refuses to import it, which is the whole reason
   the shapes are dataclasses (see `shapes.py`).
2. One entry in `CATALOGUE` below.
3. The locale in `language.MAIL_LOCALES`, which is what makes `mail_locale`
   start answering it — i.e. the act of shipping a translated mail.

`packages/shared-domain/tests/test_message_catalogue.py` crosses steps 2 and 3
and refuses to let them drift apart, which is the shape of the 0084 test.
"""

from __future__ import annotations

import structlog

from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import en as _en
from aerset_domain.messages import es as _es
from aerset_domain.messages.shapes import (
    AgentFlightMessages,
    BatteryHealthMessages,
    BetaInviteMessages,
    ConsentMessages,
    ContactReplyMessages,
    ContactSummaryMessages,
    EquipmentWarningMessages,
    ExpiryMessages,
    FixedLines,
    FleetAlertMessages,
    FlightConditionMessages,
    FlightContextMessages,
    FlightExportMessages,
    FlightImportMessages,
    FlightPapersMessages,
    FlightStatsMessages,
    JobAlertMessages,
    JobBoardMessages,
    JobMatchMessages,
    LiveAlertMessages,
    MailMessages,
    MoneyMessages,
    NotamMessages,
    NotFoundMessages,
    NoticeKindMessages,
    NoticeKinds,
    NoticeMailMessages,
    OccurrenceMessages,
    PaymentFailedMessages,
    PreflightVideoMessages,
    QuotaMessages,
    RecordedTrackMessages,
    RefusalMessages,
    ShellMessages,
    SpotSuggestionMessages,
    SupportReplyMessages,
    TeamInviteMessages,
    TrainingMessages,
    TrialEndMessages,
    ViabilityMessages,
    WaitlistConfirmMessages,
)

log = structlog.get_logger()

#: Every language the mail catalogue is actually written in.
#:
#: Crossed against `language.MAIL_LOCALES` by the test suite: those two are two
#: statements of the same fact in two files that cannot import each other's
#: intent, and the day they disagree the symptom is a mail in the wrong language
#: with nothing going red.
CATALOGUE: dict[Locale, MailMessages] = {
    "es": _es.MESSAGES,
    "en": _en.MESSAGES,
}

#: The consent sentences, by language. **A key here is a SIGNATURE, not a
#: translation** — read `shapes.ConsentMessages` before adding one.
#:
#: Spanish is the original. English arrived on **2026-08-21**, signed by the
#: owner (issue #226, decision 1 of appendix E5), and is what let
#: `/en/lista-de-espera` and `/en/contacto` be served at all: those two pages
#: paint this sentence verbatim and the row freezes what was painted.
#:
#: **It is a `dict` and not a `Record`-shaped mapping over `LOCALES`, and that
#: is deliberate.** `CATALOGUE` must be complete — half a mail catalogue is a
#: mail with a blank paragraph — but a language the product serves may perfectly
#: well have no signed consent yet, and the honest thing then is for the public
#: form not to be served in it rather than for it to borrow a sentence somebody
#: else signed. `consent_messages` below is where that «not served» is decided,
#: once, instead of at each caller.
CONSENT: dict[Locale, ConsentMessages] = {
    "es": _es.CONSENT,
    "en": _en.CONSENT,
}


def mail_messages(locale: Locale) -> MailMessages:
    """The copy for one language, falling back to Spanish rather than to nothing.

    It should never have to fall back: `language.mail_locale` already narrows a
    person's preference to a language the catalogue carries, and the two
    vocabularies are crossed by a test. The guard is here because the failure it
    covers is silent — a locale retired from the catalogue and left in
    `MAIL_LOCALES` would otherwise raise a `KeyError` inside a webhook or a
    nightly job, i.e. at the worst possible moment and out of sight.
    """
    found = CATALOGUE.get(locale)
    if found is None:
        log.error(
            "mail_catalogue_missing_locale",
            locale=locale,
            falling_back_to=DEFAULT_LOCALE,
        )
        return CATALOGUE[DEFAULT_LOCALE]
    return found


def consent_messages(locale: Locale) -> ConsentMessages | None:
    """The signed consent sentences for one language, or `None` if there are none.

    **`None` does not mean «use Spanish», and that is the entire reason this is
    not shaped like `mail_messages`.** A mail falls back to Spanish because a
    mail in the wrong language is recoverable — the person writes back. A
    consent cannot: the sentence painted beside the button is the sentence the
    row freezes, so serving a Spanish one to somebody reading an English page
    would record that they agreed to a text they never read, and nothing
    anywhere would go red. That is the failure appendix E2 found.

    So the answer to «this language has no signed consent» is that the public
    form is not served in it — not that it borrows one. Whoever calls this
    decides how to say that (the two policy endpoints answer in the default
    locale, and the marketing route for that language simply does not exist yet:
    a page under `pages/en/` is what makes an address exist at all).

    It is a lookup and not a branch at each call site on purpose: there are two
    endpoints and there will be a third, and «what do we do when there is no
    signed sentence» is one decision, not three.
    """
    return CONSENT.get(locale)


def served_consent(locale: Locale) -> tuple[Locale, ConsentMessages]:
    """Which language the consent can ACTUALLY be served in, and its sentences.

    The other half of `consent_messages`, and the pair has to be read together.
    That one answers «is there a signed sentence in this language» and returns
    `None` so nobody can mistake a fallback for a translation. This one answers
    the question the two policy endpoints actually have to answer — «what do I
    put in this response» — and it answers it with the LOCALE beside the text,
    which is the only shape that cannot lie.

    **Returning the locale is the whole design, and it is what the page checks.**
    A request for a language with no signed sentence gets the default locale's
    sentence AND the default locale's name; `lib/i18n::answersIn` sees that the
    answer is not written in the language it asked for, `policyFor` returns
    `null`, and the page paints **no form at all** and says why. Folding in
    silence — answering Spanish under an `en` label, or answering `en` over a
    Spanish sentence — is the failure appendix E2 found: a row recording consent
    to a text that person could not read, with nothing going red.

    **And it is what the SUBMIT freezes.** The two write functions take the
    consent text as a parameter (`app_waitlist_join`, `app_contact_submit`), so
    the route stores what this returned rather than a module constant: served and
    stored come from one call, and «the sentence shown and the sentence stored do
    not diverge» stops being a rule somebody has to remember.

    The default locale is asserted present by the type rather than guarded — a
    `CONSENT` without it is a product with no public forms at all, which is a
    `KeyError` at import in the tests and not a silent Sunday.
    """
    found = CONSENT.get(locale)
    if found is None:
        return DEFAULT_LOCALE, CONSENT[DEFAULT_LOCALE]
    return locale, found


#: What a plan limit SAYS when it refuses, by language. Issue #226, appendix F5.
#:
#: **Complete over `LOCALES`, and that is a stronger requirement than `CONSENT`
#: has.** A 402 is answered synchronously to whoever is looking at the screen, so
#: a locale the account screen offers and this registry does not carry is an
#: English studio getting a Spanish refusal — which is exactly the failure this
#: block was written to remove. `test_quota_messages.py` crosses the two and is
#: what stops a locale being offered before its refusals exist.
#:
#: The gap `mail_locale` holds open for the mails has no equivalent here on
#: purpose: a mail can honestly exist in fewer languages than the product does,
#: because it is written by us and read later; an error cannot, because it is the
#: product answering right now.
QUOTA: dict[Locale, QuotaMessages] = {
    "es": _es.QUOTA,
    "en": _en.QUOTA,
}


def quota_messages(locale: Locale) -> QuotaMessages:
    """The eight refusal sentences for one language, Spanish rather than nothing.

    It should never fall back: `QUOTA` is asserted complete over `LOCALES`. The
    guard is here because what it covers is silent — a locale retired from this
    registry and left in `LOCALES` would otherwise be a `KeyError` raised while
    answering a 402, i.e. a plan limit turned into a 500 in front of somebody who
    was about to be told to upgrade.
    """
    found = QUOTA.get(locale)
    if found is None:
        log.error(
            "quota_catalogue_missing_locale",
            locale=locale,
            falling_back_to=DEFAULT_LOCALE,
        )
        return QUOTA[DEFAULT_LOCALE]
    return found


#: What the assigned kit that should not go out today reads like, by language.
#: Issue **#226**; the sentences are issue **#113**'s.
#:
#: **Complete over `LOCALES`, like `QUOTA` and unlike `CONSENT`.** It is served
#: inside a 200 to whoever is looking at the shoot right now, so a language the
#: account screen offers and this registry does not carry would be an English
#: studio reading a Spanish warning about its own drone.
EQUIPMENT_WARNINGS: dict[Locale, EquipmentWarningMessages] = {
    "es": _es.EQUIPMENT_WARNINGS,
    "en": _en.EQUIPMENT_WARNINGS,
}

#: What a 422 says, by language. Issue **#226**, appendices F5 and H4. Complete
#: over `LOCALES` for the same reason `QUOTA` is: a refusal is the product
#: answering the person who is looking at the form right now.
#:
#: What is NOT complete is the set of CODES it carries, and that is a frontier
#: and a backlog at once — see `shapes.RefusalMessages` and the wave's report.
REFUSALS: dict[Locale, RefusalMessages] = {"es": _es.REFUSALS, "en": _en.REFUSALS}

#: The 404 template and its nouns, by language. Issue **#226**.
NOT_FOUND: dict[Locale, NotFoundMessages] = {"es": _es.NOT_FOUND, "en": _en.NOT_FOUND}

#: Fixed lines of ours that are constants or stored snapshots (see `shapes.FixedLines`).
FIXED_LINES: dict[Locale, FixedLines] = {"es": _es.FIXED_LINES, "en": _en.FIXED_LINES}

#: Why a NOTAM is on the operator's list, or why it is not, by language. Issue
#: **#226**; the sentences are the ones `aerset_domain.notam` used to compose
#: itself.
#:
#: **Complete over `LOCALES`, like `QUOTA` and `EQUIPMENT_WARNINGS`.** It is
#: served inside a 200 to whoever is looking at Operaciones right now, so a
#: language the account screen offers and this registry does not carry would be
#: an English studio reading in Spanish why a NOTAM was set aside — on the one
#: screen of the product where being unable to disagree with us is the whole
#: cost.
NOTAM: dict[Locale, NotamMessages] = {"es": _es.NOTAM, "en": _en.NOTAM}

#: Why each layer of a shoot's viability is in its state, by language. Issue
#: **#278**. **Complete over `LOCALES`, like `NOTAM`**: it is served inside a 200
#: to whoever opens a shoot, and a language with no entry here would be a shoot
#: page that stops loading over one of its six rows.
VIABILITY: dict[Locale, ViabilityMessages] = {"es": _es.VIABILITY, "en": _en.VIABILITY}

#: The words of «Rodando», the live view of a shoot, by language. Issue **#341**.
#: **Complete over `LOCALES`, like `VIABILITY`**: it is served inside a 200 every
#: thirty seconds to somebody about to fly, so a language missing here would be a
#: live view falling back mid-shoot.
LIVE: dict[Locale, LiveAlertMessages] = {"es": _es.LIVE, "en": _en.LIVE}

#: The words around the reading of the pre-flight video of «Rodando», by language.
#: Issue **#370**. **Complete over `LOCALES`, like `LIVE`**: served inside the
#: session the crew is running.
PREFLIGHT_VIDEO: dict[Locale, PreflightVideoMessages] = {
    "es": _es.PREFLIGHT_VIDEO,
    "en": _en.PREFLIGHT_VIDEO,
}


#: What the job board's projection says about an archived paper, by language.
#: Issue **#231** (the sentence) and **#226** (that it exists in two).
#:
#: **Complete over `LOCALES`, like `QUOTA` and `NOTAM`.** It is served inside a
#: 200 to whoever is looking at an application right now — and the reader is the
#: OFFERER, a different person from the candidate the sentence describes, so a
#: language the account screen offers and this registry does not carry is an
#: English studio reading in Spanish what somebody else has on file. That is the
#: exact gap #231 left open in writing.
JOB_BOARD: dict[Locale, JobBoardMessages] = {"es": _es.JOB_BOARD, "en": _en.JOB_BOARD}


#: The bell notice a finished DJI import leaves, by language. Issues **#242** and
#: **#243**.
#:
#: **Complete over `LOCALES`, like `QUOTA`, `NOTAM` and `JOB_BOARD`, and for a
#: reason none of those three has**: this is the one notice in the product written
#: in the language of a PERSON rather than at the default locale, because
#: `flight_import_jobs.user_id` says who uploaded the record. A locale the account
#: screen offers and this registry does not carry would silently put the notice
#: back into Spanish — i.e. it would look exactly like the bug this block exists
#: to fix. See `shapes.FlightImportMessages`.
FLIGHT_IMPORT: dict[Locale, FlightImportMessages] = {
    "es": _es.FLIGHT_IMPORT,
    "en": _en.FLIGHT_IMPORT,
}


#: The bell notice a finished history export leaves, by language. Issue **#248**.
#:
#: **Complete over `LOCALES`, for `FLIGHT_IMPORT`'s reason and not for `QUOTA`'s**:
#: this is the second notice in the product written in the language of a PERSON
#: rather than at the default locale, because `history_export_jobs.user_id` says
#: who asked for the archive. A locale the account screen offers and this registry
#: does not carry would silently put the notice back into Spanish — i.e. it would
#: look exactly like the bug the black box's other bell exists to fix. See
#: `shapes.FlightExportMessages`.
FLIGHT_EXPORT: dict[Locale, FlightExportMessages] = {
    "es": _es.FLIGHT_EXPORT,
    "en": _en.FLIGHT_EXPORT,
}


#: What the papers of ONE flight say about themselves, by language. Issue **#244**.
#:
#: **Complete over `LOCALES`**, like `QUOTA` and `NOTAM`: it is served inside a
#: 200 to whoever is looking at a flight right now, so a language the account
#: screen offers and this registry does not carry would be an English studio
#: reading in Spanish what its own papers said the day it flew.
#:
#: It has a second reader no other registry has: the flight sheet, which prints
#: these same sentences at its own locale rather than paraphrasing them. See
#: `shapes.FlightPapersMessages`.
FLIGHT_PAPERS: dict[Locale, FlightPapersMessages] = {
    "es": _es.FLIGHT_PAPERS,
    "en": _en.FLIGHT_PAPERS,
}


#: What a section of a flight's context does NOT tell you, by language. Issue
#: **#244**.
#:
#: **Complete over `LOCALES`**, like `QUOTA`, `NOTAM` and `FLIGHT_PAPERS`, and here
#: the reason bites hardest: what these sentences carry is the BOUNDARY of what the
#: platform can establish about a flight that already happened. A locale the account
#: screen offers and this registry does not carry would answer that boundary in
#: Spanish to somebody reading in English — i.e. it would silently turn the one
#: thing this feature exists to say into something the reader cannot read.
#:
#: The row stores a KEY (`flight_context.ContextReason`) and this is where it
#: becomes words. See `shapes.FlightContextMessages`.
FLIGHT_CONTEXT: dict[Locale, FlightContextMessages] = {
    "es": _es.FLIGHT_CONTEXT,
    "en": _en.FLIGHT_CONTEXT,
}


#: Why a weather concern is worth a second look, by language. Issue **#236**, the
#: last bite.
#:
#: **Complete over `LOCALES`**, like `NOTAM` and `FLIGHT_CONTEXT`, and here for the
#: reason the safety function makes plain: this is the product's answer to «is
#: today a day to go out», it is served inside a 200 to any member of any studio,
#: and a locale the account screen offers and this registry does not carry would
#: answer it in a language the reader did not choose. A concern that cannot be
#: read is a red mark with no reason, which is the failure `flight_conditions.py`
#: exists to prevent.
#:
#: Nothing here is stored: the panel is computed per request, so the key and the
#: composed sentence travel together — the shape of `FLIGHT_STATS` and not that of
#: `FLIGHT_CONTEXT`. See `shapes.FlightConditionMessages`.
FLIGHT_CONDITIONS: dict[Locale, FlightConditionMessages] = {
    "es": _es.FLIGHT_CONDITIONS,
    "en": _en.FLIGHT_CONDITIONS,
}


#: Where each figure of the fleet panel comes from, by language. Issue **#245**.
#:
#: **Complete over `LOCALES`**, like `FLIGHT_PAPERS` and `FLIGHT_CONTEXT`, and for
#: the same reason: it is served inside a 200 to whoever is looking at their own
#: logbook, and a locale the account screen offers and this registry does not carry
#: would answer «this figure is partial and here is why» in a language the reader
#: did not choose. A figure whose caveat cannot be read is a figure read as
#: complete.
#:
#: Unlike `FLIGHT_CONTEXT` nothing here is stored: the panel is computed per
#: request, so the key and the composed sentence travel together. See
#: `shapes.FlightStatsMessages`.
FLIGHT_STATS: dict[Locale, FlightStatsMessages] = {
    "es": _es.FLIGHT_STATS,
    "en": _en.FLIGHT_STATS,
}

#: What a battery warning says (#245, migration 0108). Written by
#: `battery_health_sweep` into `notifications`, so unlike `FLIGHT_STATS` the
#: sentence IS stored — at the default locale, because a notification row is what
#: the studio's panel paints and the panel is Spanish. See
#: `shapes.BatteryHealthMessages` for why this is not in the refusal catalogue.
BATTERY_HEALTH: dict[Locale, BatteryHealthMessages] = {
    "es": _es.BATTERY_HEALTH,
    "en": _en.BATTERY_HEALTH,
}


#: What a FLEET warning says (#249, phase 7). Written by `fleet_alerts` into
#: `notifications`, so the sentence IS stored — at the default locale, exactly like
#: `BATTERY_HEALTH` and for the same reason: the row is what the studio's panel
#: paints. See `shapes.FleetAlertMessages`.
FLEET_ALERTS: dict[Locale, FleetAlertMessages] = {
    "es": _es.FLEET_ALERTS,
    "en": _en.FLEET_ALERTS,
}


#: What is said about a pilot's logged flying (#249, phase 7). Written by
#: `training_currency` into BOTH bells — the studio's (`notifications`) and the
#: person's (`user_notifications`, migration 0099) — so unlike `BATTERY_HEALTH` the
#: two readers are two different people, and one of the two rows is written in the
#: PILOT's own language rather than the default. See `shapes.TrainingMessages`.
TRAINING: dict[Locale, TrainingMessages] = {
    "es": _es.TRAINING,
    "en": _en.TRAINING,
}


#: What «a place you already fly from» says (#249, phase 7, the community box).
#: Written by `spot_suggestions` into the PERSON's bell (`user_notifications`,
#: migration 0099) and therefore in that person's own language, like the pilot's
#: half of `TRAINING` and unlike `FLEET_ALERTS` — the studio's panel never sees
#: one of these, because a spot belongs to whoever walked to it and not to the
#: organisation they bill under (migration 0029). See
#: `shapes.SpotSuggestionMessages` for why not one of these sentences describes
#: the place.
#: Why an advert reached somebody, or why it did not (issue #231, F3).
#:
#: The shape of `SPOT_SUGGESTIONS` and for the same reason: one field, a dict, so
#: the interpreter cannot see a language missing half its keys and
#: `test_message_catalogue.py` walks it instead.
JOB_MATCH: dict[Locale, JobMatchMessages] = {
    "es": _es.JOB_MATCH,
    "en": _en.JOB_MATCH,
}


SPOT_SUGGESTIONS: dict[Locale, SpotSuggestionMessages] = {
    "es": _es.SPOT_SUGGESTIONS,
    "en": _en.SPOT_SUGGESTIONS,
}


#: What a track RECORDED on the phone is called when nobody names it (wave 69).
#:
#: `SPOT_SUGGESTIONS`'s shape — one field, a dict — and therefore crossed by
#: `test_message_catalogue.py`'s registry walk rather than by the interpreter. Its
#: reader is the person who pressed «grabar», so the language is theirs; see
#: `shapes.RecordedTrackMessages` for why the default name is here and not a
#: literal inside the route.
RECORDED_TRACK: dict[Locale, RecordedTrackMessages] = {
    "es": _es.RECORDED_TRACK,
    "en": _en.RECORDED_TRACK,
}


#: What the assistant is told about the flight it is looking at (#249, phase 7).
#:
#: **Complete over `LOCALES`, like `QUOTA`**: these notes are composed inside a
#: live turn for whoever is asking, and nothing here is stored. A locale this
#: registry did not carry would hand the model a Spanish note in the middle of an
#: answer somebody asked for in another language. See `shapes.AgentFlightMessages`.
AGENT_FLIGHT: dict[Locale, AgentFlightMessages] = {
    "es": _es.AGENT_FLIGHT,
    "en": _en.AGENT_FLIGHT,
}


#: The occurrence handler's bell notice, by language. Issue **#239**.
#:
#: **Complete over `LOCALES`, and for the same reason `FLIGHT_IMPORT` is**: it is
#: written in the language of a PERSON — the designated handler of article 6(1),
#: whom `app_occurrence_handler()` names — and not at the studio's default. A
#: locale the account screen offers and this registry did not carry would put the
#: one notice about the most protected row in the schema back into Spanish, which
#: is exactly the failure #226 exists to stop.
OCCURRENCE: dict[Locale, OccurrenceMessages] = {"es": _es.OCCURRENCE, "en": _en.OCCURRENCE}


def occurrence_messages(locale: Locale) -> OccurrenceMessages:
    """The handler notice's words for one language, Spanish rather than nothing.

    Same guard and same direction as `flight_import_messages`, and what it covers
    here is the WRITE of a report: the notice is composed inside the request that
    creates the row, so a `KeyError` for a locale retired from this registry would
    turn somebody filing an occurrence report into a 500 — losing the text they
    had just typed on the one screen of this product where retyping it is the
    thing that stops it being used at all.
    """
    found = OCCURRENCE.get(locale)
    if found is None:
        log.error(
            "occurrence_catalogue_missing_locale", locale=locale, falling_back_to=DEFAULT_LOCALE
        )
        return OCCURRENCE[DEFAULT_LOCALE]
    return found


def flight_import_messages(locale: Locale) -> FlightImportMessages:
    """The import notice's words for one language, Spanish rather than nothing.

    Same guard and same direction as `quota_messages`, and what it covers here is
    a WORKER rather than a screen: a locale retired from this registry and left in
    `LOCALES` would be a `KeyError` inside the job that closes an import, i.e. a
    reading that finished correctly reported as a failed pass because the bell had
    no words. The notice is the second thing this job does and the row is the
    first, so falling back is the only direction that keeps them in that order.
    """
    found = FLIGHT_IMPORT.get(locale)
    if found is None:
        log.error(
            "flight_import_catalogue_missing_locale",
            locale=locale,
            falling_back_to=DEFAULT_LOCALE,
        )
        return FLIGHT_IMPORT[DEFAULT_LOCALE]
    return found


def flight_export_messages(locale: Locale) -> FlightExportMessages:
    """The export notice's words for one language, Spanish rather than nothing.

    `flight_import_messages`'s twin and the same guard for the same reason: what
    reads it is a WORKER, so a locale retired from this registry and left in
    `LOCALES` would be a `KeyError` inside the job that closes an export — an
    archive that was composed correctly reported as a failed pass because the bell
    had no words. The archive is already in the bucket by the time this is asked
    for, so falling back is the only direction that does not throw work away.
    """
    found = FLIGHT_EXPORT.get(locale)
    if found is None:
        log.error(
            "flight_export_catalogue_missing_locale",
            locale=locale,
            falling_back_to=DEFAULT_LOCALE,
        )
        return FLIGHT_EXPORT[DEFAULT_LOCALE]
    return found


def job_board_messages(locale: Locale) -> JobBoardMessages:
    """The board's projection vocabulary for one language, Spanish rather than nothing.

    Same guard and same direction as `quota_messages`: it should never fall back,
    and what it covers is silent — a locale retired from this registry and left
    in `LOCALES` would be a `KeyError` raised while SERVING an application, i.e.
    the screen where a studio decides whom to hire failing to load because one of
    its lines has no words.
    """
    found = JOB_BOARD.get(locale)
    if found is None:
        log.error(
            "job_board_catalogue_missing_locale",
            locale=locale,
            falling_back_to=DEFAULT_LOCALE,
        )
        return JOB_BOARD[DEFAULT_LOCALE]
    return found


def viability_messages(locale: Locale) -> ViabilityMessages:
    """The viability sentences for one language, Spanish rather than nothing.

    Same guard and same direction as `notam_messages`: it should never fall back,
    and a `KeyError` here would be raised while SERVING a shoot's page.
    """
    found = VIABILITY.get(locale)
    if found is None:
        log.error(
            "viability_catalogue_missing_locale",
            locale=locale,
            falling_back_to=DEFAULT_LOCALE,
        )
        return VIABILITY[DEFAULT_LOCALE]
    return found


def live_messages(locale: Locale) -> LiveAlertMessages:
    """The live view's sentences for one language, Spanish rather than nothing.

    Same guard and same direction as `viability_messages`: it should never fall back,
    and a `KeyError` here would be raised while SERVING the live view.
    """
    found = LIVE.get(locale)
    if found is None:
        log.error("live_catalogue_missing_locale", locale=locale, falling_back_to=DEFAULT_LOCALE)
        return LIVE[DEFAULT_LOCALE]
    return found


def preflight_video_messages(locale: Locale) -> PreflightVideoMessages:
    """The pre-flight video's words for one language, Spanish rather than nothing."""
    found = PREFLIGHT_VIDEO.get(locale)
    if found is None:
        log.error(
            "preflight_video_catalogue_missing_locale",
            locale=locale,
            falling_back_to=DEFAULT_LOCALE,
        )
        return PREFLIGHT_VIDEO[DEFAULT_LOCALE]
    return found


def notam_messages(locale: Locale) -> NotamMessages:
    """The seven sentences for one language, Spanish rather than nothing.

    Same guard and same direction as `quota_messages`: it should never fall
    back, and what it covers is silent — a locale retired from this registry and
    left in `LOCALES` would be a `KeyError` raised while SERVING an airspace
    lookup, i.e. the screen that carries the NOTAM list failing to load because
    one of its footnotes has no words.
    """
    found = NOTAM.get(locale)
    if found is None:
        log.error(
            "notam_catalogue_missing_locale",
            locale=locale,
            falling_back_to=DEFAULT_LOCALE,
        )
        return NOTAM[DEFAULT_LOCALE]
    return found


def equipment_warning_messages(locale: Locale) -> EquipmentWarningMessages:
    """The warning vocabulary for one language, Spanish rather than nothing.

    Same guard and same direction as `quota_messages`: it should never fall back,
    and what it covers is silent — a locale retired from this registry and left
    in `LOCALES` would be a `KeyError` raised while SERVING a shoot, i.e. a
    screen that stops loading because one of its warnings has no words.
    """
    found = EQUIPMENT_WARNINGS.get(locale)
    if found is None:
        log.error(
            "equipment_warning_catalogue_missing_locale",
            locale=locale,
            falling_back_to=DEFAULT_LOCALE,
        )
        return EQUIPMENT_WARNINGS[DEFAULT_LOCALE]
    return found


def field_label(field: str, locale: Locale) -> str:
    """The words a refusal names a form field with — «El peso», «The weight».

    **This is what F5 said had to exist before the 422 templates could move.**
    While the label was a Spanish noun passed in at the call site
    (`campo="El peso"`), a translated template could only ever produce a sentence
    half in each language, which the dossier called worse than no catalogue at
    all. The label is a KEY now and the words are looked up here.

    An unknown key answers with the key, which is ugly and is the point: it is
    visible in the sentence and it is not a `KeyError` inside a form validation.
    `test_refusal_catalogue.py` walks the two modules that pass these keys and
    crosses them against every locale, so the gap is red in CI first.
    """
    words = REFUSALS.get(locale, REFUSALS[DEFAULT_LOCALE]).fields.get(field)
    if words is None:
        log.error("refusal_catalogue_missing_field", field=field, locale=locale)
        return field
    return words


def refusal(code: str, locale: Locale, /, **params: object) -> str:
    """The sentence for one `errors.Coded` code, in one language.

    The registry F5 costed and refused to start —«a `(code, template)` registry
    is the 422 translation itself, and it cannot begin because more than half of
    these messages interpolate a FIELD LABEL that is itself Spanish»— now that
    H4 has delivered the keys and `field_label` the labels.

    **The code is passed twice at each raise site and that is deliberate**: once
    here, for the words, and once as `code=`, for the key. `test_error_codes.py`
    requires the second to be a literal — a key assembled at runtime is not a key
    — and `test_refusal_catalogue.py` crosses the two, so the duplication is a
    pair that something checks rather than a copy that can drift.

    **It falls back and never raises**, in three steps, because the alternative
    is a `KeyError` inside the handling of a 422 — a form validation turned into
    a 500 in front of somebody who mistyped a weight:

      1. a locale this registry does not carry → the default locale, at ERROR;
      2. a code no locale carries → the code itself, at ERROR. Ugly on screen,
         and honest: it names the refusal it could not word;
      3. a template whose placeholders do not match what the call site passed →
         the unformatted template, at ERROR. A sentence with a `{limit}` visible
         in it is a bug report; a 500 is not.
    """
    catalogue = REFUSALS.get(locale)
    if catalogue is None:
        log.error("refusal_catalogue_missing_locale", locale=locale, code=code)
        catalogue = REFUSALS[DEFAULT_LOCALE]
    template = catalogue.refusals.get(code)
    if template is None:
        log.error("refusal_catalogue_missing_code", code=code, locale=locale)
        return code
    try:
        return template.format(**params)
    except KeyError, IndexError:
        log.error("refusal_catalogue_bad_placeholders", code=code, locale=locale)
        return template


def papers_sentence(key: str, locale: Locale, /, **params: object) -> str:
    """One `flight_papers.*` sentence, in one language.

    Same shape and same three fallbacks as `refusal()`, and for the same reason
    written the other way round: this one is not answering a 422, it is composing
    a 200 about somebody's own flight, and a `KeyError` here would turn «what did
    my papers say that day» into a 500. So an unknown locale falls back to the
    default at ERROR, an unknown key answers with the key —ugly on screen, and it
    names the sentence it could not word— and a template whose holes do not match
    what the caller passed comes back unformatted rather than raising.

    The `sheet` half is reached with `sheet_sentence`: two names rather than a
    `which=` flag, because the caller always knows which of the two surfaces it
    is composing and a flag would be one more thing to get wrong at a call site.
    """
    return _one_sentence(FLIGHT_PAPERS.get(locale), lambda c: c.papers, key, locale, params)


def sheet_sentence(key: str, locale: Locale, /, **params: object) -> str:
    """One `flight_sheet.*` sentence. `papers_sentence`'s twin — see it."""
    return _one_sentence(FLIGHT_PAPERS.get(locale), lambda c: c.sheet, key, locale, params)


def context_reason(key: str, locale: Locale) -> str:
    """One `flight_context.*` reason, in one language. Issue **#244**.

    The key is the value of a `flight_context.ContextReason`, which is also what
    `flight_context.payload` stores — so the row keeps the key and this is the only
    place it turns into words. Two readers: the context route, in the language of
    whoever asked, and the flight sheet, at its own.

    Two fallbacks, the same two `papers_sentence` has and for the same reason: an
    unknown key answers WITH the key — ugly on screen, and it names the sentence it
    could not word — and an unknown locale falls back to the default at ERROR. A
    `KeyError` here would turn «what could you not establish about my flight» into a
    500, which is the one answer worse than «we could not establish it».

    **It does NOT go through `_one_sentence`, and that was measured rather than
    assumed.** Reusing it looked right — the fallbacks are the same shape — and it
    is wrong twice: that helper's «unknown locale» branch falls back to
    `FLIGHT_PAPERS[DEFAULT_LOCALE]`, so this registry would have been handed the
    wrong catalogue and raised an `AttributeError` inside a 200; and its log events
    are named `flight_papers_catalogue_*`, which would file this block's failures
    under another block's name. `test_flight_context.py` is what found the first of
    those, by asking for a locale nobody serves.

    **No `**params`, and that is the shape of the block rather than an oversight:**
    none of these sentences interpolates anything. The figures of this panel are
    drawn by the browser through `@numbers`, and a number formatted here would be
    the Spanish decimal rule (#178) broken in the quietest way there is.
    """
    catalogue = FLIGHT_CONTEXT.get(locale)
    if catalogue is None:
        log.error("flight_context_catalogue_missing_locale", locale=locale, key=key)
        catalogue = FLIGHT_CONTEXT[DEFAULT_LOCALE]
    sentence = catalogue.reasons.get(key)
    if sentence is None:
        log.error("flight_context_catalogue_missing_key", key=key, locale=locale)
        return key
    return sentence


def flight_stats_note(key: str, locale: Locale) -> str:
    """One `flight_stats.*` note, in one language. Issue **#245**.

    `context_reason`'s twin, and written out in full for the same two reasons that
    one is: `_one_sentence` would hand this registry `FLIGHT_PAPERS[DEFAULT_LOCALE]`
    on an unknown locale — an `AttributeError` inside a 200 — and would file this
    block's failures under another block's log name.

    Two fallbacks and it never raises. An unknown key answers WITH the key, which is
    ugly on screen and names the note it could not word; an unknown locale falls
    back to the default at ERROR. A `KeyError` here would turn «how complete is this
    figure» into a 500, and a panel that cannot say a figure is partial is a panel
    that shows it as whole.

    **No `**params`**, and it is the shape of the block: none of these sentences
    interpolates anything, because the figures are drawn by the browser through
    `@numbers` (#178).
    """
    catalogue = FLIGHT_STATS.get(locale)
    if catalogue is None:
        log.error("flight_stats_catalogue_missing_locale", locale=locale, key=key)
        catalogue = FLIGHT_STATS[DEFAULT_LOCALE]
    sentence = catalogue.notes.get(key)
    if sentence is None:
        log.error("flight_stats_catalogue_missing_key", key=key, locale=locale)
        return key
    return sentence


def condition_note(key: str, locale: Locale, /, **params: object) -> str:
    """One `flight_conditions.*` sentence, in one language. Issue **#236**.

    `flight_stats_note`'s twin with the one difference `battery_notice` has —
    these interpolate — and written out in full for the same two measured reasons
    the rest of this family is: `_one_sentence` would hand this registry
    `FLIGHT_PAPERS[DEFAULT_LOCALE]` on an unknown locale, which is an
    `AttributeError` inside a 200, and it would file this block's failures under
    another block's log name.

    **It cannot raise, and the caller is the reason**: the weather lookup is the
    product's safety function, and an exception composing the explanation of a
    concern would take the whole answer down — so the pilot would get no verdict
    at all rather than a verdict with an ugly sentence in it. An unknown key
    answers WITH the key and an unknown locale falls back to the default, both at
    ERROR; a template missing its figures answers unformatted.
    """
    catalogue = FLIGHT_CONDITIONS.get(locale)
    if catalogue is None:
        log.error("flight_conditions_catalogue_missing_locale", locale=locale, key=key)
        catalogue = FLIGHT_CONDITIONS[DEFAULT_LOCALE]
    template = catalogue.notes.get(key)
    if template is None:
        log.error("flight_conditions_catalogue_missing_key", key=key, locale=locale)
        return key
    try:
        return template.format(**params)
    except KeyError, IndexError, ValueError:
        log.error("flight_conditions_catalogue_missing_params", key=key, locale=locale)
        return template


def battery_notice(key: str, locale: Locale, /, **params: object) -> str:
    """One `battery.*` sentence, in one language. Issue **#245**.

    `flight_stats_note`'s twin with ONE difference, and it is the reason this is
    written out rather than shared: these sentences interpolate. A warning that
    says the cells drifted apart without saying by how much, from when, and
    against which threshold is a warning nobody can act on — and the thresholds
    are the measured half of this feature.

    **It cannot raise, and the caller is why**: a nightly job with nobody to catch
    anything. An unknown key answers WITH the key, an unknown locale falls back to
    the default at ERROR, and a missing placeholder comes out as the template with
    `{deviation}` visible in it — ugly and honest, which is `refusal()`'s own rule.
    A `KeyError` here would turn «tu batería se está desequilibrando» into a job
    that logged a traceback and warned nobody.
    """
    catalogue = BATTERY_HEALTH.get(locale)
    if catalogue is None:
        log.error("battery_catalogue_missing_locale", locale=locale, key=key)
        catalogue = BATTERY_HEALTH[DEFAULT_LOCALE]
    template = catalogue.notices.get(key)
    if template is None:
        log.error("battery_catalogue_missing_key", key=key, locale=locale)
        return key
    try:
        return template.format(**params)
    except KeyError, IndexError, ValueError:
        log.error("battery_catalogue_missing_params", key=key, locale=locale)
        return template


def fleet_alert_notice(key: str, locale: Locale, /, **params: object) -> str:
    """One `fleet_alert.*` sentence, in one language. Issue **#249**.

    `battery_notice`'s twin and written out rather than shared, for the two reasons
    `flight_stats_note` gives: a shared helper would hand this registry
    `FLEET_ALERTS[DEFAULT_LOCALE]` on an unknown locale through somebody else's
    fallback, and it would file this block's failures under another block's log
    name — which is what a person greps for at three in the morning.

    **It cannot raise, and the caller is why**: a nightly job with nobody to catch
    anything. An unknown key answers WITH the key, an unknown locale falls back to
    the default at ERROR, and a missing placeholder comes out as the template with
    `{cycles}` visible in it — ugly and honest, which is `refusal()`'s own rule.
    """
    catalogue = FLEET_ALERTS.get(locale)
    if catalogue is None:
        log.error("fleet_alert_catalogue_missing_locale", locale=locale, key=key)
        catalogue = FLEET_ALERTS[DEFAULT_LOCALE]
    template = catalogue.notices.get(key)
    if template is None:
        log.error("fleet_alert_catalogue_missing_key", key=key, locale=locale)
        return key
    try:
        return template.format(**params)
    except KeyError, IndexError, ValueError:
        log.error("fleet_alert_catalogue_missing_params", key=key, locale=locale)
        return template


def training_notice(key: str, locale: Locale, /, **params: object) -> str:
    """One `training.*` sentence, in one language. Issue **#249**.

    Same three fallbacks and the same «cannot raise» contract as
    `fleet_alert_notice`; written out for the same two reasons. What is different
    is who reads it: this block is composed TWICE per finding, once for the studio's
    bell at the default locale and once for the pilot's own bell in the pilot's own
    language, so a shared fallback here would silently give one of the two readers
    the other one's language.
    """
    catalogue = TRAINING.get(locale)
    if catalogue is None:
        log.error("training_catalogue_missing_locale", locale=locale, key=key)
        catalogue = TRAINING[DEFAULT_LOCALE]
    template = catalogue.notices.get(key)
    if template is None:
        log.error("training_catalogue_missing_key", key=key, locale=locale)
        return key
    try:
        return template.format(**params)
    except KeyError, IndexError, ValueError:
        log.error("training_catalogue_missing_params", key=key, locale=locale)
        return template


def spot_suggestion_notice(key: str, locale: Locale, /, **params: object) -> str:
    """One `spot_suggestion.*` sentence, in one language. Issue **#249**.

    `training_notice`'s twin, written out for the two reasons `fleet_alert_notice`
    gives, and with the same «cannot raise» contract: the caller is a weekly job
    with nobody to catch anything, so an unknown key answers WITH the key, an
    unknown locale falls back to the default at ERROR, and a missing placeholder
    comes out as the template with `{flights}` visible in it.

    The language is the RECIPIENT's and never the default: what this composes goes
    into `user_notifications`, which is one person's inbox — a studio's panel never
    paints one of these.
    """
    catalogue = SPOT_SUGGESTIONS.get(locale)
    if catalogue is None:
        log.error("spot_suggestion_catalogue_missing_locale", locale=locale, key=key)
        catalogue = SPOT_SUGGESTIONS[DEFAULT_LOCALE]
    template = catalogue.notices.get(key)
    if template is None:
        log.error("spot_suggestion_catalogue_missing_key", key=key, locale=locale)
        return key
    try:
        return template.format(**params)
    except KeyError, IndexError, ValueError:
        log.error("spot_suggestion_catalogue_missing_params", key=key, locale=locale)
        return template


def recorded_track_label(key: str, locale: Locale, /, **params: object) -> str:
    """One `recorded_track.*` LABEL, in one language. Wave **69**.

    `spot_suggestion_notice`'s twin and with the same «cannot raise» contract —
    an unknown key answers WITH the key, an unknown locale falls back to the
    default at ERROR, and a missing placeholder comes out as the template with
    `{date}` visible in it. Here the reason is sharper than a nightly job's: what
    this composes is the NAME of a row about to be inserted, so an exception
    would turn a track somebody just recorded into a 500 after the walk.

    **Not `refusal()`, although the shape is identical.** That registry is crossed
    against the `raise` sites of the source tree by `test_error_codes.py`, and a
    key with no refusal behind it would be a lie to that sweep.
    """
    catalogue = RECORDED_TRACK.get(locale)
    if catalogue is None:
        log.error("recorded_track_catalogue_missing_locale", locale=locale, key=key)
        catalogue = RECORDED_TRACK[DEFAULT_LOCALE]
    template = catalogue.labels.get(key)
    if template is None:
        log.error("recorded_track_catalogue_missing_key", key=key, locale=locale)
        return key
    try:
        return template.format(**params)
    except KeyError, IndexError, ValueError:
        log.error("recorded_track_catalogue_missing_params", key=key, locale=locale)
        return template


def job_match_reason(key: str, locale: Locale, /, **params: object) -> str:
    """One `job_match.*` sentence, in one language. Issue **#231**, F3.

    `spot_suggestion_notice`'s twin and with the same «cannot raise» contract:
    an unknown key answers WITH the key, an unknown locale falls back to the
    default at ERROR, and a missing placeholder comes out as the template with
    `{region}` visible in it. One of its callers is the nightly sweep, which has
    nobody to catch anything; the other is a screen, where a raised exception
    would be a 500 over a line of explanatory text.

    The language is the READER's: this is composed for whoever is looking at the
    advert, not for whoever published it.
    """
    catalogue = JOB_MATCH.get(locale)
    if catalogue is None:
        log.error("job_match_catalogue_missing_locale", locale=locale, key=key)
        catalogue = JOB_MATCH[DEFAULT_LOCALE]
    template = catalogue.notices.get(key)
    if template is None:
        log.error("job_match_catalogue_missing_key", key=key, locale=locale)
        return key
    try:
        return template.format(**params)
    except KeyError, IndexError, ValueError:
        log.error("job_match_catalogue_missing_params", key=key, locale=locale)
        return template


def agent_flight_note(key: str, locale: Locale, /, **params: object) -> str:
    """One `agent.flight.*` note, in one language. Issue **#249**.

    The third twin, and the one whose caller is not a job but a live turn: it is
    composed inside `flight_lookup` and travels in the tool result the model reads
    as data. It cannot raise either, and here the reason is sharper than «nobody is
    catching»: an exception composing a NOTE would take down the whole lookup, so
    the assistant would answer about a flight without the sentence that says what
    the record does not carry — which is exactly the gap the notes exist to close.
    """
    catalogue = AGENT_FLIGHT.get(locale)
    if catalogue is None:
        log.error("agent_flight_catalogue_missing_locale", locale=locale, key=key)
        catalogue = AGENT_FLIGHT[DEFAULT_LOCALE]
    template = catalogue.notes.get(key)
    if template is None:
        log.error("agent_flight_catalogue_missing_key", key=key, locale=locale)
        return key
    try:
        return template.format(**params)
    except KeyError, IndexError, ValueError:
        log.error("agent_flight_catalogue_missing_params", key=key, locale=locale)
        return template


def _one_sentence(
    catalogue: FlightPapersMessages | None,
    half,
    key: str,
    locale: Locale,
    params: dict[str, object],
) -> str:
    """The three fallbacks, once. Both halves of the block go through here so a
    fix to one of them cannot leave the other raising."""
    if catalogue is None:
        log.error("flight_papers_catalogue_missing_locale", locale=locale, key=key)
        catalogue = FLIGHT_PAPERS[DEFAULT_LOCALE]
    template = half(catalogue).get(key)
    if template is None:
        log.error("flight_papers_catalogue_missing_key", key=key, locale=locale)
        return key
    try:
        return template.format(**params)
    except KeyError, IndexError:
        log.error("flight_papers_catalogue_bad_placeholders", key=key, locale=locale)
        return template


def thousands(value: int, locale: Locale) -> str:
    """`200000` → `200.000` in Spanish, `200,000` in English.

    **One declaration, two readers.** The separator is a field of
    `QuotaMessages` — that block earned it first, and `5.000` read by an English
    speaker is five, which is not a matter of taste — and this is what lets a
    sentence outside the 402s use it without a second copy of the same fact.
    `tenancy._thousands` is the other reader and takes the character rather than
    the locale, because there the copy is already in hand.

    By hand and not through `locale` or `Intl`: the API image installs neither
    ICU nor any locale (dossier §2.7), and #226 amended that rule **only for the
    two web images**. A six-digit figure does not deserve a system dependency.

    The euro amount is the opposite decision and stays there: `MoneyMessages`
    does NOT move its separators, because somebody compares that figure against
    a Stripe invoice.
    """
    return f"{value:,}".replace(",", QUOTA.get(locale, QUOTA[DEFAULT_LOCALE]).thousands_separator)


def not_found_sentence(resource: str, key: object, locale: Locale) -> str:
    """«No encontramos el spot: <uuid>» — the 404, composed at the EDGE.

    `NotFoundError` carries `resource` and `key` and composes an English log
    sentence in its constructor; that sentence does not move, so no log line and
    no test of a message changes. This is what the API's problem+json says
    instead, and it is composed here because **this is the only layer that knows
    who is reading**: the resource is decided forty-three lines deep in a route,
    and for most of them by `_helpers.get_tenant_owned_or_404` handing over a
    model's `__name__`.

    An unknown resource falls back to the raw resource — i.e. to exactly what the
    product answers today — with a line at ERROR. A 404 is the one answer a
    product must always be able to give, so nothing in here may raise.
    """
    catalogue = NOT_FOUND.get(locale)
    if catalogue is None:
        log.error("not_found_catalogue_missing_locale", locale=locale, resource=resource)
        catalogue = NOT_FOUND[DEFAULT_LOCALE]
    noun = catalogue.nouns.get(resource)
    if noun is None:
        log.error("not_found_catalogue_missing_noun", resource=resource, locale=locale)
        noun = resource
    return catalogue.template.format(resource=noun, key=key)


__all__ = [
    "AGENT_FLIGHT",
    "BATTERY_HEALTH",
    "CATALOGUE",
    "CONSENT",
    "EQUIPMENT_WARNINGS",
    "FIXED_LINES",
    "FLEET_ALERTS",
    "FLIGHT_CONDITIONS",
    "FLIGHT_CONTEXT",
    "FLIGHT_EXPORT",
    "FLIGHT_IMPORT",
    "FLIGHT_PAPERS",
    "JOB_BOARD",
    "JOB_MATCH",
    "NOTAM",
    "NOT_FOUND",
    "OCCURRENCE",
    "QUOTA",
    "RECORDED_TRACK",
    "REFUSALS",
    "SPOT_SUGGESTIONS",
    "TRAINING",
    "VIABILITY",
    "AgentFlightMessages",
    "BatteryHealthMessages",
    "BetaInviteMessages",
    "ConsentMessages",
    "ContactReplyMessages",
    "ContactSummaryMessages",
    "EquipmentWarningMessages",
    "ExpiryMessages",
    "FleetAlertMessages",
    "FlightConditionMessages",
    "FlightContextMessages",
    "FlightExportMessages",
    "FlightImportMessages",
    "FlightPapersMessages",
    "JobAlertMessages",
    "JobBoardMessages",
    "JobMatchMessages",
    "LiveAlertMessages",
    "MailMessages",
    "MoneyMessages",
    "NotFoundMessages",
    "NotamMessages",
    "NoticeKindMessages",
    "NoticeKinds",
    "NoticeMailMessages",
    "OccurrenceMessages",
    "PaymentFailedMessages",
    "QuotaMessages",
    "RecordedTrackMessages",
    "RefusalMessages",
    "ShellMessages",
    "SpotSuggestionMessages",
    "SupportReplyMessages",
    "TeamInviteMessages",
    "TrainingMessages",
    "TrialEndMessages",
    "ViabilityMessages",
    "WaitlistConfirmMessages",
    "agent_flight_note",
    "battery_notice",
    "condition_note",
    "consent_messages",
    "context_reason",
    "equipment_warning_messages",
    "field_label",
    "fleet_alert_notice",
    "flight_export_messages",
    "flight_import_messages",
    "job_board_messages",
    "job_match_reason",
    "live_messages",
    "mail_messages",
    "not_found_sentence",
    "notam_messages",
    "occurrence_messages",
    "papers_sentence",
    "quota_messages",
    "recorded_track_label",
    "refusal",
    "served_consent",
    "sheet_sentence",
    "spot_suggestion_notice",
    "thousands",
    "training_notice",
    "viability_messages",
]


def fixed_lines_for(locale: Locale) -> dict[str, str]:
    """`{the line as every producer emits it (Spanish): the same line in this language}`.

    Empty for the default language — there is nothing to replace — and for a locale this
    catalogue does not carry (at ERROR: a reader we cannot write for gets the Spanish
    that was always served, which is the recoverable direction). Built from the two
    catalogues by KEY, so adding a line is writing it twice and nothing else.
    """
    if locale == DEFAULT_LOCALE:
        return {}
    wanted = FIXED_LINES.get(locale)
    if wanted is None:
        log.error("fixed_lines_missing_locale", locale=locale)
        return {}
    spanish = FIXED_LINES[DEFAULT_LOCALE].lines
    return {spanish[key]: wanted.lines[key] for key in spanish if key in wanted.lines}
