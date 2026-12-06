// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The shape of the app's copy — one interface per screen, exactly the discipline
 * of `apps/web/src/lib/i18n/messages.ts`.
 *
 * ## Why the web's catalogue is not imported instead. MEASURED, on 2026-09-09
 *
 * Three findings, any one of which would be enough:
 *
 * 1. `apps/web` is the root of its OWN pnpm workspace (it has its own
 *    `pnpm-workspace.yaml` and its own lock). This app is a member of the
 *    repository-root workspace, so `apps/web` is not a package it can depend on
 *    without merging two dependency trees that resolve separately today.
 * 2. The catalogue is keyed BY WEB PAGE — `Pages` lists `extension`, `precios`,
 *    `studioApi`… — and its `Messages` interface is `Record<PageKey, …>`. A
 *    phone has other screens, so importing it would give this app four thousand
 *    strings it cannot show and none of the six it needs.
 * 3. `es.ts` and `en.ts` are 5.8k lines each and are imported through the `@/`
 *    alias that Astro's `tsconfig` resolves. Metro would have to be taught that
 *    alias to reach outside the app's own root.
 *
 * So what is REUSED is the format and the vocabulary, not the file: the same
 * `Record<Locale, Messages>` typed record, the same rule that a missing key is a
 * compile error and never a runtime fallback, and `LOCALES` crossed against the
 * web's in `index.test.ts` so the two cannot come to serve different languages.
 *
 * ## NO GLYPH LIVES IN THIS CATALOGUE, and no caps either (wave 69m)
 *
 * A button's label here is a SENTENCE in lower case. The «→ ↗ ↓ ←» that says
 * where an action goes is drawn by `StudioButton`'s `glyph`, and the caps are
 * applied by `textTransform`. Both for the same reason and it is not taste:
 * whatever is in the string is what a screen reader reads. «Cómo llegar ↗» was
 * pronounced «cómo llegar, flecha hacia el nordeste» at the end of the button,
 * and `'FUENTE'` in caps is spelled out letter by letter. `DESIGN.md`,
 * «Jerarquía de acciones», rule (f), and «La versal va en el CSS».
 *
 * A glyph inside a SENTENCE is a different thing and stays: «Ajustes → Enlazar
 * la app» is a path somebody reads, not a control.
 */
import type { components } from '@/api/schema';

/**
 * The document vocabulary, taken from the GENERATED client and never written out.
 *
 * It is the one place in this catalogue where a key set is not ours: labelling a
 * paper is labelling a value of `enums.py`, and there is no vocabulary route for
 * documents the way there is for occurrences. Typing the label table against
 * this union is what turns «somebody has to remember to add the label» into a
 * compile error in both languages.
 */
type DocumentKind = components['schemas']['DocumentKind'];

export interface LinkMessages {
  /** Production web build: the credential is not persisted (A4 of the access dossier). */
  webCredentialNotice: string;
  title: string;
  /** The `// NN` kicker's label, in lower case: the caps come from the CSS. */
  kicker: string;
  intro: string;
  where: string;
  /**
   * WHICH SERVER this build links against (wave 87), printed under the title:
   * «Este móvil enlaza contra · Pruebas (stg) · api.lowlevel.now · Compilación
   * 14 · v0.2.1».
   *
   * It is here and not only in Ajustes because a link code is minted by ONE
   * server and is unknown to the other: both distributions of this app arrive
   * through TestFlight (`testflight` → staging, `production` → production), so
   * scanning the QR of `lowlevel.studio/studio/ajustes` into a staging build
   * fails with «ese enlace ya no vale» — which reads as a broken code and is a
   * person standing in front of the wrong studio.
   */
  server: string;
  /** Why that line is on this screen: the code has to come from that server. */
  serverNote: string;
  /** The heading of the camera half: WHAT it is, not what the button does. */
  scanSection: string;
  scanAction: string;
  scanHint: string;
  /** The way out of the viewfinder. A camera with no way back is a trap. */
  scanClose: string;
  pasteAction: string;
  pasteHint: string;
  /**
   * The SHAPE of the link, as a hint — `aerset://link?code=…` since carril B2.
   * A legacy `aerset://link?token=…` printed by a studio that has not been
   * redeployed is still read (`deep-link.ts`); what the placeholder shows is
   * what is printed today.
   */
  pastePlaceholder: string;
  submit: string;
  cameraDenied: string;
  invalidLink: string;
  checking: string;
  failed: string;
  /**
   * No line at all, which is NOT a bad credential. Its own kicker and its own
   * body because «no se ha podido enlazar» sends somebody to check a credential
   * that is perfectly fine — the distinction `SessionProvider` already draws
   * between a 401 and a `status` of `null`.
   */
  offlineKicker: string;
  offlineBody: string;
  /**
   * This build cannot prove it is our app, so the studio will be asked to link
   * it without a proof (carril C1). A STATE and never an error — the ordinary
   * case is a simulator, the web build, Expo Go or any Android handset while
   * Play Integrity is out of C1 — so it is shown in `info` and it does not stop
   * anybody from trying. Whether the studio accepts it is the server's call
   * (`APP_ATTEST_REQUIRED`), and this phone deliberately does not predict it.
   */
  attestFallbackKicker: string;
  attestFallbackBody: string;
}

export interface FlightsMessages {
  title: string;
  kicker: string;
  detailKicker: string;
  /**
   * The count line over the list, composed: «7 vuelos · 4 h 35 min en total».
   * The singular is a word of its own because a phone shows one flight often
   * enough for «1 vuelos» to be read.
   */
  countFlight: string;
  countFlights: string;
  countTotal: string;
  empty: string;
  /** Why the book is empty and where it fills from. There is no «anotar» here. */
  emptyBody: string;
  failed: string;
  /** The way back from a failed read. */
  retry: string;
  /** The band over a page that is the last one that WAS read. */
  offlineBanner: string;
  /**
   * The right pane of the two-pane logbook, before a flight is chosen. Only ever
   * read on a REGULAR window: a phone pushes the sheet instead of showing it
   * beside the list, so there is no pane to fill.
   */
  choose: string;
  chooseBody: string;
  duration: string;
  aircraft: string;
  place: string;
  unknownPlace: string;
  detailTitle: string;
  date: string;
  time: string;
  activity: string;
  notes: string;
  maxAltitude: string;
  maxDistance: string;
  /**
   * Said once under the figures, verbatim from the studio's replay: every height
   * in this product is over the take-off point and never over sea level.
   */
  heightNote: string;
  trackPoints: string;
  /** How many samples a source's line carries: «DJI · 120 muestras». */
  samplesSuffix: string;
  logSource: string;
  /** The chip a flight with a stored black box carries. */
  telemetryTag: string;
  pilot: string;
  battery: string;
  /**
   * The studio's replay words, verbatim: «no guarda telemetría» and NOT «no trae
   * caja negra». Looked at on the phone, the second one sat two rows under
   * «Puntos de la traza · 100» and contradicted it — a flight can carry a log and
   * still store no track, which is exactly the difference the replay explains.
   */
  noTelemetry: string;
  noTelemetryBody: string;
  openReplay: string;
  /** The three blocks of the sheet, in reading order (`02`, `03`, `04`). */
  blockFlight: string;
  blockFigures: string;
  blockBlackBox: string;
  /** «Actividad», the section under the logbook. Nested, because `activity` is
   *  already taken by the FLIGHT's own activity type on the sheet, and a leaf
   *  called twice is two facts under one word. */
  stats: FlightStatsMessages;
}

/**
 * «ACTIVIDAD» — what the logbook adds up over the last twelve months.
 *
 * The studio's own block (`components/flights/ActivityBlock.astro`) takes its copy
 * from `studioPanel.fleet`, «because una frase escrita dos veces es una frase que
 * se corrige una vez». The phone cannot borrow that catalogue — it is the web's —
 * so these are the same words written for the shape a phone draws: three lists of
 * rows, no year grid, no chart.
 *
 * Two words come from elsewhere ON PURPOSE and are not repeated here: the count of
 * a row reuses `countFlight`/`countFlights`, which is what the line above the
 * logbook already prints; and the action of a top-three row is `replay.open`, which
 * is what the flight's own sheet prints on the same button.
 */
export interface FlightStatsMessages {
  /** The section's kicker: «Actividad». */
  kicker: string;
  /**
   * «Los últimos 12 meses», printed with the API's own `range` beside it. The
   * dates are NOT in the string: the route can clamp the window it was asked for,
   * so what it answers is what gets printed.
   */
  window: string;
  /**
   * The kicker over the twelve month rows: «El año, mes a mes».
   *
   * It echoes the heading the studio puts over the SAME data — `activityLabel`,
   * «Un año de vuelo», over `ActivityMap`'s grid of squares — and adds the shape,
   * because a phone reads that year as rows and not as a year-shaped drawing. One
   * subject, two spellings of the same answer, and the word «año» in both so it is
   * recognisable as the block the studio already has.
   *
   * There is no `noMonth` beside the three empty sentences below: the rows are
   * enumerated from the window the API answered, so the list is never partly
   * empty — an empty MONTH is a row saying `0`, which is the whole point of it.
   */
  byMonth: string;
  byAircraft: string;
  byBattery: string;
  byHour: string;
  /**
   * What a list with no rows says, and there are three because they are three
   * different facts. An empty battery list over seven flights means no flight
   * named a pack — the ordinary state of a book somebody typed — and one sentence
   * for all three would hide that.
   */
  noAircraft: string;
  noBattery: string;
  noHour: string;
  /** «sin emparejar»: a pack the aircraft's log names and the inventory does not hold. */
  unpaired: string;
  /** The `h` of the hour list: `08 h`. Never a literal in a component. */
  hourSuffix: string;
  /** The tail of «2 más, fuera de esta lista» — the rows the route itself capped. */
  omitted: string;
  /** The heading of the top three: «Los tres vuelos más largos». */
  topLongest: string;
  /** What a top-three row says INSTEAD of offering the replay. A fact, not a warning. */
  noBlackBox: string;
  /** The window holds no flight at all. Honest: it says what the WINDOW holds. */
  empty: string;
  emptyBody: string;
  /** The read did not arrive. Never a zero — see `ActivityBlock.tsx`. */
  failed: string;
  failedBody: string;
}

/**
 * IMPORTING THE AIRCRAFT'S OWN FLIGHT RECORD, from the phone.
 *
 * ## Two habits of the studio's importer travel verbatim, and one does not
 *
 * The vocabulary is `apps/web/src/lib/i18n/es.ts::flightImport` — «propuesta
 * lista», «ya estaba importado», «no se ha podido leer», «Leído del registro» —
 * because a pilot who read one of those words on the computer must not have to
 * learn a second one on the phone. What does NOT travel is the studio's progress
 * apparatus (a bar, a tally, «guardar todos los que estén listos»): that screen
 * is built for a card of thirty-five records dropped on a desk, and a phone hands
 * over what the person picked in the Files app, one handful at a time.
 *
 * ## The door sentence is copy and its CHOICE is not
 *
 * `doorIos` / `doorAndroid` / `doorOther` are the three sentences of
 * `src/dji-fly/index.ts`; which one is TRUE on this phone is that module's
 * answer, never a `switch` on a screen. They are worded as directions and not as
 * an apology on iOS, and as an explanation on Android — where the platform, and
 * not this app, is what closed the folder.
 */
export interface ImportMessages {
  title: string;
  kicker: string;
  /** The logbook's own action, which is where this screen is reached from. */
  fromLogbook: string;
  /** What the screen does and, above all, what it does NOT do yet. */
  intro: string;

  /** `// 02` — choosing the files. */
  blockPick: string;
  pick: string;
  /** Which files the API can read. The size cap is NOT written: it arrives in the refusal. */
  accepts: string;
  /** The heading of the door sentence, under the picker. */
  doorTitle: string;
  doorIos: string;
  doorAndroid: string;
  doorOther: string;

  /**
   * The count over the picked list: «3 registros elegidos». Singular apart,
   * because one file is the ordinary case on a phone.
   */
  chosenOne: string;
  chosenMany: string;
  remove: string;
  clear: string;
  /** «Subir el registro» / «Subir N registros» — the send, which is a SECOND gesture. */
  uploadOne: string;
  uploadMany: string;
  uploading: string;
  uploadFailed: string;
  /** Said only above twenty: the API's cap, so the screen sends in batches. */
  inBatches: string;

  /** `// 03` — the readings. */
  blockJobs: string;
  empty: string;
  emptyBody: string;
  /** «N sin confirmar», when the screen is reopened over a proposal that is waiting. */
  unconfirmedOne: string;
  unconfirmedMany: string;

  /** The state of one reading, in the studio's own words. */
  statusQueued: string;
  statusRunning: string;
  statusDone: string;
  statusFailed: string;
  statusConfirmed: string;
  statusDuplicate: string;
  /** What is happening while it is read, and that leaving does not lose it. */
  readingBody: string;
  /** Only when the API sent no sentence, which its own contract says it always does. */
  failedFallback: string;
  duplicateBody: string;
  duplicateLink: string;
  /** The kicker of a file the batch refused on its own, with the others going on. */
  refusedKicker: string;
  /**
   * The headline of a reading whose file name is not known.
   *
   * It happens when the ids were resumed from a store written by a build that did
   * not keep the name — and it is a REAL sentence rather than the section's own
   * label, because a card headlined «Las lecturas» inside the section «Las
   * lecturas» tells the reader nothing at all.
   */
  unnamedRecord: string;
  /** A CSV read in the request: it has no job, so there is nothing to confirm here. */
  csvKicker: string;
  csvBody: string;

  /** The proposal's facts, the same labels the flight's sheet uses. */
  date: string;
  time: string;
  duration: string;
  place: string;
  aircraft: string;
  samples: string;
  unknownPlace: string;
  /** «Horas en la zona del despegue (Europe/Madrid). Compruébalas.» */
  timesZoneBefore: string;
  timesZoneAfter: string;
  /** Outside Spain's two zones nothing is converted, and the screen says so. */
  timesNotConverted: string;
  /** Said when the record's serial matched the inventory: the aircraft is settled. */
  aircraftMatched: string;
  /** Only when it did NOT: pick one, and why the record could not. */
  chooseAircraft: string;
  chooseAircraftBody: string;
  noAircraft: string;
  confirm: string;
  confirming: string;
  confirmFailed: string;

  offlineBanner: string;
  retry: string;

  /**
   * The two development-only actions, and they carry catalogue copy for the
   * reason `DevMessages` writes down: the alternative is Spanish inside a `.tsx`,
   * and the rule gets no exception on the screen where it is inconvenient.
   */
  devFollow: string;
  devFollowHint: string;
  devMeasure: string;
}

/**
 * «HOY» — the panel, composed for a field.
 *
 * The screen prints five blocks and only the words that are ITS OWN live here.
 * Everything that carries a judgement is read from the block that owns it —
 * `fly.weather*` and the whole `fly.kp` block for the verdict, `papers.summary*`
 * for the paperwork's line, `notices.*` for the bell's vocabulary, `field.*` for
 * the checklist — which is `DESIGN.md`'s rule that safety copy travels VERBATIM
 * when a section moves. A second wording of «vigila las condiciones» on the home
 * screen is a second opinion about the same weather.
 */
export interface TodayMessages {
  title: string;
  kicker: string;
  lead: string;
  retry: string;
  offlineBanner: string;

  /* ── 02 · The shoot ─────────────────────────────────────────────────────── */
  shootLabel: string;
  /** Nothing today: the diary's next entry, and the way to the whole diary. */
  nextShootBefore: string;
  nextShootNone: string;
  nextShootNoneBody: string;
  openShoots: string;

  /* ── 03 · Here and now ──────────────────────────────────────────────────── */
  hereLabel: string;
  /** Which point was asked about. It is the shoot's location or this phone. */
  herePointShoot: string;
  herePointPhone: string;
  hereNoPoint: string;
  hereNoPointBody: string;
  hereFailed: string;
  hereFailedBody: string;
  openFly: string;

  /* ── 04 · Notices ───────────────────────────────────────────────────────── */
  noticesLabel: string;
  noticesNone: string;
  noticesFailed: string;
  allNotices: string;

  /* ── 05 · Papers ────────────────────────────────────────────────────────── */
  papersLabel: string;
  papersFailed: string;
  papersHorizon: string;
  openPapers: string;

  /* ── 06 · Waiting on this phone ─────────────────────────────────────────── */
  pendingLabel: string;
  pendingNothing: string;
  pendingImportsOne: string;
  pendingImportsMany: string;
  pendingTicks: string;
  openImports: string;
  pendingFailed: string;
}

export interface FieldMessages {
  title: string;
  kicker: string;
  noShootToday: string;
  failed: string;
  progress: string;
  pending: string;
  done: string;
  offlineBanner: string;
  queued: string;
  retry: string;
  /**
   * The done count, written with the studio's own words: `2/22 marcados · 20
   * pendientes`. Three pieces and not one sentence because the two figures come
   * from the list, and a phone's counter has to be able to grow the «sin
   * enviar» chip beside it without re-flowing the line.
   */
  progressMiddle: string;
  progressAfter: string;
  /** The band above the sections when the diary holds more than one shoot. */
  chooseShoot: string;
  /** The chip on the one being shown. */
  selectedShoot: string;
  /** A shoot with no hour written down. `start_time` is nullable in the contract. */
  noTime: string;
  /** Why an empty day is a legitimate answer and where it is decided. */
  noShootTodayKicker: string;
  noShootTodayBody: string;
  /** A shoot with no operational list copied onto it yet — the web's words. */
  noItems: string;
  noItemsBody: string;
  /** The way back from a failed read, on the notice that carries the failure. */
  retryLoad: string;
}

/**
 * PROYECTOS — the studio's work, its shoots and its storyboard.
 *
 * Mirrors `apps/web/src/pages/studio/proyectos/index.astro` and its `[id]`, whose
 * catalogues are `studioProjects` and `studioProject`. What does NOT come across
 * is the half of both screens that WRITES: the eleven-field creation panel, the
 * record's own form with its sixteen-line storyline, and the deletion that takes
 * the shoots with it. A logline is prose somebody composes with the treatment
 * open beside them, and `DESIGN.md` would rather a closed door said so than
 * offer a `<textarea>` on a 393 pt screen — `editedInStudio` is that sentence.
 *
 * **The six statuses are typed against the GENERATED client**, the same
 * discipline `ShootsMessages` gets below: a seventh state added to `enums.py` is
 * a compile error in both languages instead of a card wearing a wire value.
 *
 * The storyboard's OWN vocabulary is deliberately absent. `GET
 * /v1/projects/{id}/storyboard` serves `vocabularies` beside the frames —
 * «Dron», «Plano general», «Hora dorada» — and the web paints those labels off
 * the wire for the reason `routes/storyboard.py` gives: the screen shows exactly
 * what the API accepts, from one list. A second copy here would be a second
 * authority on a vocabulary that is not ours.
 */
type ProjectStatusKey = components['schemas']['ProjectStatus'];

export interface ProjectsMessages {
  title: string;
  kicker: string;
  /** What this screen is FOR, and what it does not do. */
  lead: string;
  /** «3 proyectos». The singular is its own word: one is the common case. */
  countProject: string;
  countProjects: string;
  empty: string;
  emptyBody: string;
  failed: string;
  retry: string;
  offlineBanner: string;
  statuses: Record<ProjectStatusKey, string>;
  /** No client is a legitimate state and not an oversight. The web's own word. */
  noClient: string;
  /** The tag beside a client that is free text from before migration 0065. */
  noRecordTag: string;
  /** The chip on a card: «3 rodajes». */
  shootCount: string;
  shootCountOne: string;
  /** «sin rodajes», which is a fact about the project and not a missing figure. */
  noShoots: string;

  // --- the sheet ------------------------------------------------------------
  detailKicker: string;
  statusLabel: string;
  clientLabel: string;
  createdLabel: string;
  updatedLabel: string;
  loglineLabel: string;
  storylineLabel: string;
  /** Whether this project names its client on `/p/<slug>`, and why not. */
  portfolioTitle: string;
  namedBefore: string;
  namedAfter: string;
  confidentialSaid: string;
  clientDoesNotAllow: string;
  noClientNoName: string;
  /** Where a project is written, corrected and deleted: not here. */
  editedInStudio: string;

  // --- its shoots -----------------------------------------------------------
  shootsTitle: string;
  shootsEmpty: string;
  shootsEmptyBody: string;

  // --- its client -----------------------------------------------------------
  clientTitle: string;
  clientEmpty: string;
  openClient: string;

  // --- its storyboard -------------------------------------------------------
  storyboardTitle: string;
  storyboardEmpty: string;
  storyboardEmptyBody: string;
  storyboardFailed: string;
  /** There is no sketch on this frame yet. A fact, not a failure. */
  noSketch: string;
  /** There IS one and this phone could not fetch it. Two different sentences. */
  sketchFailed: string;
  sketchAlt: string;
  /** Where a frame is written, drawn and reordered: not here. */
  boardInStudio: string;
}

/**
 * CLIENTES — the address book, and the work each record holds.
 *
 * Mirrors `apps/web/src/pages/studio/clientes/index.astro` and its `[id]`
 * (`studioClients` / `studioClient`). Same frontier as Proyectos: the creation
 * panel, the record's form and the deletion — which is the screen's only
 * destructive act and the one that has to be READ, because it leaves projects
 * with no client — stay in the studio.
 *
 * `warningKicker` is the only word this catalogue owns about the CIF: the
 * sentence itself travels inside the API's own 200 (`routes/clients.py`,
 * `ClientWarningOut`) and is painted as it arrives, exactly as `[id].astro`
 * paints it. A second sentence here would be this app judging a check digit.
 */
export interface ClientsMessages {
  title: string;
  kicker: string;
  lead: string;
  countClient: string;
  countClients: string;
  empty: string;
  emptyBody: string;
  failed: string;
  retry: string;
  offlineBanner: string;
  /** «2 proyectos» on a row: what turns an address book into a history. */
  projectCount: string;
  projectCountOne: string;
  noProjects: string;
  named: string;
  notNamed: string;

  // --- the sheet ------------------------------------------------------------
  detailKicker: string;
  taxIdLabel: string;
  contactLabel: string;
  emailLabel: string;
  phoneLabel: string;
  addressLabel: string;
  notesLabel: string;
  portfolioLabel: string;
  portfolioBody: string;
  warningKicker: string;
  editedInStudio: string;

  // --- its work -------------------------------------------------------------
  workTitle: string;
  workEmpty: string;
  workEmptyBody: string;
  /** The tag on a piece that is under NDA — the web's `client_confidential`. */
  confidential: string;
}

/**
 * RODAJES — the diary and one shoot's sheet.
 *
 * The register is `/studio/rodajes` and `/studio/rodajes/[id]`, and the words are
 * theirs: `studioShoots` for the list and `studioShoot` for the sheet, copied
 * without editing a sentence. The nesting mirrors that catalogue's — one object
 * per block of the sheet — because a phone shows fewer blocks than the web and a
 * flat bag of forty keys would give no clue about which block a missing word
 * belongs to.
 *
 * **The five statuses are typed against the GENERATED client** and never written
 * out, the same discipline `DocumentKind` gets above: labelling a shoot's state is
 * labelling a value of `enums.py`, so a sixth state added to the API is a compile
 * error in both languages instead of a card with a wire value on it.
 *
 * The two crew roles are written out because they are two, and the vocabulary
 * route that exists for occurrences does not exist for crew — the pair mirrors
 * `CREW_ROLES` of `apps/web/src/lib/forms.ts`, which mirrors `enums.py`.
 */
type ShootStatusKey = components['schemas']['ShootStatus'];

export interface ShootsMessages {
  title: string;
  kicker: string;
  /** What this screen is FOR, and what it does not do. */
  lead: string;
  /** The two groups the phone splits the diary into. */
  upcoming: string;
  past: string;
  /** The studio's five words for a shoot's state. */
  statuses: Record<ShootStatusKey, string>;
  /** `NOC` on a card, the studio's abbreviation for a night flight. */
  night: string;
  /** A shoot with no hour written down. `start_time` is nullable. */
  noTime: string;
  /**
   * The permits badge, in the studio's own singular and plural. English keeps one
   * word for both and the pair stays anyway, so the screen picks with the same
   * expression in the two catalogues — review #164's finding, kept.
   */
  overdueOne: string;
  overdueMany: string;
  pendingOne: string;
  pendingMany: string;
  upToDate: string;
  /** What the row carries besides the paperwork: how much kit and how many people. */
  countEquipmentOne: string;
  countEquipmentMany: string;
  countCrewOne: string;
  countCrewMany: string;
  /** How far away the shoot is, as the sheet says it. */
  daysToBefore: string;
  daysToAfter: string;
  /** `{n}` is the number of days; one template, because a prefix that is empty in one language is a hole the catalogue guard rightly refuses. */
  daysAgoTemplate: string;
  /** The one day that is neither: today. */
  daysToday: string;
  empty: string;
  emptyBody: string;
  emptyPast: string;
  failed: string;
  notFound: string;
  retry: string;
  offlineBanner: string;
  operation: {
    kicker: string;
    date: string;
    window: string;
    location: string;
    maxHeight: string;
    operationType: string;
    operator: string;
    ownOperator: string;
    notes: string;
    /**
     * «Volar aquí en esta localización» — the way from a shoot to the airspace.
     *
     * It says «esta localización» and not «este punto» on purpose: the phone hands
     * `/fly` no coordinate (see that screen — it takes none), so what opens is the
     * lookup for where the PHONE is standing. The wording promises the section and
     * not a point, and since wave 68 that is a property of THIS screen rather
     * than of the fly one: `/fly` reads `?lat&lon` now, and `ShootDetailOut`
     * carries `location_id` and `location_name` with no coordinate to hand it.
     * The note says where the point IS one tap away.
     */
    flyHere: string;
    flyHereNote: string;
    /**
     * The note for the OTHER case, and there are two of them now.
     *
     * `ShootDetailOut` carries `location_lat`/`location_lon` since contract
     * 1.9.0, so where the shoot's location is pinned the button really does hand
     * `/fly` that point and the note says so. Where it is not — a location
     * written down by name and never marked, which is ordinary — `flyHereNote`
     * still applies word for word: the screen opens for where the PHONE is, and
     * the note says where the point would be. Two sentences because they are two
     * different promises, and one of them would be false in the other case.
     */
    flyHerePointNote: string;
    /** The coordinate row of the operation block, when there IS one. */
    coordinate: string;
  };
  gear: {
    kicker: string;
    weightNote: string;
    empty: string;
    /** The assigned kit that is broken or in the workshop. The API writes the list. */
    warningsLabel: string;
    warningsAfter: string;
  };
  crew: {
    kicker: string;
    empty: string;
    signs: string;
    noCompetency: string;
    rolePilot: string;
    roleObserver: string;
  };
  checklist: {
    kicker: string;
    /**
     * The done count, in the studio's words: `2/22 marcados · 20 pendientes`.
     * Three pieces and not a sentence, for the reason `FieldMessages` writes down.
     */
    progressMiddle: string;
    progressAfter: string;
    queued: string;
    retry: string;
    done: string;
    pending: string;
    empty: string;
    emptyBody: string;
  };
  assistant: {
    kicker: string;
    /**
     * The lead, and it travels VERBATIM from `apps/web/src/lib/i18n` — including
     * «no es asesoramiento legal», which is safety copy and is never paraphrased
     * when a section moves (`DESIGN.md`). Three pieces because the middle one is
     * the part the web emphasises.
     */
    leadBefore: string;
    leadStrong: string;
    leadAfter: string;
    cta: string;
    generating: string;
    failed: string;
    unexpected: string;
    /** The model is not wired up: the web's own words for a stub answer. */
    preliminary: string;
    sources: string;
  };
}

/**
 * The labels of the eleven classes of bell, keyed as the WEB keys them.
 *
 * The vocabulary is `apps/web/src/lib/i18n/es.ts::studioNotifications.kinds`,
 * verbatim, and the field names are that object's field names on purpose: each
 * one names the SECTION a notice is about («Libro de vuelo», «Baterías»), which
 * is what makes a kicker over a card worth reading. Two surfaces naming the same
 * eleven things separately is how they come to name them differently, and
 * `test_notice_kinds_are_named.py` crosses BOTH maps against the code that
 * writes the kinds, so a twelfth kind fails on the phone too.
 *
 * A kind that is not in the map prints ITSELF, in the monospace — the same last
 * resort the web's inbox takes, and the same reading `RoleMessages` gives an
 * unknown role. A bell that swallows a warning is worse than one that shows a
 * wire value.
 */
export interface NoticeKindLabels {
  documentation: string;
  subscription: string;
  /** Un aviso escrito por la plataforma y difundido desde el panel. */
  platform: string;
  jobAlert: string;
  logbook: string;
  export: string;
  training: string;
  equipment: string;
  batteries: string;
  community: string;
  occurrence: string;
}

/**
 * The bell, which on a phone is a screen of its own reached from the header.
 *
 * The register is `/studio/notificaciones`: the two fronts merged, newest first,
 * each row saying which section it is about and when. What a phone adds is the
 * sentence for a notice whose `href` leads somewhere this app does not have —
 * most of the studio — because on the web every link works and here most of them
 * do not, and a tap that does nothing is worse than one that explains itself.
 */
export interface NoticesMessages {
  title: string;
  /** The `// NN` kicker's label, in lower case. */
  kicker: string;
  /**
   * What the bell in the header announces to a screen reader. Composed with the
   * count when there is one, because «Avisos» alone hides the whole reason the
   * badge is drawn.
   */
  bell: string;
  /** The word after the number, both on the badge's label and on a card. */
  unread: string;
  /** The quiet action over the list. Lower case: the caps come from `TYPE`. */
  markAll: string;
  /** In flight. */
  markingAll: string;
  empty: string;
  /** Why an empty bell is an ANSWER and not a failure. */
  emptyBody: string;
  failed: string;
  retry: string;
  /** The band over a list that is the last one that WAS read. */
  offlineBanner: string;
  /**
   * The kicker of the notice about a notice: this one lives in the studio. Its
   * own sentence rather than a disabled row, because the pilot has to know the
   * thing exists and where to go for it.
   */
  inTheStudio: string;
  inTheStudioBody: string;
  openInStudio: string;
  /** Under a minute. There is no «hace 0 min». */
  justNow: string;
  /** `{n}` */
  minutesAgo: string;
  /** `{n}` */
  hoursAgo: string;
  /** `{n}` */
  daysAgo: string;
  kinds: NoticeKindLabels;
  /**
   * Ajustes, the phone's own section: whether THIS handset rings. The row is
   * about the device and the switch it flips is also the person's — see
   * `routes/devices.py`, which is the one writer of that column.
   */
  pushRow: string;
  pushOn: string;
  pushOff: string;
  /** The OS said no, and only the OS can take that back. */
  pushDenied: string;
  pushDeniedBody: string;
  /**
   * Expo Go, which since SDK 53 carries no remote push channel at all — the
   * installed application is Expo Go, so a token minted there rings the wrong
   * app. Said out loud instead of showing a button that fails.
   */
  pushUnavailable: string;
  pushUnavailableBody: string;
  /**
   * A build of OURS (dev client, TestFlight, store) that carries no Expo project
   * id in either of the two places Expo looks. Nobody can fix that from this
   * screen, so the row says where it IS fixed: in the build.
   */
  pushUnconfigured: string;
  pushUnconfiguredBody: string;
  /** A simulator or a platform with no push at all — nothing to configure. */
  pushUnsupported: string;
  pushUnsupportedBody: string;
  pushEnable: string;
  pushDisable: string;
  pushBusy: string;
  /** What a push carries, and what it deliberately does not. */
  pushExplained: string;
  /**
   * The way OUT of `denied`, and the one state whose button does not live in
   * this app.
   *
   * The row used to offer nothing there, under the rule that a button which
   * cannot work is worse than none. The rule stands and it does not reach this
   * case: `Linking.openSettings()` does work, and it is the only door left to
   * somebody who once said no — the OS never asks twice.
   */
  pushOpenSettings: string;
  /**
   * The nudge in the bell's own list, for the two states somebody can still do
   * something about.
   *
   * It exists because of a hole measured on 2026-09-21: a phone that was ALREADY
   * linked and gets the app reinstalled cold-starts linked, and the cold start
   * deliberately does not ask (iOS spends that dialogue once ever). So the
   * permission stays undetermined and the only place that said so was a row in
   * Ajustes nobody had a reason to open.
   */
  pushNudgeKicker: string;
  /** Undetermined, or registered against nothing: one tap fixes it. */
  pushNudgeOff: string;
  /** Refused at the OS. The app cannot fix it and says where it is fixed. */
  pushNudgeDenied: string;
  pushNudgeAction: string;
  /**
   * The OS says yes and nothing is listening, with the person's switch on.
   *
   * The half that is TRUE is said out loud — the permission is fine — because
   * the state it used to fold into («apagados», button «encender») asked
   * somebody to repeat what they had just done.
   */
  pushFailed: string;
  pushFailedBody: string;
  pushRetry: string;
}

/**
 * The lock in front of the device credential — carril **A5** of
 * `docs/decisiones/acceso-movil-dossier.md`, decided by the owner on
 * 2026-09-11.
 *
 * One block for two screens, the way `notices` already spans the header's bell
 * and a row of Ajustes: the row that turns it on and the «Desbloquear» screen
 * that appears when the OS said no have to use the SAME words for the same
 * thing, or the app names the lock twice.
 */
export interface GuardMessages {
  /** What the OS will ask for, on iOS. Both names, because telling Face ID from
   * Touch ID needs a second native dependency for one word. */
  methodIos: string;
  /** The same on Android, where the system's own settings say «biometría». */
  methodAndroid: string;
  /** The row's label in Ajustes, per platform. */
  askIos: string;
  askAndroid: string;
  on: string;
  off: string;
  /** The row's value when the handset cannot authenticate at all. */
  unavailable: string;
  unavailableBody: string;
  /** What the lock buys, and what it does not. */
  explained: string;
  turnOn: string;
  turnOff: string;
  /** In flight, while the credential is being rewritten with the flag flipped. */
  busy: string;
  /**
   * The title the OS puts over its OWN dialogue: `kSecUseOperationPrompt` on
   * iOS, the `BiometricPrompt` title on Android. It is copy like any other and
   * therefore lives here and not in `storage.ts`.
   */
  prompt: string;
  /** The `// NN` kicker of the locked screen, in lower case. */
  lockedKicker: string;
  lockedTitle: string;
  /** `{method}` */
  lockedBody: string;
  retry: string;
  unlocking: string;
  /** The dead end: the handset can no longer satisfy the lock it was given. */
  unavailableTitle: string;
  unavailableExplain: string;
  relink: string;
}

export interface SettingsMessages {
  title: string;
  kicker: string;
  studio: string;
  role: string;
  server: string;
  /**
   * WHICH of the three servers that address is (wave 87). The row beside
   * «Servidor» names it — «Producción», «Pruebas (stg)» — because the address is
   * what somebody checks and the name is what they reason with, and the two
   * distributions of this app BOTH arrive through TestFlight: the `testflight`
   * profile of `eas.json` points at staging and the `production` profile at
   * production, so «which one is on this phone» is a question a person really
   * asks and could not answer.
   */
  serverKind: string;
  /** `api.lowlevel.studio`. What a client of this studio is using. */
  serverProduction: string;
  /** `api.lowlevel.now`. Where a TestFlight build points, and where stg data is. */
  serverStaging: string;
  /** A laptop, over the LAN or on the simulator. */
  serverLocal: string;
  /**
   * An address this app has not been taught. A STATE and never an error: naming
   * it «producción» to avoid a blank is the one answer that could get somebody
   * to trust a screen they should not.
   */
  serverUnknown: string;
  unlink: string;
  unlinkExplained: string;
  unlinkLocalOnly: string;
  unlinking: string;
  /** The label of the section `// 02` that presides over the danger block. */
  phone: string;
  version: string;
  build: string;
  /** Which of the studio's credentials this phone holds — its id, never its token. */
  credential: string;
  /**
   * The link carried no `id`, so this phone cannot revoke its own credential
   * (`deep-link.ts`). Said here rather than only in the warning AFTER unlinking.
   */
  credentialNone: string;
  /**
   * WHICH studio's API this credential belongs to (wave 76a). The value beside
   * it is the host itself, so the row reads «Credencial de · api.lowlevel.now».
   *
   * It exists because `eas.json` points builds at two different backends and the
   * keychain now keeps one credential per host: a build that switches explains
   * itself here instead of looking as if it had forgotten the phone.
   */
  credentialHost: string;
  /**
   * The one short line that says the two do not tread on each other, so somebody
   * who installs the other build again does not read a fresh link screen as data
   * lost.
   */
  credentialHostExplained: string;
  /**
   * The confirmation. Two buttons of IDENTICAL weight — the AEPD rule of
   * `DESIGN.md`: that screen exists to obtain a decision, not a yes — so both
   * name their own action and neither is styled as the way out.
   */
  confirmTitle: string;
  confirmBody: string;
  confirmKeep: string;
  confirmUnlink: string;
  /**
   * Appended to the body ONLY when a route recording is half done on the phone.
   * Unlinking keeps it, and it can only be resumed by the same account.
   */
  confirmWalk: string;
  /** The row of Ajustes that opens «Usuarios bloqueados». */
  blocked: string;
}

/**
 * «USUARIOS BLOQUEADOS» — the screen that UNDOES a block (App Review 1.2).
 *
 * Its own interface and not a corner of `spotSheet.block`, for the discipline
 * this file opens with: one interface per screen. The sheet's block copy talks
 * about one person in front of you; this one talks about a LIST, and the two
 * would not be translated by the same hand.
 *
 * **The sentences here carry a second thing the sheet's do not**: what this list
 * is worth knowing at all. It is readable by nobody else (`community_blocks` is
 * visible only to its own author, migration 0121), it is the ONLY way back from
 * a block, and a row with no name on it is not a defect of this screen —
 * somebody with their public page switched off can be blocked, and undoing it
 * must not require them to have one. So `unnamed` is a state and says so.
 */
export interface BlockedMessages {
  title: string;
  /** The `// NN` kicker's label, in lower case: the caps come from the CSS. */
  kicker: string;
  /** The section that holds the list. */
  listLabel: string;
  /**
   * What this screen is, in one line: reversible, private, and silent on the
   * other side. Never a claim about anybody's account.
   */
  explained: string;
  empty: string;
  /** Why an empty list is an ANSWER and not a failure. */
  emptyBody: string;
  /**
   * The row's label when `BlockOut.name` is null. Somebody with no public
   * profile is still blockable, so this is a STATE and not a placeholder for a
   * name that failed to load.
   */
  unnamed: string;
  /** Prefix of the date row: «bloqueado el …». */
  sinceBefore: string;
  unblock: string;
  unblocking: string;
  /** After it commits. Says what comes back, and never «se le ha avisado». */
  unblocked: string;
  failed: string;
  unblockFailed: string;
  retry: string;
  /** The band over a list that is the last one that WAS read. */
  offlineBanner: string;
}

/**
 * A member's role, in the studio's own words.
 *
 * The vocabulary is `apps/web/src/lib/i18n/es.ts::chrome.picker.roles`, verbatim
 * — `owner` → «Titular», `admin` → «Administración», `member` → «Equipo». The
 * catalogue is keyed by the enum's own names, which is what makes it safe: the
 * three strings the API publishes in `MemberRole` never move, and a role the
 * phone does not know is shown as the RAW CODE in the monospace rather than
 * guessed at — the same reading `resolve_specs_source` gives an unknown source.
 */
export interface RoleMessages {
  owner: string;
  admin: string;
  member: string;
}

/**
 * The row of sections, which on a phone is the tab bar.
 *
 * They are SHORTER than each screen's own title on purpose: «Libro de vuelo»
 * does not fit under an icon at 9 pt, and a label that truncates says less than
 * a shorter one that does not. The screen's title still carries the full name,
 * four points below.
 */
export interface TabsMessages {
  /**
   * The field screen's tab. It is «Hoy» and not «Campo» since wave 68: what that
   * screen shows is TODAY'S shoot and nothing else — the diary is filtered by the
   * phone's own calendar — so «hoy» is what the tab is for. «Campo» named the
   * place a pilot happens to be standing in, which is what the tab beside it
   * («Volar») answers.
   */
  field: string;
  /** «Volar aquí»: what applies to the point this phone is standing on. */
  fly: string;
  flights: string;
  /** The rest of the studio, the sections that have no tab of their own. */
  studio: string;
  settings: string;
}

/**
 * The studio's own index — the sections that do not get a tab.
 *
 * `groups` mirrors `apps/web/src/lib/studio-nav.ts`, which is the map of the
 * studio and has FOUR groups; the fifth here is `account`, and it exists for the
 * reason `StudioHeader` already writes down: a phone has no account menu, so
 * without it a whole area of the product would be reachable from nowhere.
 *
 * `sections` and `lines` are keyed by the SAME identifiers, so a section named
 * without a line — or the other way round — does not compile. The keys are the
 * web's `StudioSectionKey` spelling wherever the section exists there, which is
 * what stops the two vocabularies drifting: `occurrences`, `lawCatalogue` and
 * `jobBoard` read oddly on their own and they are the words the web already
 * chose.
 */
export interface StudioGroupMessages {
  panel: string;
  production: string;
  operations: string;
  compliance: string;
  account: string;
}

export type StudioSectionKey =
  | 'community'
  | 'jobBoard'
  | 'projects'
  | 'clients'
  | 'shoots'
  | 'occurrences'
  | 'equipment'
  | 'crew'
  | 'locations'
  | 'papers'
  | 'lawCatalogue'
  | 'training'
  // «Catálogo» came in with the four screens of wave 68, batch 3. It sits in
  // Operación on the web (`studio-nav.ts`, next to Equipo: you look at what to
  // fly with before buying or assigning), and its `copyKey` there is
  // `catalogue` — kept identical here so the two vocabularies cannot drift.
  | 'catalogue'
  // The assistant. On the web it is not a section of `studio-nav.ts` at all: it
  // is an island `Studio.astro` mounts on every page, so it needs no row. A
  // phone has no room for a panel that floats over the screen it is asked
  // about, so here it IS a screen — and a screen with no door is a screen
  // nobody opens. It goes in **Panel**, which is where the web puts «Volar y
  // el asistente»: the group its own file calls «the door, not the work».
  | 'assistant'
  | 'account';

export interface StudioMessages {
  title: string;
  kicker: string;
  /** What this screen is FOR, in one sentence. */
  lead: string;
  groups: StudioGroupMessages;
  /** The section's name, the web's word for it. */
  sections: Record<StudioSectionKey, string>;
  /** One line saying what is inside. Never a promise, never a slogan. */
  lines: Record<StudioSectionKey, string>;
  /**
   * The chip a section with no screen on the phone yet carries. `DESIGN.md`'s
   * honesty rule: a closed door says it is closed, and a CTA to one is worse.
   */
  soon: string;
  /** Where those sections DO open, said once instead of on every row. */
  soonBody: string;
  soonKicker: string;
}

/**
 * THE ASSISTANT, and it is the same conversation as the web's.
 *
 * Mirrors `apps/web/src/components/agent/AgentPanel.tsx`, whose words live in
 * the web catalogue's `agentPanel`. Every sentence that exists there is COPIED
 * verbatim rather than re-written — the disclaimer above all, which is safety
 * copy and travels verbatim when a section moves (`DESIGN.md`), and the plan's
 * cap label, which has to read the same on both screens or the same refusal
 * looks like two different products.
 *
 * **What is NOT here is most of what the screen prints.** The answer is the
 * model's, the 402's counter is written by the function that refuses
 * (`tenancy.py`), a stream error carries its own sentence and a source's title
 * comes from `corpus_documents` in the language its authority published it in.
 * What is copy is the furniture around all four.
 */
export interface AssistantToolLabels {
  projects: string;
  shoots: string;
  equipment: string;
  documents: string;
  flightLog: string;
  lawCatalogue: string;
  aerodromes: string;
  droneCatalogue: string;
}

export interface AssistantMessages {
  title: string;
  kicker: string;
  lead: string;

  // --- the conversations ----------------------------------------------------
  /** `// 02`, and the quiet action that opens the list. */
  conversations: string;
  newConversation: string;
  historyEmpty: string;
  historyEmptyBody: string;
  /** Who else sees this, said where the list is read. The web's sentence. */
  privacy: string;
  /** The chip on a thread its author showed the studio. */
  shared: string;
  /** The chip on somebody else's: it can be read and not continued. */
  readOnly: string;
  /** «de Ana Pérez» — the list mixes both, so the label is always painted. */
  authorPrefix: string;
  open: string;
  /** The way into one conversation, said as a control and not only as a tappable title. */
  openThread: string;
  rename: string;
  renameLabel: string;
  /** Empty gives back the default name, and the field says so underneath. */
  renameHint: string;
  save: string;
  cancel: string;
  delete: string;
  /** The confirmation, in the row and never in a system dialog. */
  deleteConfirm: string;
  sessionsFailed: string;
  transcriptFailed: string;
  /**
   * A deletion that DID NOT happen (wave 80, `borrado-dossier.md` §6.5).
   *
   * The last resort only: the API's own `detail` is preferred when there is
   * one, and this is what is left when the call never reached a server.
   */
  deleteFailed: string;
  retry: string;
  offlineBanner: string;

  // --- the thread -----------------------------------------------------------
  emptyLead: string;
  emptyExamples: string;
  thinking: string;
  consultingPrefix: string;
  toolLabels: AssistantToolLabels;
  consultedLabel: string;
  truncatedNotice: string;
  /** Under the buttons of a question the assistant asked (the `ask` event, wave 92). */
  askPick: string;
  /** …when a typed answer is fine too (`free_text`). */
  askPickOrType: string;
  /** The `.text-meta` label over a plan cap. NOT a breakdown — `DESIGN.md`. */
  planCapLabel: string;
  /**
   * The app's OWN sentence for a 402 — never the API's, which names the plans
   * above. No price, no plan, no where or how (`no-sale.test.ts`).
   */
  planCapReached: string;
  planCapSupport: string;
  unavailable: string;
  unfinished: string;
  connectionLost: string;
  placeholder: string;
  inputLabel: string;
  send: string;
  /** Verbatim from the web. It is the sentence the product is required to say. */
  disclaimer: string;
  sourcesLabel: string;
  sourceUntitled: string;
  /** «¿te ha servido?» and the two thumbs, which carry NO colour. */
  feedbackQuestion: string;
  usefulLabel: string;
  notUsefulLabel: string;
  feedbackThanks: string;
}

/**
 * «Volar aquí» — what applies to the point this phone is standing on.
 *
 * Mirrors `apps/web/src/pages/studio/volar.astro` in its question and the shoot's
 * `operaciones.astro` + `meteo.astro` in its answer: those two are where the web
 * prints an airspace lookup and a weather verdict, and this screen asks the same
 * five routes of `routes/geo.py` for one coordinate.
 *
 * **The safety copy travels VERBATIM from `apps/web/src/lib/i18n`** — the three
 * verdict sentences of `weather.window`, its ceiling, and the whole Kp block.
 * `DESIGN.md`: «safety copy travels verbatim when sections move — never
 * paraphrase fail-closed wording». What a zone DEMANDS is not here at all: it is
 * ENAIRE's own sentence and it arrives on the wire.
 */
export interface FlyKpMessages {
  label: string;
  explanation: string;
  planetary: string;
  scaleLabel: string;
  quiet: string;
  scales: { G1: string; G2: string; G3: string; G4: string; G5: string };
  observedBefore: string;
  observedAfter: string;
  unavailableLabel: string;
  unavailableBody: string;
  ceiling: string;
}

/**
 * THE MAP KIT'S WORDS (`src/map/*`).
 *
 * It is a slice and not a screen because the kit is mounted by several: «Volar
 * aquí» today and the coming «alta de spot». It travels as a PROPERTY, the way
 * the studio's own islands take their copy, so a component of the kit never
 * reaches into the session for a sentence.
 *
 * **The two licence lines are NOT here.** The IGN's credit and the base map's
 * are not copy: they are the wording their licences demand, they live in
 * `src/map/style.ts` next to the URLs they belong to, and they are crossed
 * against `apps/web` character by character. A translated attribution is an
 * attribution nobody can audit.
 */
export interface MapMessages {
  /** What the square IS, for whoever cannot see it, on «Volar aquí». */
  flyLabel: string;
  /** The same, on the pin picker. */
  pickerLabel: string;
  /** While the base style is downloading. */
  loading: string;
  /** It did not download. The screen keeps every word it had. */
  unavailable: string;
  /** The satellite toggle, in lower case: the caps come from the CSS. */
  orthophotoOn: string;
  orthophotoOff: string;
  /** How the picker works, said once and not per control. */
  pickerHint: string;
  /** No point chosen yet, where the coordinates would be. */
  noPoint: string;
  /** The crosshair mode, by what pressing it DOES. */
  adjustStart: string;
  adjustStop: string;
  /** In lower case; the `→` is drawn by the button. */
  useMyPosition: string;
  /** The permission was refused: there is nothing wrong, there is a closed door. */
  permissionDenied: string;
  /** A phone with the permission that still could not fix a position. */
  locationFailed: string;
  /** The second marker of the picker. */
  takeoffLabel: string;
}

export interface FlyMessages {
  title: string;
  kicker: string;
  lead: string;

  /** `// 02` — where the phone thinks it is. */
  whereLabel: string;
  /**
   * The SAME section when the screen was opened with `?lat&lon` — from a shoot
   * or from a location. It replaces `whereLabel` rather than sitting beside it:
   * a screen that is answering about somewhere else has to say so where the
   * point is named, not in a footnote.
   */
  linkedLabel: string;
  /** Which question is being answered, and which one is NOT. */
  linkedBody: string;
  /** The quiet way back to this phone's own position. In lower case. */
  useMyPosition: string;
  coordinates: string;
  accuracy: string;
  measuredAt: string;
  /** The quiet button that asks the phone again. In lower case. */
  update: string;
  locating: string;
  /**
   * Why the app is asking for the location, said BEFORE the system dialog. The
   * OS string lives in `app.json` because it is native configuration; this is
   * the sentence the screen prints, and the two say the same thing.
   */
  permissionAsk: string;
  permissionKicker: string;
  /** Denied. It is `neutral`: there is nothing wrong, there is a closed door. */
  permissionBody: string;
  locationFailed: string;
  manualLabel: string;
  manualHint: string;
  manualPlaceholder: string;
  manualSubmit: string;
  manualInvalid: string;

  /** `// 03` — ENAIRE. */
  airspaceLabel: string;
  /**
   * Who publishes the zones and who has the last word, in the READER's language.
   *
   * The API serves the same sentence as `attribution`, always in Spanish
   * (`routes/geo.py::ENAIRE_ATTRIBUTION`), so an English screen printed Spanish
   * above the map. It is OUR sentence about a source, not the source's text, so it
   * is copy and lives here; the Spanish one is the API's byte for byte and
   * `test_mobile_airspace_source.py` crosses the two.
   */
  airspaceSource: string;
  airspaceSourceBefore: string;
  /**
   * ENAIRE's zone TYPE «Aeródromo», named in the reader's language. The other
   * types it publishes (CTR, TMA, ATZ…) are acronyms and read the same in both;
   * see `zoneKindLabel` in `src/fly/point.ts`. The zone's own text is ENAIRE's and
   * is never translated (#226).
   */
  zoneKindAerodrome: string;
  zonesNone: string;
  zonesNoneBody: string;
  airspaceFailed: string;
  airspaceFailedBody: string;
  zoneLimits: string;
  /** The verdict the lookup publishes for a zone, at the height it was asked at. */
  zoneApplies: string;
  zoneDoesNotApply: string;
  zoneCheck: string;
  /** Why «compruébalo» is not «no te alcanza». */
  zoneCheckWhy: string;
  terrainBefore: string;
  terrainAfter: string;
  contactLabel: string;
  openEnaire: string;

  /** `// 04` — the forecast for the hour it is now. */
  weatherLabel: string;
  weatherHourBefore: string;
  wind: string;
  gusts: string;
  rain: string;
  visibility: string;
  temperature: string;
  /** The three verdicts, verbatim from `weather.window` of the web. */
  weatherStop: string;
  weatherCaution: string;
  weatherClear: string;
  weatherVerdictKicker: string;
  /** Verbatim from `weather.ceiling`. */
  weatherCeiling: string;
  weatherFailed: string;
  weatherFailedBody: string;
  weatherNoHour: string;

  /** `// 05` — the planet, not this point. */
  kp: FlyKpMessages;

  /** `// 06` — airfields and protected spaces. */
  nearbyLabel: string;
  aerodromesLabel: string;
  aerodromesNone: string;
  aerodromeHeliport: string;
  aerodromeAerodrome: string;
  protectedLabel: string;
  protectedNone: string;
  /** An empty list is «no consta», and a failed lookup is not an empty list. */
  protectedUnavailable: string;
  protectedNoneBody: string;

  failed: string;
  retry: string;
  offlineBanner: string;
}

export interface CommonMessages {
  loading: string;
  /**
   * The label of the way back in the header of every PUSHED screen, in lower
   * case: the caps come from `TYPE.button`. It says what it DOES and never where
   * it goes — `BackControl` carries the measurement behind that.
   */
  back: string;
  /**
   * The severity label of a notice that carries a failure, in lower case — the
   * caps come from `TYPE.meta`. It is the kicker and never the sentence: what
   * went wrong is said by the message underneath, which each screen supplies.
   */
  problem: string;
  sessionExpired: string;
  networkDown: string;
  /**
   * Any 402, in the app's own words (`refusalText`). No price, no other plan,
   * no where or how to pay: App Store 3.1.1, Google Play payments policy.
   */
  planLimit: string;
  /** A FastAPI 422 (a list of field errors): never Pydantic's English on screen. */
  invalidRequest: string;
  minutesShort: string;
  metresShort: string;
}

/**
 * The bench of `/dev/tokens`, which exists only in development.
 *
 * ## Why a screen nobody ships carries catalogue copy at all
 *
 * Because the alternative is Spanish written inside a `.tsx`, and the day
 * somebody lifts a paragraph out of this bench into a real screen — which is
 * what a bench is FOR — the app has gained a string that lives nowhere the rest
 * of its copy lives. The rule gets no exception on the screen where the rule is
 * being demonstrated.
 *
 * ## What is deliberately NOT here
 *
 * The bench's words for a flight, for the state of a checklist line, for an
 * empty logbook and for the offline band come from `flights`, `field` and
 * `common` — the app's real copy. A bench with its own vocabulary proves that
 * the components render; reading the product's own sentences is what proves they
 * render the PRODUCT. And the sample data around them (a date, a duration,
 * `DJI Mavic 4 Pro`, `Santander`) is data and not copy: a proper noun has no
 * translation.
 */
export interface DevMessages {
  /** In lower case: this screen does not exist outside development. */
  kicker: string;
  title: string;
  intro: string;
  onlyDev: string;
  typography: string;
  typographyNote: string;
  /** The specimen line: prose with accents, so a face that did not load shows. */
  specimen: string;
  /** The second specimen: the figures an operator would transcribe. */
  specimenData: string;
  colours: string;
  coloursNote: string;
  rhythm: string;
  rhythmNote: string;
  buttons: string;
  buttonsNote: string;
  variantDefault: string;
  variantOutline: string;
  variantRow: string;
  variantRowDanger: string;
  variantDanger: string;
  variantQuiet: string;
  variantBusy: string;
  variantDisabled: string;
  /**
   * The three LEVELS, drawn side by side with the SAME words on all three, so
   * what is being compared is the treatment and not the sentence. It is the one
   * block of this bench that exists to settle an argument: «esto ya destaca»
   * against three samples in a row is a claim anybody can check.
   */
  levels: string;
  levelsNote: string;
  /** The same label three times: «ver la ficha». */
  levelSame: string;
  levelPrimaryNote: string;
  levelOutlineNote: string;
  levelQuietNote: string;
  /** The four destination glyphs, each on the level it is normally worn. */
  glyphs: string;
  glyphsNote: string;
  glyphGo: string;
  glyphOut: string;
  glyphDown: string;
  glyphBack: string;
  notices: string;
  noticesNote: string;
  toneBad: string;
  noticeBad: string;
  noticeBadWhy: string;
  toneWarn: string;
  noticeWarn: string;
  toneInfo: string;
  noticeInfo: string;
  toneOk: string;
  noticeOk: string;
  toneNeutral: string;
  noticeNeutral: string;
  noticeAction: string;
  chips: string;
  chipsNote: string;
  /** Why the small cut is still the default. */
  chipsSizeNote: string;
  /** Why two notices in a `Stack` are not two notices with two margins. */
  stackNote: string;
  /* ── Fields, boxes, glyphs and the inline wait ─────────────────────────── */
  fields: string;
  fieldsNote: string;
  fieldLabel: string;
  fieldPlaceholder: string;
  fieldHint: string;
  fieldMonoLabel: string;
  fieldMonoPlaceholder: string;
  fieldErrorLabel: string;
  fieldErrorText: string;
  icons: string;
  iconsNote: string;
  /** The block-level «reading…», which is NOT the full-screen one. */
  loadingLine: string;
  content: string;
  contentNote: string;
  sectionShortcut: string;
  checklistDone: string;
  checklistDoneSection: string;
  checklistPending: string;
  checklistPendingSection: string;
  emptyNote: string;
  chrome: string;
  chromeNote: string;
}

/**
 * PAPELES — the studio's paperwork, read in the field.
 *
 * Mirrors `apps/web/src/pages/studio/documentos/index.astro`. What differs on a
 * phone is what a phone is FOR here: the studio's screen is where a paper gets
 * uploaded, corrected, confirmed and deleted, and none of that is what somebody
 * standing in front of an inspector needs. This screen READS.
 */
export interface PapersMessages {
  title: string;
  /** What the screen answers, in lower case. */
  kicker: string;
  lead: string;
  failed: string;
  retry: string;
  offlineBanner: string;
  empty: string;
  emptyBody: string;
  /** «3 papeles» — the count of what is on the screen. */
  countPaper: string;
  countPapers: string;

  /* ── The summary at the top ─────────────────────────────────────────────── */
  /** The severity label of the summary notice, in lower case. */
  summaryKicker: string;
  /** The kicker when nothing is expiring: it is a state, not a warning. */
  summaryOkKicker: string;
  summaryAllValid: string;
  /** «1 caducado» / «2 caducados» — the noun agrees with the figure. */
  summaryExpiredOne: string;
  summaryExpiredMany: string;
  /** «1 caduca pronto» / «2 caducan pronto» — the VERB agrees too. */
  summarySoonOne: string;
  summarySoonMany: string;
  /**
   * Where the figures come from and as of when. A count with no source reads as
   * a verdict; this one is «what your studio has filed, as this phone reads it
   * today», which is exactly as much as the app can claim.
   */
  summarySourceBefore: string;
  /** An expiry is abstract until it collides with a job on the calendar. */
  blocksShootBefore: string;
  unconfirmed: string;

  /* ── The validity chip ──────────────────────────────────────────────────── */
  chipExpired: string;
  chipSoonBefore: string;
  /** In the singular: `Caduca en 1 día`. */
  chipSoonDay: string;
  chipSoonDays: string;
  chipSoonToday: string;
  chipValid: string;
  chipNoExpiry: string;

  /* ── Opening the file ───────────────────────────────────────────────────── */
  view: string;
  opening: string;
  openFailed: string;
  /** No way to hand a file to another app — a simulator without a share sheet. */
  openUnsupported: string;

  /* ── The folders, and the papers filed outside them ─────────────────────── */
  folderPilot: string;
  folderFlightPermit: string;
  unfiledLabel: string;
  unfiledStoredFolder: string;
  unfiledBody: string;
  emptyFolder: string;
  emptyFolderBody: string;

  /**
   * The kinds, keyed by the contract's own vocabulary.
   *
   * `Record<components['schemas']['DocumentKind'], string>` is the guard: a kind
   * added to `enums.py` and regenerated into `schema.ts` does not COMPILE until
   * both languages have a label for it. That is the closest this app can get to
   * `test_document_kinds.py`, which crosses the web's list against the domain —
   * there is no vocabulary route for documents, so a transcription is
   * unavoidable and the type is what keeps it honest.
   */
  kinds: Record<DocumentKind, string>;

  /* ── The MIR block ─────────────────────────────────────────────────────── */
  mirKicker: string;
  /**
   * The heading of the block, and it deliberately does NOT read «Registro de
   * operador»: that is the name of a KIND of paper (`kinds.OPERATOR_REGISTRATION`)
   * and both would be on this screen at once, four centimetres apart, naming two
   * different things — the archived PDF and the studio's own identity fields. So
   * the block is «los datos del operador» and the number keeps its own row label.
   */
  mirTitle: string;
  mirBody: string;
  mirRegistration: string;
  mirPolicy: string;
  mirInsurer: string;
  mirValidUntil: string;
  /** A field the operator has not filled in. Grey, never `destructive`. */
  mirMissing: string;
}

/**
 * SUCESOS — the occurrence reports, read and written from the field.
 *
 * Mirrors `apps/web/src/pages/studio/incidencias/*`. The vocabularies are NOT
 * here: they come from `GET /v1/occurrences/vocabulary` in the reader's
 * language, because a list of sections written into a screen is a second
 * authority on what the route accepts.
 */
export interface OccurrencesMessages {
  title: string;
  kicker: string;
  lead: string;
  failed: string;
  retry: string;
  offlineBanner: string;
  empty: string;
  emptyBody: string;
  countReport: string;
  countReports: string;
  /**
   * WHO reads a report, said before the list and above the submit button. It is
   * the web's sentence verbatim: the reporter's protection is the whole design
   * and it has to be readable before somebody writes.
   */
  restrictedNote: string;
  /** On the row: which of these am I seeing whole. A chip, never the sentence. */
  restrictedTag: string;
  /** The dash for a vocabulary value the API did not send. */
  unknownValue: string;
  /** «Vuelo del 31/05/2026» — the linked flight, date and place only. */
  flightBefore: string;
  newAction: string;

  /* ── The form ──────────────────────────────────────────────────────────── */
  formKicker: string;
  formTitle: string;
  formLead: string;
  /** The instant is the phone's clock and the screen says so. */
  whenLabel: string;
  whenNote: string;
  placeLabel: string;
  placeHint: string;
  placePlaceholder: string;
  subjectLabel: string;
  subjectHint: string;
  sectionLabel: string;
  sectionHint: string;
  classLabel: string;
  classHint: string;
  privateLabel: string;
  privateHint: string;
  publicLabel: string;
  publicHint: string;
  flightLabel: string;
  flightHint: string;
  flightNone: string;
  flightUnavailable: string;

  /* ── Position ──────────────────────────────────────────────────────────── */
  positionLabel: string;
  positionAction: string;
  positionReading: string;
  positionDenied: string;
  positionFailed: string;
  positionClear: string;

  /* ── Photos ────────────────────────────────────────────────────────────── */
  photosLabel: string;
  photosHint: string;
  photoCamera: string;
  photoLibrary: string;
  photoRemove: string;
  photoDenied: string;
  photoNoCamera: string;
  photoOne: string;
  photoMany: string;

  submit: string;
  submitting: string;
  cancel: string;
  vocabularyUnavailable: string;
  /** A field the API demands and the form has not got yet. */
  missingFields: string;
  saveFailed: string;
  /**
   * The report is written and a photograph did not make it. Said out loud and
   * NOT as a failure of the report: the narrative is saved, which is the thing
   * that matters, and the picture can be attached from the studio.
   */
  attachmentsFailed: string;
}

/**
 * EQUIPO — the fleet and its fault register (issue #263, lane k).
 *
 * The three vocabularies here are typed against the GENERATED client and never
 * written out as free keys, exactly like `PapersMessages.kinds`: labelling a
 * category is labelling a value of `enums.py`, and there is no vocabulary route
 * for equipment the way there is for occurrences. A `Record` over those unions is
 * what turns «somebody has to remember the label» into a compile error in both
 * languages.
 */
export interface EquipmentMessages {
  title: string;
  kicker: string;
  lead: string;
  failed: string;
  retry: string;
  offlineBanner: string;
  empty: string;
  emptyBody: string;
  countItem: string;
  countItems: string;
  unknownValue: string;

  categories: Record<components['schemas']['EquipmentCategory'], string>;
  statuses: Record<components['schemas']['EquipmentStatus'], string>;

  /* ── The card ───────────────────────────────────────────────────────────── */
  serialLabel: string;
  serialMissing: string;
  belongsToBefore: string;
  belongsToUnknown: string;
  openRepairOne: string;
  /** Composed with the count: «3 reparaciones sin cerrar». */
  openRepairMany: string;
  /**
   * The three states of the class marking. There are three and not two because
   * the difference between carrying the physical label and not carrying it
   * changes the REGIME (#232), so it goes on the screen and not in a tooltip.
   */
  classMarking: {
    unrecorded: string;
    legacy: string;
    confirmedBefore: string;
    confirmedAfter: string;
    unconfirmedBefore: string;
    unconfirmedAfter: string;
  };
  /** The question migration 0090 asks, and where it gets answered. In GREY. */
  classAsk: string;

  /* ── The sheet ──────────────────────────────────────────────────────────── */
  sheetKicker: string;
  sheetFailed: string;
  notFound: string;
  notFoundBody: string;
  identityLabel: string;
  categoryLabel: string;
  statusLabel: string;
  weightLabel: string;
  classLabel: string;
  registrationLabel: string;
  notesLabel: string;
  specSources: { CATALOG: string; USER: string; UNKNOWN: string };
  limitsLabel: string;
  maxWindLabel: string;
  tempRangeLabel: string;
  ipRatingLabel: string;
  firmwareLabel: string;
  firmwareNone: string;
  firmwareSeenBefore: string;

  /* ── The hours, for an aircraft ─────────────────────────────────────────── */
  hoursKicker: string;
  hoursUnavailable: string;
  totalLabel: string;
  flightsLabel: string;
  fromLogLabel: string;
  typedLabel: string;
  lastServiceLabel: string;
  nextDueDateLabel: string;
  nextDueMinutesLabel: string;
  serviceDueKicker: string;
  serviceDueTitle: string;
  serviceDueBody: string;
  /** The grey question of `DESIGN.md`: it asks, it does not accuse. */
  serviceInRepairQuestion: string;

  /* ── The health, for a battery ──────────────────────────────────────────── */
  batteryKicker: string;
  batteryUnavailable: string;
  batteryNoFigures: string;
  batteryNoFiguresBody: string;
  cyclesLabel: string;
  capacityLabel: string;
  healthLabel: string;
  deviationLastLabel: string;
  deviationWorstLabel: string;
  deviationTrendLabel: string;
  temperatureLabel: string;
  thresholdBefore: string;
  healthAlertKicker: string;
  healthAlertTitle: string;
  healthAlertBody: string;
  deviationAlertTitle: string;
  deviationAlertBody: string;
  voltUnit: string;
  mahUnit: string;
  celsiusUnit: string;

  /* ── The fault register ─────────────────────────────────────────────────── */
  repairsKicker: string;
  repairsEmpty: string;
  repairsEmptyBody: string;
  openTag: string;
  closedTag: string;
  reportedBefore: string;
  closedOnBefore: string;
  workDoneLabel: string;
  partsLabel: string;
  whoLabel: string;
  repairedByOperator: string;
  repairedByCrew: string;
  repairedByWorkshop: string;
  countRepair: string;
  countRepairs: string;

  /* ── Closing one, which is an ACT and has its own button ────────────────── */
  closeAction: string;
  closeQuestion: string;
  closeConfirm: string;
  closeCancel: string;
  closeFailed: string;
  closing: string;

  /* ── Recording one ──────────────────────────────────────────────────────── */
  newAction: string;
  formKicker: string;
  formLead: string;
  failureLabel: string;
  failurePlaceholder: string;
  failureHint: string;
  faultNotesLabel: string;
  faultNotesHint: string;
  dateNote: string;
  /** What this form does NOT claim, said in grey where it would be claimed. */
  affectsSpecsNote: string;
  submit: string;
  submitting: string;
  cancel: string;
  missingFields: string;
  saveFailed: string;
}

/**
 * TRIPULACIÓN — the register of who one films with, and under whom one flies.
 *
 * Mirrors `apps/web/src/pages/studio/tripulacion/index.astro` and its `[id]`
 * sheet, and it keeps the web's four columns as the card's own lines: the
 * person, the document, the competency certificate and what hangs off them.
 *
 * **The advisory under a name is NOT here.** `p.warnings[0].mensaje` is composed
 * by `aerset_domain/identity.py` and arrives on the wire already written; a
 * second sentence in this catalogue would be this app disagreeing with the API
 * about the same document. Same seam the web writes down.
 */
export interface CrewMessages {
  title: string;
  kicker: string;
  lead: string;
  /** «3 personas · sin tope en ningún plan» — the header's own line. */
  countOne: string;
  countMany: string;
  noCap: string;
  failed: string;
  retry: string;
  offlineBanner: string;
  empty: string;
  emptyBody: string;
  withAccount: string;
  documentMissing: string;
  competencyLabel: string;
  competencyMissing: string;
  trainingLabel: string;
  shootsLabel: string;
  docsShort: string;
  repairsShort: string;
  /** «Ver la ficha» / «Cerrar la ficha»: the detail folds open in place. */
  openRecord: string;
  closeRecord: string;
  detailKicker: string;
  phoneLabel: string;
  emailLabel: string;
  provinceLabel: string;
  policyLabel: string;
  insurerLabel: string;
  insuranceUntilLabel: string;
  notesLabel: string;
  fieldMissing: string;
  /**
   * The insurance's own validity, in the chips of `src/papers/model.ts`. The
   * SAME ninety-day horizon: a policy that is `warn` on the paperwork screen
   * cannot be `ok` here.
   */
  chipInsuranceValid: string;
  chipInsuranceExpired: string;
  chipInsuranceSoonBefore: string;
  chipInsuranceSoonDay: string;
  chipInsuranceSoonDays: string;
  chipInsuranceSoonToday: string;
  chipInsuranceNone: string;
  /**
   * How many people cannot be declared as a pilot, and what that means.
   *
   * The plural has NO `…Before` half, which the web's own catalogue carries as an
   * empty string: `src/i18n/index.test.ts` forbids an empty sentence at any depth,
   * and it is right — a key whose value is `''` is a key that says nothing and that
   * nobody can tell from one somebody forgot to write. The figure is interpolated
   * straight into `withoutCompetencyMany`.
   */
  withoutCompetencyOne: string;
  withoutCompetencyMany: string;
  withoutCompetencyTail: string;
  /**
   * THE PAPERWORK of one ficha: two counts and a date, and never a verdict about
   * the person (#223).
   *
   * `chipPapersExpired*` and `chipPapersUnverified*` are the counts, and
   * `chipNextExpiry` prefixes the date `next_document_expiry_on` carries. The
   * card says «2 papeles caducados» and stops there — whoever reads it concludes.
   * A sentence of the form «no puede volar» is the one thing this block may not
   * compose, because the row it would be composed from does not carry that
   * decision.
   */
  chipPapersExpiredOne: string;
  chipPapersExpiredMany: string;
  chipPapersUnverifiedOne: string;
  chipPapersUnverifiedMany: string;
  chipNextExpiry: string;
  /** The count under the list, the shape `withoutCompetency*` already uses. */
  withExpiredPapersOne: string;
  withExpiredPapersMany: string;
  withExpiredPapersTail: string;
  operatorsLabel: string;
  operatorsLead: string;
  operatorsEmpty: string;
  operatorRegistration: string;
  operatorRegistrationMissing: string;
  operatorDocument: string;
  operatorsFailed: string;
  /** Where the register is WRITTEN, said once: nothing here creates a ficha. */
  readOnly: string;
}

/**
 * FORMACIÓN — the two halves of `apps/web/src/pages/studio/formacion.astro`.
 *
 * **It is not a file of training records with an expiry date, and the phone does
 * not invent one.** Measured against the API before writing this: there is no
 * `training` route, no `training_records` table and no currency verdict on the
 * wire. What that screen is, is a SPONSORED listing of schools
 * (`GET /v1/partners/placements/formacion`) and the real hours each person has
 * flown, read off the logbook (`GET /v1/flights/stats`, `by_pilot`). Both travel
 * verbatim here, the advertising label included.
 *
 * **`countedNotJudged` is the sentence that cannot be paraphrased.** It says the
 * figures are counted and never a verdict about anybody's currency — the rule of
 * issue #223 and of `DESIGN.md`'s «el producto ACONSEJA».
 */
export interface TrainingMessages {
  title: string;
  kicker: string;
  leadBefore: string;
  leadSponsored: string;
  leadAfter: string;
  sponsored: string;
  /** The gap and, apart, the way out of it — which is `EmptyState`'s own shape. */
  empty: string;
  emptyBody: string;
  /** Could not be read — NOT «there are none». Two facts, two sentences. */
  unavailable: string;
  disclaimer: string;
  openOffer: string;
  offlineBanner: string;
  retry: string;
  hoursKicker: string;
  hoursTitle: string;
  hoursLead: string;
  hoursSourceNote: string;
  hoursMatchNote: string;
  hoursCountedNotJudged: string;
  hoursUnavailable: string;
  hoursEmpty: string;
  hoursEmptyBody: string;
  days30: string;
  days90: string;
  days365: string;
  flights365: string;
  /** Zero minutes is «has not flown in that window» and it is SAID. */
  never: string;
  noCrewRecord: string;
  crewMatched: string;
}

/**
 * NORMATIVA — the catalogue of procedures, read.
 *
 * Mirrors `apps/web/src/pages/studio/normativa/index.astro` with the half that
 * WRITES taken out: that screen switches a rule off for the studio, deletes one
 * and creates its own, and each of those is a decision about what the engine
 * applies to every future shoot. The phone reads the catalogue and opens its
 * sources.
 *
 * **The three lead sentences and the checklists' block travel VERBATIM from the
 * web's catalogue.** `DESIGN.md`: «safety copy travels verbatim when sections
 * move — never paraphrase fail-closed wording». They are the sentences that say
 * this is not legal advice and that the operational checklists are not
 * regulation, which is the whole frontier of this screen.
 *
 * What is NOT here: the title, the authority, the detail, the deadline note and
 * the source of each entry. Those arrive from the API — part of them typed by a
 * tenant into their own catalogue — and are painted as they arrive.
 */
export interface RegulationMessages {
  title: string;
  kicker: string;
  introBefore: string;
  introStrong: string;
  introAfter: string;
  failed: string;
  retry: string;
  offlineBanner: string;
  houseLabel: string;
  disabledTag: string;
  daysBefore: string;
  unverifiedTag: string;
  noDeadlineTag: string;
  reviewed: string;
  detail: string;
  source: string;
  ownLabel: string;
  ownEmpty: string;
  conditionsAlways: string;
  conditionEnvironment: string;
  conditionInCtr: string;
  conditionNearAerodrome: string;
  conditionInProtectedArea: string;
  conditionIsNight: string;
  conditionMinWeight: string;
  conditionUnmarkedOver250g: string;
  /** The stored values of `environment`, which are a value and not a word. */
  environments: {
    URBAN: string;
    RURAL: string;
    COASTAL: string;
    INDUSTRIAL: string;
    PROTECTED_NATURAL: string;
  };
  checklistsKicker: string;
  checklistsHeading: string;
  checklistsBodyBefore: string;
  checklistsBodyStrong: string;
  checklistsBodyAfter: string;
  points: string;
  disabledSuffix: string;
  sourcedTag: string;
  checklistsOwnLabel: string;
  checklistsOwnEmpty: string;
  checklistKinds: { PRESHOOT: string; PREFLIGHT: string; POSTFLIGHT: string };
  /** Where a rule is switched on or off, said once instead of on every row. */
  readOnly: string;
}

/**
 * CATÁLOGO — what one can fly with, and what it demands.
 *
 * Mirrors `apps/web/src/pages/studio/catalogo/index.astro`. The maker's figures
 * are on any web page; what is not is the block underneath, and that block is
 * the permit engine's own prose (`open_category`) painted as it arrives — the
 * summary, the two sentences and the requirement lines are NOT in this
 * catalogue, and `derivedGap` right above them is, because it is the sentence
 * that stops «el régimen es A1» from reading as «this flight is fine» (#223).
 */
export interface CatalogueMessages {
  title: string;
  kicker: string;
  lead: string;
  searchPlaceholder: string;
  searchLabel: string;
  clearFilter: string;
  failed: string;
  retry: string;
  offlineBanner: string;
  empty: string;
  emptyBody: string;
  noMatchBefore: string;
  noMatchAfter: string;
  countOne: string;
  countMany: string;
  open: string;
  close: string;
  year: string;
  weight: string;
  classMarking: string;
  unmarked: string;
  endurance: string;
  topSpeed: string;
  windLimit: string;
  temperature: string;
  temperatureJoin: string;
  ingress: string;
  /** What a class marking bounds. The KEYS are EASA's and do not translate. */
  classNote: { C0: string; C1: string; C2: string; C3: string; C4: string };
  derivedGap: string;
  openCategory: string;
  cityHeading: string;
  fieldHeading: string;
  requirements: string;
  disclaimer: string;
  officialSheet: string;
  reviewed: string;
  noPhoto: string;
}

/**
 * LOCALIZACIONES — the studio's places, which since wave 65c are ZONES.
 *
 * Mirrors `apps/web/src/pages/studio/localizaciones/index.astro` and its
 * `[id].astro` sibling. Every sentence that carries a judgement travels VERBATIM
 * from `apps/web/src/lib/i18n` (`studioLocations`, `studioLocationAreas`) —
 * `DESIGN.md`: «safety copy travels verbatim when sections move» — and what is
 * written here for the first time is only what a phone has and a browser does
 * not: the map's own absence, and where the record is edited.
 */
export interface LocationsMessages {
  title: string;
  kicker: string;
  lead: string;
  /** «3 localizaciones». The singular is its own word: one is the common case. */
  countLocation: string;
  countLocations: string;
  empty: string;
  emptyBody: string;
  failed: string;
  retry: string;
  offlineBanner: string;
  /** The three condition boxes, as the chips of a row. */
  ctrTag: string;
  aerodromeTag: string;
  protectedTag: string;
  /** «Ninguna de las tres», which is a fact and not an empty cell. */
  noneTag: string;
  measuredTag: string;
  overrideTag: string;
  /** `enums.py`'s `Environment`, labelled. The web's `ENVIRONMENTS`, verbatim. */
  environments: Record<components['schemas']['Environment'], string>;
  region: string;
  noRegion: string;
  coordinates: string;
  noCoordinates: string;
  notes: string;
  environment: string;
  /** The chip on a row: «2 áreas». */
  areaCount: string;
  areaCountOne: string;

  // --- the sheet ------------------------------------------------------------
  detailKicker: string;
  mapTitle: string;
  /** What the square IS, for whoever cannot see it. */
  mapLabel: string;
  /** No ring and no coordinate: there is nothing to centre a map on. */
  mapEmpty: string;
  areasTitle: string;
  areasEmpty: string;
  areasEmptyBody: string;
  kinds: Record<components['schemas']['AreaKind'], string>;
  /**
   * What the ring's colour on the map means, said in words.
   *
   * `DESIGN.md`: every surface that paints a colour paints its label too — the
   * colour on its own is a guess for whoever has reduced colour perception. The
   * ordinary case (`ok`, nothing on record) has no entry on purpose: a chip on
   * every card is a chip nobody reads.
   */
  areaTones: { info: string; warn: string; bad: string };
  surface: string;
  hectaresShort: string;
  /** Where an area is drawn, corrected and deleted: not here. */
  editedInStudio: string;

  // --- what is on record over the zone --------------------------------------
  assessmentTitle: string;
  worstTitle: string;
  limitCatalogue: string;
  limitZone: string;
  zonesTitle: string;
  zonesNone: string;
  protectedTitle: string;
  protectedNone: string;
  coveragePrefix: string;
  bands: Record<string, string>;
  authorityPrefix: string;
  lowerPrefix: string;
  upperPrefix: string;
  updatedPrefix: string;
  attributionPrefix: string;
  vintagePrefix: string;
  enaireViewer: string;
  /** Keyed by `LocationAssessmentOut.reason_key`. An unknown key paints itself. */
  reasons: Record<string, string>;

  // --- the three boxes ------------------------------------------------------
  conditionsTitle: string;
  conditionsLead: string;
  sources: Record<components['schemas']['ConditionsSource'], string>;
  boxes: { in_ctr: string; near_aerodrome: string; in_protected_area: string };
  storedPrefix: string;
  measuredPrefix: string;
  differs: string;

  // --- the way out ----------------------------------------------------------
  flyHere: string;
  /**
   * That «Volar aquí» now carries THIS location's coordinate — `/fly` reads
   * `?lat&lon` since wave 68 — and falls back to the phone's own position when
   * the location has none recorded. Said out loud because the button sits
   * under a map of somewhere else, and a button that silently answers a
   * different question is worse than one that says which question it answers.
   */
  flyHereNote: string;
}

/**
 * COMUNIDAD — the spots around this phone, and the fields it already flies from.
 *
 * Mirrors two halves of the web: the community map's sheet
 * (`studioCommunityMap.panel`) for what a spot IS, and `studioSpots.suggestions`
 * for the studio's own repeated take-off points. The verdict's six labels and six
 * sentences travel VERBATIM from `apps/web/src/components/spots/difficulty.ts` —
 * `src/spots/verdict.ts` says why they had to be copied at all and what the API
 * would have to serve for that to stop being true.
 */
export interface SpotsMessages {
  title: string;
  kicker: string;
  lead: string;
  failed: string;
  retry: string;
  offlineBanner: string;

  // --- where the phone is ---------------------------------------------------
  locate: string;
  locating: string;
  permissionTitle: string;
  permissionBody: string;
  permissionDenied: string;
  locationFailed: string;

  // --- the spots near by ----------------------------------------------------
  nearTitle: string;
  countSpot: string;
  countSpots: string;
  empty: string;
  emptyBody: string;
  kmShort: string;
  /**
   * What a pin with NO distance says, and it is not «0 m».
   *
   * `SpotPin.distance_km` is `null` whenever the answer came through the box
   * door instead of `near`, i.e. nothing was measured against this phone. Zero is
   * a real reading and means standing on it, so the two cannot share a string.
   */
  distanceUnknown: string;
  ratingNone: string;
  verified: string;
  unverified: string;
  /** The six airspace verdicts: the word, and what our sources say. */
  verdicts: Record<string, { label: string; hint: string }>;
  /** Under the list, once: the sources and the note that this is not advice. */
  sources: string;

  // --- taking one to the field ----------------------------------------------
  toField: string;
  howToGet: string;
  fullSheet: string;
  trackShared: string;
  /** The spot carries no uploaded track, so there is no file to walk with. */
  trackNone: string;
  trackFailed: string;
  trackUnsupported: string;

  // --- the studio's own fields ---------------------------------------------
  suggestionsTitle: string;
  suggestionsLead: string;
  suggestionsEmpty: string;
  suggestionsEmptyBody: string;
  unnamedPlace: string;
  countMiddle: string;
  countAfter: string;
  betweenBefore: string;
  betweenMiddle: string;
  heightBefore: string;
  heightAfter: string;
  heightUnknown: string;
  dismiss: string;
  dismissed: string;
  dismissError: string;
  /**
   * «Publicar este sitio» — the suggestion's own way into the form, with the
   * point already dropped.
   *
   * It used to be `createInStudio` and it used to open a BROWSER, because a
   * phone had no form for eleven fields. It has one since wave 71, so the key
   * went with the sentence: a name that says «in the studio» over an action that
   * stays here is the next reader's wrong turn.
   */
  createHere: string;

  // --- two panes, on a regular window -----------------------------------------
  /** The placeholder of the right pane before anything has been chosen. */
  pickTitle: string;
  /** What that pane will hold once something is. */
  pickBody: string;
}

/**
 * THE FULL SHEET OF ONE SPOT, on the phone (issue #263, wave 69, lane m).
 *
 * Mirrors `apps/web/src/pages/studio/spots/[slug].astro` section by section, and
 * the sentences are that screen's own `studioSpot` block **verbatim wherever they
 * fit**: «Comprobado el …», «no es asesoramiento legal», «Los puntos que ya
 * cobraste se quedan», the five rungs of the access scale, the six report reasons.
 * A person who read the card on a computer must not have to learn a second set of
 * words for the same facts — the rule `ShareMessages` already writes down.
 *
 * ## What is here that the web has no need of
 *
 * The words for the things a phone does differently, and each one is a decision
 * and not a paraphrase: the date of a flight is TYPED (there is no date picker
 * module in this app), a photograph comes from the camera or the library rather
 * than from a drop zone, the reviews grow by a «ver más» instead of paging back
 * and forth through the address, and the two destructive panels open in place
 * because there is no URL to hold them.
 *
 * ## The ELEVEN-FIELD FORM that corrects a spot moved IN, in wave 71
 *
 * `edit` used to open the studio's own editor in the system browser and `editNote`
 * said so out loud. It is a screen of this app now, so the sentence stopped being
 * an apology for a door somewhere else and became what it always should have
 * been: what that form is going to ask for, and the one thing on it that is not
 * text — moving the pin re-checks the airspace (#195).
 */
export interface SpotSheetMessages {
  /** The `// 01` kicker is the COORDINATE, so this names the screen elsewhere. */
  kicker: string;
  failed: string;
  notFound: string;
  retry: string;
  offlineBanner: string;
  /** The same address the list uses, and the map's: one action, one URL. */
  howToGet: string;
  /** Only when the spot carries a provider and an id. Opens the WATCH page. */
  video: string;
  edit: string;
  editNote: string;
  optional: string;
  cancel: string;
  placeLabel: string;

  // --- 02 · withdrawing your own -------------------------------------------
  removal: {
    open: string;
    kicker: string;
    cardGone: string;
    photosOneBefore: string;
    photosOneAfter: string;
    photosManyBefore: string;
    photosManyAfter: string;
    tracksOneBefore: string;
    tracksOneAfter: string;
    tracksManyBefore: string;
    tracksManyAfter: string;
    ratingsOneBefore: string;
    ratingsOneAfter: string;
    ratingsManyBefore: string;
    ratingsManyAfter: string;
    /** What does NOT happen, which is as much part of the decision. */
    pointsStay: string;
    confirm: string;
    deleting: string;
    failed: string;
  };

  // --- 03 · reporting -------------------------------------------------------
  report: {
    open: string;
    summary: string;
    reasonLabel: string;
    reasons: Record<string, string>;
    detailLabel: string;
    submit: string;
    submitting: string;
    sent: string;
    failed: string;
  };

  // --- 03b · blocking whoever put the spot up -------------------------------
  /**
   * «Bloquear a este usuario», beside «Algo va mal» (App Review guideline 1.2).
   *
   * The two are siblings and the copy has to keep them apart, because they
   * answer different questions: a REPORT is «this is a problem for everybody»
   * and goes to a queue somebody works; a BLOCK is «I do not want to see this
   * person» and changes nothing for anybody else. So nothing in here may sound
   * like enforcement, and nothing may sound like a promise about the other
   * person's account.
   *
   * **What the sentences may and may not say.** They may say what is true and
   * measurable: their spots, photographs, tracks, ratings and profile stop being
   * shown to whoever pressed the button (migration 0121, a RESTRICTIVE policy,
   * so it holds for readers written next month too), it can be undone from
   * Ajustes, and **the blocked person is not told** — which is said out loud
   * because somebody deciding whether to block is deciding whether the other
   * person will find out. They may NOT say that the spot has been removed, that
   * anybody has been punished, or anything that reads as a permission or a legal
   * statement about somebody else's account.
   */
  block: {
    /** Opens the in-place question. Blocks nothing on its own. */
    open: string;
    /** What a block does and does not do, in front of the confirming button. */
    ask: string;
    /** The «sí» half. The «no» half is `cancel`, shared with the rest. */
    confirm: string;
    /** In flight. */
    blocking: string;
    /**
     * After it commits, and the reason it is said at all: the sheet leaves the
     * screen, so without a sentence the gesture reads as the app losing the
     * page. It says what changed for the reader and nothing about them.
     */
    done: string;
    failed: string;
    /**
     * The route's 429 (`BLOCK_A_MEMBER`, one bucket for the three doors of this
     * feature) carries a HARD-CODED Spanish sentence, exactly like the
     * re-check's — so an English reader would get Spanish under a red heading.
     * `src/spots/actions::waitSeconds` reads the seconds off the bag and these
     * three say the wait in the reader's language.
     */
    waitSoon: string;
    waitMinutesBefore: string;
    waitMinutesAfter: string;
  };

  // --- 04 · the airspace ----------------------------------------------------
  airspace: {
    label: string;
    zonesLabel: string;
    zoneFloorBefore: string;
    zoneOutOfReach: string;
    zoneUnnamed: string;
    protectedLabel: string;
    aerodromeLabel: string;
    checkedOnBefore: string;
    heightBefore: string;
    heightAfter: string;
    notChecked: string;
    notLegalAdvice: string;
    recheck: string;
    rechecking: string;
    recheckNote: string;
    recheckFailed: string;
  };

  // --- 05 · the card --------------------------------------------------------
  data: {
    label: string;
    statusLabel: string;
    unverified: string;
    verified: string;
    ratingLabel: string;
    ratingNone: string;
    uploadedBy: string;
    uploadedByUnknown: string;
    /** Their public page, opened on the web. Only when they switched it on. */
    profile: string;
    goodFor: string;
    environment: string;
    obstacles: string;
    cautions: string;
    bestTime: string;
  };

  // --- 06 · getting there ---------------------------------------------------
  access: {
    label: string;
    empty: string;
    modesLabel: string;
    walkLabel: string;
    parkAtThePoint: string;
    minutesAfter: string;
    scale: Record<string, { name: string; detail: string }>;
  };

  // --- 07 · the photographs -------------------------------------------------
  photos: {
    label: string;
    cover: string;
    numberBefore: string;
    altBefore: string;
    empty: string;
    /** The two doors a phone has, where the web has a drop zone. */
    fromLibrary: string;
    fromCamera: string;
    uploading: string;
    uploaded: string;
    uploadFailed: string;
    permissionDenied: string;
    noCamera: string;
    hint: string;
    remove: string;
    removed: string;
    removeFailed: string;
  };

  // --- 08 · the approach route ---------------------------------------------
  track: {
    label: string;
    empty: string;
    pointsAfter: string;
    /** The FIRST of the two ways a route gets here: walk it with the app. */
    record: string;
    recordHint: string;
    toField: string;
    shared: string;
    none: string;
    failed: string;
    unsupported: string;
    upload: string;
    uploading: string;
    uploaded: string;
    uploadFailed: string;
    uploadHint: string;
    remove: string;
    removed: string;
    removeFailed: string;
  };

  // --- 10 · your review -----------------------------------------------------
  rating: {
    label: string;
    mineLabel: string;
    mineNotice: string;
    howWas: string;
    options: Record<string, string>;
    whenLabel: string;
    /**
     * The shape, because there is no date picker: it is typed. The PLACEHOLDER is
     * copy too — `AAAA-MM-DD` and `YYYY-MM-DD` are the same shape spelled in two
     * languages — so it lives here and never as a literal in the screen.
     */
    whenHint: string;
    whenPlaceholder: string;
    whenInvalid: string;
    commentLabel: string;
    submit: string;
    submitting: string;
    saved: string;
    failed: string;
  };

  // --- 11 · what people say -------------------------------------------------
  reviews: {
    label: string;
    empty: string;
    emptyInvite: string;
    averageBefore: string;
    averageOneAfter: string;
    averageManyAfter: string;
    outOfFive: string;
    flewOnBefore: string;
    noComment: string;
    anonymous: string;
    mine: string;
    more: string;
    loading: string;
    rangeBefore: string;
    rangeOf: string;
  };
}

/**
 * WHAT THE SHEET'S ACTIONS SAY (issue #263, wave 71, lane b).
 *
 * Its own block and not four more corners of `SpotSheetMessages`, for the reason
 * `SpotRecorderMessages` is its own block: these five sentences answer questions
 * the sections do not — how long to wait, how many slots are left, whether a
 * photograph is really going, what makes a review a review — and threading them
 * through `photos`, `airspace` and `rating` would hide from a translator that
 * they are the same voice speaking about the same thing.
 *
 * **The rule that governs every sentence in here is that none of them promises
 * points.** `CLAUDE.md`, «Puntos sí, créditos no»: the fix of #77 was to stop
 * pricing the cheapest gesture in the product, and copy that says «+5 puntos»
 * beside a star undoes it in one line.
 */
export interface SpotActionsMessages {
  // --- «Volver a comprobar» refused because of its rate limit ---------------
  /**
   * A minute or less. A 429 is a WAIT and not a failure — nothing is broken and
   * nothing is for sale — so it says how long and never «no se ha podido».
   */
  waitSoon: string;
  waitMinutesBefore: string;
  waitMinutesAfter: string;

  // --- the photograph cap, which is the API's -------------------------------
  /** Wrapped around `MAX_PHOTOS_PER_SPOT`, so the number lives in one place. */
  photosFullBefore: string;
  photosFullAfter: string;
  /**
   * One is a WHOLE sentence and not a number wrapped in two halves: Spanish
   * conjugates the verb («cabe una» against «caben dos»), so a shared prefix
   * would force one of the two languages to be wrong.
   */
  photosLeftOne: string;
  photosLeftManyBefore: string;
  photosLeftManyAfter: string;

  // --- deleting a photograph, confirmed in its own row ----------------------
  photoRemoveAsk: string;
  photoRemoveConfirm: string;
  /** In-row confirmation for deleting your own approach track (same shape as the photo). */
  trackRemoveAsk: string;
  trackRemoveConfirm: string;

  // --- what completes a review ---------------------------------------------
  /**
   * The two halves `_pay_review_if_due` looks for, said as what tells somebody
   * who went from somebody who scrolled past — and NEVER as what they earn.
   */
  reviewNeedsBoth: string;
}

/**
 * THE REPLAY, ON THE PHONE (issue #263, wave 68, lane o).
 *
 * The words of a screen that is a **window onto the public page**, not a second
 * replay: `apps/web/src/pages/p/vuelo/[token].astro` draws the map, the scrubber
 * and the charts, and a REGULAR window opens that page inside a `WebView`. So the
 * copy here is only what the frame around it has to say — and the frame's whole
 * job is to explain the one thing a person cannot see from inside: **that looking
 * at it minted a share link, and that the link outlives the screen**.
 *
 * `noticeTitle` is deliberately not an apology. Reusing the sharing machinery is
 * what makes the replay free on a phone at all — the alternative was a second
 * renderer of `replay.v1` in React Native — and a person who is told plainly what
 * exists and where to revoke it has been told everything.
 *
 * **On a COMPACT window that band is not the frame any more, and it is not
 * printed on arrival.** The summary needs no link to draw itself, so the phone
 * mints nothing until «Ver la reproducción completa» is pressed; the same words
 * then appear under `blockLink`, describing a link that by then exists.
 */
export interface ReplayMessages {
  /** The `// NN` kicker's label, in lower case: the caps come from the CSS. */
  kicker: string;
  title: string;
  /** The button on the flight's sheet. The web says «Reproducir» too. */
  open: string;
  /** While the share is being read or minted, before the page is asked for. */
  preparing: string;
  /** The band over the page. See the interface header: this is the whole point. */
  noticeTitle: string;
  noticeBody: string;
  /** The band's own action: the link this screen is looking through, stopped. */
  revoke: string;
  revoking: string;
  /** After a revoke: the window is closed and the page behind it is gone. */
  revokedTitle: string;
  revokedBody: string;
  /** The share could not be read or minted. The API's own sentence wins over it. */
  failed: string;
  retry: string;
  /**
   * No `EXPO_PUBLIC_STUDIO_URL` and no address from the API either. Its own
   * sentence, because it is a fact about the BUILD and not about this flight:
   * nothing the reader does will fix it, so it does not offer «reintentar».
   */
  noBase: string;
  /** The page answered, and it did not answer with a replay. */
  pageFailed: string;

  /* ------------------------------------------------------------------------
   * THE SUMMARY, which is what a COMPACT window shows instead of the page.
   *
   * The owner's verdict (wave 69m): «el visor de reproducir vuelo en el móvil
   * queda fatal; en un dispositivo tan pequeño no aporta. En el móvil un
   * resumen, y si quieres ver más, ábrelo en el iPad o en la web». Everything
   * below is that summary; everything above is still the frame around the page,
   * which on a regular window is unchanged.
   * --------------------------------------------------------------------- */

  /** The headline of the summary. The page's own title stays «Reproducción». */
  summaryTitle: string;
  /** While the black box is being read. */
  summaryLoading: string;
  /** The read failed — a refusal or no answer at all. It offers `retry`. */
  summaryFailed: string;

  /** `// 02` — the figures the black box measured. */
  blockFigures: string;
  /** `// 03` — the track, as a still picture. */
  blockTrack: string;
  /** `// 04` — the timeline, as a list. */
  blockEvents: string;
  /** `// 05` — what the platform knows about that day and did not measure. */
  blockContext: string;
  /** The way out, to the device the replay was designed for. Its numeral is
   *  asked for: see `numeralsAfterSummary`. */
  blockFull: string;
  /**
   * The block UNDER the way out: the band, its «Revocar» and the live links.
   *
   * It exists on a compact window only, and only once a link of this flight
   * exists — which on a phone is no longer true on arrival, because the summary
   * does not mint one. Hence a heading of its own rather than a banner at the
   * top: a block that is sometimes there and is about a capability the reader
   * created is a section of the column, not the frame around it.
   */
  blockLink: string;

  /** Figures the flight's own sheet does not carry. Distance flown, and the top. */
  travelled: string;
  maxSpeed: string;
  /** The pack at the two ends of the flight: «94 % → 38 %». */
  battery: string;
  photos: string;
  video: string;
  /** Units. `km/h`, `s`, `%`, `m/s`, `°C` — printed, never translated. */
  speedShort: string;
  secondsShort: string;
  percent: string;
  metresPerSecondShort: string;
  celsiusShort: string;

  /** The record carried samples and not one position. */
  trackEmpty: string;
  /** What the square IS, for whoever cannot see it. */
  trackLabel: string;

  /* --- The photos and the videos the record marked (2026-10-01) -------------
   *
   * Drawn on the track's picture — a dot per photo, a dashed stretch per video —
   * with one sentence under it. `{n}`, `{declared}` and `{counted}` are filled
   * by the screen with the reader's number format.
   */
  mediaPhotoOne: string;
  mediaPhotoMany: string;
  mediaVideoOne: string;
  mediaVideoMany: string;
  /** The record marked neither. */
  mediaNone: string;
  /** Units of a recording's length: `h`, `min` (the seconds are `secondsShort`). */
  mediaHours: string;
  mediaMinutes: string;
  mediaOpenEndsOne: string;
  mediaOpenEndsMany: string;
  mediaOpenStartsOne: string;
  mediaOpenStartsMany: string;
  /** The header's photo count and the marks disagree; the marks win. */
  mediaPhotosDiffer: string;
  /** The header's seconds of video and the clips disagree; the clips win. */
  mediaVideoDiffers: string;
  /** The two words of the legend under the picture. */
  mediaLegendPhoto: string;
  mediaLegendVideo: string;

  /** A flight whose log raised nothing. «No consta» and never «no hubo». */
  eventsEmpty: string;
  /** Printed after a count: «37 sucesos más, en la reproducción completa». */
  eventsMore: string;
  /**
   * The three words the API's own `CHECK` admits, and no fourth.
   *
   * Wave 55b paid for the fourth: the screen declared `warn` while the column
   * stores `warning`, so **every warning painted grey, like an `info`, with no
   * error anywhere** — losing exactly the distinction the column exists for. The
   * keys here are the API's strings, so an unknown severity prints raw instead
   * of falling into a wrong bucket.
   */
  severity: { info: string; warning: string; serious: string };

  /** The two sections of the context this screen prints. */
  contextWind: string;
  contextGusts: string;
  contextTemperature: string;
  contextZones: string;
  /** A READY section with an empty list: «no consta», never «no hay». */
  contextZonesNone: string;
  /** An UNAVAILABLE section with no sentence of its own from the API. */
  contextUnavailable: string;

  /** Opens the public replay page in the system's browser. */
  openFull: string;
  /** Why it is not shown here, in the owner's own terms. */
  openFullBody: string;
}

/**
 * SHARING ONE FLIGHT from the phone.
 *
 * The vocabulary is `apps/web/src/lib/i18n/es.ts::flightShare`, verbatim where it
 * fits — «Enlaces vivos», «Revocar», «solo el recorrido» — because a person who
 * made a link on the computer must not have to learn a second set of words for
 * the same rows.
 *
 * ## What the phone does NOT ask, and why the words are shorter
 *
 * The studio's dialog asks three questions: how many days, the pilot's trace, the
 * photographs. The phone asks **none** of them and takes the API's own defaults —
 * seven days, and both flags off (`flight_share.py::ShareIn`). That is not a
 * simplification of a form, it is the safe end of every one of the three: a
 * gesture made one-handed in a field must not be the one that hands a stranger
 * where the pilot was standing. Widening a link stays where the questions are.
 *
 * ## «Hecho desde otro sitio», the sentence this feature could not avoid
 *
 * `GET /v1/flights/{id}/shares` answers `token: null` on every row but the one
 * just created — the plaintext exists once, in the answer to the `POST`. So a
 * link minted on the computer is a live link this phone can SEE and can REVOKE
 * and can never re-open. The row says so rather than offering a button that
 * cannot work.
 */
export interface ShareMessages {
  /** The quiet action on the flight's sheet. */
  action: string;
  /** While the share is being read or minted, before the system sheet opens. */
  preparing: string;
  /** The title iOS and Android put on the system sheet. */
  dialogTitle: string;
  /** What travels beside the address: what the person on the other end gets. */
  message: string;
  failed: string;
  listHeading: string;
  listEmpty: string;
  /** «Caduca el 17 sep 2026». The date is composed by `formatDate`. */
  expiresBefore: string;
  expired: string;
  revoked: string;
  /** What one link carries, from the two flags. The studio's three sentences. */
  includesPilot: string;
  includesPhotos: string;
  includesNothing: string;
  revoke: string;
  revoking: string;
  revokeFailed: string;
  /** A live link this phone did not mint. See the interface header. */
  elsewhere: string;
}

/**
 * CUENTA — what belongs to the PERSON, and the one door out of the product.
 *
 * Mirrors `apps/web/src/pages/studio/cuenta.astro`. Two of its five sections were
 * READ-ONLY here and said so: `user."preferredLanguage"` (0096) and
 * `user.notices_by_email` (0117) are Better Auth's columns, Node was their only
 * writer, and the API served no route for either — not even to read them. So the
 * phone printed where they were changed rather than a switch it could not save.
 *
 * **Contract 1.9.0 closed that.** `GET /v1/me` answers both, and
 * `PATCH /v1/me/preferences` writes them, so the two placeholders are gone and
 * `noticesRow` carries a VALUE at last. What is kept from the old shape is the
 * distinction the two language rows make: `languageRow` is the language THIS APP
 * reads in, taken off the phone, and `languageAccountRow` is the account's — the
 * one the mail comes in. They are two facts and neither is the other.
 */
export interface AccountMessages {
  kicker: string;
  title: string;
  lead: string;
  failed: string;
  retry: string;

  // --- 02 who you are -------------------------------------------------------
  identityLabel: string;
  nameLabel: string;
  emailLabel: string;
  roleLabel: string;
  studioLabel: string;

  // --- 03 how we speak to you ----------------------------------------------
  languageLabel: string;
  languageRow: string;
  /**
   * The ACCOUNT's language, off `Me.preferred_language` — and it is what the
   * APP's screens follow since wave 81, not only the mail.
   */
  languageAccountRow: string;
  /**
   * The account row when NOBODY has ever chosen (`Me.language_chosen === false`).
   *
   * It is not «Español». The column of migration 0096 is nullable because filling
   * every row with the default would record a choice nobody made, and this is
   * that same honesty on screen: printing the resolved value here would tell
   * somebody they had picked Spanish, right above a switch offering to change it
   * from a language they never chose.
   */
  languageNotChosen: string;
  /**
   * «Cambiar a » — and the language's own name is appended.
   *
   * With two languages a switch IS the other one, named in ITSELF: whoever is
   * looking for their language is by definition whoever cannot read the current
   * one, which is why `languageNames` is identical in both catalogues.
   */
  languageSwitchTo: string;
  /**
   * The languages by their ENDONYM, and the same string in both catalogues.
   * Whoever is looking for their language is by definition whoever cannot read
   * the current one — the web keeps `LOCALE_NAMES` out of its catalogue for this
   * very reason, and the phone keeps the names identical for the same one.
   */
  languageNames: { es: string; en: string };
  /**
   * What the language governs, and what happens while nobody has chosen (wave 81).
   *
   * It replaces «la app lee el idioma del teléfono», which **stopped being true**:
   * the app reads the account's preference and falls back to the handset's. The
   * old sentence was accurate when the phone could not read the column and is a
   * lie now, which is the worse half of leaving a sentence behind a change.
   */
  languageFollowsAccount: string;

  // --- 04 the bell ----------------------------------------------------------
  /** The row of quiet links Ajustes carries towards the four account screens. */
  linksLabel: string;

  noticesLabel: string;
  noticesRow: string;
  /** Which way the column is set, now that the app can read it. */
  noticesOn: string;
  noticesOff: string;
  noticesEnable: string;
  noticesDisable: string;
  /**
   * The fallback when a preference could not be written and the API said nothing
   * usable. Its own refusal wins whenever there is one — including
   * `preferences.nothing_to_change`, the 422 for an empty body, which this screen
   * never sends but which is the refusal that names the rule.
   */
  preferencesFailed: string;
  /** The push row lives in Ajustes and is NOT drawn twice. This points at it. */
  pushRow: string;
  pushGoTo: string;

  // --- 05 the danger zone, and it is LAST -----------------------------------
  leavingLabel: string;
  leavingTitle: string;
  leavingLead: string;
  open: string;
  previewLoading: string;
  previewFailed: string;
  previewOrganizations: string;
  previewDocuments: string;
  previewSpotsKept: string;
  previewSpotsNote: string;
  previewSubscription: string;
  /** Sole owner of a studio with more people in it: there is no way out yet. */
  blocked: string;
  cancel: string;
  confirm: string;
  confirmTitle: string;
  confirmBody: string;
  /** The other button of the pair, and it is NOT «Cancelar»: it names its act. */
  confirmKeep: string;
  deleting: string;
  deleteFailed: string;
}

/**
 * PLAN — what this studio pays for, what it has used and what it does not get.
 *
 * Mirrors section `03` of `apps/web/src/pages/studio/ajustes/index.astro`, and it
 * is a screen of its own here because the rest of that page —the portfolio, the
 * operator record, the members— is not a decision anybody takes in a field.
 *
 * ## «Lo que el plan no incluye» is read off the API, not off a table
 *
 * `DESIGN.md` («Lo que el plan no incluye se dice en GRIS, y se dice antes») ends
 * by saying that nothing on a screen may decide what is paid for: the web reads
 * `lib/capacidades.ts`, which reads `planes.ts`, which is tied row by row to
 * `entitlements.py`. A phone that carried a fourth copy of that table would be
 * born out of step, which is the exact failure that file exists to remove.
 *
 * So this screen names only what `/v1/tenant` ITSELF reports as closed: a counter
 * whose cap is **0**, which is the API's own «no incluido» and what the studio's
 * tiles already print in words. The boolean capabilities that carry no counter
 * —publishing on the board, the OCR switch, the unbranded storyboard— do not
 * travel on any route, so the phone does not list them; where one of them is hit,
 * the API's 402 says the whole sentence and the screen paints it.
 */
export interface PlanMessages {
  kicker: string;
  title: string;
  lead: string;
  failed: string;
  retry: string;
  offlineBanner: string;

  // --- 02 the plan itself ---------------------------------------------------
  planLabel: string;

  // --- 03 what it includes, and what has been used ----------------------------
  usageLabel: string;
  /** The counters, in the studio's own words (`capacidades.ts::RECUENTOS`). */
  counters: Record<string, string>;

  // --- 04 what every studio has -----------------------------------------------
  alsoLabel: string;
  /**
   * What every studio has, said as something it HAS. Never a price, another
   * plan, or where or how one pays: App Store 3.1.1 and Google Play's payments
   * policy, guarded by `no-sale.test.ts`.
   */
  freeCore: string;
}

/**
 * BOLSA — the community board, and this studio's own adverts.
 *
 * Mirrors `apps/web/src/pages/studio/bolsa/index.astro` and
 * `bolsa/anuncios/index.astro`. Three of its decisions travel verbatim because
 * they are not layout:
 *
 * - **The board carries NO plan mark.** `DESIGN.md`: what is closed is
 *   PUBLISHING, and applying is free on all four plans. A marked board would tell
 *   a Gratis they are off it, which is false.
 * - **The projection and the consent sentence are SERVED**, never written here.
 *   The row is stored byte for byte with the text that was shown, so a copy in
 *   this catalogue would make the database record a yes to words the screen never
 *   displayed.
 * - **Nothing is a link.** Publishing, closing and applying are all POSTs with
 *   the confirmation in the row, because a link scanner must not be able to
 *   publish an advert.
 */
export interface JobsMessages {
  kicker: string;
  title: string;
  lead: string;
  failed: string;
  retry: string;
  offlineBanner: string;

  // --- 02 the board ---------------------------------------------------------
  boardLabel: string;
  boardEmpty: string;
  boardEmptyBody: string;
  countOne: string;
  countMany: string;
  /** The card's facts, in the web's own words. */
  night: string;
  day: string;
  /** «3» + this. There is no prefix: an hour count needs none in either
   *  language, and an empty half of a pair is a sentence nobody can translate. */
  workSuffix: string;
  workUnknown: string;
  heightBefore: string;
  heightAfter: string;
  requires: string;
  expiresBefore: string;
  openCard: string;
  closeCard: string;

  // --- the projection, folded open ------------------------------------------
  projectionLabel: string;
  projectionLead: string;
  projectionFailed: string;
  projectionName: string;
  projectionHours: string;
  projectionNothing: string;
  apply: string;
  applying: string;
  applyFailed: string;
  applied: string;
  /** The state of an application already sent, in the studio's vocabulary. */
  applicationStates: Record<string, string>;

  // --- 03 the studio's own adverts ------------------------------------------
  mineLabel: string;
  mineEmpty: string;
  mineEmptyBody: string;
  postingStates: Record<string, string>;
  /**
   * «1 candidatura» / «3 candidaturas». TWO keys and not one suffix: seen on the
   * simulator on 2026-09-10 reading «1 candidaturas», which is this app inventing
   * a plural the studio never writes. The board's own count already had the pair.
   */
  applicationsOne: string;
  applicationsMany: string;
  publish: string;
  publishing: string;
  close: string;
  closing: string;
  actionFailed: string;
  /** Creating an advert is a screen with decisions, and it is not this one. */
  createInStudio: string;
  /** The kicker over the grey notice a 402 paints. */
  /** The app's own sentence for the publish 402: no plan named, no price. */
  planGated: string;
  planKicker: string;

  // --- 04 what this board is not --------------------------------------------
  disclaimer: string;
}

/**
 * SOPORTE — telling us something, and seeing what came of what you told us.
 *
 * Mirrors `apps/web/src/pages/studio/soporte/index.astro`. The three vocabularies
 * (`kinds`, `states`) are the API's VALUES with a label beside them, exactly as
 * that screen keeps them: a translated `problema` would name no kind at all.
 *
 * The context —the plan, the environment— is attached by the server. What this
 * app contributes is `path`, and it says out loud that it does: collecting
 * context in silence is what makes people distrust a support form.
 */
export interface SupportMessages {
  kicker: string;
  title: string;
  lead: string;
  failed: string;
  retry: string;
  offlineBanner: string;

  // --- 02 writing to us -----------------------------------------------------
  writeLabel: string;
  write: string;
  kindLabel: string;
  kinds: { problem: string; missing: string; question: string };
  subjectLabel: string;
  subjectPlaceholder: string;
  bodyLabel: string;
  bodyPlaceholder: string;
  send: string;
  sending: string;
  sendFailed: string;
  sent: string;
  attached: string;
  cancel: string;

  // --- 03 the threads -------------------------------------------------------
  threadsLabel: string;
  emptyThreads: string;
  emptyThreadsBody: string;
  states: { new: string; inProgress: string; resolved: string };
  messageOne: string;
  messageMany: string;
  lastActivity: string;
  answered: string;
  /** A thread is READ in the studio: the phone opens one and lists them. */
  readInStudio: string;
}

/**
 * GRABAR LA RUTA A PIE — the recorder's own screen.
 *
 * Its own block and not a corner of `spotSheet`: it is a screen with a headline,
 * a numbered section per state and a form, and folding thirty keys into the
 * sheet's `track` would make one of the two impossible to read.
 *
 * **Not one sentence of permission or compliance in here.** What the copy says
 * about the background grant is what it COSTS the person — «si lo bloqueas, la
 * grabación se para al apagar la pantalla» — never that they must give it.
 */
export interface SpotRecorderMessages {
  kicker: string;
  /** The title while the spot's name has not arrived. */
  title: string;
  back: string;
  failed: string;

  // --- 02 · the walk in progress -------------------------------------------
  liveLabel: string;
  elapsed: string;
  distance: string;
  points: string;
  accuracy: string;
  /** No fix yet: the radio is on and nothing has come back. */
  accuracyWaiting: string;
  waiting: string;

  start: string;
  pause: string;
  resume: string;
  stop: string;
  discard: string;
  discarded: string;

  // --- what the two grants cost, said as a consequence and never as a rule --
  permissionDenied: string;
  foregroundOnlyKicker: string;
  foregroundOnly: string;
  radioFailed: string;

  // --- 03 · the walk that was found on disk --------------------------------
  resumedKicker: string;
  resumedTitle: string;
  resumedBody: string;
  /** A walk on disk that belongs to ANOTHER spot: it is not silently adopted. */
  otherSpotTitle: string;
  otherSpotBody: string;
  /** A walk that another ACCOUNT started on this phone: discard only. */
  otherAccountTitle: string;
  otherAccountBody: string;
  /** A walk from before build 9, which does not say whose it is: also discard only. */
  unlabelledTitle: string;
  unlabelledBody: string;
  /** «3 puntos» / «1 punto»; `{n}` is already formatted. */
  pointsCount: string;
  pointsCountOne: string;
  /** What discarding loses, said BEFORE the first tap. `{points}`, `{date}`. */
  discardLoses: string;
  goToIt: string;
  discardOther: string;
  keepIt: string;
  discardConfirm: string;
  /** A walk nobody has moved for a day or more. `{age}` is one of the three below. */
  staleKicker: string;
  staleBody: string;
  ageHours: string;
  ageDay: string;
  ageDays: string;

  // --- 04 · sending it -----------------------------------------------------
  reviewLabel: string;
  nameLabel: string;
  /** «Ruta a pie · » — the date is appended by the screen from the walk's day. */
  defaultNameBefore: string;
  upload: string;
  uploading: string;
  uploaded: string;
  uploadFailed: string;
  retry: string;
  pendingKicker: string;
  pending: string;
  tooFewPoints: string;
  /** What the API did to the walk, when it did something. Reported, not asked for. */
  decimated: string;
  droppedBefore: string;
  droppedAfter: string;

  // --- the Android notification, which is copy and lives here ---------------
  serviceTitle: string;
  serviceBody: string;
}

/**
 * PUBLICAR UN SPOT, Y CORREGIRLO — the two screens of wave 71, one block.
 *
 * ONE block for two screens on purpose, which is the web's own decision
 * (`studioSpotForm` serves `spots/nuevo.astro` and `[slug]/editar.astro`): they
 * are the same form, and two blocks would be two places for the access scale to
 * drift. What differs between them is a heading and a verb, and those are the
 * six keys at the top.
 *
 * The sentences are that block's **verbatim wherever they fit** — the five rungs
 * of the access scale, the group headings, «sin verificar», «Falta el punto…» —
 * because somebody who filled this form on a computer must not have to learn a
 * second vocabulary on the phone. What is NOT here is the seven controlled
 * lists: those are SERVED, in the reader's language, out of
 * `aerset_domain/spots.py`, so a copy in this file would be a second authority
 * on what the route accepts.
 */
export interface SpotFormMessages {
  // --- the two screens ------------------------------------------------------
  newKicker: string;
  newTitle: string;
  newLead: string;
  editKicker: string;
  editTitle: string;
  editLead: string;
  /** «Publicar un spot» — the community index's own primary action. */
  newSpot: string;
  /** Not yours, or not there. The screen says the same for both, like the web. */
  notFound: string;
  loadFailed: string;
  retry: string;
  offlineBanner: string;

  // --- 02 · the point -------------------------------------------------------
  whereLabel: string;
  whereHint: string;
  /** The one field the screen exists for, so the screen says it itself. */
  pointRequired: string;
  /** The manual fallback: the map needs a native module and can fail to load. */
  manualLabel: string;
  manualHint: string;
  manualPlaceholder: string;
  manualInvalid: string;
  manualSubmit: string;
  /** The second point, and what it is FOR — never «optional» on its own. */
  takeoffLabel: string;
  takeoffHint: string;
  takeoffUseHere: string;
  takeoffClear: string;

  // --- 03 · what it is ------------------------------------------------------
  whatLabel: string;
  name: string;
  description: string;
  descriptionPlaceholder: string;
  notes: string;
  takeoffNotes: string;
  video: string;
  videoHint: string;
  optional: string;

  // --- 04 · how you get there ----------------------------------------------
  accessLabel: string;
  /** The three halves of «Documentarlo suma +10 puntos: …». */
  accessNoteBefore: string;
  accessPoints: string;
  accessNoteAfter: string;
  walkMinutes: string;
  walkMinutesHint: string;
  accessNotes: string;
  difficultyLabel: string;
  /** The five rungs, verbatim from `aerset_domain.spots.ACCESS_DIFFICULTY`. */
  scale: { label: string; description: string }[];
  difficultyClear: string;

  // --- the seven controlled lists ------------------------------------------
  groups: {
    droneTypes: string;
    environment: string;
    obstacles: string;
    obstaclesHelp: string;
    cautions: string;
    bestTime: string;
    accessModes: string;
    takeoffFlags: string;
  };
  /** The lists did not arrive. The essentials still save, so it is a `warn`. */
  vocabularyUnavailable: string;

  // --- sending it -----------------------------------------------------------
  /** The three halves of «Al publicarlo quedará marcado como sin verificar: …». */
  unverifiedBefore: string;
  unverifiedWord: string;
  unverifiedAfter: string;
  publish: string;
  publishing: string;
  save: string;
  saving: string;
  saved: string;
  cancel: string;
  saveFailed: string;
  /** What is missing, by the key `validate` answers with. */
  problems: {
    nameTooShort: string;
    nameTooLong: string;
    pointRequired: string;
    pointOutOfRange: string;
    takeoffOutOfRange: string;
    minutesUnreadable: string;
    minutesOutOfRange: string;
    difficultyOutOfRange: string;
  };
}

/**
 * «Rodando»'s TOWER (#372): the crew channel. What the API composes — a crew call's
 * sentence, who is here — arrives ready; these are the screen's own words.
 */
export interface TowerMessages {
  title: string;
  button: string;
  buttonLabel: string;
  unread: string;
  close: string;
  tabs: { status: string; tower: string };
  notRadio: string;
  foregroundOnly: string;
  closedTitle: string;
  closedBody: string;
  connection: Record<string, string>;
  connectionHint: Record<string, string>;
  here: string;
  nobodyElse: string;
  you: string;
  someone: string;
  roles: Record<string, string>;
  sections: { calls: string; log: string };
  calls: Record<string, string>;
  callHints: Record<string, string>;
  callLabel: string;
  sectorTitle: string;
  sectors: Record<string, string>;
  sectorsLong: Record<string, string>;
  customPlaceholder: string;
  sendCall: string;
  /** On the call in flight, under its name. */
  callSending: string;
  /** On the call just sent, under its name, for a moment. */
  callSent: string;
  /** Said by the screen reader when a call went out. */
  callSentA11y: string;
  send: string;
  cancel: string;
  count: string;
  composerPlaceholder: string;
  composerLabel: string;
  talk: {
    idle: string;
    hint: string;
    recording: string;
    opening: string;
    releaseToSend: string;
    releaseToCancel: string;
    sending: string;
    label: string;
    a11yHint: string;
  };
  talkErrors: Record<string, string>;
  sendFailed: string;
  sendOffline: string;
  /** Sharing a «Preguntar» answer failed with no sentence from the server. */
  shareFailed: string;
  /**
   * A «Preguntar» answer SHARED in the log (migration 0160): who shared it, the
   * question, the assistant's words, what it consulted and when, and the assistant's
   * rule (#223) always — the web's words. `{who}`, `{list}`, `{clock}`. Never spoken.
   */
  sharedAnswer: {
    kicker: string;
    by: string;
    byYou: string;
    consulted: string;
    answeredAt: string;
    /**
     * What the assistant consulted, as NOUNS («Consultó: la normativa»), keyed like
     * `packages/live-core/ask-progress.ts::STEP_KEYS` — the streamed card's words are
     * verbs in progress and read wrong after «Consultó:».
     */
    sources: {
      projects: string;
      shoots: string;
      operator: string;
      equipment: string;
      documents: string;
      flightHours: string;
      flight: string;
      lawCatalogue: string;
      aerodromes: string;
      droneCatalogue: string;
      sky: string;
      lookup: string;
    };
    advisory: string;
  };
  note: {
    play: string;
    stop: string;
    label: string;
    pending: string;
    failed: string;
    empty: string;
    expired: string;
    playFailed: string;
    none: Record<string, string>;
  };
  empty: string;
  alertSource: string;
}

/**
 * «Rodando» (#341): the command post of the day of the shoot. Sentences only —
 * frequencies, clocks and ages are composed by `packages/live-core`, and what the
 * VOICE says is the API's announcer, never a string of this catalogue.
 */
export interface LiveMessages {
  kicker: string;
  openFromSheet: string;
  openFromSheetHint: string;
  back: string;
  chipNotStarted: string;
  chipRunning: string;
  /** The big session clock's accessible name (#369). */
  sessionElapsed: string;
  chipEnded: string;
  experimental: string;
  /**
   * The live socket's state (ADR-059): «en directo» while the WebSocket is connected
   * (everything pushed, nothing polled), «respaldo» while it is down and the screen
   * polls; the offline band says «sin datos desde las HH:MM» when neither answers.
   */
  connection: {
    live: string;
    fallback: string;
    connecting: string;
    /** «2 conectados», with `{n}`. */
    watching: string;
    watchingOne: string;
    you: string;
    hidden: string;
    devices: { web: string; phone: string; tablet: string };
    /** The accessible name of the list of who is watching. */
    watchersLabel: string;
  };
  start: string;
  end: string;
  endQuestion: string;
  endConfirm: string;
  endCancel: string;
  startFailed: string;
  endFailed: string;
  sections: {
    alert: string;
    wind: string;
    light: string;
    frequencies: string;
    checklist: string;
    data: string;
  };
  noAlertTitle: string;
  noAlertBody: string;
  queueMore: string;
  alertTypes: Record<string, string>;
  sources: Record<string, string>;
  ago: string;
  units: { seconds: string; minutes: string; hours: string };
  wind: {
    mean: string;
    gusts: string;
    unit: string;
    limitOwn: string;
    limitGeneric: string;
    noLimit: string;
    unavailable: string;
    aloft: string;
  };
  light: {
    sunsetIn: string;
    sunsetPassed: string;
    afterDusk: string;
    sunset: string;
    civilDusk: string;
    unavailable: string;
  };
  frequencies: { provenance: string; none: string };
  checklist: {
    phases: Record<string, string>;
    done: string;
    phaseDone: string;
    phaseEmpty: string;
    none: string;
    more: string;
    markQueued: string;
    markFailed: string;
    tickLabel: string;
  };
  /** «Escanear equipo» (#371): a scanned label ticks its kit line. */
  scan: {
    open: string;
    title: string;
    count: string;
    pointHint: string;
    permissionAsk: string;
    permissionGrant: string;
    cameraDenied: string;
    codeLabel: string;
    codePlaceholder: string;
    submit: string;
    ticked: string;
    queued: string;
    failed: string;
    already: string;
    notAssignedNamed: string;
    notAssigned: string;
    unreadable: string;
    noKit: string;
    scope: string;
    here: string;
    pending: string;
    close: string;
  };
  data: {
    traffic: string;
    weather: string;
    notam: string;
    kp: string;
    online: string;
    offline: string;
    unavailable: string;
    packageSaved: string;
    packageNone: string;
  };
  offlineBand: string;
  offlineTitle: string;
  offlineBody: string;
  backgroundBand: string;
  backgroundOk: string;
  keepOpen: string;
  map: {
    label: string;
    loading: string;
    unavailable: string;
    recenter: string;
    caveat: string;
    noCoords: string;
    /** After the outer ring's «15 KM ·» (the API's `radius_km`). */
    trafficScope: string;
    /** `{km}`: no aircraft seen — said, never «no hay tráfico» (#223). */
    noneVisible: string;
  };
  voice: {
    active: string;
    briefing: string;
    nextIn: string;
    briefOff: string;
    waiting: string;
    waitingDetail: string;
    landed: string;
    landedDetail: string;
    muted: string;
    mutedDetail: string;
    /** WHO speaks, always: the premium voice or the system one, and why. */
    premiumVoice: string;
    systemVoice: string;
    /** `{voice}` · `{why}`. */
    sourceWhy: string;
    why: {
      no_minutes: string;
      offline: string;
      error: string;
      not_in_plan: string;
      declined: string;
      loading: string;
    };
    /** The voice settings: the gender and «Probar la voz». */
    settingsOpen: string;
    settingsTitle: string;
    gender: string;
    genders: { m: string; f: string };
    genderNote: string;
    test: string;
    testNote: string;
    saved: string;
    saveFailed: string;
    close: string;
  };
  ask: {
    idle: string;
    holdHint: string;
    tapHint: string;
    listening: string;
    releaseHint: string;
    thinking: string;
    noQuotaHint: string;
    label: string;
    repeat: string;
    mute: string;
    unmute: string;
  };
  answer: {
    speakNow: string;
    thinkingBody: string;
    /**
     * What the card says while the answer is being made (`/v1/live/voice/ask/stream`),
     * keyed like `packages/live-core/ask-progress.ts::STEP_KEYS` — the web's words.
     * Painted, never spoken.
     */
    steps: {
      transcribing: string;
      thinking: string;
      writing: string;
      voicing: string;
      projects: string;
      shoots: string;
      operator: string;
      equipment: string;
      documents: string;
      flightHours: string;
      flight: string;
      lawCatalogue: string;
      aerodromes: string;
      droneCatalogue: string;
      sky: string;
      lookup: string;
    };
    elapsedLabel: string;
    stepFailed: string;
    title: string;
    close: string;
    advisory: string;
    truncated: string;
    interrupted: string;
    replay: string;
    /**
     * «Compartir con la tripulación» (migration 0160): only the asker's card, only with
     * the tower open. The web's words.
     */
    share: string;
    sharing: string;
    shared: string;
    shareHint: string;
    typing: string;
    typingWhy: string;
    placeholder: string;
    send: string;
    noQuota: string;
    noQuotaBody: string;
    noQuotaTop: string;
    support: string;
    noMicrophone: string;
    micUnavailable: string;
    nothingHeard: string;
    failed: string;
    offline: string;
  };
  briefTitle: string;
  notEnabled: { kicker: string; title: string; body: string; support: string };
  ended: { title: string; summary: string; logbook: string };
  noCoords: string;
  /**
   * The site filmed before take-off (#370). CHROME only: every sentence about the
   * clip (status, error, observations, disclaimer, notes, proposals) is the API's.
   */
  preflightVideo: {
    kicker: string;
    lead: string;
    needsSession: string;
    record: string;
    pick: string;
    recorderTitle: string;
    recorderHint: string;
    recordStart: string;
    recordStop: string;
    recordCancel: string;
    secondsLeft: string;
    cameraStarting: string;
    preparing: string;
    uploading: string;
    frameAt: string;
    frameMissing: string;
    observationsTitle: string;
    observationAt: string;
    mark: string;
    remove: string;
    removeQuestion: string;
    removeConfirm: string;
    removeCancel: string;
    removeFailed: string;
    retry: string;
    dismiss: string;
    open: string;
    summaryNone: string;
    close: string;
    cameraDenied: string;
    noCamera: string;
    recordFailed: string;
    pickFailed: string;
    tooLong: string;
    tooBig: string;
    noDuration: string;
    offline: string;
    uploadFailed: string;
    readFailed: string;
  };
  tower: TowerMessages;
}

export interface Messages {
  tabs: TabsMessages;
  link: LinkMessages;
  flights: FlightsMessages;
  replay: ReplayMessages;
  share: ShareMessages;
  import: ImportMessages;
  today: TodayMessages;
  field: FieldMessages;
  projects: ProjectsMessages;
  clients: ClientsMessages;
  shoots: ShootsMessages;
  live: LiveMessages;
  fly: FlyMessages;
  map: MapMessages;
  assistant: AssistantMessages;
  studio: StudioMessages;
  equipment: EquipmentMessages;
  papers: PapersMessages;
  crew: CrewMessages;
  training: TrainingMessages;
  regulation: RegulationMessages;
  catalogue: CatalogueMessages;
  occurrences: OccurrencesMessages;
  locations: LocationsMessages;
  spots: SpotsMessages;
  spotForm: SpotFormMessages;
  spotSheet: SpotSheetMessages;
  spotActions: SpotActionsMessages;
  spotRecorder: SpotRecorderMessages;
  notices: NoticesMessages;
  account: AccountMessages;
  plan: PlanMessages;
  jobs: JobsMessages;
  support: SupportMessages;
  settings: SettingsMessages;
  blocked: BlockedMessages;
  guard: GuardMessages;
  roles: RoleMessages;
  common: CommonMessages;
  dev: DevMessages;
}
