# SPDX-License-Identifier: AGPL-3.0-or-later
"""A «Preguntar» answer SHARED with the crew: what is copied into the tower, and how.

The owner's decision of 2026-10-02: an answer of «Preguntar» (Rodando's push-to-talk
to the studio assistant, `routes/live_voice.py`) is PRIVATE to whoever asked — it
lives in their own assistant conversation (#197) like any other turn — and they can
SHARE it with the crew with an explicit gesture, «Compartir con la tripulación».
Sharing copies the question, the answer, when it was answered and which of the
assistant's tools it consulted into the session's tower log
(`shoot_session_messages`, kind `ask`, migration 0160), where every member of the
studio with Rodando open on that session reads it, live, through the socket.

PURE: the vocabularies, the ceilings and the small rules the route and the tests
read. The route is `routes/live_channel.py::share_answer`.

## What is copied, and what is NOT

- The QUESTION as the person asked it, without the live context Rodando appends to
  it before the assistant reads it (`CONTEXT_HEADERS`: the point, the wind, the
  NOTAM… — the screen's data, which every crew member already has on their own
  screen and which would bury the question).
- The ANSWER as the card painted it: plain text (`spoken_answer.plain_text`).
- WHEN it was answered (the stored turn's own `created_at`).
- WHICH tools the assistant consulted (`consulted_of`), as identifiers the clients
  label with the same words the streamed card used (`ask-progress.ts::STEP_KEYS`).
- Never the audio (no audio of an answer is stored anywhere: `voice_clips` caches
  announcer phrases only), never the rest of the conversation, never the live
  context.

## Why the server reads the answer and the client does not send it

The share names the answer by its id (`AskOut.message_id`) and the API reads it from
the asker's OWN conversation (`agent_sessions.created_by`): a client cannot put words
in the assistant's mouth in front of the crew, nor share somebody else's answer. A
turn that did not come from «Preguntar» (no Rodando context in its question) is not
an answer of Rodando and is refused.
"""

from __future__ import annotations

import json
import re
from typing import Any

#: The first line of the live context `live_voice._live_context` appends to the
#: question, per language. THE SAME STRINGS: the route imports them from here, so
#: the two cannot drift — and an answer whose question carries none of them is not
#: a «Preguntar» answer.
CONTEXT_HEADERS: dict[str, str] = {
    "es": "[Contexto de Rodando — datos en vivo del rodaje]",
    "en": "[Rodando context — the shoot's live data]",
}

#: The question as «Preguntar» takes it (`Form(max_length=1000)`).
MAX_QUESTION_CHARS = 1_000
#: A spoken answer is one to three sentences (the voice prompt). Two thousand
#: characters is ten times that and still a screen, not a document; the CHECK of
#: 0160 holds it too.
MAX_ANSWER_CHARS = 2_000
#: How many consulted tools ride with a shared answer. A turn rarely runs more than
#: four; the ceiling only keeps a runaway turn from carrying a list.
MAX_CONSULTED = 12

_TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def asked_part(stored_question: str) -> str | None:
    """The question as the person asked it, or `None` when it is not a Rodando turn.

    `live_voice` stores `f"{asked}\\n\\n{context}"`; the context opens with one of
    `CONTEXT_HEADERS`. What comes before it is the question; a turn with no header
    was asked somewhere else (the studio's chat) and is not shareable from Rodando.
    """
    for header in CONTEXT_HEADERS.values():
        at = stored_question.find(f"\n\n{header}")
        if at >= 0:
            asked = stored_question[:at].strip()
            return asked or None
    return None


def consulted_of(tool_calls: Any) -> list[str]:
    """The tools a stored turn consulted, in order, once each — identifiers only.

    `agent_messages.tool_calls` is JSON text (`agent/chat.py::serialise_calls`): a
    list of `{name, arguments, result…}`. Only the NAME travels, and only when it is
    an identifier: a tool's arguments and results are the asker's, never the crew's.
    Unreadable JSON is an empty list, never an error — the share does not depend on it.
    """
    if not tool_calls:
        return []
    try:
        calls = json.loads(tool_calls) if isinstance(tool_calls, str) else tool_calls
    except ValueError:
        return []
    if not isinstance(calls, list):
        return []
    out: list[str] = []
    for call in calls:
        name = call.get("name") if isinstance(call, dict) else None
        if isinstance(name, str) and _TOOL_NAME.match(name) and name not in out:
            out.append(name)
        if len(out) == MAX_CONSULTED:
            break
    return out


#: The words of the self-contained line an OLDER client prints (`text`): the phone
#: builds published before 0160 render a message kind they do not know as a chat
#: line of its `text`, so that line has to carry the question, the answer AND the
#: assistant's rule (#223) by itself — never the assistant's words as if the person
#: had typed them.
_FALLBACK: dict[str, str] = {
    "es": (
        "Respuesta del asistente, compartida. Pregunta: «{question}». Respuesta: {answer} "
        "— Asesora con nuestras fuentes; no autoriza nada."
    ),
    "en": (
        "Assistant answer, shared. Question: “{question}”. Answer: {answer} "
        "— Advises with our sources; it authorises nothing."
    ),
}


def fallback_line(question: str, answer: str, locale: str) -> str:
    """The shared answer as ONE line, for a client that does not know the kind."""
    words = _FALLBACK.get(locale, _FALLBACK["es"])
    return words.format(question=question, answer=answer)
