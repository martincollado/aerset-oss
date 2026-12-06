# SPDX-License-Identifier: AGPL-3.0-or-later
"""Clients: the production company's book (issue #46).

Tenant data. See the header of migration 0065 for why it is tenant data and not
author data, why the relationship with `projects` is 1:N and optional, and why
the name on the public portfolio needs TWO switches.

Three things about this file that are not visible in the SQL:

  - **The duplicate is refused by the INDEX, not by a check in Python.** This
    route translates the `UniqueViolation` into a 409 with a sentence that says
    what to do; the frontier is in the database because a prior query is not
    atomic and because the day a client arrives through an import that query will
    not be there. **And since review #164 there is ALSO a prior query, which is
    not the frontier but the ORDER**: without it, with the cap full, typing again
    a client one already has answered 402 —«mejora de plan»— instead of the 409
    that says «ábrelo». See `_refuse_if_already_there`.
  - **The CIF/NIF warns and NEVER blocks** (`aerset_domain/identity.py`). A
    check digit says that something does not add up, not WHAT does not add up,
    and whoever has the document in front of them knows more than the algorithm.
    The warning travels INSIDE the 200, like `TenantOut.operator_warnings`.
  - **The deletion is hard and the brake is explicit.** A client with projects
    hanging off it answers 409 saying how many, and unlinking them is a separate
    act (`?unlink=true`). An `ON DELETE SET NULL` applied as a matter of course
    would have left projects orphaned with nobody deciding anything; a `CASCADE`
    would have deleted the work in order to delete the record of whoever
    commissioned it.

## Who can (issue #186 audit)

**Any member.** A client is who one works with, not what the studio IS: whoever
prepares a shoot has to be able to enter one without waiting for anybody.
Deleting one is destructive and even so it is not an administration decision — it
is the same class of act as deleting a project or a shoot, and all of them are
bounded by the tenant and not by the role.

"""

import uuid
from datetime import datetime
from typing import NoReturn

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.refusals import ClientConflict, InvalidClient
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.tenancy import enforce_quota
from aerset_domain.enums import ProjectStatus
from aerset_domain.identity import check_nif
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import Client, Project

router = APIRouter(prefix="/clients", tags=["clients"])

#: The column widths of 0065, written here because Pydantic is what answers.
#: Without them the string travels all the way to PostgreSQL and comes back as
#: `StringDataRightTruncationError`, i.e. a **500** — the same bug
#: `test_portfolio_limits.py` pinned for the portfolio pieces.
NAME_MAX = 200
NIF_MAX = 30
CONTACT_MAX = 200
EMAIL_MAX = 255
TELEFONO_MAX = 30

#: The two unique indexes of 0065, and what to answer when they fire. The name
#: of the index is what gives the sentence: «ya existe» without saying by which
#: of the two things leaves somebody staring at a form that looks correct.
#: Each unique index of migration 0065 and the KEY of the sentence it produces.
#: It stopped being the sentence itself with issue #226: a refusal identified by
#: its Spanish prose is a refusal that cannot exist in two languages, so what is
#: written down here is the code and the words are looked up per reader.
_CLASHES = {
    "ux_clients_tenant_nombre": "client.duplicate_name",
    "ux_clients_tenant_nif": "client.duplicate_tax_id",
}


class ClientBase(BaseModel):
    """The shape of a client. No constraints: those belong to the direction."""

    name: str
    tax_id: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    address: str | None = None
    notes: str | None = None
    #: **Opt-in to name it on `/p/<slug>`, and by default NO.** A client's name
    #: can be confidential information of the production company. It is also
    #: required that the project is not marked as confidential.
    show_in_portfolio: bool = False


class ClientIn(ClientBase):
    """What is ACCEPTED. Strict, and only in this direction.

    `ClientOut` does NOT descend from here, and that is not lost symmetry:
    inheriting it is how a new constraint ended up re-validating rows already
    stored and taking down a tenant's whole portfolio over an old thumbnail. A
    new rule applies to what comes in, never to what is already written.
    """

    name: str = Field(min_length=1, max_length=NAME_MAX)
    tax_id: str | None = Field(default=None, max_length=NIF_MAX)
    contact_name: str | None = Field(default=None, max_length=CONTACT_MAX)
    contact_email: str | None = Field(default=None, max_length=EMAIL_MAX)
    contact_phone: str | None = Field(default=None, max_length=TELEFONO_MAX)


class ClientWarningOut(BaseModel):
    """A datum of the record that looks wrong, and what to look at.

    **It is not a validation error and never travels as one**: it comes out
    inside the 200 of the `POST` and of the `PATCH` that have just stored that
    very datum. See `identity.py` and `TenantOut.operator_warnings`, which is the
    same pattern.

    WIRE SEAM (issue #222): both KEYS stay in Spanish, for the same reason as
    `crew.py::WarningOut` — they are `OperatorWarningOut`'s, whose seam is
    written down in `CLAUDE.md`, and moving just one would leave the same fact
    with two names across three studio screens.
    """

    campo: str
    mensaje: str


class ClientOut(ClientBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    #: How many projects hang off this record. It is what turns an address book
    #: into a history, and it is also what has to be looked at before deleting.
    #: Derived, so it lives here and not in `ClientBase`.
    project_count: int = 0
    #: At most one per field. Empty when there is nothing to object to.
    warnings: list[ClientWarningOut] = []


class ClientProjectOut(BaseModel):
    """One job done for a client, as the sidebar under their record lists it.

    **Declared as a model in wave 70, and the payload did not move one byte.**
    The route answered `response_model=list[dict]`, so FastAPI published no schema
    at all for it: `openapi-typescript` emitted `unknown` on the phone, and
    `apps/web/src/lib/api.ts` carried a HAND-WRITTEN `ClientProject` interface —
    which is the `/modelos` shape exactly (`test_wire_field_names.py`): a type
    that is a copy of the wire cannot check the wire, it can only agree with
    whoever wrote it last.

    The six fields are the six keys the dict literal already built, in the same
    order and with the same names. `title` and not `name` on purpose: it is what
    the `projects` column is called (0001), and renaming it here would put a
    second word for one thing on a wire the portfolio already reads.

    `status` is typed as `ProjectStatus` rather than `str`, which is a REAL
    narrowing of what the schema promises and is safe in the one direction that
    matters: the column has no `CHECK` (0001 declares `String(20)`), so the
    vocabulary was only ever enforced in Python, by this same enum, on the way
    in. A row that somehow held something else would now be a 500 on the way out
    instead of a value no screen can paint — and `test_clients_projects.py` says
    so, because it is the kind of trade that has to be written down rather than
    discovered.
    """

    id: uuid.UUID
    title: str
    slug: str
    status: ProjectStatus
    #: Whether this piece may not name the client on `/p/<slug>`. Half the
    #: permission; the other half is `Client.show_in_portfolio`.
    client_confidential: bool
    created_at: datetime


def _warnings_of(row: Client) -> list[ClientWarningOut]:
    """What looks wrong in the record. It never prevents saving.

    Today only the tax identifier, which is the only thing with an algorithm. The
    email and the phone are form, and implying that we have *verified* a third
    party's contact details would be lying with our logo on it — the same
    frontier `identity.py` draws between what is checked and what is only looked
    at.
    """
    if not row.tax_id or not row.tax_id.strip():
        return []
    message = check_nif(row.tax_id)
    return [ClientWarningOut(campo="tax_id", mensaje=message)] if message else []


def _raise_the_clash(exc: IntegrityError, locale: Locale) -> NoReturn:
    """Turn the index's own refusal into the sentence its reader can read.

    **It RAISES instead of returning the exception**, which is the shape issue
    #226 needed rather than a preference: `test_error_codes.py` discovers a
    refusal by walking `raise` statements, so an exception built here and thrown
    by the caller would be a keyed refusal that no sweep can see — and a sweep
    that cannot see something is a sweep that will not notice when it loses its
    key.
    """
    detail = str(getattr(exc, "orig", exc))
    if "ux_clients_tenant_nombre" in detail:
        raise ClientConflict(
            refusal("client.duplicate_name", locale), code="client.duplicate_name"
        ) from exc
    if "ux_clients_tenant_nif" in detail:
        raise ClientConflict(
            refusal("client.duplicate_tax_id", locale), code="client.duplicate_tax_id"
        ) from exc
    # A clash that is neither of the two is not dressed up as a duplicate: the
    # generic sentence is used and the detail stays in the exception's log.
    raise ClientConflict(refusal("client.clash", locale), code="client.clash") from exc


#: The very folding of each unique index of 0065, written in SQL so that the
#: prior check and the index answer the same thing. A folding of our own in
#: Python would give a «no duplicate» that the index contradicts half a second
#: later, and then the 409 would go back to arriving behind the 402.
_SAME_NAME = "lower(btrim(name)) = lower(btrim(:name))"
_SAME_TAX_ID = (
    "tax_id IS NOT NULL AND btrim(tax_id) <> '' "
    "AND upper(replace(replace(replace(btrim(tax_id), ' ', ''), '-', ''), '.', '')) "
    "= upper(replace(replace(replace(btrim(:tax_id), ' ', ''), '-', ''), '.', ''))"
)


async def _refuse_if_already_there(
    session: DbSession, tenant_id: str, body: ClientIn, *, locale: Locale
) -> None:
    """The duplicate is checked BEFORE the cap. **Review #164, finding B3.**

    With the three FREE slots taken, typing again a client one ALREADY has
    answered **402 «mejora de plan»** instead of the 409 «ábrelo en vez de crear
    otro»: somebody who is not short of room but already has the record in front
    of them was asked for money. The diagnosis was false, which is what makes it
    expensive — the 402 sends them to `/precios` to solve something paying does
    not solve.

    **This does not replace the index and does not pretend to.** This module's
    header says a duplicate is refused by the index and not by a query, and that
    is still true: a prior query is **not atomic** —two tabs cross it and the
    index decides anyway— and the day a client arrives through an import it will
    not pass through here. What this query does is choose WHICH error gets told
    when the answer is known; the frontier is still the database, and
    `_raise_the_clash` still translates the clash that really happens. It is
    exactly #156's way out with the custom domain: the prior check as a courtesy,
    the index as the frontier.

    The order is the whole change: this first, `enforce_quota` after.
    """
    conditions = [_SAME_NAME]
    params: dict[str, object] = {"tenant": tenant_id, "name": body.name}
    if body.tax_id and body.tax_id.strip():
        conditions.append(_SAME_TAX_ID)
        params["tax_id"] = body.tax_id
    row = (
        await session.execute(
            text(
                "SELECT "
                + ", ".join(f"({c}) AS c{i}" for i, c in enumerate(conditions))
                + " FROM clients WHERE tenant_id = :tenant AND ("
                + " OR ".join(f"({c})" for c in conditions)
                + ") LIMIT 1"
            ),
            params,
        )
    ).first()
    if row is None:
        return
    # Which index would have fired, so the sentence is the SAME one the real
    # clash gives. The name wins when both match: it is what was just typed.
    # Two `raise`s and not `_CLASHES[index]` into one: the key has to be a
    # literal at the raise site (`test_error_codes.py`), because a key assembled
    # at runtime is not a key. Both are `SHARED_ON_PURPOSE` with the index's own
    # refusal — one condition told early instead of late, never two conditions.
    if row[0]:
        raise ClientConflict(refusal("client.duplicate_name", locale), code="client.duplicate_name")
    raise ClientConflict(refusal("client.duplicate_tax_id", locale), code="client.duplicate_tax_id")


async def clients_out(session: DbSession, tenant_id: str, rows: list[Client]) -> list[ClientOut]:
    """Adds `project_count` to each record with ONE query, not one per row.

    A list of thirty clients is thirty `COUNT`s if it is done in the loop. The
    `GROUP BY` costs the same with one record as with two hundred.
    """
    if not rows:
        return []
    cuentas = dict(
        (
            await session.execute(
                select(Project.client_id, func.count())
                .where(
                    Project.tenant_id == tenant_id,
                    Project.client_id.in_([r.id for r in rows]),
                )
                .group_by(Project.client_id)
            )
        ).all()
    )
    out = []
    for row in rows:
        item = ClientOut.model_validate(row)
        item.project_count = cuentas.get(row.id, 0)
        item.warnings = _warnings_of(row)
        out.append(item)
    return out


@router.get("", response_model=list[ClientOut])
async def list_clients(session: DbSession, principal: CurrentPrincipal) -> list[ClientOut]:
    rows = (
        (
            await session.execute(
                select(Client)
                .where(Client.tenant_id == principal.tenant_id)
                .order_by(func.lower(Client.name))
            )
        )
        .scalars()
        .all()
    )
    return await clients_out(session, principal.tenant_id, list(rows))


@router.post("", response_model=ClientOut, status_code=201)
async def create_client(
    body: ClientIn, session: DbSession, principal: CurrentPrincipal
) -> ClientOut:
    # The duplicate BEFORE the cap (review #164, B3): somebody who already has
    # the record is not asked for money. See `_refuse_if_already_there`.
    await _refuse_if_already_there(session, principal.tenant_id, body, locale=principal.locale)
    await enforce_quota(session, principal.tenant_id, "clients", locale=principal.locale)
    row = Client(tenant_id=principal.tenant_id, created_by=principal.user_id, **body.model_dump())
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        _raise_the_clash(exc, principal.locale)
    return (await clients_out(session, principal.tenant_id, [row]))[0]


@router.get("/{client_id}", response_model=ClientOut)
async def get_client(
    client_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ClientOut:
    row = await get_tenant_owned_or_404(session, Client, principal.tenant_id, client_id)
    return (await clients_out(session, principal.tenant_id, [row]))[0]


@router.patch("/{client_id}", response_model=ClientOut)
async def update_client(
    client_id: uuid.UUID, body: ClientIn, session: DbSession, principal: CurrentPrincipal
) -> ClientOut:
    row = await get_tenant_owned_or_404(session, Client, principal.tenant_id, client_id)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    try:
        await session.flush()
    except IntegrityError as exc:
        _raise_the_clash(exc, principal.locale)
    return (await clients_out(session, principal.tenant_id, [row]))[0]


@router.delete("/{client_id}", status_code=204)
async def delete_client(
    client_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    unlink: bool = False,
) -> None:
    """HARD delete, with the brake in front.

    The repository's written precedent is the hard delete (`app_delete_
    account()`, migration 0039) and there is no recycle bin on any other studio
    screen; inventing one here would give the word «borrar» two meanings.

    What is NOT inherited from that precedent is what happens to what hangs off
    it. A client with projects is not deleted without deciding:

      - by default, **409 saying how many there are**. The database prevents it
        anyway (`fk_projects_client`, `ON DELETE NO ACTION`), so this is the
        explanation of a brake that exists, not the brake;
      - with `unlink=true`, the projects are **unlinked** —`client_id` to
        `NULL`, which is the legitimate state of an in-house project— and the
        record goes. The work is never deleted in order to delete the record of
        whoever commissioned it.

    An `ON DELETE CASCADE` applied as a matter of course would have done the
    second thing without asking; a `SET NULL` would have left the projects
    orphaned with nobody deciding it. Here a person decides, and the screen tells
    them the number.
    """
    row = await get_tenant_owned_or_404(session, Client, principal.tenant_id, client_id)
    how_many = (
        await session.execute(
            select(func.count())
            .select_from(Project)
            .where(Project.tenant_id == principal.tenant_id, Project.client_id == client_id)
        )
    ).scalar_one()
    if how_many and not unlink:
        # Two codes and two `raise`s: Spanish agrees the noun and the participle
        # with the number inside the sentence, so one template can only be right
        # for one of the two — and the key has to be a literal here.
        if how_many == 1:
            raise ClientConflict(
                refusal("client.has_projects_one", principal.locale, name=row.name, count=how_many),
                code="client.has_projects_one",
            )
        raise ClientConflict(
            refusal("client.has_projects_many", principal.locale, name=row.name, count=how_many),
            code="client.has_projects_many",
        )
    if how_many:
        await session.execute(
            update(Project)
            .where(Project.tenant_id == principal.tenant_id, Project.client_id == client_id)
            .values(client_id=None)
        )
    await session.delete(row)


@router.get("/{client_id}/projects", response_model=list[ClientProjectOut])
async def list_client_projects(
    client_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[ClientProjectOut]:
    """All the work done for a client. It is the query that justifies the issue.

    It returns just enough to paint a list and link out —id, title, status, date
    and whether that piece is under NDA—, not the whole project: the storyline of
    fifteen projects in a sidebar is payload nobody is going to read there.

    **The `str()` and `.isoformat()` are gone and the JSON is the same** (wave
    70). They were there because a `dict` handed to FastAPI is serialised as it
    is, so a `UUID` and a `datetime` had to be turned into text by hand; with a
    model, Pydantic writes exactly the same two strings — and it writes them the
    way every other route in this API writes them, which a hand-rolled
    `isoformat()` was under no obligation to keep doing.
    """
    await get_tenant_owned_or_404(session, Client, principal.tenant_id, client_id)
    rows = (
        await session.execute(
            select(
                Project.id,
                Project.title,
                Project.slug,
                Project.status,
                Project.client_confidential,
                Project.created_at,
            )
            .where(Project.tenant_id == principal.tenant_id, Project.client_id == client_id)
            .order_by(Project.created_at.desc())
        )
    ).all()
    return [
        ClientProjectOut(
            id=f.id,
            title=f.title,
            slug=f.slug,
            status=ProjectStatus(f.status),
            client_confidential=f.client_confidential,
            created_at=f.created_at,
        )
        for f in rows
    ]


async def resolve_client(
    session: DbSession, tenant_id: str, client_id: uuid.UUID | None, *, locale: Locale
) -> None:
    """Checks that a `client_id` arriving in a body belongs to THIS tenant.

    It lives here and the project routes call it. The composite FK of 0065
    already makes writing the crossed row impossible, but it answers with an
    `IntegrityError` —a 500— and with a sentence from PostgreSQL. This is what
    turns that into a 422 somebody can read.
    """
    if client_id is None:
        return
    existing = (
        await session.execute(
            select(Client.id).where(Client.id == client_id, Client.tenant_id == tenant_id)
        )
    ).first()
    if existing is None:
        raise InvalidClient(
            refusal("client.not_in_your_book", locale), code="client.not_in_your_book"
        )
