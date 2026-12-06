# SPDX-License-Identifier: AGPL-3.0-or-later
"""The versioned public contract of the API, in ONE place.

## Why this file exists

Issue #89, the foundation of the épica #84 (open the API to the internet so a
mobile app that is not our web can call it). The moment a client we do not ship
is installed on someone else's phone, **the API can no longer change whenever it
likes**: a stale version keeps calling for months. That obligation is what a
written, versioned contract answers, and the numbers that describe the contract
have to live somewhere a script and a test can both read without importing the
whole app.

## The two versions, and why they are NOT the same number

- **`CONTRACT_MAJOR` — the `/vN` in every route — is the BREAKING boundary.**
  It is the major version of the *contract*, not of the release. Removing a
  field, changing a field's type, renaming or removing a route, making an
  optional field required, or changing what a status code means is a breaking
  change and requires a **`/v2`** router mounted beside `/v1`, never an edit to
  `/v1`. Additive changes — a new endpoint, a new OPTIONAL field, a new enum
  value a client can ignore — stay inside `/v1`.

- **`CONTRACT_VERSION` is the contract's SemVer, and it is DISTINCT from the
  release version.** The release version carries a `-sha` suffix decided by the
  gitops pipeline (see the release-paths chapter of `CLAUDE.md`) and moves on
  every deploy; the contract version moves only when the *shape a client sees*
  moves — minor for an additive change, patch for a doc/description fix. Its
  MAJOR must equal `CONTRACT_MAJOR`, or the path says one thing (`/v1`, "stable,
  breaking changes get a new major") and `info.version` says another. This is a
  real inconsistency that shipped: `FastAPI(version="0.1.0")` declared a
  major of **0** — SemVer for "anything may change at any time" — over routes
  that already promised `/v1`. A contract published to external clients cannot
  advertise both at once, so the two are aligned here and a test keeps them so.

`test_openapi_contract.py` reads these and asserts `CONTRACT_VERSION`'s major
equals `CONTRACT_MAJOR` and that every documented path lives under
`/v{CONTRACT_MAJOR}/`. `scripts/gen_openapi.py` is the publication mechanism that
regenerates the OpenAPI document from the live app so the contract is never a
hand-maintained second copy that rots.
"""

from __future__ import annotations

#: The breaking boundary, spelled the way it appears in a route: `/v1`, `/v2`…
CONTRACT_MAJOR = 1

#: The path prefix every documented route must carry. Derived, never typed twice.
CONTRACT_PREFIX = f"/v{CONTRACT_MAJOR}"

#: SemVer of the contract. MAJOR is fixed to `CONTRACT_MAJOR`; bump MINOR on an
#: additive change to `/v1`, PATCH on a fix. This is NOT the release version.
#:
#: **1.1.0 on 2026-09-08, issues #242 and #243** — the black box. Six new
#: endpoints under `/v1/flights` (the import job's status and its confirmation,
#: the telemetry, the events, the photos and the pilot series' own deletion), a
#: new OPTIONAL `consent` form field on `POST /v1/flights/import`, a **202**
#: added beside its 200, and a third value in `FlightLogRef.source`. Every one of
#: those is additive by the rule above: a client that has never heard of them
#: keeps working, because a CSV import answers exactly the body it answered
#: before. Minor and not major, and the version moves in the same commit as the
#: routes rather than in an audit afterwards.
#:
#: **1.2.0 on 2026-09-09, issue #244** — the context of a flight. Two endpoints
#: under `/v1/flights/{id}`: `GET …/context`, which reads a stored crossing and
#: answers **404** when nobody has computed one, and `POST …/context/recompute`,
#: which computes it and stores it. Additive by the rule above: a client that has
#: never heard of either keeps working, and no existing body gains or loses a
#: field. **The 404 on the GET is part of the contract and not an accident** — it
#: is how a client tells «nobody has crossed this flight» from «we crossed it and
#: half of it could not be established», which is the distinction the whole feature
#: is about.
#:
#: **1.3.0 on 2026-09-09, issue #245** — the fleet panel. ONE endpoint,
#: `GET /v1/flights/stats`, which adds up a studio's whole logbook over a window and
#: answers `flight_stats.v1`. Additive by the rule above: a client that has never
#: heard of it keeps working, no existing body gains or loses a field, and the two
#: query parameters are both OPTIONAL with a documented default (365 days ending
#: today). **Three of its figures are `null` by construction and that is part of the
#: contract, not a bug to be fixed later**: no migration stores a flight's speed, so
#: `maxima.speed_kmh` and `averages.speed_kmh` are always absent, and
#: `totals.travelled_m` is partial with `coverage` as its denominator. A client must
#: read `coverage` before painting any of them — the route's header argues the whole
#: of it.
#:
#: **1.4.0 on 2026-09-09, issue #248** — sacar, compartir. SEVEN endpoints, all
#: additive, so a client that has never heard of them keeps working and no
#: existing body gains or loses a field:
#:
#:   - `GET /v1/flights/{id}/export.{csv|gpx|kml|geojson}` — one flight as a file.
#:     **The format is a path segment and that is part of the contract**: a client
#:     builds the address, and `…/export?format=gpx` would download as a file
#:     called `export`. An extension nobody serves is a keyed **422** and never a
#:     404, because the address is right and the format is not.
#:   - `POST /v1/flights/history-export` (**202**, the archive does not exist yet),
#:     `GET /v1/flights/history-export/{job_id}` and `…/{job_id}/archive.zip`.
#:     `download_url` is `null` until there is something behind it, which is what a
#:     client branches on rather than comparing status strings.
#:   - `POST /v1/flights/{id}/share` (**201**), `GET /v1/flights/{id}/shares`,
#:     `DELETE /v1/flights/{id}/share/{share_id}` (**204**).
#:   - `GET /v1/public/replay/{token}` — the ONE public address of this wave, with
#:     no session at all.
#:
#: **Two things about that public route are contract and not implementation.**
#: `token` is present on the create's answer and on NOTHING else, ever: the row
#: keeps only its hash, so a client that expected to re-read it would be a client
#: waiting for a field that cannot exist. And an expired, revoked or invented token
#: answers **404 and never 410** — a client must not be able to tell «this link
#: died» from «this link never was», because 410 confirms the flight exists.
#:
#: **What the public payload carries is a SUBSET of `replay.v1` and it is
#: deliberately narrower than the member's**: no pilot series unless the link says
#: so, no photos unless the link says so, and no name of a person and no serial
#: number under any flag. A client reading it must not assume the member's shape.
#:
#: **1.5.0 on 2026-09-09, issue #254** — the DJI upload asks for nothing. The
#: OPTIONAL `consent` form field that 1.1.0 added to `POST /v1/flights/import`
#: (and the one `POST /v1/flights/import/batch` carried) is GONE, and with it the
#: refusal `dji.consent_required` that a request without it used to receive. The
#: owner retired the consent; ADR-026's amendment 3 records the decision and the
#: risk he accepted with it, and the notice now lives in `/legal/privacidad`.
#:
#: **Minor and not major, and that is a reading of the rule rather than a
#: convenience.** Removing a field usually breaks a client; this one cannot,
#: because the field was optional and multipart parts nobody declares are
#: ignored — so a client that still sends `consent=true` gets exactly what it got
#: before (a 202 and a job id), and a client that never sent it stops being
#: refused. Nothing that used to succeed fails. What DOES change for a client
#: that branched on it is that `dji.consent_required` is no longer a code any
#: route can answer; a screen still matching on it simply never matches.
#:
#: **1.6.0 on 2026-09-09, issue #262 (waves 64c, 65a and 65c)** — three additive
#: changes to bodies that already existed, and NO new route:
#:
#:   - `OccurrenceOut.transitions` — who moved a report and when. It defaults to
#:     the empty list and **only `GET /v1/occurrences/{id}` fills it**, which is
#:     contract and not implementation: a client must read an empty array on a
#:     listing as «not served here» and never as «nothing has happened». It
#:     carries no free text, ever — the conclusion lives in `follow_up`, behind
#:     the projection of migration 0109.
#:   - `ShootDetailOut.zone_of_operation` — what is published over the AREAS of
#:     the shoot's location, in the shape `GET /v1/locations/{id}/assessment`
#:     already serves. Also detail-only, and `null` therefore means two things a
#:     client has to tell apart: «not asked» on a listing, and «the crossing
#:     could not be made» on the detail. **«Nothing is published» is neither of
#:     them**: that is the assessment's own `available` plus its empty lists, and
#:     a client that reads `null` as clear airspace is reading a permission this
#:     product never gives.
#:   - `POST /v1/spots/suggestions/{key}/dismiss` keeps its two fields and one of
#:     them changes VALUE: `dismissed` now comes back `true` on a field nothing
#:     has announced yet, because migration 0117 gives the silence a row of its
#:     own. No field appears or disappears, so a client keeps parsing it; what
#:     stops happening is the `false` that used to mean «there was nothing to
#:     write on», and `announced` goes on saying whether there was a notice.
#:
#: Minor and not major by the rule above: nothing that used to succeed fails, no
#: field was removed, no type moved, and every addition is one a client that has
#: never heard of it can ignore.
#:
#: **1.7.0 on 2026-09-10, issue #263 (wave 68, lane g)** — the phone can be rung.
#: Five new routes under `/v1/devices`, and no change of any kind to a body that
#: already existed:
#:
#:   - `GET`/`POST /v1/devices/push-token` and `DELETE /v1/devices/push-token/{token}`
#:     — one handset's registration, upserted by token and bound to the `aex_`
#:     credential that is calling. **Three things about them are contract and not
#:     implementation.** The `POST` answers **200 and never 201**, because it is
#:     idempotent by design: the app registers on every start, so «created» would
#:     be a lie on the second call. The `DELETE` answers **204 whether or not
#:     there was a row** — a 404 would confirm that a token exists somewhere, and
#:     the caller cannot act differently on the two. And all three answer **403**
#:     to a caller with no device credential (a browser session, the development
#:     bypass), with the same sentence a revoked credential gets: a lock screen
#:     cannot be bound to a cookie, and telling «not a device» from «that
#:     credential is gone» would be an oracle over credentials.
#:   - `GET`/`PATCH /v1/devices/preferences` — the PERSON's push switch
#:     (`"user".notices_by_push`, migration 0118), `true` unless they say
#:     otherwise. Not gated on a device credential, on purpose: somebody who has
#:     just lost their phone silences it from wherever they are.
#:
#: Minor and not major: every path is new, so a client that has never heard of any
#: of them keeps working unchanged.
#:
#: **1.8.0 on 2026-09-10, wave 69** — the phone RECORDS the walk in. ONE new route,
#: `POST /v1/spots/{spot_id}/tracks/recorded`, which takes the fixes a handset
#: measured on the approach and answers **201** with the track it composed. No body
#: that already existed gains or loses a field, so a client that has never heard of
#: it keeps working: minor by the rule above.
#:
#: **Three things about it are contract and not implementation.**
#:
#:   - The answer is `TrackOut` plus `decimated` and `dropped_low_accuracy`, and
#:     those two describe the REQUEST, not the row. Every later read of that track
#:     —the listing, the sheet, the download— answers the ordinary `TrackOut`, so a
#:     client must not expect to see them again; a recorded track is not a second
#:     kind of track and nothing downstream can tell it from an uploaded one.
#:   - **A recording longer than the point ceiling is THINNED and never refused.**
#:     `decimated: true` is how a client knows, and it is not an error to show as
#:     one: the file an upload refuses can be exported again, and a walk cannot.
#:   - **Fixes with an accuracy worse than 100 m are dropped, not refused**, and
#:     `dropped_low_accuracy` counts them. A client that treats a non-zero count as
#:     a failure is painting a red screen over a track that was stored.
#:
#: No ceiling moved: the point cap and the 5 MB cap are the ones
#: `POST /v1/spots/{spot_id}/tracks` has had since migration 0032.
#:
#: **1.9.0 on 2026-09-10, wave 70** — the six things the phone was painting grey
#: because this contract did not carry them. ONE new route and five additive
#: fields, so a client that has never heard of any of them keeps working:
#:
#:   - `PATCH /v1/me/preferences` — `preferred_language` and `notices_by_email`,
#:     both OPTIONAL in the body and **both GUARANTEED in the answer**, which is
#:     read back from the row rather than echoed. The two shapes are two schemas
#:     on purpose (`MePreferences` in, `MePreferencesOut` back): reusing one
#:     would publish the request's optionality on a response that always carries
#:     both, making a client null-check fields that cannot be null. A body with
#:     NEITHER field is a **422** (`preferences.nothing_to_change`) and not a
#:     no-op: answering 200 to it would claim a write that did not happen. A
#:     `preferred_language` outside `LOCALES` is a 422 from the edge and never
#:     the `CHECK` violation of 0096 arriving as a 500.
#:   - `GET /v1/me` gains `name`, `preferred_language` and `notices_by_email`.
#:     **`preferred_language` is never `null` and that is contract**: the column
#:     is nullable —«nobody has ever been asked»— and this field is the resolved
#:     value, exactly what `/studio/cuenta` has painted since it existed. A
#:     client must not read it as «this person chose Spanish».
#:   - `GET /v1/public/spots` takes `near=lat,lon` and `radius_km`, and its four
#:     box parameters become OPTIONAL. Additive by the rule above: a client that
#:     has always sent the four gets byte-identical rows in the same order from
#:     the same statement. **The two doors are exclusive** — both together, or
#:     half of `near`, is `spot.bad_near`; neither is `spot.bad_bbox`. The radius
#:     is bounded by `MAX_RADIO_KM`, the ceiling `/v1/public/spots/search` has
#:     always used, and past it the refusal is the plain 422 that sibling gives:
#:     no key of its own, because the limit is one product decision worded in one
#:     place.
#:   - `SpotPin.distance_km` — **`null` on the box path, and that is not a
#:     missing value**: a rectangle has no point to measure from. Zero is a real
#:     answer («you are standing on it»), so a client branches on `null` rather
#:     than treating it as zero. Only the `near=` path fills it, and that path
#:     sorts by it.
#:   - `CrewMemberOut.documents_expired`, `.documents_unverified` and
#:     `.next_document_expiry_on` — derived on every read from the `documents`
#:     filed in that person's name, stored nowhere. **They are counts and a
#:     date, never a word about the person**: this API cannot know whether
#:     somebody is in order, only what is on file.
#:   - `TranscriptCitation.doc_type` — OPTIONAL, and that is contract rather
#:     than taste: the model is built by splatting a dict read out of a stored
#:     transcript, and every transcript written before this wave has four keys.
#:     A transcript that did not record it answers `null` for ever; nothing
#:     backfills.
#:   - `ShootDetailOut.location_lat` / `.location_lon` — read-only, from the
#:     linked location, on the LISTING as well as the detail (unlike
#:     `zone_of_operation`, they cost no query). **`None` is ordinary**: the FK
#:     is NOT NULL so a shoot always has a location, but its coordinates are
#:     nullable and a location recorded by name and never pinned is a legitimate
#:     state. Skip the pin; never draw it at zero, which is a real place.
#:   - `GET /v1/clients/{id}/projects` answers `ClientProjectOut` instead of an
#:     untyped object. **Not one byte of the payload moves** — the same six keys
#:     with the same names — but it now has a schema, so the generated client
#:     stops being `unknown`. `status` narrows from a free string to
#:     `ProjectStatus`.
#: **1.10.0 on 2026-09-11, wave 75** — carril B of issue #261, the device
#: credential's whole life cycle. FIVE new routes and not one field of an
#: existing shape moves, so a client that has never heard of any of them keeps
#: working exactly as it did — which is also rule (a) of B5: an `aex_` with no
#: refresh behaves as it always has.
#:
#:   - `POST /v1/link/code` — the studio mints a ONE-TIME code (`aec_`) that
#:     lives `LINK_CODE_TTL_S` and is spent on redemption. **The row it writes
#:     carries no access token at all**, so the code cannot be presented as a
#:     bearer: `auth.py` refuses it by shape, before touching the database.
#:   - `POST /v1/link/exchange` — that code, once, for an `(access, refresh)`
#:     pair. **Unauthenticated by construction**: a phone that has to link does
#:     not have a credential yet. It is the only route in this family with caps
#:     of its own.
#:   - `POST /v1/auth/refresh` — rotation. The row KEEPS ITS ID across every
#:     rotation, which is contract and not an implementation detail: 0118's push
#:     registration, `DELETE /v1/extension-tokens/{id}` and the studio's list all
#:     point at it. A refresh that comes back after being spent revokes the whole
#:     family, the live head included.
#:   - `POST /v1/auth/revoke` — RFC 7009. Hand over the token you hold, access or
#:     refresh; **200 whatever happens**, because telling «that token does not
#:     exist» apart from «revoked» is an oracle. It takes no row id, which is why
#:     the link no longer carries one.
#:   - `POST /v1/auth/upgrade` — rule (b) of B5: a legacy `aex_` traded ONCE, in
#:     place, for a pair. Authenticated WITH the credential it replaces, and a
#:     row that already rotates answers **409 and never 401** — a 401 there would
#:     make the app wipe a working phone over a question it should not have
#:     asked.
#:
#: **`expires_in` is a DURATION in seconds and never an instant**, in the three
#: responses that carry a pair. A client turns it into a local deadline the
#: moment it arrives: the handset's clock is the one that deadline will be
#: compared against, and an absolute instant from the server would make a phone
#: with a skewed clock renew far too early or never at all.
#:
#: **What a refusal SAYS does not distinguish the reasons and must not**: invalid,
#: revoked, expired, «its owner is no longer in that studio» and «that refresh was
#: already spent» all answer the same sentence, so whoever tries credentials at
#: random cannot learn which ones ever existed. The reason class goes to the LOG.
#: **1.11.0 on 2026-09-11, wave 76** — carril C1 of issue #261, the device proves
#: itself before it is handed a credential. ONE new route and TWO optional fields
#: on an existing body, so a client that has never heard of any of it keeps
#: working **wherever `APP_ATTEST_REQUIRED` is off**, which is every laptop.
#:
#:   - `POST /v1/link/challenge` — a nonce bound to a link code, for the phone to
#:     ask Apple to attest against. It lives `ATTEST_CHALLENGE_TTL_S` and is spent
#:     the first time it is verified, so it is a one-time value exactly like the
#:     code it hangs off. Unauthenticated by construction, same as the exchange.
#:     It refuses a bad code with the exchange's own sentence, because §1.2 does
#:     not stop applying because a route is new.
#:   - `ChallengeOut.required` — whether THIS deployment refuses a credential to a
#:     device that will not attest. It is published so a build that cannot attest
#:     —the simulator, the web build, an Android handset while Play Integrity is
#:     out of C1— can say on screen whether that is a state or a dead end.
#:   - `ExchangeIn.attestation` and `.key_id` — both base64 and both **OPTIONAL**.
#:     Optional on the wire and refused at the door where the environment demands
#:     one: a field a simulator cannot fill must not be a 422 saying «malformed
#:     request» about a phone that is behaving correctly. Where attestation is
#:     required and none arrives, the answer is **403** and not 401 — the code is
#:     good and the DEVICE is what is refused, so the way out is a different
#:     BUILD and not a different QR.
#:
#: **There is NO `client_data_hash` field and there must never be one.** Apple's
#: API takes a client data hash; Expo's module derives it as
#: `SHA256(utf8(challenge))`, so the server computes the same value from the
#: challenge IT issued. Accepting it from the client would be taking the
#: verifier's own expected value from the thing being verified, and the check
#: that ties an attestation to this act would stop being a check.
#:
#: **The attestation is stored and never re-served.** `extension_tokens.attestation`
#: is a receipt for the operator; no route in `/v1` returns it, and none should:
#: it names a device.
#: **1.12.0 on 2026-09-11, issue #245 (wave 76, lane d)** — every battery the
#: records name. ONE endpoint, `GET /v1/equipment/batteries`, which groups a
#: studio's whole logbook by `flights.battery_sn` and answers the packs the records
#: mention **whether or not anybody registered them**. Additive by the rule above:
#: a client that has never heard of it keeps working and no existing body gains or
#: loses a field. It is 1.12.0 and not 1.11.0 because lane C1 of #261 took that
#: number earlier in the same wave — two additive changes, two minors, in the order
#: they landed.
#:
#: Three things about its shape are CONTRACT and not implementation:
#:
#:   - **`equipment_id` is `null` for a pack nobody registered, and that is a
#:     normal state rather than an error.** It is the common case — of the owner's
#:     35 real records the packs they name are in the inventory zero times until
#:     somebody types them in — so a client that reads `null` as a failure has the
#:     feature backwards. Nothing is created by reading this route (#78, #134).
#:   - **`equipment_id` is resolved on EVERY read; `linked_flights` is the STORED
#:     claim.** `flights.battery_id` is written when a flight is confirmed and
#:     nothing rewrites it afterwards, so a pack registered today reads
#:     `equipment_id: "…"` with `linked_flights: 0` over a history of flights. When
#:     the two differ, `GET /v1/equipment/{id}/battery-health` — which joins on the
#:     claim, for the reasons its own header gives — answers FEWER flights about
#:     the same pack. The difference is PUBLISHED rather than reconciled, because
#:     closing it is a backfill and a backfill is a migration.
#:   - **The cell spread travels in VOLTS**, like every other reading of that
#:     column on this API, because `flights.battery_max_cell_deviation_v` is
#:     `numeric(4,3)`. A screen that prints millivolts converts at its own boundary
#:     and once.
#: **1.13.0 on 2026-09-12, issue #245 (wave 77, lane a)** — `TopFlight.has_telemetry`
#: on `GET /v1/flights/stats`. One boolean, additive, and it exists because the
#: panel's two top threes offer a link to the replay and had no way to know whether
#: there was one: the reader had declared the field since wave 58 and the route had
#: never sent it, so every one of those six flights read `false` and the link was
#: never offered. It is an `EXISTS` over at most six rows and deliberately not a
#: figure over the window — «how many flights of this range have telemetry» is a
#: different question and this panel does not report on it.
#:
#: The wave's other work touched no body on the wire: `app_relink_flight_batteries()`
#: (migration 0123) fills `flights.battery_id` for the flights a pack flew before it
#: was registered, so the `linked_flights` paragraph above still describes the
#: SHAPE truthfully — the difference is still published — and what changed is that
#: it is now normally zero.
#: **1.14.0 on 2026-09-12, wave 81** — `language_chosen` on `Me` and on
#: `MePreferencesOut`. ONE boolean on two bodies that already existed, additive by
#: the rule above: a client that has never heard of it reads `preferred_language`
#: exactly as it read it before.
#:
#: It exists because **1.9.0's reasoning about that field stopped being true.** It
#: says `preferred_language` is never `null` and that a client «must not read it
#: as “this person chose Spanish”» — and the argument for resolving it here was
#: that the raw `NULL` of migration 0096 is «a fact no screen can act on». Wave 81
#: gave the phone its UI language from the account, and the phone HAS a second
#: answer the web has never had: the handset's own language. So the fact became
#: actionable, and an app that could not see it would have put Spanish screens in
#: front of an English-speaking phone whose account nobody ever asked.
#:
#: **Published as a sibling boolean and not by making the field nullable**, which
#: would have been a breaking change to a field two clients already read, and
#: would have handed every reader the fallback rule to re-implement. `false` means
#: «nobody has ever been asked»; the resolved language stays resolved.
#: **1.15.0 on 2026-09-13, wave 82 (lane c)** — an optional `locale` query parameter
#: on `GET /v1/geo/public/zones`. Additive by the rule above: a client that has never
#: heard of it sends nothing and gets the same bytes it got yesterday, because the
#: parameter touches exactly ONE string — the `map_query.area_too_wide` refusal — and
#: no field of any body.
#:
#: It exists because **«the route carries no principal» was true and was never a
#: reason.** Its sister `GET /v1/public/spots` carries no principal either and has
#: taken `locale` as a query parameter since #226, under the rule appendix F5 states
#: in capitals: a public surface takes its language from the PAGE and never from
#: `Accept-Language`. Two sessionless public routes answering the same kind of caller
#: in two different languages is one rule with two implementations.
#:
#: **The value is folded by `route_locale`, in silence** — an unknown locale is a
#: query string on an unauthenticated address, so a line per unknown value would be a
#: switch for filling the error log. So a client may send anything and the worst that
#: happens is Spanish, which is what it got before the parameter existed.
#:
#: **And the ZONE CACHE key does not include it**, which is the half worth publishing
#: rather than leaving as an implementation note: the payload is ENAIRE's geometry and
#: has no language in it, the refusal happens before the cache is consulted, and a
#: locale in `zone_cache.snap` would multiply every entry of a memory-bounded cache by
#: the number of languages to store byte-identical answers. A client must not read the
#: parameter as a reason to expect different zones.
#: **1.16.0 on 2026-09-17, wave 92** — `ask` on `ChatResponse` (`ChatAsk`: the
#: question the turn ended on, its options and whether typed text is also fine),
#: `reachable`, `earliest_date` on each public `Requirement` and
#: `operation_subcategories` on `FlightRequirements`. All additive by the rule
#: above: every one is optional or defaulted, and a client that has never heard
#: of them reads yesterday's bytes plus a field it ignores.
#:
#: They exist because the assistant RECITED instead of ANSWERING (the owner's
#: critique, 2026-09-17): «¿puedo volar HOY?» was answered with «cinco días
#: naturales» and no sentence saying that five days do not fit in today — the
#: engine now decides that in `reachable` and names the first date that would
#: work; a 249 g C0 was told it owed an insurance article 8 of RD 517/2024
#: reserves for A2, the specific and the certified categories — the engine now
#: derives the operation's subcategories and publishes them, `null` meaning
#: «unknown aircraft, so the weight rules fired as a precaution»; and a decision
#: that is the pilot's (open or specific, which environment) is now put to them
#: as a question with options, which the stream carries as the `ask` event and
#: this route carries beside the answer.
#: **1.17.0 on 2026-09-18, issue #273** — `has_model`, `model_author`,
#: `model_licence`, `model_source_url` and `model_yaw_deg` on `EquipmentModelOut`,
#: and `GET /v1/equipment-models/{id}/model` serving the optimised glTF binary.
#: Additive: a client that ignores the five fields keeps working.
#: **1.18.0 on 2026-09-19, issue #273 amended** — the credit is OPTIONAL: a row
#: with `has_model = true` may carry `model_author`, `model_licence` and
#: `model_source_url` all null (the owner's own work), and `model_yaw_deg` is
#: the RESOLVED quarter turn (chosen in the panel, else measured by the worker,
#: else 0). No field moves; what changes is what a client may assume.
#: **1.19.0 on 2026-09-21, issue #273** — `model_version` on `EquipmentModelOut`:
#: the token of the served derivative, for the model's URL. The web's proxy
#: serves the file `immutable` under an address that named only the model, so a
#: re-processed derivative (the un-joined one whose propellers spin) stayed
#: invisible to every browser that had the old one. Additive.
#: **1.20.0 on 2026-09-23, issue #303** — `GET /v1/flights/{id}/scene`, the
#: analysis screen's 3D view: the UAS zones and the take-off terrain of the square
#: a recorded flight flew in (`FlightSceneOut`, which reuses the shoot scene's
#: zone and terrain shapes). One new endpoint and no existing body moves; `404`
#: for a flight with no telemetry, the same answer `/telemetry` gives. (The shoot's
#: own `GET /v1/shoots/{id}/scene`, #292, shipped without its bump; it is
#: additive by the same rule and this version covers it.)
#: **1.21.0 on 2026-09-23, issue #303** — `GET /v1/shoots/{id}/scene/catastro` and
#: `GET /v1/flights/{id}/scene/catastro`: the Catastro's building parts around the
#: take-off point with their floors and an estimated height (`SceneCadastreOut`),
#: asked by the two 3D views after they are interactive. Two new endpoints and no
#: existing body moves.
#: **1.22.0 on 2026-09-23, issue #306** — the September plan gates. A defaulted
#: `advanced_limited_by_plan` on the weather answer, `plan` as a new value of
#: `GnssTerrainOut.status`, of `NowcastOut.reason` and of `SceneCadastreOut.reason`,
#: and a `402` on `GET /v1/flights/{id}/scene` when the flight's 3D view is not in
#: the plan. All additive and ALL INERT while `PLAN_GATES_ENFORCED` is off — the
#: closed beta —, so a client that has never heard of them reads yesterday's bytes
#: plus a `false` it ignores.
#: **1.23.0 on 2026-09-30, migration 0148** — the App Review demo link. Two
#: defaulted fields on `TokenOut` (`review_demo`, `born_from`), a new refusal code
#: on `POST /v1/auth/upgrade` (`device_link.demo_full`, 409) and a 429 on the same
#: route for a demo redeemed too often. A legacy `aex_` that is not a demo answers
#: exactly what it answered before; the app already reads any non-200 there as
#: «keep the legacy credential».
#: **1.24.0 on 2026-09-30, App Review guideline 1.2** — the public community
#: reads (`/v1/public/spots`, `/map`, `/search`, `/authors/{handle}`,
#: `/{slug}/panel`) accept an OPTIONAL `Authorization: Bearer`. With it, the
#: authors the caller blocked are left out (their spot's panel and their page
#: are a 404, as the full sheet already was) and the answer is `private,
#: no-store`; an invalid bearer is a 401. Without it nothing changes but a
#: `Vary: Authorization` header. Additive: a client that never sent a bearer
#: reads the same bytes; the phone, which always did, now gets its blocks
#: applied.
#: **1.25.0 on 2026-10-01, issue #341** — «Rodando», the live view of a shoot. New
#: endpoints: `GET /v1/shoots/{id}/live`, `GET /v1/shoots/{id}/live/checklist`, the
#: session (`POST /v1/shoots/{id}/sessions`, `GET …/sessions/active`,
#: `GET …/sessions/{sid}`, `POST …/sessions/{sid}/events`, `POST …/sessions/{sid}/end`)
#: and `GET /v1/geo/frequencies`. Two DEFAULTED fields on existing bodies:
#: `Me.live_mode` (false for everybody the panel has not switched on) and
#: `ShootTrafficOut.alerts` (empty for those same accounts). A 403
#: `live.not_enabled` exists only on the new routes. Every alert carries its
#: `reason` (the `AlertReason`) and its `facts` TYPED (`LiveAlertFactsOut`), so a
#: voice can compose its own phrase from them. Additive by the rule above: a
#: client that has never heard of any of it reads yesterday's bytes plus a `false`
#: and an empty list it ignores.
#: **1.26.0 on 2026-10-01, issue #341 (the voice intents)** — the pilot chooses the
#: GENDER of the voice: `voice_gender` (`m` | `f`) on `VoicePreferencesOut` and,
#: optional, on `VoicePreferencesIn` (a client that does not send it keeps the saved
#: one); `genders` on `VoiceStatusOut`; an optional `gender` on the `/speak` body;
#: and the `X-Voice-Intent` header on the audio. Additive: an older client sends and
#: reads what it did, and hears the voice of its saved (or default, `m`) gender.
#: **1.27.0 on 2026-10-01, migration 0155** — the photos and videos of the CARD
#: matched to a flight. New endpoints: `GET/POST/DELETE /v1/flights/{id}/media`,
#: `GET …/media/{mid}/thumb`, `DELETE …/media/{mid}` and the shared link's
#: `GET /v1/public/replay/{token}/media/{mid}/thumb`. One ADDED key on an existing
#: body, `replay.v1`'s `media` (a list, empty for every flight nobody matched
#: anything to), on both the member's replay and the shared one. Additive.
#: **1.28.0 on 2026-10-01, «Preguntar» streamed** — `POST /v1/live/voice/ask/stream`:
#: the same multipart as `/ask`, answered as Server-Sent Events
#: (`aerset_domain/voice_ask_events.py`: `transcribing`, `heard`, the assistant's
#: own `call`, `answer`, `synthesising`, `done` carrying `AskOut`, `error` with a
#: `code` and a `status`). New endpoint and a new refusal key on both routes
#: (`voice.answer_failed`, 503, where a failed turn used to be a bare 500). Additive:
#: `/ask` answers the bytes it answered, and the published phone keeps calling it.
#: **1.29.0 on 2026-10-01, migration 0156 (#370)** — the pre-flight video of
#: «Rodando». New endpoints: `POST/GET /v1/shoots/{id}/sessions/{sid}/preflight-videos`
#: (multipart upload; the list a screen polls while the worker reads),
#: `GET /v1/shoots/{id}/preflight-videos/{vid}/frames/{fid}`,
#: `DELETE /v1/shoots/{id}/preflight-videos/{vid}`, and
#: `GET /v1/flights/{id}/preflight-videos` + `PUT …/preflight-videos/{vid}` (carry a
#: clip to the flight). One ADDED key on an existing body: `preflight_video_ids` on
#: `LogbookProposalOut` (a list, empty for every session without a clip). Additive.
#: **1.30.0 on 2026-10-02, issue #371 (migration 0157)** — a scan checks the kit in
#: «Rodando». Two ADDED keys on `EquipmentOut` (`code`, the short code a label's QR
#: carries, and `label_size_mm`), three on each line of the live checklist
#: (`equipment_id`, `equipment_code`, `equipment_category`, `null` on every line that
#: is not a kit line), and three endpoints: `GET /v1/equipment/by-code/{code}` (an
#: unknown and another studio's code are the same 404), `PUT
#: /v1/equipment/{id}/label-size` and `POST /v1/shoots/{id}/live/checklist/kit`.
#: Additive: an older client ignores the keys and never calls the routes.
#: **1.31.0 on 2026-10-02, issue #372 (migration 0158)** — Rodando's TOWER, the
#: crew's channel of a session. New endpoints under `/v1/shoots/{id}/sessions/{sid}`:
#: `GET|POST …/messages` (a crew alert or a chat line), `POST …/voice-notes`
#: (multipart), `GET …/messages/{mid}/audio`, `POST …/presence` and the stream
#: `GET …/channel` (Server-Sent Events: `hello`, `message`, `transcript`, `presence`,
#: `ended`). Two OPTIONAL fields on an existing body, `VoiceFactsIn.crew_role` and
#: `VoiceFactsIn.text` (null only: the crew's words never reach the voice), and six
#: new announcer reasons (`crew.*`) in `VoiceStatusOut.reasons`. Additive: a client
#: that never heard of the tower sends and reads what it did.
#: **1.32.0 on 2026-10-02, ADR-059 (migration 0159)** — «Rodando» in real time. One
#: new endpoint, `POST /v1/shoots/{id}/live/socket` (`{device}` → a one-minute ticket
#: and the socket's path), and the WebSocket `/v1/live/socket` it opens (not in the
#: OpenAPI document: a socket has no response model; its frames are
#: `aerset_domain/live_socket.py` and `routes/live_socket.py`). Additive: the phone
#: builds already published keep polling the routes they poll, and the tower's SSE
#: stream stays for them.
#: **1.33.0 on 2026-10-02, migration 0160** — a «Preguntar» answer SHARED with the
#: crew. One new endpoint, `POST /v1/shoots/{id}/sessions/{sid}/shared-answers`
#: (`{message_id}` = `AskOut.message_id` → the tower message, 201; 200 when that
#: answer was already shared), and a fourth `kind` in the tower log, `ask`, with five
#: ADDED keys on `SessionMessageOut` (`question`, `answer`, `answered_at`,
#: `consulted`, `answer_message_id`, `null` on every other kind). Additive: a client
#: that does not know the kind prints its `text`, which for `ask` carries the
#: question, the answer and the assistant's rule in one line.
#: **1.34.0 on 2026-12-02, issue #585 (migration 0166)** — a studio's read-only API
#: key for a third party. Three administration endpoints under `/v1/api-keys`
#: (list, create —the only response that carries the plaintext—, revoke) and the
#: door they open, `GET /v1/drones/briefing?lat&lon&date[&height_m&environment]`,
#: authenticated by `Bearer aek_…` and nothing else; its body carries its own
#: `schema_version` (`docs/api/briefing-de-dron.md`). `drone_briefings_per_month`
#: joins the usage list of `/v1/tenant`. Additive.
CONTRACT_VERSION = "1.34.0"

#: What the OpenAPI document calls itself, so the title has one source too.
CONTRACT_TITLE = "Aerset API"
