# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two one-click questions (issue #177): who gets them, and what they answered.

The whole policy lives in `aerset_domain/preguntas.py` and the frontier in
migration 0084. Here are the two routes and the one thing that fits in neither:
**when the Sean Ellis one is due**, which is a measurement over the database.

REST OF #222, with its reason: the MODULE NAME stays, for the same reason as
`contacto.py` — its twin `aerset_domain/preguntas.py` lives in a tree this
pass does not touch, and half a renamed pair is worse than none. The `/preguntas`
prefix is a public address and does not move either.

## A THIRD-class datum, hence the `set_user_context`

`user_survey` carries no `tenant_id`: its RLS keys off `app.user_id`, which is
the one thing the tenancy middleware does NOT set. Without that call the INSERT
is refused by the policy —not by a privilege— with a message that looks nothing
like the cause, and the read does not fail: it returns zero rows, which is worse,
because a question already answered would come round again.

## Who can (issue #186 audit)

**Any member, and only their own.** It is a PERSON's opinion about the price and
about the product, so not even an administrator reads their team's: the `SELECT`
policy is `user_id = app_current_user()` and these routes have no way of naming
anybody else — the user travels in no parameter, it comes from the principal.
None of this touches money or identity: answering does not change a plan, creates
nothing in the studio and opens no door, so `RequireAdmin` here would protect
nothing and would silence exactly the member who does not decide the purchase,
which is the one it matters most to hear what held them back.

**`GET /preguntas` is what decides whether anything is painted**, which is why it
answers with two booleans and nothing else: who answered what does not leave this
API, not even for oneself. The counts are read in the panel, as the owner role.

## Failing towards NOT asking

Both routes sit in the path of screens that exist for something else —the
studio's settings and the home panel— so a failure here must not take them down:
the web calls the `GET` with `.catch()` and paints nothing when nothing is due.
The direction of the failure is the right one: not asking costs one datum;
breaking the settings screen over a survey costs the product.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api.auth import CurrentPrincipal
from aerset_api.community.context import set_user_context
from aerset_api.deps import DbSession
from aerset_domain.errors import ValidationFailed
from aerset_domain.preguntas import (
    ACTIVIDAD_ASISTENTE,
    DIAS_DE_USO_REAL,
    FUNDADORES,
    SEAN_ELLIS,
    RespuestaInvalida,
    revisar,
)

router = APIRouter(prefix="/preguntas", tags=["preguntas"])
log = structlog.get_logger()


class Pending(BaseModel):
    """What to ask today. `false` means «not today», never «what they answered»."""

    fundadores: bool
    sean_ellis: bool


class AnswerIn(BaseModel):
    #: `None` = they closed it without answering. It is an answer, stored as such.
    answer: str | None = None
    comment: str | None = None


class Registrada(BaseModel):
    #: `false` when there already was an answer: the first one stands, unrewritten.
    registrada: bool


#: Both halves of «is one due for me», in a single pass.
#:
#: **Activity is measured with `created_at` and NEVER with `flown_on`**: an
#: imported flight log (#133) brings flights from months ago, so the flight date
#: would say that an account opened yesterday has been using this for a year.
#: What is being looked for is when the product started being used, and that is
#: what the moment the row was written says.
#:
#: The `WHERE tenant_id` is written out even though RLS already adds it: the
#: repository's rule is that the policy is the backstop, not the excuse.
#:
#: `make_interval(days => …)` and not `:dias * interval '1 day'`: asyncpg cannot
#: infer the type of a parameter that only ever appears multiplying a literal.
_DUE = """
WITH contestadas AS (
    SELECT question FROM user_survey WHERE user_id = :u
),
actividad AS (
    SELECT min(t) AS desde FROM (
        SELECT min(created_at) AS t FROM flights WHERE tenant_id = :t
        UNION ALL
        SELECT min(created_at) FROM usage_events WHERE tenant_id = :t AND kind = :kind
    ) s
),
pertenencia AS (
    SELECT min("createdAt") AS desde
      FROM "member" WHERE "userId" = :u AND "organizationId" = :t
)
SELECT
    NOT EXISTS (SELECT 1 FROM contestadas WHERE question = :fundadores) AS fundadores,
    (
        NOT EXISTS (SELECT 1 FROM contestadas WHERE question = :sean)
        AND (SELECT desde FROM actividad) <= now() - make_interval(days => :dias)
        AND coalesce((SELECT desde FROM pertenencia), now())
            <= now() - make_interval(days => :dias)
    ) AS sean_ellis
"""


@router.get("", response_model=Pending)
async def pending(session: DbSession, principal: CurrentPrincipal) -> Pending:
    """Is either of them due for whoever is looking?

    `fundadores` says only that this person has not answered it yet: whether the
    offer is still alive is Stripe's to say (`GET /v1/billing/founders`) and not
    this table's — a second truth about an offer of money is exactly what
    `test_money_authority.py` hunts for.

    `sean_ellis` does carry the whole criterion, because it is a measurement over
    the database and not over a third party: fourteen days since the studio's
    first REAL use and fourteen inside it. With `NULL` for the activity —a studio
    that has neither flown nor asked anything yet— the comparison is `NULL`, i.e.
    false: not due. Failing towards not asking is the only acceptable direction.
    """
    await set_user_context(session, principal.user_id)
    row = (
        (
            await session.execute(
                text(_DUE),
                {
                    "u": principal.user_id,
                    "t": principal.tenant_id,
                    "kind": ACTIVIDAD_ASISTENTE,
                    "fundadores": FUNDADORES,
                    "sean": SEAN_ELLIS,
                    "dias": DIAS_DE_USO_REAL,
                },
            )
        )
        .mappings()
        .one()
    )
    return Pending(fundadores=row["fundadores"], sean_ellis=bool(row["sean_ellis"]))


# The path parameter's name and the handler argument's name are THE SAME name
# and FastAPI matches them by it: renaming one without the other raises no
# startup error — the argument starts being read as a QUERY parameter, the
# route answers 500 and the template is left unbound. They move together.
@router.post("/{question}", response_model=Registrada)
async def answer_question(
    session: DbSession, principal: CurrentPrincipal, question: str, body: AnswerIn
) -> Registrada:
    """Answer, or close without answering — which is recorded too.

    `ON CONFLICT DO NOTHING` on the unique index: resending neither duplicates
    nor rewrites. The first answer is the spontaneous one; letting the second
    overwrite it would swap the measurement for the repetition, which is the rule
    the waitlist survey already wrote down (0073).

    It answers 200 with `registrada: false` instead of a 409: whoever resends has
    done nothing wrong, and the only thing the screen needs to know is that there
    is no need to ask again.
    """
    try:
        answer, comment = revisar(question, body.answer, body.comment, locale=principal.locale)
    except RespuestaInvalida as e:
        raise ValidationFailed(str(e)) from None

    await set_user_context(session, principal.user_id)
    escrita = (
        await session.execute(
            text("""
            INSERT INTO user_survey (user_id, question, answer, comment)
            VALUES (:u, :q, :a, :c)
            ON CONFLICT (user_id, question) DO NOTHING
            """),
            {"u": principal.user_id, "q": question, "a": answer, "c": comment},
        )
    ).rowcount == 1
    await session.commit()

    # The COMMENT is not logged, only whether there was one: it is a request body
    # and CLAUDE.md's Logs section leaves bodies out. Being short does not make
    # it an exception. The tenant and the user are already bound by
    # `bind_principal`.
    log.info(
        "pregunta_contestada",
        question=question,
        answer=answer or "cerrada",
        with_comment=comment is not None,
        registrada=escrita,
    )
    return Registrada(registrada=escrita)
