# SPDX-License-Identifier: AGPL-3.0-or-later
"""What answers without a credential — issue #87, and the list IS the document.

The API stopped being unreachable the day it got its own hostname
(`api.lowlevel.now`, `infra/kustomize/overlays/stg/httproute-api.yaml`). Until
then the forwarding done by the web was, in the issue's own words, *"lo único que
hoy impide que la API esté en internet"*: every route was behind Astro, and a
route that forgot its guard was still only reachable by a process of ours. Now a
route with no guard is a route on the internet, so «which ones have no guard» has
to be an enumerated decision rather than a property somebody re-derives by
reading twenty-eight route modules.

That is what `PUBLIC_WITH_REASON` is: every path under `/v1` that answers without
`current_principal`, with the reason it is allowed to. A new unauthenticated route
lands outside it and this file goes red — which is the acceptance box the issue
words as *"ningún endpoint queda accesible sin querer"*. The list may grow, but
only through a line somebody wrote a reason on.

## What is NOT checked here, said so nobody assumes it

That the routes in the list are *safe*. `/v1/public/spots` answers without a
session and that is the product (the community map); what this file asserts is
that its being public is written down, not that it leaks nothing. Isolation is
`test_tenant_isolation.py`'s and `test_community_isolation.py`'s job.

## The 401 and the CORS assertion are driven through the real ASGI stack

Both need no database — `current_principal` refuses a missing `Authorization`
before it touches the session — and both are asserted rather than described
because they are what a phone actually meets:

  * **401 and not 302**, which is the issue's fourth acceptance box: a redirect to
    a login page is the web's answer, and reading it as "the route exists" is the
    mistake it says already fooled us once. The API answers RFC 7807 with 401 and
    no `Location`.
  * **No CORS. None.** Not an omission: a native app has no origin and no
    preflight, and the web calls the API from the server, so `Access-Control-*`
    would only ever serve a browser on another origin — which is a decision with
    its own conversation (the issue's *"CORS de verdad"*), not a side effect of
    publishing a hostname. `docs/MOBILE.md` measured `OPTIONS /v1/tenant` → 405
    `allow: GET`; this pins it so that adding `CORSMiddleware` cannot happen
    quietly.

## The walk, and why it carries its own probe

**FastAPI 0.141 includes routers LAZILY.** `app.routes` holds 39
`_IncludedRouter` objects and exactly ONE `APIRoute` (`/healthz`), so the obvious
loop —`[r for r in app.routes if isinstance(r, APIRoute)]`— finds one route and
every assertion below it passes by being empty. That is the vacuity of #196 with
a new cause, so the walk is flattened through `effective_route_contexts()` (which
resolves the `/v1` prefix and merges the include's own dependencies) and
`test_the_walk_is_not_vacuous` pins BOTH halves: that the flattened walk finds the
whole API, and that the naive one does not — so the day this seam changes, the
failure is a red test naming it rather than a green suite guarding nothing.
"""

from __future__ import annotations

import importlib.util

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, APIWebSocketRoute, _IncludedRouter
from fastapi.testclient import TestClient

from aerset_api.auth import CurrentPrincipal
from aerset_api.contract import CONTRACT_PREFIX
from aerset_api.main import app

#: A floor, not a count. The exact number moves with every feature and a test that
#: pinned it would be edited without being read; what it has to catch is a walk
#: that stopped finding routes. Measured 2026-09-09: 262 method/path pairs.
AT_LEAST_THIS_MANY_ROUTES = 200

#: Every path under `/v1` that answers with NO `current_principal`, and why.
#:
#: Keyed by `"METHOD /path"` because the method matters: `GET /v1/public/contacto`
#: serves the form's own rate limit and `POST` sends a message, and the day one of
#: the two grows a guard the other must not inherit the exemption silently.
PUBLIC_WITH_REASON: dict[str, str] = {
    # ---- The third-party briefing (#585). No studio session opens it and it is
    # not anonymous either: its door is `auth.api_key_principal`, which demands a
    # studio's `aek_` key with the `drones:read` scope, sets that studio's tenant
    # context and applies the per-key pace. `current_principal` is absent on
    # purpose — it refuses an `aek_` by shape.
    "GET /v1/drones/briefing": (
        "Opened ONLY by a studio's read-only API key (`Bearer aek_…`, scope drones:read) "
        "through `auth.api_key_principal`; with no key or a revoked one it is a 401. "
        "Counted against the studio's monthly cap and 10/min per key."
    ),
    # ---- The two signed callbacks. Not clients of ours: foreign servers that
    # have to come IN, authenticated by a signature over the body and not by a
    # session. They are the two `Exact` paths of `httproute-webhook.yaml` and the
    # two `notPaths` of the #237 layer-C policy.
    "POST /v1/billing/webhook": (
        "Stripe. Verified against STRIPE_WEBHOOK_SECRET before the body is read, and an "
        "empty secret rejects every event. It is also the ONLY path that can write a plan: "
        "the app role has no UPDATE on the billing columns and only "
        "app_apply_subscription() does."
    ),
    "POST /v1/meta/data-deletion": (
        "Meta's data-deletion callback (#228). HMAC of the `signed_request` against "
        "META_CLIENT_SECRET; with no secret in the pod it answers 404, so the route can "
        "exist before the Meta app does."
    ),
    # ---- The pricing page's two figures. No session because the answer is the
    # same for everybody who has not signed up yet.
    "GET /v1/billing/plans": (
        "The buyable plans, read from Stripe and cached for CATALOG_TTL. Nobody is logged "
        "in on the pricing page, and printing the code's own tariff table instead is how a "
        "page keeps advertising 39 € after somebody repriced Pro."
    ),
    "GET /v1/billing/founders": (
        "The founders' offer counter (`times_redeemed`), cached. Fails towards «active with "
        "no number» rather than towards an invented figure."
    ),
    # ---- The public map. This one calls a THIRD PARTY, which is why it is the
    # only entry of this list that grew a cap of its own (carril D1, #261).
    "GET /v1/geo/public/zones": (
        "ENAIRE's UAS zones for a bounding box, painted by the PUBLIC map, which has no "
        "session by definition. Deliberately carries no principal — the refusal for too "
        "wide an area is written in DEFAULT_LOCALE for exactly that reason. It WAS a call "
        "to enaire.es per request with no rate limit, the one entry of this list whose "
        "exposure on a public hostname changed something; since 2026-09-11 it answers a "
        "repeated viewport out of `zone_cache.py` and the calls that do go out are capped "
        "by ZONES_ENAIRE_PER_MINUTE and ZONES_ENAIRE_PER_HOUR, which DEGRADE rather than cut. Open with "
        "no session it stays, and that is still the product: the map is painted for "
        "people who have not signed up."
    ),
    # ---- The phone's own four (#261, carriles B and C1). They are NOT under
    # `/v1/public/*` and that is deliberate: what they handle IS a credential,
    # and the public surface is the one that handles none. They answer with no
    # session because a phone that has to link does not have one yet, and a phone
    # whose access has expired cannot present one.
    "POST /v1/link/challenge": (
        "The App Attest nonce for a link code (carril C1). Public BY CONSTRUCTION and not "
        "by omission: the challenge PRECEDES the credential — it is the first of the three "
        "calls a phone makes, and the pair it is going to be handed does not exist yet, so "
        "there is nothing it could present. Same shape as the exchange behind it: the "
        "credential IS the code in the body, it refuses the same four ways with the same "
        "sentence (`device_link.code_refused`, §1.2 — whoever tries codes at random must "
        "not learn which ones ever existed) and it carries two caps of its own, "
        "LINK_CHALLENGE_PER_CODE and LINK_CHALLENGE_GLOBAL, so a flood of challenges cannot "
        "eat the redemption's allowance. What it hands back is a random string that OPENS "
        "NOTHING: the only thing anybody can do with a nonce is ask Apple to attest a "
        "Secure Enclave key against it, which is precisely what we asked the phone for."
    ),
    "POST /v1/link/exchange": (
        "A one-time link code, once, for an (access, refresh) pair. The credential IS "
        "the code in the body: there is no session, no IP this API can see and no studio "
        "to charge, which is why it carries two caps of its own — LINK_EXCHANGE_PER_CODE "
        "and LINK_EXCHANGE_GLOBAL, measured on 2026-09-13 and both cutting. Redemption clears the "
        "code, so a second attempt on the same one is either a retry or a photograph of "
        "the QR."
    ),
    "POST /v1/auth/refresh": (
        "Rotation of a device credential (carril B3). The refresh token in the body is "
        "the credential; a refusal is counted against carril A2's FAILED_BEARER buckets, "
        "which is the same event `auth.py` counts for a refused bearer. A refresh that "
        "comes back after being spent revokes the whole family."
    ),
    "POST /v1/auth/revoke": (
        "RFC 7009. The client hands over the token it holds — access or refresh — and is "
        "told nothing: 200 either way, because telling «that token does not exist» apart "
        "from «revoked» is an oracle. A session would be a credential the phone may no "
        "longer have."
    ),
    # ---- `/v1/public/*` — what the web renders for people who are not signed in.
    "GET /v1/public/contacto": (
        "The contact form's own policy, including `limite_ip_hora`. It is SERVED and not "
        "mirrored on purpose: an .astro cannot import Python, so the page asks for the "
        "number instead of copying it (`rate_limits.MIRRORS` may only shrink)."
    ),
    "POST /v1/public/contacto": (
        "The message. Limited by IP in the WEB, which is the only side that sees the "
        "caller's IP, plus a global daily cap here (CONTACT_GLOBAL)."
    ),
    "POST /v1/public/contacto/validar": (
        "Field validation for the same form, so the page does not have to re-implement the "
        "rules it is going to be judged by."
    ),
    "GET /v1/public/portfolio": (
        "A tenant's public portfolio, `/p/<slug>` and every custom domain. Being readable "
        "with no session is the product."
    ),
    "GET /v1/public/portfolio/piece": "One piece of that portfolio, same reason.",
    "GET /v1/public/lightwake-brief/{code}": (
        "The brief of «Pensar ideas en Lightwake» (#615), redeemed by Lightwake's SERVER. The "
        "credential IS the code in the path: 256 bits, stored hashed, 30 minutes, every way of "
        "not resolving answers the same 404 — LIGHTWAKE_BRIEF_PER_CODE counts it against the "
        "hash of the code."
    ),
    "GET /v1/public/replay/{token}": (
        "A shared flight replay (#248). The credential IS the token in the path: there is "
        "no session, no IP this API can see and no studio to charge, which is why it is the "
        "one public route with a limit of its own — PUBLIC_REPLAY_PER_TOKEN, because each "
        "call decompresses a blob."
    ),
    "GET /v1/public/replay/{token}/photos/{photo_id}": (
        "A photo of that replay, reachable only through the same token."
    ),
    "GET /v1/public/replay/{token}/media/{media_id}/thumb": (
        "The thumbnail of a card's file matched to that flight (0155), only through the "
        "same token and only when it was minted with the photos — its own bucket, "
        "PUBLIC_REPLAY_MEDIA_PER_TOKEN, because a flight can carry hundreds."
    ),
    "GET /v1/public/spots": "Pins of the community map. Community data has no tenant_id.",
    "GET /v1/public/spots/search": "«Where can I fly near here» — the map's search.",
    "GET /v1/public/spots/map": (
        "The community map's COMPACT pins (issue #299): slug, name, point and verdict, "
        "up to `MAP_CEILING`. The same published community data as `/public/spots`, "
        "without the card's fields."
    ),
    "GET /v1/public/spots/{slug}/panel": (
        "One spot's sheet — what you see on tapping a pin of the public map, so there is no "
        "session by construction. Takes the map's `locale` as a query parameter for the same "
        "reason: the panel and the form must not print one vocabulary two ways."
    ),
    "GET /v1/public/rules": (
        "The GLOBAL permit catalogue, cached five minutes (wave 83). `tenant_id IS NULL` is "
        "in the WHERE and not left to RLS: a tenant's own rules are its compliance work, "
        "sometimes bought with its plan. Public on purpose — the sourced catalogue is what "
        "an assistant can quote with our name on it, and it had no public address at all."
    ),
    "GET /v1/public/rules.json": (
        "The SAME answer at the address a dataset consumer guesses, because a redirect "
        "breaks the one client that matters here (a `fetch` in a tool that does not follow "
        "one). Its licence and its advisory notice travel in the body."
    ),
    "GET /v1/public/spots/authors/{handle}": (
        "A community author's public profile, by handle. The handle is a separate frontier "
        "from the org slug on purpose (anti-impersonation, `spots.py`)."
    ),
    "GET /v1/public/spots/photos/{photo_id}": "A community photo of a spot.",
    "GET /v1/public/spots/vocabulary": "The map's labels and filters. Static reference data.",
    # ---- The two the MCP server calls. `search` is the ONLY public route that
    # spends money per call on the AI provider, which is why it carries caps
    # (`REGULATION_SEARCH_PER_MINUTE`/`_PER_HOUR`) and a cache of its own.
    "GET /v1/public/regulation/search": (
        "Passages of the regulatory corpus for a question, with each document's source "
        "and vintage. Public because it is the whole point of ADR-056: an agent asked "
        "about drones in Spain has to be able to reach what we know, and a corpus behind "
        "a session is a corpus no assistant can cite. RETRIEVAL ONLY — no language model "
        "is ever called for an anonymous caller, so nothing on this path is a sentence we "
        "wrote about somebody's case. The embedding of the question IS billed, and that "
        "is what the cache and the two caps are for; they degrade and never cut."
    ),
    "GET /v1/public/regulation/requirements": (
        "The permit engine over a point, a date and an aircraft, with the GLOBAL rule "
        "catalogue only. Public for the same reason as the catalogue itself, and safe for "
        "a sharper one: the engine is pure, and what it reads here is `tenant_id IS NULL` "
        "rows with the tenant context cleared EXPLICITLY — see `public_rules()`, because "
        "on a pooled connection not clearing it would serve one studio's own house rules "
        "to an anonymous caller. It spends the MAP's ENAIRE caps, since the zone lookup "
        "is a call to the same servAIS."
    ),
    "GET /v1/public/stats": (
        "The «cifras vivas» of the front page, cached for five minutes. Aggregates, never a "
        "tenant's row."
    ),
    "GET /v1/public/waitlist": "The waiting list's policy, same shape as the contact form's.",
    "POST /v1/public/waitlist": (
        "Signing up. Bounded by the TOKEN and by WAITLIST_GLOBAL, and it CUTS rather than "
        "degrading: on the other side there is mail leaving with our domain towards "
        "somebody who did not ask for it."
    ),
    "POST /v1/public/waitlist/confirm": (
        "Confirming the address. Whoever holds the token is whoever received the mail; a "
        "session would be a second account nobody has yet."
    ),
    "POST /v1/public/waitlist/unsubscribe": (
        "Leaving. Asking for a session to stop receiving mail is how a product keeps sending it."
    ),
    "POST /v1/public/waitlist/survey": "The pre-beta survey, answered from the same token.",
    "GET /v1/studio/shoots": (
        "Opened ONLY by a studio's API key with the matching `read:*` scope, through `auth.api_key_principal`; the edition's `api_rest` capability and a per-key pace apply on every request. 401 with no key."
    ),
    "GET /v1/studio/shoots/{shoot_id}": (
        "Opened ONLY by a studio's API key with the matching `read:*` scope, through `auth.api_key_principal`; the edition's `api_rest` capability and a per-key pace apply on every request. 401 with no key."
    ),
    "GET /v1/studio/shoots/{shoot_id}/viability": (
        "Opened ONLY by a studio's API key with the matching `read:*` scope, through `auth.api_key_principal`; the edition's `api_rest` capability and a per-key pace apply on every request. 401 with no key."
    ),
    "POST /v1/studio/shoots/draft": (
        "Opened ONLY by a studio's API key with the matching `read:*` scope, through `auth.api_key_principal`; the edition's `api_rest` capability and a per-key pace apply on every request. 401 with no key."
    ),
    "GET /v1/studio/flights": (
        "Opened ONLY by a studio's API key with the matching `read:*` scope, through `auth.api_key_principal`; the edition's `api_rest` capability and a per-key pace apply on every request. 401 with no key."
    ),
    "GET /v1/studio/fleet": (
        "Opened ONLY by a studio's API key with the matching `read:*` scope, through `auth.api_key_principal`; the edition's `api_rest` capability and a per-key pace apply on every request. 401 with no key."
    ),
    "GET /v1/studio/expirations": (
        "Opened ONLY by a studio's API key with the matching `read:*` scope, through `auth.api_key_principal`; the edition's `api_rest` capability and a per-key pace apply on every request. 401 with no key."
    ),
    "GET /v1/studio-mcp/shoots": (
        "Opened ONLY by a studio's API key with scope `mcp:studio`, through `auth.api_key_principal`; `studio_mcp` capability and per-key pace on every request. 401 with no key."
    ),
    "GET /v1/studio-mcp/shoots/{shoot_id}": (
        "Opened ONLY by a studio's API key with scope `mcp:studio`, through `auth.api_key_principal`; `studio_mcp` capability and per-key pace on every request. 401 with no key."
    ),
    "GET /v1/studio-mcp/shoots/{shoot_id}/viability": (
        "Opened ONLY by a studio's API key with scope `mcp:studio`, through `auth.api_key_principal`; `studio_mcp` capability and per-key pace on every request. 401 with no key."
    ),
    "GET /v1/studio-mcp/fleet": (
        "Opened ONLY by a studio's API key with scope `mcp:studio`, through `auth.api_key_principal`; `studio_mcp` capability and per-key pace on every request. 401 with no key."
    ),
    "POST /v1/studio-mcp/shoots/draft": (
        "Opened ONLY by a studio's API key with scope `mcp:studio`, through `auth.api_key_principal`; `studio_mcp` capability and per-key pace on every request. 401 with no key."
    ),
    "POST /v1/studio/webhooks": (
        "Opened ONLY by a studio's API key with scope `webhooks:manage`, through `auth.api_key_principal`; `api_rest` capability and per-key pace on every request. 401 with no key."
    ),
    "GET /v1/studio/webhooks": (
        "Opened ONLY by a studio's API key with scope `webhooks:manage`, through `auth.api_key_principal`; `api_rest` capability and per-key pace on every request. 401 with no key."
    ),
    "GET /v1/studio/webhooks/{endpoint_id}": (
        "Opened ONLY by a studio's API key with scope `webhooks:manage`, through `auth.api_key_principal`; `api_rest` capability and per-key pace on every request. 401 with no key."
    ),
    "PATCH /v1/studio/webhooks/{endpoint_id}": (
        "Opened ONLY by a studio's API key with scope `webhooks:manage`, through `auth.api_key_principal`; `api_rest` capability and per-key pace on every request. 401 with no key."
    ),
    "DELETE /v1/studio/webhooks/{endpoint_id}": (
        "Opened ONLY by a studio's API key with scope `webhooks:manage`, through `auth.api_key_principal`; `api_rest` capability and per-key pace on every request. 401 with no key."
    ),
    "POST /v1/studio/webhooks/{endpoint_id}/rotate-secret": (
        "Opened ONLY by a studio's API key with scope `webhooks:manage`, through `auth.api_key_principal`; `api_rest` capability and per-key pace on every request. 401 with no key."
    ),
    "POST /v1/studio/webhooks/{endpoint_id}/test": (
        "Opened ONLY by a studio's API key with scope `webhooks:manage`, through `auth.api_key_principal`; `api_rest` capability and per-key pace on every request. 401 with no key."
    ),
    "GET /v1/studio/webhooks/{endpoint_id}/deliveries": (
        "Opened ONLY by a studio's API key with scope `webhooks:manage`, through `auth.api_key_principal`; `api_rest` capability and per-key pace on every request. 401 with no key."
    ),
}


#: The WebSocket routes, which carry no HTTP dependency to inspect: they are
#: walked apart and each one says how it is authenticated instead.
WEBSOCKET_WITH_REASON = {
    "/v1/live/socket": (
        "«Rodando»'s live socket (ADR-059). The upgrade is anonymous on purpose — a "
        "browser cannot put a header on it — and the FIRST frame must be a 60-second "
        "ticket signed by the API (`POST /v1/shoots/{id}/live/socket`, which is behind "
        "the principal), or the socket closes with 4401."
    ),
}


def _websocket_paths(application: FastAPI) -> set[str]:
    found: set[str] = set()
    for route in application.routes:
        if isinstance(route, APIWebSocketRoute):
            found.add(route.path)
        elif isinstance(route, _IncludedRouter):
            for context in route.effective_route_contexts():
                if isinstance(context.original_route, APIWebSocketRoute):
                    found.add(context.starlette_route.path)
    return found


def test_every_websocket_route_says_how_it_authenticates() -> None:
    walked = _websocket_paths(app)
    assert walked, "the walk found no WebSocket route: it is no longer looking"
    assert walked == set(WEBSOCKET_WITH_REASON), (
        f"WebSocket routes {sorted(walked)} against WEBSOCKET_WITH_REASON "
        f"{sorted(WEBSOCKET_WITH_REASON)}: reconcile them"
    )


def _dependency_names(dependant) -> set[str]:
    """Every callable in the dependency tree of one route, by name.

    By name and not by identity because `require_role()` returns a closure that
    depends on `current_principal` through `CurrentPrincipal`, so what has to be
    found is the whole tree and not the top level.
    """
    names: set[str] = set()
    pending = list(dependant.dependencies)
    while pending:
        dependency = pending.pop()
        if dependency.call is not None:
            names.add(getattr(dependency.call, "__name__", str(dependency.call)))
        pending.extend(dependency.dependencies)
    return names


def _flattened(application: FastAPI) -> list[tuple[str, str, set[str]]]:
    """`(method, path, dependency names)` for every route the app really serves.

    `effective_route_contexts()` is what resolves an included router into real
    routes: it applies the `/v1` prefix and merges the dependencies declared on
    the `include_router()` call, which a walk over `include_context.included_router`
    would miss.
    """
    found: list[tuple[str, str, set[str]]] = []
    for route in application.routes:
        if isinstance(route, APIRoute):
            names = _dependency_names(route.dependant)
            found.extend((method, route.path, names) for method in sorted(route.methods))
        elif isinstance(route, _IncludedRouter):
            for context in route.effective_route_contexts():
                if isinstance(context.original_route, APIWebSocketRoute):
                    continue  # walked apart: WEBSOCKET_WITH_REASON
                names = _dependency_names(context.dependant)
                found.extend((method, context.path, names) for method in sorted(context.methods))
    return found


@pytest.fixture(scope="module")
def routes() -> list[tuple[str, str, set[str]]]:
    return _flattened(app)


# ── The walk itself, before anything is asserted with it ──────────────────────


def test_the_walk_is_not_vacuous(routes) -> None:
    """The probe. Without it every assertion below could be about nothing.

    The second half is the one that matters: it PINS the trap. `app.routes` holds
    lazy `_IncludedRouter` entries in FastAPI 0.141, so the naive walk finds one
    route (`/healthz`) and a suite built on it would be green with the whole API
    unexamined. If that ever stops being true, this line goes red and whoever
    reads it can delete the flattening instead of inheriting it.
    """
    assert len(routes) >= AT_LEAST_THIS_MANY_ROUTES, (
        f"the walk found {len(routes)} routes: it is no longer looking at the whole API"
    )
    naive = [r for r in app.routes if isinstance(r, APIRoute)]
    assert len(naive) < 10, (
        "`app.routes` now yields real APIRoutes: routers are no longer included lazily, so "
        "`_flattened()` can be simplified — check it still finds every route first"
    )
    assert any(path == f"{CONTRACT_PREFIX}/tenant" for _, path, _ in routes)


# ── 1. Nothing under /v1 is unauthenticated without a written reason ──────────


def test_every_v1_route_is_guarded_or_listed_with_a_reason(routes) -> None:
    """The acceptance box of #87: «ningún endpoint queda accesible sin querer».

    A route is guarded when `current_principal` is anywhere in its dependency
    tree. That is the right thing to look for and not a role dependency:
    `require_role()` builds on it, the rate limit lives INSIDE it, and it is where
    the RLS context is set — so a route that does not ask for it is a route that
    runs with no tenant bound, whatever else it asks for.
    """
    unlisted = [
        f"{method} {path}"
        for method, path, names in routes
        if path.startswith(f"{CONTRACT_PREFIX}/")
        and "current_principal" not in names
        and f"{method} {path}" not in PUBLIC_WITH_REASON
    ]
    assert not unlisted, (
        "these routes answer with no credential and are not in PUBLIC_WITH_REASON. If that "
        "is deliberate, add each one with the reason it is public — the list is the "
        "document that says what this API exposes on `api.lowlevel.now`: "
        f"{sorted(unlisted)}"
    )


def test_the_list_names_nothing_that_has_gone_away(routes) -> None:
    """The other direction, and it is not symmetry.

    An entry for a route that no longer exists, or for one that has since grown a
    guard, reads to the next person as a live exemption. That is the exact failure
    `httproute-webhook.yaml` and `rate_limits.py` both wrote down after a claim of
    completeness kept answering a question it had stopped covering.
    """
    live = {
        f"{method} {path}" for method, path, names in routes if "current_principal" not in names
    }
    stale = sorted(set(PUBLIC_WITH_REASON) - live)
    if importlib.util.find_spec("aerset_cloud") is None:
        # The billing routes are mounted by Cloud (ADR-065); the Community core has none.
        stale = [entry for entry in stale if " /v1/billing/" not in entry]
    assert not stale, (
        "PUBLIC_WITH_REASON exempts routes that are either gone or now guarded — delete the "
        f"lines: {stale}"
    )


def test_every_reason_is_a_reason(routes) -> None:
    """A list whose entries say «público» is a list that documents nothing."""
    thin = {path: reason for path, reason in PUBLIC_WITH_REASON.items() if len(reason.split()) < 6}
    assert not thin, f"these exemptions have no argument written on them: {sorted(thin)}"


def test_the_sweep_bites(routes) -> None:
    """The probe. A guard that cannot go red is documentation, not a guard (#196).

    A route added the ordinary way —a router with a `/v1` prefix, one endpoint
    with no dependency— has to come out of the walk classified as open. Built here
    rather than by editing the real app, and it exercises the SAME two things the
    sweep depends on: that an included router is flattened at all, and that a
    missing `current_principal` is what makes a route open.

    The second half is the mirror: the same route, with the real dependency,
    classifies as guarded. Without it this would pass with a classifier that
    called everything open.
    """
    from fastapi import APIRouter

    def _open_routes(application: FastAPI) -> set[str]:
        return {
            f"{method} {path}"
            for method, path, names in _flattened(application)
            if path.startswith(f"{CONTRACT_PREFIX}/") and "current_principal" not in names
        }

    forgotten = APIRouter()

    @forgotten.get("/secret-report")
    async def _forgotten() -> dict[str, str]:  # pragma: no cover — never called
        return {}

    leaky = FastAPI()
    leaky.include_router(forgotten, prefix=CONTRACT_PREFIX)
    assert _open_routes(leaky) == {f"GET {CONTRACT_PREFIX}/secret-report"}

    guarded = APIRouter()

    @guarded.get("/secret-report")
    async def _guarded(principal: CurrentPrincipal) -> dict[str, str]:  # pragma: no cover
        return {}

    tight = FastAPI()
    tight.include_router(guarded, prefix=CONTRACT_PREFIX)
    assert _open_routes(tight) == set()


def test_healthz_is_public_and_is_not_under_v1(routes) -> None:
    """The probe, which is published as its own prefix and is deliberately outside
    the contract (`include_in_schema=False`, pinned by `test_openapi_contract.py`).

    It is here so that the two things the stg route publishes —`/v1` and
    `/healthz`— are both named by a test, and so that `/healthz` growing a guard
    (which would make the cluster's readiness probe fail) is a red line here
    rather than a restart loop.
    """
    probe = [(method, names) for method, path, names in routes if path == "/healthz"]
    assert probe == [("GET", set())], probe


# ── 2. Through the real stack: the 401, and the absence of CORS ───────────────


@pytest.fixture(scope="module")
def client() -> TestClient:
    # No database is needed and none is touched: `current_principal` refuses a
    # request with no `Authorization` before it reaches its session dependency,
    # and `/healthz` returns a literal. Measured — the suite runs with Postgres
    # down.
    with TestClient(app) as testing_client:
        yield testing_client


def test_an_unauthenticated_request_is_a_401_and_not_a_redirect(client: TestClient) -> None:
    """The issue's fourth box: a 302 to the login page is not proof of anything.

    `/v1/tenant` is chosen because it is the first thing any client calls and
    because it is the plainest guarded route there is. What is asserted is the
    whole shape of the refusal: the status, that there is no `Location` to follow,
    and that the body is the RFC 7807 document every client of this API parses.
    """
    answer = client.get(f"{CONTRACT_PREFIX}/tenant")
    assert answer.status_code == 401, answer.text
    assert "location" not in answer.headers, (
        "the API answered a redirect: whoever is in front of it is answering for it"
    )
    assert answer.headers["content-type"].startswith("application/problem+json")
    assert answer.json()["status"] == 401


@pytest.mark.usefixtures("requires_database")
def test_a_bad_bearer_token_is_also_a_401(client: TestClient) -> None:
    """And the two credential families take the same door.

    An `aex_` that is not in the table and a session token that is not either both
    come out as 401 — the same answer, with no oracle telling invalid from revoked
    from expired apart (`_resolve_extension_token`). This asserts the status only;
    proving the message does not distinguish them lives in
    `test_extension_token_idle.py`.

    Unlike its neighbours this one DOES need the database: «not in the table» is a
    lookup, and with no database the lookup is a 500, not a 401 — measured on CI
    (2026-09-16), where it was the one red test of this file.
    """
    for token in ("aex_definitelynotatoken", "not-a-session-token"):
        answer = client.get(
            f"{CONTRACT_PREFIX}/tenant", headers={"Authorization": f"Bearer {token}"}
        )
        assert answer.status_code == 401, (token, answer.status_code, answer.text)


def test_the_api_enables_no_CORS_at_all(client: TestClient) -> None:
    """The reason for having no CORS survives the API having a hostname.

    A phone has no origin and sends no preflight; the web calls from the server.
    So `Access-Control-Allow-Origin` would only ever answer a browser on another
    origin, and there is none — while its presence would let any page on the
    internet spend a visitor's credential. `OPTIONS` answers 405 `allow: GET`,
    which is FastAPI with no CORS middleware, and that is what `docs/MOBILE.md`
    measured before the forty-line dev proxy was written.
    """
    origin = {"Origin": "https://not-ours.example"}
    for answer in (
        client.get("/healthz", headers=origin),
        client.get(f"{CONTRACT_PREFIX}/tenant", headers=origin),
        client.options(
            f"{CONTRACT_PREFIX}/tenant",
            headers={**origin, "Access-Control-Request-Method": "GET"},
        ),
    ):
        cors = [h for h in answer.headers if h.lower().startswith("access-control-")]
        assert not cors, (
            f"{answer.request.method} {answer.request.url.path} answered with {cors}: CORS is "
            "on. If a browser on another origin now calls this API, that is a decision for "
            "the ADR — with the origins enumerated, never a wildcard alongside credentials"
        )


def test_the_word_public_in_a_path_decides_nothing(routes) -> None:
    """The naming is a good convention and it is NOT the mechanism.

    Both directions are live today and both are asserted, because a future guard
    written as a path check —«everything under /v1/public is open, the rest is
    closed»— would be wrong on each of them:

      * `PUT /v1/tenant/public` says `public` and IS guarded: it is the OWNER
        editing what their portfolio shows.
      * `GET /v1/billing/plans` and `GET /v1/geo/public/zones` are open without
        living under the `/v1/public/` prefix at all.

    What decides is `current_principal` in the dependency tree, which is also
    where the RLS context and the rate limit are — so the guard cannot be moved to
    the router or to the edge without moving those two with it.
    """
    guarded_though_named_public = sorted(
        f"{method} {path}"
        for method, path, names in routes
        if "public" in path and "current_principal" in names
    )
    assert guarded_though_named_public, (
        "no route says `public` and is guarded any more. If the naming really does line up "
        "with the guard now, that is a coincidence and not a mechanism — check nothing has "
        "started reading the path before deleting this test"
    )

    open_outside_the_public_prefix = sorted(
        f"{method} {path}"
        for method, path, names in routes
        if path.startswith(f"{CONTRACT_PREFIX}/")
        and not path.startswith(f"{CONTRACT_PREFIX}/public/")
        and "current_principal" not in names
    )
    assert open_outside_the_public_prefix, (
        "every open route now lives under /v1/public/: say where that is enforced or delete "
        "this test — as written it would pass vacuously"
    )
    assert all(entry in PUBLIC_WITH_REASON for entry in open_outside_the_public_prefix), (
        open_outside_the_public_prefix
    )
