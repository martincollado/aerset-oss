# SPDX-License-Identifier: AGPL-3.0-or-later
"""Portfolio pieces: the tenant's public face plus its studio management.

## Who can (issue #186 audit)

**Any member** for the pieces, and the line has to be drawn carefully because
this gets published. Whatever is the studio's IDENTITY —that the page exists,
the headline, the biography, the contact address— goes through
`PUT /v1/tenant/public`, which is `RequireAdmin`, and the public address is
changed by the `owner` alone (`lib/slug.ts`). What is here is the WORK on
display: adding a video to the reel is the same class of act as registering a
shoot, and whoever did it is the one who knows what it is called. With the page
switched off none of this goes anywhere, so the switch remains an
administration matter.

The two `/public/*` routes carry no principal: they are read by the browser of a
customer of the tenant.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends
from fastapi.exceptions import RequestValidationError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic import ValidationError as PydanticValidationError
from slugify import slugify
from sqlalchemy import select, text

from aerset_api.auth import CurrentPrincipal, set_tenant_context
from aerset_api.community.media import InvalidImage, video_id_for
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.refusals import InvalidPiece, PortfolioConflict
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.tenancy import enforce_quota
from aerset_api.thumbnails import (
    CONCURRENCIA,
    MINIATURA_MAX_BYTES,
    Measurement,
    human_bytes,
    pesar,
)
from aerset_domain.enums import VideoProvider
from aerset_domain.errors import NotFoundError, ValidationFailed
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import field_label, refusal
from aerset_domain.persistence.models import Client, PortfolioPiece, Project, TenantSettings

log = structlog.get_logger(__name__)

router = APIRouter(tags=["portfolio"])

#: Mirrors the columns in `portfolio_pieces`. Written here because Pydantic is
#: what answers the caller: without these the string simply travelled to
#: PostgreSQL, `StringDataRightTruncationError` came back and the API replied
#: **500** — measured with a 300-character title and with a pasted YouTube URL
#: that `parseVideo` could not shorten. A limit the database knows and the API
#: does not is a limit that surfaces as "the server is broken".
TITLE_MAX = 200
VIDEO_ID_MAX = 50


class PieceBase(BaseModel):
    """The shape of a piece. No constraints — those belong to the direction."""

    title: str
    summary: str | None = None
    video_provider: VideoProvider = VideoProvider.YOUTUBE
    video_id: str
    thumbnail_url: str | None = None
    credits_md: str | None = None
    project_id: uuid.UUID | None = None
    published: bool = False
    sort: int = 0


class PieceIn(PieceBase):
    """What is ACCEPTED. Strict, and only in this direction."""

    title: str = Field(min_length=1, max_length=TITLE_MAX)
    #: No `max_length`, and that is deliberate: what comes in here is «ID o URL
    #: del vídeo», which is what the screen's field promises, and a YouTube URL
    #: with its playlist behind it goes past 50 characters. The COLUMN's cap is
    #: checked below on the already-trimmed id, which is what really gets saved.
    video_id: str = Field(min_length=1)
    #: `integer` in the column: out of range was another 500.
    sort: int = Field(default=0, ge=-100_000, le=100_000)

    @model_validator(mode="after")
    def _the_id_is_an_id(self, info: ValidationInfo) -> PieceIn:
        """The id is checked against the DECLARED provider, and here is the frontier.

        `max_length` bounded the column's 500 and nothing else: a whole YouTube
        URL fits in 50-odd characters, so it went in with a clean 201 and the
        public page assembled
        `…/embed/https://www.youtube.com/watch?v=…`, i.e. an empty frame for
        ever (issue #165). The trimming lived only in the screen's `parseVideo`
        —and a parser that lives in a screen does not protect the route—, so a
        script, the extension or an import published that frame on the page the
        tenant shows its customer.

        It goes as a `model_validator` and not as a `field_validator` because
        the question needs BOTH halves: an eleven-character id is YouTube's and
        is no good for Vimeo. The shape is decided by `video_id_for`, which is
        where that rule already lived for the spots.
        """
        locale = _locale_of(info)
        try:
            self.video_id = video_id_for(
                self.video_id, self.video_provider, field="video", locale=locale
            )
        except InvalidImage as e:
            raise ValidationFailed(str(e)) from None
        # The column's cap, over what gets saved. A Vimeo id is digits and
        # nothing bounds how many, so without this an absurdly long id would
        # still reach PostgreSQL and come back as a 500.
        if len(self.video_id) > VIDEO_ID_MAX:
            raise InvalidPiece(
                refusal(
                    "portfolio.video_id_too_long",
                    locale,
                    field=field_label("video", locale),
                    length=len(self.video_id),
                    limit=VIDEO_ID_MAX,
                ),
                code="portfolio.video_id_too_long",
            )
        return self

    @field_validator("thumbnail_url")
    @classmethod
    def _miniatura_absoluta(cls, v: str | None, info: ValidationInfo) -> str | None:
        """The thumbnail is somebody else's URL ending up in an `<img src>` of a public page.

        Any string was accepted. `javascript:` is inert inside a `src`, but
        `http://` is not: on a portfolio served over HTTPS the browser blocks the
        load as mixed content and what is left is the hole — no error, nothing to
        explain why that piece has no picture and the others do. It is validated
        here and not in the form because the form is a courtesy; this is the
        frontier.
        """
        if v is None or not v.strip():
            return None
        v = v.strip()
        if not v.startswith("https://"):
            raise InvalidPiece(
                refusal("portfolio.thumbnail_not_https", _locale_of(info)),
                code="portfolio.thumbnail_not_https",
            )
        return v


def _locale_of(info: ValidationInfo) -> Locale:
    """The reader's language, taken from Pydantic's validation CONTEXT.

    Issue **#226**. Two of `PieceIn`'s frontiers refuse with a sentence, and a
    sentence has a reader — but a Pydantic validator is handed a value and
    nothing else, which is why `video_id_for` was the one caller in the tree that
    could not name a language and had to be written down as an exception in
    `test_refusal_catalogue.py::TAKE_A_LOCALE`.

    The context is the way in that Pydantic gives, and `piece_in` below is what
    fills it. It falls back to the default and never raises: a model validated
    with no context —a test double, a script— behaves exactly as it did before
    this existed, and the guarantee that the ROUTES pass it is the dependency's
    and not this function's.
    """
    context = info.context or {}
    locale = context.get("locale")
    return locale if isinstance(locale, str) else DEFAULT_LOCALE  # pyright: ignore[reportReturnType]


async def piece_in(raw: PieceBase, principal: CurrentPrincipal) -> PieceIn:
    """`PieceIn`, validated with the READER in the context (issue #226).

    FastAPI validates a body model on its own and has nowhere to put a context,
    so the two frontiers that refuse with a sentence —the video id and the
    thumbnail's scheme— were composing Spanish for everybody. This dependency is
    the seam: FastAPI checks the SHAPE against `PieceBase`, this checks the rest
    with `context={"locale": …}`, and both routes get a `PieceIn` exactly as
    before.

    **The Pydantic error is re-raised as FastAPI's own**, so a wrong type or a
    title over the cap still answers the standard 422 with its `loc`/`msg` list
    and no client sees a different shape. What travels out of here unconverted is
    `InvalidPiece`, which is not a `ValueError` and therefore is not wrapped by
    Pydantic: it reaches the `DomainError` handler and comes out as the 422 it
    always was, now carrying its key.

    **The `("body", …)` prefix is put back by hand**, and it is not cosmetic: it
    is FastAPI that adds it when IT validates a body model, so a validation moved
    into a dependency answers `loc: ["title"]` where the product used to answer
    `loc: ["body", "title"]`. Nobody in this repository reads that path today, and
    that is exactly why it has to be restored here rather than noticed by whoever
    does read it first.
    """
    try:
        return PieceIn.model_validate(raw.model_dump(), context={"locale": principal.locale})
    except PydanticValidationError as exc:
        raise RequestValidationError(
            [{**error, "loc": ("body", *error["loc"])} for error in exc.errors()]
        ) from None


CurrentPiece = Annotated[PieceIn, Depends(piece_in)]


class PieceOut(PieceBase):
    """What is RETURNED, and that is why it does NOT inherit from `PieceIn`.

    Inheriting it cost the whole public page falling over as soon as the input
    was tightened: `PieceOut` ran the thumbnail validator against rows that were
    already stored, so a single piece with an old `http://` made
    `/v1/public/portfolio` answer **422** — not that piece, the tenant's entire
    portfolio, with its other nineteen inside.

    The rule that generalizes: **a new constraint applies to what comes in,
    never to what is already written.** What is stored is shown as best it can
    be; for a thumbnail the browser will not load, `PieceThumb` already draws
    the frame instead of leaving the hole.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    created_at: datetime
    updated_at: datetime
    #: What the thumbnail weighs and when it was weighed. **Output only**, just
    #: like `equipment.specs_source`: it is an assertion about what WE measured,
    #: so accepting it in a request body would let whoever is going to break it
    #: declare it. That is why it is here and not in `PieceBase`.
    #:
    #: `null` = not measured, which is not «está bien» — see migration 0058.
    thumbnail_bytes: int | None = None
    thumbnail_checked_at: datetime | None = None
    #: The name of the client this piece was made for, **only if the two
    #: switches of 0065 allow it** (`clients.show_in_portfolio` and
    #: `NOT projects.client_confidential`). Like the two above, it is output
    #: only and computed here: accepting it in a body would let a third party's
    #: name in through a door with no check on it.
    #:
    #: `null` means «no se nombra», and that is the default answer — there is
    #: none in which somebody is named by omission.
    client_name: str | None = None


class PublicProfile(BaseModel):
    tenant_id: str
    name: str
    slug: str
    headline: str | None
    bio_md: str | None
    contact_email: str | None
    location_label: str | None
    pieces: list[PieceOut]


# --- Public (no auth) ---------------------------------------------------------
# A public request names a tenant by slug or custom domain. We resolve it, bind
# the RLS context to that tenant, then read only published rows.


async def _resolve_tenant(session: DbSession, *, slug: str | None, domain: str | None) -> tuple:
    if slug:
        row = (
            await session.execute(
                text('SELECT id, name, slug FROM "organization" WHERE slug = :slug'),
                {"slug": slug},
            )
        ).first()
        if row is None:
            # An address this studio RELEASED when it changed its name (issue
            # #101). It keeps resolving for ever, because a slug is what
            # somebody pasted into a proposal or printed on a card, and nobody
            # else can take it — the reservation is the row that makes this
            # possible.
            #
            # It returns TODAY's slug, not the one asked for, and that is where
            # the redirect `/p/[slug].astro` emits comes from: the resolution is
            # to the TENANT, so however many times somebody has changed their
            # name there is always ONE hop and never a chain.
            #
            # Through the `SECURITY DEFINER` function and not through a query,
            # for the same reason as the custom domain on the next line: that
            # table carries RLS and there is no tenant context here yet — this
            # is the query that establishes it.
            row = (
                await session.execute(
                    text(
                        'SELECT o.id, o.name, o.slug FROM "organization" o '
                        "WHERE o.id = app_tenant_by_released_slug(:slug)"
                    ),
                    {"slug": slug},
                )
            ).first()
    else:
        # tenant_settings is RLS-protected and no context exists yet, so the
        # lookup goes through the SECURITY DEFINER function, which exposes only
        # the tenant id of a published domain.
        row = (
            await session.execute(
                text(
                    'SELECT o.id, o.name, o.slug FROM "organization" o '
                    "WHERE o.id = app_tenant_by_domain(:domain)"
                ),
                {"domain": domain},
            )
        ).first()
    if row is None:
        raise NotFoundError("Tenant", slug or domain)
    return row


async def publishable_names(session: DbSession, tenant_id: str) -> dict[uuid.UUID, str]:
    """`project_id` → client name, **only where naming is allowed**.

    One function and not two, even though the public page and the studio both
    use it: if the studio worked out who is being named on its own, one day it
    would show one answer and the page another — and the one getting it wrong
    would be the one deciding whether to publish. Here what is seen in the
    studio is literally what goes out.

    The two switches are ANDed and both are born `false` (migration 0065), so
    the default state of the whole product is «no se nombra a nadie». The
    client's confidentiality is decided once, on their card; that of the
    specific job, on the project, because an NDA belongs to a commission and not
    to a relationship.
    """
    rows = (
        await session.execute(
            select(Project.id, Client.name)
            .join(Client, Client.id == Project.client_id)
            .where(
                Project.tenant_id == tenant_id,
                Client.tenant_id == tenant_id,
                Client.show_in_portfolio.is_(True),
                Project.client_confidential.is_(False),
            )
        )
    ).all()
    return {f.id: f.name for f in rows}


def _with_client(pieces, names: dict[uuid.UUID, str]) -> list[PieceOut]:
    out = []
    for piece in pieces:
        item = PieceOut.model_validate(piece)
        item.client_name = names.get(piece.project_id) if piece.project_id else None
        out.append(item)
    return out


async def _public_profile(session: DbSession, row) -> PublicProfile:
    tenant_id, name, slug = row
    await set_tenant_context(session, tenant_id)

    settings = (
        await session.execute(select(TenantSettings).where(TenantSettings.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if settings is None or not settings.public_enabled:
        raise NotFoundError("PublicPortfolio", slug)

    pieces = (
        (
            await session.execute(
                select(PortfolioPiece)
                .where(
                    PortfolioPiece.tenant_id == tenant_id,
                    PortfolioPiece.published.is_(True),
                )
                .order_by(PortfolioPiece.sort, PortfolioPiece.created_at.desc())
            )
        )
        .scalars()
        .all()
    )

    return PublicProfile(
        tenant_id=tenant_id,
        name=name,
        slug=slug,
        headline=settings.headline,
        bio_md=settings.bio_md,
        contact_email=settings.contact_email,
        location_label=settings.location_label,
        pieces=_with_client(pieces, await publishable_names(session, tenant_id)),
    )


@router.get("/public/portfolio", response_model=PublicProfile)
async def public_portfolio(
    session: DbSession, slug: str | None = None, domain: str | None = None
) -> PublicProfile:
    if not slug and not domain:
        raise NotFoundError("Tenant", "—")
    return await _public_profile(session, await _resolve_tenant(session, slug=slug, domain=domain))


@router.get("/public/portfolio/piece", response_model=PieceOut)
async def public_piece(
    piece_slug: str, session: DbSession, slug: str | None = None, domain: str | None = None
) -> PieceOut:
    row = await _resolve_tenant(session, slug=slug, domain=domain)
    tenant_id = row[0]
    await set_tenant_context(session, tenant_id)

    settings = (
        await session.execute(select(TenantSettings).where(TenantSettings.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if settings is None or not settings.public_enabled:
        raise NotFoundError("PublicPortfolio", slug)

    piece = (
        await session.execute(
            select(PortfolioPiece).where(
                PortfolioPiece.tenant_id == tenant_id,
                PortfolioPiece.slug == piece_slug,
                PortfolioPiece.published.is_(True),
            )
        )
    ).scalar_one_or_none()
    if piece is None:
        raise NotFoundError("PortfolioPiece", piece_slug)
    return _with_client([piece], await publishable_names(session, tenant_id))[0]


# --- Studio (auth) ------------------------------------------------------------


async def _weigh_before_saving(url: str | None, *, locale: Locale) -> Measurement | None:
    """Weighs the thumbnail and REFUSES the one that does not fit (issue #140).

    This is a frontier, not a warning, and that is why it is here and not in the
    form —just like the `https://` rule, on this very field—. What separates it
    from the product's other warnings is what the datum is about: a check digit
    on a NIF says something *looks* inconsistent and whoever has the document in
    front of them knows more than the algorithm (see
    `aerset_domain/identity.py`), but a file weighs what it weighs, we have
    just measured it, and whoever pays for the megabytes is the tenant's
    customer on a phone, who is not in this conversation.

    And when it could NOT be measured, it is stored anyway: a third party not
    answering —or our route out to the internet having a bad minute— cannot be a
    reason to stop somebody publishing a piece. That is left as `NULL`, i.e.
    «no medida».
    """
    if not url:
        return None
    measurement = await pesar(url, environment=get_settings().environment)
    if measurement.excede:
        # Two codes and not a `{aproximado}` hole: «más de» is a Spanish fragment
        # and a hole holding one is a hole holding half a sentence, which is
        # exactly what appendix F5 called worse than no catalogue. The measured
        # and the bounded case are two sentences, one per language.
        size = human_bytes(measurement.n_bytes or 0)
        cap = human_bytes(MINIATURA_MAX_BYTES)
        if measurement.exacta:
            raise InvalidPiece(
                refusal("portfolio.thumbnail_too_big", locale, size=size, cap=cap),
                code="portfolio.thumbnail_too_big",
            )
        raise InvalidPiece(
            refusal("portfolio.thumbnail_over_the_cap", locale, size=size, cap=cap),
            code="portfolio.thumbnail_over_the_cap",
        )
    return measurement


def _apply_measurement(piece: PortfolioPiece, measurement: Measurement | None) -> None:
    """Writes the measurement into the row, or clears it if there is none.

    Leaving the previous thumbnail's figure dangling would be worse than not
    having it: the studio would show it as the weight of a URL that is no longer
    there.

    **The two columns go together or not at all**: a date with no figure would
    be the vintage of nothing, and the screen would read it as having been
    checked and come out fine. A failed attempt leaves both at `NULL`, which is
    «no medida».
    """
    n_bytes = measurement.n_bytes if measurement else None
    piece.thumbnail_bytes = n_bytes
    piece.thumbnail_checked_at = datetime.now(UTC) if n_bytes is not None else None


@router.get("/studio/pieces", response_model=list[PieceOut])
async def list_pieces(session: DbSession, principal: CurrentPrincipal) -> list[PieceOut]:
    rows = await session.execute(
        select(PortfolioPiece)
        .where(PortfolioPiece.tenant_id == principal.tenant_id)
        .order_by(PortfolioPiece.sort, PortfolioPiece.created_at.desc())
    )
    # `client_name` is computed with the SAME function as the public page: the
    # studio has to show who is being named out there, not its own version of
    # the question.
    return _with_client(list(rows.scalars()), await publishable_names(session, principal.tenant_id))


@router.post("/studio/pieces", response_model=PieceOut, status_code=201)
async def create_piece(
    body: CurrentPiece, session: DbSession, principal: CurrentPrincipal
) -> PieceOut:
    await enforce_quota(session, principal.tenant_id, "portfolio_pieces", locale=principal.locale)
    slug = slugify(body.title)
    # `slugify` leaves nothing of a title that is ONLY emoji, punctuation or a
    # script it does not transliterate. The piece was created anyway, with an
    # empty slug, and its public address was the portfolio's own: invisible,
    # impossible to open and on top of that occupying the only empty slug there
    # is, so the next one answered «ya existe una pieza con el slug ''». The
    # address is part of publishing.
    if not slug:
        raise InvalidPiece(
            # `repr` at the CALL SITE and not a `{title!r}` in the template: the
            # placeholder cross between languages reads `{name}` shapes, so a
            # conversion inside the hole is a hole no guard can see.
            refusal("portfolio.title_has_no_slug", principal.locale, title=repr(body.title)),
            code="portfolio.title_has_no_slug",
        )
    exists = await session.execute(
        select(PortfolioPiece.id).where(
            PortfolioPiece.tenant_id == principal.tenant_id, PortfolioPiece.slug == slug
        )
    )
    if exists.first():
        raise PortfolioConflict(
            refusal("portfolio.slug_taken", principal.locale, slug=slug),
            code="portfolio.slug_taken",
        )
    # Weighed AFTER the cheap checks: a title with no slug or a repeated name do
    # not deserve a request to a third party.
    measurement = await _weigh_before_saving(body.thumbnail_url, locale=principal.locale)
    piece = PortfolioPiece(tenant_id=principal.tenant_id, slug=slug, **body.model_dump())
    _apply_measurement(piece, measurement)
    session.add(piece)
    await session.flush()
    return _with_client([piece], await publishable_names(session, principal.tenant_id))[0]


@router.patch("/studio/pieces/{piece_id}", response_model=PieceOut)
async def update_piece(
    piece_id: uuid.UUID, body: CurrentPiece, session: DbSession, principal: CurrentPrincipal
) -> PieceOut:
    piece = await get_tenant_owned_or_404(session, PortfolioPiece, principal.tenant_id, piece_id)
    # It is only weighed again if the URL CHANGES. The studio sends the whole
    # piece on every save —publish/unpublish included—, so without this
    # comparison every click on «PUBLICAR» would be a request to a third party.
    thumbnail_changed = body.thumbnail_url != piece.thumbnail_url
    measurement = (
        await _weigh_before_saving(body.thumbnail_url, locale=principal.locale)
        if thumbnail_changed
        else None
    )
    # The `slug` is NOT recomputed when the title is corrected, and that is
    # deliberate: that address may already be in an e-mail or in a quote the
    # tenant sent its customer, and changing it breaks it without telling
    # anybody.
    for key, value in body.model_dump().items():
        setattr(piece, key, value)
    if thumbnail_changed:
        _apply_measurement(piece, measurement)
    await session.flush()
    return _with_client([piece], await publishable_names(session, principal.tenant_id))[0]


@router.delete("/studio/pieces/{piece_id}", status_code=204)
async def delete_piece(
    piece_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    piece = await get_tenant_owned_or_404(session, PortfolioPiece, principal.tenant_id, piece_id)
    await session.delete(piece)


# --- Thumbnails: what the shop window weighs ----------------------------------
# Routes with NO path parameter on purpose, just as `/v1/catalog` publishes its
# `image_limits`: under `/studio/pieces/{piece_id}` a new literal segment is
# exactly the shape of the route-shadowing outage the README documents.


class ThumbnailReport(BaseModel):
    """The weight of the shop window, which until now nobody looked at.

    It counts only the OWN thumbnails. The ones derived from the provider are
    not here because they are not stored in any row —and because they are the
    good case: measured over 12 real videos, a `maxresdefault` weighs 82 KB on
    average.
    """

    #: The cap is stated by the server so the browser does not carry its own copy
    #: —the same rule as `image_limits` in the catalog—. It is not the validation.
    max_bytes: int
    #: Pieces with a `thumbnail_url` of their own.
    own: int
    measured: int
    #: Measured and over the cap: they can only be rows written before the
    #: frontier existed. They are the ones the studio marks in red.
    over_cap: int
    #: With an own thumbnail and unmeasured. It does not mean «están bien».
    unmeasured: int
    #: Sum of what was measured. `unmeasured > 0` means the total is a minimum.
    total_bytes: int


async def _report(session: DbSession, tenant_id: str) -> ThumbnailReport:
    rows = (
        (
            await session.execute(
                select(PortfolioPiece).where(
                    PortfolioPiece.tenant_id == tenant_id,
                    PortfolioPiece.thumbnail_url.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    measured = [f for f in rows if f.thumbnail_bytes is not None]
    return ThumbnailReport(
        max_bytes=MINIATURA_MAX_BYTES,
        own=len(rows),
        measured=len(measured),
        over_cap=sum(1 for f in measured if (f.thumbnail_bytes or 0) > MINIATURA_MAX_BYTES),
        unmeasured=len(rows) - len(measured),
        total_bytes=sum(f.thumbnail_bytes or 0 for f in measured),
    )


@router.get("/studio/thumbnails", response_model=ThumbnailReport)
async def thumbnail_report(session: DbSession, principal: CurrentPrincipal) -> ThumbnailReport:
    """Only reads what is stored. Not one request to a third party: a studio
    screen paints this on every load."""
    return await _report(session, principal.tenant_id)


@router.post("/studio/thumbnails/weigh", response_model=ThumbnailReport)
async def weigh_thumbnails(session: DbSession, principal: CurrentPrincipal) -> ThumbnailReport:
    """Weighs this tenant's own thumbnails again.

    It is what makes measurable what was already written, and **it is on demand
    by decision**: the alternative was a worker job, which to read across
    tenants from a `FORCE`d table needs `app_platform_*` functions of its own
    (migration 0052) and which on top of that would go calling third-party
    servers every day with nobody having asked. Here it is asked for by the
    owner of the rows, with their session, over their twenty URLs.

    **It refuses nothing.** A row that is already published stays published even
    if it is now known to weigh 6 MB; what changes is that the studio says so.
    The frontier is for what comes in — see `PieceOut` and
    `_weigh_before_saving`.
    """
    rows = (
        (
            await session.execute(
                select(PortfolioPiece).where(
                    PortfolioPiece.tenant_id == principal.tenant_id,
                    PortfolioPiece.thumbnail_url.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    environment = get_settings().environment
    gate = asyncio.Semaphore(CONCURRENCIA)

    async def _one(row: PortfolioPiece) -> tuple[PortfolioPiece, Measurement]:
        async with gate:
            return row, await pesar(row.thumbnail_url or "", environment=environment)

    for row, measurement in await asyncio.gather(*(_one(f) for f in rows)):
        # Through the SAME function as the save, so the two paths cannot
        # disagree about what gets written when it could not be measured.
        # `pesar` does not raise: that comes back as `None` and clears whatever
        # figure was there — an old measurement of a URL that does not answer
        # today is worse than none.
        _apply_measurement(row, measurement)

    await session.flush()
    report = await _report(session, principal.tenant_id)
    log.info(
        "portfolio_thumbnails_weighed",
        own=report.own,
        over_cap=report.over_cap,
        unmeasured=report.unmeasured,
        total_bytes=report.total_bytes,
    )
    return report
