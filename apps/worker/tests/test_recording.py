# SPDX-License-Identifier: AGPL-3.0-or-later
"""The recorder observes; it must never intervene.

These jobs send expiry notices to operators. Every test here is a variation on
one question: can the act of recording a run change what that run does?

**And these tests, on their own, are not enough — issue #126 proved it.** The
fake session below swallows any parameter, so
`test_a_dict_return_is_kept_as_detail` had been green for months while the real
UPDATE blew up against `jsonb` and left the rows in `running` for ever. What a
double cannot assert is what the driver accepts: that lives in
`test_recording_db.py`, against Postgres.
"""

import json

import pytest
from aerset_worker import recording


class FakeSession:
    """Records the SQL it was given and can be told to fail.

    `fail_if` looks at the PARAMETERS, not only at the global switch: that is how
    asyncpg's real rejection can be imitated, which only happens when the UPDATE
    carries a detail.
    """

    def __init__(self, store: list, fail: bool = False, fail_if=None) -> None:
        self._store = store
        self._fail = fail
        self._fail_if = fail_if

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement, params=None):
        if self._fail or (self._fail_if and self._fail_if(params or {})):
            raise RuntimeError("database is on fire")
        self._store.append((str(statement), params or {}))
        return _Result()

    async def commit(self):
        pass


class _Result:
    def scalar_one(self):
        return 1


def factory_for(store: list, fail: bool = False, fail_if=None):
    return lambda: FakeSession(store, fail, fail_if)


class TestItRecordsWhatHappened:
    @pytest.mark.anyio
    async def test_a_successful_run_is_marked_ok(self):
        store: list = []

        async def job():
            return None

        await recording.recorded(factory_for(store), "some_job", job)()

        insert, update = store
        assert "INSERT INTO job_runs" in insert[0]
        assert insert[1]["job_id"] == "some_job"
        assert update[1]["status"] == "ok"
        assert update[1]["error"] is None

    @pytest.mark.anyio
    async def test_the_row_exists_before_the_job_runs(self):
        """A process that dies mid-job cannot write its own epitaph. The row has
        to be there already, or a crash leaves no trace at all."""
        store: list = []
        seen: list[int] = []

        async def job():
            seen.append(len(store))

        await recording.recorded(factory_for(store), "some_job", job)()
        assert seen == [1], "the INSERT must land before the job body starts"

    @pytest.mark.anyio
    async def test_a_dict_return_is_kept_as_detail(self):
        """Already serialised: the parameter that travels is TEXT, and the SQL's
        CAST converts it. A raw `dict` is what asyncpg rejects (issue #126)."""
        store: list = []

        async def job():
            return {"documents": 8}

        await recording.recorded(factory_for(store), "corpus_health", job)()
        sql, params = store[1]
        assert "CAST(:detail AS jsonb)" in sql
        assert json.loads(params["detail"]) == {"documents": 8}

    @pytest.mark.anyio
    async def test_an_unserialisable_detail_still_closes_the_row(self):
        """The detail is the accessory; the status is what gets looked at. If one
        of the two has to be lost it is the detail, never the closing."""
        store: list = []

        async def job():
            circular: dict = {}
            circular["yo"] = circular
            return circular

        await recording.recorded(factory_for(store), "some_job", job)()
        assert store[1][1]["status"] == "ok"
        assert store[1][1]["detail"] is None

    @pytest.mark.anyio
    async def test_a_rejected_detail_is_retried_without_it(self):
        """The safety net of #126: if the closing fails BECAUSE OF the detail, it
        is retried without it. A row closed with no count is still true; one in
        `running` for ever is the breakage that has to be seen."""
        store: list = []

        async def job():
            return {"revoked": 3}

        factory = factory_for(store, fail_if=lambda p: p.get("detail") is not None)
        await recording.recorded(factory, "token_sweep", job)()

        # The INSERT and the second UPDATE; the first was rejected and not stored.
        assert len(store) == 2
        assert store[1][1]["status"] == "ok"
        assert store[1][1]["detail"] is None

    @pytest.mark.anyio
    async def test_anything_else_records_no_detail(self):
        """Rather than a stringified object nobody can query."""
        store: list = []

        async def job():
            return "done"

        await recording.recorded(factory_for(store), "some_job", job)()
        assert store[1][1]["detail"] is None


class TestItNeverChangesWhatTheJobDoes:
    @pytest.mark.anyio
    async def test_the_exception_is_re_raised(self):
        """The scheduler's retries and dashboard state must behave exactly as if
        the recorder were not there."""
        store: list = []

        async def job():
            raise ValueError("nope")

        with pytest.raises(ValueError, match="nope"):
            await recording.recorded(factory_for(store), "some_job", job)()

        assert store[1][1]["status"] == "error"
        assert "ValueError: nope" in store[1][1]["error"]

    @pytest.mark.anyio
    async def test_a_broken_database_does_not_break_the_job(self):
        """**The rule this module exists to keep.** A monitoring table that can
        take down the thing it monitors is a liability — losing an expiry notice
        because a metrics INSERT failed would be an absurd trade."""
        ran = []

        async def job():
            ran.append(True)
            return "the real work"

        result = await recording.recorded(factory_for([], fail=True), "some_job", job)()
        assert ran == [True]
        assert result == "the real work"

    @pytest.mark.anyio
    async def test_the_return_value_passes_through(self):
        store: list = []

        async def job():
            return {"sent": 3}

        assert await recording.recorded(factory_for(store), "j", job)() == {"sent": 3}

    @pytest.mark.anyio
    async def test_a_long_error_is_truncated_not_dropped(self):
        store: list = []

        async def job():
            raise RuntimeError("x" * 9000)

        with pytest.raises(RuntimeError):
            await recording.recorded(factory_for(store), "j", job)()
        assert len(store[1][1]["error"]) == recording.MAX_ERROR_CHARS

    @pytest.mark.anyio
    async def test_the_job_keeps_its_own_name(self):
        """So a traceback and the Asyncz dashboard still say what actually ran."""

        async def check_document_expiry():
            return None

        wrapped = recording.recorded(factory_for([]), "document_expiry", check_document_expiry)
        assert wrapped.__name__ == "check_document_expiry"


class TestTheHeartbeat:
    @pytest.mark.anyio
    async def test_it_publishes_the_registered_jobs(self):
        """Not decoration: a job that quietly stopped being scheduled produces no
        runs and no error, which reads exactly like a job with no work due. The
        expected list is the only thing that tells them apart."""
        store: list = []
        await recording.heartbeat(factory_for(store), ["corpus_health", "map_budget"])
        sql, params = store[0]
        assert "worker_heartbeat" in sql
        assert params["jobs"] == ["corpus_health", "map_budget"]

    @pytest.mark.anyio
    async def test_a_failed_beat_is_swallowed(self):
        """A heartbeat that can kill the process it reports on has inverted its
        own purpose."""
        await recording.heartbeat(factory_for([], fail=True), ["j"])
