# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two EAS projects at once: build 8 (the pre-rename slug) and build 9 (`aerset`).

Expo refuses a request whose tokens belong to more than one project, WHOLE, with
`PUSH_TOO_MANY_EXPERIENCE_IDS` and the tokens grouped by project in `details`.
`_send_batch` then sends once per project. No database here: `_send_batch` is
driven directly through an `httpx2.MockTransport` that behaves like Expo.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import cast

import httpx2
import pytest
from aerset_worker.jobs import notice_push
from aerset_worker.jobs.notice_push import Handset, Push, split_by_project
from aerset_worker.settings import Settings

OLD = "@YOUR_PROJECT/lowlevel"  # rename_aerset: keep (EAS project of build 8)
NEW = "@YOUR_PROJECT/aerset"
PROJECT_OF = {"tok-a1": OLD, "tok-a2": OLD, "tok-b1": NEW}


def _push(token: str, *, studio: str | None = None, n: str = "1") -> Push:
    return Push(
        handset=Handset(user_id=f"u-{token}", tenant_id="t", push_token=token),
        notification_id=f"n-{token}-{n}",
        studio=studio,
        title="Aviso",
        href=None,
        kind="IMPORT_DONE",
    )


def _refusal(tokens: list[str]) -> dict:
    details: dict[str, list[str]] = {}
    for token in tokens:
        details.setdefault(PROJECT_OF[token], []).append(token)
    return {
        "errors": [
            {
                "code": notice_push.TOO_MANY_PROJECTS,
                "message": "All push notification messages in the same request must be for the same project",
                "details": details,
            }
        ]
    }


class FakeExpo:
    def __init__(self) -> None:
        self.requests: list[list[str]] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        tokens = [m["to"] for m in json.loads(request.content)]
        self.requests.append(tokens)
        if len({PROJECT_OF[t] for t in tokens}) > 1:
            return httpx2.Response(400, json=_refusal(tokens))
        return httpx2.Response(200, json={"data": [{"status": "ok"} for _ in tokens]})


#: Only the field `_send_batch` reads.
SETTINGS = cast(Settings, SimpleNamespace(expo_access_token=""))


async def _send_through_fake(batch: list[Push], expo: FakeExpo):
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(expo.handle)) as client:
        return await notice_push._send_batch(client, batch, SETTINGS)


@pytest.mark.asyncio
async def test_a_mixed_batch_is_sent_once_per_project_and_every_bell_is_marked():
    expo = FakeExpo()
    batch = [_push("tok-a1"), _push("tok-b1", studio="t1"), _push("tok-a2")]
    marks = await _send_through_fake(batch, expo)
    assert marks is not None
    assert expo.requests[0] == ["tok-a1", "tok-b1", "tok-a2"]
    assert sorted(expo.requests[1:]) == [["tok-a1", "tok-a2"], ["tok-b1"]]
    assert marks.own["u-tok-a1"] == {"n-tok-a1-1"}
    assert marks.own["u-tok-a2"] == {"n-tok-a2-1"}
    assert marks.studio["t1"] == {"n-tok-b1-1"}


@pytest.mark.asyncio
async def test_a_single_project_batch_is_one_request():
    expo = FakeExpo()
    marks = await _send_through_fake([_push("tok-a1"), _push("tok-a2")], expo)
    assert marks is not None and len(expo.requests) == 1


@pytest.mark.asyncio
async def test_a_refusal_that_does_not_converge_is_a_failure_and_not_a_loop():
    calls: list[int] = []

    def always_refuse(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        tokens = [m["to"] for m in json.loads(request.content)]
        return httpx2.Response(
            400, json=_refusal(tokens if len(tokens) > 1 else ["tok-a1", "tok-b1"])
        )

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(always_refuse)) as client:
        marks = await notice_push._send_batch(client, [_push("tok-a1"), _push("tok-b1")], SETTINGS)
    assert marks is None
    assert len(calls) == 3  # the mixed request and one per project, never more


def test_a_token_the_details_do_not_name_gets_a_group_of_its_own():
    answer = {"errors": [{"code": notice_push.TOO_MANY_PROJECTS, "details": {OLD: ["tok-a1"]}}]}
    groups = split_by_project([_push("tok-a1"), _push("tok-x")], answer)
    assert groups is not None
    assert sorted(len(g) for g in groups) == [1, 1]


def test_any_other_400_is_not_a_split():
    assert split_by_project([_push("tok-a1")], {"errors": [{"code": "VALIDATION_ERROR"}]}) is None
    assert split_by_project([_push("tok-a1")], "not json") is None
