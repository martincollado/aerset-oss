# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a provider's OWN usage API says, read by the worker and kept as a snapshot.

Coordinator's decision for #345 (2026-10-01): ElevenLabs' balance and usage are
read by a WORKER job that stores them (`provider_usage_snapshots`, migration
0153); the panel reads the table and **never calls ElevenLabs**. The key stays in
the worker — which faces no one — under the same `aerset-secrets` /
`ELEVENLABS_API_KEY` the API's voice uses (#341).

## The permission, written where the debt is

`GET /v1/user/subscription` needs the key permission **`user_read`**. So the
restricted key that pays debt #342 must carry **`text_to_speech`,
`speech_to_text` AND `user_read`** — the first two for the voice, the third for
this reading. Without it this job writes `no_access` and says which permission.

## What is kept, and what is not

A handful of figures the panel paints — plan, subscription state, credits used and
the limit of the period, what is left, the renewal date — never the provider's
whole answer (it carries invoices and payment state the panel does not need).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

ELEVENLABS_SUBSCRIPTION_URL = "https://api.elevenlabs.io/v1/user/subscription"
#: The permission the reading needs, named once (catalog, panel and debt line read it).
ELEVENLABS_READ_PERMISSION = "user_read"
#: How long snapshots are kept: a month to read a trend, no more.
SNAPSHOT_RETENTION_DAYS = 35
#: How often the worker reads (seconds). Credits move per synthesis; an hourly
#: reading is fresh enough to compare a month and costs one GET.
SNAPSHOT_INTERVAL_S = 3600


class SnapshotStatus(StrEnum):
    OK = "ok"
    NOT_CONFIGURED = "not_configured"
    NO_ACCESS = "no_access"
    ERROR = "error"


def read_elevenlabs_subscription(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """`/v1/user/subscription` → the figures the panel paints (fields read from the
    API reference: `tier`, `status`, `character_count`, `character_limit`,
    `next_character_count_reset_unix`). ElevenLabs calls the unit «characters» in
    the field names and bills them as CREDITS; the label says credits."""
    used = payload.get("character_count")
    limit = payload.get("character_limit")
    figures: list[dict[str, Any]] = [
        {"label": "Plan", "value": payload.get("tier"), "unit": ""},
        {"label": "Estado de la suscripción", "value": payload.get("status"), "unit": ""},
        {"label": "Créditos usados en el periodo", "value": used, "unit": "créditos"},
        {"label": "Límite del periodo", "value": limit, "unit": "créditos"},
    ]
    if isinstance(used, int) and isinstance(limit, int):
        figures.append({"label": "Restantes", "value": max(limit - used, 0), "unit": "créditos"})
    reset = payload.get("next_character_count_reset_unix")
    if isinstance(reset, int):
        figures.append(
            {
                "label": "Renovación",
                "value": datetime.fromtimestamp(reset, tz=UTC).isoformat(),
                "unit": "fecha",
            }
        )
    return figures
