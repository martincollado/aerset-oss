# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio assistant's language: what it is told to write in, and the sentences
the server itself writes around it. Issue **#522**, owner decision 5 of the i18n
work (2026-10-31): *the assistant answers in the account's language; its
citations stay in the language their source published them in* (#226).

## Two halves, one frontier

**The instruction.** The system prompt of the assistant is Spanish and stays
Spanish: its rules about grounding, about naming who decides, about never
granting permission (#223) are the legal half of the product, were measured by the
evaluation bench in that wording, and a second translated copy of 300 lines would
drift from the first without any test noticing. What varies is ONE line, the one
that used to say «Respondes en español», and it is a *hole* in the template
(`{language_rule}`), not a second template.

* For `es` the line is the original sentence, byte for byte. A test pins the
  rendered Spanish prompt against hashes taken from the commit before this one,
  so «Spanish accounts are unchanged» is a measurement and not a promise.
* For `en` it is a short block: answer in English, say the fixed sentences the
  rules quote in Spanish by their English equivalent, and **leave every quotation
  of regulation in the language its authority published it in**. That last clause
  is the frontier of `test_i18n_frontier.py` applied to a model: the ANSWER may be
  translated; the CITATION may not.

**The sentences.** What this process writes WITHOUT the model — «the assistant
could not finish», the notice of an empty turn, the refusal to ask in somebody
else's conversation — reaches the reader through the same panel and has to be in
the same language as the answer next to it.

## Why this is a module and not the message catalogue

`aerset_domain.messages` is where the server's reader-facing copy lives, and these
sentences belong there. They are here, with an `es`/`en` map like
`briefing.py::LANGUAGE_RULE`, for one reason: the lane that owns the catalogue
was editing it while this one was written. The keys they would take are
`assistant.unreachable`, `assistant.turn_failed`, `assistant.empty_turn`,
`assistant.empty_turn_reference`, `assistant.conversation_of_another_ask` and
`assistant.conversation_of_another_read`; moving them is a mechanical change that
`test_assistant_sentences.py` makes safe (it pins the Spanish text).

## What is deliberately NOT here

* The briefing. It is written in Spanish for an account that chose English
  (`briefing.py::GUARDED_LOCALES`) because its guard cannot read English yet, so
  its notices (`EMPTY_BRIEFING_NOTICE`, `NO_CORPUS_BRIEFING`) and
  `DEFAULT_QUESTION` stay Spanish with it. Measured: nothing calls the agent's
  `POST /internal/briefing` (the API's briefing route runs `generation.py`
  in-process), so those notices are on a path no product request reaches today.
* `WITHDRAWN_NOTICE` (`model_eligibility.py`, «the provider retired the model»).
  It is raised inside `call_or_fall_back` for EVERY surface (OCR, storyboard,
  briefing, chat), so it should be localised where it is raised and not by this
  module; until then it reaches an English panel in Spanish
  (`routes/agent.py` and `engine._withdrawn` serve `str(exc)`).
  It was not on the audit's list.
* The `NotFoundError` nouns («Conversación»): the catalogue lane's family
  (`NotFoundMessages`).
* The platform assistant of the back office (`apps/agent-admin`): it speaks to the
  people who run Aerset, in Spanish.
"""

from __future__ import annotations

from aerset_domain.language import DEFAULT_LOCALE, Locale

# ---------------------------------------------------------------------------
# The instruction
# ---------------------------------------------------------------------------

#: The sentence the prompt always carried. Kept as a constant of its own so the
#: test can say that the Spanish rendering contains it verbatim.
SPANISH_LANGUAGE_RULE = "Respondes en español, con frases cortas y sin adornos."

_ENGLISH_LANGUAGE_RULE = """\
You answer in ENGLISH, in short sentences and without ornament. The person you
are talking to reads English, so whatever you write in your own voice is in
English.
- Everything below is written in Spanish because the rules are. The fixed
  sentences they quote (the refusal «No tengo información para responder a
  eso.», «por precaución, porque no consta el peso ni la clase de tu
  aeronave», and the like) are said by their English equivalent, with the same
  meaning and still naming who to go to. For that refusal:
  "I don't have information to answer that."
- Quotations stay in the language their authority published them in. Articles
  and passages of regulation, corpus text, NOTAM text, the names of authorities
  and of documents, and the texts the permit engine returns are quoted EXACTLY
  as returned (Spanish, for Spanish regulation): never translate a quotation and
  never put your own translation inside quotation marks as if it were the
  original. If the reader needs it, say in English what it means AFTER the
  quotation.
- Tool arguments follow each tool's own description (the regulation search is
  written in Spanish), and the values the tools define (`URBAN`, `RURAL`, dates
  as YYYY-MM-DD) do not change."""

_ENGLISH_BUTTONS = """
- The labels of the options you offer with `ask_user` are English too («Urban
  environment», «Open country», «Coast»…): the reader taps what they read."""

#: Where the English rule ends, so the buttons clause lands inside its list.
_ENGLISH_LANGUAGE_RULE_WITH_BUTTONS = _ENGLISH_LANGUAGE_RULE + _ENGLISH_BUTTONS


def language_rule(locale: Locale = DEFAULT_LOCALE, *, buttons: bool = False) -> str:
    """The line (or block) that tells the model what language to write in.

    `buttons` is whether the prompt it goes into knows `ask_user`: the in-process
    engine's prompt does not, and a rule about a tool the model was never given
    is noise it may try to obey.

    An unknown locale gets the Spanish rule, the same fall-back as everywhere
    else in the product: `language.resolve` has already logged it.
    """
    if locale == "en":
        return _ENGLISH_LANGUAGE_RULE_WITH_BUTTONS if buttons else _ENGLISH_LANGUAGE_RULE
    return SPANISH_LANGUAGE_RULE


def rejection_suffix(locale: Locale = DEFAULT_LOCALE) -> str:
    """What follows the Spanish text of a refused-answer retry.

    The retry message is written in Spanish like the prompt. Without this the
    model, asked again in Spanish, may answer in Spanish to an English reader.
    Empty for `es`, so the Spanish message is unchanged.
    """
    return " Write the new answer in English." if locale == "en" else ""


# ---------------------------------------------------------------------------
# The sentences the server writes
# ---------------------------------------------------------------------------

#: The assistant did not answer (the cable to the agent is down, or the stream
#: broke). «Try again» because for this failure that is true.
UNREACHABLE: dict[Locale, str] = {
    "es": "El asistente no pudo terminar la respuesta. Vuelve a intentarlo.",
    "en": "The assistant could not finish the answer. Please try again.",
}

#: The agent itself failed mid-turn (`engine.py`). It adds the way out.
TURN_FAILED: dict[Locale, str] = {
    "es": (
        "El asistente no ha podido terminar la respuesta. Vuelve a intentarlo "
        "y, si se repite, escríbenos a soporte."
    ),
    "en": (
        "The assistant could not finish the answer. Please try again and, if it "
        "keeps happening, write to support."
    ),
}

#: The model produced no text. It says what happened, that the question was not
#: lost and what to do; it is NOT a refusal («our sources say nothing»), because
#: nobody looked (see `EMPTY_TURN_NOTICE` in `engine.py` for the whole argument).
EMPTY_TURN: dict[Locale, str] = {
    "es": (
        "No hemos podido componer una respuesta esta vez. La consulta no se ha "
        "perdido: vuelve a enviarla y, si se repite, escríbenos a soporte."
    ),
    "en": (
        "We could not put together an answer this time. Your question was not "
        "lost: send it again and, if it keeps happening, write to support."
    ),
}

#: Appended when there IS a request id to quote.
EMPTY_TURN_REFERENCE: dict[Locale, str] = {
    "es": " Referencia para soporte: `{request_id}`.",
    "en": " Reference for support: `{request_id}`.",
}


def sentence(table: dict[Locale, str], locale: Locale = DEFAULT_LOCALE) -> str:
    """One of the tables above in the reader's language, Spanish when unknown."""
    return table.get(locale, table[DEFAULT_LOCALE])


def empty_turn_notice(request_id: str, locale: Locale = DEFAULT_LOCALE) -> str:
    """The empty-turn notice, with its reference when there is one to give.

    Outside a request — a script, the evaluation bench — there is no id, and
    inventing one would print a reference that appears in no log.
    """
    notice = sentence(EMPTY_TURN, locale)
    if not request_id:
        return notice
    return notice + sentence(EMPTY_TURN_REFERENCE, locale).format(request_id=request_id)
