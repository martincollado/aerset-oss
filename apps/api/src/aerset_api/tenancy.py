# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tenant settings, plan resolution and quota enforcement."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import NoReturn

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api import reservations
from aerset_api.config import get_settings
from aerset_api.refusals import ApiKeyQuotaExhausted, PlacesQuotaExhausted, TooManyAtOnce
from aerset_domain import preflight_video
from aerset_domain.ai_gateway import GatewayCost
from aerset_domain.costs import (
    METERED_PRICES,
    NANO,
    PRICES_REVIEWED_AT,
    USD_TO_EUR,
    MeteredPrice,
    TokenUsage,
    cost_nanoeuros,
    price_for,
)
from aerset_domain.entitlements import (
    CONCURRENT_AGENT_TURNS,
    DEFERRED_GATES,
    FREE_TRIAL_TURNS,
    GEOCODINGS_PER_MONTH,
    OWN_KEY_CONCURRENT_TURNS,
    PLACES_SESSIONS_PER_MONTH,
    PLAN_INFO,
    check_deferred_feature,
    check_feature,
    limits_for,
    media_file_max,
    opens,
    plan_above,
    refuse_feature,
    refuse_quota,
    storage_capacity,
)
from aerset_domain.enums import Plan
from aerset_domain.errors import QuotaExceeded
from aerset_domain.extensions import get_extensions
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.media import human_bytes
from aerset_domain.messages import quota_messages, refusal
from aerset_domain.persistence.models import (
    Client,
    Equipment,
    Location,
    PortfolioPiece,
    Project,
    Shoot,
    TenantSettings,
    UsageEvent,
)
from aerset_domain.retrieval import EmbeddingSpend


async def get_settings_row(session: AsyncSession, tenant_id: str) -> TenantSettings:
    """Fetch the tenant's settings, creating a FREE-plan row on first access."""
    row = (
        await session.execute(select(TenantSettings).where(TenantSettings.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if row is None:
        row = TenantSettings(tenant_id=tenant_id, plan=Plan.FREE)
        session.add(row)
        await session.flush()
    return row


async def get_plan(session: AsyncSession, tenant_id: str) -> Plan:
    return Plan((await get_settings_row(session, tenant_id)).plan)


COUNTED = {
    "projects": Project,
    "locations": Location,
    "equipment": Equipment,
    "portfolio_pieces": PortfolioPiece,
    # The client book (issue #46). Being in here is what gives it both the
    # refusal (`enforce_quota`) and the counter on `/studio/ajustes`, which comes
    # out of this same dictionary in `routes/tenant.py`: the number shown has to
    # be the one that refuses, and with two different queries it would not be.
    "clients": Client,
}


async def enforce_quota(
    session: AsyncSession, tenant_id: str, resource: str, *, locale: Locale = DEFAULT_LOCALE
) -> None:
    """Raise QuotaExceeded if the tenant is at its plan limit for `resource`.

    `locale` is `Principal.locale` — what language to refuse in (issue #226).
    See `entitlements.check_quota` for why it has a default and what stops a
    route relying on it.
    """
    # The cap is the edition's to answer (#611): Cloud from the tenant's plan, Community from
    # nothing. The core only counts and refuses.
    limit = await get_extensions().entitlements.limit(session, tenant_id, resource)
    if limit.value is None:
        return
    model = COUNTED[resource]
    count = (
        await session.execute(
            select(func.count()).select_from(model).where(model.tenant_id == tenant_id)
        )
    ).scalar_one()
    if count >= limit.value:
        raise refuse_quota(limit.value, limit.plan, limit.upgradable, resource, locale=locale)


async def enforce_shoot_quota(
    session: AsyncSession, tenant_id: str, when: datetime, *, locale: Locale = DEFAULT_LOCALE
) -> None:
    """Shoots are limited per calendar month, not in absolute terms."""
    limit = await get_extensions().entitlements.limit(session, tenant_id, "shoots_per_month")
    if limit.value is None:
        return
    start = datetime(when.year, when.month, 1, tzinfo=UTC)
    count = (
        await session.execute(
            select(func.count())
            .select_from(Shoot)
            .where(Shoot.tenant_id == tenant_id, Shoot.created_at >= start)
        )
    ).scalar_one()
    if count >= limit.value:
        raise refuse_quota(
            limit.value, limit.plan, limit.upgradable, "shoots_per_month", locale=locale
        )


async def enforce_feature(
    session: AsyncSession, tenant_id: str, feature: str, *, locale: Locale = DEFAULT_LOCALE
) -> None:
    if feature in DEFERRED_GATES:  # the guard `check_feature` has: these have their own door
        raise ValueError(
            f"«{feature}» waits for the end of the beta (DEFERRED_GATES): "
            "use enforce_deferred_feature, which is told PLAN_GATES_ENFORCED"
        )
    capability = await get_extensions().entitlements.capability(session, tenant_id, feature)
    if not capability.allowed:
        raise refuse_feature(capability.plan, capability.upgradable, feature, locale=locale)


def opens_now(plan: Plan, feature: str) -> bool:
    """Whether `plan` opens `feature` in THIS environment right now (issue #306).

    The ONE door through which the API asks about a gate of
    `entitlements.DEFERRED_GATES`: it reads `PLAN_GATES_ENFORCED` at call time, so
    a test (or a hand-edited ConfigMap and a restart) changes the answer without
    anything else moving. With the switch off it is `True` on every plan — the
    closed beta.
    """
    return opens(plan, feature, gates_enforced=get_settings().plan_gates_enforced)


async def enforce_deferred_feature(
    session: AsyncSession, tenant_id: str, feature: str, *, locale: Locale = DEFAULT_LOCALE
) -> None:
    """402 when a deferred gate is closed for this tenant NOW (issue #306).

    For the capabilities that ARE the whole response (the flight's 3D view). A
    route whose answer is a safety reading never calls this: it serves less and
    says so with a flag — see `geo.py::weather` and `gnss_sky_route`.
    """
    check_deferred_feature(
        await get_plan(session, tenant_id),
        feature,
        gates_enforced=get_settings().plan_gates_enforced,
        locale=locale,
    )


async def enforce_job_posting(
    session: AsyncSession, tenant_id: str, *, locale: Locale = DEFAULT_LOCALE
) -> None:
    """The gate on PUBLISHING in the community job board (issue #231).

    Its own function rather than `enforce_feature(…, "job_postings")` because of
    the SENTENCE. `check_feature` answers «La función 'job_postings' no está
    incluida en el plan Gratis», which prints an internal column name at somebody
    and — the half that matters — leaves out the thing this 402 exists to say:
    **applying is free on all four plans**. Whoever reads this message is being
    told a door is shut, and this product's rule is that a shut door says what is
    open next to it.

    `upgradable` is computed and not assumed: it is `True` here for the two plans
    that can reach this line, and computing it is what keeps that true the day the
    ladder moves. See `QuotaExceeded.upgradable` and issue #118.
    """
    plan = await get_plan(session, tenant_id)
    if limits_for(plan).job_postings:
        return
    raise QuotaExceeded(
        quota_messages(locale).job_posting_not_in_plan,
        upgradable=plan_above(plan) is not None,
    )


def _raise_storyboard_exhausted(plan: Plan, cap: int, locale: Locale) -> NoReturn:
    """The 402 of a storyboard cap that is spent."""
    copy = quota_messages(locale)
    if cap == 0:
        raise QuotaExceeded(copy.storyboard_no_sketches)
    # Same criterion as the assistant: at the very top no upgrade is offered,
    # because there is no plan above. See `enforce_agent_query`.
    if plan_above(plan) is None:
        raise QuotaExceeded(
            copy.storyboard_ceiling.format(
                count=_thousands(cap, copy.thousands_separator), plan=PLAN_INFO[plan]["name"]
            ),
            upgradable=False,
        )
    # **The figure goes in RAW here and through the separator two lines up, and
    # that asymmetry is preserved rather than tidied** (issue #226): the thousands
    # helper was only ever applied to the ceiling sentence, so tidying that would
    # move Spanish bytes inside a translation diff. Same rule as «cuenta de
    # google» in appendix E3 — a copy change is a copy change and gets reviewed
    # as one.
    raise QuotaExceeded(copy.storyboard_exhausted.format(count=cap))


async def enforce_storyboard(
    session: AsyncSession, tenant_id: str, when: datetime, *, locale: Locale = DEFAULT_LOCALE
) -> Plan:
    """Gate and monthly cap for a storyboard sketch.

    It is called BEFORE asking Gemini for anything, and `record_usage()` AFTER
    the image exists. The order is not cosmetic: the call does fail for real —the
    model answered `UNAVAILABLE` on high demand the very first time it was tried—
    and charging somebody for a frame they never got to see is the fastest way to
    make them stop trusting the counter.

    Measured at 0,041 € per sketch (see `costs.DEFAULT_IMAGE_MODEL`), so the cap
    is not bureaucracy: without it a 15 € plan turns into an open invoice the
    moment somebody finds the button.

    **Returns the plan it just resolved** (issue #99): which model draws depends
    on it, and asking again a moment later would be the same question twice in
    the same request, with two possible answers.
    """
    plan = await get_plan(session, tenant_id)
    check_feature(plan, "storyboards", locale=locale)
    cap = limits_for(plan).storyboard_generations_per_month
    if cap is None:
        return plan
    if await monthly_usage(session, tenant_id, STORYBOARD, when) < cap:
        return plan
    _raise_storyboard_exhausted(plan, cap, locale)


#: What one sketch is assumed to cost while it is in flight (`costs.DEFAULT_IMAGE_MODEL`:
#: 0,041 EUR measured), so a burst of parallel sketches cannot overshoot the day.
STORYBOARD_ESTIMATE_NANOEUROS = 41_000_000


async def reserve_storyboard(
    session: AsyncSession,
    tenant_id: str,
    when: datetime,
    *,
    locale: Locale = DEFAULT_LOCALE,
    user_id: str | None = None,
) -> tuple[Plan, reservations.Reservation]:
    """`enforce_storyboard` that RESERVES the sketch (issue #543). Same contract as
    `reserve_agent_query`: the caller ends it with settle, refund or abandon."""
    plan = await get_plan(session, tenant_id)
    check_feature(plan, "storyboards", locale=locale)
    cap = limits_for(plan).storyboard_generations_per_month
    await reservations.check_platform_budget(session, locale=locale)
    outcome = await reservations.reserve(
        session,
        tenant_id,
        STORYBOARD,
        weights={STORYBOARD: 1},
        cap=cap,
        when=when,
        user_id=user_id,
        est_nanoeuros=STORYBOARD_ESTIMATE_NANOEUROS,
        locale=locale,
    )
    if outcome.status != "ok":
        assert cap is not None
        _raise_storyboard_exhausted(plan, cap, locale)
    assert outcome.reservation is not None
    return plan, outcome.reservation


def _month_start(when: datetime) -> datetime:
    return datetime(when.year, when.month, 1, tzinfo=UTC)


async def monthly_usage(session: AsyncSession, tenant_id: str, kind: str, when: datetime) -> int:
    """How many times `kind` has been used this calendar month.

    **A single function, and that is why it exists.** The three AI gates use it
    and so does `/v1/tenant`, which is what paints the counter. If the screen
    counted on its own it would end up showing a number different from the one
    that refuses — and a user who sees «120/5000» and gets a 402 has not been
    given a cap, they have been given a bug. It is the same rule as the member
    cap (issue #142): the number shown is the one that refuses.
    """
    weights = QUOTA_WEIGHTS.get(kind, {kind: 1})
    rows = await session.execute(
        select(UsageEvent.kind, func.count())
        .where(
            UsageEvent.tenant_id == tenant_id,
            UsageEvent.kind.in_(tuple(weights)),
            UsageEvent.created_at >= _month_start(when),
        )
        .group_by(UsageEvent.kind)
    )
    return int(sum(weights[k] * n for k, n in rows.all()))


def _thousands(n: int, separator: str) -> str:
    """`5000` -> `5.000` in Spanish, `5,000` in English.

    By hand and not with `locale`: the API container installs neither ICU nor
    locales, and a figure once came out as garbage from taking that for granted
    (`toLocaleString('es-ES')` on the web). #226 amended that rule for the two
    web images, which do carry ICU; **it is still true on this side**, so the
    separator arrives as one character from the message catalogue rather than
    from a formatter. A four-digit figure does not deserve a system dependency.

    It was named after the Spanish thousand until issue #226, when it stopped
    being about Spanish: this is the one thing inside a 402 that really is
    language-dependent, because `5.000` read by an English speaker is five.
    """
    return f"{n:,}".replace(",", separator)


# Metered AI capabilities: gated by a boolean AND capped per calendar month. The
# gate and the cap are checked together so a caller cannot forget one — an
# ungated paid endpoint is exactly the hole the agent had before.
#
# `AGENT` counts against usage_events (a briefing leaves no other trace);
# `DOCUMENT_OCR` counts documents that actually ran OCR this month (each upload
# that extracts IS the usage record, so a separate event would double-count).
AGENT_QUERY = "agent_query"
STORYBOARD = "storyboard"

#: The pre-flight video reading of «Rodando» (#370): one row per clip READ, with
#: its real tokens and cost, written by the worker when the reading is done.
PREFLIGHT_VIDEO = "preflight_video"
#: The money spent on a reading whose answer could not be used: priced, written by
#: the worker, and counted by NOBODY's quota (`AGENT_EMPTY_TURN`'s rule).
PREFLIGHT_VIDEO_UNREAD = "preflight_video_unread"

#: What each monthly cap COUNTS, when it counts more than its own kind. The
#: assistant's cap is also spent by the pre-flight video reading, at
#: `preflight_video.ASSISTANT_QUERIES_PER_READING` per clip (owner's decision: no
#: new plan column; the number and its reasoning live beside it). Here and nowhere
#: else, because `monthly_usage` is the ONE function the gate and the counter share
#: — a weight applied by only one of them is «120/1.000» on screen and a 402.
QUOTA_WEIGHTS: dict[str, dict[str, int]] = {
    AGENT_QUERY: {
        AGENT_QUERY: 1,
        PREFLIGHT_VIDEO: preflight_video.ASSISTANT_QUERIES_PER_READING,
    },
}

#: The embedding of ONE assistant query. **Per query, not per answer.**
#:
#: It is its own `kind` and not a part of `AGENT_QUERY` for three reasons, and
#: the three are the same one: they are two different things paid for at two
#: different moments.
#:
#:   1. It is paid with ANOTHER model (`DEFAULT_EMBEDDING_MODEL`, at 0,20 $/M
#:      against the assistant's 0,30/2,50). `record_usage` freezes the tariff on
#:      the row, so mixing them would leave two prices under one label.
#:   2. It is paid even when the answer does NOT arrive: the embedding is already
#:      bought when the generator fails or the model refuses to answer. Precisely
#:      the hole of issue #145.
#:   3. There can be SEVERAL per turn — the chat embeds once for every
#:      `search_regulation` the model asks for, and it asks for more than one
#:      when the question has two parts.
#:
#: **It does NOT count against the plan's cap and it must not.** The cap is
#: `AGENT_QUERY` (see `enforce_agent_query`, which filters on that `kind`): what
#: is sold to the user is queries, and docking two for asking something that
#: forced the model to search twice would be charging them for a decision of
#: ours. These rows exist to carry the COST, like `DOCUMENT_OCR`'s do.
AGENT_EMBEDDING = "agent_embedding"

#: ONE paid call to the geocoder (Google Geocoding), made by the AGENT to turn a
#: place name into a point before asking `/v1/public/regulation/requirements`
#: what the catalogue demands there. Its own `kind`, and not part of
#: `AGENT_QUERY`, for the embedding's three reasons: another vendor at another
#: price, paid whether or not the answer arrives, and possibly several per turn
#: (an ambiguous name resolved twice).
#:
#: **Reported by the agent, written HERE.** The agent's role has no `INSERT` on
#: `usage_events` (0129), so the call rides on the `turn` frame as a
#: `GeocodeCall` and the relay bills it with `record_metered` — the same split as
#: `record_embedding_spend`. A call the agent's cache answered is reported with
#: `cached=True` and gets NO row: nothing was bought.
#:
#: **It does NOT count against the plan's cap** (that is `AGENT_QUERY`); it
#: carries the COST, like `DOCUMENT_OCR`'s rows do. Priced per call from
#: `costs.METERED_PRICES["google_geocoding"]`, not from a model.
GEOCODE_LOOKUP = "geocode_lookup"

#: An assistant turn that came back with NO TEXT (`chat.ChatTurn.empty`).
#:
#: **Priced exactly like `AGENT_QUERY` and counted by NOBODY**, and those two
#: halves together are the whole reason this is a `kind` of its own rather than
#: a boolean or a column.
#:
#: Issue #230 wrote the contradiction down and left it open. The spend of an
#: empty turn is recorded whole — the rule `AGENT_EMBEDDING` already carries:
#: money that is gone is counted whether or not anything arrived — and it was
#: recorded as `AGENT_QUERY`, which is what `monthly_usage` filters on, so the
#: turn **spent one of the plan's queries**. That is the opposite of the rule
#: written four paragraphs below next to `DOCUMENT_OCR`: *the quota measures
#: value delivered, not calls attempted*. A FAILED read has not spent quota
#: since #118; an assistant turn that delivered not one word still did.
#:
#: **The split is by `kind` and not by column, and that was decided by looking
#: at the schema**: `usage_events.kind` is a `varchar(40)` with **no `CHECK`**
#: (measured against the database on 2026-08-20 over `pg_constraint`: that
#: table's six constraints are the PK, the tenant FK and four `NOT NULL`), so a
#: new value needs no migration — 0016 left the vocabulary open and the six
#: sources that exist today all arrived that way. A `delivered boolean` column
#: would have needed one, and would additionally force `monthly_usage` — the one
#: function that counts and the same one that refuses, see its docstring — to
#: learn a second predicate for every `kind` that carried it.
#:
#: **History is NOT rewritten** (the rule of 0066). Rows for an empty turn
#: written before this stay `agent_query` and keep counting against their month.
#: Local holds exactly ONE, from 2026-08-14: four `search_regulation` calls,
#: 25.593 input tokens, 159 output, 7.429.368 nanoeuros, with its
#: `agent_messages` row carrying an empty `content` beside it, written in the
#: same transaction (`now()` ties to the microsecond). It is also the datum that
#: qualifies the «0 of 32» the bench measured with `DEFAULT_MODEL`: that
#: measurement is over standalone questions, and this one came out of a
#: conversation with 25 k of history behind it.
#:
#: **The panel gets ANOTHER line, not a footnote on the assistant's**
#: (`costs.USAGE_KIND_LABELS`): adding them together would hide exactly what
#: this `kind` exists to make visible — how much is spent delivering nothing.
#:
#: **The gate is untouched**: `enforce_agent_query` still runs BEFORE the call,
#: so no turn is started over the cap. What changes is that a turn that went
#: wrong is no longer charged to the quota of the person it went wrong for.
#:
#: **What this row does drop out of, checked rather than assumed**: the per-tenant
#: `agent` COUNT of `/tenants` and of the worker's cost report, both of which read
#: `SUM(calls) FILTER (WHERE kind = 'agent_query')`. That is the right answer —
#: those columns say how many questions were answered — and the MONEY is not lost
#: with it: the same two queries take `SUM(cost)` over every kind, and
#: `/analitica` and `/negocio` group by kind, so the spend arrives on its own
#: line. A row that vanished from a cost total would be a bug; one that vanishes
#: from a count of answers is the count being right.
AGENT_EMPTY_TURN = "agent_empty_turn"

#: An assistant turn paid with the studio's OWN provider key (#612, D7).
#:
#: **Recorded, never counted**: the row exists so the studio's history, the tokens and the
#: back office see the turn, and its cost for the platform is zero (`record_usage(payer=)`),
#: but `monthly_usage` filters on `AGENT_QUERY`, so writing another `kind` is what keeps it
#: out of the plan's counter without any query learning an exception — `AGENT_EMPTY_TURN`'s
#: mechanism. It also means that a studio that removes its key later does not find the
#: month already spent by turns the platform never paid for.
AGENT_QUERY_BYOK = "agent_query_byok"

#: A turn of the one-time trial (`entitlements.FREE_TRIAL_TURNS`): paid by US, so it is priced
#: like any turn, and recorded under its own `kind` so the plan's monthly counter never sees
#: it (the `AGENT_EMPTY_TURN` mechanism). Its bucket is its own reservation quota, counted
#: over the studio's whole life.
AGENT_QUERY_TRIAL = "agent_query_trial"
AGENT_TRIAL_QUOTA = (
    "agent-trial"  # not `agent_trial`: a name shaped like a usage kind would need an owner
)
_TRIAL_SINCE = datetime(2000, 1, 1, tzinfo=UTC)

#: OCR of an uploaded document.
#:
#: **THE QUOTA HAS READ THESE ROWS SINCE ISSUE #118, and before that it counted
#: `documents` rows.** The previous comment asked for the change to be made «en el
#: mismo commit» as whatever stopped counting documents, and so it was: see
#: `document_ocr_allowed`, which no longer looks at the `documents` table.
#:
#: The reason for the change is that **the old counter was reset by deleting**.
#: `DELETE /v1/documents/{id}` is a hard delete (`session.delete`), so counting
#: `documents` rows turned the monthly cap into a suggestion: upload twenty,
#: delete twenty, upload another twenty, and the Gemini spend is already done all
#: three times. While EXPERT was unlimited that bounded nothing anyway; with a
#: real ceiling, a counter the user can zero out himself is no ceiling.
#:
#: `usage_events` has no route that deletes or updates it — it is written with
#: `record_usage` and nothing else — so it is a record that only grows.
#:
#: **What does NOT change is what gets counted**: `record_usage(DOCUMENT_OCR)` is
#: called exactly when `extraction.status == "DONE"` (`routes/documents.py`),
#: which is the same condition the old counter looked at. A FAILED read did not
#: spend quota and still does not: the quota measures value delivered, not calls
#: attempted, and charging somebody for our own failure would be hostile.
DOCUMENT_OCR = "document_ocr"

#: A Google Maps instantiation. NOT a metered capability — no plan gates it and
#: no cap applies — but recorded because it is the platform's largest variable
#: cost once the free allowance runs out, and because 10.000 free loads a month
#: is a cliff you want to see coming rather than read about on an invoice.
#:
#: Counted from the BROWSER, on `new maps.Map()`, because that is what Google
#: bills. A server-side count of page renders would miss every client-side
#: navigation that rebuilds the map — which, with view transitions on, is most
#: of them.
MAP_LOAD = "map_load"

#: One drone briefing asked for with a studio's read-only API key (#585). The
#: monthly cap is `drone_briefings_per_month`, per studio over all its keys, and
#: the row carries no price (`costs.NO_COST_ON_THE_ROW`).
DRONE_BRIEFING = "drone_briefing"

#: One FORECAST call to Open-Meteo (issue #191).
#:
#: **It is the call TO THE PROVIDER, not the request to `/v1/geo/weather`, and
#: that difference is the whole issue.** Open-Meteo bills its own calls, not
#: ours, and one request of ours does not equal one of theirs by a factor that is
#: not even constant: with `date=` set, the full 16-day window is asked for even
#: when the plan is only going to walk seven of them (see `geo.py::_por_plan` and
#: issue #98). Counting incoming requests would give a wrong number with the look
#: of rigour, which is exactly what issues #182 and #189 cannot use.
#:
#: **It carries no cost on the row and that gap is expected**: today the tariff
#: is a real zero —the free tier— and not an «I do not know». It is written with
#: its reason in `costs.NO_COST_ON_THE_ROW`. When #182 brings a commercial
#: tariff, the price goes into `costs.py` with its date and its source and these
#: rows start being worth money: that is why they are being written today,
#: because a datum that is not stored does not exist retroactively.
#:
#: **It is not a metered capability and it cannot bound anything**: there is no
#: monthly cap and no 402 behind it. A counter that turned query number eleven
#: into a refusal in front of somebody about to take off would be worse than the
#: invoice it means to avoid.
WEATHER_FORECAST = "weather_forecast"

#: One terrain ELEVATION call to Open-Meteo (Copernicus DEM GLO-90).
#:
#: Same provider and same licence as the forecast, and a different `kind` **on
#: purpose**: they are two different calls, and the day they are priced
#: differently —or only one of the two enters a contract— joining them now would
#: force the history to be reinterpreted, which is exactly what a history cannot
#: be asked to do.
#:
#: `/v1/geo/airspace` asks for it on every query and so does the classification
#: of a community spot, so its volume is not deducible from the forecast's.
TERRAIN_ELEVATION = "terrain_elevation"

#: One call to Open-Meteo for the weather of a PAST day — the context of a flight
#: (issue #244). Since 2026-09-09 it is the forecast endpoint asked with a past
#: `start_date`, on the same host and the same key as `WEATHER_FORECAST`; the
#: first version read the Historical Weather API, a product the plan does not
#: carry, and the name of the kind is from then.
#:
#: Still a `kind` of its own and not a reuse of `WEATHER_FORECAST`, and the host
#: no longer being different does not change the argument: it answers a different
#: question about our own volume — the forecast is somebody planning, this is
#: somebody looking at what already happened, and one of those two grows with the
#: number of flights stored rather than with traffic. The day one of the two is
#: priced differently, a history that had folded them would have to be
#: reinterpreted.
#:
#: Not a metered capability either, and less so than the forecast: there is no cap,
#: no 402, and the calls are bounded by the number of flights a studio has.
WEATHER_ARCHIVE = "weather_archive"

#: One call to the Dirección General del Catastro's INSPIRE WFS (issue #280):
#: the building footprints around a shoot's point, and —only when that answer is
#: empty— the cadastral parcels, which is how «no building here» is told apart
#: from «this cadastre does not cover here» (Navarra, the País Vasco).
#:
#: **Counted although it costs nothing, and the reason is the map's (#212).** The
#: service is public, CC BY 4.0 and carries no price and no non-commercial
#: clause, so there is no invoice and no licence to expose. What there is, is a
#: THIRD PARTY this screen depends on by courtesy and not by contract: the day it
#: has to be mirrored, or asked for a quota, that decision is taken with the
#: series in front, and a series that is not kept from today does not exist
#: backwards. One kind for both services: same provider, same licence, same (no)
#: price, and the log line `cadastre_upstream` says which one each call was.
#: Recorded per CALL that leaves, not per request — the in-process cache
#: (`aerset_api.cadastre`) answers repeats without a row, and that saving is
#: exactly what the series has to show.
CADASTRE_LOOKUP = "cadastre_lookup"

#: One call to AEMET OpenData (issue #287): the latest hourly observations of
#: every station, asked in TWO steps — the metadata answer, then the `datos` URL
#: it points at — and each step is a row, because each is a request against the
#: key's quota. Free, attribution-only licence, so counted and never priced, the
#: Catastro's argument: a third party this block depends on by courtesy, whose
#: quota is per KEY. The process cache (`aerset_api.aemet`, ten minutes)
#: answers the rest without a row, and that saving is what the series shows.
AEMET_OBSERVATION = "aemet_observation"

#: One call to adsb.lol's `/v2/point` (issue #296): the ADS-B traffic around a
#: CELL of the key grid, which the in-process cache of `aerset_api.air_traffic`
#: then filters for every shoot in that cell.
#:
#: **Counted although it costs nothing, and for the map's and the Catastro's
#: reason**: the service is free, ODbL, run by volunteers, with no published rate
#: and a written request to be contacted before production use. The day it asks
#: for a key «by feeding», or for a quota, that conversation happens with this
#: series in front. Recorded per call that LEAVES, never per request: the cache
#: answering nine viewers of one cell with one call is exactly what the series
#: has to show. **The row carries no position** — `usage_events` has a `ref_id`
#: and nothing is put in it, because an aircraft's position is not ours to keep
#: (ODbL §4.4, `aerset_domain.air_traffic`).
AIR_TRAFFIC_LOOKUP = "air_traffic_lookup"

#: One call to the Open Glider Network's live gateway (`live.glidernet.org`,
#: issue #304): the FLARM, FANET and OGN-tracker positions inside the box of a
#: CELL, which `aerset_api.glider_traffic` then filters for every shoot in it.
#: Free, ODbL, run by volunteers with no published limit: counted per call that
#: LEAVES and never priced, `AIR_TRAFFIC_LOOKUP`'s reason word for word. **No
#: position in the row** either.
OGN_LOOKUP = "ogn_lookup"

#: One question to the OGN Devices Database (`ddb.glidernet.org`, #304) about the
#: device ids a gateway answer named, to honour the owners' «do not track me»
#: choice before anything is drawn. Free and counted, never priced; the row
#: carries no device id (`ref_id` stays empty), because which devices were near a
#: shoot is exactly what is not ours to keep.
OGN_DEVICES_LOOKUP = "ogn_devices_lookup"

#: One call to OpenFreeMap for the shoot's buildings (issue #292): the TileJSON
#: that names this week's tile set, or one z14 vector tile whose `building` layer
#: the server decodes to say «the tallest buildings within 300 m» on a phone, where
#: nothing is drawn. Free, commercial use allowed, no published rate; counted per
#: call that LEAVES and never priced — the map's and the Catastro's reason: a
#: third party this depends on by courtesy. The process cache
#: (`aerset_api.building_tiles`, a day per tile) answers the rest without a row.
BUILDING_TILE = "building_tile"

#: **THE GOOGLE MAPS FREE TIER LIVED HERE, and it went on 2026-08-13 along with
#: the tariff (issue #212).** It was `MAP_LOADS_FREE_PER_MONTH = 10_000` (per
#: ACCOUNT, not per tenant), its 80% warning threshold and
#: `platform_map_loads_this_month`, which counted every tenant's loads to know
#: whether the next one was billed. With no paid provider there is no next load
#: to bill: the maps are served by MapLibre + OpenFreeMap + PNOA and none of them
#: charges per load.
#:
#: Two things measured before deleting them, and they are the interesting half:
#: **not one of the three had a single caller in this application** —the real
#: watchman is `jobs/map_budget.py`, in the worker— and the query read
#: `usage_events` directly, without switching `app.platform` on, so under that
#: table's `FORCE` RLS it would have answered **zero rows and no error** since
#: migration 0052. A dead watchman that was also looking through a bricked-up
#: window.
#:
#: The `MAP_LOAD` `kind` STAYS: the load is still counted, what it no longer has
#: is a price. See `costs.TARIFAS_RETIRADAS`.


def _raise_agent_exhausted(plan: Plan, cap: int, locale: Locale) -> NoReturn:
    """The 402 of an assistant cap that is spent. Shared by the gate and the reservation."""
    copy = quota_messages(locale)
    # **The message changes depending on whether there is a plan above, and that
    # is not cosmetics** (issue #118). Until EXPERT had a ceiling, every
    # assistant cap fell on a plan with another one above it, so «mejorar de
    # plan» was always a real way out. Saying that to an EXPERT —who already pays
    # for the top plan— turns a deliberate ceiling into a dead end, and a cap
    # that reads as a bug reads as a broken product. This lesson has already come
    # up three times in this repository.
    #
    # At the very top the cap is what it is: protection against automated
    # consumption, not a sales lever. It is said in those words, the figure is
    # said, and it points at the one door that does exist, which is talking to
    # us.
    if plan_above(plan) is None:
        raise QuotaExceeded(
            copy.agent_ceiling.format(
                count=_thousands(cap, copy.thousands_separator), plan=PLAN_INFO[plan]["name"]
            ),
            upgradable=False,
        )

    # And the way out offered is the one that exists. Until #77 this sentence
    # said «también puedes ganar créditos subiendo spots a la comunidad», which
    # was sending somebody off to document a place so as to keep asking.
    # Raw figure, like the storyboard's twin above and for the same reason.
    raise QuotaExceeded(copy.agent_exhausted.format(count=cap))


async def enforce_agent_query(
    session: AsyncSession, tenant_id: str, when: datetime, *, locale: Locale = DEFAULT_LOCALE
) -> Plan:
    """Gate + monthly cap for a regulatory-agent call. Call BEFORE the Gemini
    request; record_usage() after it succeeds.

    **The plan's cap is the only gate, since issue #77.** Until migration 0079
    there was a second one: past the cap a credit was spent from the ones the
    community handed out, which is as good as saying that uploading spots paid
    for model calls. The credits are withdrawn whole —an assistant query is
    platform use and that is paid for with the plan— so `app_spend_credit` no
    longer exists and the `user_id` parameter, which was only there to call it,
    went with it. See the points header of `aerset_domain.spots`.

    **Returns the plan it just resolved** (issue #99): which model answers this
    question depends on it, and asking twice inside one request is how the same
    question ends up with two answers.
    """
    plan = await get_plan(session, tenant_id)
    check_feature(plan, "agent", locale=locale)
    cap = limits_for(plan).agent_queries_per_month
    if cap is None:
        return plan
    if await monthly_usage(session, tenant_id, AGENT_QUERY, when) < cap:
        return plan

    _raise_agent_exhausted(plan, cap, locale)


def _raise_too_many_at_once(max_concurrent: int | None, locale: Locale) -> NoReturn:
    """The ONE place the simultaneous-turns refusal is spoken (one condition, one key)."""
    raise TooManyAtOnce(
        refusal("quota.too_many_at_once", locale, count=max_concurrent or 0),
        code="quota.too_many_at_once",
    )


async def reserve_agent_query(
    session: AsyncSession,
    tenant_id: str,
    when: datetime,
    *,
    locale: Locale = DEFAULT_LOCALE,
    user_id: str | None = None,
    units: int = 1,
    payer: str = reservations.PLATFORM,
    ttl_s: int = reservations.DEFAULT_TTL_S,
    own_key: bool = False,
    trial_ok: bool = False,
) -> tuple[Plan, reservations.Reservation]:
    """`enforce_agent_query` that RESERVES the unit (issue #543).

    The gate every paid assistant call goes through. Same refusals as
    `enforce_agent_query` and in the same order — feature, then cap — plus the
    platform's budget (a 503) and, when a plan sets one, the simultaneous turns.
    **What changes is that the count and the reservation are one atomic step**
    (`reservations.reserve`): N requests in parallel can no longer all read «9 of 10».

    The caller OWNS the reservation from here and must end it with exactly one of
    `reservations.settle` (in the transaction that writes the usage row),
    `reservations.refund` (the call provably did not spend) or
    `reservations.abandon` (it may have spent and left no row).

    `units` is what the call weighs against the cap: 1 for a turn, the pre-flight
    video's `ASSISTANT_QUERIES_PER_READING` for a clip. Over the cap by at most
    `units - 1`, like the old check: `used < cap` passes.
    """
    plan = await get_plan(session, tenant_id)
    check_feature(plan, "agent", locale=locale)
    limits = limits_for(plan)
    cap = limits.agent_queries_per_month
    max_concurrent = CONCURRENT_AGENT_TURNS[plan]
    if trial_ok and plan == Plan.FREE and not own_key and units == 1:
        # The one-time trial goes first (see `FREE_TRIAL_TURNS`). Same platform budget, same
        # simultaneous-turns lease; its bucket is lifetime, so an old row still counts.
        await reservations.check_platform_budget(session, locale=locale)
        trial = await reservations.reserve(
            session,
            tenant_id,
            AGENT_TRIAL_QUOTA,
            weights={AGENT_QUERY_TRIAL: 1},
            cap=FREE_TRIAL_TURNS,
            when=_TRIAL_SINCE,
            ttl_s=ttl_s,
            user_id=user_id,
            payer=reservations.PLATFORM,
            est_nanoeuros=reservations.ESTIMATE_NANOEUROS_PER_UNIT,
            max_concurrent=max_concurrent,
            locale=locale,
        )
        if trial.status == "concurrency":
            _raise_too_many_at_once(max_concurrent, locale)
        if trial.reservation is not None:
            return plan, trial.reservation
    if own_key:
        # The studio's own provider key pays (#612, D7): the plan's monthly cap is about OUR
        # money and does not apply, and the platform's budget is not touched. What stays is
        # the feature gate above and the simultaneous-turns lease.
        payer = reservations.BYOK
        cap = None
        max_concurrent = OWN_KEY_CONCURRENT_TURNS
    if payer == reservations.PLATFORM:
        await reservations.check_platform_budget(session, locale=locale)
    outcome = await reservations.reserve(
        session,
        tenant_id,
        AGENT_QUERY,
        weights=QUOTA_WEIGHTS[AGENT_QUERY],
        cap=cap,
        when=when,
        units=units,
        ttl_s=ttl_s,
        user_id=user_id,
        payer=payer,
        est_nanoeuros=reservations.ESTIMATE_NANOEUROS_PER_UNIT * units
        if payer == reservations.PLATFORM
        else 0,
        max_concurrent=max_concurrent,
        locale=locale,
    )
    if outcome.status == "cap":
        assert cap is not None
        _raise_agent_exhausted(plan, cap, locale)
    if outcome.status == "concurrency":
        _raise_too_many_at_once(max_concurrent, locale)
    assert outcome.reservation is not None
    return plan, outcome.reservation


async def geocodings_left(session: AsyncSession, tenant_id: str, when: datetime) -> int | None:
    """What the studio may still geocode THIS month, or `None` when its plan has no ceiling.

    Counted from the `geocode_lookup` rows (one per PAID call; a cached answer writes none),
    by the API because the agent's role cannot read them. It is a photograph taken as the
    turn starts: the tool counts what it spends inside the turn against it. Not a gate and
    never a 402 — the tool degrades to «give me the coordinates» (`GEOCODINGS_PER_MONTH`).
    """
    cap = GEOCODINGS_PER_MONTH[await get_plan(session, tenant_id)]
    if cap is None:
        return None
    return max(0, cap - await monthly_usage(session, tenant_id, GEOCODE_LOOKUP, when))


async def enforce_drone_briefing(
    session: AsyncSession, tenant_id: str, when: datetime, *, locale: Locale = DEFAULT_LOCALE
) -> int | None:
    """Monthly cap for a briefing asked for with an API key (#585). 402 when spent.

    Checked BEFORE the work and recorded AFTER it succeeds, like the assistant:
    a briefing that failed half way gave the caller nothing. Every plan has the
    capability (the owner's decision of 2026-11-28), so there is no feature gate
    here — only the figure. Returns the cap, `None` for unlimited.
    """
    plan = await get_plan(session, tenant_id)
    cap = limits_for(plan).drone_briefings_per_month
    if cap is None or await monthly_usage(session, tenant_id, DRONE_BRIEFING, when) < cap:
        return cap
    if plan_above(plan) is None:
        raise ApiKeyQuotaExhausted(
            refusal("api_key.briefings_ceiling", locale, count=cap, plan=PLAN_INFO[plan]["name"]),
            code="api_key.briefings_ceiling",
            upgradable=False,
        )
    raise ApiKeyQuotaExhausted(
        refusal("api_key.briefings_exhausted", locale, count=cap),
        code="api_key.briefings_exhausted",
        upgradable=True,
    )


async def document_ocr_allowed(session: AsyncSession, tenant_id: str, when: datetime) -> bool:
    """Whether to run OCR on an upload — a boolean, NOT a raise.

    Uploading a document is never gated; only the machine reading of it is. So a
    plan without OCR, or one over its monthly cap, uploads fine and simply skips
    the extraction (the UI then asks for the expiry by hand). Raising here would
    block storage, which the free tier is promised.

    **The counter is the `usage_events` rows, not the `documents` ones**
    (issue #118). Both count the same thing — `record_usage(DOCUMENT_OCR)` is
    written exactly when the extraction comes out `DONE` — but one can be zeroed
    and the other cannot: deleting a document is a hard delete, so uploading,
    deleting and uploading again gave free reads indefinitely. The Gemini spend
    was already done. See the `DOCUMENT_OCR` constant.

    Only a DONE read spends quota: a FAILED one gave the operator nothing, and a
    SKIPPED one was never attempted. The quota measures value delivered, not
    calls.
    """
    plan = await get_plan(session, tenant_id)
    if not limits_for(plan).document_ocr:
        return False
    cap = limits_for(plan).document_ocr_per_month
    if cap is None:
        return True
    return await monthly_usage(session, tenant_id, DOCUMENT_OCR, when) < cap


async def record_usage(
    session: AsyncSession,
    tenant_id: str,
    kind: str,
    ref_id=None,
    *,
    model: str | None = None,
    usage: TokenUsage | None = None,
    gateway_cost: GatewayCost | None = None,
    payer: str | None = None,
) -> None:
    """Append one metered-usage row, with what it cost when that is known.

    `gateway_cost` (aerset#610): when the LiteLLM proxy stated the real cost of the call
    (`x-litellm-response-cost`), that figure is the row's cost, converted at the frozen
    `USD_TO_EUR` and rounded UP like every other row; `unit_prices` then says
    `source: "litellm"` with the USD and the call id, so the daily reconciliation can sum the
    exact figure. Without it (streaming, direct backend) the row is priced by tokens as always
    and says `source: "tokens"` only when the gateway was involved.

    Idempotency is not attempted: a paid call made twice is two rows, which is
    the honest count.

    `usage` is optional because not every metered action calls a priced model —
    but when it does, the cost is computed HERE from real token counts rather
    than estimated later, and the price table is frozen onto the row so history
    does not move when the vendor reprices. See `aerset_domain.costs` for why
    the unit is nano-euros and why reasoning tokens are counted separately.
    """
    event = UsageEvent(tenant_id=tenant_id, kind=kind, ref_id=ref_id)
    if usage is not None and model:
        price = price_for(model)
        event.model = model
        event.input_tokens = usage.input_tokens
        event.output_tokens = usage.output_tokens
        event.reasoning_tokens = usage.reasoning_tokens
        event.cost_nanoeuros = cost_nanoeuros(model, usage)
        event.unit_prices = {
            "input_per_million_usd": price.input_per_million_usd,
            "output_per_million_usd": price.output_per_million_usd,
            "usd_to_eur": price.eur_rate,
            "cached_input_ratio": price.cached_input_ratio,
            "cached_tokens": usage.cached_tokens,
            "reviewed_at": PRICES_REVIEWED_AT,
        }
        if gateway_cost is not None and gateway_cost.usd is not None:
            nano = gateway_cost.usd * USD_TO_EUR * NANO
            whole = int(nano)
            event.cost_nanoeuros = whole + (1 if nano > whole else 0)
            event.unit_prices = {
                **dict(event.unit_prices or {}),
                "source": "litellm",
                "cost_usd": gateway_cost.usd,
                "call_id": gateway_cost.call_id,
            }
        elif gateway_cost is not None:
            event.unit_prices = {**dict(event.unit_prices or {}), "source": "tokens"}
    if payer == "byok" and event.model:
        # The studio paid the provider with its own key (#612): the tokens stay on the row,
        # the cost for the platform is zero, and the row says whose money it was.
        event.cost_nanoeuros = 0
        event.unit_prices = {**dict(event.unit_prices or {}), "source": "byok", "payer": "byok"}
    session.add(event)
    await session.flush()


async def record_embedding_spend(
    session: AsyncSession, tenant_id: str, spend: EmbeddingSpend
) -> None:
    """The sink `aerset_domain.retrieval.retrieve()` calls to bill an embedding.

    The domain decides WHEN —right after the provider answers, before the search
    and whatever happens to the answer, which is the rule of `AGENT_EMBEDDING`—
    and this decides WHERE and AT WHAT PRICE, because `usage_events` and
    `costs.price_for` are the API's authority and `packages/shared-domain` must
    not import from `apps/*`.

    It is a module-level function and not a closure over the tenant on purpose:
    a closure would let a call site pass the sink of one studio alongside the
    `tenant_id` of another, and the two would disagree in silence. Here the
    domain hands both down from the same call, so they cannot.
    """
    await record_usage(session, tenant_id, AGENT_EMBEDDING, model=spend.model, usage=spend.usage)


async def record_metered(
    session: AsyncSession,
    tenant_id: str,
    kind: str,
    *,
    price: MeteredPrice,
    units: int = 1,
    ref_id=None,
) -> None:
    """Append one usage row priced PER UNIT from `costs.METERED_PRICES`, not per token.

    **Built, not reused — measured on 2026-09-17 before writing it.** `record_usage`
    prices a row only when BOTH `usage` and `model` are given: `price_for(model)`
    over token counts, nothing else. The per-call kinds that already exist —
    `map_load`, `weather_forecast`, `terrain_elevation` — are written UNPRICED on
    purpose (`costs.NO_COST_ON_THE_ROW` carries each reason), and `METERED_PRICES`
    was read only when SIZING a plan. There was no path in this application that
    put a price on a row per call. This is that path, and it is the one the
    geocoding of wave 91 (`GEOCODE_LOOKUP`) needs: one paid call to Google, one
    row, one price.

    `cost_nanoeuros = ceil(units * price.eur_per_unit * NANO)` — rounded UP and
    never down, the rule `costs.cost_nanoeuros` already applies to tokens: across
    thousands of small calls a round-half-down understates the bill, and this
    number exists to protect a margin.

    `unit_prices` FREEZES the tariff on the row — `eur_per_unit`, `unit`,
    `free_per_month`, `usd_to_eur`, `reviewed_at` — the same freezing the token
    row gets, so history does not move when the vendor reprices. `free_per_month`
    is written and NOT subtracted: the allowance is per account and shared with
    the studio's own geocoder, so which call is the free one is a platform-level
    question, and a row that priced itself at zero for being «within the free
    tier» would be the impossible allocation `map_load` was never given.

    No quota is enforced here and none may be: `enforce_agent_query` filters on
    `AGENT_QUERY`, and a kind written by this function must not count against
    the plan's cap — it carries the COST, like `DOCUMENT_OCR`'s rows do.
    """
    if units < 0:
        raise ValueError("a metered call cannot have negative units")
    nano = units * price.eur_per_unit * NANO
    whole = int(nano)
    event = UsageEvent(tenant_id=tenant_id, kind=kind, ref_id=ref_id)
    event.cost_nanoeuros = whole + (1 if nano > whole else 0)
    event.unit_prices = {
        "eur_per_unit": price.eur_per_unit,
        "unit": price.unit,
        "free_per_month": price.free_per_month,
        "usd_to_eur": USD_TO_EUR,
        "reviewed_at": PRICES_REVIEWED_AT,
    }
    session.add(event)
    await session.flush()


# ---------------------------------------------------------------------------
# The media library's capacity and its monthly downloads (ADR-060, issue #383)
# ---------------------------------------------------------------------------

#: One row per signed URL to an ORIGINAL, carrying the object's bytes in
#: `usage_events.size_bytes` (migration 0161): the unit of the monthly download
#: cap. Priced at GCS's egress (`costs.storage_egress_gib`) only for the
#: estimate; the row itself goes without a cost — the egress is billed per
#: ACCOUNT with a free allowance, so which download is the billed one is a
#: platform question (`costs.NO_COST_ON_THE_ROW`).
MEDIA_DOWNLOAD = "media_download"


def media_library_on() -> bool:
    """The feature's switch (`MEDIA_LIBRARY_ENABLED`), read at call time."""
    return get_settings().media_library_enabled


@dataclass(frozen=True)
class MediaStorage:
    """What a studio holds against what it may hold. ONE reading for two readers.

    The upload route refuses with it and `/v1/tenant` paints the counter with
    it — the rule of `monthly_usage` and of the member cap (#118, #142): the
    number shown is the number that refuses.
    """

    plan: Plan
    #: The ledger's `media_bytes` (originals + posters), kept by a trigger.
    stored_bytes: int
    #: Open reservations: declared bytes of uploads not finished yet.
    reserved_bytes: int
    #: The add-on's bytes, written only by the Stripe webhook.
    extra_bytes: int

    @property
    def capacity(self) -> int:
        return storage_capacity(self.plan, self.extra_bytes)

    @property
    def used(self) -> int:
        return self.stored_bytes + self.reserved_bytes


async def media_storage_usage(session: AsyncSession, tenant_id: str) -> MediaStorage:
    """Read the ledger and the open reservations, under the request's RLS."""
    plan = await get_plan(session, tenant_id)
    row = (
        await session.execute(
            text(
                "SELECT coalesce((SELECT media_bytes FROM tenant_storage WHERE tenant_id = :t), 0),"
                " coalesce((SELECT extra_bytes FROM tenant_storage WHERE tenant_id = :t), 0),"
                " coalesce((SELECT sum(declared_bytes) FROM media_uploads"
                "            WHERE tenant_id = :t AND expires_at > now()), 0)"
            ),
            {"t": tenant_id},
        )
    ).one()
    return MediaStorage(
        plan=plan, stored_bytes=int(row[0]), extra_bytes=int(row[1]), reserved_bytes=int(row[2])
    )


def _rung_with_more(plan: Plan, measure) -> bool:
    """Is there a plan above whose `measure` is larger? What `upgradable` means."""
    above = plan_above(plan)
    while above is not None:
        if measure(above) > measure(plan):
            return True
        above = plan_above(above)
    return False


async def enforce_media_upload(
    session: AsyncSession,
    tenant_id: str,
    declared_bytes: int,
    kind: str,
    *,
    locale: Locale = DEFAULT_LOCALE,
) -> MediaStorage:
    """402 when this file does not fit: too big for the plan, or no room left.

    Called BEFORE a byte moves (the session is opened after this answers), under
    a per-studio advisory lock held to the end of the transaction so two uploads
    opened at the same instant cannot both see the room only one of them fits
    in. The lock and not `FOR UPDATE`: the app role holds no `UPDATE` on the
    ledger, on purpose (0161).
    """
    from aerset_api.refusals import StorageQuotaExhausted

    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('media:' || :t, 0))"),
        {"t": tenant_id},
    )
    found = await media_storage_usage(session, tenant_id)
    biggest = media_file_max(found.plan, kind)
    if declared_bytes > biggest:
        size, limit = human_bytes(declared_bytes, locale), human_bytes(biggest, locale)
        upgradable = _rung_with_more(found.plan, lambda p: media_file_max(p, kind))
        if kind == "video":
            raise StorageQuotaExhausted(
                refusal("storage.video_too_big", locale, size=size, limit=limit),
                code="storage.video_too_big",
                upgradable=upgradable,
            )
        raise StorageQuotaExhausted(
            refusal("storage.photo_too_big", locale, size=size, limit=limit),
            code="storage.photo_too_big",
            upgradable=upgradable,
        )
    if found.used + declared_bytes > found.capacity:
        raise StorageQuotaExhausted(
            refusal(
                "storage.full",
                locale,
                used=human_bytes(found.used, locale),
                capacity=human_bytes(found.capacity, locale),
            ),
            code="storage.full",
            upgradable=_rung_with_more(found.plan, lambda p: limits_for(p).media_storage_bytes),
        )
    return found


async def media_downloads_used(session: AsyncSession, tenant_id: str, when: datetime) -> int:
    """Bytes of originals handed out this calendar month. Gate and counter alike."""
    return int(
        (
            await session.execute(
                select(func.coalesce(func.sum(UsageEvent.size_bytes), 0)).where(
                    UsageEvent.tenant_id == tenant_id,
                    UsageEvent.kind == MEDIA_DOWNLOAD,
                    UsageEvent.created_at >= _month_start(when),
                )
            )
        ).scalar_one()
    )


async def enforce_media_download(
    session: AsyncSession,
    tenant_id: str,
    size_bytes: int,
    when: datetime,
    *,
    locale: Locale = DEFAULT_LOCALE,
) -> None:
    """402 when handing out this original would pass the month's download cap.

    Never silently: the cap exists because serving is what costs (0,110 €/GiB
    against 0,021 € to keep it a month), and a download that quietly fails would
    read as a broken library. Locked like the upload so two clicks at once
    cannot both slip under the cap.
    """
    from aerset_api.refusals import StorageQuotaExhausted

    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('media-dl:' || :t, 0))"),
        {"t": tenant_id},
    )
    plan = await get_plan(session, tenant_id)
    cap = limits_for(plan).media_download_bytes_per_month
    used = await media_downloads_used(session, tenant_id, when)
    if used + size_bytes > cap:
        raise StorageQuotaExhausted(
            refusal(
                "storage.downloads_exhausted",
                locale,
                used=human_bytes(used, locale),
                limit=human_bytes(cap, locale),
                size=human_bytes(size_bytes, locale),
            ),
            code="storage.downloads_exhausted",
            upgradable=_rung_with_more(
                plan, lambda p: limits_for(p).media_download_bytes_per_month
            ),
        )


async def record_media_download(
    session: AsyncSession, tenant_id: str, item_id, size_bytes: int
) -> None:
    """The row the download cap counts, written in the request that signs the URL."""
    session.add(
        UsageEvent(tenant_id=tenant_id, kind=MEDIA_DOWNLOAD, ref_id=item_id, size_bytes=size_bytes)
    )
    await session.flush()


# ---------------------------------------------------------------------------
# Places search sessions (issue #543)
# ---------------------------------------------------------------------------

#: One row per Places autocomplete SESSION a studio opened, carrying the session token as
#: `ref_id` (the token is a UUID) and the per-session price on the row, so it enters the
#: platform's daily budget. The unit of the monthly cap `PLACES_SESSIONS_PER_MONTH`.
PLACES_SESSION = "places_session"


#: How long a counted token keeps being honoured as ONE session. Google closes a session
#: after a few minutes of silence or when its details call lands; a token that comes back
#: later is a new session for Google, so it is a new unit for us. Without this a counted
#: UUID would be free forever (issue #543).
PLACES_SESSION_WINDOW = "10 minutes"


async def places_session_is_open(session: AsyncSession, tenant_id: str, token: uuid.UUID) -> bool:
    """Whether this token was counted within `PLACES_SESSION_WINDOW` (so it costs nothing new)."""
    return bool(
        await session.scalar(
            text(
                "SELECT 1 FROM usage_events WHERE tenant_id = :t AND kind = :k AND ref_id = :r "
                f"AND created_at > now() - interval '{PLACES_SESSION_WINDOW}' LIMIT 1"
            ),
            {"t": tenant_id, "k": PLACES_SESSION, "r": token},
        )
    )


async def authorize_places_session(
    session: AsyncSession,
    tenant_id: str,
    token: uuid.UUID,
    when: datetime,
    *,
    locale: Locale = DEFAULT_LOCALE,
    user_id: str | None = None,
) -> bool:
    """Let ONE Places session through, counting it the first time its token is seen.

    The web's `/api/lugares` calls this BEFORE it calls Google, with the session token it
    is about to use. Google bills a session once however many keystrokes ride on it, so
    **a token already on a row is not counted again** (`ref_id`): the suggest requests and
    the details request that closes it are one unit. A NEW token is reserved against the
    plan's monthly cap atomically, priced, and settled in this request's transaction.

    Returns whether the token was new. Raises `PlacesQuotaExhausted` (402) over the cap and
    `PlatformPaused` (503) when the platform's AI/third-party budget is spent.

    Two requests racing on the SAME new token may both count it: one extra unit against
    the studio in a rare race, the safe direction. They cannot both pass the CAP, which is
    what the reservation guards.
    """
    if await places_session_is_open(session, tenant_id, token):
        return False
    plan = await get_plan(session, tenant_id)
    cap = PLACES_SESSIONS_PER_MONTH[plan]
    price = METERED_PRICES["places_autocomplete_session"]
    await reservations.check_platform_budget(session, locale=locale)
    outcome = await reservations.reserve(
        session,
        tenant_id,
        PLACES_SESSION,
        weights={PLACES_SESSION: 1},
        cap=cap,
        when=when,
        user_id=user_id,
        est_nanoeuros=int(price.eur_per_unit * NANO),
        locale=locale,
    )
    if outcome.status != "ok":
        raise PlacesQuotaExhausted(
            refusal("quota.places_exhausted", locale, count=cap),
            code="quota.places_exhausted",
            upgradable=plan_above(plan) is not None,
        )
    assert outcome.reservation is not None
    try:
        await record_metered(session, tenant_id, PLACES_SESSION, price=price, ref_id=token)
        await reservations.settle(session, outcome.reservation)
    except BaseException:
        await reservations.refund(session, outcome.reservation)
        raise
    return True
