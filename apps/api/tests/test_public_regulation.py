# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public regulation search, and the properties reading the code cannot establish.

ADR-056. Five of them, and the order of the first three IS the design — the same
design as carril D1's, because the shape of the problem is the same: a public route in
front of a third party that charges per call.

1. **A repeated question does not reach the embedding provider.** Normalised, so the
   same question written with different accents, capitals or punctuation is one entry —
   which is the only reason a cache in front of free-text ever hits at all.
2. **The bucket counts OUTBOUND calls and not requests.** A cache hit spends nothing,
   asserted against a counting double rather than described: move the traffic light in
   front of the cache lookup and `test_a_hit_spends_nothing_from_either_window` goes
   red.
3. **Past the cap it DEGRADES and never cuts.** A global 429 on a public tool is the
   off switch of the thing ADR-056 exists to build, so what comes back is the last
   known answer for that question or `available: false`, always with `Retry-After` and
   always with status 200.
4. **`available: false` and an empty list are DIFFERENT answers**, and the route can
   produce both. An agent branches on that field to decide whether our sources were
   consulted at all.
5. **The requirements route clears the tenant context before reading the rules**,
   which is the one thing here that could leak: `permit_rules`' read policy lets
   `tenant_id IS NULL` through unconditionally, so on a pooled connection that
   inherited `app.tenant_id` an anonymous caller would also get that studio's private
   house rules.

## No network and no database

The embedding provider is not reached: `retrieve` is a double. The traffic light is a
double too, and that is not a shortcut — what is asserted about it is WHO SPENDS A
PLACE IN THE BUCKET, which is a property of the order of three lines in the route and
not of PostgreSQL. The real `app_rate_hit_window` is `test_rate_limit_api.py`'s
subject.

What the doubles cannot say is whether the public door reaches the real corpus with
the real role. That is `test_public_regulation_corpus.py`, which skips rather than
passes in silence when the stack is not up.
"""

from __future__ import annotations

import re
from typing import Any

import httpx2
import pytest
from httpx2 import AsyncClient as _RealClient

from aerset_api import deps
from aerset_api.agent.retrieval import RetrievedChunk
from aerset_api.evals.bench import PERMISSION_SHAPES, fold
from aerset_api.main import app
from aerset_api.routes import public_regulation
from aerset_domain.rate_limits import (
    REGULATION_SEARCH_PER_HOUR,
    REGULATION_SEARCH_PER_MINUTE,
)

pytestmark = pytest.mark.asyncio

#: How many documents the counting double reports the corpus holding. Any non-zero
#: number does: what the field distinguishes is «loaded» from «empty».
CORPUS_DOCUMENTS = 26


def _chunk(title: str, *, source: str = "BOE", distance: float = 0.21) -> RetrievedChunk:
    return RetrievedChunk(
        content=f"Texto de {title}.",
        source=source,
        title=title,
        url="https://www.boe.es/eli/es/rd/2024/06/04/517",
        doc_type="REGULATION",
        vintage="2024-06-04",
        distance=distance,
    )


class _Row:
    def __init__(self, hits: int, reset_seconds: int) -> None:
        self.hits = hits
        self.reset_seconds = reset_seconds


class _Rows:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows


class _Result:
    def __init__(self, row: Any, rows: list[Any] | None = None) -> None:
        self._row = row
        self._rows = rows or []

    def one(self) -> Any:
        return self._row

    def scalar_one_or_none(self) -> Any:
        return self._row

    def scalars(self) -> _Rows:
        """`public_rules()` reads ORM rows this way. Empty is the right answer for a
        double: what these two tests assert is the STATEMENTS, not the catalogue."""
        return _Rows(self._rows)


class _Counter:
    """The traffic light and the corpus count, in memory, counting for real.

    It plays the session AND the factory, because that is the shape `hit_limit`
    accepts: anything that is not an `AsyncSession` is called to open one. Copied in
    shape from `test_public_zones_cache._Counter` on purpose — the two routes have the
    same three-step order, and two different doubles for one mechanism would be two
    ways of being wrong about it.

    `counts[bucket]` moves ONLY when the route really asks, which is the assertion the
    ordering rests on.
    """

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        #: Every statement it was handed, so a test can assert that the tenant context
        #: was cleared — which is a `SELECT set_config(...)` and nothing else.
        self.statements: list[str] = []

    def start_full(self, prefix: str, limit: int) -> None:
        """Leave a bucket already at its cap, so the next hit is over it."""
        self.counts[prefix] = limit

    def __call__(self) -> _Counter:
        return self

    async def __aenter__(self) -> _Counter:
        return self

    async def __aexit__(self, *a: Any) -> bool:
        return False

    async def execute(self, statement: Any, params: dict | None = None) -> _Result:
        self.statements.append(str(statement))
        if params and "b" in params:
            bucket = params["b"]
            self.counts[bucket] = self.counts.get(bucket, 0) + 1
            return _Result(_Row(self.counts[bucket], int(params["v"])))
        return _Result(CORPUS_DOCUMENTS)

    async def commit(self) -> None:
        return None


@pytest.fixture
def counter() -> _Counter:
    return _Counter()


@pytest.fixture(autouse=True)
def empty_cache():
    """The cache is a module global, so a test that inherits one depends on the order
    the suite runs in — `zone_cache.clear`'s written reason."""
    public_regulation._QUERIES.clear()
    yield
    public_regulation._QUERIES.clear()


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The embedding provider as a double, recording every question it was asked.

    The LIST is the measurement: its length is how many billed calls the route made,
    which is what the cache and the two caps are about. It is installed over the name
    the route imported, not over `retrieval.retrieve` — patching the definition would
    leave the route holding its own reference and every assertion here would be about
    a function nobody calls.
    """
    asked: list[str] = []

    async def _retrieve(session, query, **kwargs):
        asked.append(query)
        assert kwargs["tenant_id"] is None, (
            "the public search charged the embedding to a tenant. There is no tenant "
            "here; see ADR-056 and `retrieve`'s own docstring."
        )
        return [
            _chunk("Real Decreto 517/2024"),
            _chunk("Reglamento (UE) 2019/947", source="UE", distance=0.24),
        ][: kwargs.get("limit", 6)]

    monkeypatch.setattr(public_regulation, "retrieve", _retrieve)
    return asked


@pytest.fixture
def ask(counter: _Counter):
    """Drive the real ASGI stack with the counting double as the session."""

    async def _ask(path: str) -> httpx2.Response:
        async def _session():
            yield counter

        app.dependency_overrides[deps.get_session] = _session
        try:
            async with _RealClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://pruebas"
            ) as client:
                return await client.get(path)
        finally:
            app.dependency_overrides.clear()

    return _ask


def offences(text: str) -> list[str]:
    folded = fold(text)
    return [m.group(0) for shape in PERMISSION_SHAPES for m in re.finditer(shape, folded)]


class TestTheCacheComesFirst:
    async def test_a_repeated_question_never_reaches_the_provider(self, ask, provider) -> None:
        first = await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        again = await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        assert first.status_code == 200 and again.status_code == 200
        assert len(provider) == 1, "an identical question was embedded twice"
        assert first.json()["passages"] == again.json()["passages"]

    @pytest.mark.parametrize(
        "second",
        [
            # Capitals.
            "VUELO+NOCTURNO",
            # The Spanish question marks, both of them. This is the MEASURED case.
            "%C2%BFvuelo+nocturno%3F",
            # An accent the caller did not mean, and one the caller did.
            "v%C3%BAelo+nocturno",
            "vuelo+noct%C3%BArno",
            # Markdown emphasis, which is what `fold` strips and why: the bench sees
            # «**cinco días**» for «cinco días», so the characters go WITHOUT a space
            # in their place. `**vuelo** nocturno` therefore folds to the same words —
            # `vuelo___nocturno` would NOT, and that is correct rather than a gap: it
            # is one token in any reading.
            "**vuelo**+nocturno",
            # Trailing whitespace and a full stop.
            "vuelo+nocturno.++",
        ],
    )
    async def test_the_same_question_written_differently_is_ONE_entry(
        self, ask, provider, second: str
    ) -> None:
        """Accents, capitals, emphasis and punctuation are folded out of the KEY.

        The punctuation case is here because it was MEASURED, not foreseen:
        `test_public_regulation_corpus.py` caught «¿cómo se registra…?» and its
        unpunctuated form paying for two embeddings, because NFD strips the accent off
        `ó` and leaves the `¿` alone. See `_PUNCTUATION`.
        """
        await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        await ask(f"/v1/public/regulation/search?q={second}")
        assert len(provider) == 1, f"«{second}» was billed as a different question"

    async def test_a_different_LIMIT_is_a_different_entry(self, ask, provider) -> None:
        """Because the answer is a different length, not a truncation of the same one.

        `_recortar` applies the two-per-document cap over the whole ranking, so asking
        for six and taking three is not the same three as asking for three. Serving the
        first three of a cached six would be a cache that quietly answers a question
        nobody asked.
        """
        await ask("/v1/public/regulation/search?q=vuelo+nocturno&limit=2")
        await ask("/v1/public/regulation/search?q=vuelo+nocturno&limit=6")
        assert len(provider) == 2


class TestTheBucketCountsProviderCallsAndNotRequests:
    async def test_a_hit_spends_nothing_from_either_window(self, ask, counter, provider) -> None:
        """The assertion the three-step order exists to make true.

        Move the traffic light in front of the cache lookup and this goes red: the
        second request would spend a place in both windows for work that never left
        the process.
        """
        await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        after_first = dict(counter.counts)
        assert after_first[REGULATION_SEARCH_PER_MINUTE.prefix] == 1
        assert after_first[REGULATION_SEARCH_PER_HOUR.prefix] == 1

        await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        assert counter.counts == after_first, "a cache hit spent a place in the bucket"

    async def test_both_windows_are_counted_on_a_miss(self, ask, counter, provider) -> None:
        await ask("/v1/public/regulation/search?q=uno")
        await ask("/v1/public/regulation/search?q=dos")
        assert counter.counts[REGULATION_SEARCH_PER_MINUTE.prefix] == 2
        assert counter.counts[REGULATION_SEARCH_PER_HOUR.prefix] == 2

    async def test_the_bucket_is_GLOBAL_and_carries_no_suffix(self, ask, counter, provider) -> None:
        """One bucket for everybody, because there is nothing else this route can see.

        Not the IP (the API does not see it, ADR-055), not an identity (an MCP caller
        has none by definition), not the question (the cache already bounds one
        question to one call per TTL; what a per-question bucket would not bound is the
        attack, which consists of varying the question). A suffix here would be a
        bucket per something, and the something would be attacker-chosen.
        """
        await ask("/v1/public/regulation/search?q=uno")
        assert set(counter.counts) == {
            REGULATION_SEARCH_PER_MINUTE.prefix,
            REGULATION_SEARCH_PER_HOUR.prefix,
        }


class TestPastTheCapItDegrades:
    async def test_a_spent_minute_window_answers_200_and_not_429(
        self, ask, counter, provider
    ) -> None:
        counter.start_full(REGULATION_SEARCH_PER_MINUTE.prefix, REGULATION_SEARCH_PER_MINUTE.limit)
        response = await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        assert response.status_code == 200, "a public tool was cut instead of degraded"
        assert response.headers["Retry-After"]
        body = response.json()
        assert body["available"] is False
        assert body["passages"] == []
        assert body["disclaimer"]
        assert provider == [], "the provider was called past the cap"

    async def test_the_hour_window_degrades_too(self, ask, counter, provider) -> None:
        counter.start_full(REGULATION_SEARCH_PER_HOUR.prefix, REGULATION_SEARCH_PER_HOUR.limit)
        response = await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        assert response.status_code == 200
        assert response.json()["available"] is False

    async def test_a_KNOWN_answer_is_served_stale_rather_than_withheld(
        self, ask, counter, provider, monkeypatch
    ) -> None:
        """Real passages with their real dates beat `available: false`.

        The entry has to be STALE and not fresh for this to be the degradation path
        rather than an ordinary hit, so the clock is moved past the TTL and left inside
        the stale window.
        """
        await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        assert len(provider) == 1

        aged = [entry.stored_at for entry in public_regulation._QUERIES._entries.values()]
        monkeypatch.setattr(
            public_regulation.time,
            "monotonic",
            lambda: aged[0] + public_regulation.TTL_SECONDS + 1,
        )
        counter.start_full(REGULATION_SEARCH_PER_MINUTE.prefix, REGULATION_SEARCH_PER_MINUTE.limit)

        response = await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        assert response.status_code == 200
        body = response.json()
        assert body["available"] is True, "the last known answer was withheld"
        assert [p["title"] for p in body["passages"]] == [
            "Real Decreto 517/2024",
            "Reglamento (UE) 2019/947",
        ]
        # Real dates on real passages, which is what makes a stale answer worth more
        # than `available: false`.
        assert all(p["vintage"] for p in body["passages"])
        assert response.headers["Retry-After"]
        assert len(provider) == 1, "the provider was called past the cap"


class TestUnavailableAndEmptyAreDifferentAnswers:
    async def test_a_provider_failure_is_unavailable_and_never_an_empty_list(
        self, ask, monkeypatch
    ) -> None:
        async def _boom(*a: Any, **k: Any):
            raise RuntimeError("el proveedor no contesta")

        monkeypatch.setattr(public_regulation, "retrieve", _boom)
        response = await ask("/v1/public/regulation/search?q=vuelo+nocturno")
        assert response.status_code == 200
        body = response.json()
        assert body["available"] is False
        assert body["passages"] == []

    async def test_no_matches_is_available_TRUE_with_an_empty_list(self, ask, monkeypatch) -> None:
        """«We asked and found nothing» is not «we could not ask».

        This is the half a caller acts on, and the two are one boolean apart.
        """

        async def _nothing(*a: Any, **k: Any):
            return []

        monkeypatch.setattr(public_regulation, "retrieve", _nothing)
        body = (await ask("/v1/public/regulation/search?q=pan+de+masa+madre")).json()
        assert body["available"] is True
        assert body["passages"] == []
        assert body["corpus_documents"] == CORPUS_DOCUMENTS


class TestTheQuestionIsBounded:
    @pytest.mark.parametrize(
        ("query", "status"),
        [("", 422), ("a", 422), ("x" * 501, 422), ("de+noche", 200)],
    )
    async def test_a_question_outside_the_bounds_is_a_422_and_not_a_call(
        self, ask, provider, query: str, status: int
    ) -> None:
        """Refused by FastAPI, naming the field, before anything is embedded.

        `MAX_QUERY_CHARS` is the only thing between the two caps and a caller sending a
        novel per call: the embedding is billed per token, so length IS cost. And a 422
        naming `q` is more use to a program than a Spanish sentence would be, which is
        why these two routes add nothing to `refusals.py`.
        """
        response = await ask(f"/v1/public/regulation/search?q={query}")
        assert response.status_code == status
        if status == 422:
            assert provider == []

    @pytest.mark.parametrize("limit", [0, 11, 100])
    async def test_a_limit_outside_the_bounds_is_refused(self, ask, provider, limit: int) -> None:
        response = await ask(f"/v1/public/regulation/search?q=noche&limit={limit}")
        assert response.status_code == 422
        assert provider == []


class TestTheRulesAreReadWithTheTenantContextCLEARED:
    async def test_the_route_sets_the_tenant_to_empty_before_selecting(self, counter) -> None:
        """The one thing on these two routes that could leak, and it is one line.

        `permit_rules`' read policy is `USING (tenant_id IS NULL OR tenant_id =
        app_current_tenant())`. Connections are pooled, so on one whose last user was a
        studio, `app.tenant_id` is still set — and NOT clearing it would serve that
        studio's private house rules to an anonymous caller, silently and only
        sometimes. `set_tenant_context(session, "")` is what closes it, and
        `app_current_tenant()` is `nullif(current_setting(...), '')`, so the empty
        string really is NULL.

        Asserted against the STATEMENTS the session was handed, because that is the
        only observable: the clearing has no return value and no effect a double can
        see.
        """
        await public_regulation.public_rules(counter)
        assert any("set_config('app.tenant_id'" in s for s in counter.statements), (
            "the public rule catalogue was read WITHOUT clearing the tenant context; a "
            "pooled connection would hand out another studio's own rules"
        )

    async def test_the_query_asks_for_the_global_rows_EXPLICITLY(self, counter) -> None:
        """`tenant_id IS NULL` written out, not left to RLS alone.

        Belt and braces on purpose, and the braces are the cheap half: if the policy
        were ever loosened, the route would still only read the catalogue. Same
        discipline as `routes/public_rules.py`'s own statement.
        """
        await public_regulation.public_rules(counter)
        selects = [s for s in counter.statements if "FROM permit_rules" in s]
        assert selects, "no statement read permit_rules"
        assert any("tenant_id IS NULL" in s for s in selects)


class TestNoAnswerGrantsPermission:
    async def test_the_search_answer_carries_the_sentence_and_no_permission_shape(
        self, ask, provider
    ) -> None:
        response = await ask("/v1/public/regulation/search?q=puedo+volar+de+noche")
        body = response.json()
        assert body["disclaimer"]
        assert body["checked_at"]
        hits = offences(response.text)
        assert not hits, f"the public search answered with a shape of permission: {hits}"

    @pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
    def test_our_own_prose_on_these_routes_is_clean(self) -> None:
        """The disclaimer and the three `not_covered` entries, one by one.

        `test_no_promises.py` already sweeps this module's literals; what this adds is
        the failure MESSAGE — it names the constant instead of the file, which is what
        somebody fixing it needs.
        """
        for name, text in [
            ("DISCLAIMER", public_regulation.DISCLAIMER),
            *[(f"NOT_COVERED[{i}]", t) for i, t in enumerate(public_regulation.NOT_COVERED)],
        ]:
            assert not offences(text), f"{name} contains a shape of permission"
