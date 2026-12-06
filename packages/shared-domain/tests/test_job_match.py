# SPDX-License-Identifier: AGPL-3.0-or-later
"""Does this advert fit what this person asked to hear about? (issue #231, F3)

The pure half of the cross. What is worth pinning here — and what deliberately
is NOT — comes out of the two ways this feature fails in production:

  - **an alert that is silently ON**. `job_alerts` is born switched off in both
    flags, and every default in `AlertCriteria` reproduces that: a test that
    built its criteria with `active=True` by habit would let the opt-in be lost
    and say nothing.
  - **an advert that reaches the studio that published it**. The offer page tells
    a member of the offering studio «este anuncio es tuyo» and offers no way to
    apply, so a bell notice pointing there leads to a screen that refuses the
    only action it invited.

What is NOT here is the SQL: the predicate exists twice on purpose and the two
are crossed against a real database in
`apps/worker/tests/test_job_alert_sweep.py::test_the_sql_and_the_pure_reader_agree`.
A double could not measure that, because a double would agree with whichever of
the two it was written from.
"""

from __future__ import annotations

from datetime import date

import pytest

from aerset_domain.job_match import (
    MATCH_PREDICATE_SQL,
    AlertCriteria,
    Match,
    MatchCriterion,
    OfferFacts,
    match_offer,
    matching_offers,
    reason_keys,
    reason_sentences,
)
from aerset_domain.language import LOCALES

TODAY = date(2026, 9, 9)
CANTABRIA = "Cantabria"
GALICIA = "Galicia"


def offer(**kwargs) -> OfferFacts:
    """An advert somebody could actually see: published, daytime, a month out."""
    base = {
        "posting_id": "advert-1",
        "region": CANTABRIA,
        "flight_date": date(2026, 10, 9),
        "status": "published",
        "operation_type": None,
        "at_night": False,
        "tenant_id": "offering-studio",
    }
    return OfferFacts(**{**base, **kwargs})


def on(**kwargs) -> AlertCriteria:
    """Criteria with the alert turned ON and nothing else changed."""
    return AlertCriteria(active=True, **kwargs)


# ---------------------------------------------------------------------------
# 1 · Opt-in, and it is the DEFAULT that carries it
# ---------------------------------------------------------------------------


def test_the_criteria_are_born_switched_off() -> None:
    """`job_alerts` is born off in both flags and this mirrors that.

    Not a style point: every other field defaults to «everything», so a caller
    that forgot `active` would subscribe somebody who never asked.
    """
    assert AlertCriteria().active is False


def test_a_switched_off_alert_matches_a_perfect_advert() -> None:
    verdict = match_offer(AlertCriteria(), offer(), today=TODAY)
    assert verdict.matched is False
    assert MatchCriterion.OFF in verdict.blocked_by


def test_no_row_at_all_reads_as_everything_off() -> None:
    """No row and a row with everything off are the same answer (`read_alerts`)."""
    assert AlertCriteria.from_row(None) == AlertCriteria()


def test_a_row_is_read_by_its_field_names() -> None:
    read = AlertCriteria.from_row(
        {
            "active": True,
            "regions": [CANTABRIA],
            "operation_types": ["VLOS"],
            "include_night": False,
            "min_notice_days": 15,
        }
    )
    assert read == AlertCriteria(
        active=True,
        regions=(CANTABRIA,),
        operation_types=("VLOS",),
        include_night=False,
        min_notice_days=15,
    )


# ---------------------------------------------------------------------------
# 2 · Each criterion, from BOTH directions
# ---------------------------------------------------------------------------


def test_an_unnarrowed_alert_takes_everything_and_says_so() -> None:
    verdict = match_offer(on(), offer(), today=TODAY)
    assert verdict.matched
    assert verdict.because == (MatchCriterion.ANY,)


def test_region_narrows_in_both_directions() -> None:
    criteria = on(regions=(CANTABRIA,))
    assert match_offer(criteria, offer(region=CANTABRIA), today=TODAY).matched
    refused = match_offer(criteria, offer(region=GALICIA), today=TODAY)
    assert refused.matched is False
    assert refused.blocked_by == (MatchCriterion.REGION,)


def test_operation_type_narrows_and_an_UNSTATED_type_does_not_satisfy_it() -> None:
    """A posting need not say how it is flown, and then it does NOT match.

    We do not guess that an unstated type is the one somebody asked for — that
    would be the product deciding a fact about a third party's flight in order to
    fill somebody's bell.
    """
    criteria = on(operation_types=("BVLOS",))
    assert match_offer(criteria, offer(operation_type="BVLOS"), today=TODAY).matched
    for value in ("VLOS", None):
        refused = match_offer(criteria, offer(operation_type=value), today=TODAY)
        assert refused.matched is False
        assert refused.blocked_by == (MatchCriterion.OPERATION_TYPE,)


def test_night_only_ever_removes_and_only_ever_explains_a_night_shoot() -> None:
    """A daytime shoot is not «reached because you accept nights»."""
    day = match_offer(on(), offer(at_night=False), today=TODAY)
    assert day.matched and MatchCriterion.NIGHT not in day.because

    night = match_offer(on(), offer(at_night=True), today=TODAY)
    assert night.matched and MatchCriterion.NIGHT in night.because

    refused = match_offer(on(include_night=False), offer(at_night=True), today=TODAY)
    assert refused.matched is False
    assert refused.blocked_by == (MatchCriterion.NIGHT,)


@pytest.mark.parametrize(
    ("days_out", "expected"),
    [(14, False), (15, True), (16, True)],
)
def test_the_notice_floor_is_measured_AT_the_boundary(days_out: int, expected: bool) -> None:
    """`today` is an argument precisely so this row can exist.

    A function that read the clock itself could not be tested at the boundary,
    and the boundary is the whole of `min_notice_days`.
    """
    from datetime import timedelta

    verdict = match_offer(
        on(min_notice_days=15),
        offer(flight_date=TODAY + timedelta(days=days_out)),
        today=TODAY,
    )
    assert verdict.matched is expected


def test_a_malformed_advert_fails_to_match_instead_of_raising() -> None:
    """A nightly job must not fall over because one row lost its date."""
    verdict = match_offer(on(min_notice_days=15), offer(flight_date=None), today=TODAY)
    assert verdict.matched is False
    assert verdict.blocked_by == (MatchCriterion.NOTICE,)


def test_only_a_published_advert_matches() -> None:
    for status in ("draft", "closed", "filled", "expired"):
        verdict = match_offer(on(), offer(status=status), today=TODAY)
        assert verdict.matched is False, status
        assert MatchCriterion.NOT_PUBLISHED in verdict.blocked_by


# ---------------------------------------------------------------------------
# 3 · The frontier: your own studio's advert never reaches your bell
# ---------------------------------------------------------------------------


def test_an_advert_of_your_own_studio_never_matches() -> None:
    """The offer page already refuses to let a member of the offering studio
    apply, so a notice pointing there is a dead end people report as a bug."""
    verdict = match_offer(on(), offer(), today=TODAY, own=True)
    assert verdict.matched is False
    assert MatchCriterion.OWN in verdict.blocked_by


def test_own_is_decided_by_MEMBERSHIP_and_the_caller_answers_it() -> None:
    """`matching_offers` takes the studios the reader belongs to — plural,
    because #185 exists — and this module does not look anything up."""
    adverts = [offer(posting_id="mine"), offer(posting_id="theirs", tenant_id="other")]
    kept = matching_offers(on(), adverts, today=TODAY, own_tenants=("offering-studio",))
    assert [m.posting_id for m in kept] == ["theirs"]


def test_an_advert_with_no_tenant_is_not_treated_as_yours() -> None:
    kept = matching_offers(
        on(), [offer(tenant_id=None)], today=TODAY, own_tenants=("offering-studio",)
    )
    assert len(kept) == 1


# ---------------------------------------------------------------------------
# 4 · The REASONS, which are keys and never sentences
# ---------------------------------------------------------------------------


def test_a_verdict_never_mixes_the_two_sides() -> None:
    """A reason list that mixed them would print «te avisamos porque…» over a
    sentence explaining why nobody was told."""
    matched = match_offer(on(regions=(CANTABRIA,)), offer(), today=TODAY)
    assert matched.because and not matched.blocked_by

    refused = match_offer(on(regions=(GALICIA,)), offer(), today=TODAY)
    assert refused.blocked_by and not refused.because


def test_the_keys_are_composed_in_ONE_place() -> None:
    matched = match_offer(on(regions=(CANTABRIA,)), offer(), today=TODAY)
    assert reason_keys(matched) == ("job_match.region",)

    refused = match_offer(on(regions=(GALICIA,)), offer(), today=TODAY)
    assert reason_keys(refused) == ("job_match.blocked_region",)


def test_every_key_a_verdict_can_produce_exists_in_EVERY_language() -> None:
    """A key the catalogue does not have answers WITH the key — a bell row
    reading `job_match.blocked_own`, in one language only."""
    from aerset_domain.messages import JOB_MATCH

    produced = {f"job_match.{c.value}" for c in MatchCriterion}
    produced |= {f"job_match.blocked_{c.value}" for c in MatchCriterion}
    reachable = {
        key
        for key in produced
        # `blocked_any` cannot be produced: `blocked_by` is never empty when a
        # verdict refuses, so `ANY` only ever appears as a reason to match.
        if key != "job_match.blocked_any"
        # And `off`/`not_published`/`own` are conditions of the PAIR: they can
        # only refuse, never explain a match.
        and key not in {"job_match.off", "job_match.not_published", "job_match.own"}
    }
    for locale in LOCALES:
        missing = sorted(reachable - set(JOB_MATCH[locale].notices))
        assert not missing, f"{locale} is missing {missing}"


def test_the_sentences_are_composed_in_the_READERS_language() -> None:
    verdict = match_offer(on(regions=(CANTABRIA,)), offer(), today=TODAY)
    spanish = reason_sentences(verdict, "es")
    english = reason_sentences(verdict, "en")
    assert CANTABRIA in spanish[0] and CANTABRIA in english[0]
    assert spanish != english


def test_a_sentence_never_comes_out_with_a_placeholder_showing() -> None:
    """A dropped `{hueco}` reads perfectly and is missing the fact it exists to
    carry — the failure `test_message_catalogue.py` pins for the mails."""
    for criteria, advert in (
        (on(regions=(GALICIA,)), offer()),
        (on(operation_types=("VLOS",)), offer(operation_type=None)),
        (on(min_notice_days=15), offer(flight_date=TODAY)),
        (on(include_night=False), offer(at_night=True)),
        (on(), offer()),
        (AlertCriteria(), offer()),
    ):
        verdict = match_offer(criteria, advert, today=TODAY)
        for locale in LOCALES:
            for sentence in reason_sentences(verdict, locale):
                assert "{" not in sentence, sentence
                assert sentence.strip()


def test_the_sentences_cannot_raise_on_a_verdict_built_by_hand() -> None:
    """One caller is a screen and the other a nightly job; neither can catch."""
    assert reason_sentences(Match(matched=True)) == []


# ---------------------------------------------------------------------------
# 5 · The SQL half is a copy, and this is what it must keep saying
# ---------------------------------------------------------------------------


def test_the_sql_predicate_names_every_criterion_and_the_own_frontier() -> None:
    """Anti-vacuity for the cross in the worker: the fragment has to still BE
    the predicate. A `MATCH_PREDICATE_SQL` somebody emptied would make that
    cross-check pass by matching nothing on both sides."""
    for fragment in (
        "p.status = 'published'",
        "a.regions",
        "a.operation_types",
        "a.include_night",
        "a.min_notice_days",
        "NOT EXISTS",
        '"organizationId"',
    ):
        assert fragment in MATCH_PREDICATE_SQL, fragment


def test_the_sql_predicate_binds_no_parameters() -> None:
    """It is interpolated into a `text()` statement, so a `:name` in it would
    become a bind parameter the sweep never supplies — and the sweep would die
    with `A value is required for bind parameter`, at 04:00, on a job nobody is
    watching. `::text[]` is a CAST and not a parameter, which is exactly why the
    signal is SQLAlchemy's own shape and not the bare colon.
    """
    import re

    from sqlalchemy import text

    assert not re.findall(r"(?<!:):[A-Za-z_]\w*", MATCH_PREDICATE_SQL)
    # And the statement it is spliced into really does compile.
    text(f"SELECT 1 WHERE {MATCH_PREDICATE_SQL}")
