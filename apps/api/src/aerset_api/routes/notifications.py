# SPDX-License-Identifier: AGPL-3.0-or-later
"""Warnings the scheduled jobs left for the operator.

Read here rather than recomputed: the job that writes them runs daily and knows
things a page load does not want to recompute. Marking one read is explicit —
nothing auto-dismisses, because a warning that vanishes on sight is a warning
that was never delivered.

A STUDIO notification belongs to the tenant, not to a member: `notifications`
has no user column, so the job writes once and whoever gets there first clears it
for the organisation. Every read and every write is filtered by `tenant_id` on
top of RLS, same as everywhere else.

## The bell has TWO fronts since issue #231, F3

A warning can also be a PERSON's, not a studio's — a job-board alert reaches a
pilot whether or not they have an active studio, so it lives in
`user_notifications` (migration 0099), the third class of data, keyed off
`app.user_id`. That is a SEPARATE table with a SEPARATE frontier, and this route
is where the two are summed: the badge counts `notifications` by tenant AND
`user_notifications` by user, the list merges both, and marking one read finds it
on whichever side it lives. Neither query can see the other's rows —RLS keeps the
studio's warnings and the person's apart in the base— so the sum is two exact
counts, never a join.

The person side needs `app.user_id` set, which the tenancy middleware does NOT do
(`auth.py::current_principal` sets only the tenant); this route sets it with
`set_user_context`, exactly as the job board does. Forgetting it would show the
person ZERO of their own notices with no error.

## Who can (issue #186 audit)

**Any member.** The studio warnings belong to the studio and what is inside them
is expiries and failed jobs: a warning only the administrator sees is a warning
that reaches whoever has to act too late. Marking one read belongs to the shared
list, on purpose. The PERSON warnings are only ever that person's — RLS sees to
it — so «any member» does not widen them: a colleague sees their own bell, never
this one's.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, update

from aerset_api.auth import CurrentPrincipal
from aerset_api.community.context import set_user_context
from aerset_api.deps import DbSession
from aerset_domain.errors import NotFoundError
from aerset_domain.persistence.models import Notification, UserNotification

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    severity: str
    title: str
    body: str | None
    href: str | None
    created_at: datetime
    read_at: datetime | None


class NotificationSummary(BaseModel):
    """What the studio navigation needs to draw its badge."""

    unread: int
    total: int


class MarkAllRead(BaseModel):
    updated: int


@router.get("", response_model=list[NotificationOut])
async def list_notifications(
    session: DbSession,
    principal: CurrentPrincipal,
    unread_only: bool = True,
    # Annotated rather than a `Query(...)` default: the tests call these routes
    # as plain functions, and a bare default would hand SQLAlchemy a Query
    # object instead of a number.
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[NotificationOut]:
    """The two fronts merged into one list, newest first (#231, F3).

    The studio's warnings (by tenant) and the person's (by user) are two tables
    with two frontiers; they are read separately —RLS keeps each blind to the
    other— and merged here. The cap is applied AFTER the merge so a page cannot
    be all of one side and none of the other.
    """
    studio_q = select(Notification).where(Notification.tenant_id == principal.tenant_id)
    if unread_only:
        studio_q = studio_q.where(Notification.read_at.is_(None))
    studio = (
        await session.execute(studio_q.order_by(Notification.created_at.desc()).limit(limit))
    ).scalars()

    # The person side needs `app.user_id`, which the middleware does not set.
    await set_user_context(session, principal.user_id)
    person_q = select(UserNotification).where(UserNotification.user_id == principal.user_id)
    if unread_only:
        person_q = person_q.where(UserNotification.read_at.is_(None))
    person = (
        await session.execute(person_q.order_by(UserNotification.created_at.desc()).limit(limit))
    ).scalars()

    merged = [NotificationOut.model_validate(n) for n in (*studio, *person)]
    # Read ones accumulate forever — one row per subject — so the history is
    # capped rather than growing into a page nobody can load.
    merged.sort(key=lambda n: n.created_at, reverse=True)
    return merged[:limit]


@router.get("/summary", response_model=NotificationSummary)
async def summary(session: DbSession, principal: CurrentPrincipal) -> NotificationSummary:
    """Counted in the database, never derived from a truncated list.

    The badge is rendered on every studio page, so it has to be cheap and it has
    to be exact: a count that disagrees with the page it links to sends the
    operator looking for a warning that is not there. Since #231 it is the SUM of
    two exact counts —the studio's by tenant, the person's by user— each in its
    own table, never a join across the frontier.
    """
    studio = (
        await session.execute(
            select(
                func.count().label("total"),
                func.count().filter(Notification.read_at.is_(None)).label("unread"),
            )
            .select_from(Notification)
            .where(Notification.tenant_id == principal.tenant_id)
        )
    ).one()

    await set_user_context(session, principal.user_id)
    person = (
        await session.execute(
            select(
                func.count().label("total"),
                func.count().filter(UserNotification.read_at.is_(None)).label("unread"),
            )
            .select_from(UserNotification)
            .where(UserNotification.user_id == principal.user_id)
        )
    ).one()
    return NotificationSummary(
        unread=studio.unread + person.unread, total=studio.total + person.total
    )


@router.post("/read-all", response_model=MarkAllRead)
async def mark_all_read(session: DbSession, principal: CurrentPrincipal) -> MarkAllRead:
    """Clear the whole backlog in one gesture, both fronts.

    Only rows that are still unread are touched, so this never rewrites when an
    older warning was actually read. It clears the studio's warnings AND the
    person's own, because the badge counted both.
    """
    studio = await session.execute(
        update(Notification)
        .where(
            Notification.tenant_id == principal.tenant_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(tz=UTC))
        # Nothing in this request reads the rows afterwards, so there is no
        # identity map worth reconciling.
        .execution_options(synchronize_session=False)
    )
    await set_user_context(session, principal.user_id)
    person = await session.execute(
        update(UserNotification)
        .where(
            UserNotification.user_id == principal.user_id,
            UserNotification.read_at.is_(None),
        )
        .values(read_at=datetime.now(tz=UTC))
        .execution_options(synchronize_session=False)
    )
    return MarkAllRead(updated=(studio.rowcount or 0) + (person.rowcount or 0))


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_read(
    notification_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> NotificationOut:
    """Mark one read, on whichever front it lives.

    The bell mixes both, so a click can land on either table. The studio one is
    tried first; if it is not the tenant's, the person's own is tried next, under
    `app.user_id`. «Does not exist» and «is not yours» are the same 404 — RLS
    makes a row that is neither invisible, so there is no oracle here.

    Idempotent on purpose: a double submit must not move the timestamp that
    records when the warning was actually seen.
    """
    studio = await session.get(Notification, notification_id)
    if studio is not None and studio.tenant_id == principal.tenant_id:
        if studio.read_at is None:
            studio.read_at = datetime.now(tz=UTC)
            await session.flush()
        return NotificationOut.model_validate(studio)

    # Not a studio notice of this tenant: try the person's own bell. RLS on
    # `user_notifications` restricts `session.get` to this person once the
    # context is set, so a row that is somebody else's comes back as None.
    await set_user_context(session, principal.user_id)
    person = await session.get(UserNotification, notification_id)
    if person is None or person.user_id != principal.user_id:
        # The same 404 whichever front it was not found on: «Notification» is the
        # resource the catalogue words this with, and using it here keeps that
        # noun in service now that the studio side no longer goes through
        # `get_tenant_owned_or_404`.
        raise NotFoundError("Notification", notification_id)
    if person.read_at is None:
        person.read_at = datetime.now(tz=UTC)
        await session.flush()
    return NotificationOut.model_validate(person)
