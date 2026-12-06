# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two one-click questions: the vocabulary and the policy (issue #177).

From the decision written down in #63. They are the signal surveys do not give,
because they are asked INSIDE the product and at the moment the thing to be
measured happens:

1. **«¿Qué te frenó?»**, on closing the founders' offer inside the studio.
2. **Sean Ellis**, at 14 days of REAL USE — «¿cómo te sentirías si no pudieras
   seguir usando Aerset?».

## The frontier is the AUTHOR, and it carries NO `tenant_id`

The issue asked for them as TENANT data (`tenant_id` + RLS + FORCE + composite
FK). That is what has to be answered by looking at the datum, and the datum says
no: what is stored here is **one person's opinion**, and `CLAUDE.md`'s third
class —the one of `spots`, `community_profile`, `catalog_proposals` and
`support_tickets`— exists for exactly that.

Three consequences that show up when choosing wrong:

- **A colleague would read what another answered.** «Es caro para lo que lo
  usaría» and «no me fío todavía» are precisely what somebody does not tell their
  boss. It is the same argument by which a support ticket does not belong to the
  studio (0054) and by which an assistant conversation stopped belonging to it
  (0076).
- **«Once per user» would stop being writable.** With the key on the tenant, the
  second person of a studio would never see the question — and the issue asks for
  once per PERSON, not per organisation.
- **And whoever belongs to two studios (#185) would answer or not depending on
  which one they had active when they looked.** The question is about the
  product, not about the studio.

**That is why this schema has no `tenant_id` column.** In this repository that
word means «RLS frontier», and a column with that name with no policy behind it
is the exact shape of the trap that has already bitten eight times. The
`agent_sessions` variant —BOTH frontiers at once— does not apply either: there
the tenant is present because the studio pays the QUOTA, and here nothing of
theirs is consumed.

## Closing without answering IS an answer, and that is why it is stored

`answer IS NULL` means «they closed it without answering». It is the half that
decides the whole shape of the table: with no row, the question would come back
tomorrow, and the issue's rule is that each one appears ONCE in the user's life.
Storing the close is the only thing that makes that sentence true, and it is also
a datum — how many people prefer not to say is read in the panel next to those
who do.

## The first answer is the one that counts, and there is no way to change it

`UNIQUE (user_id, question)` with `ON CONFLICT DO NOTHING`, like the Van
Westendorp survey (0073). The application role has neither `UPDATE` nor `DELETE`
on the table: resubmitting the form rewrites nothing and answers that it was
already there. An opinion that can be edited afterwards is not a measurement, it
is the latest version.

## Nothing blocks, nothing is validated against whoever answers

The comment is optional and free; the only thing checked is that it fits. The
rule of `identity.py` taken to an opinion: whoever answers knows better than we
do what they meant, and a survey that argues with whoever answers it collects
nothing. What IS closed is the VOCABULARY of the options, because it has to match
the `CHECK`s of migration 0084 — a dropdown that offers an option the database
rejects is a 422 for having pressed what we painted.

## The comment is not written to the log

It is a request body, and `CLAUDE.md`'s Logs section leaves bodies out. Being
short does not make it an exception: the line says which question, which option
and **whether** there was a comment, never the comment.
"""

from __future__ import annotations

from aerset_domain.errors import Coded
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import refusal

# --- The two questions --------------------------------------------------------
#
# The keys are what travels through the API, what is stored in the `question`
# column and what the `CHECK`s of 0084 accept. The texts are issue #177's copy,
# word by word: what somebody answered is defined by the question they read, so
# the screen cannot paraphrase it.
# `packages/shared-domain/tests/test_one_click_questions.py` crosses the three
# places (this module, `apps/web/src/lib/preguntas.ts` and the migration).

#: On closing the founders' offer inside the studio.
FUNDADORES = "founders_declined"
#: At 14 days of real use.
SEAN_ELLIS = "sean_ellis"

#: The wording of each one, exactly as the issue writes it.
ENUNCIADOS: dict[str, str] = {
    FUNDADORES: "¿Qué te frenó?",
    SEAN_ELLIS: "¿Cómo te sentirías si no pudieras seguir usando Aerset?",
}

#: The options of each question: stored value → text that gets read.
#:
#: The values are those of 0084's `CHECK` and they never change — changing them
#: would split the history into two vocabularies without anything failing. The
#: texts can be nuanced, and then it has to be decided whether what was answered
#: before is still comparable; that is why they are here and not scattered around
#: the templates.
OPCIONES: dict[str, dict[str, str]] = {
    FUNDADORES: {
        "caro": "Es caro para lo que lo usaría",
        "desconfianza": "No me fío todavía / muy nuevo",
        "falta_funcion": "Me falta una función que necesito",
        "pensandolo": "Lo estoy pensando",
    },
    SEAN_ELLIS: {
        "muy": "Muy decepcionado",
        "algo": "Algo decepcionado",
        "no_mucho": "No mucho",
    },
}

#: What the free field asks for in each one. Different on purpose: in the first
#: the issue hangs it off «me falta una función → ¿cuál?», so the label asks that
#: same thing even though the field is always available —hiding it until that
#: option is ticked would require JavaScript for something that is solved by
#: asking properly.
COMENTARIOS: dict[str, str] = {
    FUNDADORES: "Si te falta una función, ¿cuál? (opcional)",
    SEAN_ELLIS: "¿Por qué? (opcional)",
}

#: What fits in the free field. It is checked on the SERVER and rejected out
#: loud: the column is `text` with its `CHECK`, so a longer string would travel
#: all the way to PostgreSQL and come back as a constraint error, that is, a 500
#: on an optional form (`test_portfolio_limits.py`'s hole).
LARGO_MAXIMO_COMENTARIO = 1000


# --- When the Sean Ellis one is due -------------------------------------------

#: Days of REAL use, not since signup. The issue says so and the difference is
#: the whole point of the question: fourteen days after creating an account
#: nobody has logged into, «¿cómo te sentirías si no pudieras seguir usándolo?»
#: is answered «no mucho» without that meaning anything.
DIAS_DE_USO_REAL = 14

#: What counts as real use, and which table says it cheaply.
#:
#: **It was measured before being chosen**: the two activities the issue names
#: are flights and assistant queries, and both live in tables indexed by
#: `tenant_id` with their `created_at` —`flights` (0001) and `usage_events`,
#: which already carries `idx_usage_events_tenant_month`—, so the question «since
#: when is this really being used?» is two `min()`s over an index and no new
#: table.
#:
#: **And `created_at` is read from `flights`, NEVER `flown_on`.** An imported
#: flight log brings flights from months back (#133): the flight's date measures
#: when it was flown, and what is being looked for is when THIS started being
#: used. With `flown_on`, a signup from yesterday that imports its history would
#: meet the criterion on the first day.
#:
#: **The activity is measured in the STUDIO and the answer is the PERSON's**, and
#: that asymmetry is a decision, not an oversight: no table says which account
#: recorded a flight —the pilot is a `crew_members` record, not a user— so real
#: use can only be measured per studio. What stops the question landing on
#: somebody invited yesterday to a veteran studio is the criterion's second
#: floor, `member."createdAt"`: the same fourteen days have to have been spent
#: inside. It is not «since signup» —an account can be a year old and have joined
#: this studio the day before yesterday—, it is since when this person is part of
#: what is being measured.
ACTIVIDAD_ASISTENTE = "agent_query"


# --- The front door -----------------------------------------------------------


class RespuestaInvalida(Coded, ValueError):
    """What is shown to whoever has just pressed, in their language."""


def revisar(
    pregunta: str,
    respuesta: str | None,
    comentario: str | None,
    *,
    locale: Locale = DEFAULT_LOCALE,
) -> tuple[str | None, str | None]:
    """Checks question and option, and returns the comment already cleaned up.

    The only thing rejected is what the database could not store: a question that
    does not exist, an option that is not THAT question's —`muy` means nothing
    hanging off «¿qué te frenó?»— and a comment that does not fit. A blank comment
    is `None` and not an empty string: «said nothing» and «said an empty thing»
    are not the same, and only one of the two can be counted.

    `respuesta = None` is legitimate and is the important half: it means they
    closed without answering, which is an answer and is stored as such.
    """
    if pregunta not in ENUNCIADOS:
        raise RespuestaInvalida(
            refusal("answer.unknown_question", locale), code="answer.unknown_question"
        )
    if respuesta is not None and respuesta not in OPCIONES[pregunta]:
        raise RespuestaInvalida(
            refusal("answer.option_not_of_this_question", locale),
            code="answer.option_not_of_this_question",
        )

    limpio = (comentario or "").strip()
    if len(limpio) > LARGO_MAXIMO_COMENTARIO:
        raise RespuestaInvalida(
            refusal("answer.comment_too_long", locale, limit=LARGO_MAXIMO_COMENTARIO),
            code="answer.comment_too_long",
        )
    return respuesta, limpio or None
