# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the policies on file say about ONE piece of kit (issue #281).

Pure and with no clock, like the permit engine and `dossier.py`: in come the
expiries of the `INSURANCE` papers that NAME a unit (migration 0142) and the
reference day; out comes a state. No I/O, so the four answers can be pinned with
a `date` and a list.

## What this says, and what it must never say (#223)

It states what is ON RECORD: which policies the owner said name this unit and
what their recorded expiry is against today. It does not say the unit «is
insured», «is covered» or «may fly»: the wording that reaches a screen is
«ninguna póliza registrada nombra esta aeronave», never «no está asegurada»,
because the only thing this product knows is what somebody filed, and a policy
can exist in a drawer and not in the studio.

## The rule is `dossier.state_of`'s, with ONE step added

The comparison of an expiry against a day lives in `dossier.state_of` and in no
other place (wave 70), so this calls it. What is added is the step between
«valid» and «expired» that an inventory needs and a flight manual does not:
**expiring soon**, i.e. still in force today and ending inside the same 30 days
the `document_expiry` worker starts warning at (`HORIZON_DAYS`, crossed by
`test_insurance_coverage.py` so the chip and the notice cannot disagree about
when «soon» begins).

A policy with no expiry on record is `UNDATED` and never `VALID` — the
dossier's rule: a paper nobody dated is not a paper that lasts for ever.

## Several policies: the BEST evidence on record wins, and every one is listed

A drone named by a valid RC policy and by an expired hull policy is still named
by a policy in force, so the unit's state is `VALID`; the expired one is not
hidden — it travels in the list with its own state. The order is written once
(`BEST_FIRST`) because «which one wins» is exactly the kind of rule two screens would
otherwise decide twice.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from aerset_domain.dossier import DocumentState, state_of

#: From how many days before its expiry a policy reads as «caduca pronto». The
#: SAME horizon the daily expiry notice uses (`jobs/document_expiry.py`,
#: `HORIZON_DAYS`); a test crosses the two.
EXPIRING_SOON_DAYS = 30


class CoverageState(StrEnum):
    """What the policies on file say about a unit, best evidence first."""

    #: At least one policy that names it is in force by its recorded date and
    #: does not end within `EXPIRING_SOON_DAYS`.
    VALID = "VALID"
    #: The best policy that names it is in force today and ends soon.
    EXPIRING_SOON = "EXPIRING_SOON"
    #: A policy names it and nobody recorded its expiry.
    UNDATED = "UNDATED"
    #: Every policy that names it has expired by its recorded date.
    EXPIRED = "EXPIRED"
    #: No policy on file names it. NOT «it is not insured».
    NONE = "NONE"


#: Best first. The unit takes the state of its best policy, and a screen that
#: lists the policies orders them by this same tuple — one order, not two.
BEST_FIRST: tuple[CoverageState, ...] = (
    CoverageState.VALID,
    CoverageState.EXPIRING_SOON,
    CoverageState.UNDATED,
    CoverageState.EXPIRED,
)


def policy_state(expires_on: date | None, today: date) -> CoverageState:
    """One policy against today. Never returns `NONE`: a policy exists here."""
    state = state_of(expires_on, today)
    if state is DocumentState.UNVERIFIED:
        return CoverageState.UNDATED
    if state is DocumentState.EXPIRED:
        return CoverageState.EXPIRED
    # `state_of` answered VALID, so there is a date and it is today or later.
    assert expires_on is not None
    if (expires_on - today).days <= EXPIRING_SOON_DAYS:
        return CoverageState.EXPIRING_SOON
    return CoverageState.VALID


@dataclass(frozen=True)
class NamedPolicy:
    """A policy that names the unit, flattened so this module stays pure."""

    document_id: str
    expires_on: date | None


def coverage_state(policies: Iterable[NamedPolicy], today: date) -> CoverageState:
    """The unit's state: its best policy's, or `NONE` when nothing names it."""
    states = {policy_state(p.expires_on, today) for p in policies}
    for state in BEST_FIRST:
        if state in states:
            return state
    return CoverageState.NONE
