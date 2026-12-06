# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rules that decide whether a commission exists and what it is worth.

This is money going out to a third party. One charge too many gets refunded; one
transfer too many has to be asked back for. So what is pinned here is not «that
it does not blow up», but WHAT DOES NOT GET PAID.
"""

from decimal import Decimal

import pytest

from aerset_domain.partners import (
    CODE_ALPHABET,
    CODE_LENGTH,
    COMMISSION_MONTHS,
    DEFAULT_RATE,
    DIRECTIONS,
    FORBIDDEN_SURFACES,
    SPONSORED_SURFACES,
    InvalidAffiliate,
    can_be_affiliate,
    clean_code,
    commission_for,
    is_self_referral,
    is_sponsorable,
    new_code,
)


class TestTheCode:
    def test_it_comes_from_the_alphabet_and_with_the_pinned_length(self):
        for _ in range(200):
            c = new_code()
            assert len(c) == CODE_LENGTH
            assert set(c) <= set(CODE_ALPHABET)

    def test_it_does_not_repeat_straight_away(self):
        """It does not test randomness — it tests that it is not a constant."""
        assert len({new_code() for _ in range(200)}) > 190

    def test_the_alphabet_has_no_confusable_characters(self):
        """The reason `clean_code` translates nothing.

        If somebody puts `O` or `1` in the alphabet, the code starts being
        dictated wrong over the phone and this test stops it.
        """
        assert not (set("O0I1L") & set(CODE_ALPHABET))

    def test_the_alphabet_has_no_vowels(self):
        """So that chance does not compose an offensive word in a code that is
        going to appear next to a person's name."""
        assert not (set("AEIOU") & set(CODE_ALPHABET))

    def test_it_normalises_lowercase_and_spaces(self):
        c = new_code()
        assert clean_code(f"  {c.lower()}  ") == c

    @pytest.mark.parametrize("junk", ["", None, "corto", "CON-GUION", "AEIOUAEI", "x" * 40])
    def test_what_is_not_valid_returns_none_and_does_not_blow_up(self, junk):
        """This gets called with whatever comes in a `?ref=` from the internet.
        Losing an attribution is bad; blocking a signup over a badly copied link
        is worse."""
        assert clean_code(junk) is None


class TestTheCommission:
    def test_it_is_computed_on_the_base(self):
        c = commission_for(base_cents=3900)
        assert c is not None
        assert c.amount_cents == 780  # 20% of 39,00 €
        assert c.rate == DEFAULT_RATE

    def test_it_stores_the_rate_it_was_born_with(self):
        """Lowering the rate tomorrow cannot rewrite what has already been earned."""
        c = commission_for(base_cents=3900, rate=Decimal("0.30"))
        assert c is not None
        assert c.rate == Decimal("0.30")
        assert c.amount_cents == 1170

    def test_an_invoice_at_zero_accrues_nothing(self):
        """A 100% coupon is not an error, it is that there is nothing to share."""
        assert commission_for(base_cents=0) is None

    def test_a_negative_amount_accrues_nothing(self):
        assert commission_for(base_cents=-3900) is None

    def test_it_stops_accruing_past_the_limit(self):
        assert (
            commission_for(base_cents=3900, months_already_paid=COMMISSION_MONTHS - 1) is not None
        )
        assert commission_for(base_cents=3900, months_already_paid=COMMISSION_MONTHS) is None

    def test_the_rounding_favours_whoever_gets_paid(self):
        """12,50 cents: banker's rounding would give 12. It goes to 13 on purpose —
        the cent goes to whoever cannot argue about it with us."""
        c = commission_for(base_cents=125, rate=Decimal("0.10"))
        assert c is not None
        assert c.amount_cents == 13

    @pytest.mark.parametrize("rate", [Decimal("0"), Decimal("-0.1"), Decimal("1.5")])
    def test_an_impossible_rate_blows_up_instead_of_paying(self, rate):
        with pytest.raises(InvalidAffiliate):
            commission_for(base_cents=3900, rate=rate)


class TestWhoCanBeAnAffiliate:
    def test_a_free_account_cannot(self):
        """The cheapest abuse is creating free accounts that refer each other.
        Demanding a charged subscription puts a price on every attempt."""
        assert not can_be_affiliate(plan="FREE", subscription_status="ACTIVE")

    def test_a_trial_is_not_paying(self):
        assert not can_be_affiliate(plan="PRO", subscription_status="TRIALING")

    def test_whoever_pays_can(self):
        assert can_be_affiliate(plan="PRO", subscription_status="ACTIVE")

    def test_a_bounced_payment_does_not_expel_from_the_programme(self):
        """It is a collection problem, not one of intent, and it fixes itself
        almost always. Throwing somebody out of the programme over an expired card
        would be a commercial punishment for an accounting event."""
        assert can_be_affiliate(plan="PRO", subscription_status="PAST_DUE")

    def test_a_cancelled_one_stops_being_able_to(self):
        assert not can_be_affiliate(plan="PRO", subscription_status="CANCELED")


class TestSelfReferral:
    def test_referring_oneself_is_detected(self):
        assert is_self_referral(affiliate_user_id="u1", new_user_id="u1")

    def test_referring_somebody_else_is_not(self):
        assert not is_self_referral(affiliate_user_id="u1", new_user_id="u2")

    def test_with_no_affiliate_there_is_no_self_referral(self):
        assert not is_self_referral(affiliate_user_id=None, new_user_id="u1")


class TestWhereSponsoredContentMayAppear:
    """The restriction that protects what the subscription pays for.

    This product says which papers are needed to fly legally. A paid course next
    to that verdict makes it impossible to tell the advice from the advert. These
    tests exist so that this decision cannot be undone by accident.
    """

    def test_the_neutral_surfaces_admit_sponsorship(self):
        for s in SPONSORED_SURFACES:
            assert is_sponsorable(s)

    def test_the_verdict_and_the_operational_NEVER(self):
        for s in FORBIDDEN_SURFACES:
            assert not is_sponsorable(s)

    def test_the_two_lists_do_not_touch(self):
        """If somebody adds «permisos» to the allow list, this stops it."""
        assert not (set(SPONSORED_SURFACES) & set(FORBIDDEN_SURFACES))

    def test_an_unknown_surface_carries_no_advertising(self):
        """An allow list, not a deny list: a screen nobody has classified yet
        cannot carry adverts by omission."""
        assert not is_sponsorable("pantalla-que-alguien-anadira-manana")
        assert not is_sponsorable("")


class TestTheDirections:
    def test_there_are_only_two_and_they_are_named(self):
        assert set(DIRECTIONS) == {"inbound", "outbound"}
