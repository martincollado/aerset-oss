# SPDX-License-Identifier: AGPL-3.0-or-later
"""The refusals that used to be a Spanish `detail=` answer in the reader's language.

The i18n audit of 2026-10-31 (issue #521) found ~45 places where the API refused
in Spanish whoever asked, under an English «Not saved» notice: the billing
refusals, the catalogue's, the job board's, the «file missing from storage»
ghosts and the pace caps. They are `Coded` classes now (`aerset_api/refusals.py`)
and the sentence comes out of the catalogue.

What `packages/shared-domain/tests/test_refusal_catalogue.py` already proves is
that every code has words in both languages, the same holes, and the Spanish did
not move. What it cannot prove is the WIRE: that the handler in `main.py` turns
each of these classes into the problem+json an English reader receives, with the
status the old `HTTPException` had and with a `title` that does not contradict
the `detail`. That is this file.
"""

from __future__ import annotations

import ast
import asyncio
import json
import re
from pathlib import Path

import pytest
from starlette.requests import Request

from aerset_api import refusals
from aerset_api.main import domain_error_handler
from aerset_api.ratelimit import RateExceeded
from aerset_domain.errors import DomainError
from aerset_domain.messages import refusal

ROOT = Path(__file__).resolve().parents[3]

#: (class, code, the status the old `HTTPException` or `DomainError` answered).
#: **Written by hand from the raise sites as they stood on `bb3f5441`**, not read
#: back from the classes: reading the status off the class would compare it with
#: itself.
CASES = [
    (refusals.BillingUnavailable, "billing.not_configured", 503),
    (refusals.BillingUnavailable, "billing.plan_not_published", 503),
    (refusals.BillingUnavailable, "billing.storage_addon_not_published", 503),
    (refusals.BillingGatewayFailed, "billing.no_payment_url", 502),
    (refusals.BillingGatewayFailed, "billing.storage_addon_change_refused", 502),
    (refusals.BillingCheckoutFailed, "billing.checkout_failed", 500),
    (refusals.BillingNotFound, "billing.no_subscription", 404),
    (refusals.BillingConflict, "billing.private_preview", 409),
    (refusals.BillingConflict, "billing.founders_exhausted", 409),
    (refusals.CatalogNotFound, "catalog.no_such_model", 404),
    (refusals.CatalogNotFound, "catalog.no_photo", 404),
    (refusals.CatalogNotFound, "catalog.no_3d_model", 404),
    (refusals.CatalogConflict, "catalog.already_proposed", 409),
    (refusals.StoredFileMissing, "stored_file.document_missing", 404),
    (refusals.StoredFileMissing, "stored_file.flight_thumbnail_missing", 404),
    (refusals.StoredFileMissing, "stored_file.voice_note_missing", 404),
    (refusals.StoredFileMissing, "stored_file.preflight_frame_missing", 404),
    (refusals.StoredFileMissing, "stored_file.flight_photo_missing", 404),
    (refusals.SupportConflict, "support.already_open", 409),
    (refusals.SupportNotFound, "support.no_such_thread", 404),
    (refusals.JobBoardNotFound, "job_board.no_such_posting", 404),
    (refusals.JobBoardNotFound, "job_board.no_such_application", 404),
    (refusals.JobBoardConflict, "job_board.published_is_frozen", 409),
    (refusals.JobBoardConflict, "job_board.already_applied", 409),
    (refusals.JobBoardForbidden, "job_board.only_the_applicant_withdraws", 403),
    (refusals.AssistantForbidden, "assistant.not_your_conversation_read", 403),
    (refusals.PermitForbidden, "permit.global_rules_are_read_only", 403),
    (refusals.CredentialForbidden, "credential.not_yours", 403),
    (refusals.StoryboardUnavailable, "storyboard.banner_not_ready", 500),
]


def _request() -> Request:
    return Request(
        {"type": "http", "method": "GET", "path": "/v1/x", "headers": [], "query_string": b""}
    )


def _answer(exc: DomainError) -> dict:
    response = asyncio.run(domain_error_handler(_request(), exc))
    return {
        "status": response.status_code,
        "headers": response.headers,
        **json.loads(bytes(response.body)),
    }


@pytest.mark.parametrize(("cls", "code", "status"), CASES)
def test_an_english_reader_gets_english_under_the_old_status(cls, code, status) -> None:
    body = _answer(cls(refusal(code, "en"), code=code))
    assert body["status"] == status == body["status"]
    assert body["code"] == code
    assert body["detail"] == refusal(code, "en")
    # The wire that the Spanish reader gets is the Spanish sentence, unchanged.
    assert _answer(cls(refusal(code, "es"), code=code))["detail"] == refusal(code, "es")
    assert body["detail"] != refusal(code, "es")


@pytest.mark.parametrize(("cls", "code", "status"), CASES)
def test_the_title_is_an_english_name_and_never_a_spanish_sentence(cls, code, status) -> None:
    title = _answer(cls(refusal(code, "en"), code=code))["title"]
    assert re.fullmatch(r"[A-Za-z0-9 ]+", title), f"{cls.__name__}: {title!r}"


def test_a_pace_cap_keeps_its_headers_and_gains_a_key() -> None:
    cap = refusals.RateCapped(
        refusal("rate.api_per_user", "en", seconds=37),
        code="rate.api_per_user",
        retry_after=37,
        limit=300,
    )
    assert isinstance(cap, RateExceeded), "everything that catches the parent must catch this"
    body = _answer(cap)
    assert body["status"] == 429
    assert body["code"] == "rate.api_per_user"
    assert body["retry_after_seconds"] == 37
    assert body["headers"]["retry-after"] == "37"
    assert body["headers"]["x-ratelimit-limit"] == "300"
    assert "upgradable" not in body, "a wait is not a plan: no «see plans» link"
    assert "37 s" in body["detail"] and "plan limit" in body["detail"]


def test_the_checkout_failure_has_two_sentences_and_no_spanish_fragment() -> None:
    """The reference used to be glued on as « Referencia: …»: a word of ours that no
    translation could reach. Two codes now, and the English one says «Reference»."""
    plain = refusal("billing.checkout_failed", "en")
    with_reference = refusal("billing.checkout_failed_with_reference", "en", reference="req-9")
    assert with_reference.startswith(plain)
    assert with_reference.endswith("Reference: req-9.")
    assert "Referencia" not in with_reference


# ---------------------------------------------------------------------------
# No class in the API names itself in Spanish
# ---------------------------------------------------------------------------

#: Words that only a Spanish title would carry. A SMALL list on purpose: the
#: guard is for the shape «a Spanish phrase in `title`», not a dictionary, and a
#: wider one would have to be loosened the first time an English word collided.
_SPANISH_IN_A_TITLE = re.compile(
    r"\b(falta|demasiad\w*|v[aá]lid[ao]s?|direcci[oó]n|respuesta|consentimiento|altas|mensajes)\b",
    re.IGNORECASE,
)


def _titles() -> list[tuple[str, str, str]]:
    found = []
    for tree in ("apps/api/src/aerset_api", "packages/shared-domain/src/aerset_domain"):
        for path in sorted((ROOT / tree).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.ClassDef):
                    continue
                for stmt in node.body:
                    if (
                        isinstance(stmt, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == "title" for t in stmt.targets)
                        and isinstance(stmt.value, ast.Constant)
                        and isinstance(stmt.value.value, str)
                    ):
                        found.append((str(path.relative_to(ROOT)), node.name, stmt.value.value))
    return found


def test_the_sweep_sees_the_titles() -> None:
    assert len(_titles()) >= 20, "the title sweep stopped finding classes"


def test_no_problem_title_is_spanish() -> None:
    wrong = [
        f"{file}: {name} says {title!r}"
        for file, name, title in _titles()
        if not title.isascii() or _SPANISH_IN_A_TITLE.search(title)
    ]
    assert not wrong, (
        f"problem+json titles are the English name of a CLASS of problem: {wrong}. "
        "The sentence is `detail`, and it is the one composed in the reader's language"
    )


def test_the_title_probe_bites() -> None:
    assert _SPANISH_IN_A_TITLE.search("Falta el consentimiento")
    assert _SPANISH_IN_A_TITLE.search("Dirección no válida")
    assert not _SPANISH_IN_A_TITLE.search("Consent missing")
