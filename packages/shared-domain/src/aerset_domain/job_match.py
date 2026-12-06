# SPDX-License-Identifier: AGPL-3.0-or-later
"""Does this advert fit what this person asked to hear about? (issue #231, F3)

F1 (migration 0093) built the board, 0101 built the criteria a PERSON declares,
and `apps/worker/src/aerset_worker/jobs/job_alert_sweep.py` crosses the two
every night. What was missing between them is this module: the cross **as a
decision that can say WHY**, so that three different screens can stop guessing.

## Why a pure module and not one more `WHERE`

The sweep's cross lives in SQL and has to: it is one statement over every active
alert and every published advert, and it is indexed. But SQL answers `true` and
nothing else, and three things this feature owes somebody need the reason:

1. **«Con estos criterios hay N oportunidades abiertas»**, on the screen where
   the criteria are typed. An opt-in switch with no preview asks somebody to
   guess whether they have just silenced themselves or subscribed to everything —
   and the honest answer is a count of the board as it stands today.
2. **«Te avisamos de este anuncio porque…»**, on the advert itself. A bell that
   says *what* but never *why* is a bell people mute: the first useless notice is
   indistinguishable from the first useful one, and by the third nobody opens
   either.
3. **«Con estos criterios no te llegaría»**, which is the same function read the
   other way and is the only thing that turns a dead alert into a fixable one.

## The two copies, and what crosses them

The predicate exists twice on purpose — `MATCH_PREDICATE_SQL` for the sweep and
`match_offer` for everything a person reads — because the alternative is worse in
both directions: doing the nightly cross in Python means loading every alert and
every advert into a worker, and answering the screen in SQL means a round trip
per advert to learn a reason. **What stops them parting is
`apps/worker/tests/test_job_alert_sweep.py::test_the_sql_and_the_pure_reader_agree`,
which runs both over the same rows of a real database and requires the same
verdict, advert by advert.** It is the discipline `test_job_zone_vocabulary.py`
already applies to the nineteen communities: the copy is the price, and something
crossing them is what keeps it honest.

## The frontier of #223 is why the reasons are KEYS

Nothing here composes a sentence. A verdict returns `MatchCriterion` values and
the words live in `messages.JOB_MATCH`, so `test_no_promises.py` reads them and
`test_message_catalogue.py` crosses the two languages. What a reason may say is
bounded: it restates the CRITERION the person themselves wrote and the FACT the
advert published — «es en Cantabria, una de tus zonas» — and never a word about
whether that flight is legal, or theirs to fly.

## `own` is a frontier and not a nicety

An advert published by the studio you belong to must never reach your bell. Not
because it is noise —though it is— but because the offer page already tells you
«este anuncio es tuyo» and offers you no way to apply: a notice that leads to a
screen refusing the only action it invited is a bug people report as one. The
sweep excludes it by MEMBERSHIP of the offering tenant, which is the same test
`/studio/bolsa/{id}` makes, so the bell and the screen answer alike.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import job_match_reason

__all__ = [
    "MATCH_PREDICATE_SQL",
    "AlertCriteria",
    "Match",
    "MatchCriterion",
    "OfferFacts",
    "match_offer",
    "matching_offers",
    "reason_keys",
    "reason_sentences",
]


class MatchCriterion(StrEnum):
    """One thing the cross looked at. The KEY of a sentence, never the sentence.

    The five that can carry a match are the five 0101 stores; the three that can
    only ever REFUSE are conditions of the pair rather than criteria somebody
    typed — the alert is off, the advert is not published, or the advert is the
    reader's own studio's.
    """

    #: The person narrowed by zone and this advert is in one of them.
    REGION = "region"
    #: They narrowed by operation type and this advert declares one of them.
    OPERATION_TYPE = "operation_type"
    #: The advert is at night and they did not exclude nights.
    NIGHT = "night"
    #: They asked for a floor of days and the shoot clears it.
    NOTICE = "notice"
    #: They narrowed by nothing at all: every open advert reaches them.
    ANY = "any"
    #: The alert is switched off. Opt-in, and off is the state it is born in.
    OFF = "off"
    #: The advert is not taking applications.
    NOT_PUBLISHED = "not_published"
    #: The advert belongs to the studio this person is a member of.
    OWN = "own"


@dataclass(frozen=True, slots=True)
class AlertCriteria:
    """What a person asked for, i.e. one row of `job_alerts` with no database.

    Defaults are the row 0101 creates: **opt-in, born switched off**, narrowed by
    nothing, nights included, no floor. Forgetting a field therefore leaves
    somebody OUT of an alert rather than in one, which is the only direction that
    cannot hurt.
    """

    active: bool = False
    #: Empty means «all of them» and never «none»: «I did not narrow by zone» and
    #: «I ticked all nineteen» are one intent, and the empty set says it without
    #: going stale when a twentieth community is added.
    regions: tuple[str, ...] = ()
    operation_types: tuple[str, ...] = ()
    include_night: bool = True
    min_notice_days: int | None = None

    @classmethod
    def from_row(cls, row: object) -> AlertCriteria:
        """From anything that reads like a mapping — a `RowMapping`, a dict.

        No row at all is the same answer as a row with everything off, which is
        what `GET /v1/bolsa/alertas` already serves and what this mirrors.
        """
        if row is None:
            return cls()
        get = row.get if hasattr(row, "get") else (lambda k, d=None: getattr(row, k, d))  # pyright: ignore[reportAttributeAccessIssue]
        return cls(
            active=bool(get("active", False)),
            regions=tuple(get("regions", ()) or ()),
            operation_types=tuple(get("operation_types", ()) or ()),
            include_night=bool(get("include_night", True)),
            min_notice_days=get("min_notice_days", None),
        )


@dataclass(frozen=True, slots=True)
class OfferFacts:
    """The published half of an advert: exactly what a card already prints.

    Nothing here is a field the board hides. The pin, the exact window and the
    offering studio's identity are not in `job_postings` at all —the advert is a
    COPY that was born without them (F1)— so a reader of this dataclass cannot
    leak them by accident. `tenant_id` is the one internal value it carries and
    it never travels: it is compared against the reader's own membership and
    dropped.
    """

    posting_id: str
    region: str
    flight_date: date
    status: str = "published"
    operation_type: str | None = None
    at_night: bool = False
    tenant_id: str | None = None

    @classmethod
    def from_row(cls, row: object) -> OfferFacts:
        get = row.get if hasattr(row, "get") else (lambda k, d=None: getattr(row, k, d))  # pyright: ignore[reportAttributeAccessIssue]
        return cls(
            posting_id=str(get("id", get("posting_id", ""))),
            region=get("region", "") or "",
            flight_date=get("flight_date"),
            status=get("status", "published") or "published",
            operation_type=get("operation_type", None),
            at_night=bool(get("at_night", False)),
            tenant_id=get("tenant_id", None),
        )


@dataclass(frozen=True, slots=True)
class Match:
    """The verdict, with the criteria that produced it on both sides.

    `because` is only ever filled when `matched`, and `blocked_by` only when it
    is not: a reason list that mixed the two would print «te avisamos porque…»
    over a sentence explaining why nobody was told.
    """

    matched: bool
    because: tuple[MatchCriterion, ...] = ()
    blocked_by: tuple[MatchCriterion, ...] = ()
    posting_id: str = ""

    #: Kept out of the two tuples on purpose: it is a FACT of the advert, not a
    #: criterion, and the sentences that print «es en {region}» need it.
    facts: dict[str, object] = field(default_factory=dict)


def match_offer(
    criteria: AlertCriteria,
    offer: OfferFacts,
    *,
    today: date,
    own: bool = False,
) -> Match:
    """Cross one advert with one person's criteria and say why.

    `today` is an argument and never `date.today()` read in here: the sweep runs
    at 04:00 UTC, the screen answers in a request, and a function that read the
    clock itself could not be tested at a boundary — the `min_notice_days` floor
    is exactly a boundary. `own` is likewise the CALLER's answer, because who
    belongs to which studio is a read this module must not do.

    It cannot raise. A malformed advert —no date, no region— fails to match
    rather than taking a nightly job or a page down with it.
    """
    blocked: list[MatchCriterion] = []
    because: list[MatchCriterion] = []

    # The three conditions of the pair, first: none of them is a criterion
    # somebody typed, and each of them alone is a complete answer.
    if not criteria.active:
        blocked.append(MatchCriterion.OFF)
    if offer.status != "published":
        blocked.append(MatchCriterion.NOT_PUBLISHED)
    if own:
        blocked.append(MatchCriterion.OWN)

    # Zone. Empty = «all of them», so it neither narrows nor explains.
    if criteria.regions:
        if offer.region in criteria.regions:
            because.append(MatchCriterion.REGION)
        else:
            blocked.append(MatchCriterion.REGION)

    # Operation type. A `None` on the advert does NOT satisfy a narrowed alert:
    # an unstated type is not evidence that it is the one somebody asked for.
    if criteria.operation_types:
        if offer.operation_type is not None and offer.operation_type in criteria.operation_types:
            because.append(MatchCriterion.OPERATION_TYPE)
        else:
            blocked.append(MatchCriterion.OPERATION_TYPE)

    # Night only ever REMOVES, and it only ever EXPLAINS when the advert is at
    # night: «no excluiste los nocturnos» is not a reason a daytime shoot reached
    # anybody.
    if offer.at_night:
        if criteria.include_night:
            because.append(MatchCriterion.NIGHT)
        else:
            blocked.append(MatchCriterion.NIGHT)

    # The floor of days. `flight_date` missing is a malformed advert: it fails to
    # match, and it does so under the criterion that was looking at it.
    if criteria.min_notice_days is not None:
        if offer.flight_date is None or (offer.flight_date - today).days < criteria.min_notice_days:
            blocked.append(MatchCriterion.NOTICE)
        else:
            because.append(MatchCriterion.NOTICE)

    matched = not blocked
    if matched and not because:
        # Narrowed by nothing: the reason is real and it is the honest one.
        because.append(MatchCriterion.ANY)

    return Match(
        matched=matched,
        because=tuple(because) if matched else (),
        blocked_by=tuple(blocked) if not matched else (),
        posting_id=offer.posting_id,
        facts={
            "region": offer.region,
            "date": offer.flight_date,
            "operation_type": offer.operation_type,
            "days": criteria.min_notice_days,
        },
    )


def matching_offers(
    criteria: AlertCriteria,
    offers: Iterable[OfferFacts],
    *,
    today: date,
    own_tenants: Sequence[str] = (),
) -> list[Match]:
    """Every advert of `offers` this person's criteria let through, in order.

    What the preview counts. `own_tenants` is the studios the reader belongs to —
    plural because #185 exists — and it is passed rather than looked up for the
    reason `match_offer` states.
    """
    seen = set(own_tenants)
    return [
        m
        for m in (
            match_offer(
                criteria,
                offer,
                today=today,
                own=offer.tenant_id is not None and offer.tenant_id in seen,
            )
            for offer in offers
        )
        if m.matched
    ]


def reason_keys(match: Match) -> tuple[str, ...]:
    """The catalogue keys of a verdict's reasons, matched or not.

    One place composes the key so that the two callers —the offer page and the
    preferences screen— cannot drift into `job_match.region` on one and
    `job_match.blocked.region` on the other.
    """
    if match.matched:
        return tuple(f"job_match.{c.value}" for c in match.because)
    return tuple(f"job_match.blocked_{c.value}" for c in match.blocked_by)


#: The sweep's half of the cross, as a `WHERE` fragment over the aliases `a`
#: (`job_alerts`) and `p` (`job_postings`).
#:
#: **It is the SAME predicate `match_offer` implements**, written once here so
#: that the worker cannot grow a sixth condition the screens do not know about.
#: The cross-check test runs both over the same rows and requires the same
#: verdict, advert by advert.
#:
#: `= '{}'::text[]` is the «did not narrow» branch and the `ANY` is the
#: «narrowed to these». `date + int` is a date in PostgreSQL, so the floor is a
#: plain day count. The `NOT EXISTS` is the `own` frontier: an advert published
#: by a studio this person is a member of never reaches their bell, which is the
#: same test the offer page makes before refusing to show an apply button.
MATCH_PREDICATE_SQL = """
    p.status = 'published'
AND (a.regions = '{}'::text[] OR p.region = ANY(a.regions))
AND (
     a.operation_types = '{}'::text[]
     OR (p.operation_type IS NOT NULL AND p.operation_type = ANY(a.operation_types))
    )
AND (a.include_night OR NOT p.at_night)
AND (a.min_notice_days IS NULL OR p.flight_date >= current_date + a.min_notice_days)
AND NOT EXISTS (
     SELECT 1 FROM public.member m
      WHERE m."organizationId" = p.tenant_id AND m."userId" = a.user_id
    )
"""


def fmt_date(value: object) -> str:
    """Day/month/year, and it never raises. The same shape `job_alert_sweep` uses."""
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value) if value is not None else "—"


def reason_sentences(match: Match, locale: Locale = DEFAULT_LOCALE) -> list[str]:
    """The verdict's reasons as SENTENCES, in one language.

    The one composer, so the offer page and the preferences screen cannot end up
    printing two wordings of one reason. It cannot raise: the catalogue accessor
    answers with the key on anything it does not know, which is a string somebody
    can transcribe when they come to ask about it.
    """
    facts = {
        "region": match.facts.get("region") or "—",
        "operation_type": match.facts.get("operation_type") or "—",
        "date": fmt_date(match.facts.get("date")),
        "days": match.facts.get("days") if match.facts.get("days") is not None else 0,
    }
    return [job_match_reason(key, locale, **facts) for key in reason_keys(match)]
