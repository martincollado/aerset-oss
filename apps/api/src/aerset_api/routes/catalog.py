# SPDX-License-Identifier: AGPL-3.0-or-later
"""Platform reference catalogs (not tenant data).

The equipment-model catalog powers the inventory form's "pick a model" autofill:
model → weight (+ EASA class for drones), from manufacturer specs. For drones it
also carries the deterministic open-category profile (what you can do in city vs
countryside and what you need), computed from weight + class. Read-only; the app
role has SELECT only on the table and there is no write path here.

## Who can (issue #186 audit)

**Any member.** The catalogue is shared reference data —nobody is charged for it
and it belongs to nobody— and picking a model while registering a piece of kit is
everyday work. Proposals belong to their AUTHOR (`catalog_proposals`, RLS by
`app_current_user()` since 0044) and pay points to whoever writes them, so the
role inside the studio says nothing about them: `proposals/me` returns those of
whoever is asking and not the tenant's.

"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, NoReturn

import structlog
from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, field_serializer, field_validator
from sqlalchemy import ColumnElement, Select, case, func, literal_column, select, text
from sqlalchemy.exc import IntegrityError

from aerset_api.auth import CurrentPrincipal
from aerset_api.community.context import set_user_context
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.refusals import CatalogConflict, CatalogNotFound, StoredFileMissing
from aerset_api.routes._helpers import wind_as_number
from aerset_domain.catalog import InvalidProposal, clean_proposal
from aerset_domain.catalog_models3d import effective_yaw
from aerset_domain.catalogue_shelves import COMBINING_MARKS, SHELF_ORDER, search_words
from aerset_domain.enums import DRONE_CATEGORIES, EquipmentCategory
from aerset_domain.errors import ValidationFailed
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.permits.open_category import open_category_profile
from aerset_domain.persistence.models import EquipmentModel
from aerset_domain.persistence.storage import ObjetoAusente, get_storage

router = APIRouter(prefix="/equipment-models", tags=["catalog"])
log = structlog.get_logger()

_DRONE_CATEGORY_VALUES = {c.value for c in DRONE_CATEGORIES}


class OpenCategoryOut(BaseModel):
    summary: str
    subcategories: list[str]
    city: str
    field: str
    requirements: list[str]


class EquipmentModelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    brand: str
    model: str
    category: EquipmentCategory
    weight_g: int
    eas_class: str | None
    has_camera: bool
    source_url: str | None
    reviewed_at: date | None
    # Manufacturer operating limits, so picking a model fills them in and the
    # weather verdict can speak about this aircraft. NULL = not published by the
    # maker, never "no limit". `max_wind_ms` is WIND RESISTANCE, not top speed.
    max_wind_ms: Decimal | None = None
    temp_min_c: int | None = None
    temp_max_c: int | None = None
    ip_rating: str | None = None
    # --- For the ficha, not for the engine ------------------------------------
    # The permit does not care about the release year; whoever is looking at
    # which drone to use does. `has_image` and not the path: the object is served
    # through `/{id}/image`, and publishing the bucket key adds nothing and leaks
    # its internal structure.
    max_speed_ms: int | None = None
    year_released: int | None = None
    flight_time_min: int | None = None
    has_image: bool = False
    # The 3D model (issue #273). `has_model` and not the path, for the reason
    # `has_image` gives. The three credit fields ride beside it when the model
    # is somebody else's work under an attribution licence — a screen prints
    # them when they are there — and are all NULL for the owner's own work
    # (amended 2026-09-19). `model_yaw_deg` is the quarter turn the viewer
    # applies so the file's nose points to +Z: what a person chose in the
    # panel, else what the worker measured on the file, else 0 — resolved here
    # so no client has to know there are two columns (`effective_yaw`).
    has_model: bool = False
    # The derivative's VERSION (2026-09-21): the token of the served key, so a
    # client can put it in the model's URL. Measured in stg the day the worker
    # re-processed the Mini 3 Pro without joining its meshes: the web's proxy
    # sends the file `immutable` for a year under an address that only names
    # the model, so every browser that had loaded the old derivative kept it
    # — the propellers stayed still after the fix that made them spin. The
    # bytes change when the key changes, and the address has to change with
    # them. Never the path itself: `has_image` says why.
    model_version: str | None = None
    model_author: str | None = None
    model_licence: str | None = None
    model_source_url: str | None = None
    model_yaw_deg: int = 0
    # Only for drones; None for cameras/gimbals.
    open_category: OpenCategoryOut | None = None

    @field_validator("model_yaw_deg", mode="before")
    @classmethod
    def _yaw_unchosen_is_zero(cls, v: int | None) -> int:
        # The ORM column is nullable (NULL = nobody chose); `_to_out` writes the
        # resolved turn right after validation, so this only keeps the model
        # buildable from the row.
        return 0 if v is None else v

    # A `Decimal` travels as a STRING unless somebody says otherwise, and
    # `api.ts` promises a number: see `wind_as_number` (review #166, B2).
    @field_serializer("max_wind_ms", when_used="json")
    def _wind(self, v: Decimal | None) -> float | None:
        return wind_as_number(v)


def _version_of(model_path: str | None) -> str | None:
    """The token of a served derivative's key, `web-<token>.glb` → `<token>`."""
    if not model_path:
        return None
    name = model_path.rsplit("/", 1)[-1]
    return name.removeprefix("web-").removesuffix(".glb") or None


def _to_out(m: EquipmentModel) -> EquipmentModelOut:
    out = EquipmentModelOut.model_validate(m)
    out.has_image = bool(m.image_path)
    # `ready` alone: migration 0134 makes it imply a derivative and a credit.
    out.has_model = m.model_status == "ready"
    if not out.has_model:
        out.model_author = out.model_licence = out.model_source_url = None
    else:
        out.model_version = _version_of(m.model_path)
    out.model_yaw_deg = effective_yaw(m.model_yaw_deg, m.model_yaw_auto_deg)
    if m.category in _DRONE_CATEGORY_VALUES:
        profile = open_category_profile(m.weight_g, m.eas_class, has_camera=m.has_camera)
        if profile is not None:
            out.open_category = OpenCategoryOut(
                summary=profile.summary,
                subcategories=profile.subcategories,
                city=profile.city,
                field=profile.field,
                requirements=profile.requirements,
            )
    return out


@router.get("", response_model=list[EquipmentModelOut])
async def list_equipment_models(
    session: DbSession, principal: CurrentPrincipal
) -> list[EquipmentModelOut]:
    # Reference data — same for every tenant. Behind auth only because it is a
    # studio feature, not because the rows are tenant-scoped.
    rows = await session.execute(
        select(EquipmentModel).order_by(EquipmentModel.sort, EquipmentModel.model)
    )
    return [_to_out(m) for m in rows.scalars()]


#: How many cards one page may ask for. The studio asks for 24 (`lib/pagination.ts`
#: says why); the ceiling only stops a caller turning the page into the whole
#: list again through the back door.
MAX_PAGE_SIZE = 100


class EquipmentModelsPageOut(BaseModel):
    """One page of the catalogue, with what the screen draws AROUND the page.

    `total` counts every row that matches ALL the filters, so «N resultados ·
    página X de Y» comes from it. `shelf_counts` counts the rows that match the
    search and the brand on EACH shelf — the shelf filter left out on purpose, so
    a chip says how many you would see if you pressed it — and a shelf with none
    is simply absent. `brands` is every brand in the catalogue, filters ignored:
    it is the brand picker, and a picker that shrank to the current result could
    never widen it again.
    """

    items: list[EquipmentModelOut]
    total: int
    limit: int
    offset: int
    shelf_counts: dict[EquipmentCategory, int]
    brands: list[str]


def _folded_name() -> ColumnElement[str]:
    """`fold()` of «brand model», computed by PostgreSQL (see `catalogue_shelves`)."""
    return func.lower(
        func.regexp_replace(
            func.normalize(
                EquipmentModel.brand + " " + EquipmentModel.model, literal_column("NFD")
            ),
            COMBINING_MARKS,
            "",
            "g",
        )
    )


def catalogue_order() -> tuple[ColumnElement, ...]:
    """Shelf, brand, model and `id` LAST — the page's order, named so a test can read it."""
    shelf_rank = case(
        {c.value: i for i, c in enumerate(SHELF_ORDER)},
        value=EquipmentModel.category,
        else_=len(SHELF_ORDER),
    )
    return (shelf_rank, EquipmentModel.brand, EquipmentModel.model, EquipmentModel.id)


@router.get("/page", response_model=EquipmentModelsPageOut)
async def page_of_equipment_models(
    session: DbSession,
    principal: CurrentPrincipal,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 24,
    offset: Annotated[int, Query(ge=0)] = 0,
    category: EquipmentCategory | None = None,
    brand: Annotated[str | None, Query(max_length=100)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> EquipmentModelsPageOut:
    """A PAGE of the catalogue, filtered and ordered HERE (issue #298).

    ## Why a path of its own and not `?limit=` on the list

    `GET /v1/equipment-models` stays the WHOLE list, unchanged, because four
    readers need exactly that: the model page and the add flow
    (`suggestComponents` ranks against every component), the inventory form's
    model picker, the flight analysis and replay, and the phone's catalogue —
    a shipped binary that cannot move in lockstep with this file. Growing
    optional parameters there would have meant either an envelope that breaks
    all of them or a total hidden in a header the typed clients cannot see.

    ## The order, and its tiebreak

    Shelf (`SHELF_ORDER`), then brand, then model, then `id`. Today the first three
    are already a total order, and only because of `UNIQUE (brand, model)`; `id`
    is the belt for the day that index moves, because a slice of an order with
    ties is a slice of whatever the plan returns — a card seen on page 1 and again
    on page 2, and one never seen, with nothing red. It is the tiebreak this
    repository writes everywhere (`created_at, id`); there is no time to order by
    here, so `id` goes last on its own.

    ## A page past the end is an empty page, not an error

    `offset` beyond `total` answers `items: []` with the real `total`, so the
    screen can send the person to the last page that exists instead of guessing.
    """
    words = search_words(q)
    brand = (brand or "").strip() or None
    name = _folded_name()

    def narrowed(stmt: Select, *, with_shelf: bool) -> Select:
        for word in words:
            stmt = stmt.where(name.contains(word, autoescape=True))
        if brand:
            stmt = stmt.where(EquipmentModel.brand == brand)
        if with_shelf and category is not None:
            stmt = stmt.where(EquipmentModel.category == category.value)
        return stmt

    rows = await session.execute(
        narrowed(select(EquipmentModel), with_shelf=True)
        .order_by(*catalogue_order())
        .limit(limit)
        .offset(offset)
    )
    total = (
        await session.execute(
            narrowed(select(func.count()).select_from(EquipmentModel), with_shelf=True)
        )
    ).scalar_one()
    by_shelf = await session.execute(
        narrowed(
            select(EquipmentModel.category, func.count()).group_by(EquipmentModel.category),
            with_shelf=False,
        )
    )
    brands = await session.execute(
        select(EquipmentModel.brand).distinct().order_by(EquipmentModel.brand)
    )
    return EquipmentModelsPageOut(
        items=[_to_out(m) for m in rows.scalars()],
        total=total,
        limit=limit,
        offset=offset,
        shelf_counts={EquipmentCategory(c): n for c, n in by_shelf.all()},
        brands=list(brands.scalars()),
    )


def _is_missing_object(exc: Exception) -> bool:
    """Does this storage failure mean «that key is not there»?

    The translation belongs at the store's frontier and **never inside an
    `except Exception`**: a 403 or a bucket falling over, answered as «no photo»,
    is a reassurance that invites exactly what fixes nothing —uploading it
    again— and it hides an outage. It is the rule
    `backoffice-api/storage.py` (`ObjetoAusente`) and `corpus/store.py`
    (`CorpusFileMissing`/`CorpusFileDenied`) already write down; here the SHAPE is
    checked rather than either of them imported, because this API does not depend
    on those modules.

    Google's exceptions are imported INSIDE: the local backend has to keep
    working in an environment that does not install `google-cloud-storage`.
    """
    # Since 2026-08-14 the store itself translates, so this is the answer in
    # every environment and the two clauses below are the belt for a backend
    # that has not been through that frontier. Without this line the ghost of a
    # catalog photo would have gone back to being a 500, silently: `ObjetoAusente`
    # is a `LookupError` and none of the shapes below match it.
    if isinstance(exc, ObjetoAusente):
        return True
    if isinstance(exc, FileNotFoundError):
        return True
    try:
        from google.api_core import exceptions as gcs_errors
    except ImportError:  # pragma: no cover - only where the package is absent
        return False
    return isinstance(exc, gcs_errors.NotFound)


def _no_such_model(locale: Locale) -> NoReturn:
    """The one 404 for a model id the catalogue does not have (image and 3D alike)."""
    raise CatalogNotFound(refusal("catalog.no_such_model", locale), code="catalog.no_such_model")


@router.get("/{model_id}/image")
async def equipment_model_image(
    session: DbSession, principal: CurrentPrincipal, model_id: uuid.UUID
) -> Response:
    """A model's photo.

    Served from here and not with a public bucket URL. Not because a product
    photo is confidential —it is not— but because the bucket is private, and
    opening it, or signing URLs, are decisions taken once that then reach
    everything stored there. An authenticated proxy costs ten lines.

    Cacheable for ever: the object key changes on every upload, so the content of
    a given URL never changes.

    ## Three ways of having no photo, and all three are 404 (review #166, B1)

    It is issue #129's decision, which lived only in the back office: here a row
    with an `image_path` whose object was missing blew up with an unhandled
    `FileNotFoundError`, i.e. **500, `text/plain`, 21 bytes**. A 500 says «I am
    broken» and this is not broken — the ficha exists and the photo does not.

    And the three messages are different because they name different problems.
    There used to be a single one and **it was on the wrong case**: a
    non-existent id answered «Ese modelo no tiene foto», which is the sentence
    for the normal state of nearly the whole catalogue.

    - **The model does not exist** — a wrong address.
    - **This model has no photo** — 38 of the 69 fichas. Not logged: a warning
      that fires every time somebody filters the catalogue is one nobody reads.
    - **The photo is not where the ficha says** — a ghost, and this one IS
      logged, with the SAME word as the worker's sweep and as the back office
      (`catalog_image_ghost`), so both halves of the system can be searched with
      a single term.

    What stays a 500 is what really is a 500: if the store does not answer,
    `_is_missing_object` says no and the error goes up.
    """
    model = await session.get(EquipmentModel, model_id)
    if model is None:
        _no_such_model(principal.locale)
    if not model.image_path:
        raise CatalogNotFound(
            refusal("catalog.no_photo", principal.locale), code="catalog.no_photo"
        )

    settings = get_settings()
    storage = get_storage(
        settings.storage_backend,
        # Each backend with ITS own place, which is what was missing: the
        # CATALOGUE bucket and the CATALOGUE directory. With the documents one
        # here, locally the photos were looked for where they never were.
        local_dir=settings.catalog_local_dir,
        gcs_bucket=settings.catalog_bucket or None,
    )
    try:
        data = await storage.get(model.image_path)
    except Exception as exc:
        if not _is_missing_object(exc):
            raise
        log.error("catalog_image_ghost", model=str(model_id), key=model.image_path)
        raise StoredFileMissing(
            refusal("stored_file.catalog_photo_missing", principal.locale),
            code="stored_file.catalog_photo_missing",
        ) from exc
    suffix = model.image_path.rsplit(".", 1)[-1].lower()
    media = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(suffix, "image/png")
    return Response(
        content=data,
        media_type=media,
        headers={"cache-control": "public, max-age=31536000, immutable"},
    )


@router.get("/{model_id}/model")
async def equipment_model_3d(
    session: DbSession, principal: CurrentPrincipal, model_id: uuid.UUID
) -> Response:
    """A model's 3D DERIVATIVE — the file the worker optimised, never the source.

    Same shape as `/image` and for the same reasons: an authenticated proxy in
    front of a private bucket, immutable for ever because the key carries a
    token that changes on every upload. Three 404s with three sentences: no such
    model, no model on this one (the normal state), and a ghost — a row saying
    `ready` over an object that is not there — which is the one that logs, with
    the sweep's word (`catalog_model_ghost`).

    Only `ready` is served. A `queued` or `failed` row answers the second 404:
    the product has nothing to draw yet, and the panel is where that state is
    read.
    """
    model = await session.get(EquipmentModel, model_id)
    if model is None:
        _no_such_model(principal.locale)
    if model.model_status != "ready" or not model.model_path:
        raise CatalogNotFound(
            refusal("catalog.no_3d_model", principal.locale), code="catalog.no_3d_model"
        )

    settings = get_settings()
    storage = get_storage(
        settings.storage_backend,
        local_dir=settings.catalog_local_dir,
        gcs_bucket=settings.catalog_bucket or None,
    )
    try:
        data = await storage.get(model.model_path)
    except Exception as exc:
        if not _is_missing_object(exc):
            raise
        log.error("catalog_model_ghost", model=str(model_id), key=model.model_path)
        raise StoredFileMissing(
            refusal("stored_file.catalog_model_missing", principal.locale),
            code="stored_file.catalog_model_missing",
        ) from exc
    return Response(
        content=data,
        media_type="model/gltf-binary",
        headers={"cache-control": "public, max-age=31536000, immutable"},
    )


# ──────────────────────────────────────────────────── community proposals ──
# We maintain the catalogue ourselves and that is why it lags: a drone comes out
# and whoever owns it cannot register it with its own figures until somebody
# seeds it. What is missing is not information —whoever flies that aircraft has
# it— it is somewhere to put it.
#
# Here you can ONLY submit and consult your own. Approving lives in the panel,
# under the owner role, and the database enforces it: the application role has no
# UPDATE on `catalog_proposals` (migration 0044). Approving is what puts a row
# into the catalogue the permit engine reads, and that cannot end up depending on
# no endpoint here ever having a bug.


class ProposalIn(BaseModel):
    brand: str
    model: str
    category: str
    weight_g: int | None = None
    eas_class: str | None = None
    has_camera: bool = False
    max_speed_ms: int | None = None
    flight_time_min: int | None = None
    year_released: int | None = None
    source_url: str | None = None
    notes: str | None = None


class ProposalOut(BaseModel):
    id: uuid.UUID
    brand: str
    model: str
    category: str
    weight_g: int
    eas_class: str | None
    status: str
    review_note: str | None
    created_at: datetime
    reviewed_at: datetime | None


@router.post("/proposals", response_model=ProposalOut, status_code=201)
async def propose_model(
    session: DbSession, principal: CurrentPrincipal, body: ProposalIn
) -> ProposalOut:
    """Propose a model that is missing.

    Whether it is already in the catalogue is checked first, and that check is
    kind rather than defensive: somebody looking for their drone and missing it
    over an accent would end up waiting weeks for something they could already
    use to be «approved».
    """
    # A proposal is COMMUNITY data: its RLS keys off `app.user_id` and not off
    # `app.tenant_id`, which is the only thing the tenancy middleware sets.
    # Without this line the INSERT is rejected by the policy, not by a privilege
    # — and the message («new row violates row-level security policy») looks
    # nothing like the cause, which is a context nobody set.
    await set_user_context(session, principal.user_id)

    try:
        proposal = clean_proposal(body.model_dump(), locale=principal.locale)
    except InvalidProposal as e:
        raise ValidationFailed(str(e)) from None

    existing = await session.execute(
        text(
            "SELECT brand, model FROM equipment_models "
            "WHERE lower(brand) = lower(:b) AND lower(model) = lower(:m)"
        ),
        {"b": proposal.brand, "m": proposal.model},
    )
    if (row := existing.mappings().first()) is not None:
        raise CatalogConflict(
            refusal(
                "catalog.already_listed",
                principal.locale,
                name=f"{row['brand']} {row['model']}",
            ),
            code="catalog.already_listed",
        )

    try:
        creada = (
            (
                await session.execute(
                    text("""
                    INSERT INTO catalog_proposals
                        (user_id, brand, model, category, weight_g, eas_class, has_camera,
                         max_speed_ms, flight_time_min, year_released, source_url, notes)
                    VALUES
                        (:u, :brand, :model, :category, :weight_g, :eas_class, :has_camera,
                         :max_speed_ms, :flight_time_min, :year_released, :source_url, :notes)
                    RETURNING id, brand, model, category, weight_g, eas_class, status,
                              review_note, created_at, reviewed_at
                    """),
                    {"u": principal.user_id, **vars(proposal)},
                )
            )
            .mappings()
            .one()
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        # The unique index over pending ones. A double click is not an error that
        # has to be explained in database vocabulary.
        raise CatalogConflict(
            refusal("catalog.already_proposed", principal.locale),
            code="catalog.already_proposed",
        ) from None

    log.info(
        "catalog_proposal_created",
        proposal=str(creada["id"]),
        brand=proposal.brand,
        model=proposal.model,
    )
    return ProposalOut(**creada)


@router.get("/proposals/me", response_model=list[ProposalOut])
async def my_proposals(session: DbSession, principal: CurrentPrincipal) -> list[ProposalOut]:
    """Mine, and how they ended up.

    Rejected ones included, WITH their reason: a mute rejection teaches people
    not to propose again, and this queue only works if people come back.
    """
    await set_user_context(session, principal.user_id)
    rows = (
        (
            await session.execute(
                text("""
                SELECT id, brand, model, category, weight_g, eas_class, status,
                       review_note, created_at, reviewed_at
                  FROM catalog_proposals
                 WHERE user_id = :u
                 ORDER BY created_at DESC
                """),
                {"u": principal.user_id},
            )
        )
        .mappings()
        .all()
    )
    return [ProposalOut(**f) for f in rows]
