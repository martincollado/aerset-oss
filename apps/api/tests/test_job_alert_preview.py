# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Con estos criterios hay N oportunidades abiertas», and «te avisamos porque…».

The two reads F3 was missing (issue #231). Everything else of the alert already
existed — the table (0101), the criteria route and the nightly sweep — and what
had no answer anywhere was the pair of questions a person actually asks: *what
would reach me today* and *why did this one reach me*.

What is pinned here, and why against a real database rather than a double:

  - the preview answers with the alert SWITCHED OFF, which is the point: whoever
    is about to turn it on is exactly who needs to know whether it brings them
    one offer or forty. A double could not tell the two states apart because a
    double is the state it was written from;
  - **an advert of your own studio is not counted and is not explained**, which
    is the frontier and not a nicety — the offer page already refuses to let a
    member of the offering studio apply;
  - the reasons come out in the READER's language, composed from the catalogue,
    and never carry a verdict about anybody's flight (#223);
  - and «does not exist» and «is not visible» are the SAME 404, which is the
    module's own rule: telling them apart is an oracle for enumerating other
    studios' drafts.

Calls the route functions directly with an app-role session, the style of
`test_job_alerts_route.py`. Skips, never silently passes, when the stack is
unreachable.
"""

import os
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.routes.job_board import (
    AlertPrefs,
    alert_matches,
    alert_reason,
    write_alerts,
)
from aerset_domain.errors import DomainError
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio

CANTABRIA = "Cantabria"
GALICIA = "Galicia"


class _Principal:
    """A hand-made principal. It carries `locale` because the reasons are composed
    for the READER (#226) and `tenant_id` because the `own` frontier is decided
    against it — a double without either would measure neither."""

    def __init__(self, user_id: str, tenant_id: str, locale: str = "es") -> None:
        self.user_id = user_id
        self.tenant_id = tenant_id
        self.locale = locale


async def _bound(factory, principal):
    """A session with BOTH contexts set.

    `_bind` only sets `app.user_id`; the tenant is the middleware's job in
    production (`auth.py::current_principal`), so a direct call has to set it or
    the board's read policy sees a session with no tenant — which is not an error,
    it is zero rows, and the whole suite would pass by counting nothing.
    """
    session = factory()
    await session.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"), {"t": principal.tenant_id}
    )
    return session


@pytest_asyncio.fixture
async def world():
    """One offering studio, one advert-publishing member, and two outsiders."""
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")

    sfx = uuid.uuid4().hex[:8]
    d = {
        "tenant": f"pv-{sfx}",
        "outsider_tenant": f"pv-out-{sfx}",
        "author": f"pv-author-{sfx}",
        "ana": f"pv-ana-{sfx}",
        "postings": {},
    }
    async with engine.begin() as conn:
        for org in (d["tenant"], d["outsider_tenant"]):
            await conn.execute(
                text(
                    'INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'
                ),
                {"t": org},
            )
        for who in (d["author"], d["ana"]):
            await conn.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:u,:e)'),
                {"u": who, "e": f"{who}@example.test"},
            )
        for key, region, at_night, days in (
            ("cantabria", CANTABRIA, False, 30),
            ("cantabria_night", CANTABRIA, True, 30),
            ("galicia", GALICIA, False, 30),
        ):
            posting_id = (
                await conn.execute(
                    text("""
                    INSERT INTO job_postings
                        (tenant_id, created_by, status, flight_date, region,
                         operated_by, at_night, published_at, expires_on)
                    VALUES (:t, :u, 'published', :fd, :r, 'PRODUCTORA', :n, now(), :x)
                    RETURNING id
                    """),
                    {
                        "t": d["tenant"],
                        "u": d["author"],
                        "fd": date.today() + timedelta(days=days),
                        "r": region,
                        "n": at_night,
                        "x": date.today() + timedelta(days=10),
                    },
                )
            ).scalar_one()
            d["postings"][key] = str(posting_id)
        # A DRAFT, which is the offering studio's private work in progress.
        draft = (
            await conn.execute(
                text("""
                INSERT INTO job_postings
                    (tenant_id, created_by, status, flight_date, region, operated_by)
                VALUES (:t, :u, 'draft', :fd, :r, 'PRODUCTORA')
                RETURNING id
                """),
                {
                    "t": d["tenant"],
                    "u": d["author"],
                    "fd": date.today() + timedelta(days=30),
                    "r": CANTABRIA,
                },
            )
        ).scalar_one()
        d["postings"]["draft"] = str(draft)

    yield d

    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM job_postings WHERE tenant_id = ANY(:t)"),
            {"t": [d["tenant"], d["outsider_tenant"]]},
        )
        await conn.execute(
            text('DELETE FROM "user" WHERE id = ANY(:u)'), {"u": [d["author"], d["ana"]]}
        )
        await conn.execute(
            text('DELETE FROM "organization" WHERE id = ANY(:t)'),
            {"t": [d["tenant"], d["outsider_tenant"]]},
        )
    await engine.dispose()


@pytest_asyncio.fixture
async def app_factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


def _ours(matches, world) -> set[str]:
    """Only the adverts this test seeded.

    The board is GLOBAL and the database is shared with other work, so «the count
    is two» is not a safe assertion — «these two of mine are in and that one is
    not» is.
    """
    mine = set(world["postings"].values())
    return {str(p.id) for p in matches.postings} & mine


# ---------------------------------------------------------------------------
# 1 · The preview
# ---------------------------------------------------------------------------


async def test_it_answers_with_the_alert_SWITCHED_OFF(world, app_factory):
    """Opt-in is the default, and the preview is what makes it a choice.

    A switch with no preview asks somebody to guess whether they have just
    silenced themselves or subscribed to everything.
    """
    ana = _Principal(world["ana"], world["outsider_tenant"])
    async with await _bound(app_factory, ana) as session:
        result = await alert_matches(session, ana)
    assert result.active is False
    assert result.count >= 3
    assert result.limit > 0


async def test_the_criteria_NARROW_the_preview(world, app_factory):
    ana = _Principal(world["ana"], world["outsider_tenant"])
    async with await _bound(app_factory, ana) as session:
        await write_alerts(
            AlertPrefs(active=True, regions=[CANTABRIA], include_night=False), session, ana
        )
    async with await _bound(app_factory, ana) as session:
        result = await alert_matches(session, ana)

    assert result.active is True
    assert _ours(result, world) == {world["postings"]["cantabria"]}


async def test_a_DRAFT_is_never_previewed(world, app_factory):
    """Not the offering studio's, and not anybody's: a draft is not on the board."""
    ana = _Principal(world["ana"], world["outsider_tenant"])
    async with await _bound(app_factory, ana) as session:
        result = await alert_matches(session, ana)
    assert world["postings"]["draft"] not in _ours(result, world)


async def test_your_OWN_studios_adverts_are_not_counted(world, app_factory):
    """The frontier. The bell and the offer page have to answer alike, and the
    offer page tells a member of the offering studio «este anuncio es tuyo»."""
    author = _Principal(world["author"], world["tenant"])
    async with await _bound(app_factory, author) as session:
        mine = await alert_matches(session, author)
    assert _ours(mine, world) == set()

    # And an outsider DOES see them, so the assertion above cannot pass by the
    # adverts simply being invisible.
    ana = _Principal(world["ana"], world["outsider_tenant"])
    async with await _bound(app_factory, ana) as session:
        theirs = await alert_matches(session, ana)
    assert len(_ours(theirs, world)) == 3


async def test_the_preview_never_serves_the_offering_studio(world, app_factory):
    """`tenant_id` rides on the preview's own query and on NO response.

    It is the one internal value that read touches; the cards come back through
    the ordinary board columns, which is what keeps it off the wire by
    construction rather than by a filter somebody has to remember.
    """
    ana = _Principal(world["ana"], world["outsider_tenant"])
    async with await _bound(app_factory, ana) as session:
        result = await alert_matches(session, ana)
    for posting in result.postings:
        assert not hasattr(posting, "tenant_id")
        assert posting.source_shoot_id is None


# ---------------------------------------------------------------------------
# 2 · «Te avisamos porque…»
# ---------------------------------------------------------------------------


async def test_the_reason_is_composed_in_the_readers_language(world, app_factory):
    ana = _Principal(world["ana"], world["outsider_tenant"])
    async with await _bound(app_factory, ana) as session:
        await write_alerts(AlertPrefs(active=True, regions=[CANTABRIA]), session, ana)

    posting = uuid.UUID(world["postings"]["cantabria"])
    async with await _bound(app_factory, ana) as session:
        spanish = await alert_reason(posting, session, ana)

    english_reader = _Principal(world["ana"], world["outsider_tenant"], locale="en")
    async with await _bound(app_factory, english_reader) as session:
        english = await alert_reason(posting, session, english_reader)

    assert spanish.matched and english.matched
    assert spanish.reasons and english.reasons
    assert spanish.reasons != english.reasons
    assert CANTABRIA in spanish.reasons[0]
    assert CANTABRIA in english.reasons[0]


async def test_a_reason_never_shows_a_placeholder(world, app_factory):
    ana = _Principal(world["ana"], world["outsider_tenant"])
    async with await _bound(app_factory, ana) as session:
        await write_alerts(
            AlertPrefs(active=True, regions=[CANTABRIA], min_notice_days=5), session, ana
        )
    async with await _bound(app_factory, ana) as session:
        result = await alert_reason(uuid.UUID(world["postings"]["cantabria"]), session, ana)
    for sentence in result.reasons:
        assert "{" not in sentence, sentence
        assert sentence.strip()


async def test_it_explains_a_REFUSAL_too(world, app_factory):
    """The same function read the other way, which is the only thing that turns a
    dead alert into a fixable one."""
    ana = _Principal(world["ana"], world["outsider_tenant"])
    async with await _bound(app_factory, ana) as session:
        await write_alerts(AlertPrefs(active=True, regions=[GALICIA]), session, ana)
    async with await _bound(app_factory, ana) as session:
        result = await alert_reason(uuid.UUID(world["postings"]["cantabria"]), session, ana)
    assert result.matched is False
    assert result.reasons
    assert CANTABRIA in result.reasons[0]


async def test_your_own_studios_advert_is_explained_as_YOURS(world, app_factory):
    author = _Principal(world["author"], world["tenant"])
    async with await _bound(app_factory, author) as session:
        await write_alerts(AlertPrefs(active=True), session, author)
    async with await _bound(app_factory, author) as session:
        result = await alert_reason(uuid.UUID(world["postings"]["cantabria"]), session, author)
    assert result.matched is False


async def test_a_fitting_advert_is_explained_even_with_the_alert_OFF(world, app_factory):
    """«Encaja con tus criterios, pero los tienes apagados» has to be sayable.

    Evaluated as saved, the switch would answer «no encaja» to everybody who has
    not opted in yet — which is the exact reader the sentence is for. So the
    verdict describes the CRITERIA and `active` is reported beside it.
    """
    ana = _Principal(world["ana"], world["outsider_tenant"])
    async with await _bound(app_factory, ana) as session:
        await write_alerts(AlertPrefs(active=False, regions=[CANTABRIA]), session, ana)
    async with await _bound(app_factory, ana) as session:
        result = await alert_reason(uuid.UUID(world["postings"]["cantabria"]), session, ana)
    assert result.active is False
    assert result.matched is True
    assert result.reasons


async def test_an_advert_that_is_not_visible_is_the_SAME_404(world, app_factory):
    """Not existing and not being yours answer alike, which is the module's rule:
    telling them apart is an oracle for enumerating other studios' drafts."""
    ana = _Principal(world["ana"], world["outsider_tenant"])
    for target in (uuid.uuid4(), uuid.UUID(world["postings"]["draft"])):
        async with await _bound(app_factory, ana) as session:
            with pytest.raises(DomainError) as raised:
                await alert_reason(target, session, ana)
        assert raised.value.status_code == 404
