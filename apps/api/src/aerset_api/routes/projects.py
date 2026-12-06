# SPDX-License-Identifier: AGPL-3.0-or-later
"""Projects: the studio's work, and what hangs off it.

A project groups shoots and —since #46— optionally points at a client. Ordinary
tenant data: RLS by `tenant_id`.

## Who can (issue #186 audit)

**Any member.** It is the day's work in its most literal form.
"""

import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from slugify import slugify
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.refusals import InvalidProject, ProjectConflict
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.routes.clients import ClientOut, clients_out, resolve_client
from aerset_api.tenancy import enforce_quota
from aerset_api.voice_notes import forget_voice_notes, voice_note_keys
from aerset_domain.enums import ProjectStatus
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import Client, Project

router = APIRouter(prefix="/projects", tags=["projects"])

#: The width of `projects.title` in 0001. Written here because Pydantic is what
#: answers: without this the string travels to PostgreSQL and comes back as a
#: 500.
TITLE_MAX = 200


class ProjectBase(BaseModel):
    """The shape of a project. No constraints: those belong to the direction."""

    title: str
    status: ProjectStatus = ProjectStatus.IDEA
    #: The client's record, or nothing. **Optional on purpose**: there are
    #: in-house projects, tests and speculative work, and forcing it to be filled
    #: in is the sure way to fill the book with «varios», «-» and «yo».
    client_id: uuid.UUID | None = None
    #: This work is under NDA: the client is not named on `/p/<slug>` even if
    #: the client's record allows naming them. Both switches fail closed; see
    #: migration 0065.
    client_confidential: bool = False
    logline: str | None = None
    storyline_md: str | None = None


class ProjectIn(ProjectBase):
    """What is ACCEPTED.

    **`client` is NOT here, and that absence is issue #46's migration.** The free
    text of before stops being written: whatever was already stored is kept and
    comes out in `ProjectOut`, but it does not grow. See `adopt_client`.
    """

    title: str = Field(min_length=1, max_length=TITLE_MAX)


class ProjectOut(ProjectBase):
    """What is RETURNED, and that is why it does NOT descend from `ProjectIn`.

    The rule has been paid for in this repository: inheriting the input model
    makes a new constraint apply to rows already stored, and one single old row
    takes down the whole list. A new rule applies to what comes in.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    created_at: datetime
    updated_at: datetime
    #: The free-text client from before 0065. **Output only.** It is here so the
    #: studio can show it and offer to turn it into a record; no route writes it
    #: any more. Measured on 2026-08-12: zero rows with a value in local, stg and
    #: production.
    client: str | None = None
    #: The name of the associated client, resolved so a list does not have to
    #: cross two requests. Derived, so it lives here and not in `ProjectBase`.
    client_name: str | None = None


async def _client_names(session: DbSession, tenant_id: str, rows: list[Project]) -> dict:
    """`client_id` → name, with ONE query for the whole list."""
    ids = {r.client_id for r in rows if r.client_id}
    if not ids:
        return {}
    return dict(
        (
            await session.execute(
                select(Client.id, Client.name).where(
                    Client.tenant_id == tenant_id, Client.id.in_(ids)
                )
            )
        ).all()
    )


async def _out(session: DbSession, tenant_id: str, rows: list[Project]) -> list[ProjectOut]:
    names = await _client_names(session, tenant_id, rows)
    out = []
    for row in rows:
        item = ProjectOut.model_validate(row)
        item.client_name = names.get(row.client_id)
        out.append(item)
    return out


@router.get("", response_model=list[ProjectOut])
async def list_projects(session: DbSession, principal: CurrentPrincipal) -> list[ProjectOut]:
    rows = (
        (
            await session.execute(
                select(Project)
                .where(Project.tenant_id == principal.tenant_id)
                .order_by(Project.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return await _out(session, principal.tenant_id, list(rows))


@router.post("", response_model=ProjectOut, status_code=201)
async def create_project(
    body: ProjectIn, session: DbSession, principal: CurrentPrincipal
) -> ProjectOut:
    await enforce_quota(session, principal.tenant_id, "projects", locale=principal.locale)
    await resolve_client(session, principal.tenant_id, body.client_id, locale=principal.locale)
    slug = slugify(body.title)
    if not slug:
        raise InvalidProject(
            refusal("project.title_has_no_slug", principal.locale, title=repr(body.title)),
            code="project.title_has_no_slug",
        )
    exists = await session.execute(
        select(Project.id).where(Project.tenant_id == principal.tenant_id, Project.slug == slug)
    )
    if exists.first():
        raise ProjectConflict(
            refusal("project.slug_taken", principal.locale, slug=repr(slug)),
            code="project.slug_taken",
        )
    project = Project(
        tenant_id=principal.tenant_id,
        slug=slug,
        created_by=principal.user_id,
        **body.model_dump(),
    )
    session.add(project)
    await session.flush()
    return (await _out(session, principal.tenant_id, [project]))[0]


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ProjectOut:
    row = await get_tenant_owned_or_404(session, Project, principal.tenant_id, project_id)
    return (await _out(session, principal.tenant_id, [row]))[0]


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: uuid.UUID, body: ProjectIn, session: DbSession, principal: CurrentPrincipal
) -> ProjectOut:
    project = await get_tenant_owned_or_404(session, Project, principal.tenant_id, project_id)
    await resolve_client(session, principal.tenant_id, body.client_id, locale=principal.locale)
    for key, value in body.model_dump().items():
        setattr(project, key, value)
    await session.flush()
    return (await _out(session, principal.tenant_id, [project]))[0]


@router.post("/{project_id}/adopt-client", response_model=ProjectOut)
async def adopt_client(
    project_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ProjectOut:
    """Turns a project's client IN TEXT into a record, and associates it.

    It is issue #46's migration done by a person instead of by an
    `INSERT ... SELECT DISTINCT` inside 0065. The decision and its measurement are
    in that migration's header: **zero rows with client text in local, stg and
    production on 2026-08-12**, so manufacturing a client for every distinct value
    would have migrated nothing — it would only have left written down a mechanism
    nobody has seen run, and with duplicates from spelling variants that somebody
    would have had to merge afterwards.

    Two things that are not obvious:

      - **If a record with that name already exists, it is REUSED.** The unique
        index folds case and spaces, so the search is done the way it refuses:
        two projects that said «Ayto. Santander» and «ayto. santander» end up in
        the same record, which is exactly the issue's point.
      - **The text is set to `NULL` on adoption.** Leaving it would mean having
        two places saying who the client is, and the day they differ there is no
        way of knowing which one rules.
    """
    project = await get_tenant_owned_or_404(session, Project, principal.tenant_id, project_id)
    detail = (project.client or "").strip()
    if not detail:
        raise InvalidProject(
            refusal("project.no_handwritten_client", principal.locale),
            code="project.no_handwritten_client",
        )
    if project.client_id is not None:
        raise ProjectConflict(
            refusal("project.client_already_linked", principal.locale),
            code="project.client_already_linked",
        )

    # The search is EXACTLY the way the unique index of 0065 refuses
    # (`lower(btrim(name))`), not with an `ilike`: a name with `%` or `_` inside
    # would turn the search into a pattern and adopt the wrong client.
    existente = (
        await session.execute(
            select(Client).where(
                Client.tenant_id == principal.tenant_id,
                func.lower(func.btrim(Client.name)) == detail.lower(),
            )
        )
    ).scalar_one_or_none()
    if existente is None:
        await enforce_quota(session, principal.tenant_id, "clients", locale=principal.locale)
        existente = Client(tenant_id=principal.tenant_id, name=detail, created_by=principal.user_id)
        session.add(existente)
        try:
            await session.flush()
        except IntegrityError as exc:  # pragma: no cover - race against another tab
            raise ProjectConflict(
                refusal("project.client_just_created", principal.locale),
                code="project.client_just_created",
            ) from exc

    project.client_id = existente.id
    project.client = None
    await session.flush()
    return (await _out(session, principal.tenant_id, [project]))[0]


@router.delete("/{project_id}", status_code=204)
async def delete_project(
    project_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    project = await get_tenant_owned_or_404(session, Project, principal.tenant_id, project_id)
    # Its shoots go by cascade, and with them the tower's voice notes (#372): their
    # OBJECTS are named now and deleted after the commit.
    keys = await voice_note_keys(session, principal.tenant_id, project_id=project_id)
    await session.delete(project)
    await session.commit()
    await forget_voice_notes(keys)


@router.get("/{project_id}/client", response_model=ClientOut | None)
async def project_client(
    project_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ClientOut | None:
    """The full record of a project's client, or `null`.

    It exists so the project's page can show the contact and the CIF without
    fetching the whole book and searching inside it.
    """
    project = await get_tenant_owned_or_404(session, Project, principal.tenant_id, project_id)
    if project.client_id is None:
        return None
    row = (
        await session.execute(
            select(Client).where(
                Client.id == project.client_id, Client.tenant_id == principal.tenant_id
            )
        )
    ).scalar_one_or_none()
    if row is None:  # pragma: no cover - the composite FK makes it impossible
        return None
    return (await clients_out(session, principal.tenant_id, [row]))[0]
