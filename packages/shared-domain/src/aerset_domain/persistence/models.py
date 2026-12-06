# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQLAlchemy ORM models for Aerset.

Tenancy: a tenant IS a Better Auth organization. Every domain row carries
`tenant_id` (FK to organization.id) and is additionally protected by PostgreSQL
Row-Level Security (see migration 0001) so a forgotten WHERE clause cannot leak
data across tenants.

Better Auth tables ("user", "session", "account", "verification",
"organization", "member", "invitation") follow Better Auth's camelCase
convention and are created by Alembic. Only the columns this API reads are
mapped here; the full schema lives in the migration.
"""

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, ClassVar

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    FetchedValue,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    Numeric,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    Table,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from aerset_domain.enums import (
    ChecklistBacking,
    ChecklistKind,
    ChecklistOrigin,
    ChecklistState,
    CrewRole,
    Environment,
    EquipmentCategory,
    EquipmentStatus,
    OperationType,
    PermitRequestStatus,
    Plan,
    ProjectStatus,
    RepairedBy,
    ShootStatus,
    SpecSource,
    SubscriptionStatus,
    VideoProvider,
)
from aerset_domain.location_areas import AreaKind, ConditionsSource


class Base(DeclarativeBase):
    """Declarative base for every domain table.

    `eager_defaults` is what makes UPDATE work under asyncio at all. Almost every
    table carries `updated_at` with `onupdate=func.now()`, a SQL expression the
    database evaluates — so after a flush SQLAlchemy marks the attribute expired
    and reloads it the moment anything reads it. Under the async driver that
    lazy reload happens outside the greenlet and raises `MissingGreenlet`, which
    surfaces as a bare 500 with no hint that a timestamp caused it. Every PATCH
    route that returned `updated_at` was broken this way.

    With this on, Postgres returns the value with `UPDATE ... RETURNING` in the
    same round trip, so the attribute is already loaded and nothing lazy-loads.
    """

    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}


# Minimal reflections of Better Auth tables so FKs resolve. The real tables
# (full camelCase schema) are created by Alembic migration 0001.
user_table = Table("user", Base.metadata, Column("id", Text, primary_key=True))
organization_table = Table(
    "organization",
    Base.metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text),
    Column("slug", Text, unique=True),
)


class TenantMixin:
    """Every domain row belongs to a tenant (= Better Auth organization)."""

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        Text, ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TenantSettings(Base):
    """Per-tenant plan, billing and public-portfolio configuration.

    Sidecar to Better Auth's `organization` table (1:1, same id). Created lazily
    with FREE defaults, so a missing row is never an error.
    """

    __tablename__ = "tenant_settings"

    tenant_id: Mapped[str] = mapped_column(
        Text, ForeignKey("organization.id", ondelete="CASCADE"), primary_key=True
    )
    plan: Mapped[Plan] = mapped_column(String(20), default=Plan.FREE, server_default="FREE")
    subscription_status: Mapped[SubscriptionStatus] = mapped_column(
        String(20), default=SubscriptionStatus.NONE, server_default="NONE"
    )
    # Stripe wiring lands in the next phase; columns exist so billing can attach
    # without another migration.
    stripe_customer_id: Mapped[str | None] = mapped_column(String(100))
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(100))
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Public portfolio
    public_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    #: **WITHDRAWN FROM THE OFFER on 2026-08-12 (issue #157, from #102), and the
    #: column stays on purpose.**
    #:
    #: No screen writes it since that date: the `/studio/ajustes` form and
    #: `PUT /v1/tenant/domain` went with the offer, because a customer domain's
    #: request does not reach the application —the TLS handshake is cut off with
    #: an SNI we do not know— and setting one up is two manual interventions per
    #: customer, one of them with a deployment.
    #:
    #: **It is not dropped, and the decision was taken with the datum in front of
    #: us**: 0 rows with a value in production and in stg, measured on
    #: 2026-08-12. A migration that throws a column away is irreversible; this one
    #: is in nobody's way, no write path reads it and it is what
    #: `app_tenant_by_domain()` queries — the function reactivation reuses and
    #: which 0063's correction left working. Removing it would force rediscovering
    #: the `FORCE` trap the day this comes back.
    #:
    #: What is still alive because of this column: 0001's unique index (which is
    #: what stops two tenants with the same domain), resolving `<slug>` over an
    #: own domain, the `agencia.localhost` that `seed.py` seeds so that path can
    #: be exercised on a laptop, and the platform panel's record, which shows it.
    #: Writing it today is an act of the owner role, out of band — the same scope
    #: as issuing its certificate.
    custom_domain: Mapped[str | None] = mapped_column(String(255), unique=True)
    headline: Mapped[str | None] = mapped_column(String(300))
    bio_md: Mapped[str | None] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(String(255))
    location_label: Mapped[str | None] = mapped_column(String(200))

    # Operator identity for the MIR communication (one per tenant).
    op_doc_type: Mapped[str | None] = mapped_column(String(8))
    op_doc_number: Mapped[str | None] = mapped_column(String(30))
    op_legal_name: Mapped[str | None] = mapped_column(String(200))
    op_first_surname: Mapped[str | None] = mapped_column(String(100))
    op_second_surname: Mapped[str | None] = mapped_column(String(100))
    op_address: Mapped[str | None] = mapped_column(String(255))
    op_province: Mapped[str | None] = mapped_column(String(100))
    op_city: Mapped[str | None] = mapped_column(String(100))
    op_postal_code: Mapped[str | None] = mapped_column(String(10))
    op_phone: Mapped[str | None] = mapped_column(String(30))
    op_registration_number: Mapped[str | None] = mapped_column(String(60))

    # Default pilot. **Still the default, and deliberately not retired by the
    # multi-crew work of issue #114**: a shoot with no crew assigned uses this
    # block exactly as before, which is the solo operator and the majority case.
    # What migration 0068 adds is the ability to say otherwise per shoot — see
    # `CrewMember` and `ShootCrew`.
    pil_doc_type: Mapped[str | None] = mapped_column(String(8))
    pil_doc_number: Mapped[str | None] = mapped_column(String(30))
    pil_first_name: Mapped[str | None] = mapped_column(String(100))
    pil_first_surname: Mapped[str | None] = mapped_column(String(100))
    pil_second_surname: Mapped[str | None] = mapped_column(String(100))
    # The pilot's province, which the MIR asks for on the Activity tab. There is
    # NO matching town: on the form it is a cascade that is only populated by
    # firing a `change` on Provincia, and that event makes PrimeFaces repaint and
    # wipe what has already been typed. See migration 0053.
    pil_province: Mapped[str | None] = mapped_column(String(100))
    pil_phone: Mapped[str | None] = mapped_column(String(30))
    pil_email: Mapped[str | None] = mapped_column(String(255))
    pil_competency_cert: Mapped[str | None] = mapped_column(String(120))
    pil_training_accreditation: Mapped[str | None] = mapped_column(String(120))
    pil_insurance_policy: Mapped[str | None] = mapped_column(String(120))
    pil_insurer: Mapped[str | None] = mapped_column(String(120))
    pil_insurance_valid_until: Mapped[date | None] = mapped_column(Date)

    #: The DESIGNATED HANDLER of article 6(1) of Regulation (EU) 376/2014, for
    #: occurrence reports (issue #239, migration 0109). `NULL` means the studio has
    #: not named anybody and the owner is the handler — resolved by
    #: `app_occurrence_handler()` in the database, which is the ONE place that
    #: answers the question, because the same answer is needed by an RLS policy
    #: and by a route and two copies of a frontier part company (0076's rule).
    #:
    #: **A column and not a table, and the decision is the size of the thing.**
    #: Article 6(1) allows «una o varias personas» and article 6(2) foresees a
    #: SIMPLIFIED mechanism for small organisations, which is every tenant this
    #: product has. A join table would buy the plural at the price of putting a
    #: subquery over a second table inside the read policy of the most sensitive
    #: table in the schema; the column answers it with one comparison. If a
    #: customer ever needs two handlers, the table replaces this and the policy
    #: keeps its shape, because both go through the same function.
    #:
    #: `SET NULL` on the account's deletion, never `CASCADE`: a handler leaving the
    #: studio must not take the studio's reports with them. What happens then is
    #: the safe thing — the handler falls back to the owner until somebody names a
    #: new one.
    occurrence_handler_user_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("user.id", ondelete="SET NULL")
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Client(TenantMixin, Base):
    """Who the work is done for (migration 0065).

    TENANT data, not author data: whoever contracts is the production company,
    the invoice is theirs and the CIF/NIF stored here is a third party's,
    processed by them. A client has to still be there when the operator who typed
    it in leaves.

    The two unique indexes that stop the duplicate —by folded name and by tax
    identifier— live in the migration, not here: folding in Python is skipped by
    any new path, and this datum is going to arrive through an import one day.
    """

    __tablename__ = "clients"
    __table_args__ = (UniqueConstraint("id", "tenant_id", name="uq_clients_id_tenant"),)

    name: Mapped[str] = mapped_column(String(200))
    #: CIF/NIF exactly as whoever has it in front of them typed it. See
    #: `identity.py`: in this product a check digit warns, never blocks.
    tax_id: Mapped[str | None] = mapped_column(String(30))
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(255))
    contact_phone: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    #: Half the permission to name them on `/p/<slug>`. The other half is
    #: `Project.client_confidential`, and both are needed. `false` by default on
    #: both, so forgetting leaves the name OUT.
    show_in_portfolio: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    created_by: Mapped[str | None] = mapped_column(Text)

    projects: Mapped[list[Project]] = relationship(back_populates="client_ref")


class CrewMember(TenantMixin, Base):
    """A person you shoot with: pilot or observer (migration 0068).

    **It is a RECORD, and the account is an attribute of it.** A freelance who
    flies one afternoon has no account and is not going to have one, so demanding
    one in order to write them down produces fake accounts — and consumes seats
    from the `members` cap, which is a capability that gets charged for.
    `user_id` is NULL nearly always and points at the account when that person
    does have one.

    **The role is NOT here**: the same person pilots one day and observes
    another, so it lives in `ShootCrew.role`. See 0068's header for why this is
    tenant data and what consequences storing a third party's personal data has.

    The fields are, one by one, `tenant_settings`'s `pil_*` block: they are the
    ones the Ministry's form asks for about a pilot. An observer leaves the
    qualification and insurance ones at NULL, and that is not a half-filled
    record.
    """

    __tablename__ = "crew_members"
    __table_args__ = (UniqueConstraint("id", "tenant_id", name="uq_crew_members_id_tenant"),)

    first_name: Mapped[str] = mapped_column(String(100))
    first_surname: Mapped[str | None] = mapped_column(String(100))
    second_surname: Mapped[str | None] = mapped_column(String(100))
    #: As in the rest of the product, the document is stored exactly as whoever
    #: has it in front of them typed it: here a check digit warns and never
    #: blocks (`identity.py`). What gets folded for comparison is folded in
    #: 0068's unique index.
    doc_type: Mapped[str | None] = mapped_column(String(8))
    doc_number: Mapped[str | None] = mapped_column(String(30))
    province: Mapped[str | None] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(255))
    competency_cert: Mapped[str | None] = mapped_column(String(120))
    training_accreditation: Mapped[str | None] = mapped_column(String(120))
    insurance_policy: Mapped[str | None] = mapped_column(String(120))
    insurer: Mapped[str | None] = mapped_column(String(120))
    insurance_valid_until: Mapped[date | None] = mapped_column(Date)
    #: This person's account, if they have one. `SET NULL`: losing the account
    #: does not delete whoever was on a shoot.
    user_id: Mapped[str | None] = mapped_column(Text, ForeignKey("user.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(Text)

    @property
    def display_name(self) -> str:
        """First name and surnames, with no double spaces. What gets printed."""
        parts = [self.first_name, self.first_surname, self.second_surname]
        return " ".join(p.strip() for p in parts if p and p.strip())


class FlightOperator(TenantMixin, Base):
    """A FOREIGN operator under whose registration number this tenant sometimes flies.

    `tenant_settings.op_*` is still the default operator and is untouched:
    `Shoot.operator_id IS NULL` means «el titular de la cuenta», which is the
    behaviour of always and almost everybody's case.

    It exists because flying under somebody else's number **changes who answers
    to the authority**, and the dossier cannot assert what it does not know: the
    documents backing the operator registration are THAT operator's then, and we
    do not have them. See `dossier.py` and ADR-030.
    """

    __tablename__ = "flight_operators"
    __table_args__ = (UniqueConstraint("id", "tenant_id", name="uq_flight_operators_id_tenant"),)

    legal_name: Mapped[str] = mapped_column(String(200))
    doc_type: Mapped[str | None] = mapped_column(String(8))
    doc_number: Mapped[str | None] = mapped_column(String(30))
    #: The whole reason the table exists.
    registration_number: Mapped[str | None] = mapped_column(String(60))
    address: Mapped[str | None] = mapped_column(String(255))
    province: Mapped[str | None] = mapped_column(String(100))
    city: Mapped[str | None] = mapped_column(String(100))
    postal_code: Mapped[str | None] = mapped_column(String(10))
    phone: Mapped[str | None] = mapped_column(String(30))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(Text)


class Project(TenantMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("tenant_id", "slug"),
        ForeignKeyConstraint(
            ["client_id", "tenant_id"],
            ["clients.id", "clients.tenant_id"],
            name="fk_projects_client",
            ondelete="NO ACTION",
        ),
    )

    title: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(200))
    status: Mapped[ProjectStatus] = mapped_column(String(20), default=ProjectStatus.IDEA)
    #: **The client from before 0065, in free text, and it is no longer written.**
    #: It comes out in `ProjectOut` and is not in `ProjectIn`: whatever was
    #: already written is not thrown away (that would be irreversible), but it
    #: does not grow either. The studio shows it with the button that turns it
    #: into a record —`adopt_client`—, and on adopting it this column is set to
    #: `NULL`, because two places saying who the client is are two truths.
    #: Measured on 2026-08-12: zero rows with a value in local, stg and
    #: production.
    client: Mapped[str | None] = mapped_column(String(200))
    #: The client's record. Nullable on purpose: there are own projects, tests
    #: and speculative work, and forcing it to be filled in is the sure way to
    #: fill the portfolio with «varios», «-» and «yo».
    client_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    #: This particular job is under NDA. It is decided per PROJECT because the
    #: NDA is: you can have a nameable client and a piece of theirs that is not.
    client_confidential: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    logline: Mapped[str | None] = mapped_column(Text)
    storyline_md: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(Text)
    #: The storyboard's banner (migration 0147, #311): one wide image that sums
    #: the film up, drawn like a frame's sketch and served through the same
    #: watermark gate. Written only by `POST /projects/{id}/storyboard/banner`.
    banner_storage_key: Mapped[str | None] = mapped_column(String(500))
    banner_size_bytes: Mapped[int | None] = mapped_column(Integer)
    banner_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    banner_model: Mapped[str | None] = mapped_column(String(100))

    # `passive_deletes`: `shoots.project_id` is NOT NULL and `ON DELETE CASCADE`,
    # so the DATABASE takes the shoots with the project. Without it the ORM loaded
    # them and tried to set `project_id` to NULL, and deleting a project with
    # shoots answered 500 (pro, 2026-09-28).
    shoots: Mapped[list[Shoot]] = relationship(back_populates="project", passive_deletes=True)
    client_ref: Mapped[Client | None] = relationship(back_populates="projects")


class Location(TenantMixin, Base):
    __tablename__ = "locations"

    name: Mapped[str] = mapped_column(String(200))
    lat: Mapped[float | None]
    lon: Mapped[float | None]
    environment: Mapped[Environment] = mapped_column(String(30), default=Environment.RURAL)
    in_ctr: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    near_aerodrome: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    in_protected_area: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    # Autonomous community (CC.AA.) the MIR communication asks for. A property of
    # the place, so a shoot inherits it; picked by the user (see SPAIN_REGIONS).
    region: Mapped[str | None] = mapped_column(String(100))
    # Floor of each UAS geographical zone, in metres AGL, as published by ENAIRE
    # for THIS place (Santander: CTR 60, aerodrome 45). A flight capped below the
    # floor is not in the zone. NULL = unknown, which keeps the zone applicable.
    ctr_floor_m: Mapped[int | None] = mapped_column(Integer)
    aerodrome_floor_m: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)

    # --- Where the three boxes above come from (migration 0115, issue #260) ---
    # Until a location could hold AREAS they were only ever ticked by hand, which
    # is what `MANUAL` is and why it is the default of every row that already
    # existed. `MEASURED` means `derive_conditions` answered them from what the
    # areas cross; `OVERRIDE` means the measurement said one thing and the
    # operator says another, and migration 0115 refuses that state without a
    # written reason — contradicting a measurement without saying why is exactly
    # what nobody will be able to explain a year from now.
    #
    # **The permit engine reads the three booleans and nothing else**: its
    # contract does not move, because whoever signs a flight does not have to
    # learn where a datum came from for the same rule to apply to them.
    conditions_source: Mapped[ConditionsSource] = mapped_column(
        String(12), default=ConditionsSource.MANUAL, server_default="MANUAL"
    )
    override_reason: Mapped[str | None] = mapped_column(Text)


class LocationArea(TenantMixin, Base):
    """One area of the zone of operation: a polygon, or a circle stored as one.

    Issue #260, migration 0115. A location used to be a point; a shoot happens
    over hectares, so a location is one or several areas and the assessment is
    the WORST CASE over all of them.

    ## `geom` is deliberately NOT mapped, and every write goes through SQL

    The column is `geography(Polygon,4326)` and this project carries no
    `geoalchemy2` — `protected_areas`, the other PostGIS table, is not mapped here
    at all for the same reason. What that buys is that the geometry is built by
    the database (`ST_GeogFromText`) from one place, `routes/locations.py`, so
    there is exactly one definition of how a ring becomes a stored polygon; what
    it costs is that `session.add(LocationArea(...))` cannot work — the `NOT NULL`
    on `geom` refuses it, loudly and on the first attempt, which is the direction
    this trade-off is taken in.

    So this class is for READING the columns beside the geometry (the list, the
    name, the surface) and for the cascade to be visible in one place. The outline
    itself is read as GeoJSON with `ST_AsGeoJSON`, because that is what a map
    draws and a hex EWKB is not.

    `area_m2` is GENERATED by the database and never written: a surface the client
    sends is a surface that can disagree with the geometry it sits beside, and
    then there are two truths about one polygon.
    """

    __tablename__ = "location_areas"

    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[AreaKind] = mapped_column(String(10))
    #: The centre and the radius a circle was DRAWN with, kept beside the polygon
    #: it is stored as. Not redundancy: a 64-sided buffer read back as a circle
    #: answers 299,7 m where somebody wrote 300, and 299,4 the next time it is
    #: edited. `NULL` for a polygon, which migration 0115 holds as a `CHECK`.
    centre_lat: Mapped[float | None] = mapped_column(Float)
    centre_lon: Mapped[float | None] = mapped_column(Float)
    radius_m: Mapped[float | None] = mapped_column(Float)
    #: `GENERATED ALWAYS AS (ST_Area(geom)) STORED`, in SQUARE METRES because the
    #: column is `geography`. Read-only from here; see the class docstring.
    area_m2: Mapped[float] = mapped_column(Float, server_default=text("0"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["locations.id", "locations.tenant_id"],
            ondelete="CASCADE",
        ),
    )


class Equipment(TenantMixin, Base):
    __tablename__ = "equipment"

    category: Mapped[EquipmentCategory] = mapped_column(String(20))
    brand: Mapped[str | None] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(200))
    serial: Mapped[str | None] = mapped_column(String(100))
    weight_g: Mapped[int | None] = mapped_column(Integer)
    # EASA class marking the aircraft carries: C0..C6, or "LEGACY" for one that
    # explicitly has none. NULL = not recorded, which is NOT the same as LEGACY.
    eas_class: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[EquipmentStatus] = mapped_column(String(20), default=EquipmentStatus.OPERATIONAL)
    notes: Mapped[str | None] = mapped_column(Text)

    # --- Provenance of the two specs the permit engine reads (migration 0055) --
    # An aircraft does NOT have to be in our catalog. Registering one that is not
    # is the whole point of #78: an old drone, a home build or a brand we never
    # covered flies, gets a logbook, gets maintenance and goes on a shoot like
    # any other. What changes is what we may CLAIM about its numbers.
    #
    # `catalog_model_id` is the model this unit was recognised as — it survives
    # even when the operator corrects the weight, because knowing WHICH model it
    # is still useful. `specs_source` is the separate question of whether the
    # weight and class marking are still the catalog's. Both are derived
    # server-side by `catalog.resolve_specs_source`; neither is accepted from a
    # request body, because they are assertions about our own verification.
    catalog_model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("equipment_models.id", ondelete="SET NULL")
    )
    specs_source: Mapped[SpecSource] = mapped_column(
        String(10), default=SpecSource.USER, server_default=text("'UNKNOWN'")
    )

    # When the owner of THIS unit confirmed it physically carries the class label
    # (migration 0090, issue #232). NULL = nobody has answered, which is where
    # every row starts — confirming is an act somebody performs, exactly like
    # `permit_rules.lead_time_verified`.
    #
    # It exists because `specs_source` could not answer this and should not have
    # been asked to: it asserts OUR verification against the catalog row, and the
    # catalog describes the current production of a model, never an airframe. The
    # full comparison of the options is in `catalog.resolve_specs_source`.
    #
    # A DATE and not a boolean, and the Mavic 3 is why: its C1 label is a kit the
    # owner requests and sticks on, so a unit can stop being unmarked years after
    # it was bought. «Confirmado» with no date would be a claim that cannot go
    # stale, and this one can.
    #
    # Two things the database refuses (0090), so neither depends on a route
    # remembering: a `CATALOG` provenance over a real class marking with nobody
    # having confirmed it, and a confirmation hanging off an aircraft that has no
    # class marking to confirm.
    class_label_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # The day its owner says this unit was bought (migration 0141, issue #276).
    # NULL = not recorded, and no row was ever backfilled: `created_at` is when
    # the row was typed, not when the aircraft was paid for. A DATE because an
    # invoice carries a day, not an instant. «Not in the future» is refused by
    # the route, not by a CHECK — a constraint that reads the clock is not
    # immutable (see the migration).
    purchased_on: Mapped[date | None] = mapped_column(Date)

    #: The SHORT code its label's QR carries, `<origin>/q/<code>` (migration 0157,
    #: issue #371). Drawn by the DATABASE (`app_new_equipment_code()` is the
    #: column's default) and stamped by a trigger: a printed label never stops
    #: opening its piece. Never written from here — `FetchedValue` tells the ORM to
    #: read back what the database drew.
    code: Mapped[str] = mapped_column(Text, server_default=FetchedValue())
    #: The side of the square label the owner chose, in mm; `None` = automatic
    #: (`apps/web/src/lib/label-size.ts`). Written only by
    #: `PUT /v1/equipment/{id}/label-size`, never by the inventory's `PATCH`.
    label_size_mm: Mapped[int | None] = mapped_column(SmallInteger)

    # Controller, batteries and bags belong to a drone. Self-reference rather
    # than a new table: nothing existing changes.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("equipment.id", ondelete="SET NULL")
    )

    # UAS technical fields the MIR communication form asks for (drones only).
    registration: Mapped[str | None] = mapped_column(String(60))  # matrícula
    autonomy_min: Mapped[int | None] = mapped_column(Integer)
    autopilot: Mapped[str | None] = mapped_column(String(60))
    radio_band: Mapped[str | None] = mapped_column(String(60))
    color: Mapped[str | None] = mapped_column(String(60))
    lights: Mapped[str | None] = mapped_column(String(60))
    payload: Mapped[str | None] = mapped_column(String(120))
    vhf: Mapped[str | None] = mapped_column(String(60))
    transponder_s: Mapped[str | None] = mapped_column(String(60))
    emergency_equipment: Mapped[str | None] = mapped_column(String(120))
    forward_vision: Mapped[str | None] = mapped_column(String(120))

    # --- Manufacturer operating limits ---------------------------------------
    # What the maker publishes, so the weather verdict can talk about THIS
    # aircraft instead of "a typical multirotor". NULL means not published or not
    # recorded — never "no limit"; the engine falls back to the generic
    # thresholds and says which it used.
    #
    # `max_wind_ms` is WIND RESISTANCE, not max flight speed. Makers publish both
    # and they are different numbers.
    max_wind_ms: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    temp_min_c: Mapped[int | None] = mapped_column(SmallInteger)
    temp_max_c: Mapped[int | None] = mapped_column(SmallInteger)
    ip_rating: Mapped[str | None] = mapped_column(String(12))

    #: What has broken on this piece of kit (migration 0072). `selectin` on
    #: purpose: nearly every screen that shows a piece of equipment has to be
    #: able to say whether it is under repair, and a lazy load inside async code
    #: is not a slower query, it is a `MissingGreenlet`. `viewonly` for the same
    #: reason as `ShootCrew.member`: the two composite FKs of `repairs` share the
    #: `tenant_id` column, so without this SQLAlchemy would warn that two
    #: relationships write the same column and would pick one in silence.
    repairs: Mapped[list[Repair]] = relationship(viewonly=True, lazy="selectin")

    @property
    def open_repairs(self) -> int:
        """How many faults it has open RIGHT NOW.

        A repair is open while it has no closing date. `status` is not derived
        from this nor the other way round: `equipment.status` is the operator's
        declaration —a machine can be at the workshop for the scheduled service,
        with no fault at all— and deriving one from the other would create two
        truths about the same thing with neither of them always winning. Whoever
        warns before a shoot looks at both.
        """
        return sum(1 for r in self.repairs if r.closed_on is None)


shoot_equipment = Table(
    "shoot_equipment",
    Base.metadata,
    Column(
        "shoot_id",
        UUID(as_uuid=True),
        ForeignKey("shoots.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "equipment_id",
        UUID(as_uuid=True),
        ForeignKey("equipment.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Shoot(TenantMixin, Base):
    __tablename__ = "shoots"
    __table_args__ = (
        # Target of `shoot_crew`'s composite FKs. It is not a query index: it is
        # what lets the `tenant_id` be required to match at the same time.
        UniqueConstraint("id", "tenant_id", name="uq_shoots_id_tenant"),
        ForeignKeyConstraint(
            ["operator_id", "tenant_id"],
            ["flight_operators.id", "flight_operators.tenant_id"],
            name="fk_shoots_operator",
            ondelete="NO ACTION",
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    location_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("locations.id", ondelete="RESTRICT"))
    scheduled_date: Mapped[date] = mapped_column(Date)
    is_night: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    status: Mapped[ShootStatus] = mapped_column(String(20), default=ShootStatus.PLANNED)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(Text)

    # Operation details the MIR communication asks for.
    start_time: Mapped[time | None] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)
    max_height_m: Mapped[int | None] = mapped_column(Integer)
    operation_type: Mapped[OperationType | None] = mapped_column(String(10))

    #: Which operator THIS shoot flies under. `NULL` = the account holder, that
    #: is `tenant_settings.op_*`, which is the usual and almost everybody's.
    operator_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    #: What the crew needs a mobile network FOR at the pilot's point (issue #305,
    #: migration 0145). Values of `mobile_coverage.ConnectivityNeed`, in its
    #: order; empty = not said. Informational: it changes what the shoot reminds
    #: the pilot of and is never an input of the engine nor of the traffic light.
    connectivity_needs: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default=text("'{}'::text[]")
    )
    #: After the shoot, the network the pilot found (`CoverageObserved`), and a
    #: free note. Tenant data, never aggregated nor shared: turning it into
    #: community data is the owner's pending decision 5 of dossier #291.
    mobile_coverage_observed: Mapped[str | None] = mapped_column(Text)
    mobile_coverage_note: Mapped[str | None] = mapped_column(Text)

    project: Mapped[Project] = relationship(back_populates="shoots")
    location: Mapped[Location] = relationship()
    equipment: Mapped[list[Equipment]] = relationship(secondary=shoot_equipment)
    #: `viewonly` for the same reason as `ShootCrew.member`: the composite FK
    #: shares `tenant_id` with the shoot's own. It is read, not written here.
    operator: Mapped[FlightOperator | None] = relationship(viewonly=True)
    crew: Mapped[list[ShootCrew]] = relationship(
        back_populates="shoot", cascade="all, delete-orphan"
    )
    permit_requests: Mapped[list[PermitRequest]] = relationship(
        back_populates="shoot", cascade="all, delete-orphan"
    )
    checklist_items: Mapped[list[ChecklistItem]] = relationship(
        back_populates="shoot", cascade="all, delete-orphan"
    )


class ShootCrew(TenantMixin, Base):
    """Who does what on a shoot (migration 0068).

    The row that was missing: without it a shoot could only have the tenant's
    default pilot, and the MIR's Observers block had nowhere to come from.

    `signs` is who SIGNS the communication. It is not deduced from the order nor
    from the first of the list: on a long shoot whoever signs is not always
    whoever flies each leg, and that is literally what the procedure says.
    """

    __tablename__ = "shoot_crew"
    __table_args__ = (
        UniqueConstraint("shoot_id", "crew_member_id", name="uq_shoot_crew_persona"),
        # Both composite: a simple FK leaves a row of A hanging off another of B
        # perfectly writable, because referential actions do not go through RLS
        # (0039). Here what would hang off it is a person's name and document.
        ForeignKeyConstraint(
            ["shoot_id", "tenant_id"],
            ["shoots.id", "shoots.tenant_id"],
            name="fk_shoot_crew_shoot",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["crew_member_id", "tenant_id"],
            ["crew_members.id", "crew_members.tenant_id"],
            name="fk_shoot_crew_member",
            ondelete="NO ACTION",
        ),
    )

    shoot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    crew_member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    role: Mapped[CrewRole] = mapped_column(String(20))
    signs: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    notes: Mapped[str | None] = mapped_column(Text)

    shoot: Mapped[Shoot] = relationship(back_populates="crew")
    #: `viewonly` because the two composite FKs share the `tenant_id` column:
    #: without this SQLAlchemy warns that two relationships write the same column
    #: and would pick one in silence. This row's `tenant_id` is set by whoever
    #: creates it, always, and this relationship exists only to read the person.
    member: Mapped[CrewMember] = relationship(viewonly=True)


class Flight(TenantMixin, Base):
    """A flight as EXECUTED. `shoot_id` is optional on purpose: test flights and
    practice are real flights, and demanding an invented shoot for them is how a
    flight log stops being filled in."""

    __tablename__ = "flights"

    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    shoot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("shoots.id", ondelete="SET NULL"))
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("locations.id", ondelete="SET NULL")
    )
    flown_on: Mapped[date] = mapped_column(Date)
    place: Mapped[str | None] = mapped_column(String(200))
    start_time: Mapped[time | None] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)
    # Derived from start/end when known, but overridable: the real airborne time
    # is often read off the battery rather than the clock.
    duration_min: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    activity: Mapped[str | None] = mapped_column(String(200))
    pilot_name: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)

    # What an imported flight log brings (migration 0062). `NULL` across the whole
    # block means «esta fila se tecleó», which is a normal state and not a
    # half-finished import. `max_altitude_m` is above the TAKE-OFF point, not
    # above sea level.
    log_source: Mapped[str | None] = mapped_column(String(20))
    log_filename: Mapped[str | None] = mapped_column(String(255))
    #: Google encoded polyline, simplified to 120 vertices at most. The original
    #: CSV is not stored anywhere — see 0062.
    track_polyline: Mapped[str | None] = mapped_column(Text)
    #: Samples from the file BEFORE summarising them, so the 120 vertices are not
    #: read as if the flight had had 120 samples.
    track_points: Mapped[int | None] = mapped_column(Integer)
    max_altitude_m: Mapped[int | None] = mapped_column(Integer)
    max_distance_m: Mapped[int | None] = mapped_column(Integer)

    # --- The three honest gaps of `flight_stats.py`, closed (migration 0109) ---
    #
    # Wave 58b asked for these because the statistics screen could not answer
    # «cuánto se ha recorrido» and «a qué velocidad» without decompressing every
    # flight's blob, and could not draw a home point at all. Every one of the three
    # was ALREADY measured at import time and then thrown away: `travelled_m` and
    # `max_speed_kmh` live in the proposal, which `app_confirm_flight_import`
    # nulls, and the home point was recomputed on every replay read.
    #
    # `NULL` across the block is the normal state and it is not a half-finished
    # import: a hand-typed row has none of them, and a CSV or a DJI record whose
    # track never got a fix has no home point either.
    #
    # **The odometer, not the distance to the pilot.** `max_distance_m` above is
    # how far the aircraft got from the take-off point; this is the ground covered
    # sample by sample. The two are different numbers and the names are the ones
    # `flightlog.FlightLogSummary` and `djilog.DjiFlightSummary` already use, so
    # nothing maps between them.
    travelled_m: Mapped[int | None] = mapped_column(Integer)
    max_speed_kmh: Mapped[int | None] = mapped_column(Integer)
    #: The FIRST LOCATED point of the track — the take-off point the replay map
    #: draws the house on. `double precision` and not `numeric`: it is read off the
    #: encoded polyline, which carries 1e-5 degrees, and pretending to more
    #: precision than the source has is a figure that looks measured and is not.
    #:
    #: A fix at exactly (0, 0) is NOT a position, it is the samples before the GPS
    #: locked; `routes/logbook.py` skips them for the same reason `flightlog.py`
    #: and `routes/replay.py` do — taken as good they put the house in the Gulf of
    #: Guinea.
    home_lat: Mapped[float | None] = mapped_column(Float)
    home_lon: Mapped[float | None] = mapped_column(Float)

    # What only a DJI record brings (migration 0105). `NULL` across the whole
    # block is the normal state: it is what a hand-typed row and a CSV import
    # both leave. The serial numbers are the aircraft's OWN, read out of the
    # log, and they are NOT the same thing as `equipment.serial_number`, which
    # somebody typed — crossing the two is a feature, not a default.
    aircraft_name: Mapped[str | None] = mapped_column(String(60))
    aircraft_sn: Mapped[str | None] = mapped_column(String(32))
    battery_sn: Mapped[str | None] = mapped_column(String(32))
    camera_sn: Mapped[str | None] = mapped_column(String(32))
    rc_sn: Mapped[str | None] = mapped_column(String(32))
    app_version: Mapped[str | None] = mapped_column(String(20))
    #: The flight controller's, never the first component that announced itself.
    firmware: Mapped[str | None] = mapped_column(String(20))
    photo_count: Mapped[int | None] = mapped_column(Integer)
    video_seconds: Mapped[int | None] = mapped_column(Integer)

    # --- The pack that flew it, crossed with the inventory (migration 0108) ---
    #
    # `battery_sn` above is what the RECORD said; this is the row in `equipment`
    # whose `serial` matched it, and the two are deliberately both kept: the
    # serial is a measurement that never changes, the link is a claim about our
    # inventory today and it can be corrected, unlinked, or arrive months later
    # when somebody finally registers the pack. Deriving one from the other on
    # every read would have meant a join against a `varchar` on every screen that
    # lists flights, and a flight whose battery was re-serialised would silently
    # change which pack it belonged to.
    #
    # `SET NULL` and not `RESTRICT`, unlike `equipment_id`: a flight cannot exist
    # without the aircraft it was flown with, and it can perfectly well exist
    # after the battery has been thrown away — which is the normal end of a
    # battery's life and must not be a reason a flight cannot be deleted from the
    # inventory screen.
    battery_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("equipment.id", ondelete="SET NULL")
    )

    # What the PACK said about itself during this flight (migration 0108, #245).
    # `NULL` across the block is the normal state: a typed row and a CSV import
    # both leave it, and so does a DJI record whose raw half did not arrive.
    #
    # **The health percentage is NOT here on purpose.** It is
    # `full / designed`, computed at read time by
    # `aerset_domain.djilog.BatteryHealth.health_pct`: stored, it would be a
    # number whose denominator can go missing without the number changing, and
    # «0 % de salud» is the one figure on this screen that sends somebody to buy a
    # battery that is fine.
    #
    # The capacities are mAh as the pack reports them, already divided by the
    # x256 fixed point of `SmartBatteryStatic` — see `djilog`'s section 3, where
    # the measurement is. A raw 627.200 in this column would read as 627 Ah.
    battery_cycles: Mapped[int | None] = mapped_column(Integer)
    battery_full_capacity_mah: Mapped[int | None] = mapped_column(Integer)
    battery_designed_capacity_mah: Mapped[int | None] = mapped_column(Integer)
    #: Volts, three decimals. The worst spread between live cells over the whole
    #: flight — a property of the pack, whereas the spread at one instant is a
    #: property of when somebody looked. `numeric` and not `float`: it is compared
    #: against `djilog.CELL_DEVIATION_ALERT_V` and a binary float would make that
    #: comparison depend on which side did it.
    battery_max_cell_deviation_v: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    battery_max_temperature_c: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))

    # What a person calls this flight, for the replay screen (migration 0106).
    # `NULL` is the normal state and it is not an empty name: a flight is
    # identified by its date and its aircraft, and a row nobody has renamed must
    # not read as one somebody blanked.
    display_name: Mapped[str | None] = mapped_column(String(120))
    #: `#rrggbb`. The `CHECK` of 0106 accepts either case — a colour picker emits
    #: `#FF0000` and the schema has no business having an opinion about that — and
    #: the API lowercases, so what is stored has one shape.
    color: Mapped[str | None] = mapped_column(String(7))

    #: `foreign_keys` and it is NOT decoration since migration 0108: `battery_id`
    #: is a SECOND foreign key from this table to `equipment`, so without this
    #: SQLAlchemy raises `AmbiguousForeignKeysError` at mapper configuration —
    #: i.e. the API does not start. It is the same family as the warning written
    #: at `Equipment.repairs` and at `ShootCrew.member`, and the loud version of
    #: it: here it cannot be got wrong in silence.
    #:
    #: **There is deliberately no `battery` relationship beside it.** Nothing
    #: needs one: `routes/battery_health.py` asks the question the other way round
    #: (given a pack, which flights), and a second relationship into the same
    #: table would be a second way to reach a row that the composite key of 0108
    #: already reaches — with `lazy` semantics to get wrong in async code, which
    #: is a `MissingGreenlet` and not a slow query (issue #181).
    equipment: Mapped[Equipment] = relationship(foreign_keys=[equipment_id])


class FlightTelemetry(Base):
    """The dense telemetry of ONE flight, in ONE row (migration 0105, issue #243).

    The access pattern is «write once, read the whole flight», which is why
    there is no time series to query here: there is a blob. `blob` is
    `replay.v1` — a JSON header plus typed arrays, gzipped — written and read by
    `aerset_domain.djilog.encode_replay` / `decode_replay`, which live
    together on purpose.

    **`pilot_blob` is a column of its own so it can be deleted on its own.**
    Where the aircraft was is a machine's position; where the CONTROLLER was is
    a person's, and the pilot has to be able to withdraw it without rewriting
    the flight. Inside the same blob that would have meant decompressing,
    rewriting and recompressing — an operation nobody writes, and therefore one
    that never happens.

    It is NOT a `TenantMixin`: the primary key is the flight, one row per
    flight, and an `id` of its own would be a second way to name the same thing.
    """

    __tablename__ = "flight_telemetry"

    flight_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, index=True)
    #: The measured sampling rate of this record, not a setting: it is what
    #: makes the screen's time axis legible.
    sample_hz: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    point_count: Mapped[int] = mapped_column(Integer)
    blob: Mapped[bytes] = mapped_column(LargeBinary)
    pilot_blob: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        # Composite, and it is the correction 0061 made to `agent_messages`: with
        # a plain FK a telemetry row of tenant A hanging off tenant B's flight is
        # writable, and deleting B's flight takes it with it WITHOUT going
        # through any policy — a referential action does not pass through RLS.
        ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
        ),
    )


class FlightEvent(TenantMixin, Base):
    """Something that HAPPENED during a flight, at a millisecond (0105).

    A row each, because this is the half that gets QUERIED: the screen's
    timeline filters by severity and jumps one by one. `code` is a stable
    identifier and `message` is what gets shown — two fields and not one, for
    the reason `errors.Coded` writes down: a key derived from a sentence stops
    being stable the moment somebody fixes a typo.
    """

    __tablename__ = "flight_events"

    flight_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    #: Milliseconds from the first frame — the same origin as the blob's `t_ms`.
    #: Two clocks for one timeline part company.
    t_ms: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(24))
    severity: Mapped[str] = mapped_column(String(10))
    code: Mapped[str] = mapped_column(String(60))
    message: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
        ),
    )


class FlightTag(TenantMixin, Base):
    """One word somebody —or the importer— put on a flight (migration 0108, #245).

    A row per tag and not a `text[]` on `flights`, and the reason is the QUERY:
    `GET /v1/flights?tag=` filters the logbook by one, and a filter over an array
    column either scans every flight or needs a GIN index that then has to be kept
    in step with a `CHECK` nobody can write against an array's elements. A row also
    gives each tag its own `kind` — which is the field the screen needs in order not
    to offer «borrar» on a tag the importer will write again on the next import.

    **`kind` is `auto` or `manual` and the two are not interchangeable.** An
    automatic tag is a claim about what the record measured (this flight reached 50
    km/h; the aircraft came home because of the battery) and a re-import must be
    able to write it again without a person's edit standing in the way; a manual one
    is a person's word about their own flight and nothing may overwrite it. So
    `set_flight_tags` replaces only the manual ones, and a manual tag may not take
    an automatic key — otherwise the next confirm would silently adopt it.

    The composite foreign key for the fifteenth time (`test_composite_fks.py`):
    with a plain one a tag of tenant A hanging off tenant B's flight is writable,
    and deleting B's flight takes it with it WITHOUT going through any policy,
    because a referential action does not pass through RLS (measured in 0039).
    """

    __tablename__ = "flight_tags"

    flight_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    #: Lower case, no spaces: it travels as a URL parameter. `djilog.TAG_PATTERN`
    #: is the shape and the `CHECK` of 0108 is the frontier.
    tag: Mapped[str] = mapped_column(String(40))
    #: `auto` | `manual`. See the class docstring — the `CHECK` is in 0108.
    kind: Mapped[str] = mapped_column(String(6))

    __table_args__ = (
        # One flight cannot carry the same word twice, whoever wrote it. It is also
        # what makes `ON CONFLICT DO NOTHING` the right shape for the importer: a
        # re-confirm of the same record writes nothing rather than a second row.
        UniqueConstraint("flight_id", "tag", name="uq_flight_tags_flight_tag"),
        ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
        ),
    )


class FlightPhoto(TenantMixin, Base):
    """A JPEG the DJI record carried inside it (0105).

    The bytes go to the bucket like a document's and the row stays here; the
    format keeps at most four of them, and `slot` is the only thing that orders
    them. **There is no per-photo timestamp in the format**, so `t_ms` is `NULL`
    rather than invented — the screen places the marker by the `isPhoto` pulse
    of the series instead.
    """

    __tablename__ = "flight_photos"

    flight_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    slot: Mapped[int] = mapped_column(SmallInteger)
    t_ms: Mapped[int | None] = mapped_column(Integer)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    storage_key: Mapped[str] = mapped_column(String(300))
    size_bytes: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("flight_id", "slot", name="uq_flight_photos_slot"),
    )


class FlightImportJob(TenantMixin, Base):
    """One DJI import, from the upload to the pilot's confirmation (0105, #242).

    **It proposes; it does not create** (ADR-026). The row a pilot confirms is
    still written by a person through the form that already exists — the log
    knows when and where, not with which aircraft or for which shoot.

    ## Why the work is HELD here instead of parsed twice

    Decrypting costs one keychain request to DJI per record, and that quota is
    documented nowhere (#242). So the parse happens once and its result waits in
    `proposal`, `events`, `photos`, `telemetry` and `pilot_telemetry` until the
    pilot confirms; confirming is copying rows. The other exit — parse again on
    confirmation — puts a third party's availability in the one moment the
    product must not break: after somebody has already said yes.

    What it costs is written down rather than glossed: the telemetry of a flight
    that may never exist, alive for N days. The worker's purge is what bounds
    it, and the cascade from `organization` is what makes it fall with the
    account.

    ## The columns the API may write are SIX, and the database says so

    `tenant_id`, `user_id`, `object_key`, `original_filename`, `consented_at`
    and `log_sha256`. Everything else — the status, the proposal, the telemetry
    and the error code — is the worker's, enforced by a column-scoped `GRANT`
    rather than by convention. Without that, the application role could write a
    row with a fabricated proposal and nothing could tell it from one that came
    out of the decryption.

    **`consented_at` is one of the six and stopped being written on 2026-09-09**
    (ADR-026's amendment 3): the upload asks for no consent, so every row from
    that date carries NULL there and migration 0111 is what lets it. The column
    and its `GRANT` stay: the rows written before that date DO hold a stamp, and
    that stamp is the evidence that the consent this product used to require was
    actually given for those files. Dropping a column in the same wave that
    stops writing it destroys history to save nothing.
    """

    __tablename__ = "flight_import_jobs"

    user_id: Mapped[str | None] = mapped_column(Text, ForeignKey("user.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(12), server_default="queued")
    #: The TEMPORARY `.txt` in the bucket. The job deletes it when it finishes,
    #: whatever happens, and this goes to `NULL` in the same statement that says
    #: the job finished — because by then it is not there.
    object_key: Mapped[str | None] = mapped_column(String(300))
    original_filename: Mapped[str | None] = mapped_column(String(255))
    #: sha256 of the file. NOT a keychain cache (see migration 0105): it is what
    #: lets two imports of the same flight be recognised without storing the file.
    log_sha256: Mapped[str | None] = mapped_column(String(64))
    #: HISTORY, and no longer written. Until 2026-09-09 the upload required a
    #: consent and this stamped when it was given; ADR-026's amendment 3 retired
    #: it, so new rows are NULL and the old ones keep their evidence. Nullable
    #: since migration 0111 — see the header for why the column is not dropped.
    consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    proposal: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    events: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    photos: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    telemetry: Mapped[bytes | None] = mapped_column(LargeBinary)
    pilot_telemetry: Mapped[bytes | None] = mapped_column(LargeBinary)
    #: A key of the refusal catalogue (`dji.unavailable`, …), never a sentence:
    #: the sentence is composed by `refusal()` in the reader's language.
    error_code: Mapped[str | None] = mapped_column(String(60))
    #: Which flight this import BECAME (migration 0106). Written by
    #: `app_confirm_flight_import` in the same statement that marks the job
    #: `confirmed`, and by the dedupe definer on a repeat of a record that had
    #: already become one.
    #:
    #: **It is what makes the author of an import visible**, which is the whole
    #: reason it exists: `routes/replay.py` shows the pilot's own position to «the
    #: author and the owner», and until this column there was nothing to join, so
    #: the rule shipped as owner-only and failing closed.
    flight_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("flights.id", ondelete="SET NULL")
    )
    #: The earlier job this one is a repeat of (0106). A record recognised by its
    #: `log_sha256` is not read again and does not ask DJI for anything; it ends
    #: `duplicate` pointing either at the flight it already became (`flight_id`) or
    #: at the proposal still waiting (this).
    duplicate_of: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("flight_import_jobs.id", ondelete="SET NULL")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MaintenanceLog(TenantMixin, Base):
    """Maintenance record for one aircraft. Accumulated hours come from the
    flight log, not from typing; the next service may be due by date, by hours,
    or both — whichever arrives first."""

    __tablename__ = "maintenance_logs"

    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id", ondelete="CASCADE"))
    performed_on: Mapped[date] = mapped_column(Date)
    kind: Mapped[str | None] = mapped_column(String(60))
    # Snapshot at service time, so the record still means something later.
    total_minutes_at: Mapped[int | None] = mapped_column(Integer)
    tasks: Mapped[str | None] = mapped_column(Text)
    next_due_date: Mapped[date | None] = mapped_column(Date)
    next_due_minutes: Mapped[int | None] = mapped_column(Integer)
    performed_by: Mapped[str | None] = mapped_column(String(200))
    released_by: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    #: Which fault this service came out of (migration 0072). NULL is the normal
    #: case: a scheduled service comes out of none. It is the ONLY bridge between
    #: the two books and it goes in this direction on purpose — whoever moves the
    #: next service's threshold is still this row, so there are not two writers of
    #: the same number. See 0072's header.
    repair_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    equipment: Mapped[Equipment] = relationship()


class Repair(TenantMixin, Base):
    """A fault and what was done about it (migration 0072, issue #113).

    It is NOT a maintenance entry. Maintenance is planned —every so many hours,
    every so many months— and `maintenance_logs` is its book. This HAPPENS, and
    what matters about it is something else: what failed, what part went in, who
    fitted it, what it cost and from when the machine could fly again.

    It hangs off the whole of `equipment` and not only off aircraft: a swollen
    battery or a controller with a broken stick are exactly what has to be
    written down.

    **It moves no threshold on its own.** The case that does exist —the workshop
    that takes advantage of the fault to do the service— is picked up by
    `maintenance_logs.repair_id`, which leaves the threshold where it was: on the
    maintenance row. And it writes neither `weight_g` nor `eas_class`: the permit
    engine reads them and they have a single writer, which also derives
    `specs_source`. `affects_specs` is the CHECKBOX that says they have to be
    gone and corrected.
    """

    __tablename__ = "repairs"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_repairs_id_tenant"),
        # Both composite: a simple FK leaves a repair of A hanging off B's machine
        # perfectly writable, because referential actions do not go through RLS
        # (0039, repeated in 0061, 0065 and 0068).
        ForeignKeyConstraint(
            ["equipment_id", "tenant_id"],
            ["equipment.id", "equipment.tenant_id"],
            name="fk_repairs_equipment",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["crew_member_id", "tenant_id"],
            ["crew_members.id", "crew_members.tenant_id"],
            name="fk_repairs_crew_member",
            ondelete="NO ACTION",
        ),
    )

    equipment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    reported_on: Mapped[date] = mapped_column(Date)
    #: NULL = open, and that is all the state that is needed. A status column
    #: would be the same information twice and with two ways of ending up half
    #: done.
    closed_on: Mapped[date | None] = mapped_column(Date)
    failure: Mapped[str] = mapped_column(Text)
    work_done: Mapped[str | None] = mapped_column(Text)
    repaired_by: Mapped[RepairedBy] = mapped_column(String(20))
    #: The crew person who did it, LINKED. The name is not copied: a copy
    #: survives the deletion of the record, and suppressing somebody has to take
    #: with it whatever says who they are.
    crew_member_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    #: The external workshop. It is not a person, so free text is the right thing.
    workshop: Mapped[str | None] = mapped_column(String(200))
    #: In CENTS of a euro. Nothing to do with `costs.py`'s nanoeuros: that
    #: measures what a call to a model costs us, this is an invoice somebody
    #: writes.
    cost_cents: Mapped[int | None] = mapped_column(Integer)
    invoice_ref: Mapped[str | None] = mapped_column(String(120))
    affects_specs: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(Text)

    #: `viewonly` for the same reason as `ShootCrew.member`: the child's
    #: composite FKs share `tenant_id` with the tenant's. A line's `tenant_id` is
    #: set by whoever creates it, always.
    parts: Mapped[list[RepairPart]] = relationship(viewonly=True, lazy="selectin")
    equipment: Mapped[Equipment] = relationship(viewonly=True, overlaps="repairs")
    member: Mapped[CrewMember | None] = relationship(viewonly=True)


class RepairPart(TenantMixin, Base):
    """A part that went into a repair (migration 0072).

    `part_equipment_id` is the fourth point of issue #113's «hecho cuando»: a
    battery or a controller have their own serial and are `equipment` in this
    product, so they are LINKED instead of described in text. NULL is the normal
    case —an arm or a propeller are not inventory— and then `serial` is the only
    place the number is written down.

    **It carries no cost.** The repair's is in `repairs.cost_cents` and only
    there: two money columns force answering «¿el total incluye las piezas?» on
    every screen, which is where two truths come apart.
    """

    __tablename__ = "repair_parts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["repair_id", "tenant_id"],
            ["repairs.id", "repairs.tenant_id"],
            name="fk_repair_parts_repair",
            ondelete="CASCADE",
        ),
        # `NO ACTION`: deleting from the inventory something recorded as a
        # replaced part is refused by counting it, instead of leaving the line
        # pointing at nothing.
        ForeignKeyConstraint(
            ["part_equipment_id", "tenant_id"],
            ["equipment.id", "equipment.tenant_id"],
            name="fk_repair_parts_equipment",
            ondelete="NO ACTION",
        ),
    )

    repair_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    description: Mapped[str] = mapped_column(String(200))
    part_equipment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    serial: Mapped[str | None] = mapped_column(String(100))

    part_equipment: Mapped[Equipment | None] = relationship(viewonly=True)


class Document(TenantMixin, Base):
    """An operator document plus the expiry that causes trouble.

    The bytes are not here: `storage_key` points into the configured storage
    backend, so the table stays small and swapping backends is not a migration.

    Dates may be typed or suggested by OCR. `confirmed` is what separates the
    two, and until it is true the UI must present them as a suggestion.
    """

    __tablename__ = "documents"
    __table_args__ = (
        # The target of `document_equipment`'s composite key (migration 0142).
        UniqueConstraint("id", "tenant_id", name="uq_documents_id_tenant"),
        # Composite, like all of 0068's. `NO ACTION`: deleting a person with
        # papers of theirs is refused by naming them, instead of leaving the PDF
        # of their ID filed with no owner (`SET NULL`) or deleting the row and
        # leaving the object in the bucket (`CASCADE`, which the worker's sweep
        # does not pick up because it only touches ephemerals).
        ForeignKeyConstraint(
            ["crew_member_id", "tenant_id"],
            ["crew_members.id", "crew_members.tenant_id"],
            name="fk_documents_crew_member",
            ondelete="NO ACTION",
        ),
    )

    category: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    equipment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("equipment.id", ondelete="SET NULL")
    )
    #: WHOSE this paper is (migration 0068). Without this «cada piloto con sus
    #: certificados» could not be said: the only tie was `equipment_id`, to an
    #: aircraft. `NULL` means «del operador / sin asignar», which is the state of
    #: everything uploaded so far and the right one for a company policy.
    crew_member_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    #: The free text from before 0068. It stays: nothing is thrown away, and for
    #: a paper that is not a crew person's it is still the only place to say
    #: whose name it is in.
    holder: Mapped[str | None] = mapped_column(String(200))
    #: Who issues it. On an insurance it is the COMPANY, and with `doc_number`
    #: (the policy) it completes what has to be sayable about a policy without
    #: opening the PDF. Suggested by the automatic reading like the dates: until
    #: `confirmed` is true, it is a proposal (migration 0066).
    issuer: Mapped[str | None] = mapped_column(String(200))
    doc_number: Mapped[str | None] = mapped_column(String(120))
    issued_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    storage_key: Mapped[str] = mapped_column(String(500))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    ocr_status: Mapped[str] = mapped_column(String(20), default="PENDING", server_default="PENDING")
    ocr_extracted: Mapped[dict | None] = mapped_column(JSONB)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    notes: Mapped[str | None] = mapped_column(Text)


class DocumentEquipment(Base):
    """A policy NAMES a piece of kit (migration 0142, issue #281).

    What the owner says the paper names — never a claim of ours that the unit is
    insured. Many to many: a fleet policy names several aircraft, and one aircraft
    can be named by an RC policy and a hull policy at once. Both keys composite,
    so a row of tenant A cannot hang off B's policy or B's drone (referential
    actions skip RLS, 0039). Only `INSURANCE` papers may carry links; the route
    enforces it and the coverage read filters on it again.
    """

    __tablename__ = "document_equipment"
    __table_args__ = (
        PrimaryKeyConstraint("document_id", "equipment_id", name="pk_document_equipment"),
        ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["documents.id", "documents.tenant_id"],
            name="fk_document_equipment_document",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["equipment_id", "tenant_id"],
            ["equipment.id", "equipment.tenant_id"],
            name="fk_document_equipment_equipment",
            ondelete="CASCADE",
        ),
    )

    tenant_id: Mapped[str] = mapped_column(Text, ForeignKey("organization.id", ondelete="CASCADE"))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    equipment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Notification(TenantMixin, Base):
    """A warning waiting on the panel, written by the scheduled jobs.

    `dedupe_key` is what keeps a daily job from becoming noise: one row per
    subject and stage, so re-running creates nothing new. Noise is how a real
    warning gets ignored.
    """

    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("tenant_id", "dedupe_key", name="uq_notifications_dedupe"),)

    kind: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(20), default="INFO", server_default="INFO")
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(Text)
    href: Mapped[str | None] = mapped_column(String(300))
    dedupe_key: Mapped[str] = mapped_column(String(200))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserNotification(Base):
    """A warning that belongs to a PERSON, not to a studio (migration 0099).

    The sibling of `Notification`, and the difference is the frontier: this one
    keys its RLS off `app.user_id` and carries no `tenant_id`, because what lives
    here —today the job-board alerts (#231, F3)— is a person's and reaches them
    whether or not they have an active studio. It is the third class of data, of
    `job_candidate_prefs` and `user_survey`.

    It is written ONLY by the platform, through `app_platform_notify_user()`: the
    application role has SELECT (read mine) and UPDATE (mark read) and neither
    INSERT nor DELETE, so this model never creates or deletes a row. Since
    migration 0117 that UPDATE is scoped to the `read_at` column, so `mailed_at`
    —the worker's bookkeeping— cannot be written from here either. The bell
    reads it beside `Notification` and sums the two counts (see
    `routes/notifications.py`).
    """

    __tablename__ = "user_notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key", name="uq_user_notifications_dedupe"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(20), default="INFO", server_default="INFO")
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(Text)
    href: Mapped[str | None] = mapped_column(String(300))
    dedupe_key: Mapped[str] = mapped_column(String(200))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: When this bell also left as a mail (migration 0117). NULL is «it has not»,
    #: and the worker —which connects as the OWNER— is the only writer: after 0117
    #: the application role holds `UPDATE` on `read_at` alone, so this column is
    #: read-only from the API however the model is used.
    mailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DevicePushToken(Base):
    """One handset that can be rung, bound to the credential it holds (0118).

    The fourth place a bell reaches, after the panel, the person's own list and
    the inbox — and the only one that reaches somebody who is not looking at a
    screen. Written by `POST /v1/devices/push-token`, read by
    `apps/worker/.../jobs/notice_push.py`, and forgotten either explicitly (the
    phone unlinks) or by the FK cascade when its credential row goes.

    **The row hangs off `extension_token_id` and that is what the table is for.**
    A push token is a property of an INSTALL holding a credential and not of a
    person: the same handset re-linked to a colleague must not keep receiving the
    first person's bells. Revoking a credential does NOT delete its row
    (`routes/extension.py`: «revoked, not deleted»), so the sweep joins
    `extension_tokens` and skips a revoked one rather than trusting the cascade.

    **It never INSERTs through this model.** The application role holds `SELECT`
    and `DELETE` only: the upsert has to see a row a person cannot see — the same
    handset registered to somebody else yesterday — so it goes through
    `app_register_push_token`, a `SECURITY DEFINER` behind 0052's switch. The
    reasoning is in migration 0118's header.
    """

    __tablename__ = "device_push_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    tenant_id: Mapped[str] = mapped_column(
        Text, ForeignKey("organization.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    extension_token_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("extension_tokens.id", ondelete="CASCADE"), nullable=False
    )
    #: Expo's own opaque string, `ExponentPushToken[...]`. Globally unique: two
    #: rows for one token would be two studios believing they own one lock screen.
    push_token: Mapped[str] = mapped_column(Text, unique=True)
    platform: Mapped[str] = mapped_column(String(8))
    #: What build registered, for a report about a phone. Nullable: a client that
    #: does not send it is answered, because a version is not a credential.
    app_version: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class UsageEvent(Base):
    """One metered action, for the monthly AI quotas.

    Append-only and deliberately NOT a TenantMixin: it has no `updated_at`
    because nothing ever updates a usage row, and no FK to what it references
    because the record of a paid call must outlive the shoot it was about.
    """

    __tablename__ = "usage_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        Text, ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(40))
    ref_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    # --- What it cost, in NANO-euros -------------------------------------------
    # Not cents: one assistant answer costs about 0.0004 €, which rounds to zero
    # in cents, so a month of them would report as free. See `aerset_domain
    # .costs` for the measurement and for why reasoning tokens are counted apart.
    #
    # All nullable: rows written before cost tracking have no cost, and a default
    # of 0 would assert a fact we do not have — "unknown" and "free" are
    # different answers and only one of them is safe to sum.
    model: Mapped[str | None] = mapped_column(String(60))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    #: Billed as output. Its own column because on a measured call it was 184
    #: tokens against 1 of visible answer — 99% of the bill.
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_nanoeuros: Mapped[int | None] = mapped_column(BigInteger)
    #: The SECONDS of audio a voice row carries, in milliseconds (migration 0151):
    #: the unit of the premium voice quota. `None` on every other kind.
    audio_ms: Mapped[int | None] = mapped_column(Integer)
    #: The BYTES a media download row carries (migration 0161, issue #383): the
    #: unit of the monthly download cap. `None` on every other kind.
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    #: The prices as they stood for THIS call. History must not move when the
    #: vendor reprices.
    unit_prices: Mapped[dict | None] = mapped_column(JSONB)


class ExtensionToken(TenantMixin, Base):
    """A revocable device credential: the browser extension's, and the phone's.

    Only the SHA-256 hash is stored: a leaked database must not hand out working
    credentials. The plaintext exists once, in the response that created it.

    ## Since migration 0120 a row is a FAMILY and not a string (carril B)

    `docs/decisiones/acceso-movil-dossier.md` §2.2 measured the hole this shape
    closes: `last_used_at` is ONE timestamp that is overwritten, so two devices
    using one copied credential look exactly like one busy device. Nothing in the
    old shape could ever notice a copy.

    A row is now the HEAD of a family and it keeps its `id` for ever — which is
    what lets `device_push_tokens.extension_token_id` (0118) and
    `DELETE /v1/extension-tokens/{id}` go on pointing at the same thing across
    every rotation. Each spent refresh leaves a TOMBSTONE: a sibling row carrying
    only the old `refresh_hash`, already revoked, with `replaced_by` pointing back
    at the head. Presenting a refresh that matches a tombstone is the copy showing
    itself, and the answer is to revoke the whole `family_id`, the live head
    included.

    **Four states a row can be in, and only the first two answer a bearer:**

    - *legacy* — `refresh_hash IS NULL`, `expires_at IS NULL`. The extension's
      credential and any phone linked before wave 75. Behaves exactly as it did.
    - *head* — `token_hash` is a live `aea_`, `refresh_hash` a live `aer_`,
      `family_id = id`, `replaced_by IS NULL`.
    - *pending* — minted by `POST /v1/link/code` and not yet redeemed:
      `token_hash IS NULL`, `link_code_hash` set. **It answers no bearer at all**,
      which is why `token_hash` had to become nullable.
    - *tombstone* — `replaced_by IS NOT NULL`, `revoked_at` set, `token_hash
      IS NULL`. A receipt, not a credential.

    Since migration 0148 a *legacy* row can also be a **review demo**
    (`review_demo`): the App Review link, redeemed by `POST /v1/auth/upgrade`
    WITHOUT being spent — each redemption is a new *head* whose `born_from`
    points back at it. A `CHECK` keeps the demo a legacy row for life.
    """

    __tablename__ = "extension_tokens"

    user_id: Mapped[str] = mapped_column(Text, ForeignKey("user.id", ondelete="CASCADE"))
    #: The ACCESS secret's hash. **Nullable since 0120**, and the nullability is
    #: the honest spelling of two states that have no access token: a row minted
    #: as a link code and not yet redeemed, and a tombstone. `NULL` matches no
    #: `WHERE token_hash = :h`, so neither is reachable as a bearer by
    #: construction rather than by a filter somebody has to remember.
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120), default="Extensión", server_default="Extensión")
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    #: When the ACCESS secret stops being valid, whatever the idle window says.
    #: `NULL` on a legacy row and that is the whole of B5 rule (a): no absolute
    #: expiry, ninety days of idle, exactly as before.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: The REFRESH secret's hash, on a head; the SPENT one, on a tombstone. Unique
    #: across both, which is what makes «this refresh has already been used» a
    #: lookup and not a scan.
    refresh_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    #: The head's own id, shared by every tombstone it has left behind. `NULL` on
    #: a legacy row: a credential that never rotated has no family to revoke.
    family_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    #: On a tombstone, the head that superseded this refresh. `NULL` on everything
    #: that is still current, which is why the studio's list filters on it.
    replaced_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    #: How many times this family has rotated. 1 at first redemption, +1 per
    #: refresh. It is bookkeeping and never a gate — nothing is refused for having
    #: the wrong number — but it is the only place that says «this phone has
    #: refreshed four hundred times», which is what a family worth looking at
    #: looks like.
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    #: The one-time code the QR carries (B2), hashed like everything else here.
    #: Cleared on redemption, which is what makes it one-time: a second scan of
    #: the same photo finds no row and is refused as `invalid`.
    link_code_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    #: Ten minutes after minting (`LINK_CODE_TTL_S`). What makes a PHOTO of the QR
    #: expire, which is §2.5 of the dossier and the reason B2 exists.
    link_code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    #: What the DEVICE proved about itself when this credential was minted
    #: (carril C1, migration 0122). An `app_attest.Attested.as_document()`:
    #: platform, environment, key id, the attested public key, Apple's receipt
    #: and the app id it was checked against. **`NULL` is the ordinary state and
    #: a fact, not a gap** — a legacy `aex_`, the browser extension's credential
    #: and every phone linked before this wave have no attestation and never
    #: will.
    #:
    #: It is written on the PENDING row, before redemption, so a credential can
    #: never be minted un-attested; and 0120 redeems IN PLACE, so it stays
    #: attached to the family through every rotation. The `platform` field is
    #: the seam for Play Integrity, which is out of C1.
    #:
    #: **Carril C2 (2026-09-12) writes a CHILD of this document and never over
    #: it**: `attestation.assertion = {counter, verified_at}`, the replay floor of
    #: the App Attest assertion `POST /v1/auth/refresh` now demands from a family
    #: that attested. It is a sibling rather than an overwrite of `counter`
    #: because that one is the MINT's counter —zero by Apple's sixth check— and a
    #: recorded fact; and it lives in this `jsonb` rather than in a column of its
    #: own, which is what let C2 happen with no migration at all.
    attestation: Mapped[dict | None] = mapped_column(JSONB)
    #: The one-time nonce the phone asks Apple to attest against. **Plaintext,
    #: and that is the one place this table does not hash** — the server has to
    #: compute `SHA256(challenge)` to check what Apple signed, so a hash would
    #: make the check impossible rather than safer. It opens nothing on its own.
    #: Cleared by `app_spend_link_challenge` (migration 0122) in the same statement
    #: that HANDS IT BACK, which is what makes it one-time by construction rather
    #: than by a clause somebody has to remember.
    attest_challenge: Mapped[str | None] = mapped_column(Text)
    #: Five minutes after issuing (`ATTEST_CHALLENGE_TTL_S`), so a nonce can
    #: never outlive the ten-minute link code it belongs to.
    attest_challenge_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    #: **The App Review demo link (migration 0148).** A legacy `aex_` that
    #: `POST /v1/auth/upgrade` redeems WITHOUT spending: every redemption inserts
    #: a new family (`born_from` = this row) and this row stays exactly as it was,
    #: so the link in the review notes works for the second reviewer and for a
    #: resubmission. `ck_extension_tokens_review_demo_is_legacy` keeps it a legacy
    #: row for life. **The application role cannot write this column** (column
    #: privileges, 0148); it is minted by the owner with
    #: `python -m aerset_api.scripts.review_demo`. No Python-side default on
    #: purpose: an ORM `INSERT` that named the column would be refused.
    review_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    #: On a family redeemed from a demo, the demo it was born from. Revoking the
    #: demo revokes every family that points here — a trigger does it
    #: (`app_revoke_review_demo_families`), so the four ways a row gets
    #: `revoked_at` all cascade and not only the studio's route.
    born_from: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("extension_tokens.id", ondelete="CASCADE")
    )


class PermitRule(Base):
    """Permit rule catalog.

    `tenant_id IS NULL` = platform-maintained global rule, visible to every
    tenant and editable only by Aerset. A tenant row either adds a private
    rule or overrides a global one (same code, tenant_id set).
    """

    __tablename__ = "permit_rules"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(50))
    # An impediment rather than a procedure: the operation as planned is not legal.
    blocking: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    title: Mapped[str] = mapped_column(String(200))
    # The title in the other languages, `{"en": "…"}` (migration 0164). The Spanish
    # `title` stays the one the engine, the PDFs and the authority mails read; this is
    # only for the screens a studio reads, and a tenant's own rule carries `{}`.
    title_i18n: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    authority: Mapped[str] = mapped_column(String(200), default="")
    description_md: Mapped[str | None] = mapped_column(Text)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    conditions: Mapped[dict] = mapped_column(JSONB, default=dict)
    checklist_label: Mapped[str] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    country: Mapped[str] = mapped_column(String(2), default="ES", server_default="ES")
    # Provenance: what this rule is based on and when a human last checked it.
    source_url: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[date | None] = mapped_column(Date)
    # Was the lead time itself checked against `source_url`, or is it still a
    # curated planning default? These assert something about OUR verification
    # work, not about the regulation, so they are derived here and are never
    # accepted from a request body — same reasoning as `equipment.specs_source`.
    # Default false on purpose: a new rule (a tenant's included) is born
    # unverified, because verifying is an act somebody has to perform.
    lead_time_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    # Spanish, because it is shown to the operator. On a verified rule it names
    # the article that says so; on an unverified one it says what was looked for
    # and what turned up instead. Migration 0064.
    lead_time_note: Mapped[str | None] = mapped_column(Text)
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TenantRuleOverride(Base):
    """A tenant disabling a global rule it does not need."""

    __tablename__ = "tenant_rule_overrides"
    __table_args__ = (UniqueConstraint("tenant_id", "rule_code"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        Text, ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    rule_code: Mapped[str] = mapped_column(String(50))
    disabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PermitRequest(TenantMixin, Base):
    __tablename__ = "permit_requests"
    __table_args__ = (UniqueConstraint("shoot_id", "rule_code"),)

    shoot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shoots.id", ondelete="CASCADE"), index=True
    )
    rule_code: Mapped[str] = mapped_column(String(50))
    title: Mapped[str] = mapped_column(String(200))
    authority: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[PermitRequestStatus] = mapped_column(
        String(20), default=PermitRequestStatus.PENDING
    )
    deadline: Mapped[date | None] = mapped_column(Date)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reference: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    # Which aircraft facts THIS requirement rested on that we did not verify
    # (`permits.engine.unverified_inputs`). Frozen on the row like the spot's GIS
    # verdict: the tramite is looked at days after the evaluation that produced
    # it, and a caveat recomputed at read time would silently change under
    # someone who is acting on what they read. Rewritten with the deadline on
    # every re-evaluation, and only for requests the engine may still touch.
    unverified_inputs: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )

    shoot: Mapped[Shoot] = relationship(back_populates="permit_requests")


class ChecklistItem(TenantMixin, Base):
    __tablename__ = "checklist_items"

    shoot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shoots.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(300))
    # ENGINE rows carry a ChecklistSection; OPERATIONAL rows carry the template's
    # own block ("Meteorología", "Revisiones de seguridad"…), hence a plain string.
    section: Mapped[str] = mapped_column(String(60))
    state: Mapped[ChecklistState] = mapped_column(String(10), default=ChecklistState.TODO)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    origin: Mapped[ChecklistOrigin] = mapped_column(
        String(20), default=ChecklistOrigin.ENGINE, server_default=ChecklistOrigin.ENGINE.value
    )
    #: What backs this line (issue #229, migration 0094). Frozen on the row when
    #: the template is copied, like `permit_requests.unverified_inputs`: editing a
    #: template must not rewrite a list somebody already ran.
    #:
    #: **NULL for `origin = 'ENGINE'`, and that is deliberate.** An engine row is
    #: derived from a permit rule that already carries `source_url`,
    #: `reviewed_at` and `lead_time_verified` one table over; writing
    #: `OPERATIONAL` here would claim it is OUR criterion, and `SOURCED` would
    #: give a provenance two homes. A `CHECK` holds both halves.
    backing: Mapped[ChecklistBacking | None] = mapped_column(String(20))
    source_url: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[date | None] = mapped_column(Date)
    #: The template line this was copied from, NULL when it was typed by hand into
    #: this shoot. Namespaced by moment (`preflight.`, `postflight.`, `preshoot.`),
    #: which is how a screen knows which of the three a line belongs to without
    #: the row carrying the template's kind.
    item_key: Mapped[str | None] = mapped_column(String(80))

    shoot: Mapped[Shoot] = relationship(back_populates="checklist_items")


class ChecklistTemplate(Base):
    """An operational checklist the pilot runs in the field.

    Same global-vs-tenant shape as `permit_rules`: `tenant_id IS NULL` is a
    platform-provided template (Aerset ships PREFLIGHT, POSTFLIGHT and
    PRESHOOT), visible to every tenant and writable only by the owner role; a
    tenant row is that tenant's own template. Instantiating one into a shoot
    creates OPERATIONAL `checklist_items`, which the permit evaluation leaves
    alone.

    `items` is a JSONB array of {key, section, label, sort, backing} — plus
    `source_url` and `reviewed_at` when `backing` is `SOURCED`: an operational
    checklist is edited as a whole list, never queried item by item. A `CHECK`
    written as a jsonpath (migration 0094) is what stops a sourced line entering
    without its source and its date; a `CHECK` may not hold a subquery, so it is
    `@?` and not `EXISTS`.

    `key` is the line's STABLE identifier and it is what
    `tenant_checklist_item_overrides` switches off — never the array position,
    which moves, and never a row id, which a re-worded catalogue would not keep.
    Same choice as `permit_rules.code`.
    """

    __tablename__ = "checklist_templates"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    tenant_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[ChecklistKind] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    # `{"en": "…"}` for the three global rows (migration 0164); a tenant's own template
    # carries `{}` and is shown as typed.
    title_i18n: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    description_i18n: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    items: Mapped[list[dict]] = mapped_column(JSONB, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TenantChecklistItemOverride(Base):
    """A tenant switching off ONE line of a house checklist (issue #229).

    `tenant_rule_overrides` for checklist items, and the same two properties are
    what matter: it keys on the item's stable `key` rather than on a row id, so a
    re-worded house line does not silently switch itself back on; and it holds no
    copy of the line, so the catalogue stays ours to maintain.

    Pure tenant data — no global rows and no owner-side reader — so it is `FORCE`d,
    unlike `checklist_templates`.
    """

    __tablename__ = "tenant_checklist_item_overrides"
    __table_args__ = (
        UniqueConstraint("tenant_id", "item_key", name="uq_checklist_item_overrides"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    tenant_id: Mapped[str] = mapped_column(
        Text, ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    item_key: Mapped[str] = mapped_column(String(80))
    disabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PortfolioPiece(TenantMixin, Base):
    __tablename__ = "portfolio_pieces"
    __table_args__ = (UniqueConstraint("tenant_id", "slug"),)

    title: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(Text)
    video_provider: Mapped[VideoProvider] = mapped_column(String(10))
    video_id: Mapped[str] = mapped_column(String(50))
    thumbnail_url: Mapped[str | None] = mapped_column(Text)
    #: What that URL weighs and when it was weighed (issue #140, migration 0058).
    #: The two travel together: the image lives in somebody else's house, so a
    #: figure with no date is a claim. `NULL` = not measured, which is not «está
    #: bien».
    thumbnail_bytes: Mapped[int | None] = mapped_column(Integer)
    thumbnail_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credits_md: Mapped[str | None] = mapped_column(Text)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL")
    )
    published: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    sort: Mapped[int] = mapped_column(Integer, default=0)


# --- Regulatory corpus (platform reference data, no tenant_id) ----------------
# The RAG corpus: AESA/MITECO/UAS material, embedded for semantic retrieval.
# Like PermitRule with a NULL tenant, this is one shared body maintained by
# Aerset; the app role reads it, the ingesting worker writes it as owner.

EMBEDDING_DIM = 1024  # bge-m3; see migration 0003 for why this is fixed.


class CorpusDocument(Base):
    __tablename__ = "corpus_documents"
    __table_args__ = (UniqueConstraint("source", "url"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    source: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    doc_type: Mapped[str | None] = mapped_column(String(40))
    published_date: Mapped[date | None] = mapped_column(Date)
    vintage: Mapped[str | None] = mapped_column(String(20))
    checksum: Mapped[str | None] = mapped_column(String(64))
    lang: Mapped[str] = mapped_column(String(5), server_default="es")
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    chunks: Mapped[list[CorpusChunk]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class CorpusChunk(Base):
    __tablename__ = "corpus_chunks"
    __table_args__ = (UniqueConstraint("document_id", "ordinal"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("corpus_documents.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int | None] = mapped_column(Integer)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    document: Mapped[CorpusDocument] = relationship(back_populates="chunks")


class EquipmentModel(Base):
    """Platform reference catalog: a gear model → weight (+ EASA class for drones).

    Like `permit_rules` and `protected_areas`, this is one shared copy the
    platform maintains, with no `tenant_id`; the app role has SELECT only. It
    lets the equipment form autofill the weight that the permit engine keys on,
    so a user picks "DJI Mini 4 Pro" instead of remembering 249 g and its class.
    It covers drones AND cameras/gimbals (DJI Osmo Action / Pocket, etc.);
    `eas_class` is NULL for anything that is not a drone.

    These are FACTS from manufacturer specs (weights, EASA class markings), not
    copied from any third-party compilation; each row carries `source_url` and
    `reviewed_at`, and — like the permit lead times — they are curated defaults
    to VERIFY against the manufacturer sheet, not legal advice.
    """

    __tablename__ = "equipment_models"
    __table_args__ = (UniqueConstraint("brand", "model"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    brand: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(200))
    # Which equipment category this fills in (DRONE_STAB or DRONE_FPV).
    category: Mapped[EquipmentCategory] = mapped_column(String(20))
    # The fact the engine keys on. Max take-off weight in grams.
    weight_g: Mapped[int] = mapped_column(Integer)
    # The class certification that EXISTS for the CURRENT production of this
    # model, according to this row's own `source_url`. NULL = that source
    # publishes no class certification for it.
    #
    # IT NEVER MEANS «your unit carries it» (issue #232). The marking is a
    # physical label on an airframe, not a property of a model name: a Mini 3 Pro
    # bought today leaves the factory with the C0 label on it and the SAME model
    # bought before the certification does not carry it — and with no physical
    # label an aircraft is not a C0, it is an unmarked one under the transitional
    # regime, which is a different regime and not a lesser version of the same
    # one. Whether a given unit carries the label is a separate, dated fact with
    # a different author: `Equipment.class_label_confirmed_at`.
    #
    # ## There is no `eas_class_since`, and that is a measurement (#134's rule)
    #
    # A date column here would only be honest if a source published the date, and
    # three real ones were read on 2026-08-16 before deciding:
    #
    #   · dji.com/es/support/product/mini-3-pro     → «Class: C0 (EU)». No date.
    #   · dji.com/es/support/product/mavic-3-classic → «Class: C1 (EU)». No date.
    #   · dji.com/es/support/product/mavic-3        → NO class at all on the page.
    #
    # None publishes a certification date, a production date or a serial range,
    # so the column would be NULL on every row from the first day — the same
    # answer `year_released` gave 25 times out of 25 in #134. The third reading
    # is the one that settles it rather than merely failing to support it: the
    # Mavic 3's C1 came as a label kit its owner requests, per unit and free,
    # available from 2022-12-09 onwards and applied whenever that person gets
    # round to it, or never. So even WITH a published date the fact would not be
    # a property of the model — the date on which a unit became marked is a date
    # about that unit, and its place is the confirmation, which already carries
    # one.
    eas_class: Mapped[str | None] = mapped_column(String(8))
    max_speed_ms: Mapped[int | None] = mapped_column(Integer)
    has_camera: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    notes: Mapped[str | None] = mapped_column(Text)
    # --- Manufacturer operating limits ---------------------------------------
    # What the maker publishes, so the weather verdict can talk about THIS
    # aircraft instead of "a typical multirotor". NULL means not published or not
    # recorded — never "no limit"; the engine falls back to the generic
    # thresholds and says which it used.
    #
    # `max_wind_ms` is WIND RESISTANCE, not max flight speed. Makers publish both
    # and they are different numbers.
    max_wind_ms: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    temp_min_c: Mapped[int | None] = mapped_column(SmallInteger)
    temp_max_c: Mapped[int | None] = mapped_column(SmallInteger)
    ip_rating: Mapped[str | None] = mapped_column(String(12))

    # --- For the record, not for the engine -----------------------------------
    # The permit engine does not care about these three; a person looking at
    # which drone to buy, or which one they can fly today, does.
    year_released: Mapped[int | None] = mapped_column(SmallInteger)
    #: The page that states that year. A SECOND source on purpose (0137): a
    #: spec sheet publishes weights and endurance and does NOT publish a
    #: release year — measured in #134, `NO_PUBLICADO` 25 times out of 25 —
    #: so the year lives on an announcement, which is a different page from
    #: the one `source_url` cites. A year with no source cannot be written:
    #: `ck_equipment_models_year_needs_a_source`.
    year_source_url: Mapped[str | None] = mapped_column(Text)
    flight_time_min: Mapped[int | None] = mapped_column(SmallInteger)
    # The object's PATH in our bucket, not an external URL: linking to the
    # manufacturer's site breaks by itself when they change their paths, and
    # leaves the catalog full of broken images without anybody noticing. NULL =
    # no photo yet.
    image_path: Mapped[str | None] = mapped_column(Text)
    # The 3D model and its credit (migration 0134, issue #273). `model_path` is
    # the derivative the product serves; the source stays in the bucket. The
    # three credit columns are what CC BY demands wherever the mesh is drawn.
    model_source_path: Mapped[str | None] = mapped_column(Text)
    model_path: Mapped[str | None] = mapped_column(Text)
    model_status: Mapped[str | None] = mapped_column(Text)
    model_error: Mapped[str | None] = mapped_column(Text)
    model_author: Mapped[str | None] = mapped_column(Text)
    model_licence: Mapped[str | None] = mapped_column(Text)
    model_source_url: Mapped[str | None] = mapped_column(Text)
    model_yaw_deg: Mapped[int | None] = mapped_column(SmallInteger)
    model_yaw_auto_deg: Mapped[int | None] = mapped_column(SmallInteger)

    source_url: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[date | None] = mapped_column(Date)
    sort: Mapped[int] = mapped_column(Integer, server_default=text("100"))


class Occurrence(TenantMixin, Base):
    """An occurrence report (issue #239, migration 0109).

    ## The one thing to know before reading a query in `routes/occurrences.py`

    **This is the only table in the schema where a member of a studio sees LESS
    than the studio.** Article 16(2) of Regulation (EU) 376/2014 is not a
    principle, it is an access rule: personal data reaches staff other than the
    designated person of article 6(1) only «cuando sea absolutamente necesario», and
    «la información sin identificación se divulgará dentro de la organización según
    proceda». So there are two frontiers here — the tenant's and the author's —
    exactly as migration 0076 built for `agent_sessions`, and what the rest of the
    studio gets is a PROJECTION and not a filtered row.

    Which columns are on each side is `aerset_domain.occurrences.PUBLIC_COLUMNS`
    and `PRIVATE_COLUMNS`, written once because two copies of a frontier part
    company.

    ## The narrative is TWO columns and no automation bridges them

    `narrative_private` is what the author writes; `narrative_public` is what the
    studio reads, and a PERSON writes it. Nothing derives one from the other:
    stripping names out of free text automatically is precisely the promise this
    repository does not make, and «Juan no vio el cable» is what the failure looks
    like. An empty `narrative_public` means the rest of the studio sees no
    narrative at all, and that is the correct outcome rather than a gap.

    ## No `CASCADE` reaches this row, and no `NOT NULL` on the author

    `created_by`, `handler_user_id`, `flight_id` and `equipment_id` are all
    `SET NULL`. A report survives the author leaving, the flight being deleted and
    the aircraft being written off: it is the OPERATOR's record with three years of
    filing behind it (`UAS.SPEC.050`), and it is the one row that must not be
    removable by removing something else. That is the opposite of
    `agent_sessions.created_by`, which cascades — and the difference is whose datum
    it is.

    ## `flight_id` carries `tenant_id` with it

    The foreign key is COMPOSITE, like `agent_messages` (0061) and
    `flight_telemetry` (0105): with a plain one, a report of tenant A hanging off a
    flight of tenant B is writable, and deleting B's flight would reach across the
    frontier without passing through any policy, because a referential action does
    not go through RLS (measured in 0039).
    """

    __tablename__ = "occurrences"

    # --- Who, and the two frontiers -----------------------------------------
    #: The author. Nullable: the row outlives the account (see the header).
    created_by: Mapped[str | None] = mapped_column(Text)
    #: The handler this report was assigned to, FROZEN at the moment somebody
    #: assigned it. It is NOT the same question as
    #: `tenant_settings.occurrence_handler_user_id`, which is who the studio's
    #: handler is TODAY: a report handled last year by somebody who has since been
    #: replaced was still handled by them, and a column that followed the setting
    #: would rewrite that history every time the setting changed. `NULL` means
    #: «whoever the studio's handler is», which is what a brand-new report says.
    handler_user_id: Mapped[str | None] = mapped_column(Text)

    # --- Annex I of 376/2014, the common fields ------------------------------
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    #: Free text, like `flights.place`. AESA asks for coordinates «preferiblemente»,
    #: which is why `lat`/`lon` exist beside it and are optional.
    place: Mapped[str] = mapped_column(String(200))
    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    lon: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    title: Mapped[str] = mapped_column(String(200))

    # --- The three axes, never merged ----------------------------------------
    section: Mapped[str] = mapped_column(String(20))
    #: The exact Annex VI heading (`1.4.11`, `2.1.4`). Optional: 74 values cannot
    #: be a dropdown, so the section is what is demanded and this is what a
    #: searcher fills in. It is NOT a foreign key to a table — it is a domain
    #: constant with its provenance, like `regime.py` (see `occurrences.py`).
    occurrence_code: Mapped[str | None] = mapped_column(String(12))
    occurrence_class: Mapped[str] = mapped_column(String(24), server_default="NOT_DETERMINED")
    flight_phase: Mapped[str | None] = mapped_column(String(20))

    # --- What AESA asks for in its own narrative -----------------------------
    probable_cause: Mapped[str | None] = mapped_column(String(40))
    flight_area: Mapped[str | None] = mapped_column(String(30))
    vlos: Mapped[str | None] = mapped_column(String(8))
    operation_category: Mapped[str | None] = mapped_column(String(12))
    weather_relevant: Mapped[bool | None] = mapped_column(Boolean)
    weather_notes: Mapped[str | None] = mapped_column(String(200))
    airspace_class: Mapped[str | None] = mapped_column(String(4))
    uspace_sector: Mapped[str | None] = mapped_column(String(80))

    # --- The two narratives --------------------------------------------------
    narrative_private: Mapped[str] = mapped_column(Text)
    narrative_public: Mapped[str | None] = mapped_column(Text)
    #: What was done afterwards (article 13). It is half the value of a history and
    #: it is private: it names people as often as the narrative does.
    follow_up: Mapped[str | None] = mapped_column(Text)

    # --- The two switches of article 3(2), as DATA ---------------------------
    #
    # A fatal or serious injury, or another aircraft involved, is what article 3(2)
    # of 376/2014 says brings an occurrence back inside the Regulation. **They are
    # recorded and nothing here concludes from them** — see `occurrences.py`'s
    # header and `test_no_promises.py`.
    injuries_fatal: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    injuries_serious: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    injuries_minor: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    other_aircraft_involved: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    aircraft_damage: Mapped[str | None] = mapped_column(String(12))

    # --- What was done with it -----------------------------------------------
    status: Mapped[str] = mapped_column(String(16), server_default="DRAFT")
    reported_to_authority: Mapped[str] = mapped_column(String(20), server_default="NOT_REPORTED")
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # --- What it hangs off ---------------------------------------------------
    flight_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    equipment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="SET NULL",
            name="fk_occurrences_flight",
        ),
        ForeignKeyConstraint(
            ["equipment_id", "tenant_id"],
            ["equipment.id", "equipment.tenant_id"],
            ondelete="SET NULL",
            name="fk_occurrences_equipment",
        ),
    )


class FlightShare(Base):
    """A read-only link to ONE flight, handed to somebody with no account (0109).

    Written by migration 0109 for wave 59b, whose routes own it; it is here so
    that a model exists for the row and nobody writes a second definition of it.

    **The token is never stored, only its hash**, the rule `auth.hash_token`
    already writes down: a leaked database must not yield credentials, and a share
    link IS a credential — it is the only thing standing between a stranger and
    somebody's flight.

    **The two `includes_*` flags default to `false` and that is what fails
    closed.** `pilot_name` and the embedded photos are the two things on a flight
    that are about a PERSON rather than about an aircraft, so forgetting a flag
    leaves them out. Turning one on is an act, and the act is the studio's.

    It is not a `TenantMixin` because it carries no `updated_at`: a share is
    created and then revoked, never edited. `revoked_at` and `expires_at` are two
    different facts — one is a decision, the other is the clock — and
    `app_flight_share_by_token()` returns nothing when either has passed.
    """

    __tablename__ = "flight_shares"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    tenant_id: Mapped[str] = mapped_column(
        Text, ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    flight_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    #: `sha256` of the token, hex. Unique: two shares cannot resolve to one link.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    includes_pilot: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    includes_photos: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        # Composite, sixteenth time: without `tenant_id` a share of tenant A over a
        # flight of tenant B is writable, and deleting B's flight would take it
        # through a referential action that does not pass RLS (0039).
        ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
            name="fk_flight_shares_flight",
        ),
    )


class ApiKey(TenantMixin, Base):
    """A read-only key a studio hands to a third party (issue #585, migration 0166).

    Its own table and not one more state of `extension_tokens`, because that row
    IS a person —it opens every route the browser opens— and this one opens the
    doors that name its scope and nothing else (`aerset_domain.api_keys`).

    Only the SHA-256 is stored (`tokens.hash_token`); `key_prefix` is the first
    characters, so the list can tell two keys apart and never show one again.
    Revoked, not deleted: the row is the record of what was granted. RLS is
    ENABLE without FORCE for the reason `extension_tokens` has it: the definer
    `app_use_api_key()` resolves a key BEFORE there is a tenant context.
    """

    __tablename__ = "api_keys"

    #: Who minted it. A key outlives nobody: `app_use_api_key()` joins `member`,
    #: so a key whose author left the studio stops opening (the #184 lesson).
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    key_prefix: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    scopes: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{drones:read}'::text[]")
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: When it stops opening (migration 0174); `None` is no expiry. Fixed at creation.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebhookEndpoint(Base):
    """A studio's signed webhook endpoint (migration 0174, issue #294).

    `secret` is the HMAC key and the API role has NO `SELECT` on that column (column grants), so
    it is `deferred` and never loaded by the API: it is generated in Python, written once and
    shown once. The worker reads it as the owner. Never log it.
    """

    __tablename__ = "webhook_endpoints"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(Text)
    created_by_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    url: Mapped[str] = mapped_column(String(2048))
    description: Mapped[str | None] = mapped_column(String(200))
    secret: Mapped[str] = mapped_column(String(128), deferred=True)
    events: Mapped[list[str]] = mapped_column(ARRAY(Text))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_reason: Mapped[str | None] = mapped_column(String(40))
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WebhookDelivery(Base):
    """One event for one endpoint: the outbox the worker drains (migration 0174)."""

    __tablename__ = "webhook_deliveries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(Text)
    endpoint_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    event_type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status_code: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(String(200))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LightwakeHandoff(TenantMixin, Base):
    """The brief of «Pensar ideas en Lightwake», frozen when the button is pressed
    (issue #615, migration 0168).

    Only the SHA-256 of the opaque code is stored. Lightwake's server redeems the
    code through `app_lightwake_handoff_by_code()` (ENABLE without FORCE, the
    `api_keys` decision); `brief` is built from an allow-list and never carries the
    client, the crew, the operator or the free notes.
    """

    __tablename__ = "lightwake_handoffs"

    user_id: Mapped[str] = mapped_column(Text, ForeignKey("user.id", ondelete="CASCADE"))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    brief: Mapped[dict] = mapped_column(JSONB)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AiProviderKey(TenantMixin, Base):
    """A studio's own Gemini or OpenAI key, sealed (issue #612, migration 0171).

    `sealed` is the envelope of `aerset_domain.byok.seal`: never the plaintext, and
    openable only with the tenant and provider it was sealed for (they are the AAD).
    `last4` is the only part of the key the panel shows. One row per studio and
    provider; removing the key deletes the row (there is nothing to keep: the key is
    the studio's, and the account deletion cascades from `organization`).
    """

    __tablename__ = "ai_provider_keys"

    provider: Mapped[str] = mapped_column(String(16))
    sealed: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    kek_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    last4: Mapped[str] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(12))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("user.id", ondelete="SET NULL"))


class LightwakeConnection(TenantMixin, Base):
    """The studio's key to its Lightwake space, sealed (issue #616, migration 0172).

    `sealed` is the same envelope as an AI provider key (`aerset_domain.byok.seal`, with
    the provider name `lightwake` as part of the AAD), so a blob of one cannot be opened as
    the other. `last4` and `workspace_name` are all the panel shows. One row per studio;
    removing the connection deletes the row.
    """

    __tablename__ = "lightwake_connections"

    sealed: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    kek_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    last4: Mapped[str] = mapped_column(String(4))
    workspace_name: Mapped[str] = mapped_column(String(120), server_default=text("''"))
    status: Mapped[str] = mapped_column(String(12))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("user.id", ondelete="SET NULL"))
