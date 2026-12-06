# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Van Westendorp survey on the waitlist confirmation page: the policy.

Issue #176, an instrument of the pricing study decided in #63: the waitlist is
the only channel with people who already raised their hand, and the moment of
highest intent is right after confirming the email. Four price questions plus
three segment questions, **optional, once per signup**, and the "you are in"
never depends on answering.

## Same data class as the waitlist, and the same boundary

An answer belongs to a person who is not a client yet (the fourth data class,
migration 0067), so the boundary is the same one: **whoever holds the
confirmation token**. Only someone who confirmed can answer — that is also the
anti-abuse — and the application role has not a single privilege on the table.
The one write path is `app_waitlist_survey_submit()` (migration 0073), which
receives the token hash and returns a verdict string, never rows.

## Validation marks, it never blocks

Incoherent numbers (a bargain dearer than the "too expensive") are stored
anyway with a flag. It is the repo's written rule for identity/opinion data:
the person answering knows what they meant better than the check does, and a
survey that argues with its respondents collects nothing. The flag exists for
the READER: the crossing excludes flagged answers because an inverted curve is
noise, and the panel says how many were excluded instead of hiding them.

## What the crossing refuses to do with a small N

`cross()` returns no point below `MIN_ANSWERS_TO_CROSS` responses. With three
answers a "percentile" is one person's number wearing a statistic's name, and
this repo's rule is that a number that cannot be sustained is worse than a gap
(the worker's revenue report, issue #143). The panel shows the N and says the
crossing needs more answers — the N is real from the first response, the
points are not.
"""

from __future__ import annotations

from dataclasses import dataclass

# --- The copy, exactly as written in issue #176 -------------------------------
#
# The question texts are what the person answered, so the page must show these
# strings and no paraphrase. `packages/shared-domain/tests/test_waitlist_survey.py`
# reads the confirmation page and fails if the two drift — same discipline as
# `test_plan_limits_web.py`.

#: One short sentence describing the product, printed above the price questions
#: so everyone prices the same thing. €/month is the unit the plans sell.
DESCRIPCION_PRODUCTO = (
    "Aerset organiza los rodajes con dron de tu estudio: permisos y plazos, "
    "equipo, libro de vuelo y los papeles listos para AESA."
)

#: The four price questions, in the order they are asked. Keys are the table's
#: column names; values are the exact copy from the issue.
PREGUNTAS_PRECIO: dict[str, str] = {
    "price_too_expensive": "¿A qué precio te parecería tan caro que ni lo considerarías?",
    "price_expensive": "¿A qué precio te parecería caro, pero lo pagarías si cumple?",
    "price_bargain": "¿A qué precio te parecería una ganga?",
    "price_too_cheap": "¿A qué precio sería tan barato que dudarías de que sea serio?",
}

#: The three segment questions with their closed vocabularies (value → label).
#: The values are what the CHECK constraints in migration 0073 accept; the
#: labels are what the screen shows. One source for both, so the form cannot
#: offer a value the base refuses.
PREGUNTAS_SEGMENTO: dict[str, tuple[str, dict[str, str]]] = {
    "bills_with_drone": (
        "¿Facturas con el dron?",
        {"habitual": "Sí, habitualmente", "a_veces": "A veces", "no": "No"},
    ),
    "crew_mode": (
        "¿Vuelas solo o en equipo?",
        {"solo": "Solo", "equipo": "En equipo"},
    ),
    "jobs_per_month": (
        "¿Cuántos trabajos al mes?",
        # The en dash in the labels is the issue's own copy, not a typo.
        {"0": "0", "1_2": "1–2", "3_8": "3–8", "mas": "Más de 8"},  # noqa: RUF001
    ),
}

#: The split the panel reads, because it is the one that decides the plan
#: table: does this person invoice with the drone or not. "A veces" counts as
#: invoicing — someone who bills at all prices like a professional, and the
#: question the study asks is what professionals would pay.
SEGMENTO_FACTURA: frozenset[str] = frozenset({"habitual", "a_veces"})


def es_incoherente(
    too_cheap: float, bargain: float, expensive: float, too_expensive: float
) -> bool:
    """True when the four prices do not line up from cheap to expensive.

    The full monotonic order, not only the issue's example (bargain above the
    "too expensive"): a "too cheap" above the bargain or an "expensive" above
    the "too expensive" inverts the same curves. Ties are coherent — "at 15 it
    is a bargain and at 15 it is expensive" is a narrow answer, not a broken
    one.
    """
    return not (too_cheap <= bargain <= expensive <= too_expensive)


# --- The Van Westendorp crossing ----------------------------------------------

#: Below this many coherent answers no point is computed. Five: with fewer,
#: every "curve" is a staircase of one-person steps and the intersection moves
#: wholesale when any single respondent changes — a percentile with three
#: answers is one person's number wearing a statistic's name.
MIN_ANSWERS_TO_CROSS = 5


@dataclass(frozen=True)
class Respuesta:
    """One coherent answer, prices in €/month."""

    too_cheap: float
    bargain: float
    expensive: float
    too_expensive: float


@dataclass(frozen=True)
class Cruce:
    """The four Van Westendorp points, or None where they cannot be stated.

    `pmc`/`pme` bound the acceptable range; `idp` is the indifference point and
    `opp` the optimal price point. A None is either "not enough answers" or
    "these curves do not cross in the answered range" — both are honest gaps,
    and the panel writes which one it is from `n`.
    """

    n: int
    pmc: float | None  # marginal cheapness: "too cheap" meets "expensive"
    opp: float | None  # optimal price: "too cheap" meets "too expensive"
    idp: float | None  # indifference: "bargain" meets "expensive"
    pme: float | None  # marginal expensiveness: "bargain" meets "too expensive"


def _interseccion(caida, subida, grid: list[float]) -> float | None:
    """Price where a falling cumulative curve meets a rising one.

    Both curves are step functions over the answered prices, so the crossing is
    bracketed between two consecutive grid prices and interpolated linearly —
    plain arithmetic, no library. None when the curves never meet inside the
    answered range, which with few or clustered answers is a real outcome and
    must be shown as a gap, not as a zero.
    """
    prev_p: float | None = None
    prev_diff: float | None = None
    for p in grid:
        diff = caida(p) - subida(p)
        if diff <= 0:
            if prev_p is None or prev_diff is None:
                return p
            # prev_diff > 0 >= diff, so the denominator cannot be zero.
            frac = prev_diff / (prev_diff - diff)
            return prev_p + (p - prev_p) * frac
        prev_p, prev_diff = p, diff
    return None


def cruce(respuestas: list[Respuesta]) -> Cruce:
    """The crossing over COHERENT answers only. Caller filters the flagged ones.

    Returns all four points as None below `MIN_ANSWERS_TO_CROSS` — the N is
    real from the first answer, the points are not.

    The four points follow van Westendorp's own definitions: PMC and PME cross
    against the COMPLEMENT curves ("not a bargain", "not expensive"), not
    against the raw ones — the simplified variant that crosses "too cheap" with
    "expensive" gives a different, narrower range and is not what the name
    promises.
    """
    n = len(respuestas)
    if n < MIN_ANSWERS_TO_CROSS:
        return Cruce(n=n, pmc=None, opp=None, idp=None, pme=None)

    too_cheap = [r.too_cheap for r in respuestas]
    bargain = [r.bargain for r in respuestas]
    expensive = [r.expensive for r in respuestas]
    too_expensive = [r.too_expensive for r in respuestas]
    grid = sorted(set(too_cheap) | set(bargain) | set(expensive) | set(too_expensive))

    # At price p: share who still call p too cheap / a bargain (falling), share
    # who already call it expensive / too expensive (rising), and the two
    # complements the marginal points need.
    def ge(vals: list[float]):
        return lambda p: sum(1 for v in vals if v >= p) / n  # falling

    def le(vals: list[float]):
        return lambda p: sum(1 for v in vals if v <= p) / n  # rising

    def lt(vals: list[float]):
        return lambda p: sum(1 for v in vals if v < p) / n  # rising complement

    def gt(vals: list[float]):
        return lambda p: sum(1 for v in vals if v > p) / n  # falling complement

    return Cruce(
        n=n,
        # "too cheap" meets "not a bargain"
        pmc=_interseccion(ge(too_cheap), lt(bargain), grid),
        # "too cheap" meets "too expensive"
        opp=_interseccion(ge(too_cheap), le(too_expensive), grid),
        # "a bargain" meets "expensive"
        idp=_interseccion(ge(bargain), le(expensive), grid),
        # "not expensive" meets "too expensive"
        pme=_interseccion(gt(expensive), le(too_expensive), grid),
    )
