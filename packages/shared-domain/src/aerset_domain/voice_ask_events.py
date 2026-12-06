# SPDX-License-Identifier: AGPL-3.0-or-later
"""The vocabulary of «Preguntar» STREAMED — what Rodando shows while it waits.

The owner, 2026-10-01: «cuando se pone en pensando e igual no da respuesta en
segundos es una ux horrible … que por streaming te diga qué está haciendo en ese
momento como lo hace el asistente». `POST /v1/live/voice/ask` answers ONE JSON at
the end (and the published phone build 5 keeps calling it, unchanged);
`POST /v1/live/voice/ask/stream` (`routes/live_voice.py::ask_stream`) says each
step as it happens, as Server-Sent Events, `data: <json>\\n\\n` per frame and no
`event:` line — the wire shape of `agent_events.py`.

## The `call` IS the assistant's, not a copy

The steps of the turn are the studio assistant's own `call` frames
(`agent_events.CallEvent`: `id`, `name`, `state`, `ms`, `shared`), relayed field
by field. It is imported here, never redeclared: the progress the cockpit paints
and the one the chat panel paints are ONE event, so the clients reuse the same
reducer (`packages/agent-ui/activity-core.ts::applyCall`, by `id`, never by name)
and a field renamed in the vocabulary moves both. `test_voice_ask_sse_vocabulary.py`
pins that identity.

## The order, and what each frame is for

1. ``transcribing`` — only with a RECORDING, before ElevenLabs is called: the
   «Transcribiendo tu pregunta» step. Never for a typed question.
2. ``heard`` — the question as it will be asked (the transcript, or the text the
   device sent), so the card prints it while the assistant works.
3. ``call`` — zero or more, twice per tool call (``running`` then ``done`` or
   ``failed``). Emitted in VOICE mode whatever ``SHOW_CITATIONS`` says: a step
   is progress, not a source — the ``sources`` frame of the chat never travels
   here.
4. ``answer`` — the answer as PLAIN TEXT (`spoken_answer.plain_text`, the same
   defence as the JSON route), as soon as the turn ends: the card can print it
   while the premium voice is still being made.
5. ``synthesising`` — only when the premium voice will be asked to say it.
6. ``done`` — everything ``AskOut`` carries, the answer included: a client that
   missed a frame still ends with the whole answer, and the JSON route and this
   one hand the screen the SAME object.

``error`` can come at any point after the 200: a refusal (with its stable
``code`` and the HTTP ``status`` the JSON route would have answered) or a
failure, and it is always the LAST frame — a stream never ends silently. The
guards a refusal can come from BEFORE the stream opens (the switch, the rate, the
assistant's quota, a recording that cannot be a question) are plain HTTP errors,
exactly as on the JSON route.
"""

from __future__ import annotations

from typing import Literal, TypedDict

from aerset_domain.agent_events import CallEvent

#: The seven frames, in the order they can appear.
VOICE_ASK_EVENT_TYPES: tuple[str, ...] = (
    "transcribing",
    "heard",
    "call",
    "answer",
    "synthesising",
    "done",
    "error",
)


class TranscribingEvent(TypedDict):
    type: Literal["transcribing"]


class HeardEvent(TypedDict):
    type: Literal["heard"]
    question: str


class AnswerEvent(TypedDict):
    type: Literal["answer"]
    answer: str


class SynthesisingEvent(TypedDict):
    type: Literal["synthesising"]


class VoiceDoneEvent(TypedDict):
    """What `routes/live_voice.py::AskOut` carries, field for field."""

    type: Literal["done"]
    question: str
    answer: str
    conversation_id: str
    message_id: str
    truncated: bool
    audio_b64: str | None
    audio_mime: str | None
    voice_reason: str | None
    seconds_remaining: int


class VoiceErrorEvent(TypedDict):
    """A refusal or a failure after the 200. ``code`` is the refusal's stable key
    (``None`` when the failure had none) and ``status`` what the JSON route would
    have answered, so a client reads both routes with ONE set of rules."""

    type: Literal["error"]
    message: str
    code: str | None
    status: int


VoiceAskEvent = (
    TranscribingEvent
    | HeardEvent
    | CallEvent
    | AnswerEvent
    | SynthesisingEvent
    | VoiceDoneEvent
    | VoiceErrorEvent
)

__all__ = [
    "VOICE_ASK_EVENT_TYPES",
    "AnswerEvent",
    "CallEvent",
    "HeardEvent",
    "SynthesisingEvent",
    "TranscribingEvent",
    "VoiceAskEvent",
    "VoiceDoneEvent",
    "VoiceErrorEvent",
]
