// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatNumber, type NumberLocale, readNumber, UnreadableNumber } from '@numbers';
import { type DragEvent, type FormEvent, useEffect, useId, useRef, useState } from 'react';
import { studioButtonVariants } from '@/components/ui/button-studio';
import type { DjiFlightImport, FlightImportJob, FlightImportKnownItem } from '@/lib/api';
import type { FlightImportMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';
import {
  chunk,
  digestOf,
  HASH_CHUNK,
  isSettled,
  POLL_CHUNK,
  type Progress,
  progressOf,
  type Stage,
  UPLOAD_CHUNK,
  UPLOAD_LANES,
  withLanes,
} from './importQueue';
import {
  type Draft,
  draftFromProposal,
  headOf,
  type Kind,
  kindOfFile,
  type ReadableField,
  readFromTheRecord,
} from './prefill';
import type { FlightRow } from './rows';

/**
 * Reading flight records, DJI's included (issue #242, wave 56).
 *
 * ## Why this one is an island when the CSV import is a plain form
 *
 * The logbook screen imports a CSV with one POST and no JavaScript at all, and
 * that stays exactly as it is. A DJI record cannot be read that way: the file is
 * encrypted, its keychain is asked of DJI, and the API answers **202 with a job**
 * that has to be polled. Holding a request open across somebody else's third
 * party is how a screen ends up saying nothing for thirty seconds and then
 * timing out; polling can say «leyendo el registro» and, when it goes wrong, say
 * WHICH thing went wrong.
 *
 * The same screen takes a CSV too, and that is not tidiness. Issue #242's F0
 * made a design constraint of DJI's own agreement: the key «may be revoked at
 * any time by DJI», so **the DJI import cannot be load-bearing**. When the read
 * fails with `dji.unavailable` the picker keeps taking Litchi and Airdata, and
 * the screen says so instead of leaving somebody in front of a door that no
 * longer opens.
 *
 * ## Wave 56: MANY records, and a wait that is honest about itself
 *
 * Nobody flies once. A card comes back from a shoot with a dozen `.txt` on it,
 * so a screen that reads one at a time is a screen asking a person to run the
 * loop. There is **one row per file** now, each with its own state, its own way
 * out and its own name — the name the person recognises, never a job id — and
 * two ways to finish: confirm a proposal from its own row, or «guardar todos los
 * que estén listos», which uses each row's prefilled values, aircraft matched by
 * serial included.
 *
 * The other half is the wait. The owner measured a record taking **five minutes
 * to even start**, which 56a fixes on the server (the worker is woken at once).
 * What this screen owes is not a spinner: it polls at **one second**, it says
 * what is happening, and past twenty seconds it changes what it PROMISES —
 * «puedes seguir y te avisamos» — because 56a's in-app notice is what brings
 * somebody back. Nothing here spins for ever: a poll that runs out says so and
 * offers the read again.
 *
 * ## What this component deliberately does NOT import
 *
 * `@/lib/api`, as a value. Its types are erased at compile time and cost the
 * browser nothing; the module itself reads `astro:env/server` and would drag the
 * whole server client into the bundle. Everything it needs travels through the
 * four proxies under `pages/studio/vuelos/importar/`, which is the rule for the
 * entire studio: **the browser never talks to the API**. The catalogue is not
 * imported either, for the reason written in `messages.ts` — an island that
 * imports it ships `es.ts` AND `en.ts` to the browser — so the words arrive as a
 * property.
 *
 * ## Wave 60: ONE entrance, and a form that stops asking what it was told
 *
 * The owner met this screen on stg with a real record and reported four things
 * (issue #254), all of them about the same seam: the picker was the browser's own
 * «Choose file» in muted grey, its `accept` greyed his `.txt` records OUT of the
 * macOS dialog, forcing one into the logbook's hand-typed form came back as a red
 * error box saying «Acepta antes de subirlo», and after a successful read the
 * form still asked for the date, the two times and the place.
 *
 * So this island is now **the** way in on both screens — `/studio/vuelos` and
 * `/studio/vuelos/importar` — with the plain `<form>` kept as a `<noscript>`
 * fallback. It carries **no `accept`** (the dialog greys nothing out) and it
 * decides what a file is from its **first twelve bytes** rather than from its
 * name (`prefill.ts`, the API's own header check).
 *
 * ## Wave 62: the DJI consent is gone, and nothing replaces it here
 *
 * The owner decided on 2026-09-09 (ADR-026's amendment 3) that uploading a DJI
 * record asks for nothing — «importas y lees, punto» — and turned down the
 * alternative of one acceptance per studio. So this island no longer carries a
 * notice block, a checkbox or a `dji.consent_required` step: you pick the file,
 * it goes up, the worker reads it, you get a proposal. What is owed to the pilot
 * is the NOTICE, and it lives in `/legal/privacidad`.
 *
 * ## And nothing here is written until somebody presses save
 *
 * The proposal is a proposal: the record knows when and where, it does not know
 * for which shoot, with which aircraft or under which commission. That was
 * ADR-026's decision for the CSV and it did not change for the black box — nor
 * for twelve records at once, which is why «guardar todos» confirms rows that
 * are ready and never rows that are still being read.
 */

/**
 * `Stage`, the three numbers a mass import runs on and the tally under the bar
 * live in `importQueue.ts` since wave 64. What moved is everything that can be
 * MEASURED without a browser — see that module's header, and `importQueue.test.ts`,
 * which is why the arithmetic that broke on thirty-five files is now asserted
 * rather than read.
 */
interface Item {
  /** Local, ours, and never the job id: a row exists before any job does. */
  key: string;
  /** The bytes, kept so «reintentar» costs the person nothing. */
  file: File;
  name: string;
  kind: Kind;
  stage: Stage;
  jobId: string | null;
  proposal: DjiFlightImport | null;
  matchedBySerial: boolean;
  errorCode: string | null;
  errorText: string | null;
  /** What to do about that failure. See `failureOf`. */
  action: 'retry' | 'byHand' | 'later' | null;
  /** The flight this record was already imported as (a duplicate). */
  duplicateFlightId: string | null;
  /** The flight that came out of confirming it. */
  flightId: string | null;
  draft: Draft | null;
  open: boolean;
  /** When the read started, for the twenty-second sentence. */
  readingSince: number;
  slow: boolean;
  polls: number;
  /**
   * The SHA-256 of the bytes, computed HERE before anything is uploaded (#248).
   *
   * `null` means «not computed»: either it has not been asked for yet, or the
   * browser has no `crypto.subtle` — a hardened setting, an insecure context —
   * and in that case the file simply goes up, which is what this product did
   * before the digest existed. A precheck that failed closed would refuse to
   * import anything at all over a setting nobody chose for this.
   */
  sha: string | null;
  /**
   * The API recognised this digest before the upload, so this row's verdict cost
   * neither a wait, nor a keychain request to DJI, nor a byte of anybody's data
   * allowance. It is remembered because it changes what the row OFFERS: a
   * recognised refusal earns «subir de todas formas», and a row that really went
   * up and failed earns «reintentar».
   */
  known: boolean;
  /** The digest was asked about, whatever the answer. It is what lets the row
   *  say «comprobando» instead of standing there looking idle. */
  checked: boolean;
}

export interface DroneOption {
  id: string;
  label: string;
  serial: string | null;
}

export interface ShootOption {
  id: string;
  label: string;
}

interface Props {
  copy: FlightImportMessages;
  drones: DroneOption[];
  shoots: ShootOption[];
  flights: FlightRow[];
  defaultPilot: string;
  /** The convention this person writes numbers in (issue #226, migration 0096). */
  locale: NumberLocale;
  /**
   * Jobs to pick up where they were left: the in-app bell links here with
   * `?job=<id>` when a read finished after the person walked away (56a). A
   * resumed row has no bytes on this machine, so «reintentar» is not offered
   * for it — the record is parked on the server and a re-upload dedupes anyway.
   */
  resumeJobIds?: string[];
  /**
   * Whether this island paints the logbook underneath it (wave 60).
   *
   * On `/studio/vuelos/importar` it does: the screen is the flow and the six last
   * flights are the way back out. On `/studio/vuelos` it does NOT — the whole
   * logbook is already on that page, in a table with its filters and its order,
   * and a second, shorter list of the same rows two panels away is a screen
   * answering the same question twice.
   */
  showList?: boolean;
}

/**
 * One second between polls, and five minutes of them.
 *
 * It was two seconds, and one is the wave-56 half of the honest wait: 56a's
 * target is under two seconds to `running` and under fifteen to `done`, so a
 * two-second poll could spend the whole of a good read saying «en cola». The
 * cost is bounded and measured against what a poll actually is — one `GET` that
 * reads a row and writes nothing.
 */
const POLL_MS = 1000;
const POLL_MAX = 300;

/** Past this, the wait stops promising it is nearly there. */
const SLOW_AFTER_MS = 20_000;

/**
 * Past this many rows, the ones that are FINISHED fold away.
 *
 * Eight, measured on a 375 px screen: a row is about 76 px with its name, its
 * state and its buttons, so nine of them already fill a phone and thirty-five is
 * a page whose useful end — the proposals still waiting to be confirmed — is four
 * screens down. A failure never folds: it is finished and it still wants
 * something from a person.
 */
const COLLAPSE_AFTER = 8;

/**
 * Metres with a thousands DOT, by hand and in every language — copied from the
 * logbook screen deliberately, including its remainder: `@numbers` groups no
 * thousands, so using it here would print `2500 m` on the Spanish screen while
 * the table beside it prints `2.500 m`. Widening `@numbers` is its own change.
 */
const metres = (m: number) => `${String(m).replace(/\B(?=(\d{3})+(?!\d))/g, '.')} m`;

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/**
 * WHAT THIS ISLAND SAYS OUT LOUD (issue #257).
 *
 * The owner's report was that after an import «la web se queda con la info
 * anterior», and the cause is that this component is not always the whole
 * screen. On `/studio/vuelos` it runs with `showList={false}` because the book
 * is already painted there BY THE SERVER, so re-reading its own (hidden) list
 * told nobody: the table on the left kept showing what it showed before.
 *
 * So it announces on `document`, and whoever cares listens:
 *
 *   - `aerset:flight-created`, with the id of the flight the confirmation
 *     just created. `/studio/vuelos` asks its book again and marks that row;
 *   - `aerset:flight-import-finished`, with the job and the status it landed
 *     on (`done`, `failed` or `duplicate`), which is the moment the worker's
 *     bell also rings. It creates nothing on its own — a proposal still has to
 *     be confirmed — and it is what lets the header's Avisos counter stop being
 *     a number frozen until the next navigation.
 *
 * Events and not a callback prop, for two reasons that are the same reason: the
 * listeners are not the island's parents (the layout's header is three
 * components up, and the logbook is a sibling `<section>` rendered by the
 * server), and an island that took an `onCreated` would make every screen that
 * mounts it wire something up. What is published here is a FACT about the
 * account's data, and a fact has no single addressee.
 *
 * The names are prefixed because `document` is shared with the whole page.
 */
const FLIGHT_CREATED = 'aerset:flight-created';
const IMPORT_FINISHED = 'aerset:flight-import-finished';

/** Told to whoever is listening. `document` and not `window`: it is the node
 *  every enhancement in this studio already binds to, and it survives the view
 *  transitions the studio's `<ClientRouter />` performs. */
function announce(name: string, detail: Record<string, unknown>) {
  // Guarded because this module is also imported by the server render, where
  // there is no document at all.
  if (typeof document === 'undefined') return;
  document.dispatchEvent(new CustomEvent(name, { detail }));
}

/** The seconds of video as `m:ss`, which is how a camera counts them. */
function asClock(seconds: number): string {
  const m = Math.floor(seconds / 60);
  return `${m}:${String(Math.round(seconds % 60)).padStart(2, '0')}`;
}

/**
 * Where a duplicate points, if anywhere.
 *
 * `flight_id` first and `duplicate_of` as the fallback, which is the order
 * migration 0106's own `CHECK` describes: either the earlier import already
 * became a flight, or its proposal is still waiting to be confirmed. They are
 * NOT interchangeable — `duplicate_of` is a JOB — so only the first one earns a
 * link, and the second earns a different sentence. Sending somebody to a flight
 * that does not exist yet is the dead end this distinction exists to avoid.
 */
function duplicateFlightOf(job: FlightImportJob): string | null {
  return job.flight_id ?? null;
}

export default function FlightLogImporter({
  copy,
  drones,
  shoots,
  flights,
  defaultPilot,
  locale,
  resumeJobIds = [],
  showList = true,
}: Props) {
  const fileFieldId = useId();
  const formIds = useId();

  const [items, setItems] = useState<Item[]>([]);
  const [dropping, setDropping] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** DJI answered that it is not available. The CSV path stays open and says so. */
  const [djiOff, setDjiOff] = useState(false);
  const [savingAll, setSavingAll] = useState(false);
  /** How far «guardar todos» has got. See `saveAll`. */
  const [savedSoFar, setSavedSoFar] = useState({ done: 0, total: 0 });
  /**
   * Whether the rows that are finished are shown.
   *
   * Closed by default past `COLLAPSE_AFTER`, and it is a phone decision measured
   * on one: thirty-five rows of three lines each is a page nobody scrolls to the
   * end of, and the rows that still need something — a proposal to confirm, a
   * failure to retry — are the ones that get buried. What is collapsed is only
   * ever what is DONE: a flight, a duplicate, a refusal.
   */
  const [showSettled, setShowSettled] = useState(false);
  const [rows, setRows] = useState<FlightRow[]>(flights);
  const [listWarning, setListWarning] = useState<string | null>(null);

  /**
   * The list as the POLL LOOP sees it.
   *
   * The loop lives outside React's render, so reading `items` inside it would
   * read the array it closed over — the twelve rows as they were before the first
   * answer landed. Every write goes through `apply`, which moves the ref and the
   * state together.
   */
  const itemsRef = useRef<Item[]>([]);
  /** Set when the component goes away mid-poll: a `setState` after that is a
   *  React warning and, worse, a request nobody is waiting for. */
  const abandoned = useRef(false);
  /** One poll loop, however many rows are reading. */
  const polling = useRef(false);
  /**
   * How many uploads are still in flight.
   *
   * The poll loop stops when there is nothing left to ask about, and without this
   * it would stop **one second after starting**: the first tick happens while the
   * request that mints the job ids is still travelling, so it finds no row with a
   * job and gives up on twelve records that are about to have one. Counted rather
   * than a boolean, because a retry can start while a batch is still going up.
   */
  const uploads = useRef(0);
  /**
   * The digest pass that is running, if one is.
   *
   * `readAll` waits on it, and that wait is the whole point of the precheck: a
   * person who drops a card and presses «leer» in the same second must not upload
   * thirty-five files the API is about to say it already has. It is a ref and not
   * state because nothing on screen renders it — the rows say «comprobando» off
   * their own `checked`.
   */
  const recognising = useRef<Promise<void> | null>(null);

  useEffect(
    () => () => {
      abandoned.current = true;
    },
    [],
  );

  // A bell brought this person back: seed one reading row per job and ask.
  // biome-ignore lint/correctness/useExhaustiveDependencies: mount only — the ids come from the address bar and do not change underneath
  useEffect(() => {
    const ids = resumeJobIds.filter((id) => /^[0-9a-f-]{36}$/i.test(id));
    if (ids.length === 0) return;
    apply((list) => [
      ...list,
      ...ids
        .filter((id) => !list.some((i) => i.jobId === id))
        .map(
          (id): Item => ({
            key: `resume:${id}`,
            file: new File([], ''),
            name: copy.resumed,
            kind: 'dji',
            stage: 'reading',
            jobId: id,
            proposal: null,
            matchedBySerial: false,
            errorCode: null,
            errorText: null,
            action: null,
            duplicateFlightId: null,
            flightId: null,
            draft: null,
            open: true,
            readingSince: Date.now(),
            slow: false,
            polls: 0,
            // A resumed row carries no bytes at all, so there is nothing to
            // digest: the record is parked on the server and the job id IS the
            // identity here.
            sha: null,
            known: false,
            checked: true,
          }),
        ),
    ]);
    void poll();
  }, []);

  function apply(next: (list: Item[]) => Item[]) {
    itemsRef.current = next(itemsRef.current);
    setItems(itemsRef.current);
  }

  function patch(key: string, changes: Partial<Item>) {
    apply((list) => list.map((i) => (i.key === key ? { ...i, ...changes } : i)));
  }

  // ── Choosing files ────────────────────────────────────────────────────────

  /**
   * Take these files, and decide what each one IS from its own bytes.
   *
   * `async` since wave 60: the header is read HERE so a file that we cannot read
   * at all is refused before it costs somebody a wait and their data allowance.
   * Twelve bytes per file, off a `Blob.slice`, so a card with a dozen records
   * costs a dozen reads of twelve bytes.
   *
   * The rows are added in ONE `apply` after all the heads are read, and not one
   * by one: twelve renders to add twelve rows is twelve chances to paint a list
   * mid-flight.
   */
  async function add(chosen: FileList | File[] | null) {
    if (!chosen) return;
    setError(null);
    const picked = Array.from(chosen).filter((f) => f.size > 0);
    if (picked.length === 0) return;
    const heads = await Promise.all(picked.map((file) => headOf(file)));
    apply((list) => [
      ...list,
      ...picked.map((file, n) => {
        const kind = kindOfFile(heads[n], file.size, file.name);
        return {
          // `Date.now()` alone ties for files added in the same tick, and a tied
          // key is React painting one row's state onto another's.
          key: `${Date.now()}-${n}-${file.name}`,
          file,
          name: file.name,
          kind,
          // Refused HERE and not after the upload: a refusal that costs somebody
          // a wait and their data allowance is a worse refusal for saying the
          // same. And it is refused on its OWN row — the other eleven go up.
          stage: (kind === 'unsupported' ? 'unsupported' : 'unsent') as Stage,
          jobId: null,
          proposal: null,
          matchedBySerial: false,
          errorCode: null,
          errorText: null,
          action: null,
          duplicateFlightId: null,
          flightId: null,
          draft: null,
          open: false,
          readingSince: 0,
          slow: false,
          polls: 0,
          sha: null,
          known: false,
          // A file we cannot read at all is not worth asking about: it will never
          // have been uploaded, so no job of ours can carry its digest.
          checked: kind === 'unsupported',
        };
      }),
    ]);
    // …and now ask, WITHOUT uploading anything, which of them this studio has
    // already been sent. The rows are on screen before this starts: a person who
    // dropped thirty-five files sees thirty-five rows immediately and watches the
    // verdicts land on them, rather than waiting on a spinner for a check.
    recognising.current = recognise();
    await recognising.current;
  }

  function drop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDropping(false);
    void add(event.dataTransfer?.files ?? null);
  }

  function remove(key: string) {
    apply((list) => list.filter((i) => i.key !== key));
  }

  function clearAll() {
    apply(() => []);
    setError(null);
  }

  /**
   * WHICH OF THESE FILES HAVE WE ALREADY BEEN SENT — asked with the digests and
   * never the bytes (issue #248).
   *
   * ## The list of already-rejected files is the JOBS, and there is no new table
   *
   * `flight_import_jobs` keeps the SHA-256 of every record that ever arrived, its
   * status and, when it failed, the key that says why. That IS the memory the
   * issue asks for, so a table beside it would be a second truth about one fact —
   * and the first thing the two would disagree about is a record whose job left
   * with the account. What the API adds on top of the row is one derived field
   * (`blocked`), and where that line is drawn is argued there, once, rather than
   * here and in every screen that asks.
   *
   * ## What each answer does to a row, and why none of them is «error»
   *
   * - `confirmed` / `duplicate` — this record is already a flight, or already a
   *   duplicate of one. The row says so and offers the flight. It is not a
   *   failure: somebody who drops a whole card in has every reason to be
   *   re-importing half of it.
   * - `done` / `queued` / `running` — there is a live job for these exact bytes.
   *   The row ADOPTS it and the poll picks it up, so a file whose read was
   *   interrupted by a closed tab is resumed instead of being uploaded again.
   *   This is the case that saves the most: the record is already parked, and
   *   DJI's keychain has already been paid for.
   * - `failed` with `blocked` — refused for what it contains. The row says so and
   *   offers «subir de todas formas», because a person who knows something we do
   *   not must not be locked out by a memory.
   * - `failed` and not blocked — DJI was down, or we were. Nothing is marked: the
   *   file goes up exactly as it would have.
   *
   * ## What it does NOT cover, and that is the shape of the data
   *
   * A Litchi or Airdata CSV. Those are read in the request itself and never
   * become a job, so there is no digest of one anywhere — which is exactly right:
   * a CSV is a few kilobytes read in milliseconds, and the cost this saves is a
   * twenty-megabyte upload plus a keychain request to a third party. What is
   * remembered is what was expensive.
   *
   * ## It never fails loudly, and that is deliberate
   *
   * Every exit is «upload it, then». A precheck is an optimisation over a flow
   * that already works, so a browser with no `crypto.subtle`, an offline moment
   * or a 500 from this handler must cost a person nothing but the upload they
   * were about to do anyway.
   */
  async function recognise(): Promise<void> {
    const pending = itemsRef.current.filter((i) => !i.checked && i.stage === 'unsent');
    if (pending.length === 0) return;
    // Hashing thirty-five files is thirty-five reads of a whole file into memory,
    // so they go through the same lanes the uploads do rather than all at once: a
    // browser asked for 700 MB of ArrayBuffer in one tick is a tab that dies.
    const digests = await withLanes(
      pending.map((item) => () => digestOf(item.file)),
      UPLOAD_LANES,
    );
    if (abandoned.current) return;
    pending.forEach((item, n) => {
      patch(item.key, { sha: digests[n] ?? null, checked: true });
    });

    // A LIST per digest and not one row: dropping the same record twice in one
    // go is exactly what happens when a card is copied before it is wiped, and a
    // map that kept the last would leave the other row saying nothing.
    const byHash = new Map<string, Item[]>();
    pending.forEach((item, n) => {
      const sha = digests[n];
      if (typeof sha !== 'string') return;
      byHash.set(sha, [...(byHash.get(sha) ?? []), item]);
    });
    if (byHash.size === 0) return;
    for (const group of chunk([...byHash.keys()], HASH_CHUNK)) {
      try {
        const res = await fetch('/studio/vuelos/importar/conocidos', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hashes: group }),
        });
        if (!res.ok) continue;
        const payload = (await res.json()) as { known?: FlightImportKnownItem[] };
        if (abandoned.current) return;
        for (const verdict of payload.known ?? []) {
          for (const item of byHash.get(verdict.sha256) ?? []) {
            if (verdict.status === 'confirmed' || verdict.status === 'duplicate') {
              patch(item.key, {
                stage: 'duplicate',
                known: true,
                jobId: verdict.job_id,
                duplicateFlightId: verdict.flight_id,
              });
            } else if (verdict.status !== 'failed') {
              // A live job for these exact bytes: join it. The row is `reading`
              // rather than `queued` because the poll answers what it really is on
              // its first tick, and «en cola» over a job that is running would be a
              // sentence corrected a second later.
              patch(item.key, {
                stage: 'reading',
                known: true,
                jobId: verdict.job_id,
                readingSince: Date.now(),
                polls: 0,
              });
            } else if (verdict.blocked) {
              patch(item.key, {
                stage: 'failed',
                known: true,
                errorCode: verdict.error_code,
                errorText: verdict.error_message || copy.errors.generic,
                action: null,
              });
            }
          }
        }
      } catch {
        // Asked and not answered. The files go up, which is what they would have
        // done with no precheck at all.
      }
    }
    // A row that adopted a live job has to be polled, and nobody pressed
    // anything: the loop is started here or that row reads «leyendo» for ever.
    if (itemsRef.current.some((i) => i.stage === 'reading' && i.jobId)) void poll();
  }

  /** Send this one anyway. The memory said it was refused before; the person
   *  says otherwise, and a memory is not a lock. */
  async function uploadAnyway(item: Item) {
    if (item.file.size === 0) return;
    patch(item.key, { known: false, errorCode: null, errorText: null, action: null });
    await Promise.all([poll(), upload([item])]);
  }

  // ── Reading ───────────────────────────────────────────────────────────────

  /** Which sentence and which way out a failed job earns. Never a generic one
   *  when the API named the failure: «no se pudo» does not tell a pilot whether
   *  to try again. */
  function failureOf(
    code: string | null | undefined,
    message: string | null | undefined,
  ): { text: string; action: Item['action'] } {
    switch (code) {
      // Ours and not DJI's, and saying so is the point of the key existing: sent
      // to look at DJI's status page, somebody waits for a third party to fix
      // what a retry fixes.
      case 'dji.storage_unavailable':
        return { text: copy.errors.storageUnavailable, action: 'retry' };
      case 'dji.unreadable_output':
        return { text: copy.errors.unreadableOutput, action: 'retry' };
      case 'dji.unavailable':
        return { text: copy.errors.unavailable, action: 'later' };
      case 'dji.unsupported_version':
        return { text: copy.errors.unsupportedVersion, action: 'byHand' };
      default:
        // What the API said travels already worded, in this person's language
        // (`refusal()`), so it is printed as it arrives — and with NO action,
        // because a retry button over «el registro tiene demasiadas muestras»
        // invites somebody to press it for ever.
        return { text: message || copy.errors.generic, action: null };
    }
  }

  /**
   * Paint the proposal on its row, and remember WHICH job it came out of.
   *
   * The job travels as an argument rather than being read back out of state, and
   * that is a bug this screen already had: a DJI read that failed left its
   * `job_id` behind, and the next file —a Litchi CSV, which has no job at all—
   * was confirmed against it. `null` here is «this one has no job», which is
   * exactly what a CSV is, and it is what decides where the save goes.
   */
  function ready(key: string, proposal: DjiFlightImport, job: string | null) {
    // The aircraft comes out of the record's SERIAL when the API matched one.
    // Otherwise the selector opens on the first drone, exactly as the logbook
    // form does — a record does not say which airframe of the inventory flew.
    const matched = Boolean(
      proposal.equipment_id && drones.some((d) => d.id === proposal.equipment_id),
    );
    patch(key, {
      stage: 'ready',
      jobId: job,
      proposal,
      matchedBySerial: matched,
      errorCode: null,
      errorText: null,
      action: null,
      slow: false,
      // The date, the two clock times and the place come out of the record too
      // (wave 60, #254). They used to be blank for a DJI read and the reason was
      // a seam rather than an oversight — the worker's proposal carries
      // `started_at`/`ended_at` and the screen was reading `flown_on`. The API
      // composes both now (`build_prefill`) and `draftFromProposal` keeps the
      // fallback, because a job read before this change still has only the
      // stamps and an empty date is a gap the record does not have.
      draft: draftFromProposal(proposal, {
        equipmentId: matched ? (proposal.equipment_id as string) : (drones[0]?.id ?? ''),
        pilot: defaultPilot,
        // The duration IS prefilled, unlike the logbook's: what the record
        // counted is the airborne time, and it is a better number than the
        // clock's.
        duration: formatNumber(proposal.duration_min ?? null, locale),
      }),
      // One record opens itself, twelve do not: a dozen expanded forms is a
      // screen nobody can read. The list is the summary; a row is the detail.
      open: itemsRef.current.length === 1,
    });
  }

  /** A job answered. One place, so the upload and the poll cannot disagree. */
  function absorb(key: string, job: FlightImportJob) {
    /**
     * The moment a record STOPS being read, said out loud once (issue #257).
     *
     * Once, and that is the whole subtlety: a `done` job stays `done`, so a poll
     * that asked twice would announce twice. It is read off the row's stage
     * BEFORE this call changes it — a row still `queued`, `reading` or
     * `uploading` is one nobody has been told about yet — rather than off the
     * job, which cannot tell a first answer from a repeated one.
     */
    const settling = itemsRef.current.find((i) => i.key === key);
    const wasInFlight =
      settling?.stage === 'queued' ||
      settling?.stage === 'reading' ||
      settling?.stage === 'uploading';
    if (
      wasInFlight &&
      (job.status === 'done' || job.status === 'failed' || job.status === 'duplicate')
    ) {
      announce(IMPORT_FINISHED, { jobId: job.job_id ?? null, status: job.status });
    }
    if (job.status === 'duplicate') {
      return patch(key, {
        stage: 'duplicate',
        jobId: job.job_id ?? null,
        duplicateFlightId: duplicateFlightOf(job),
        errorCode: job.error_code ?? null,
        errorText: null,
        action: null,
        slow: false,
      });
    }
    if (job.status === 'done' && job.proposal) return ready(key, job.proposal, job.job_id);
    // A job that is already `confirmed` produced a flight before this screen
    // asked: two tabs, or a reload mid-save. It is NOT queued and must not sit
    // there saying «en cola» for five minutes — which is what mapping it onto the
    // catch-all below would have done.
    if (job.status === 'confirmed') {
      return patch(key, { stage: 'saved', jobId: job.job_id, open: false });
    }
    if (job.status === 'failed') {
      const failure = failureOf(job.error_code, job.error_message);
      // A revoked or unreachable DJI is not a one-off: the screen keeps saying
      // it, and keeps taking the two CSVs that depend on nobody.
      if (job.error_code === 'dji.unavailable') setDjiOff(true);
      return patch(key, {
        stage: 'failed',
        jobId: null,
        errorCode: job.error_code ?? null,
        errorText: failure.text,
        action: failure.action,
        slow: false,
      });
    }
    patch(key, {
      stage: job.status === 'running' ? 'reading' : 'queued',
      jobId: job.job_id,
    });
  }

  /**
   * Send these records — all of them, in ONE request — and put each verdict on
   * its own row.
   *
   * The API answers a list in the ORDER of the request
   * (`logbook.py::FlightImportBatchOut`), so the rows are matched by POSITION and
   * never by the filename it echoes back. Two files can legitimately be called
   * `DJIFlightRecord.txt` — dropping two cards in is exactly when that happens —
   * and matching by name would paint one record's verdict onto the other's row.
   *
   * A verdict that does not line up at all is treated as a failure of THAT row
   * rather than being silently skipped: a row left saying «en cola» for ever is
   * the quiet failure this list exists to make impossible.
   */
  async function upload(batch: Item[]) {
    if (batch.length === 0) return;
    uploads.current += 1;
    const started = Date.now();
    for (const item of batch) {
      patch(item.key, {
        stage: 'uploading',
        errorCode: null,
        errorText: null,
        action: null,
        jobId: null,
        proposal: null,
        draft: null,
        duplicateFlightId: null,
        readingSince: started,
        slow: false,
        polls: 0,
      });
    }
    const body = new FormData();
    for (const item of batch) body.append('files', item.file);
    try {
      const res = await fetch('/studio/vuelos/importar/subir', { method: 'POST', body });
      const payload = await res.json();
      if (!res.ok) throw new Error(payload?.detail ?? '');
      if (abandoned.current) return;
      const results = (payload?.results ?? []) as {
        filename?: string | null;
        kind?: string;
        job?: FlightImportJob | null;
        proposal?: DjiFlightImport | null;
        error_code?: string | null;
        error_message?: string | null;
      }[];
      batch.forEach((item, i) => {
        const verdict = results[i];
        if (!verdict) {
          const lost = failureOf(null, null);
          patch(item.key, { stage: 'failed', errorText: lost.text, action: 'retry' });
        } else if (verdict.kind === 'proposal' && verdict.proposal) {
          ready(item.key, verdict.proposal, null);
        } else if (verdict.kind === 'queued' && verdict.job) {
          absorb(item.key, verdict.job);
        } else {
          // `refused`: this ONE file, with its key and its sentence already
          // worded by the API in this person's language. The others are parked.
          const failure = failureOf(verdict.error_code, verdict.error_message);
          if (verdict.error_code === 'dji.unavailable') setDjiOff(true);
          patch(item.key, {
            stage: 'failed',
            errorCode: verdict.error_code ?? null,
            errorText: failure.text,
            action: failure.action,
          });
        }
      });
    } catch (e) {
      if (abandoned.current) return;
      // The request itself did not land — or the API refused the whole batch,
      // which is what `flight_log.too_many_files` is. Its sentence carries the
      // number, so it is printed on every row of the batch that never left.
      const failure = failureOf(null, e instanceof Error ? e.message : null);
      for (const item of batch) {
        patch(item.key, {
          stage: 'failed',
          errorText: failure.text,
          // Nothing was read, so trying again is always worth it: what failed is
          // the trip, not the file.
          action: 'retry',
        });
      }
    } finally {
      uploads.current -= 1;
    }
  }

  /**
   * Send THIRTY-FIVE records: in groups, with a bounded number of groups in
   * flight (issue #248).
   *
   * ## What this replaces, and it was not «slow»
   *
   * One request with every chosen file in it. The API takes at most twenty per
   * request (`flight_log.too_many_files`, and the cap is its number — it arrives
   * inside the refusal), so the owner's card of thirty-five came back refused
   * WHOLE: thirty-five red rows, nothing uploaded, nothing said about why beyond
   * a sentence repeated on every row. A card that a person can drop in is the
   * thing this screen is for, so the shape had to be groups.
   *
   * ## Groups of six, three at a time, and both numbers are argued in `importQueue`
   *
   * Six keeps every request comfortably under whatever the API's cap is and keeps
   * the bytes in flight small enough to finish on a hotel connection; three lanes
   * is what stops thirty-five files being six strictly sequential waits while
   * still leaving the browser connections the poll needs.
   *
   * **A group that fails does not stop the others** (`withLanes` swallows the
   * rejection and `upload` has already painted that group's rows), which is the
   * same property the batch route has one floor down: nine records that went up
   * must not be re-uploaded because the tenth request never landed.
   */
  async function uploadInGroups(rows: Item[]) {
    const groups = chunk(rows, UPLOAD_CHUNK);
    await withLanes(
      groups.map((group) => () => upload(group)),
      UPLOAD_LANES,
    );
  }

  /**
   * Poll every row that is still being read, once a second, until none is.
   *
   * One loop and not one per row: thirty-five timers is thirty-five chances to
   * leak one, and the answers are wanted at the same time anyway.
   *
   * ## ONE request a tick, for every row (issue #248)
   *
   * It used to be one request per reading row: thirty-five records was
   * thirty-five GETs a second, every one of them opening a session, setting the
   * RLS context and reading a single row — for the whole of a read that can take
   * a minute. That is two thousand requests to learn what sixty would have said.
   *
   * `GET …/estado?jobs=a,b,c` answers all of them at once, and the verdicts are
   * matched by `job_id` and never by position: the route answers what it FOUND,
   * so a job that names nothing — a stale id out of an address bar — is simply
   * absent, and its row waits for the next tick exactly as it would after a lost
   * request. The chunking is `POLL_CHUNK`'s and exists because the API bounds one
   * question; somebody who drops two hundred files gets several requests a tick
   * rather than every tick refused.
   */
  async function poll() {
    if (polling.current) return;
    polling.current = true;
    try {
      for (;;) {
        await sleep(POLL_MS);
        if (abandoned.current) return;
        const waiting = itemsRef.current.filter(
          (i) => (i.stage === 'queued' || i.stage === 'reading') && i.jobId,
        );
        // Nothing to ask about AND nothing on its way to being asked about. The
        // second half is what keeps the loop alive across the upload that has not
        // answered yet; see `uploads`.
        if (waiting.length === 0 && uploads.current === 0) return;

        const asking: Item[] = [];
        for (const item of waiting) {
          // The wait stops promising it is nearly there. It is per ROW because
          // one slow record among thirty-five is not a slow screen.
          if (!item.slow && Date.now() - item.readingSince > SLOW_AFTER_MS) {
            patch(item.key, { slow: true });
          }
          if (item.polls + 1 > POLL_MAX) {
            patch(item.key, {
              stage: 'failed',
              errorText: copy.reading.tooLong,
              action: 'retry',
            });
            continue;
          }
          patch(item.key, { polls: item.polls + 1 });
          asking.push(item);
        }
        if (asking.length === 0) continue;

        await Promise.all(
          chunk(asking, POLL_CHUNK).map(async (group) => {
            const ids = group.map((item) => item.jobId as string);
            try {
              const res = await fetch(
                `/studio/vuelos/importar/estado?jobs=${ids.map(encodeURIComponent).join(',')}`,
              );
              const payload = await res.json();
              if (!res.ok) throw new Error(payload?.detail ?? '');
              if (abandoned.current) return;
              const answered = (payload?.jobs ?? []) as FlightImportJob[];
              // By `job_id`, never by position: the answer carries what it FOUND.
              const rows = new Map(answered.map((job) => [String(job.job_id), job]));
              for (const item of group) {
                const job = rows.get(String(item.jobId));
                // No answer for this one is treated exactly like a lost tick,
                // below: the job is on the server and the next tick asks again.
                if (job) absorb(item.key, job);
              }
            } catch {
              // A failed poll is NOT a failed read, and that is a decision: the
              // job is on the server, the record is parked, and the next tick
              // asks again. A lost tick turning a row red would make a
              // reconnecting laptop look like a broken import. What gives up is
              // the window running out, above, and it says so with a way back.
            }
          }),
        );
      }
    } finally {
      polling.current = false;
    }
  }

  /** Read everything that has not been sent yet. */
  async function readAll(event: FormEvent) {
    event.preventDefault();
    // The digest pass first, ALWAYS. Somebody who drops a card and presses this
    // in the same second must not upload thirty-five files the API is about to
    // say it already has — and the rows this marks are rows that never leave
    // `unsent`, so the filter below is what actually skips them.
    if (recognising.current) await recognising.current;
    const pending = itemsRef.current.filter((i) => i.stage === 'unsent');
    if (pending.length === 0) return setError(copy.pickAFile);
    setError(null);
    // The poll starts WITH the upload and not after it: the first record can be
    // read while the request is still being answered for the last, and the poll
    // loop simply finds nothing to ask about until the job ids land.
    await Promise.all([poll(), uploadInGroups(pending)]);
  }

  /** One record again. A batch of one, so it goes through the same door. */
  async function retry(item: Item) {
    // A resumed row carries no bytes (see `resumeJobIds`): nothing to send.
    if (item.file.size === 0) return;
    await Promise.all([poll(), upload([item])]);
  }

  // ── Saving ────────────────────────────────────────────────────────────────

  /** Confirm ONE row. Returns whether the flight exists now. */
  async function save(item: Item): Promise<boolean> {
    if (!item.proposal || !item.draft) return false;
    const draft = item.draft;
    let minutes: number | null;
    try {
      minutes = readNumber(draft.duration, {
        label: copy.form.duration,
        integer: true,
        min: 0,
        locale,
      });
    } catch (e) {
      // The sentence `@numbers` composes says which field and what it read, in
      // this person's language. Printed as it comes, and ON THE ROW: with twelve
      // of them, a message at the top of the screen names no file.
      patch(item.key, {
        errorText: e instanceof UnreadableNumber ? e.message : copy.errors.generic,
        action: null,
        open: true,
      });
      return false;
    }
    patch(item.key, { stage: 'saving', errorText: null, action: null });
    const body = {
      equipment_id: draft.equipmentId,
      flown_on: draft.flownOn,
      shoot_id: draft.shootId || null,
      place: draft.place || null,
      start_time: draft.startTime || null,
      end_time: draft.endTime || null,
      duration_min: minutes,
      activity: draft.activity || null,
      pilot_name: draft.pilot || null,
      notes: draft.notes || null,
      /**
       * The `log` block travels ONLY for a CSV, and the asymmetry is the
       * contract rather than an oversight: a job confirm creates the flight from
       * what the API already parked with the job —track, telemetry and events
       * included— so re-sending a summary here would be this screen asserting
       * numbers the server measured itself.
       */
      log: item.jobId
        ? null
        : {
            source: item.proposal.source,
            filename: item.proposal.filename,
            polyline: item.proposal.polyline,
            points: item.proposal.track_points,
            max_altitude_m: item.proposal.max_altitude_m,
            max_distance_m: item.proposal.max_distance_m,
          },
    };
    try {
      const url = item.jobId
        ? `/studio/vuelos/importar/confirmar?job=${encodeURIComponent(item.jobId)}`
        : '/studio/vuelos/importar/confirmar';
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const saved = await res.json();
      if (!res.ok) throw new Error(saved?.detail ?? '');
      patch(item.key, { stage: 'saved', flightId: saved.id ?? null, open: false });
      // The flight EXISTS now. Said before the caller re-reads anything, so a
      // screen that paints the book itself (`showList={false}`) hears about it
      // whether or not this component keeps a list of its own.
      announce(FLIGHT_CREATED, { flightId: saved.id ?? null });
      return true;
    } catch (e) {
      patch(item.key, {
        stage: 'ready',
        errorText: e instanceof Error && e.message ? e.message : copy.errors.generic,
        action: null,
        open: true,
      });
      return false;
    }
  }

  async function saveOne(event: FormEvent, item: Item) {
    event.preventDefault();
    if (await save(item)) await refreshList();
  }

  /**
   * Confirm every row that is ready.
   *
   * Sequentially, and that is deliberate: each save creates a flight, so twelve
   * at once is twelve writes racing for the same aircraft's accumulated hours —
   * and if one fails, a person needs to be able to see WHICH. The list is
   * re-read once at the end instead of after each save.
   */
  async function saveAll() {
    const queue = itemsRef.current.filter((i) => i.stage === 'ready');
    setSavingAll(true);
    // «Guardando 3 de 12», and it is not decoration: confirming thirty-five
    // proposals one after another is half a minute in which the only thing on
    // screen was a disabled button. A count says both what is happening and that
    // it is moving.
    setSavedSoFar({ done: 0, total: queue.length });
    try {
      for (const item of queue) {
        if (abandoned.current) return;
        await save(item);
        setSavedSoFar((was) => ({ done: was.done + 1, total: was.total }));
      }
      await refreshList();
    } finally {
      setSavingAll(false);
    }
  }

  /** The logbook, read again. NOT a reload: the page keeps its scroll, its
   *  proposals and the files somebody just uploaded. */
  async function refreshList() {
    // Nothing paints it here, so there is nothing to re-read: on
    // `/studio/vuelos` the book is the server's table and what tells it is
    // `FLIGHT_CREATED`, announced by `save()`. Before issue #257 this fetched
    // the whole logbook on every confirmation to fill a list the screen was not
    // showing — a request whose answer went into a `useState` nobody rendered.
    if (!showList) return;
    try {
      const res = await fetch('/studio/vuelos/importar/vuelos');
      if (!res.ok) throw new Error();
      setRows((await res.json()) as FlightRow[]);
      setListWarning(null);
    } catch {
      // The flights EXIST: they were created before this call. Saying so beats
      // implying the save failed, which is what a bare error here would do.
      setListWarning(copy.list.refreshFailed);
    }
  }

  // ── What the tally says ───────────────────────────────────────────────────

  const sendable = items.filter((i) => i.stage === 'unsent');
  const readable = items.filter((i) => i.stage !== 'unsupported');
  const reading = items.filter(
    (i) => i.stage === 'uploading' || i.stage === 'queued' || i.stage === 'reading',
  );
  const readyRows = items.filter((i) => i.stage === 'ready');
  const savedRows = items.filter((i) => i.stage === 'saved');
  const failedRows = items.filter((i) => i.stage === 'failed');
  const done = items.filter(
    (i) =>
      i.stage === 'ready' || i.stage === 'saved' || i.stage === 'saving' || i.stage === 'duplicate',
  );
  const anySlow = reading.some((i) => i.slow);
  const busy = reading.length > 0;
  /** The tally the bar is drawn from. One function over the stages, so the bar
   *  and the counts under it cannot be measured against two denominators
   *  (`importQueue.ts`, and `importQueue.test.ts` is where it is asserted). */
  const progress: Progress = progressOf(items.map((i) => i.stage));
  /** Chosen, and not yet asked about by digest. */
  const checking = items.filter((i) => !i.checked).length;
  /** Past this many rows, the finished ones fold away. See `showSettled`. */
  const settledRows = items.filter((i) => isSettled(i.stage) && i.stage !== 'failed');
  const folding = items.length > COLLAPSE_AFTER && settledRows.length > 0 && !showSettled;
  const shown = folding
    ? items.filter((i) => !(isSettled(i.stage) && i.stage !== 'failed'))
    : items;
  /** Nothing is in flight and nothing is waiting for a person: every row is a
   *  flight, a duplicate, a failure or a file we cannot read. */
  const settled =
    items.length > 0 &&
    !busy &&
    !savingAll &&
    sendable.length === 0 &&
    readyRows.length === 0 &&
    !items.some((i) => i.stage === 'saving');

  const statusLabel = (item: Item): string => {
    switch (item.stage) {
      case 'unsent':
      case 'uploading':
      case 'queued':
        return copy.batch.statuses.queued;
      case 'reading':
        return copy.batch.statuses.reading;
      case 'ready':
        return copy.batch.statuses.ready;
      case 'saving':
        return copy.batch.statuses.saving;
      case 'saved':
        return copy.batch.statuses.saved;
      case 'duplicate':
        return copy.batch.statuses.duplicate;
      default:
        return copy.batch.statuses.failed;
    }
  };

  return (
    <div className="space-y-6">
      {djiOff && (
        <div className="border border-border border-l-2 border-l-destructive bg-card p-5">
          <p className="text-meta text-destructive">{copy.djiOff.kicker}</p>
          <p className="mt-1 text-base">{copy.djiOff.title}</p>
          <p className="mt-1 text-sm text-muted-foreground">{copy.djiOff.body}</p>
        </div>
      )}

      {error && (
        <p className="border border-destructive p-3 font-mono text-sm text-destructive">{error}</p>
      )}

      {/* The picker is its own form and the list is its SIBLING, never a child:
          each ready row carries a `<form>` of its own, and a form inside a form
          is markup a browser silently reshapes (issue #211). */}
      <form onSubmit={readAll} className="border border-border bg-card p-6">
        {/* THE ENTRANCE (wave 60, #254). The owner met this on stg and could not
            see it: the browser's own «Choose file» in muted grey beside a drop
            hint in the same grey. What a picker owes is a heading, the formats it
            takes and a control that LOOKS like a control.

            The visible control is the `<label>` and the input is `sr-only`, which
            is the accessible shape and not a trick: `sr-only` keeps the input
            focusable and in the tab order —`display:none` would not— so a
            keyboard reaches the real file picker and a screen reader announces a
            real file input. `focus-within` moves the ring onto the button so that
            focus is visible while the input itself is off screen.

            **No `accept`, and that is the fix and not an omission.** The old one
            greyed the owner's `.txt` records OUT of the macOS dialog, and it was
            never evidence anyway: what a file IS gets decided on its first twelve
            bytes (`prefill.ts`), so a record renamed `.log` reaches the DJI flow
            and a CSV renamed `.txt` reaches the CSV one. */}
        {/* biome-ignore lint/a11y/noStaticElementInteractions: a drop zone has no
            ARIA role — inventing one would announce something that is not true —
            and every gesture it offers is also on the file input it contains. */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDropping(true);
          }}
          onDragLeave={() => setDropping(false)}
          onDrop={drop}
          className={`border border-dashed p-8 text-center transition-colors focus-within:border-foreground ${
            dropping ? 'border-foreground bg-accent' : 'border-border'
          }`}
        >
          <p className="text-meta text-muted-foreground">{copy.kicker}</p>
          <p className="mt-3 text-lg">{dropping ? copy.batch.dropActive : copy.picker.title}</p>
          <p className="mt-2 text-sm text-muted-foreground">{copy.accepts}</p>
          <div className="mt-6 flex flex-col items-center gap-2">
            <label htmlFor={fileFieldId} className="btn-line cursor-pointer whitespace-nowrap">
              {copy.batch.chooseLabel}
            </label>
            <span className="font-mono text-xs uppercase text-muted-foreground">
              {copy.picker.or} {copy.batch.dropHint}
            </span>
          </div>
          <input
            id={fileFieldId}
            type="file"
            multiple
            className="sr-only"
            onChange={(e) => {
              void add(e.currentTarget.files);
              // The same twelve files chosen twice in a row must add twelve
              // rows the second time too, and an unchanged `value` fires no
              // `change`.
              e.currentTarget.value = '';
            }}
          />
        </div>

        {items.length > 0 && (
          <p className="mt-4 font-mono text-sm text-muted-foreground">
            {copy.batch.chosenBefore}
            {items.length}
            {copy.batch.chosenAfter}
          </p>
        )}

        {/* The design system has no disabled state for `.btn-primary`, and a
            black button that looks live while doing nothing is the worst of
            the two lies. Until the kit grows one, it is said here. */}
        <button
          type="submit"
          className="btn-primary mt-6 w-full disabled:cursor-not-allowed disabled:opacity-40"
          disabled={sendable.length === 0}
        >
          {sendable.length > 1 ? copy.batch.readAll : copy.readFile}
        </button>
        {items.length > 0 && (
          <button
            type="button"
            onClick={clearAll}
            className={cn('mt-3 w-full', studioButtonVariants({ variant: 'quiet' }))}
          >
            {/* With one record it is the sentence wave 55 shipped, word for
                word — «descartar y subir otro» is what emptying a list of one
                means, and rewording it inside a mass-import change would be a
                copy change nobody reviewed. */}
            {items.length > 1 ? copy.batch.clearLabel : copy.proposal.discard}
          </button>
        )}
      </form>

      {items.length > 0 && (
        <section className="border border-border bg-card p-6">
          {/* The tally, and since wave 64 a BAR over it (#248).

              A tally alone answers «how many of mine are through»; with
              thirty-five rows the question that comes first is «is this moving at
              all», and that is a shape rather than a number. The bar is one
              `div` inside another with a percentage width — no library, no
              animation library, nothing to load — and it is `role="progressbar"`
              with its three values so a screen reader gets the same answer the
              eye does.

              The percentage measures rows that are NO LONGER MOVING against every
              row, which is the only denominator the counts under it agree with:
              a flight, a proposal, a duplicate and a refusal are all finished.

              `aria-live` on the text and NOT on the bar: the bar already
              announces itself through its `aria-valuenow`, and two live regions
              saying the same thing is a screen reader reading it twice. */}
          <div>
            <div
              role="progressbar"
              aria-label={copy.batch.progress.label}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={progress.percent}
              className="h-1 w-full bg-border"
            >
              <div
                className="h-1 bg-foreground transition-[width] duration-300"
                style={{ width: `${progress.percent}%` }}
              />
            </div>
            <p className="mt-2 text-meta text-muted-foreground" aria-live="polite">
              {copy.batch.progressReadBefore}
              {done.length}
              {copy.batch.progressReadMiddle}
              {readable.length}
              {progress.moving > 0 && ` · ${copy.batch.progress.moving}${progress.moving}`}
              {progress.ready > 0 && ` · ${copy.batch.progress.ready}${progress.ready}`}
              {savedRows.length > 0 && ` · ${copy.batch.progressSavedBefore}${savedRows.length}`}
              {progress.duplicate > 0 && ` · ${copy.batch.progress.duplicate}${progress.duplicate}`}
              {failedRows.length > 0 && ` · ${copy.batch.progressFailedBefore}${failedRows.length}`}
            </p>
            {checking > 0 && (
              <p className="mt-1 text-sm text-muted-foreground" aria-live="polite">
                {copy.batch.progress.checkingBefore}
                {checking}
                {copy.batch.progress.checkingAfter}
              </p>
            )}
            {busy && (
              <p className="mt-2 text-sm text-muted-foreground">
                {anySlow ? copy.reading.slow : copy.reading.body}
              </p>
            )}
            {anySlow && (
              <p className="mt-1 text-sm text-muted-foreground">{copy.batch.leaveHint}</p>
            )}
          </div>

          {/* The finished rows fold away past `COLLAPSE_AFTER` — a phone
              decision, argued at that constant. The toggle carries the COUNT, so
              it is never «show more» over an unknown number, and the rows are
              gone from the DOM rather than hidden: thirty-five rows of markup a
              screen reader still walks is the same page, read out loud. */}
          {(folding || (showSettled && settledRows.length > 0)) && (
            <p className="mt-4">
              <button
                type="button"
                onClick={() => setShowSettled(!showSettled)}
                aria-expanded={showSettled}
                className={studioButtonVariants({ variant: 'row' })}
              >
                {showSettled
                  ? copy.batch.foldedHide
                  : `${copy.batch.foldedShowBefore}${settledRows.length}${copy.batch.foldedShowAfter}`}
              </button>
            </p>
          )}

          <ul className="mt-5 space-y-3">
            {shown.map((item) => (
              <li
                key={item.key}
                className={`border-l-2 pl-4 ${
                  item.stage === 'failed'
                    ? 'border-l-destructive'
                    : item.stage === 'saved'
                      ? 'border-l-foreground'
                      : 'border-l-border'
                }`}
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-mono text-sm">{item.name}</span>
                  <span className="text-meta text-muted-foreground">{statusLabel(item)}</span>
                </div>

                {item.stage === 'unsupported' && (
                  <p className="mt-1 text-sm text-muted-foreground">{copy.batch.unsupportedRow}</p>
                )}

                {item.stage === 'failed' && item.errorText && (
                  <p className="mt-1 text-sm text-destructive">{item.errorText}</p>
                )}
                {item.stage === 'failed' && item.action === 'later' && (
                  <p className="mt-1 text-sm text-muted-foreground">{copy.errors.laterHint}</p>
                )}

                {/* THE ROW THAT NEVER LEFT THE MACHINE (#248). Its verdict came
                    out of the digest, so it cost no upload, no wait and no
                    keychain request to DJI — and saying so is what makes the
                    button under it make sense: nothing was tried, so «reintentar»
                    would be the wrong word for it. */}
                {item.known && item.stage === 'failed' && (
                  <p className="mt-1 text-sm text-muted-foreground">{copy.batch.knownRejected}</p>
                )}
                {item.known && item.stage === 'reading' && (
                  <p className="mt-1 text-sm text-muted-foreground">{copy.batch.knownReading}</p>
                )}

                {/* The same record twice is not a failure and is not painted
                    like one: the flight is theirs and the way out is a link to
                    it. With no id, it says it anyway and offers no link — which
                    is honest, where calling it a failure would not be. */}
                {item.stage === 'duplicate' && (
                  <div className="mt-1">
                    <p className="text-meta text-muted-foreground">{copy.duplicate.kicker}</p>
                    <p className="mt-1 text-sm text-muted-foreground">
                      {item.duplicateFlightId ? copy.duplicate.body : copy.duplicate.pendingBody}
                    </p>
                    {item.known && (
                      <p className="mt-1 text-sm text-muted-foreground">
                        {copy.batch.knownDuplicate}
                      </p>
                    )}
                    {item.duplicateFlightId && (
                      <a
                        href={`/studio/vuelos/${item.duplicateFlightId}/reproducir`}
                        className="btn-row mt-2"
                      >
                        {copy.duplicate.linkLabel}
                        <span aria-hidden="true">&rarr;</span>
                      </a>
                    )}
                  </div>
                )}

                {item.stage === 'saved' && item.flightId && (
                  <a href={`/studio/vuelos/${item.flightId}/reproducir`} className="btn-row mt-2">
                    {copy.batch.goToFlight}
                    <span aria-hidden="true">&rarr;</span>
                  </a>
                )}

                {item.stage === 'ready' && item.errorText && (
                  <p className="mt-1 text-sm text-destructive">{item.errorText}</p>
                )}

                <div className="mt-2 flex flex-wrap items-center gap-3">
                  {item.stage === 'ready' && (
                    <button
                      type="button"
                      onClick={() => patch(item.key, { open: !item.open })}
                      className="btn-row"
                    >
                      {item.open ? copy.batch.closeLabel : copy.batch.openLabel}
                    </button>
                  )}
                  {item.stage === 'failed' && item.action === 'retry' && (
                    <button type="button" onClick={() => retry(item)} className="btn-row">
                      {copy.batch.retryLabel}
                    </button>
                  )}
                  {item.stage === 'failed' && item.action === 'byHand' && (
                    <a href="/studio/vuelos?nueva=1#nueva" className="btn-row">
                      {copy.errors.byHandLabel}
                    </a>
                  )}
                  {/* A memory is not a lock. Somebody who knows something we do
                      not — the file was re-exported, DJI reads it now — sends it
                      anyway, and what they are overriding is OUR record of an
                      earlier attempt rather than a rule. */}
                  {item.known && item.stage === 'failed' && item.file.size > 0 && (
                    <button type="button" onClick={() => uploadAnyway(item)} className="btn-row">
                      {copy.batch.uploadAnyway}
                    </button>
                  )}
                  {(item.stage === 'unsent' ||
                    item.stage === 'unsupported' ||
                    item.stage === 'failed' ||
                    item.stage === 'duplicate') && (
                    <button
                      type="button"
                      onClick={() => remove(item.key)}
                      className={studioButtonVariants({ variant: 'quiet' })}
                    >
                      {copy.batch.removeLabel}
                    </button>
                  )}
                </div>

                {item.open && item.proposal && item.draft && (
                  <Proposal
                    copy={copy}
                    drones={drones}
                    shoots={shoots}
                    formIds={`${formIds}-${item.key}`}
                    item={item}
                    onChange={(changes) =>
                      patch(item.key, { draft: { ...(item.draft as Draft), ...changes } })
                    }
                    onSubmit={(event) => saveOne(event, item)}
                  />
                )}
              </li>
            ))}
          </ul>

          {/* Save every proposal that is ready, with the aircraft each record
              matched by serial. It only appears with more than one, because with
              one row it is the same button twice. */}
          {readyRows.length > 1 && (
            <button
              type="button"
              onClick={saveAll}
              disabled={savingAll}
              className="btn-primary mt-5 w-full disabled:cursor-not-allowed disabled:opacity-40"
            >
              {savingAll
                ? `${copy.batch.savingAll}${
                    savedSoFar.total > 1 ? ` ${savedSoFar.done}/${savedSoFar.total}` : ''
                  }`
                : copy.batch.saveAllReady}
            </button>
          )}
          {listWarning && <p className="mt-3 text-sm text-destructive">{listWarning}</p>}
        </section>
      )}

      {/* The end of the batch, and it only appears when there is nothing left
          waiting: with a row still being read this would be telling somebody
          they are finished while their card is half in. */}
      {settled && savedRows.length > 0 && (
        <div className="border border-border bg-card p-6">
          <p className="text-meta text-muted-foreground">{copy.saved.kicker}</p>
          <h2 className="mt-2 text-lg">{copy.saved.title}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{copy.saved.body}</p>
          <div className="mt-5 flex flex-wrap gap-2">
            <button type="button" onClick={clearAll} className="btn-line">
              {copy.saved.importAnother}
            </button>
            <a href="/studio/vuelos" className="btn-row">
              {copy.saved.goToLogbook}
            </a>
          </div>
        </div>
      )}

      {/* The logbook as it stands NOW. After a save it is read again —not
          reloaded— so the flights that have just been created appear here at the
          top, with their name, their telemetry tag and their way into the replay.

          Not painted on `/studio/vuelos` (wave 60): the whole logbook is already
          on that page, with its filters and its order, and a second shorter list
          of the same rows two panels away is a screen answering the same
          question twice. */}
      {showList && (
        <section className="border border-border p-6">
          <p className="text-meta text-muted-foreground">{copy.list.title}</p>
          {rows.length === 0 ? (
            <p className="mt-3 text-sm text-muted-foreground">{copy.list.empty}</p>
          ) : (
            <ul className="mt-3 space-y-3">
              {rows.slice(0, 6).map((row) => (
                <li
                  key={row.id}
                  className={`flex flex-wrap items-baseline justify-between gap-2 border-l-2 pl-3 ${
                    savedRows.some((i) => i.flightId === row.id)
                      ? 'border-l-foreground'
                      : 'border-l-border'
                  }`}
                >
                  <span className="font-mono text-sm">
                    {/* The name the black box gave the flight (`display_name`,
                      wave 56) and its colour as a discreet mark. Both absent is
                      the normal state — for a hand-typed row it always will be —
                      and then the date is the name, exactly as before. */}
                    {row.color && (
                      <span
                        aria-hidden="true"
                        className="mr-2 inline-block h-2 w-2 align-middle"
                        style={{ backgroundColor: row.color }}
                      />
                    )}
                    {row.displayName ?? row.flown_on}
                    {row.displayName && (
                      <span className="text-muted-foreground"> · {row.flown_on}</span>
                    )}
                    <span className="text-muted-foreground"> · {row.duration_min} min</span>
                    {row.place && <span className="text-muted-foreground"> · {row.place}</span>}
                  </span>
                  {row.hasTelemetry && (
                    <span className="flex items-baseline gap-3">
                      <span className="text-meta text-muted-foreground">
                        {copy.list.telemetryTag}
                      </span>
                      <a href={`/studio/vuelos/${row.id}/reproducir`} className="btn-row">
                        {copy.list.replayLink}
                      </a>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

/**
 * One record's proposal and the form that confirms it.
 *
 * Extracted so a row is a row: the list can hold twelve of these and only the
 * open one renders its form. It owns no state — the draft lives on the item, so
 * «guardar todos» saves exactly the values a person can see, and not a second
 * copy this component happened to hold.
 */
function Proposal({
  copy,
  drones,
  shoots,
  formIds,
  item,
  onChange,
  onSubmit,
}: {
  copy: FlightImportMessages;
  drones: DroneOption[];
  shoots: ShootOption[];
  formIds: string;
  item: Item;
  onChange: (changes: Partial<Draft>) => void;
  onSubmit: (event: FormEvent) => void;
}) {
  const proposal = item.proposal as DjiFlightImport;
  const draft = item.draft as Draft;
  const unknownSerial = proposal.aircraft_sn && !item.matchedBySerial;
  /**
   * The BATTERY of the record, shown the way the aircraft is (issue #245).
   *
   * Shown and never CHOSEN, which is the one way it differs from the aircraft
   * above: a record does not say which of two identical airframes flew, so that
   * one is a `<select>`; a battery serial either is a unit in Equipo or it is not,
   * and a dropdown would invite somebody to hang a flight's cycle on the wrong
   * cell pack — the number a battery's health is read off.
   *
   * The match is the API's (`battery_id`), like the aircraft's: the inventory is
   * what it can read. No name is printed for the matched one, exactly as none is
   * printed for the matched aircraft — the serial is what the record measured and
   * it is what makes the match checkable.
   */
  const batteryMatched = Boolean(proposal.battery_id);
  const unknownBattery = proposal.battery_sn && !batteryMatched;
  /**
   * Which fields this record actually filled in, so each one can say so.
   *
   * Derived from the draft that is about to be painted and never declared
   * beside it: a second list is a list that ends up claiming «leído del
   * registro» over an empty box. See `prefill.readFromTheRecord`.
   */
  const read = readFromTheRecord(draft, item.matchedBySerial);
  /** «leído del registro», under a field. One shape so the six that can carry it
   *  are marked identically — a mark that varies reads as a different claim. */
  const mark = (field: ReadableField) =>
    read.has(field) ? (
      <p className="mt-1 font-mono text-xs uppercase text-muted-foreground">
        {copy.prefill.fromRecord}
      </p>
    ) : null;

  return (
    <div className="mt-4 border border-border p-5">
      <p className="text-meta text-muted-foreground">
        {copy.proposal.readFromPrefix}
        {proposal.source_name}
      </p>
      <h3 className="mt-2 text-base">{copy.proposal.kicker}</h3>

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 font-mono text-sm">
        <dt className="text-muted-foreground">{copy.proposal.fields.duration}</dt>
        <dd>{proposal.duration_min == null ? '—' : `${proposal.duration_min} min`}</dd>
        <dt className="text-muted-foreground">{copy.proposal.fields.maxAltitude}</dt>
        <dd>{proposal.max_altitude_m == null ? '—' : metres(proposal.max_altitude_m)}</dd>
        <dt className="text-muted-foreground">{copy.proposal.fields.maxDistance}</dt>
        <dd>{proposal.max_distance_m == null ? '—' : metres(proposal.max_distance_m)}</dd>
        <dt className="text-muted-foreground">{copy.proposal.fields.travelled}</dt>
        <dd>{proposal.travelled_m == null ? '—' : metres(proposal.travelled_m)}</dd>
        <dt className="text-muted-foreground">{copy.proposal.fields.maxSpeed}</dt>
        <dd>{proposal.max_speed_kmh == null ? '—' : `${proposal.max_speed_kmh} km/h`}</dd>
        <dt className="text-muted-foreground">{copy.proposal.fields.samples}</dt>
        <dd>{proposal.sample_count}</dd>
        {/* What only a black box knows. Painted when it arrives and absent
            without a hole when it does not: a CSV has none of this. */}
        {proposal.battery_used_pct != null && (
          <>
            <dt className="text-muted-foreground">{copy.proposal.fields.battery}</dt>
            <dd>{`${proposal.battery_used_pct} %`}</dd>
          </>
        )}
        {proposal.photo_count != null && (
          <>
            <dt className="text-muted-foreground">{copy.proposal.fields.photos}</dt>
            <dd>{proposal.photo_count}</dd>
          </>
        )}
        {proposal.video_seconds != null && (
          <>
            <dt className="text-muted-foreground">{copy.proposal.fields.videos}</dt>
            <dd>{asClock(proposal.video_seconds)}</dd>
          </>
        )}
      </dl>

      <p className="mt-3 text-xs text-muted-foreground">{copy.proposal.heightNote}</p>

      {/* The record stamps UTC. Since wave 60 the API moves the two clock times
          to the zone of the TAKE-OFF POINT when there is one it can defend, so
          the warning is replaced by what actually happened — a warning about
          arithmetic nobody has to do now reads as a screen that does not know
          what it did. Without a zone the old warning stands, word for word. */}
      {proposal.times_zone ? (
        <p className="mt-3 border-l-2 border-border pl-3 text-sm text-muted-foreground">
          {copy.prefill.timesConvertedBefore}
          <strong className="text-foreground">{proposal.times_zone}</strong>
          {copy.prefill.timesConvertedAfter}
        </p>
      ) : (
        proposal.times_are_utc && (
          <p className="mt-3 border-l-2 border-destructive pl-3 text-sm text-muted-foreground">
            <span className="text-meta text-destructive">{copy.proposal.utcKicker}</span>
            <span className="mt-1 block">
              {copy.proposal.utcBefore}
              <strong className="text-foreground">{copy.proposal.utcStrong}</strong>
              {copy.proposal.utcAfter}
            </span>
          </p>
        )
      )}

      {/* `?? []`, and it is not defensive noise: a job read before wave 60 holds
          the worker's own summary, whose key is `unread`. The API composes
          `no_leido` on the way out now, and this is what keeps a proposal parked
          before that from throwing on a field it never had. */}
      {(proposal.no_leido ?? []).length > 0 && (
        <p className="mt-3 text-sm text-muted-foreground">
          {copy.proposal.notReadBefore}
          {(proposal.no_leido ?? []).join(', ')}
          {copy.proposal.notReadAfter}
        </p>
      )}

      {proposal.photos && proposal.photos.length > 0 && (
        <section className="mt-6">
          <p className="text-meta text-muted-foreground">{copy.proposal.photosTitle}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {proposal.photos.map((photo, i) => (
              <img
                key={photo.id ?? photo.url ?? i}
                src={
                  photo.url ??
                  `/studio/vuelos/importar/foto?job=${encodeURIComponent(item.jobId ?? '')}&id=${encodeURIComponent(photo.id ?? '')}`
                }
                alt=""
                loading="lazy"
                className="h-20 w-20 border border-border object-cover"
              />
            ))}
          </div>
          <p className="mt-2 text-xs text-muted-foreground">{copy.proposal.photosNote}</p>
        </section>
      )}

      <form onSubmit={onSubmit} className="mt-6 space-y-5">
        <div>
          <label htmlFor={`${formIds}-aircraft`}>{copy.form.aircraft}</label>
          <select
            id={`${formIds}-aircraft`}
            value={draft.equipmentId}
            onChange={(e) => onChange({ equipmentId: e.currentTarget.value })}
            required
          >
            {drones.map((d) => (
              <option key={d.id} value={d.id}>
                {d.label}
              </option>
            ))}
          </select>
          {item.matchedBySerial && (
            <p className="mt-1 font-mono text-xs uppercase text-muted-foreground">
              {copy.proposal.aircraftMatched}
              {proposal.aircraft_sn ? ` · ${proposal.aircraft_sn}` : ''}
            </p>
          )}
          {unknownSerial && (
            <p className="mt-1 text-xs text-muted-foreground">
              {copy.proposal.aircraftUnknownBefore}
              <a href="/studio/equipo" className="text-foreground underline">
                {copy.proposal.aircraftUnknownLinkLabel}
              </a>
              {copy.proposal.aircraftUnknownAfter}
              <span className="mt-1 block font-mono">{proposal.aircraft_sn}</span>
            </p>
          )}
          {batteryMatched && (
            <p className="mt-1 font-mono text-xs uppercase text-muted-foreground">
              {copy.proposal.batteryMatched}
              {proposal.battery_sn ? ` · ${proposal.battery_sn}` : ''}
            </p>
          )}
          {unknownBattery && (
            <p className="mt-1 text-xs text-muted-foreground">
              {copy.proposal.batteryUnknownBefore}
              <a href="/studio/equipo" className="text-foreground underline">
                {copy.proposal.batteryUnknownLinkLabel}
              </a>
              {copy.proposal.batteryUnknownAfter}
              <span className="mt-1 block font-mono">{proposal.battery_sn}</span>
            </p>
          )}
        </div>
        <div>
          <label htmlFor={`${formIds}-date`}>{copy.form.date}</label>
          <input
            id={`${formIds}-date`}
            type="date"
            required
            value={draft.flownOn}
            onChange={(e) => onChange({ flownOn: e.currentTarget.value })}
          />
          {mark('date')}
        </div>
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label htmlFor={`${formIds}-start`}>{copy.form.startTime}</label>
            <input
              id={`${formIds}-start`}
              type="time"
              value={draft.startTime}
              onChange={(e) => onChange({ startTime: e.currentTarget.value })}
            />
            {mark('startTime')}
          </div>
          <div>
            <label htmlFor={`${formIds}-end`}>{copy.form.endTime}</label>
            <input
              id={`${formIds}-end`}
              type="time"
              value={draft.endTime}
              onChange={(e) => onChange({ endTime: e.currentTarget.value })}
            />
            {mark('endTime')}
          </div>
        </div>
        <div>
          <label htmlFor={`${formIds}-duration`}>{copy.form.duration}</label>
          {/* `text` + `inputmode`, never `type="number"`: see `packages/numbers`. */}
          <input
            id={`${formIds}-duration`}
            type="text"
            inputMode="numeric"
            value={draft.duration}
            onChange={(e) => onChange({ duration: e.currentTarget.value })}
          />
          <p className="mt-1 font-mono text-xs text-muted-foreground">{copy.form.durationHelp}</p>
        </div>
        <div>
          <label htmlFor={`${formIds}-place`}>{copy.form.place}</label>
          <input
            id={`${formIds}-place`}
            value={draft.place}
            onChange={(e) => onChange({ place: e.currentTarget.value })}
          />
          {/* Where the place came from, because the two are not the same claim:
              a saved Location is a name somebody chose, a municipality is a
              third party's answer — and CartoCiudad's credit is a licence
              condition (CC BY 4.0, `scne.es`), not decoration. */}
          {draft.place === proposal.place && proposal.place_source === 'location' && (
            <p className="mt-1 font-mono text-xs uppercase text-muted-foreground">
              {copy.prefill.fromLocation}
            </p>
          )}
          {draft.place === proposal.place && proposal.place_source === 'cartociudad' && (
            <>
              <p className="mt-1 font-mono text-xs uppercase text-muted-foreground">
                {copy.prefill.fromGeocoder}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">{copy.prefill.credit}</p>
            </>
          )}
        </div>

        {/* What no black box can answer, grouped and named so the eye goes
            straight to it: with the six above prefilled, these four are the only
            ones left to fill in. */}
        <div className="border-t border-border pt-5">
          <p className="text-meta text-muted-foreground">{copy.prefill.byHandTitle}</p>
          <p className="mt-1 text-sm text-muted-foreground">{copy.prefill.byHandBody}</p>
        </div>
        <div>
          <label htmlFor={`${formIds}-shoot`}>{copy.form.shoot}</label>
          <select
            id={`${formIds}-shoot`}
            value={draft.shootId}
            onChange={(e) => onChange({ shootId: e.currentTarget.value })}
          >
            <option value="">{copy.form.shootNone}</option>
            {shoots.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={`${formIds}-activity`}>{copy.form.activity}</label>
          <input
            id={`${formIds}-activity`}
            value={draft.activity}
            onChange={(e) => onChange({ activity: e.currentTarget.value })}
          />
        </div>
        <div>
          <label htmlFor={`${formIds}-pilot`}>{copy.form.pilot}</label>
          <input
            id={`${formIds}-pilot`}
            value={draft.pilot}
            onChange={(e) => onChange({ pilot: e.currentTarget.value })}
          />
        </div>
        <div>
          <label htmlFor={`${formIds}-notes`}>{copy.form.notes}</label>
          <textarea
            id={`${formIds}-notes`}
            rows={2}
            value={draft.notes}
            onChange={(e) => onChange({ notes: e.currentTarget.value })}
          />
        </div>
        <button
          type="submit"
          className="btn-primary w-full disabled:cursor-not-allowed disabled:opacity-40"
          disabled={item.stage === 'saving'}
        >
          {item.stage === 'saving' ? copy.proposal.saving : copy.proposal.save}
        </button>
      </form>
    </div>
  );
}
