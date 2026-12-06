# SPDX-License-Identifier: AGPL-3.0-or-later
"""Attributing an account to the partner who brought it.

## Why this does not live in Better Auth's signup hook

It would be the natural place —«al crearse la cuenta, apúntale quién la trajo»—
and it cannot be done: `databaseHooks.user.create.after` receives the user and
**not the request**, so there is no way to read the cookie the code travels in.

So attribution happens on the first authenticated request, which is when the two
things exist at once: the session and the cookie. It has an advantage the hook
would not have — it can be retried. A transient database failure in the hook
would have lost the attribution for ever and in silence; here, the cookie is
still there on the next request.

## The code survives the trip through Google

Whoever arrives via `?ref=CODIGO` leaves the site to authenticate and comes back
through another URL, so the parameter is lost. The cookie is not: it is
first-party and `SameSite=Lax` travels on a top-level navigation, which is
exactly what the OAuth return does. `Strict` would have blocked it right there.

## A person is attributed ONCE

And it is the unique index that guarantees that, not this code. Without it, a
second link from another partner would rewrite who is owed the customer and the
last one to touch it would take somebody else's credit.

## Who can (issue #186 audit)

**Any member, and it has to be explained because it borders on money.** The
attribution is not requested by a screen: the middleware runs it on the first
request of every session carrying the `ae_ref` cookie (see `middleware.ts`), so
a gate by role would turn it into a 403 the web retries on every request for
ever. And what it writes is a fact about the PERSON who arrived —one row per
account, with a unique index—, not a change to what the studio pays: nobody is
billed differently because of this.

**What did stop being inert with #60 and was not fixed by a role:**
`app_attribution_for_customer()` (0048) matches on `t.tenant_id = ts.tenant_id`
and closed with `LIMIT 1` **and no `ORDER BY`**. With a single person per tenant
there was at most one row; with two members each arriving through a different
partner's link there are two, and **who gets paid the commission was decided by
the execution plan**. It was a business decision plus a migration, and it was
left as a finding of this audit.

**Decided and closed on 2026-08-12 (issue #198, migration 0078): the FIRST one
counts, i.e. whoever brought the account** (`ORDER BY t.landed_at, t.id`). It is
the same rule the `ON CONFLICT DO NOTHING` down below carries in writing for a
PERSON —«el primero que la trajo se la queda»—, now for the tenant as well;
paying «la última» would be that same rule backwards in the same table. The
whole reasoning, including why it is not split, is in 0078's header.

`partners/me` and the placements trim themselves through the agreement's RLS,
which is the partner organization's and not this studio's.

"""

import uuid

import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api.auth import CurrentPrincipal
from aerset_api.community.context import set_user_context
from aerset_api.deps import DbSession
from aerset_domain.partners import clean_code

router = APIRouter(prefix="/partners", tags=["partners"])
log = structlog.get_logger()


class AttributionIn(BaseModel):
    code: str


class AttributionOut(BaseModel):
    #: Whether this call has left the attribution written — now or earlier.
    attributed: bool
    #: Whether the cookie is of no further use and the caller should delete it.
    #: It is `True` even when nothing IS attributed: a made-up code or a
    #: self-referral attempt will not get better by retrying, and a cookie that
    #: is retried on every request is a database query on every request.
    done: bool


@router.post("/attribution", response_model=AttributionOut)
async def attribute(
    session: DbSession, principal: CurrentPrincipal, body: AttributionIn
) -> AttributionOut:
    """Points this account at the code's agreement, if it applies.

    It returns `done` on every final outcome so the web knows when to stop
    trying. Only a real failure —which does not reach here, it goes out as a
    500— justifies keeping the cookie.
    """
    code = clean_code(body.code)
    if code is None:
        # Junk in the cookie. It is neither looked up nor logged as an incident:
        # it comes from a URL anybody can write.
        return AttributionOut(attributed=False, done=True)

    await set_user_context(session, principal.user_id)

    # Through the function: `partner_agreements` has carried RLS by organization
    # since 0049, and resolving a `?ref=` means reading SOMEBODY ELSE'S
    # agreement under the context of whoever has just signed up. A direct query
    # would return zero rows and no attribution, with no error — the same silent
    # failure that already cost 0048.
    agreement = (
        (
            await session.execute(
                text("""
                SELECT agreement_id::text AS id, organization_id, status
                  FROM app_agreement_by_code(:code)
                """),
                {"code": code},
            )
        )
        .mappings()
        .first()
    )
    if agreement is None:
        return AttributionOut(attributed=False, done=True)

    if agreement["status"] != "active":
        # An agreement that is not active, or is paused, attributes NOTHING.
        # That is what allows a code to be prepared and handed out before
        # signing without it starting to generate debt.
        log.info("attribution_agreement_inactive", code=code, status=agreement["status"])
        return AttributionOut(attributed=False, done=True)

    # Self-referral: whoever belongs to the partner's organization cannot
    # attribute themselves. It is the cheapest fraud there is here —signing up
    # with another e-mail through your own link— and although the human review
    # of the queue is the real defence, the trivial case is stopped here.
    self_referral = (
        await session.execute(
            text("""
            SELECT 1 FROM member
             WHERE "userId" = :u AND "organizationId" = :org
            """),
            {"u": principal.user_id, "org": agreement["organization_id"]},
        )
    ).first()
    if self_referral is not None:
        log.warning("attribution_self_referral", code=code, user=principal.user_id)
        return AttributionOut(attributed=False, done=True)

    # `ON CONFLICT DO NOTHING` against the per-user unique index: if it was
    # already attributed —to this agreement or another— this does nothing and it
    # is not an error. The first one who brought it keeps it.
    escrita = (
        await session.execute(
            text("""
            INSERT INTO partner_attributions (agreement_id, user_id, tenant_id, landed_at)
            VALUES (CAST(:ag AS uuid), :u, :t, now())
            ON CONFLICT DO NOTHING
            RETURNING id
            """),
            {"ag": agreement["id"], "u": principal.user_id, "t": principal.tenant_id},
        )
    ).first()
    await session.commit()

    if escrita is not None:
        log.info("attribution_created", code=code, user=principal.user_id)
    return AttributionOut(attributed=True, done=True)


class MyPartner(BaseModel):
    """What a partner sees of themselves.

    No `billing`: those are THEIR data, but the application role cannot read
    them (0046) and opening it up to paint them here would undo exactly what
    that migration closed. If they ever need editing, it goes through a function
    with a door of its own, not by widening the privilege.
    """

    name: str
    direction: str
    code: str
    rate: float
    status: str
    surfaces: list[str]
    #: How many people their link has brought in.
    attributed: int
    #: Accrued and not yet collected/paid, in cents.
    pending_cents: int
    #: Already settled, in cents.
    settled_cents: int


@router.get("/me", response_model=list[MyPartner])
async def my_partner(session: DbSession, principal: CurrentPrincipal) -> list[MyPartner]:
    """MY organization's agreements.

    The list is trimmed by RLS (`organization_id = app_current_tenant()`), not
    by a `WHERE` written here. Writing it anyway would be honest, but what makes
    this defensible is that the policy enforces it even if this code gets it
    wrong.
    """
    rows = (
        (
            await session.execute(
                text("""
                SELECT o.name, a.direction, a.code, a.rate, a.status, a.surfaces,
                       (SELECT count(*) FROM partner_attributions t
                         WHERE t.agreement_id = a.id) AS attributed,
                       (SELECT coalesce(sum(s.amount_cents), 0) FROM partner_settlements s
                         WHERE s.agreement_id = a.id AND s.status IN ('accrued','approved'))
                           AS pending_cents,
                       (SELECT coalesce(sum(s.amount_cents), 0) FROM partner_settlements s
                         WHERE s.agreement_id = a.id AND s.status = 'paid') AS settled_cents
                  FROM partner_agreements a
                  JOIN organization o ON o.id = a.organization_id
                 ORDER BY a.created_at DESC
                """)
            )
        )
        .mappings()
        .all()
    )
    return [MyPartner(**{**f, "rate": float(f["rate"])}) for f in rows]


async def accrue_for_invoice(session, invoice: dict) -> int:
    """Accrues the commission of a PAID invoice. Returns how many it wrote.

    ## On the base, never on the total

    `total_excluding_tax` and not `amount_paid`. The VAT is not ours: it is
    collected and handed over whole, so sharing commission on it would mean
    paying a percentage of a tax out of our own pocket. The rule lives in the
    domain; what is chosen here is the right Stripe field, which is where it
    would break.

    ## `outbound` only

    An invoice of ours to a customer can only generate commission towards
    whoever brought us that customer. The `inbound` side —what a partner pays us
    for showing their offer— accrues with its own sale, which does not come
    through here.
    """
    from decimal import Decimal

    from aerset_domain.partners import commission_for

    customer = invoice.get("customer")
    if isinstance(customer, dict):
        customer = customer.get("id")
    if not customer:
        return 0

    # Through the function and NOT through a direct query:
    # `partner_attributions` has carried RLS by user since 0046 and there is no
    # user here —Stripe is what triggers this—, so an ordinary query returns zero
    # rows and accrues nothing, without a single error. It already happened. The
    # function is SECURITY DEFINER and exposes ONE concrete question instead of
    # opening the table.
    row = (
        (
            await session.execute(
                text("""
                SELECT attribution_id::text AS attribution_id,
                       agreement_id::text AS agreement_id,
                       rate,
                       already_accrued AS ya_devengadas
                  FROM app_attribution_for_customer(:cus)
                """),
                {"cus": customer},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return 0

    base = invoice.get("total_excluding_tax")
    if base is None:
        # Without that field it does NOT fall back to `total`: that would be
        # sharing on the VAT with nobody noticing. It is logged and nothing is
        # accrued; a missing commission gets claimed, an excess one has to be
        # asked back.
        log.error("accrual_without_base", invoice=invoice.get("id"), customer=customer)
        return 0

    commission = commission_for(
        base_cents=int(base),
        rate=Decimal(str(row["rate"])),
        months_already_paid=int(row["ya_devengadas"]),
    )
    if commission is None:
        return 0

    escritas = (
        await session.execute(
            text("""
            SELECT app_settle_commission(
                CAST(:ag AS uuid), :ref, :base, :rate, :amount, CAST(:att AS uuid), :cur)
            """),
            {
                "ag": row["agreement_id"],
                "ref": invoice.get("id"),
                "base": commission.base_cents,
                "rate": commission.rate,
                "amount": commission.amount_cents,
                "att": row["attribution_id"],
                "cur": invoice.get("currency") or "eur",
            },
        )
    ).scalar_one()

    if escritas:
        log.info(
            "commission_accrued",
            agreement=row["agreement_id"],
            invoice=invoice.get("id"),
            amount_cents=commission.amount_cents,
        )
    return int(escritas)


async def reverse_for_charge(session, external_ref: str, reason: str) -> int:
    """Undoes what was accrued for a refunded or disputed invoice."""
    afectadas = (
        await session.execute(
            text("SELECT app_reverse_commission(:ref, :reason)"),
            {"ref": external_ref, "reason": reason},
        )
    ).scalar_one()
    if afectadas:
        log.warning("commission_reversed", external_ref=external_ref, rows=afectadas, why=reason)
    return int(afectadas)


class Placement(BaseModel):
    """A sponsored offer, ready to paint.

    `sponsored` is neither optional nor configurable: it always travels and the
    web always renders it. It is half of what makes it defensible to show this
    inside a product that also says which paperwork is compulsory.
    """

    id: str
    title: str
    body: str | None
    cta: str
    url: str
    partner: str
    sponsored: bool = True


@router.get("/placements/{surface}", response_model=list[Placement])
async def placements(
    session: DbSession, principal: CurrentPrincipal, surface: str
) -> list[Placement]:
    """What may be shown on a surface, or nothing.

    ## The domain is asked BEFORE the database

    The database has its own `CHECK` against the forbidden surfaces, and it is
    still checked here: the `CHECK` protects against a write, and this protects
    against a READ with a made-up surface in the URL. Without it,
    `/placements/permisos` would return an empty list —right by accident,
    because there are no rows— and the day somebody loads data by another route
    it would start returning ads.

    ## The query goes through a function

    `partner_placements` carries RLS by organization, which is right so that a
    partner sees their own — and here whoever is looking is an ordinary
    customer. Same shape as resolving a code: a function that answers ONE
    question.
    """
    from aerset_domain.partners import is_sponsorable

    if not is_sponsorable(surface):
        # Not a 404: the surface may well exist in the product. What does not
        # exist is advertising on it, and saying so with an empty list is the
        # honest answer.
        return []

    rows = (
        (
            await session.execute(
                text("""
                SELECT placement_id::text AS id, title, body, cta, url,
                       partner_name AS partner
                  FROM app_placements_for_surface(:s)
                """),
                {"s": surface},
            )
        )
        .mappings()
        .all()
    )

    if rows:
        # One impression per placement per day, aggregated. See migration 0050's
        # header: the question being asked is «cuántos lo vieron este mes», and
        # storing one event per view would be millions of rows to answer it just
        # the same.
        await session.execute(
            text("SELECT app_count_placement_impressions(CAST(:ids AS uuid[]))"),
            {"ids": [f["id"] for f in rows]},
        )
        await session.commit()

    return [Placement(**f) for f in rows]


@router.post("/placements/{placement_id}/click", status_code=204)
async def placement_click(
    session: DbSession, principal: CurrentPrincipal, placement_id: uuid.UUID
) -> None:
    """Records a click. It does not redirect, and it does not complain.

    ## It does not redirect

    Redirecting from here would turn the endpoint into an open redirector: with
    the destination URL outside our control, anybody could use our domain to
    send people wherever they liked. The link points at the real destination and
    this only counts, with `sendBeacon` — the same pattern as the map loads.

    ## An id that does not exist is NOT an error

    The browser calls it and gets whatever is in the DOM, so an old id —a
    placement withdrawn while somebody had the page open— is normal. The first
    version answered **500** in that case, and another 500 for an id that was
    not even a uuid: anybody could fill the error log in a loop, and the real
    500s would have been lost among them.

    The `uuid.UUID` type makes junk come out as a 422 instead of blowing up the
    `CAST`, and the function returns zero for an unknown id instead of violating
    the foreign key.
    """
    # Through the function and not bare: `partner_placements` carries RLS by
    # organization, and whoever clicks is an ordinary customer — the placement's
    # row is not theirs. A direct query does not see it, counts nothing and
    # returns 204 all the same. It happened, and it was masked by the
    # `WHERE EXISTS` that had been put in to avoid a 500.
    await session.execute(
        text("SELECT app_count_placement_click(:id)"),
        {"id": placement_id},
    )
    await session.commit()
