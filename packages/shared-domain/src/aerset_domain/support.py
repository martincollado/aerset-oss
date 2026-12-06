# SPDX-License-Identifier: AGPL-3.0-or-later
"""Support tickets: vocabulary and cleaning of the form.

## Why this is domain and not a `Field(max_length=…)` in the API

The same statuses are painted by the studio (for whoever opened the ticket), by
the panel (for whoever answers) and moved by a database function. Three places
reading the same list is exactly how they drift apart: the day a new status
appears, whichever one forgot it will show it raw.

Pure and clockless, like the rest of the domain: text from a form goes in and
something normalised comes out, or an error with words that can be shown to
somebody.

## Three statuses and not one more

`new` → `in_progress` → `resolved`. It is what issue #74 asks for and it is what
one person answering can sustain. A board with «waiting on the customer»,
«escalated» and «pending deployment» is a promise of a process that does not
exist yet, and a status nobody moves lies more than not having it.

**There is no «closed» status apart from `resolved`**, and there is no deletion:
a ticket is the best product material we have in closed beta. It is marked, like
the spots.

## The sender is `user` or `staff`, and not a `user_id`

A reply from the panel is not signed by a product account: it is written by
whoever is on duty, with the owner role, and their address is stored separately
(`author_email`) so they can be asked afterwards. Storing a `user_id` would
force support to hold a customer account, which is exactly what we do not want.

And out of that comes the property migration 0054 enforces in the database: the
application role **can only insert messages with `sender = 'user'`**. Support's
voice cannot be forged from the studio.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from aerset_domain.errors import Coded
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import field_label, refusal

#: The three statuses, in the order they advance. The order matters: the panel
#: paints them as filters in this sequence and the list is the source.
TICKET_STATUSES: tuple[str, ...] = ("new", "in_progress", "resolved")

#: What they are called on screen. In Spanish, like all the copy.
STATUS_LABELS: dict[str, str] = {
    "new": "Nuevo",
    "in_progress": "En curso",
    "resolved": "Resuelto",
}

#: What the ticket is about. Whoever opens it chooses, and it is what lets the
#: inbox be read at a glance — a bug and a product idea are not handled the same
#: way and are not equally urgent.
TICKET_KINDS: tuple[str, ...] = ("problema", "mejora", "pregunta")

KIND_LABELS: dict[str, str] = {
    "problema": "Algo no funciona",
    "mejora": "Echo algo en falta",
    "pregunta": "Una duda",
}

#: Who writes each message of the thread.
SENDERS: tuple[str, ...] = ("user", "staff")

MAX_SUBJECT = 120
#: A useful support message fits here with room to spare, and the ceiling exists
#: so an accidental paste of half a log does not become a row of megabytes that
#: then has to be painted in a table.
MAX_BODY = 4000
#: The path it was opened from. Stored just as it arrives from the studio,
#: trimmed in case somebody pastes a whole URL with its query string.
MAX_PATH = 300


class InvalidTicket(Coded, ValueError):
    """What gets shown to whoever filled the form in, in their language."""


_INVISIBLE = re.compile(r"[​-‏‪-‮⁠-⁯﻿]")


@dataclass(frozen=True)
class NewTicket:
    subject: str
    kind: str
    body: str
    path: str | None


def _one_line(raw: str | None, *, field: str, limite: int, locale: Locale) -> str | None:
    """Normalises, collapses ANY whitespace to one space and trims.

    For the subject and the path, which are one line. The body goes through
    `_multi_line`, which keeps the paragraphs: collapsing them there would turn
    a bug report with numbered steps into a brick.

    **`field` is a KEY and no longer a Spanish noun** — see `catalog._clean` for
    the whole argument, which is appendix F5's.
    """
    if raw is None:
        return None
    value = _INVISIBLE.sub("", unicodedata.normalize("NFC", raw))
    value = " ".join(value.split())
    if not value:
        return None
    if len(value) > limite:
        raise InvalidTicket(
            refusal(
                "ticket.single_line_too_long",
                locale,
                field=field_label(field, locale),
                limit=limite,
            ),
            code="ticket.single_line_too_long",
        )
    return value


def _multi_line(raw: str | None, *, field: str, limite: int, locale: Locale) -> str | None:
    """The same, but respecting line breaks.

    Same care as in `catalog._clean`: breaks are category Cc and a filter of
    invisibles that is too wide takes them away, so «paso 1\\npaso 2» would come
    out «paso 1paso 2». Here the whitespace of each line is cleaned and runs of
    blank lines are collapsed, and nothing else.
    """
    if raw is None:
        return None
    value = _INVISIBLE.sub("", unicodedata.normalize("NFC", raw)).replace("\r\n", "\n")
    lineas = [" ".join(linea.split()) for linea in value.split("\n")]
    # Three breaks in a row are a slip of the finger, not a paragraph.
    texto = re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip()
    if not texto:
        return None
    if len(texto) > limite:
        raise InvalidTicket(
            refusal(
                "ticket.multi_line_too_long",
                locale,
                field=field_label(field, locale),
                limit=limite,
            ),
            code="ticket.multi_line_too_long",
        )
    return texto


def clean_ticket(datos: dict[str, object], *, locale: Locale = DEFAULT_LOCALE) -> NewTicket:
    """From the form to something that can be stored, or an explained error.

    `locale` carries a default for the test doubles, exactly as `enforce_*` does;
    a sweep in `test_refusal_catalogue.py` is what stops a route leaning on it.
    """
    subject = _one_line(
        str(datos.get("subject") or ""), field="subject", limite=MAX_SUBJECT, locale=locale
    )
    if not subject:
        raise InvalidTicket(
            refusal("ticket.subject_required", locale), code="ticket.subject_required"
        )

    body = _multi_line(str(datos.get("body") or ""), field="body", limite=MAX_BODY, locale=locale)
    if not body:
        raise InvalidTicket(refusal("ticket.body_required", locale), code="ticket.body_required")

    kind = str(datos.get("kind") or "").strip().lower()
    if kind not in TICKET_KINDS:
        raise InvalidTicket(refusal("ticket.kind_required", locale), code="ticket.kind_required")

    # The path is NOT mandatory and its absence is not an error: a ticket opened
    # from the mail or from a phone does not carry one, and rejecting it for
    # that would be closing the door this screen exists to open.
    path = _one_line(str(datos.get("path") or ""), field="path", limite=MAX_PATH, locale=locale)

    return NewTicket(subject=subject, kind=kind, body=body, path=path)


def clean_message(raw: str, *, locale: Locale = DEFAULT_LOCALE) -> str:
    """A single message of the thread, whether the user's or support's."""
    body = _multi_line(raw, field="body", limite=MAX_BODY, locale=locale)
    if not body:
        raise InvalidTicket(refusal("ticket.reply_empty", locale), code="ticket.reply_empty")
    return body
