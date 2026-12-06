# SPDX-License-Identifier: AGPL-3.0-or-later
"""Partners: who pays whom, when it accrues and when it is lost.

## ONE system with two directions, not two systems

What looked like two things —an affiliate programme and an advertising space— is
the same machinery with the sign flipped, and modelling it twice would have given
two settlements, two attributions and two places to reconcile the money:

  `outbound`  somebody brings us subscribers and **we pay them** a percentage of
              what that customer leaves us. Money going out.
  `inbound`   we show their offer —an A2 course, an STS, a conference— and **they
              pay us** for every attributed conversion. Money coming in.

The only thing that changes is the sign and where the base comes from. The
attribution, the accrual, the clawback and the settlement are the same.

## This moves money, and that is why it lives here

The rest of the product moves money coming in: an error too many is refunded. An
`outbound` commission is a transfer to a third party, and a transfer made in
excess does not come back on its own — it has to be asked for. And a badly
calculated `inbound` one is an invoice we send a partner, which is the fastest
way to lose them. So the rules that decide whether something accrues are written
in a pure module, with tests, where they can be read whole and argued about; not
scattered around a webhook handler.

## The three hard rules

1. **Only on money CHARGED.** Not on a signup, not on a trial, not on an issued
   invoice. On the amount Stripe confirms as charged. Paying for signups turns
   the programme into an account-creating machine.
2. **On the BASE, never on the total with VAT.** VAT is not ours: it is money
   collected for the tax authority and handed over whole. Sharing commission on
   it is paying a percentage of a tax out of our own pocket.
3. **What is refunded is clawed back.** A refund or a dispute undo the charge, so
   they undo the commission. Without this, the most profitable route for a
   dishonest affiliate is bringing in customers who pay and ask for a refund.

## What this module does NOT decide

Whether the affiliate is approved, whether the referral is theirs, or whether
they have already been paid. That is state and it lives in the database, which
also enforces it: the application role can neither write amounts nor mark
something as paid (migration 0045), just as it cannot write a plan.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from aerset_domain.errors import Coded

#: What the affiliate takes, on the taxable base of each charge.
#:
#: 20% is the high end of what is seen in SaaS of this size, and it is
#: deliberate: the programme is closed to people approved by hand —schools,
#: creators— and with few good affiliates a percentage that motivates is worth
#: more than one that has to be explained. Changing it here does NOT change what
#: has already accrued: every commission stores the percentage it was born with,
#: because lowering it cannot rewrite what somebody has already earned.
DEFAULT_RATE = Decimal("0.20")

#: For how many months of the same customer it is paid.
#:
#: Recurring and bounded. Paying only once makes bringing in a customer who lasts
#: two years worth the same as one who leaves within a month, and that rewards
#: volume over quality — exactly the opposite of what we want. Perpetual, on the
#: other hand, turns every signup into an indefinite rent against a margin that
#: does not grow.
COMMISSION_MONTHS = 12

#: Length of the code. 8 characters from an alphabet of 31 are ~10^12
#: combinations: it cannot be brute-forced, and it still fits in a link somebody
#: dictates over the phone.
CODE_LENGTH = 8

#: No vowels and no characters that get confused when read out loud or off a
#: sticker: 0/O, 1/I/L. The first also stops an offensive word coming out by
#: chance in a code that is going to carry somebody's name beside it.
CODE_ALPHABET = "23456789BCDFGHJKMNPQRSTVWXYZ"

_CODE_RE = re.compile(rf"^[{CODE_ALPHABET}]{{{CODE_LENGTH}}}$")


#: The possible directions of an agreement. See the header.
DIRECTIONS = ("inbound", "outbound")

#: Where a sponsored offer may appear. WHITE list, and short.
#:
#: This product tells people what paperwork they legally need in order to fly. A
#: paid course next to that verdict makes it impossible to tell the advice from
#: the advert, and that corrodes precisely what the subscription pays for. The
#: decision (2026-08-05) is that anything sponsored lives on NEUTRAL surfaces:
#: «ver formación A2» can be linked from a verdict, but as a separate, labelled
#: area, never mixed in with the result.
#:
#: A white list and not a black one on purpose: with a black one, every new
#: screen is born allowed and somebody has to remember to forbid it — and the day
#: somebody forgets, the advert appears exactly where it must not.
SPONSORED_SURFACES = (
    "formacion",  # the training section, which exists for this
    "comunidad",  # spots and public profiles
    "home",  # the front page
    "boletin",  # the emails
)

#: What NEVER carries sponsorship, written down so a test can check it. Leaving
#: it out of the white list is not enough: whoever adds a surface tomorrow has to
#: trip over this constant and over the test that uses it.
FORBIDDEN_SURFACES = (
    "permisos",  # the engine's verdict
    "checklist",  # what has to be taken to the shoot
    "rodaje",  # a flight's operational record
)


class InvalidAffiliate(Coded, ValueError):
    """What is shown to a person, in their language."""


def is_sponsorable(surface: str) -> bool:
    """Whether a surface admits sponsored content.

    It is asked ALWAYS before painting a placement. It returns `False` for an
    unknown surface: a screen nobody has classified yet cannot carry advertising
    by default.
    """
    return surface in SPONSORED_SURFACES


def new_code() -> str:
    """A new code, with cryptographic randomness.

    `secrets` and not `random`: a guessable code allows other people's signups to
    be attributed, and attribution is money. The caller has to check that it does
    not already exist — uniqueness is guaranteed by the database's index, not by
    this function.
    """
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def clean_code(raw: str | None) -> str | None:
    """Normalises a code arriving from a URL, or `None` if it is not valid.

    It returns `None` instead of blowing up: this is called with whatever comes
    in a `?ref=` from the internet, and a parameter full of rubbish has to let the
    person in all the same. Losing an attribution is bad; not letting somebody
    sign up because of a badly copied link is worse.
    """
    if not raw:
        return None
    value = unicodedata.normalize("NFKC", raw).strip().upper()
    # There is no confusion mapping, and that absence is the consequence of
    # having chosen the alphabet well: `0`, `O`, `1`, `I` and `L` are NONE of
    # them there, so the ambiguous pair that would have to be resolved does not
    # exist. An attempt to translate `O` into `0` would produce a character the
    # alphabet does not contain.
    return value if _CODE_RE.match(value) else None


@dataclass(frozen=True)
class Commission:
    """What accrues for one concrete charge."""

    #: Taxable base of the charge, in cents. Without VAT — see the header.
    base_cents: int
    #: The percentage this commission is BORN with, stored with it.
    rate: Decimal
    #: What is owed to the affiliate, in cents.
    amount_cents: int


def commission_for(
    *,
    base_cents: int,
    rate: Decimal = DEFAULT_RATE,
    months_already_paid: int = 0,
) -> Commission | None:
    """What accrues for a charge, or `None` if nothing accrues.

    `base_cents` is the charge's BASE, not the total. The caller gets it from
    `invoice.total_excluding_tax`, never from `amount_paid` — see the header.

    `months_already_paid` is how many charges of THAT customer already generated
    a commission. Past the limit it stops accruing and this function returns
    `None`.
    """
    if base_cents <= 0:
        # An invoice at zero —a 100% coupon, an adjustment— generates no
        # commission. It is not an error: there is simply nothing to share.
        return None
    if months_already_paid >= COMMISSION_MONTHS:
        return None
    if not (Decimal("0") < rate <= Decimal("1")):
        raise InvalidAffiliate(
            "El porcentaje de comisión tiene que estar entre 0 y 1",
            code="affiliate.rate_out_of_range",
        )

    # ROUND_HALF_UP and not Python's banker's rounding: the extra cent goes to
    # whoever is paid, who is the one who cannot argue it with us. It is a cent.
    amount = (Decimal(base_cents) * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return Commission(base_cents=base_cents, rate=rate, amount_cents=int(amount))


def can_be_affiliate(*, plan: str, subscription_status: str) -> bool:
    """Whether this account can enter the programme.

    **Only whoever pays**, and really paying: a trial is not paying. It is the
    product decision (2026-08-05) and it has a practical reason as well as a
    commercial one — the cheapest abuse of a referral programme is creating free
    accounts that refer each other, and requiring a charged subscription puts a
    price on every attempt.
    """
    return plan != "FREE" and subscription_status in {"ACTIVE", "PAST_DUE"}


def is_self_referral(*, affiliate_user_id: str | None, new_user_id: str) -> bool:
    """Referring oneself. It is checked explicitly and not assumed.

    It looks impossible —you have to sign up with another account— and it is not:
    a second email address is enough. What this check catches is the trivial case;
    the rest is caught by the human review of the payments queue, which exists for
    exactly that.
    """
    return affiliate_user_id is not None and affiliate_user_id == new_user_id
