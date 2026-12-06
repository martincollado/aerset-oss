# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which bells leave by mail, and the signed link that turns them off.

Issue **#262**. The product rings two bells — `notifications` (the STUDIO's,
migration 0013) and `user_notifications` (the PERSON's, 0099) — and until now
only four of the eleven classes it wrote THEN ever reached an inbox (twelve since
the panel's broadcast, migration 0136). This module is
the policy half of the second channel: which classes go out, which already have
a mail of their own, and how somebody says «show me this in the app and nowhere
else» from inside the mail itself.

## The mail is a POINTER to the bell, never a copy of it

Nothing of a notification's own `title` or `body` travels. The reasoning is in
`messages.shapes.NoticeKindMessages` and it has three legs — the row is not
written in the reader's language, a title is free text somebody typed, and it
makes the sensitive case (an occurrence report) the ordinary one rather than an
exception somebody has to remember. What the mail carries is WHICH class of
thing is waiting, HOW MANY, and a link to the screen behind the session.

## Four classes are excluded because they ALREADY write

`DOCUMENT_EXPIRY`, `TRIAL_ENDING`, `PAYMENT_FAILED` and `JOB_ALERT` each have a
`build_*_email` next to the code that triggers them, with copy written for what
they are about — and, in the expiry's case, a rule this sweep cannot reproduce:
it mails WARN and CRITICAL and deliberately not INFO, because thirty days out is
worth a line on the panel and not a message. A second, poorer mail beside those
is how somebody learns to filter the sender.

## The unsubscribe link is an HMAC and not a stored token, and that is measured

Every other single-use credential in this repository is 256 bits from `secrets`
stored as a `sha256` — the waiting list (0067), the contact form (0085), the
extension (0060) and a shared replay. All four have a TABLE to store the hash
in. This link has none and does not warrant one: what it carries is a person's
id, that person already exists, and the switch it flips is a column on their own
row. So the token IS its own storage — payload plus signature — and what bounds
it is a deadline inside the payload rather than a row somebody has to purge.

**What that costs, said out loud:** the link is replayable until it expires, by
whoever holds the mail. The blast radius is exactly «this person stops getting a
copy of what they can still see in the product», which is recoverable from
`/studio/cuenta` in one click — the asymmetry the waiting list already wrote
down for its own one-click unsubscribe. A one-time token would need a migration
this wave does not have, and would trade that for a link that silently stops
working the second time somebody clicks it from a forwarded mail.

**Without a secret there is no link, and the mail still goes out.** An empty
`NOTICE_LINK_SECRET` means the footer names the account screen instead of
carrying a button — the same rule `document_expiry.STUDIO_URL` already lives by:
a button that leads nowhere is worse than no button.

## And since wave 83 it also holds the table's RETENTION

§7 bis.4 of `docs/decisiones/borrado-dossier.md` measured the other half of this
table and it was not about mail: a bell whose `dedupe_key` is `job:<id>` has **no
foreign key to the posting** —the bell is a person's and the posting is a
studio's— so it survives the posting and **nothing retired it**. Locally that was
1.549 bells with an `href` to a 404 against 2 honest ones.

The two periods live here, with the measurements that chose them, and they travel
to `aerset_worker.jobs.user_notice_sweep` as PARAMETERS — the discipline
`contacto.py` and `flight_export.py` already write: a period baked into a
statement stops being changeable, and then changing it here changes nothing and
nobody notices.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time

from aerset_domain.announcements import NOTICE_KIND as ANNOUNCEMENT_KIND
from aerset_domain.messages.shapes import MailMessages, NoticeKindMessages

#: The classes of bell that leave by mail, mapped to their field in
#: `NoticeKinds`. Ordered as the mail lists them: what the person asked for
#: first, then what a machine found on its own.
#:
#: **This is crossed against the catalogue by `test_notice_mail.py`**, in both
#: directions: a class here with no copy is a mail with a blank line, and copy
#: here for a class nobody writes is a translation nobody receives.
MAILED_KINDS: dict[str, str] = {
    # PRIMERA, y no por importancia: es la unica que escribe una PERSONA a
    # proposito (el panel), asi que es la unica que el lector estaba esperando.
    # El literal vive en `announcements.NOTICE_KIND` y no aqui, para que la
    # clase tenga UN solo nombre en todo el sistema.
    ANNOUNCEMENT_KIND: "announcement",
    "FLIGHT_IMPORT": "flight_import",
    "HISTORY_EXPORT": "history_export",
    "OCCURRENCE": "occurrence",
    "FLEET_ALERT": "fleet_alert",
    "BATTERY_HEALTH": "battery_health",
    "TRAINING_CURRENCY": "training_currency",
    "SPOT_SUGGESTION": "spot_suggestion",
}

#: The classes this sweep must NEVER mail, because something else already does.
#: See the module header. A class in neither set is a class nobody has decided
#: about, and `test_notice_mail.py` fails on one.
OWN_MAIL_KINDS: frozenset[str] = frozenset(
    {"DOCUMENT_EXPIRY", "TRIAL_ENDING", "PAYMENT_FAILED", "JOB_ALERT"}
)

#: How long a bell of `user_notifications` is kept once its owner has READ it, in
#: days. §7 bis.4 of `docs/decisiones/borrado-dossier.md` is where the gap was
#: measured — «nada la retira», 1.549 dead bells against 2 honest ones — and this is
#: the number that closes it.
#:
#: **NINETY, and the argument is the SCREENS, measured on 2026-09-13.** No surface of
#: this product filters a bell by date. `/studio/notificaciones` asks
#: `unread_only=true&limit=200` and `unread_only=false&limit=100`; the phone's
#: `app/notices.tsx` asks `unread_only=false&limit=100`; the badge is
#: `/v1/notifications/summary`, two counts with no window at all. So what bounds
#: what a person can REACH is a row cap and never a deadline: past the hundredth
#: newest there is nothing to keep a row for, and no date to shorten it by either.
#:
#: Three things put the number between the two channels' windows and the contact
#: form's ceiling:
#:
#: 1. **It cannot be shorter than a week, because the other two channels stop at
#:    one.** `notice_mail.NOTICE_MAIL_HORIZON_DAYS` is 7 and
#:    `notice_push.NOTICE_PUSH_HORIZON_HOURS` is 6, and past those a bell is never
#:    announced again — its `mailed_at` / `pushed_at` stay NULL for ever. Anything
#:    longer than seven days is therefore about the LIST and about nothing else, and
#:    «¿qué decía aquel aviso de la batería el mes pasado?» is a real question the
#:    read history is the only place to answer.
#: 2. **A read bell is a RECEIPT, and a receipt of a pointer.** What it points at has
#:    moved on by then: the document was renewed, the import was confirmed, the
#:    posting expired at its own day (`job_board_sweep`). At ninety days the row
#:    outlives its subject, which is exactly the state §7 bis.4 denounced.
#: 3. **It is shorter than `CONSERVACION_CONTESTADOS_DIAS` (365) on purpose.** There
#:    the row is the PROOF of what we answered somebody who is not a customer; here
#:    it is a line in a list somebody has already seen.
USER_NOTICE_READ_KEPT_DAYS = 90

#: How long an UNREAD bell is kept. **A YEAR, and the asymmetry is the decision.**
#:
#: The intuition runs the other way — «nobody read it, so it is stale» — and it is
#: backwards: an unread bell is work still OWED to a person, and deleting it drops
#: the badge without anybody having acted. That is the product forgetting something
#: it was asked to keep in front of somebody, which is the one failure this table
#: exists against. So it gets the longest period this repository writes for a
#: person's own data, the contact inbox's ceiling, and the sentence that closes it
#: is that one's too: «se conserva» cannot mean «para siempre» — a year later the
#: bell describes a product that has changed underneath it.
#:
#: The two numbers are kept apart rather than folded into one because they answer
#: different questions, and a single period would have to pick the wrong answer for
#: one of them: at ninety days it would delete work owed, and at a year it would keep
#: four times as many receipts as any screen can reach.
USER_NOTICE_UNREAD_KEPT_DAYS = 365

#: How long the STUDIO's bell (`notifications`, migration 0013) keeps a READ row.
#: **The SAME ninety days, and the argument is the same measurement.** §7 quinquies
#: of `docs/decisiones/borrado-dossier.md`, measured on 2026-09-14.
#:
#: No surface of the studio filters a bell by date either — `/studio/notificaciones`
#: asks `unread_only=true&limit=200` and `unread_only=false&limit=100`, `/studio`
#: asks `/v1/notifications` at its default hundred and then paints FIVE
#: (`lib/avisos.ts::PANEL_NOTICE_CAP`), and the header's badge is
#: `/v1/notifications/summary`, two counts with no window at all. And the two other
#: channels stop in a week exactly as they do for the person's bell: this table is
#: read by the same `notice_mail` (`NOTICE_MAIL_HORIZON_DAYS` = 7, `_STUDIO_NOTICES`)
#: and the same `notice_push` (`NOTICE_PUSH_HORIZON_HOURS` = 6), so past those a row
#: is never announced again and any period above a week is about the LIST alone.
#:
#: **A SECOND constant and not the person's, though the number is equal today.** The
#: two bells are two tables, two frontiers and —the dossier's own words— «otra
#: frontera y otro dueño»: one is what a STUDIO keeps about its own kit and papers,
#: the other what a PERSON is owed. Folding them into one name would mean that
#: arguing one of the two moves the other with no line of code changed, which is the
#: quietest way to lose a decision. They are equal because the measurement came out
#: equal, and that is a fact about the screens, not a shared definition.
STUDIO_NOTICE_READ_KEPT_DAYS = 90

#: How long an UNREAD studio bell is kept. **A year, and the asymmetry is the same
#: decision**: an unread warning is work still owed to whoever opens that panel, and
#: deleting it drops the badge without anybody having acted. It is the one failure
#: this table exists against, and it does not become a different failure because the
#: owner is an organisation instead of a person.
STUDIO_NOTICE_UNREAD_KEPT_DAYS = 365

#: The classes of studio bell a retention pass MAY retire: a bell about an EVENT that
#: happened once, whose `dedupe_key` names something that is over.
#:
#: **This is crossed against the catalogue by `test_notice_sweep.py`, in both
#: directions**, the discipline `MAILED_KINDS` / `OWN_MAIL_KINDS` above already write:
#: a class in neither set is a class nobody has decided about, and the test fails on
#: one rather than letting the sweep guess.
#:
#: · **`FLIGHT_IMPORT`** and **`HISTORY_EXPORT`** key on the JOB's id. That job
#:   finished; nothing will ever write that key again.
#: · **`TRAINING_CURRENCY`** keys on `currency:<crew>:<YYYY-MM>`
#:   (`training_currency.dedupe_key`). The calendar month is IN the key, so a row
#:   ninety days old belongs to a month that cannot come round again — the weekly
#:   pass writes next month's key and never this one.
#: · **`TRIAL_ENDING`** (`trial:<subscription>`) and **`PAYMENT_FAILED`**
#:   (`impago:<invoice>`) are written from a Stripe webhook, once per subscription and
#:   once per invoice. Stripe re-delivers a webhook for days, not for ninety of them.
STUDIO_RETIRED_KINDS: frozenset[str] = frozenset(
    {"FLIGHT_IMPORT", "HISTORY_EXPORT", "TRAINING_CURRENCY", "TRIAL_ENDING", "PAYMENT_FAILED"}
)

#: The classes a retention pass must NOT touch, because their producer RE-MINTS them.
#:
#: These three are written by a scheduled job out of a CONDITION it re-checks, with a
#: `dedupe_key` that carries no date, and `ON CONFLICT (tenant_id, dedupe_key) DO
#: NOTHING` is what keeps them to one row. Delete that row and the condition is still
#: true, so the next pass writes it again — and **that is not retention, it is churn
#: with three side effects**, all of them measured on 2026-09-14 against the local
#: database (§7 quinquies):
#:
#: 1. **Nothing is retired.** The row came back in the same run, same `dedupe_key`.
#:    The table does not shrink by one; `borradas` would describe rows that are back
#:    before the log line is written.
#: 2. **`created_at` is reset**, so the re-minted row starts its ninety days over and
#:    the pass takes it again every ninety days, for ever, on a row nobody asked to
#:    touch.
#: 3. **A dismissal is undone and a mail is sent again.** Seeded read and aged a
#:    hundred days, the row came back with `read_at` NULL —the badge goes up on a
#:    warning somebody explicitly acknowledged— and `document_expiry`, which mails on
#:    `RETURNING id IS NOT NULL` for WARN and CRITICAL, would have sent a second copy.
#:    A retention deadline that notifies is a re-notification rule nobody argued,
#:    fired at ninety days from whenever a row happened to be written.
#:
#: The counter-argument — «the warning is still true, so re-minting it is right» — is
#: what puts them HERE. It is still true, and that is precisely why there is nothing
#: to retire: retention exists for a row that OUTLIVED its subject (§7 bis.4), and a
#: `doc:<id>:0` whose document is still expired has not outlived anything. Shouting
#: again at somebody who dismissed a live warning is a product decision that belongs
#: next to `document_expiry.STAGES`, with a cadence of its own.
#:
#: · **`DOCUMENT_EXPIRY`** — `doc:<id>:<stage>`. The query is `expires_on <= today +
#:   30` with NO lower bound and `_stage_for` returns `(0, CRITICAL)` for every
#:   negative day, so a document expired three years ago re-mints `:0` every night.
#: · **`FLEET_ALERT`** — `fleet:{firmware,cycles,import_gap}:<subject>`. Keyed on the
#:   FINDING; while the finding holds the key is stable, and `cycles` is keyed by the
#:   pack alone because cycles never go down.
#: · **`BATTERY_HEALTH`** — `battery:<pack>:<reason>`, and the job says it out loud:
#:   «with NO date in it: once per pack per problem».
STUDIO_STANDING_KINDS: frozenset[str] = frozenset(
    {"DOCUMENT_EXPIRY", "FLEET_ALERT", "BATTERY_HEALTH"}
)

#: Where the unsubscribe link lands. Registered in `public_links` too, because
#: it is a public page a mail links to and its locale has to be resolvable.
NOTICE_UNSUBSCRIBE = "/avisos/baja"

#: How long a signed unsubscribe link is worth, in seconds. **Thirty days**, and
#: the number comes from what the link is FOR: somebody reads a mail on a phone,
#: means to turn it off and gets to it a week later, or forwards it to the
#: laptop where they actually sit down. Shorter and the link expires exactly for
#: the people who are slowest to act, which are the ones most likely to reach
#: for «report spam» instead. Longer and a mail sitting in an archive stays a
#: working switch for a year.
NOTICE_UNSUBSCRIBE_SECONDS = 30 * 24 * 3600

#: The token's first field. It exists so a future change of mechanism —a real
#: one-time token, a different digest— can be told apart from a forgery instead
#: of being read as one.
_VERSION = "v1"


def _b64(raw: bytes) -> str:
    """URL-safe base64 with no padding: a token travels in a query string."""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _signature(payload: str, *, secret: str) -> str:
    return _b64(hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).digest())


def sign_notice_unsubscribe(user_id: str, *, secret: str, now: float | None = None) -> str:
    """The token that turns this person's notice mail off, or `''`.

    `''` when there is no secret configured, which is a legitimate state and not
    an error: the mail then goes out with no button and its footer names the
    account screen. Nothing here raises — it is called from a nightly job with
    nobody to catch anything.

    The payload is `v1.<user id>.<expiry>` and the signature covers all three, so
    neither the person nor the deadline can be moved without the secret. The id
    is base64'd rather than written raw because a Better Auth id is opaque text
    and the separator has to stay a separator.
    """
    if not secret or not user_id:
        return ""
    expires = int((time.time() if now is None else now) + NOTICE_UNSUBSCRIBE_SECONDS)
    payload = f"{_VERSION}.{_b64(user_id.encode('utf-8'))}.{expires}"
    return f"{payload}.{_signature(payload, secret=secret)}"


def read_notice_unsubscribe(token: str, *, secret: str, now: float | None = None) -> str | None:
    """The person a valid token names, or `None` for every way of not being one.

    `None` covers a forgery, a token signed with another secret, a deadline that
    has passed and a string that is not a token at all — deliberately one answer
    for the four, because the page behind this says «this link is no longer
    valid» and telling those apart would say which of them it was to whoever is
    trying strings.

    `hmac.compare_digest` and never `==`: the comparison is against a value the
    caller controls, and this is the only place in the product where that
    matters.
    """
    if not secret or not token:
        return None
    parts = token.split(".")
    if len(parts) != 4:
        return None
    version, encoded_user, expires_raw, signature = parts
    if version != _VERSION:
        return None
    payload = f"{version}.{encoded_user}.{expires_raw}"
    if not hmac.compare_digest(signature, _signature(payload, secret=secret)):
        return None
    try:
        expires = int(expires_raw)
        user_id = _unb64(encoded_user).decode("utf-8")
    except ValueError, UnicodeDecodeError:
        return None
    if (time.time() if now is None else now) >= expires:
        return None
    return user_id or None


def kind_messages(kind: str, copy: MailMessages) -> NoticeKindMessages | None:
    """The three sentences one class of bell says in a mail, in one language.

    `None` for a class this sweep does not mail — including the four that write
    their own — so a caller that grows a twelfth kind drops it out of the mail
    instead of putting a wire value in somebody's inbox. It cannot raise.
    """
    field = MAILED_KINDS.get(kind)
    if field is None:
        return None
    return getattr(copy.notice_mail.kinds, field)
