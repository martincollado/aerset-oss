# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a public form was sent by a person: reCAPTCHA, asked from the API.

The waiting list and the contact form both send mail to an address nobody has
verified yet. From 2026-11-01 a bot used the first one to do that 92 times, so
the check lives here and not in the web: `api.aerset.com` is public, and a check
in the page would stop nobody who posts to it directly.

## Every failure refuses

A token that is missing, invalid, for another form or another site, a low score,
Google not answering, the daily allowance being spent or the key not being
configured: all of them mean no row and no mail. Both forms have a human way
round (the refusal gives the address to write to), and mail with our domain to
somebody who did not ask for it cannot be taken back.

The reason goes to the log and never to the caller, who only learns that it did
not work. The scores in the log are also what the threshold gets tuned with:
Google warns that a new key answers 0.9 with `LOW_CONFIDENCE` for about 48 hours,
so until then a good score proves little and the forms' daily caps do the work.

## `local` asks nobody

Neither a laptop nor the test bank has a key, and they must not call Google.
Anywhere else, a missing key refuses rather than turning the check off in silence.
"""

from __future__ import annotations

import asyncio
from functools import cache
from typing import Any
from urllib.parse import urlsplit

import httpx2
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.config import get_settings
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_domain.rate_limits import RECAPTCHA_ASSESSMENTS

log = structlog.get_logger()

#: The names the browser passes to `execute()`, in `lib/recaptcha-client.ts`'s
#: forms. A token for one form is refused by the other.
WAITLIST_ACTION = "waitlist_signup"
CONTACT_ACTION = "contact_message"

_ENDPOINT = "https://recaptchaenterprise.googleapis.com/v1/projects/{project}/assessments"
_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
_TIMEOUT = httpx2.Timeout(5.0)


def required() -> bool:
    return get_settings().environment != "local"


def configured() -> bool:
    """False where the check is required and could not run."""
    settings = get_settings()
    return not required() or bool(settings.recaptcha_site_key and settings.recaptcha_project)


def verdict(answer: dict[str, Any], *, action: str, host: str, min_score: float) -> str | None:
    """Why this assessment is not a person, or None when it is."""
    token = answer.get("tokenProperties") or {}
    if token.get("valid") is not True:
        return f"invalid:{token.get('invalidReason', 'unknown')}"
    if token.get("action") != action:
        return "wrong_action"
    if token.get("hostname") != host:
        return "wrong_host"
    score = (answer.get("riskAnalysis") or {}).get("score")
    if not isinstance(score, int | float):
        return "no_score"
    return "low_score" if score < min_score else None


@cache
def _credentials() -> Any:
    from google.auth import default

    return default(scopes=[_SCOPE])[0]


def _access_token() -> str:
    from google.auth.transport.requests import Request

    credentials = _credentials()
    if not credentials.valid:
        credentials.refresh(Request())
    return credentials.token


def _client() -> httpx2.AsyncClient:
    """Apart so that a test can give it a transport."""
    return httpx2.AsyncClient(timeout=_TIMEOUT)


async def _assess(token: str, action: str) -> dict[str, Any]:
    settings = get_settings()
    bearer = await asyncio.to_thread(_access_token)
    async with _client() as client:
        response = await client.post(
            _ENDPOINT.format(project=settings.recaptcha_project),
            headers={"Authorization": f"Bearer {bearer}"},
            json={
                "event": {
                    "token": token,
                    "siteKey": settings.recaptcha_site_key,
                    "expectedAction": action,
                }
            },
        )
    response.raise_for_status()
    return response.json()


async def is_person(session: AsyncSession, token: str, action: str) -> bool:
    """The check, and the one thing the two forms call. See the module header."""
    if not required():
        return True
    if not configured():
        log.error("recaptcha_sin_configurar", action=action)
        return False
    token = token.strip()
    if not token:
        # A POST with no token costs no assessment: it never reaches Google.
        log.info("recaptcha_rechazo", action=action, reason="no_token")
        return False
    mark = await hit_limit(session, RECAPTCHA_ASSESSMENTS)
    if mark.exceeded:
        note_excess(mark)
        log.warning("recaptcha_rechazo", action=action, reason="daily_allowance")
        return False
    try:
        answer = await _assess(token, action)
    except Exception as exc:  # any failure refuses: see the module header
        log.error("recaptcha_inalcanzable", action=action, error=type(exc).__name__)
        return False
    settings = get_settings()
    reason = verdict(
        answer,
        action=action,
        host=urlsplit(settings.public_site_url).hostname or "",
        min_score=settings.recaptcha_min_score,
    )
    risk = answer.get("riskAnalysis") or {}
    log.info(
        "recaptcha_evaluado",
        action=action,
        reason=reason,
        score=risk.get("score"),
        signals=risk.get("reasons"),
    )
    return reason is None
