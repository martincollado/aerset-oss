# SPDX-License-Identifier: AGPL-3.0-or-later
"""The crew's channel of a shoot session — «la torre» of Rodando (issue #372).

PURE: the vocabularies, the ceilings and the small rules both the API and the worker
read. The rows live in `shoot_session_messages` and `shoot_session_presence`
(migration 0158); the routes in `apps/api/.../routes/live_channel.py`; the stream's
plumbing in `apps/api/.../channel_hub.py`; the audio's expiry in
`apps/worker/.../jobs/voice_note_sweep.py`.

## What travels on it

Four kinds of message, all in the session's log and all for every member of the
studio with Rodando open on that session:

- **`alert`** — a crew call from a CLOSED list (`ALERT_TYPES`): stop, land, hold,
  traffic (with its sector), people entering, battery, and `custom` (≤ 80
  characters of free text). It enters every other participant's alert queue at the
  top of the owner's order and is SPOKEN (`speaks_crew_alert`).
- **`text`** — a chat line, ≤ 500 characters.
- **`voice`** — a push-to-talk note, ≤ 20 s, kept 30 days (`VOICE_NOTE_RETENTION_DAYS`)
  and transcribed when the studio has premium minutes left.
- **`ask`** — a «Preguntar» answer its asker SHARED with the crew (migration 0160,
  the owner's decision of 2026-10-02): the question, the answer, when and what the
  assistant consulted, copied from the asker's own conversation
  (`aerset_domain/shared_answer.py`). Shown, never spoken.

## The numbers are SIN MEDIR (2026-10-01)

Every ceiling below is the owner's first guess written as a constant, not a
measurement: the channel is born today. They are read again with the log lines
`session_message_sent` / `session_voice_note_sent` / `session_channel_window`.
"""

from __future__ import annotations

from aerset_domain.live_announcer import CREW_ALERT_TYPES, CREW_CUSTOM_REASON, CREW_ROLES

#: The four kinds of message (the `CHECK` of 0158, widened by 0160 with `ask`).
KINDS: tuple[str, ...] = ("alert", "text", "voice", "ask")
ALERT = "alert"
TEXT = "text"
VOICE = "voice"
ASK = "ask"

#: The crew's calls: the announcer's closed list plus the free text. THE SAME LIST
#: as the `CHECK` of 0158 and the clients' buttons.
ALERT_TYPES: tuple[str, ...] = (*CREW_ALERT_TYPES, "custom")
#: Who called it, by role on THIS shoot; `crew` when the account has none.
ROLES: tuple[str, ...] = CREW_ROLES

#: Where a voice note's transcript stands (the `CHECK` of 0158). `none` is a
#: decision, not a failure: the studio had no premium minutes (or no key), and the
#: screen says «sin transcripción: tu plan no tiene minutos de voz premium».
TRANSCRIPT_STATES: tuple[str, ...] = ("pending", "done", "none", "failed")

#: The eight winds a traffic call may name (= the announcer's sectors).
SECTORS: tuple[str, ...] = ("n", "ne", "e", "se", "s", "sw", "w", "nw")

#: A chat line. Five hundred characters is a paragraph — more is a document.
MAX_TEXT_CHARS = 500
#: A custom alert is SAID aloud: eighty characters is about five seconds of speech.
MAX_CUSTOM_ALERT_CHARS = 80
#: A walkie press. Twenty seconds is a long call; more is a recording.
MAX_VOICE_NOTE_MS = 20_000
#: 20 s of AAC at 128 kbps is ~320 KB and of Opus ~80 KB; a megabyte is room for a
#: device that records at more and nowhere near a recording we would refuse to keep.
MAX_VOICE_NOTE_BYTES = 1_048_576
#: The owner's term for the AUDIO (2026-10-01). The row and its transcript stay with
#: the session; only the object goes, and the row says when.
VOICE_NOTE_RETENTION_DAYS = 30
#: A session is one day of one shoot. Two thousand messages is a crew talking all
#: day; the ceiling exists so a loop cannot fill a table, like `MAX_EVENTS_PER_SESSION`.
MAX_MESSAGES_PER_SESSION = 2_000

# --- the stream (`GET …/channel`) -------------------------------------------------

#: The doorbell's channel. Its payload is the SESSION's id and nothing else: which
#: door rang, never who rang it or what was said — every listener reads the content
#: through RLS under its own tenant. A uuidv7 names no studio and no person.
NOTIFY_CHANNEL = "shoot_session_channel"
#: The SSE event names, in the order a stream can emit them. THE SAME WORDS as the
#: web's and the phone's readers, crossed by `test_channel_sse_vocabulary.py`.
EVENTS: tuple[str, ...] = ("hello", "message", "transcript", "presence", "ended")
#: How long ONE stream lives before the server closes it and the client reconnects
#: with `Last-Event-ID`. Below 30 s on purpose: an external Application Load
#: Balancer's default backend timeout is 30 s and it is a REQUEST timeout (the
#: whole response), not an idle one, and production enters through a Gateway that is
#: not ours (a shared one, by PSC). A window that always ends first works whatever that
#: number is; the price is one reconnect every 25 s per participant, which the
#: resume makes lossless.
WINDOW_S = 25
#: A comment line every this many seconds, so no proxy calls the stream idle — and
#: the moment the presence row is refreshed.
HEARTBEAT_S = 10
#: The client's reconnection delay, sent as the stream's `retry:`.
RETRY_MS = 1_000
#: Somebody is «here» while their stream (or their poll) refreshed them this
#: recently. Two heartbeats and a reconnect fit inside it.
PRESENCE_TTL_S = 45
#: The catch-up overlap: a message whose transaction committed after a later one's
#: (two senders at once) has an EARLIER `created_at` than the cursor, so each read
#: looks this far behind it and drops the ids already sent.
OVERLAP_S = 5


def reason_of(alert_type: str) -> str:
    """The announcer's reason for a crew call: `crew.stop` … `crew.custom`."""
    if alert_type not in ALERT_TYPES:
        raise ValueError(f"unknown crew alert {alert_type!r}")
    return CREW_CUSTOM_REASON if alert_type == "custom" else f"crew.{alert_type}"


def role_of(shoot_crew_role: str | None) -> str:
    """`shoot_crew.role` (`PILOT` / `OBSERVER`) → the announcer's role; none → `crew`."""
    return {"PILOT": "pilot", "OBSERVER": "observer"}.get(shoot_crew_role or "", "crew")


def severity_of(alert_type: str) -> str:
    """How a crew call ranks in the clients' queue (`live_alerts.Severity`).

    STOP, LAND, traffic and people are `warning` — a person on the field saying
    them is the most urgent thing the screen can carry; HOLD, the battery and free
    text are `caution`. There is no «advisory» crew call: a human calling is never
    background.
    """
    return "warning" if alert_type in ("stop", "land", "traffic", "people") else "caution"


def speaks_crew_alert(*, muted: bool) -> bool:
    """Whether a crew call is SAID, the owner's rule (#372).

    Unlike the system's alerts and the periodic report (`live-speech.ts`: only in
    flight), a crew call is a person calling and it is said in ANY phase of the day
    — before take-off and after landing too — unless THIS person muted the voice
    explicitly. Muted, it is still shown big on screen (and buzzes on a phone).
    """
    return not muted


def clean(text: str, *, one_line: bool) -> str:
    """What a person typed, as it is stored: no control characters, trimmed.

    A custom alert is ONE line (it is said aloud and printed big); a chat line keeps
    its newlines. Tabs and other controls become a space; the result is stripped.
    Nothing else is touched — it is the person's text.
    """
    out = []
    for ch in text:
        if ch == "\n" and not one_line:
            out.append(ch)
        elif ch == "\r":
            continue
        elif ord(ch) < 32 or ord(ch) == 127:
            out.append(" ")
        else:
            out.append(ch)
    cleaned = "".join(out)
    if one_line:
        cleaned = " ".join(cleaned.split())
    return cleaned.strip()
