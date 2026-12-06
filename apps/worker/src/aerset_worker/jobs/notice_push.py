# SPDX-License-Identifier: AGPL-3.0-or-later
"""Send the bells the studio already rings to the phone's lock screen (issue #263).

The third channel, and never the channel. `notice_mail.py` is the sibling and
this file copies its discipline rather than re-deriving it — the same two tables,
the same «unread and not yet sent» question, the same mark-after-the-hand-off
order. Read that module's header first; what follows is only where the two differ
and why.

## What travels: WHICH class, and never what the notice says

Identical to the mail, and here the rule is stronger rather than merely reused.
Nothing of a row's `title` or `body` reaches a handset: the copy comes from
`NoticeKindMessages` (`kind_messages`), which exists for three reasons whose
decider is the third — an occurrence report may carry neither its title nor its
narrative (article 16(2), migration 0109). A lock screen is read by whoever is
holding the phone, including whoever picked it up off a table, so the one channel
of this product that is visible WITHOUT a session is the one that may carry least.

So a push says «hay un archivo del libro de vuelo listo» and carries the `href`
in its data, and what it is about is one tap away behind the credential.

## One push per notice, and the mail groups. Both are right

`notice_mail` groups by PERSON because five identical messages teach somebody to
filter the sender. A push is not a message in a list, it is an INTERRUPTION with
one line, and «tienes 3 avisos» is an interruption that has told the reader
nothing — they still have to open the app to find out whether to drive somewhere.
So this sends one per row, and the price of that decision is paid by the horizon
and the cap below rather than by grouping.

Sending per row is also what lets `pushed_at` be marked per ROW: the answer Expo
gives comes back positionally, one status per message, so a partial failure marks
exactly what left. The mail cannot do that — one message covers many rows — which
is why its window of duplication is a whole person's batch and this one's is a
single notice.

## THE MARK, and the order is send → mark → commit

`pushed_at` (migration 0118) on both tables is the whole of the idempotency, with
`mailed_at`'s meaning: NULL is «this bell has not left as a push». The three
possible orders were weighed in `notice_mail`'s header and the verdict is the
same, so it is not re-argued: **mark, commit, then send** never repeats and leaves
a column claiming a push that never happened, which is a lie in the one place this
job asks to be believed; **send everything and mark at the end** repeats the whole
run on a crash. What is done is per BATCH: hand it to Expo, mark what Expo
accepted, commit there and then.

## THE HORIZON is SIX HOURS and the mail's is seven days

The two numbers describe the same danger and the scale differs because the
channel does. A mail from Tuesday is a mail; a push from Tuesday is a phone
buzzing about something the operator has already dealt with, and it arrives with
no way to tell how old it is. Measured on 2026-09-10 against the local database:
**2.629 bells are unread and have never been pushed**, which is what the first
pass would have sent had the horizon been the mail's. Anything older than the
window is never pushed and its column stays NULL for ever — it is NOT marked
instead, because writing a timestamp for a message nobody sent is the lie above.

`MAX_PER_PERSON_PER_PASS` is the second brake and it is a SMOOTHING and not a
drop: what does not fit stays NULL and the next pass takes it, two minutes later.
A cap that marked the overflow would be the same lie again.

## RLS, twice, and one of them needs a door that did not exist

- **The person's bells** cannot be scanned: `user_notifications` is `FORCE` and
  its only read policy is the author's (0099 refused it a platform reader on
  purpose). So this walks PEOPLE setting `app.user_id`, exactly as the mail does.
- **The handsets** cannot be walked that way at all, because the question is «who
  can be rung, anywhere» and the table is `FORCE` with a person policy
  (`device_push_tokens`, 0118). That is what the two `SECURITY DEFINER`s of that
  migration are for — `app_platform_push_tokens()` and
  `app_platform_forget_push_token()` — and they are granted to nobody: this
  process connects as the owner, which is 0110's shape for the export queue.

**It is invisible on a laptop**, as always: the local owner is a superuser and
ignores RLS, so a bare `SELECT` works here and returns zero rows in staging and
in production with no error.

**And who WANTS one is asked in `recipients.py` and not here**, although the
query is three lines: it reads the person's language column of `"user"`, and the
list of Python files that may NAME that column is written down and may only shrink
(`test_account_language_web.py`) — a sweep that reads prose as well as code, so
even this paragraph has to say it the long way round. `push_locales` takes the ids
rather than scanning, which is the shape difference from the mail's
`notice_recipients` — see its own docstring.

## The STUDIO half goes to every handset of the studio, and the mail's goes to two

`notice_mail` narrows the studio's bells to `tenant_recipients` — the owner and
the admins — because a mail lands in a personal inbox. This does not narrow, and
that is the more faithful reading of what the panel already does: the bell of
`notifications` is visible to ANY member (`routes/notifications.py`: «a warning
only the administrator sees is a warning that reaches whoever has to act too
late»), and a handset is only registered by somebody who linked the app to that
studio. So the studio's bell reaches the phones of that studio, and the row is
marked once at least one of them accepted it — the bell is still on the panel for
the rest, which is the channel that never fails.

## Expo, and what it costs to be wrong about a token

`https://exp.host/--/api/v2/push/send` takes up to 100 messages per request and
answers one status per message, in order. `DeviceNotRegistered` is the app being
uninstalled or the token rotated, and it is acted on immediately —the row is
deleted through the definer— because a dead token in that table is a message sent
for ever to nobody. Any other error is left alone: a 500 from Expo is not a
verdict on a handset.

**`EXPO_ACCESS_TOKEN` is optional and empty is a legitimate state.** Expo's push
API accepts unsigned sends, which is how Expo Go works today; setting the token
makes Expo refuse them for the project, and it cannot exist before the project
does. See `docs/MOBILE.md`.

**Nothing here raises.** The bells are written by the time this runs and stay on
the panel whatever Expo does.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.language import DEFAULT_LOCALE, Locale, mail_locale
from aerset_domain.messages import mail_messages
from aerset_domain.notices import MAILED_KINDS, kind_messages
from aerset_domain.recipients import push_locales
from aerset_worker.settings import Settings, get_settings

log = structlog.get_logger(__name__)

#: How often the sweep runs, in seconds. **Two minutes**, against the mail's five,
#: and the difference is what the channel is for: a push is the channel somebody
#: is holding in their hand while they wait for an import to finish. Shorter buys
#: nothing —nothing writes bells faster than that— and each pass is one query per
#: person WITH A HANDSET, which today is a handful and not the 951 accounts the
#: mail walks.
NOTICE_PUSH_INTERVAL_S = 120

#: How old a bell may be and still buzz a phone. **Six hours**: see the header.
#: Measured against `created_at` and not against the last successful run, so a
#: worker that was down overnight does not empty the night into somebody's pocket.
NOTICE_PUSH_HORIZON_HOURS = 6

#: How many pushes one person may get in a single pass. A smoothing and never a
#: drop — what does not fit stays NULL and the next pass takes it. Five is «what
#: fits in a notification shade without being dismissed as an accident».
MAX_PER_PERSON_PER_PASS = 5

#: Expo's push endpoint. Written here rather than in settings: it is not an
#: address anybody configures, it is the provider's API, and a configurable one
#: would be a place a typo becomes a silent no-op.
EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"

#: How many messages travel in one request. Expo's documented maximum.
EXPO_BATCH = 100

#: What Expo calls a handset that is gone: uninstalled, or the token rotated.
DEVICE_NOT_REGISTERED = "DeviceNotRegistered"

#: What Expo answers (HTTP 400, nothing sent) when one request carries tokens of
#: MORE THAN ONE project: «All push notification messages in the same request must
#: be for the same project». Its `details` maps each project (`@owner/slug`) to
#: the tokens of that request that belong to it.
#:
#: **Two projects coexist from build 9 on** (owner's decision, 2026-10-02): build 8
#: and earlier hold tokens of the EAS project with the pre-rename slug, build 9 of the new
#: `aerset`. `device_push_tokens` does not record which project minted a token
#: (build 8 never sent it), so the batch is split by Expo's own answer instead of
#: by a column — and the day build 8 is gone this branch simply stops firing.
TOO_MANY_PROJECTS = "PUSH_TOO_MANY_EXPERIENCE_IDS"

#: The kinds that leave as a push, as a SQL list. **The SAME set as the mail's**,
#: composed from the domain so the query and the copy cannot name different sets —
#: and the four that write their own mail (`DOCUMENT_EXPIRY`, `TRIAL_ENDING`,
#: `PAYMENT_FAILED`, `JOB_ALERT`) are excluded here too. That is a decision and
#: not an inheritance: those four have a channel of their own with copy about what
#: they are about, and a push beside it would be the second, poorer message
#: `aerset_domain.notices` argues against, on the surface where a duplicate is
#: least forgivable.
_KIND_LIST = ", ".join(f"'{kind}'" for kind in MAILED_KINDS)

#: The person's own bells. Runs with `app.user_id` set to that person, which is
#: what makes the author policy of 0099 match for the owner role under `FORCE`.
_PERSON_NOTICES = f"""
SELECT id, kind, href
FROM user_notifications
WHERE user_id = :user_id
  AND read_at IS NULL
  AND pushed_at IS NULL
  AND kind IN ({_KIND_LIST})
  AND created_at >= now() - make_interval(hours => :horizon)
ORDER BY created_at
LIMIT :cap
"""

#: The studio's bells. Runs with `app.tenant_id` set, the cable of 0013.
#:
#: **`tenant_id` is in the `WHERE` as well**, and that is the house rule this
#: file's sibling learned the hard way: the local owner is a superuser and ignores
#: RLS, so without this line the query returns EVERY tenant's rows on every turn
#: of the loop — one studio's bells buzzing another studio's phone. The code
#: filters and the RLS is the backstop, never the excuse.
_STUDIO_NOTICES = f"""
SELECT id, kind, href
FROM notifications
WHERE tenant_id = :tenant
  AND read_at IS NULL
  AND pushed_at IS NULL
  AND kind IN ({_KIND_LIST})
  AND created_at >= now() - make_interval(hours => :horizon)
ORDER BY created_at
LIMIT :cap
"""


@dataclass(frozen=True)
class Handset:
    """One phone that can be rung, and which studio it was linked to."""

    user_id: str
    tenant_id: str
    push_token: str


@dataclass
class Push:
    """One notice on its way to one handset, and what to mark if it lands."""

    handset: Handset
    #: The row's id, so `pushed_at` can be stamped on exactly what left.
    notification_id: str
    #: The tenant whose `notifications` row this is, or `None` for a person's own.
    studio: str | None
    title: str
    href: str | None
    kind: str


@dataclass
class Marks:
    """What one batch earned the right to stamp, split by which table it is in."""

    #: person -> row ids of `user_notifications`.
    own: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    #: tenant -> row ids of `notifications`.
    studio: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    #: Tokens Expo says are gone.
    forget: set[str] = field(default_factory=set)


async def _set_user(session: AsyncSession, user_id: str) -> None:
    await session.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id})


async def _set_tenant(session: AsyncSession, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


def push_title(kind: str, *, locale: Locale = DEFAULT_LOCALE) -> str | None:
    """The one line a lock screen shows for this class of bell, or `None`.

    The mail catalogue's own `subject`, with the brand prefix removed: iOS and
    Android already draw the application's name above the line, so «Aerset ·
    Un archivo del libro de vuelo está listo» would say it twice and spend a
    third of the visible width doing it. `shell()` strips the same prefix for a
    mail's preheader, and for the same reason.

    **No new catalogue keys.** A push says exactly what the mail's subject says
    for one notice of one class, and inventing a second, shorter sentence per
    kind would be eleven strings in two languages that can drift from the eleven
    beside them. `None` for a class with no copy — the failure
    `test_notice_kinds_are_named` exists to stop on the screen, applied to the one
    surface a person cannot dismiss without reading. It cannot raise.
    """
    words = kind_messages(kind, mail_messages(mail_locale(locale)))
    if words is None:  # pragma: no cover - MAILED_KINDS and the catalogue are crossed
        return None
    return words.subject.removeprefix("Aerset · ")


async def _handsets(session: AsyncSession) -> dict[str, list[Handset]]:
    """Every phone that may be rung, keyed by person, through the platform door.

    One query for the whole product. `app_platform_push_tokens()` is what makes
    that possible under `FORCE` and it joins `extension_tokens` inside: revoking a
    credential does not delete its row, so a phone whose access was taken away
    this morning must not appear here — and that JOIN is where that is decided,
    not in this file.
    """
    by_person: dict[str, list[Handset]] = defaultdict(list)
    rows = (
        (await session.execute(text("SELECT * FROM app_platform_push_tokens()"))).mappings().all()
    )
    for row in rows:
        by_person[row["user_id"]].append(
            Handset(
                user_id=row["user_id"], tenant_id=row["tenant_id"], push_token=row["push_token"]
            )
        )
    return by_person


async def _collect_own(
    session: AsyncSession,
    handsets: dict[str, list[Handset]],
    wanted: dict[str, Locale],
    out: list[Push],
) -> None:
    """One indexed query per person, under that person's own RLS context."""
    for user_id, locale in wanted.items():
        try:
            await _set_user(session, user_id)
            rows = (
                (
                    await session.execute(
                        text(_PERSON_NOTICES),
                        {
                            "user_id": user_id,
                            "horizon": NOTICE_PUSH_HORIZON_HOURS,
                            "cap": MAX_PER_PERSON_PER_PASS,
                        },
                    )
                )
                .mappings()
                .all()
            )
        except Exception as exc:
            log.error("notice_push_person_read_failed", user=user_id, error=str(exc)[:200])
            continue
        for row in rows:
            title = push_title(row["kind"], locale=locale)
            if title is None:
                continue
            for handset in handsets.get(user_id, ()):
                out.append(
                    Push(
                        handset=handset,
                        notification_id=str(row["id"]),
                        studio=None,
                        title=title,
                        href=row["href"],
                        kind=row["kind"],
                    )
                )


async def _collect_studio(
    session: AsyncSession,
    handsets: dict[str, list[Handset]],
    wanted: dict[str, Locale],
    out: list[Push],
) -> None:
    """The studio's bells, to every handset linked to that studio. See the header.

    Only the tenants that HAVE a handset are visited, which is the difference from
    the mail's walk over every organisation: a studio nobody installed the app in
    has nothing to be asked about.
    """
    by_tenant: dict[str, list[Handset]] = defaultdict(list)
    for user_id, phones in handsets.items():
        if user_id not in wanted:
            continue
        for handset in phones:
            by_tenant[handset.tenant_id].append(handset)

    for tenant_id, phones in by_tenant.items():
        try:
            await _set_tenant(session, tenant_id)
            rows = (
                (
                    await session.execute(
                        text(_STUDIO_NOTICES),
                        {
                            "tenant": tenant_id,
                            "horizon": NOTICE_PUSH_HORIZON_HOURS,
                            "cap": MAX_PER_PERSON_PER_PASS,
                        },
                    )
                )
                .mappings()
                .all()
            )
        except Exception as exc:
            log.error("notice_push_studio_read_failed", tenant=tenant_id, error=str(exc)[:200])
            continue
        for row in rows:
            for handset in phones:
                title = push_title(row["kind"], locale=wanted.get(handset.user_id, DEFAULT_LOCALE))
                if title is None:
                    continue
                out.append(
                    Push(
                        handset=handset,
                        notification_id=str(row["id"]),
                        studio=tenant_id,
                        title=title,
                        href=row["href"],
                        kind=row["kind"],
                    )
                )


def expo_message(push: Push) -> dict[str, object]:
    """One Expo message. `data` carries the `href` and NOTHING the row typed.

    `sound` is the default and `priority` is `high`: what this channel carries is
    an import that finished or an occurrence that moved, i.e. things somebody is
    waiting on in a field. `channelId` is Android's and is named `default`
    because the app declares no channel of its own yet — an unknown channel is
    dropped silently by Android, which is the worst failure a push can have.
    """
    return {
        "to": push.handset.push_token,
        "title": push.title,
        "sound": "default",
        "priority": "high",
        "channelId": "default",
        # The tap's destination, read by `src/notices/push.ts`. `kind` travels so
        # the app can group or ignore a class it does not know; neither is the
        # notice's own words.
        "data": {"href": push.href, "kind": push.kind, "id": push.notification_id},
    }


def split_by_project(batch: list[Push], answer: object) -> list[list[Push]] | None:
    """The batch split along Expo's `PUSH_TOO_MANY_EXPERIENCE_IDS` answer, or `None`.

    `None` when the answer is not that refusal (or its `details` are unreadable):
    the caller then treats it as any other failure. A token the details do not
    name goes in a group of its own rather than being dropped — guessing its
    project would be a second refusal, and a group of one is just a retry.
    """
    if not isinstance(answer, dict):
        return None
    for error in answer.get("errors") or []:
        if not isinstance(error, dict) or error.get("code") != TOO_MANY_PROJECTS:
            continue
        details = error.get("details")
        if not isinstance(details, dict):
            return None
        project_of: dict[str, str] = {}
        for project, tokens in details.items():
            if isinstance(tokens, list):
                for token in tokens:
                    project_of[str(token)] = str(project)
        groups: dict[str, list[Push]] = {}
        for push in batch:
            key = project_of.get(push.handset.push_token, f"?{push.handset.push_token}")
            groups.setdefault(key, []).append(push)
        return list(groups.values()) if len(groups) > 1 else None
    return None


def _merge(into: Marks, more: Marks) -> None:
    for user, ids in more.own.items():
        into.own[user] |= ids
    for tenant, ids in more.studio.items():
        into.studio[tenant] |= ids
    into.forget |= more.forget


async def _send_batch(
    client: httpx2.AsyncClient, batch: list[Push], settings: Settings, *, split: bool = True
) -> Marks | None:
    """Hand one batch to Expo and read its answer positionally.

    `None` means «Expo did not answer», which is not a verdict on any handset:
    nothing is marked and nothing is forgotten, and the next pass tries again.

    A batch that mixes tokens of two EAS projects is refused WHOLE by Expo
    (`TOO_MANY_PROJECTS`); it is then sent again once per project, and only once
    — `split=False` on the second round, so a refusal that does not converge is
    a failure and never a loop.
    """
    headers = {"accept": "application/json", "content-type": "application/json"}
    if settings.expo_access_token:
        headers["authorization"] = f"Bearer {settings.expo_access_token}"
    try:
        answer = await client.post(
            EXPO_PUSH_URL, json=[expo_message(push) for push in batch], headers=headers
        )
        if split and answer.status_code == 400:
            try:
                groups = split_by_project(batch, answer.json())
            except ValueError:
                groups = None
            if groups:
                log.info("notice_push_split_by_project", size=len(batch), groups=len(groups))
                merged = Marks()
                answered = False
                for group in groups:
                    marks = await _send_batch(client, group, settings, split=False)
                    if marks is not None:
                        answered = True
                        _merge(merged, marks)
                return merged if answered else None
        answer.raise_for_status()
        statuses = answer.json().get("data") or []
    except Exception as exc:
        log.error("notice_push_send_failed", size=len(batch), error=str(exc)[:200])
        return None

    marks = Marks()
    if len(statuses) != len(batch):
        # Expo answers one status per message, in order. A different length means
        # the positional reading is not safe, so NOTHING is marked: a mark on the
        # wrong row is a bell that never rings again.
        log.error("notice_push_answer_misaligned", sent=len(batch), answered=len(statuses))
        return marks
    for push, status in zip(batch, statuses, strict=True):
        if not isinstance(status, dict):
            continue
        if status.get("status") == "ok":
            if push.studio is None:
                marks.own[push.handset.user_id].add(push.notification_id)
            else:
                marks.studio[push.studio].add(push.notification_id)
            continue
        details = status.get("details") or {}
        if isinstance(details, dict) and details.get("error") == DEVICE_NOT_REGISTERED:
            marks.forget.add(push.handset.push_token)
        else:
            # Anything else is Expo's problem and not the handset's. Logged once
            # per message and left NULL, so the next pass retries.
            log.warning(
                "notice_push_refused",
                reason=str(status.get("message"))[:120],
                kind=push.kind,
            )
    return marks


async def _apply(session: AsyncSession, marks: Marks) -> int:
    """Stamp `pushed_at` on what left, and forget the handsets Expo buried.

    Per person and per tenant, because both policies need their own context set
    again: a `SET LOCAL` is per transaction and not per statement, and the
    collection pass has moved on. Committed here so a crash costs at most one
    batch.
    """
    stamped = 0
    for user_id, ids in marks.own.items():
        try:
            await _set_user(session, user_id)
            # `RETURNING id` and not `rowcount`, which is the discipline
            # `corpus/purge.py` already writes down: how many rows a statement
            # really touched, asked of the statement itself.
            stamped += len(
                (
                    await session.execute(
                        text(
                            "UPDATE user_notifications SET pushed_at = now() "
                            "WHERE user_id = :u AND id = ANY(CAST(:ids AS uuid[])) "
                            "AND pushed_at IS NULL RETURNING id"
                        ),
                        {"u": user_id, "ids": list(ids)},
                    )
                ).fetchall()
            )
        except Exception as exc:
            log.error("notice_push_mark_failed", user=user_id, error=str(exc)[:200])
    for tenant_id, ids in marks.studio.items():
        try:
            await _set_tenant(session, tenant_id)
            stamped += len(
                (
                    await session.execute(
                        text(
                            "UPDATE notifications SET pushed_at = now() "
                            "WHERE tenant_id = :t AND id = ANY(CAST(:ids AS uuid[])) "
                            "AND pushed_at IS NULL RETURNING id"
                        ),
                        {"t": tenant_id, "ids": list(ids)},
                    )
                ).fetchall()
            )
        except Exception as exc:
            log.error("notice_push_studio_mark_failed", tenant=tenant_id, error=str(exc)[:200])
    for token in marks.forget:
        try:
            await session.execute(text("SELECT app_platform_forget_push_token(:t)"), {"t": token})
        except Exception as exc:
            log.error("notice_push_forget_failed", error=str(exc)[:200])
    try:
        await session.commit()
    except Exception as exc:
        await session.rollback()
        log.error("notice_push_commit_failed", error=str(exc)[:200])
        return 0
    return stamped


async def push_notices(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    """One pass: who can be rung, what is new for them, send, mark what landed.

    Returns the counts that explain the run, the way the other sweeps do. A run
    with nothing new sends nothing and says so — silence from a delivery job is
    indistinguishable from an outage otherwise.
    """
    settings = get_settings()
    if not settings.expo_push_enabled:
        # WARNING and not INFO: somebody turned a channel off, and the only way
        # anybody finds out is by reading this.
        log.warning("notice_push_disabled", reason="EXPO_PUSH_ENABLED is off")
        return {"handsets": 0, "pushes": 0, "sent": 0, "forgotten": 0, "disabled": 1}

    pushes: list[Push] = []
    handsets: dict[str, list[Handset]] = {}
    async with session_factory() as session:
        try:
            handsets = await _handsets(session)
        except Exception as exc:
            log.error("notice_push_handsets_failed", error=str(exc)[:200])
            return {"handsets": 0, "pushes": 0, "sent": 0, "forgotten": 0, "disabled": 0}
        if handsets:
            try:
                wanted = await push_locales(session, sorted(handsets))
            except Exception as exc:
                log.error("notice_push_switch_read_failed", error=str(exc)[:200])
                wanted = {}
            if wanted:
                await _collect_own(session, handsets, wanted, pushes)
                await _collect_studio(session, handsets, wanted, pushes)

        sent, forgotten = 0, 0
        if pushes:
            async with httpx2.AsyncClient(timeout=15) as client:
                for start in range(0, len(pushes), EXPO_BATCH):
                    batch = pushes[start : start + EXPO_BATCH]
                    marks = await _send_batch(client, batch, settings)
                    if marks is None:
                        continue
                    forgotten += len(marks.forget)
                    sent += await _apply(session, marks)

    log.info(
        "notice_push_swept",
        handsets=sum(len(v) for v in handsets.values()),
        pushes=len(pushes),
        sent=sent,
        forgotten=forgotten,
    )
    return {
        "handsets": sum(len(v) for v in handsets.values()),
        "pushes": len(pushes),
        "sent": sent,
        "forgotten": forgotten,
        "disabled": 0,
    }
