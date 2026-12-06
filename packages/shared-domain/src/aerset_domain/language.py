# SPDX-License-Identifier: AGPL-3.0-or-later
"""What language a person is written to in, on the SERVER side.

Issue **#226**, the account-language phase (appendix A6 of
`docs/decisiones/i18n-dossier.md`). Migration **0096** adds
`user."preferredLanguage"`; this is the half that reads it.

## What is here, and what is deliberately NOT

Here: the vocabulary of locales, the resolver that turns a stored value into one
of them, and the one question a mail builder has to ask — *which language is
this mail actually written in?*

Not here, and never here: **the copy**. It lives one module away, in
`aerset_domain.messages`, which is the second half of A6's order — first the
column, then the catalogue, because a server message needs to know who it is
written for before it can be written at all. The split is not tidiness: this
module is imported by `recipients.py` and by every mail builder, and a catalogue
in it would put the whole copy of every language in the import path of code that
only wants to know which language somebody reads.

## The vocabulary lives in THREE files that cannot import each other

`apps/web/src/lib/i18n/index.ts::LOCALES` (the browser and the marketing
routes), `LOCALES` below (the server), and `_VOCABULARY` in migration 0096 (the
`CHECK`). Nothing can import across those boundaries — a `.ts` file cannot
import Python and a migration imports neither — so the copies are the price and
`packages/shared-domain/tests/test_account_language_web.py` crossing all three
is what keeps them honest. It is exactly the shape of `preguntas.ts` against the
domain against the `CHECK` of 0084, and of `planes.ts` against
`entitlements.py`.

## It fails CLOSED, and the constraint does not make that redundant

`resolve` answers Spanish for anything it does not recognise and says so at
ERROR. That is not belt-and-braces over the `CHECK` of 0096: a constraint cannot
un-write a row. The day a locale is RETIRED from `LOCALES`, every account that
had chosen it keeps its stored value, and this function is the only thing
standing between that row and a screen with no copy behind it.

The direction matters and it is the same one the whole product uses: a mail in
the wrong language is recoverable — the person writes back — and half a mail in
each language is not.

## This module holds no copy, and nothing normative may reach it

It is not a message catalogue, and it must not become one: the frontier of
issue #226 (`packages/shared-domain/tests/test_i18n_frontier.py`) forbids the
permit catalogue, the corpus, `regime.py`, `on_record.py` and the engine from
importing anything with a name of this shape, and `language` is in that list.
The reason is the one the dossier writes in capitals: German regulation is
ANOTHER regulation, not a translation of this one, and a verdict that changed
with the reader's language would be a verdict about a country nobody chose.
"""

from __future__ import annotations

from typing import Literal, get_args

import structlog

log = structlog.get_logger()

#: The languages the product can address somebody in.
#:
#: A `Literal` and not a `str`, so a locale that is not one of these is a type
#: error at the call site rather than a value that travels to the database and
#: comes back as a `CHECK` violation. Mirrors `LOCALES` in
#: `apps/web/src/lib/i18n/index.ts`.
Locale = Literal["es", "en"]

LOCALES: tuple[Locale, ...] = get_args(Locale)

#: The language the product is WRITTEN in. Its marketing pages carry no route
#: prefix (that is the routing decision of #226) and it is what everything falls
#: back to.
DEFAULT_LOCALE: Locale = "es"

#: The locales the MAIL catalogue is actually written in.
#:
#: **Two since 2026-08-21** (issue #226, the Python catalogue). It was one for
#: exactly as long as the cable existed without the copy: the previous phase read
#: the recipient's language, carried it through `tenant_recipients` and into every
#: `build_*_email`, and no mail changed a byte because there was no second
#: language to change into. What this set does — and did then — is make «which
#: languages a mail really exists in» a fact something can be asserted against,
#: instead of a silence.
#:
#: **Growing it IS the act of shipping a translated mail**, and nothing else has
#: to be told: `mail_locale` starts answering the new language on the same
#: commit. Which is also why it may not grow ahead of the copy —
#: `packages/shared-domain/tests/test_message_catalogue.py` crosses it against
#: `aerset_domain.messages.CATALOGUE`, so a locale added here with no catalogue
#: behind it is red before it can send anything.
MAIL_LOCALES: frozenset[Locale] = frozenset({"es", "en"})


def is_locale(value: object) -> bool:
    """Is this one of the locales we serve? A plain membership test."""
    return isinstance(value, str) and value in LOCALES


def resolve(value: str | None, *, where: str = "unknown") -> Locale:
    """A stored value turned into a locale we can actually write in.

    `None` is the normal state of an account that has never been asked, so it is
    NOT an error and says nothing: it simply resolves to the default. What is an
    error, and gets a line at ERROR with `where` naming the caller, is a value
    that is *there* and is not a language we serve — because that can only be a
    retired locale or a write that did not come through the one door
    (`apps/web/src/lib/idioma.ts`), and both of those are things a person has to
    look at.
    """
    if value is None or value == "":
        return DEFAULT_LOCALE
    if is_locale(value):
        return value  # pyright: ignore[reportReturnType]  # ty: ignore[invalid-return-type]
    log.error(
        "unknown_account_language",
        value=value[:16],
        where=where,
        falling_back_to=DEFAULT_LOCALE,
    )
    return DEFAULT_LOCALE


def route_locale(value: str | None) -> Locale:
    """The language a PUBLIC form is being read in, taken from its own address.

    Issue **#226**, appendix F5. The rule it implements is written there in
    capitals: **a public form takes its language from the ROUTE and never from
    `Accept-Language`.** The page at `/en/…` knows what language it is painting
    and says so; the header says what the browser was configured with years ago,
    in another country, and would put the error in a language different from the
    one the person is looking at. A6 already fixed the softer half of the same
    rule — by `Accept-Language` a language is OFFERED and never redirected to.

    ## Why this is not `resolve`, which would look like the same function

    `resolve` reads a value that came out of OUR database and can only be wrong
    in two ways, both of which somebody has to look at: a locale we retired, or a
    write that did not come through the one door. So it says so at ERROR.

    What arrives here is a field of a request body on a sessionless public route:
    it is attacker-controllable, and there is nothing to look at, because the
    only thing an unknown value proves is that somebody typed one. Logging it at
    ERROR would hand whoever wants it a knob for filling the error log with one
    line per request — the same reason the sign-up verdict is not published in
    the response. So it folds to Spanish **in silence**, and that silence is the
    decision rather than an omission.

    Both directions fail towards Spanish, which is what the whole product does:
    a message in the wrong language is recoverable — the person writes back — and
    half a message in each language is not.
    """
    return value if is_locale(value) else DEFAULT_LOCALE  # pyright: ignore[reportReturnType]  # ty: ignore[invalid-return-type]


def mail_locale(locale: Locale) -> Locale:
    """The language a mail is really going to be written in.

    Two different questions, and keeping them apart is what makes this honest:
    `resolve` answers *what did this person ask for*, and this answers *what can
    we actually give them*. Until the Python catalogue existed the second was
    always Spanish, so somebody who had chosen English got a Spanish mail —
    deliberately and visibly, rather than a translated shell around Spanish
    content. The two questions do not collapse into one now that both answers
    coincide: the next language to be offered on the account screen will be
    offered before its mails are written, and this is where that gap is held.

    It is also what the mail's `<html lang>` is built from, so the document
    never claims a language its text is not in.
    """
    return locale if locale in MAIL_LOCALES else DEFAULT_LOCALE
