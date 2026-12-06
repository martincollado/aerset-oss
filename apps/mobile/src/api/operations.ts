// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Every API operation this app calls, named once.
 *
 * ## Why a list and not just `client.GET('/v1/flights')` at each call site
 *
 * Because something outside TypeScript has to be able to read it. The guard that
 * keeps the generated client from going stale —
 * `apps/api/tests/test_mobile_openapi_client.py` — runs inside the `python` job
 * of CI, which carries **no path filter**: a change in `apps/api` turns it red
 * even though the `mobile` job is skipped for that commit. That test reads THIS
 * file, so the set of operations it checks is the set the app really uses, and
 * not a second list that ages on its own.
 *
 * The paths are the ones `openapi-fetch` is given verbatim, so a typo is a
 * compile error against `schema.ts` and not a 404 in somebody's hand.
 */
export const OPERATIONS = {
  /** Who is on the other end of this token. The link screen's proof of life. */
  tenant: { method: 'get', path: '/v1/tenant' },
  /** The logbook, newest first. */
  flights: { method: 'get', path: '/v1/flights' },
  /**
   * The fleet, to put a NAME on `FlightOut.equipment_id`.
   *
   * The logbook publishes the id and not the aircraft's name, so the list is
   * read once and the rows are matched against it. `display_name` on a flight is
   * the FLIGHT's own name (0106), not the aircraft's — checked in `logbook.py`
   * before writing this, because the two read alike.
   */
  equipment: { method: 'get', path: '/v1/equipment' },
  /** Every shoot of the studio; the app narrows to today's by `scheduled_date`. */
  shoots: { method: 'get', path: '/v1/shoots' },
  /**
   * ONE shoot, read again by its id.
   *
   * It exists — unlike `GET /v1/flights/{id}`, see `src/flights/cache.ts` — so the
   * sheet does NOT carry the row the list handed it: a deep link into
   * `/studio/rodajes/<id>` has no list behind it, and the detail route is the only
   * one that fills `zone_of_operation`, which the listing leaves out on purpose
   * (twenty shoots would be twenty ENAIRE round trips for a block no list paints).
   */
  shoot: { method: 'get', path: '/v1/shoots/{shoot_id}' },
  /**
   * The regulatory briefing of one shoot, generated on demand.
   *
   * The web reaches it through a same-origin proxy because a browser must not hold
   * the session token; a native app already holds its own credential, so it calls
   * the route. It is METERED (`agent_query`) and can take seconds, which is why
   * the button carries `busy` and why nothing on the phone asks for it by itself.
   */
  briefing: { method: 'post', path: '/v1/agent/shoot/{shoot_id}/briefing' },
  /** The operational checklist of one shoot. */
  checklist: { method: 'get', path: '/v1/shoots/{shoot_id}/operational-checklist' },
  /**
   * ONE location, and «Hoy» reads it for two numbers: `lat` and `lon`.
   *
   * `ShootDetailOut` carries `location_id` and `location_name` and no coordinate
   * — checked in `schema.ts` before writing this — so the panel cannot ask the
   * weather about the place somebody is going to fly without this hop. Both
   * figures are nullable on `LocationOut`, which is why a location with nothing
   * written down falls back to the phone's own fix instead of asking about
   * `0, 0`.
   */
  location: { method: 'get', path: '/v1/locations/{location_id}' },
  /**
   * One line ticked or un-ticked. **Idempotent by construction**: it writes an
   * ABSOLUTE state (`?state=done`) rather than toggling, so replaying the queue
   * after a lost connection cannot land on the opposite of what the pilot chose.
   */
  tick: {
    method: 'patch',
    path: '/v1/shoots/{shoot_id}/operational-checklist/items/{item_id}',
  },
  /**
   * SEVERAL flight records in ONE request. Multipart, and it creates no flight:
   * a DJI record comes back as a job id, a CSV as a proposal, and a file that was
   * refused as its own verdict — the batch answers 200 with one per file, so
   * partial success is a shape and not an error path.
   */
  importBatch: { method: 'post', path: '/v1/flights/import/batch' },
  /**
   * How SEVERAL reads are going, in one question. The ids travel as a REPEATED
   * parameter (`?jobs=a&jobs=b`), and a job that is not found is ABSENT rather
   * than an error: this is polled while somebody waits, so one stale id must not
   * turn the others into a failure.
   */
  importStatus: { method: 'get', path: '/v1/flights/import' },
  /**
   * The flight a finished read proposed. **The only write of the import.** The
   * body is the proposal's own values plus the aircraft; the track, the maxima and
   * the format are taken off the job by the API and refused from the body, so
   * nothing measured travels back.
   */
  confirmImport: { method: 'post', path: '/v1/flights/import/{job_id}/confirm' },
  /**
   * The studio's papers, grouped by folder — what an inspector asks for.
   *
   * The API already orders them `category, kind, created_at DESC`, so nothing is
   * sorted on the phone: re-sorting here would be a second place that can
   * disagree with `/studio/documentos`.
   */
  documents: { method: 'get', path: '/v1/documents' },
  /**
   * The papers that stop covering the studio inside the horizon.
   *
   * The phone asks for the SAME `within_days=90` the web's screen asks for
   * (`apps/web/src/pages/studio/documentos/index.astro`), because the threshold
   * decides which chip a card wears and two thresholds would paint the same
   * paper `warn` on one screen and `ok` on the other. What only this route can
   * answer is `blocks_shoot_on`: the collision with a job on the calendar needs
   * the shoot list, which the phone does not read.
   */
  expiringDocuments: { method: 'get', path: '/v1/documents/expiring' },
  /**
   * The BYTES of one paper. Not called through `openapi-fetch`: a body that is a
   * PDF is not JSON, so it is downloaded to the cache with the credential in a
   * header (`src/papers/file.ts`) and handed to the system's share sheet. The
   * operation is declared here all the same, so the contract guard watches the
   * address the phone really opens.
   */
  documentFile: { method: 'get', path: '/v1/documents/{document_id}/file' },
  // --- The four read-mostly sections of wave 68, batch 3 --------------------
  /**
   * THE REGISTER OF PEOPLE a shoot is flown with. Read only, deliberately.
   *
   * `/studio/tripulacion` also creates, corrects and deletes a ficha, and the
   * phone does none of the three: a name and a document come out PRINTED on the
   * flight manual, and deletion is braked by whatever hangs off the person.
   * Every field the sheet shows already travels in this list, which is why there
   * is no second read for one person.
   */
  crew: { method: 'get', path: '/v1/crew' },
  /**
   * The entities a flight can go out under. A separate resource and not a field
   * of the studio, because it answers the other half of «who answers for this
   * flight» — see the header of `routes/crew.py`.
   */
  flightOperators: { method: 'get', path: '/v1/flight-operators' },
  /**
   * THE CATALOGUE OF FILINGS, house rules and the studio's own in one answer.
   *
   * `is_global` splits them, exactly as `/studio/normativa` splits them: the
   * phone does not re-ask for the two halves separately.
   */
  permitRules: { method: 'get', path: '/v1/permit-rules' },
  /**
   * The operational checklists of the STUDIO — the templates, not a shoot's copy.
   *
   * They live on the regulation screen on the web and they are the opposite of
   * regulation, which is what the paragraph above them says out loud. The shoot's
   * own copy is `checklist`, further up: two different things with two routes.
   */
  checklistTemplates: { method: 'get', path: '/v1/checklist-templates' },
  /**
   * The platform's aircraft catalogue. **Reference data, the same for every
   * studio**, and it carries the one thing that is not on the maker's web page:
   * `open_category`, the open-category profile the permit engine derives from the
   * weight and the class marking.
   */
  equipmentModels: { method: 'get', path: '/v1/equipment-models' },
  /**
   * The logbook added up. The phone reads it for ONE field — `by_pilot`, the
   * three fixed windows of minutes per person that «Formación» prints.
   *
   * Asked with no window on purpose: `from`/`to` default to the last 365 days in
   * Europe/Madrid, and the three windows inside `by_pilot` are fixed regardless,
   * so narrowing the request would only make the answer's own `range` disagree
   * with the figures.
   */
  flightStats: { method: 'get', path: '/v1/flights/stats' },

  // --- The replay and its link (wave 70: they were never declared) -----------
  //
  // Five addresses the app has been calling for a wave with no entry here, which
  // is the one failure this file exists to prevent: the guard in
  // `apps/api/tests/test_mobile_openapi_client.py` checks THIS list, so a route
  // the app calls and does not name is a route nothing watches. Found by crossing
  // every `client.GET|POST|PATCH|DELETE('/v1/…')` in `src/` and `app/` against
  // the keys below.
  /**
   * The decoded track of one flight: the series, the events and the header block
   * `decode_replay` produces. It is the heaviest answer this app reads, which is
   * why `src/replay/telemetry.ts` caches it and why the replay is a screen of the
   * regular width class and not a panel on a phone.
   */
  flightTelemetry: { method: 'get', path: '/v1/flights/{flight_id}/telemetry' },
  /**
   * What the platform knew about that day and that place — the document of
   * migration 0107, read beside the replay so the summary can say what the
   * weather and the airspace were and not only what the aircraft did.
   */
  flightContext: { method: 'get', path: '/v1/flights/{flight_id}/context' },
  /** The live links minted for one flight, including ones this phone did not mint. */
  flightShares: { method: 'get', path: '/v1/flights/{flight_id}/shares' },
  /** Mint one. The two flags decide what it carries; the sheet spells them out. */
  flightShare: { method: 'post', path: '/v1/flights/{flight_id}/share' },
  /** Revoke one. A DELETE, and the row goes grey rather than disappearing. */
  flightShareRevoke: { method: 'delete', path: '/v1/flights/{flight_id}/share/{share_id}' },
  // `GET /v1/flights/{id}/events` is NOT declared, and that is the same rule read
  // the other way: this app never calls it. The events it paints arrive INSIDE
  // the telemetry payload (`src/replay/telemetry.ts::readEvents`), so naming that
  // route here would put the guard's teeth on an address no screen reads — the
  // second list that ages on its own this file's header refuses.

  /**
   * The sponsored listing of a surface. `formacion` is the only one this app
   * asks for, and `partners.py` refuses any surface that is not sponsorable with
   * an EMPTY LIST rather than a 404 — so «there are none» and «we could not ask»
   * are two different answers here, and the screen keeps them apart.
   */
  placements: { method: 'get', path: '/v1/partners/placements/{surface}' },

  /**
   * The studio's occurrence reports, newest first, each projected for THIS
   * reader — `identified` says whether the private half arrived.
   */
  occurrences: { method: 'get', path: '/v1/occurrences' },
  /**
   * The nine lists a report form paints, in the reader's language.
   *
   * The phone holds NO table of its own, exactly like the web: a list of
   * sections written into a screen is a second authority on what
   * `POST /v1/occurrences` accepts, and the day the two disagree the refusal
   * lands on somebody writing up a bad day.
   */
  occurrenceVocabulary: { method: 'get', path: '/v1/occurrences/vocabulary' },
  /** Write a report from the field. Any member, and that is the whole point. */
  reportOccurrence: { method: 'post', path: '/v1/occurrences' },
  /**
   * A photograph kept with the report (migration 0116). Multipart, and sent
   * AFTER the report exists because the route needs its id — so a picture that
   * fails to upload leaves the written report standing.
   */
  attachToOccurrence: {
    method: 'post',
    path: '/v1/occurrences/{occurrence_id}/attachments',
  },
  /**
   * «Volar aquí» — the five reads that answer what applies to ONE coordinate.
   *
   * They are the same routes `/studio/rodajes/{id}/operaciones` and its `meteo`
   * sibling call for a shoot's location, asked for the point the phone is
   * standing on. Every one of them fails CLOSED and says so in its own answer
   * (`available: false`), which is why the screen can never paint «no hay zonas»
   * out of a broken query.
   */
  /** UAS zones and NOTAM over the point, live from ENAIRE, plus the terrain. */
  airspace: { method: 'get', path: '/v1/geo/airspace' },
  /**
   * The zones of a small box around the point, and it is here for ONE field.
   *
   * The point lookup above publishes `kind` as ENAIRE's `extendedProperties`
   * («CTR», «ATZ», «Aeródromo») and NOT the servAIS class code the studio's map
   * colours by — measured against the live service on 2026-09-10 for Santander:
   * four zones, all of them with a `kind` that is an airspace type. The class
   * code (`REQ_AUTHORIZATION`, `INFORMATION`…) only travels on this public
   * route, so the severity of a chip is joined from here BY NAME.
   */
  zones: { method: 'get', path: '/v1/geo/public/zones' },
  /**
   * The forecast, asked for TODAY and for the hour it is now, so the answer
   * carries `window` — the deterministic assessment of
   * `aerset_domain.flight_conditions`, with its concerns already written.
   * Without `date`/`start`/`end` that field is `null` and the screen would have
   * to judge the numbers itself, which is exactly what it must not do.
   *
   * The planetary Kp rides inside this same answer (`planetary_kp`), which is
   * why there is no sixth call for it.
   */
  weather: { method: 'get', path: '/v1/geo/weather' },
  /** Airfields near the point, nearest first, with their published frequencies. */
  aerodromes: { method: 'get', path: '/v1/geo/aerodromes' },
  /**
   * Protected spaces the point falls in. `available: false` is «we could not
   * ask», never «not protected» — the one answer this route must never give.
   */
  protectedAreas: { method: 'get', path: '/v1/geo/protected-areas' },
  /** Unlink: the device's own credential, revoked. */
  revoke: { method: 'delete', path: '/v1/extension-tokens/{token_id}' },

  // --- Localizaciones y comunidad (issue #263, oleada 68, carril l) ----------
  /**
   * The studio's places, `name` ASC. Since wave 65c a location is a ZONE, so this
   * row is the header and the areas below are the shape.
   */
  locations: { method: 'get', path: '/v1/locations' },
  // `location` (one row by id) is declared further up: the shoot's own screen got
  // there first, and two names for one address is how a rename moves one and not
  // the other.
  /**
   * The areas of one zone, with the outline a map can draw (`ring`, **LON
   * FIRST**) and its surface. `area_m2` is `GENERATED ALWAYS AS (ST_Area(geom))`
   * and never written, which is why the phone prints it and does not compute it.
   */
  locationAreas: { method: 'get', path: '/v1/locations/{location_id}/areas' },
  /**
   * The crossing of every area with what ENAIRE and MITECO publish, per area and
   * worst case, plus the three condition boxes side by side.
   *
   * It is allowed to FAIL and the sheet stays: the areas, their names and their
   * surfaces are ours and do not depend on a provider's bad minute —
   * `[id].astro` writes the same thing down. `available: false` is «we could not
   * ask», never «nothing is on record».
   */
  locationAssessment: { method: 'get', path: '/v1/locations/{location_id}/assessment' },
  /**
   * The community's pins, and since contract **1.9.0** the phone asks the route
   * the question it actually has: `near=<lat>,<lon>&radius_km=<n>`.
   *
   * The box (`north`/`south`/`east`/`west`) is still there and is now optional —
   * the two doors are EXCLUSIVE, and sending a corner alongside `near` is a 422
   * with key `spot.bad_near`. What the near door adds is the part the phone could
   * not do: PostGIS measures, the route ORDERS by distance, and `distance_km`
   * comes back on every pin. That removes the truncation `src/spots/near.ts` used
   * to warn about — a dense city could be cut at `MAX_PINS` by rating and leave
   * out something closer, because the cap applied before the phone ever measured.
   *
   * The radius is capped at 150 km by the edge (`MAX_RADIO_KM`, the ceiling
   * `/v1/public/spots/search` already used), so the screen sends the radius it
   * always drew its box around and never a bigger one.
   */
  publicSpots: { method: 'get', path: '/v1/public/spots' },
  /**
   * Places this studio already flies from and nobody has put on the map.
   * Computed LIVE over its own take-off points, so a spot created a minute ago
   * removes its suggestion on the next load.
   */
  spotSuggestions: { method: 'get', path: '/v1/spots/suggestions' },
  /**
   * «No sugerir». A `POST` and never a `GET`: a mail scanner follows links, and
   * here a robot's click would silence a field its owner never saw. Since
   * migration 0117 the silence is a row of its own, so it works on a field the
   * weekly sweep has not announced yet — `announced: false` is a real answer and
   * stops nothing.
   */
  dismissSpotSuggestion: {
    method: 'post',
    path: '/v1/spots/suggestions/{key}/dismiss',
  },
  /** One spot's sheet. The phone reads it for its `id`, which the tracks need. */
  spotDetail: { method: 'get', path: '/v1/spots/{slug}' },

  // --- PUBLISHING and CORRECTING a spot (issue #263, wave 71, lane a) --------
  /**
   * Uploading a spot. Published immediately and marked unverified — the product
   * decision `routes/spots.py::create_spot` writes down: a community that has to
   * wait for us is a community that stops contributing.
   *
   * The body is `SpotIn` whole. The phone sends the same eleven fields the web's
   * form sends plus the two it does not ask for — the video and the take-off
   * point — because on this side they are on screen, and a field that is on
   * screen and does not travel is a field somebody filled for nothing.
   */
  spotCreate: { method: 'post', path: '/v1/spots' },
  /**
   * Correcting a spot of your own. **The PUT REPLACES the row**: `SpotIn` is the
   * whole body and not a patch, so a field that is not sent is not preserved, it
   * is set to null (`CLAUDE.md`, «Corregir y retirar un spot propio»).
   *
   * That is why `src/spots/form/model.ts` composes the edit body out of the
   * SHEET and not out of the form alone, and why the video travels as a
   * canonical URL and never as the bare id: `parse_video` decides the provider
   * by the SHAPE of the id — eleven characters is YouTube, digits only is Vimeo
   * — so an eleven-digit YouTube id would change platform just by being sent
   * back.
   *
   * «Your own» is enforced by RLS and not by this app: the UPDATE simply matches
   * no rows for anybody else, which is why the API's 404 there is honest.
   */
  spotUpdate: { method: 'put', path: '/v1/spots/{spot_id}' },
  /**
   * The seven controlled lists, in one language. **The KEYS are the stored
   * values**, so a form painted in English writes a row byte for byte identical
   * to one painted in Spanish; what the locale changes is the right-hand side
   * and nothing else (`aerset_domain/spots.py`).
   *
   * This is the one place the app calls it, and it does not contradict
   * `spotPanel`'s note: the PANEL translates slugs a spot already stores, and
   * this route serves the lists to CHOOSE from — the panel cannot answer «which
   * terms exist», only «what does this one say».
   */
  spotVocabulary: { method: 'get', path: '/v1/public/spots/vocabulary' },
  /**
   * The approach tracks somebody UPLOADED to a spot. A spot with none has nothing
   * to export, and the phone does not draw one — see `src/spots/gpx/index.ts`.
   */
  spotTracks: { method: 'get', path: '/v1/spots/{spot_id}/tracks' },
  /**
   * The BYTES of one track. Not called through `openapi-fetch`: a body that is
   * GPX is not JSON, so it is downloaded to the cache with the credential in a
   * header and handed to the share sheet. Declared here all the same, so the
   * contract guard watches the address the phone really opens — the rule
   * `documentFile` already writes down.
   */
  spotTrackDownload: { method: 'get', path: '/v1/spots/tracks/{track_id}/download' },

  // --- The spot's FULL SHEET (issue #263, wave 69, lane m) -------------------
  /**
   * What a pin looks like with no session, and the phone reads it for TWO things
   * the sheet does not carry: the photographs, and the six controlled
   * vocabularies ALREADY TRANSLATED — `routes/spots.py::spot_panel` folds every
   * slug through `label_in` for the locale it is asked for. That is why the
   * SHEET never calls `/v1/public/spots/vocabulary`: it would be a second read
   * of the same table to translate what already arrived translated. The FORM
   * does call it, and that is not the same read — see `spotVocabulary`.
   */
  spotPanel: { method: 'get', path: '/v1/public/spots/{slug}/panel' },
  /**
   * One page of reviews, with the average and the spread computed over the SAME
   * rows — never over the denormalised `rating_avg`/`rating_count`, which is a
   * cache. Paged by `offset`, twenty at a time, the web's own page size.
   */
  spotRatings: { method: 'get', path: '/v1/spots/{spot_id}/ratings' },
  /** One review per person per spot; sending again edits yours. 204, no body. */
  spotRate: { method: 'post', path: '/v1/spots/{spot_id}/rating' },
  /**
   * Flagging a spot for review. **Nothing happens to it automatically** — the
   * queue is worked in the back office — and the screen says so rather than
   * implying the spot has been taken down.
   */
  spotReport: { method: 'post', path: '/v1/spots/{spot_id}/report' },
  /**
   * Re-checking a spot's airspace. A `POST` and never a `GET` for the reason
   * `[slug].astro` writes down: a link scanner's click would call ENAIRE, Google
   * Geocoding — billed per call — and Open-Meteo, and charge it to the tenant of
   * whoever holds the credential. Offered ONLY over `desconocido`, which is #221's
   * frontier and not a refresh button on every card.
   */
  spotReclassify: { method: 'post', path: '/v1/spots/{spot_id}/reclassify' },
  /**
   * Withdrawing your own spot. HARD delete, no wastebasket, and it takes other
   * people's photographs and reviews with it — which is why the phone asks with
   * the counts in front of the button and never with a native `confirm()`.
   */
  spotDelete: { method: 'delete', path: '/v1/spots/{spot_id}' },
  /**
   * A photograph, as multipart. The transport is `xhrTransport` and not the global
   * `fetch` of Expo SDK 57, for the measurement `src/import/api.ts` carries: that
   * runtime cannot stream a `uri` part. The API decides the type by the file's
   * SIGNATURE and refuses HEIC with its own sentence, so the phone converts to
   * JPEG first (`src/occurrences/photos.ts`).
   */
  spotPhotoUpload: { method: 'post', path: '/v1/spots/{spot_id}/photos' },
  /** Deleting a photograph. RLS decides «yours», not this app. */
  spotPhotoDelete: { method: 'delete', path: '/v1/spots/photos/{photo_id}' },
  /**
   * The BYTES of a photograph. Public — no session, no header — and it always
   * serves the derived WebP and never the original, which is what keeps the GPS
   * of where the picture was taken out of it. Declared here so the contract guard
   * watches the address `<Image>` really opens, the rule `spotTrackDownload`
   * already writes down.
   */
  spotPhotoBytes: { method: 'get', path: '/v1/public/spots/photos/{photo_id}' },
  /** The GPX of an approach, uploaded from the phone. Same transport as a photo. */
  spotTrackUpload: { method: 'post', path: '/v1/spots/{spot_id}/tracks' },
  /** Deleting a track of your own. RLS decides «your own». */
  spotTrackDelete: { method: 'delete', path: '/v1/spots/tracks/{track_id}' },
  /**
   * THE WALK, as the phone recorded it. **The API composes the GPX, still.**
   *
   * A list of fixes goes up and a track comes back, which is the same frontier
   * `spotTrackUpload` respects from the other side: `src/spots/gpx/index.ts` says
   * a spot's track is written by the API or it does not exist, and a phone that
   * learned to record did not become a second writer of XML.
   *
   * It carried `pending: true` while the route was landing from the API side in
   * this same wave, and **the marker cleared itself exactly as designed**: the
   * client was regenerated, `operations.test.ts` — which asserts the ABSENCE of a
   * pending address — went red, and the flag came off with it. The mechanism
   * stays in that file and in `test_mobile_openapi_client.py` for the next route
   * that lands this way; what does not stay is a marker outliving what it marked.
   */
  spotTrackRecord: { method: 'post', path: '/v1/spots/{spot_id}/tracks/recorded' },

  // --- Blocking somebody (App Review 1.2, wave 76, lane b) -------------------
  /**
   * STOP SEEING WHAT ONE PERSON PUBLISHES. App Review guideline 1.2 asks an app
   * with user-generated content for this, and the store is not the reason it is
   * a good route: what it does is in migration 0121 and it is a RESTRICTIVE
   * policy, so the blocked person's spots, photographs, tracks, ratings and
   * community profile stop existing for the blocker in every reader, including
   * the ones written next month.
   *
   * The body names the referent the way THIS API names people — `{spot: slug}`
   * or `{handle}`, exactly one — because there is no user id on the wire to put
   * there: `SpotDetail.author_handle` is deliberately `null` for anybody with
   * their public page switched off, and those people can be blocked too. The
   * sheet always sends the SLUG, which is the one referent it is certain of.
   *
   * It is the sibling of `spotReport` and not a replacement for it: a report is
   * what makes somebody else's problem stop too, and it stays one press with no
   * confirmation. This one only changes what the person pressing it sees.
   */
  blockMember: { method: 'post', path: '/v1/spots/blocks' },
  /**
   * WHO I HAVE BLOCKED, newest first, and nobody else can read it — the row is
   * readable only by its own author (0121), which is the whole privacy argument
   * of the feature. It is also why the list has to come through the API's own
   * definer: `community_profile_block` hides a blocked person's profile FROM THE
   * BLOCKER, so a plain join would answer the one screen whose job is to undo a
   * block with no name and no handle on it.
   */
  myBlocks: { method: 'get', path: '/v1/spots/blocks' },
  /**
   * LET THEM BACK IN. Idempotent: a row that is not there is the state the
   * caller asked for, so the screen re-reads rather than reasoning about 404.
   */
  unblockMember: { method: 'delete', path: '/v1/spots/blocks/{block_id}' },

  // --- The bell (issue #263) -------------------------------------------------
  /**
   * How many are unread, for the badge on the bell. Counted in the database and
   * never derived from a truncated list, which is why it is a route of its own:
   * a count that disagrees with the screen it links to sends an operator looking
   * for a warning that is not there.
   */
  noticeSummary: { method: 'get', path: '/v1/notifications/summary' },
  /**
   * The two fronts merged, newest first: the studio's warnings (by tenant) and
   * the person's own (by user). The API reads them from two tables with two
   * frontiers and merges them — see `routes/notifications.py`.
   */
  notices: { method: 'get', path: '/v1/notifications' },
  /** One marked read, on whichever front it lives. Idempotent. */
  noticeRead: { method: 'post', path: '/v1/notifications/{notification_id}/read' },
  /** The whole backlog, both fronts, in one gesture. */
  noticesReadAll: { method: 'post', path: '/v1/notifications/read-all' },

  // --- Push (issue #263) ----------------------------------------------------
  /**
   * Whether this phone is registered to be rung, and whether the person wants it.
   * The two travel together because Ajustes reads them as ONE row.
   */
  pushRegistration: { method: 'get', path: '/v1/devices/push-token' },
  /**
   * The Expo token, bound to the credential this app holds. **Upsert, so 200 and
   * never 201**: the app registers on every start and on every rotation.
   */
  pushRegister: { method: 'post', path: '/v1/devices/push-token' },
  /** This phone stops being rung. 204 whether or not there was a row. */
  pushForget: { method: 'delete', path: '/v1/devices/push-token/{token}' },
  /** The PERSON's push switch. Not the device's — see `routes/devices.py`. */
  pushPreferences: { method: 'patch', path: '/v1/devices/preferences' },

  // --- The fleet and its faults (issue #263) ---------------------------------
  /**
   * One piece of kit, with the firmware ITS OWN flights reported (#245).
   *
   * `EquipmentDetailOut` and not the list's row: the two extra fields cost a
   * `GROUP BY` over the logbook, which is why `routes/equipment.py` keeps them off
   * the list model, and why the phone asks for them one sheet at a time.
   */
  equipmentItem: { method: 'get', path: '/v1/equipment/{equipment_id}' },
  /**
   * Every fault of ONE item, open ones first — the API's order, and the phone does
   * not re-sort: a list of breakdowns ordered by date alone buries the unclosed one
   * as soon as there is any history.
   */
  equipmentRepairs: { method: 'get', path: '/v1/equipment/{equipment_id}/repairs' },
  /**
   * The pack's health: cycles, capacity, the cell spread and the TWO thresholds it
   * is read against. The thresholds travel in the answer on purpose
   * (`routes/battery_health.py`), so the phone does not carry a fourth copy of a
   * number this product measured once.
   *
   * It is a route per pack and NOT a field of the list's row, so it is asked for on
   * the sheet: on the list it would be one query per battery.
   */
  batteryHealth: { method: 'get', path: '/v1/equipment/{equipment_id}/battery-health' },
  /**
   * The aircraft's accumulated time and whether its service is due. Same shape of
   * decision as the health above: a `GROUP BY` over `flights` per row.
   */
  aircraftHours: { method: 'get', path: '/v1/equipment/{equipment_id}/hours' },
  /**
   * The recorded services. Read for ONE fact the hours cannot give: the date of the
   * last one, which is what makes the studio's grey question answerable — «did that
   * repair include the service?» only applies to a fault closed AFTER it.
   */
  equipmentMaintenance: { method: 'get', path: '/v1/equipment/{equipment_id}/maintenance' },
  /**
   * Record a fault, from where it broke. No plan gate and no quota, deliberately:
   * charging for recording what broke pushes people not to record it.
   */
  reportRepair: { method: 'post', path: '/v1/repairs' },
  /**
   * Put the item back into service. Its OWN route and not a `PATCH` with the whole
   * body — a button that had to resend the entire breakdown in order to close it
   * can silently rewrite what failed with whatever was on the screen. Reopening IS
   * an edit and is not offered here.
   */
  closeRepair: { method: 'post', path: '/v1/repairs/{repair_id}/close' },

  // --- Proyectos, clientes y storyboard (issue #263, oleada 68, carril p) ----
  /**
   * The studio's work, newest first — the API's order, and the phone does not
   * re-sort. `client_name` travels resolved on each row (`routes/projects.py`
   * joins the names in ONE query), which is what lets a list of thirty projects
   * name their clients without reading the client book beside it.
   */
  projects: { method: 'get', path: '/v1/projects' },
  /**
   * ONE project, read again by its id — the shape `shoot` already argues for: a
   * deep link into `/studio/proyectos/<id>` has no list behind it. The row is the
   * same `ProjectOut` the list hands out, and it is asked for anyway because the
   * sheet must not depend on a list having been visited first.
   */
  project: { method: 'get', path: '/v1/projects/{project_id}' },
  /**
   * The full record of a project's client, or `null`. It exists so a sheet can
   * print the contact and the CIF without reading the whole book and searching
   * inside it — `routes/projects.py` says so in the route's own docstring.
   */
  projectClient: { method: 'get', path: '/v1/projects/{project_id}/client' },
  /**
   * The frames of one project, `ORDER BY position`, with the vocabularies that
   * label them. **Nothing is sorted on the phone**: the position is the storyboard
   * itself, and a second ordering here would be a second authority on which shot
   * comes first.
   *
   * `vocabularies` rides in the same answer for the reason `routes/storyboard.py`
   * gives — the screen paints exactly what the API accepts, from one list. They
   * arrive in SPANISH whatever the reader's language, which the web has too: they
   * are `aerset_domain.storyboard`'s own tables and there is no per-locale copy
   * of them anywhere. Reported as a gap rather than translated here.
   */
  storyboard: { method: 'get', path: '/v1/projects/{project_id}/storyboard' },
  /**
   * The BYTES of one sketch. Not called through `openapi-fetch`: a body that is a
   * JPEG is not JSON, so it is downloaded to the cache with the credential in a
   * header (`src/projects/sketch.ts`) and handed to `<Image>` as a `file://`.
   * Declared here all the same, so the contract guard watches the address the
   * phone really opens — the rule `documentFile` writes down.
   */
  sketchFile: { method: 'get', path: '/v1/storyboard/{frame_id}/sketch' },
  /**
   * The client book, folded by name — the API's order (`lower(name)`), so nothing
   * is sorted here. `project_count` arrives on each row from ONE `GROUP BY`, which
   * is what turns an address book into a history.
   *
   * `warnings` travels inside the 200 and is NOT a validation error: a check digit
   * that does not add up says something does not add up, not what — see
   * `ClientWarningOut`.
   */
  clients: { method: 'get', path: '/v1/clients' },
  /** ONE client, by id, for the same reason `project` is asked for by id. */
  client: { method: 'get', path: '/v1/clients/{client_id}' },
  /**
   * THE WORK DONE FOR ONE CLIENT, and it is a real route again.
   *
   * It used to be skipped here on purpose: its `response_model` was `list[dict]`,
   * so the generated client typed it as `{ [key: string]: unknown }[]` and every
   * field would have been a hand-written cast on the one screen that prints
   * somebody's history — the sheet filtered the typed `/v1/projects` instead and
   * this comment reported the gap. Contract **1.9.0** answers `ClientProjectOut`:
   * six keys, `status` as the union of the six values, nothing cast.
   *
   * Asking the route rather than filtering the whole register is also one read of
   * the right size: `/v1/projects` returns every project of the studio to paint
   * the handful belonging to one client.
   */
  clientProjects: { method: 'get', path: '/v1/clients/{client_id}/projects' },

  // --- The assistant (issue #263, wave 68, lane q) ---------------------------
  /**
   * The conversations this person can open: their own and the ones a colleague
   * SHARED with the studio. `mine` is what decides whether the sheet offers to
   * rename and delete or only to read — a frontier the API sets (0076) and this
   * screen repeats rather than invents.
   */
  agentSessions: { method: 'get', path: '/v1/agent/sessions' },
  /** One conversation, oldest first, so reopening it restores what was said. */
  agentTranscript: { method: 'get', path: '/v1/agent/sessions/{session_id}/messages' },
  /** A name, once one knows what the thread was about. Empty gives the default. */
  agentRenameSession: { method: 'patch', path: '/v1/agent/sessions/{session_id}' },
  /**
   * HARD deletion, no recycle bin — the reasoning is in `routes/agent.py` and it
   * is the one this app must not soften: a transcript is the most sensitive
   * thing this product stores.
   */
  agentDeleteSession: { method: 'delete', path: '/v1/agent/sessions/{session_id}' },
  /**
   * A thumb on one answer. **The vote is sent the moment it is pressed** and the
   * reason is not asked for here (`DESIGN.md`): a click that opens a form is a
   * click nobody makes.
   */
  agentFeedback: { method: 'post', path: '/v1/agent/messages/{message_id}/feedback' },
  /**
   * ONE TURN, STREAMED. Declared here so the contract guard watches the address,
   * and **not called through `openapi-fetch`**: its body is `text/event-stream`
   * and not JSON, so `src/assistant/stream.ts` opens it with `expo/fetch` and
   * reads the frames as they arrive — the same split `documentFile` and
   * `spotTrackDownload` already made for bytes that are not JSON.
   */
  agentChatStream: { method: 'post', path: '/v1/agent/chat/stream' },
  /**
   * The same turn, answered whole. It is the FALLBACK of the one above and not a
   * second feature: same gate, same persistence, same billing (`_prepare_turn`
   * and `_persist_turn` are shared), so a runtime with no streaming body loses
   * the words arriving one by one and nothing else.
   */
  agentChat: { method: 'post', path: '/v1/agent/chat' },

  // --- Cuenta, plan, bolsa y soporte (issue #263, oleada 68, carril r) -------
  /**
   * WHO IS ON THE OTHER END, read for the two fields the credential does not
   * carry on the phone: the address one signs in with and the person's id.
   *
   * Since contract **1.9.0** it publishes the person's `name`, their
   * `preferred_language` and `notices_by_email` as well, so `/studio/cuenta` on
   * the phone prints all three instead of saying where they are read. Both
   * preference columns are still Better Auth's (`user."preferredLanguage"`,
   * 0096, and `user.notices_by_email`, 0117); what changed is that the API is now
   * a declared writer of them, through the one route below, and not that a second
   * uncoordinated hand appeared.
   */
  me: { method: 'get', path: '/v1/me' },
  /**
   * THE PERSON'S OWN TWO SWITCHES: the language they are written to in, and
   * whether the bell also sends mail.
   *
   * A PATCH with a partial body, and **an EMPTY body is a 422** with key
   * `preferences.nothing_to_change` — deliberately, because answering 200 would
   * say something had been done. So the screen never sends `{}`: each row sends
   * the one field it changed.
   *
   * `preferred_language` is a `Literal` at the edge, so a value we do not serve
   * is a 422 from the border and never a 500 out of the `CHECK` of 0096.
   *
   * Not the same door as `pushPreferences` (`PATCH /v1/devices/preferences`) and
   * they are not merged: this is about a PERSON and that one about a HANDSET, and
   * a person signs in on two phones.
   */
  mePreferences: { method: 'patch', path: '/v1/me/preferences' },
  /**
   * WHAT LEAVING WOULD TAKE, counted by the same function that deletes
   * (`app_account_deletion_plan()`, migration 0069). It is asked for BEFORE the
   * confirmation and never after: a confirmation that only says «esto es
   * irreversible» informs nobody, and the studio's own island refuses to arm its
   * button while this call has not answered — the phone does the same.
   */
  deletionPreview: { method: 'get', path: '/v1/account/deletion-preview' },
  /**
   * The one irreversible operation in the product. It is called ONLY after a
   * confirmation whose two buttons weigh the same (`DESIGN.md`, AEPD rule), and
   * the app unlinks itself afterwards: the credential's owner no longer exists,
   * so every later call would be a 401 anyway.
   */
  deleteAccount: { method: 'delete', path: '/v1/account' },
  // NO `/v1/billing/*` here at all since 2026-10-01 (build 5, App Store review of
  // 0.4.0): guideline 3.1.1 — and Google Play's payments policy, the same rule
  // for digital goods — forbids an app from showing prices, other plans or the
  // way to pay for a digital subscription bought outside the store. The plan
  // screen paints the CURRENT plan and what it includes, off `/v1/tenant`, and
  // nothing else; `src/i18n/no-sale.test.ts` keeps the copy honest.
  /**
   * THE COMMUNITY BOARD. Reading it is free on all four plans and so is applying
   * — `routes/job_board.py` says the absence of a gate here is the community's
   * thesis. What the plan gates is PUBLISHING, which answers 402 with the whole
   * sentence.
   */
  board: { method: 'get', path: '/v1/bolsa/tablon' },
  /**
   * WHAT SENDING WOULD COPY, and the consent sentence under the button. **Served
   * and never written into a screen**: the row is stored byte for byte with the
   * text that was shown, so a copy in this app's catalogue would make the
   * database record a yes to words the phone never displayed.
   */
  boardProjection: { method: 'get', path: '/v1/bolsa/tablon/{posting_id}/proyeccion' },
  /** Applying, which is the act that freezes that projection. Free on all plans. */
  apply: { method: 'post', path: '/v1/bolsa/tablon/{posting_id}/postulacion' },
  /**
   * The person's own applications, read so a card cannot offer «postularme» for
   * something already sent. It is the PERSON's list and not the studio's
   * (`app_current_user()`), which is why it is asked for beside the board.
   */
  myApplications: { method: 'get', path: '/v1/bolsa/postulaciones' },
  /** The studio's own adverts, in every state. Reading them is not gated. */
  ownPostings: { method: 'get', path: '/v1/bolsa/anuncios' },
  /**
   * Draft → published. **This is the plan's door**: FREE and BASIC answer 402
   * with a sentence that already says applying stays free, and the phone paints
   * that sentence in grey rather than writing a second one.
   */
  publishPosting: { method: 'post', path: '/v1/bolsa/anuncios/{posting_id}/publicacion' },
  /**
   * Closing, which is the only way a posting ever ends — there is no `DELETE`,
   * and that is what keeps the applications already sent meaning something.
   */
  closePosting: { method: 'post', path: '/v1/bolsa/anuncios/{posting_id}/cierre' },
  /** The person's own support threads, resolved ones included. */
  supportTickets: { method: 'get', path: '/v1/support/tickets' },
  /**
   * Opening one. The subject and the first message go in the same gesture,
   * because a ticket with no message is an empty row in an inbox and whoever
   * opened it would believe they had told us something. `path` is the only
   * context the client contributes; the plan and the environment are the
   * server's.
   */
  openSupportTicket: { method: 'post', path: '/v1/support/tickets' },
  /**
   * «Rodando» (#341): the live state of one shoot — wind against the aircraft's
   * limit, light, NOTAM, Kp, frequencies, the ages of every source and the alerts
   * of types 2-6. Behind the per-ACCOUNT switch (`Me.live_mode`): without it, 403
   * `live.not_enabled`. Polled every `refresh_s`, bounded to 30-60 s by the screen.
   */
  live: { method: 'get', path: '/v1/shoots/{shoot_id}/live' },
  /** The shoot's checklist by PHASE (before take-off / in flight / after landing). */
  liveChecklist: { method: 'get', path: '/v1/shoots/{shoot_id}/live/checklist' },
  /**
   * #371: one «está aquí» line per piece assigned to the shoot (idempotent), and the
   * checklist — read when the screen opens, so a scanned label finds its line offline.
   */
  liveKit: { method: 'post', path: '/v1/shoots/{shoot_id}/live/checklist/kit' },
  /**
   * #371: the piece a scanned short code names, to say WHICH is not on the shoot.
   * Another studio's code is the same 404 as a code nobody has.
   */
  equipmentByCode: { method: 'get', path: '/v1/equipment/by-code/{code}' },
  /**
   * The visible traffic (adsb.lol + OGN) and the traffic alert, every ten seconds.
   * The alert rides here and not on `/live`: the API's traffic cache is per process.
   */
  liveTraffic: { method: 'get', path: '/v1/shoots/{shoot_id}/traffic' },
  /** The zones over the point, WITH their rings, for the command post's map. */
  liveAirspace: { method: 'get', path: '/v1/geo/airspace' },
  /** Start the shoot's session: one open session per shoot, a second start is 409. */
  sessionStart: { method: 'post', path: '/v1/shoots/{shoot_id}/sessions' },
  /** The session already open on this shoot, if any (another device may have started it). */
  sessionActive: { method: 'get', path: '/v1/shoots/{shoot_id}/sessions/active' },
  /**
   * One alert or one checklist mark, with the DEVICE's time — a mark made with no
   * signal is sent later with the time it was made.
   */
  sessionEvent: { method: 'post', path: '/v1/shoots/{shoot_id}/sessions/{session_id}/events' },
  /** End it. It PROPOSES a logbook entry and writes no flight. */
  sessionEnd: { method: 'post', path: '/v1/shoots/{shoot_id}/sessions/{session_id}/end' },
  /** What this person hears: premium or system voice, the minutes, the preferences. */
  voiceStatus: { method: 'get', path: '/v1/live/voice' },
  /** The pilot's own style, parte cadence and premium switch. */
  voicePreferences: { method: 'put', path: '/v1/live/voice/preferences' },
  /**
   * One ANNOUNCER phrase in the premium voice, as `audio/mpeg`. It takes a reason and
   * typed facts, never text: the API speaks only what its own announcer composes.
   */
  voiceSpeak: { method: 'post', path: '/v1/live/voice/speak' },
  /** «Preguntar»: a recorded question (premium) or typed text, answered by the assistant. */
  voiceAsk: { method: 'post', path: '/v1/live/voice/ask' },
  /**
   * The same question told AS IT HAPPENS (Server-Sent Events): the transcription,
   * the assistant's own consultations, the answer's text, the voice being made.
   * `voiceAsk` stays: it is what this screen falls back to, and build 5 calls it.
   */
  voiceAskStream: { method: 'post', path: '/v1/live/voice/ask/stream' },
  /**
   * The site filmed before take-off (#370): ≤ 30 s of muted video and up to four
   * keyframes, multipart, on an OPEN session. The worker reads it and proposes
   * checklist lines; the pilot ticks them.
   */
  preflightVideoUpload: {
    method: 'post',
    path: '/v1/shoots/{shoot_id}/sessions/{session_id}/preflight-videos',
  },
  /** The session's clips, polled every ~4 s while one is queued or being read. */
  preflightVideos: {
    method: 'get',
    path: '/v1/shoots/{shoot_id}/sessions/{session_id}/preflight-videos',
  },
  /**
   * One keyframe, behind the credential: downloaded with the header to the cache
   * (`src/live/preflight-video.ts::fetchFrame`), the sketch's measured path.
   */
  preflightFrame: {
    method: 'get',
    path: '/v1/shoots/{shoot_id}/preflight-videos/{video_id}/frames/{frame_id}',
  },
  /** «Quitar el vídeo»: the clip, its frames and its reading. 204. */
  preflightVideoRemove: {
    method: 'delete',
    path: '/v1/shoots/{shoot_id}/preflight-videos/{video_id}',
  },
  /**
   * «Rodando»'s TOWER (#372): the crew channel of an open session. The log (newest
   * messages or those after `after`), who is here and what the studio's notes get —
   * read only while the live socket is down (ADR-059), which pushes it otherwise.
   */
  towerMessages: { method: 'get', path: '/v1/shoots/{shoot_id}/sessions/{session_id}/messages' },
  /** A crew call (closed list, a sector for traffic, ≤ 80 for «other») or a chat line. */
  towerSend: { method: 'post', path: '/v1/shoots/{shoot_id}/sessions/{session_id}/messages' },
  /**
   * «Compartir con la tripulación» (migration 0160): ONE «Preguntar» answer of mine
   * (`{message_id}` = `AskOut.message_id`) copied into the tower log; 201, or 200 with
   * the same row when it was already shared. Shown, never spoken.
   */
  towerShareAnswer: {
    method: 'post',
    path: '/v1/shoots/{shoot_id}/sessions/{session_id}/shared-answers',
  },
  /** A push-to-talk note, multipart, ≤ 20 s; transcribed after delivery when there are minutes. */
  towerVoiceNote: {
    method: 'post',
    path: '/v1/shoots/{shoot_id}/sessions/{session_id}/voice-notes',
  },
  /** A note's audio bytes; 410 once its 30 days have passed. */
  towerNoteAudio: {
    method: 'get',
    path: '/v1/shoots/{shoot_id}/sessions/{session_id}/messages/{message_id}/audio',
  },
  /** «I'm here» (the fallback's heartbeat while the live socket is down) or «I'm leaving». */
  towerPresence: { method: 'post', path: '/v1/shoots/{shoot_id}/sessions/{session_id}/presence' },
  /**
   * ADR-059: a one-minute TICKET for «Rodando»'s live WebSocket (`/v1/live/socket` on
   * the API's own host). While that socket is up nothing above is polled: the session,
   * the checklist, the tower, the videos and `/live` + `/traffic` are pushed on it.
   */
  liveSocketTicket: { method: 'post', path: '/v1/shoots/{shoot_id}/live/socket' },
  /** One session by id: the proposal of one that ended while the socket was down. */
  sessionRead: { method: 'get', path: '/v1/shoots/{shoot_id}/sessions/{session_id}' },
} as const;

export type OperationName = keyof typeof OPERATIONS;
