// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AersetClient } from '@/api/client';
import { refusalText } from '@/api/client';
import type { components } from '@/api/schema';

/**
 * The three calls an import makes, and the one measurement that decided how the
 * first one is written.
 *
 * ## MULTIPART: the typed client YES, its `fetch` NO. MEASURED, on 2026-09-10
 *
 * `openapi-fetch` 0.17 itself is fine with a multipart body, and that was read
 * off its source rather than assumed: `defaultBodySerializer` opens with
 * `if (body instanceof FormData) return body`, and the `Content-Type` merge is
 * skipped for that body (`serializedBody instanceof FormData ? {} : {…}`), so the
 * transport gets to set `multipart/form-data` **with its own boundary** — which is
 * the half a hand-written `fetch` gets wrong by setting that header itself.
 *
 * **What is NOT fine is the global `fetch` on Expo SDK 57.** Expo installs its own
 * (`expo/src/winter/fetch`), and its `convertFormDataAsync` says so in its own
 * docstring — «`uri` is not supported for React Native's FormData» — then throws
 * `Unsupported FormDataPart implementation` for any part that is not a `Blob`, a
 * `File` or something with `.bytes()`. Measured in the simulator: the upload
 * failed with exactly that sentence, in a rejection, so the screen counted it as
 * «sin conexión» with the API never having been called.
 *
 * A React Native file part IS `{ uri, name, type }` and nothing else
 * (`react-native/Libraries/Network/FormData.js::getParts`, which reads `value.uri`
 * and composes the `content-disposition` filename from `value.name`). The two
 * exits were:
 *
 * - **Read the record into memory** as a `Blob`, which Expo's converter does
 *   accept. Rejected: a batch of twenty records is up to 400 MB of JavaScript heap
 *   on a phone by the API's own cap, and a record measured 2,37 MB on the owner's
 *   own card — for a file the platform can stream without our help.
 * - **Hand `openapi-fetch` a different transport for THIS call**, which is what it
 *   does. `xhrTransport` is React Native's `XMLHttpRequest`, whose native side has
 *   handled `{ uri }` parts since forever, and it is passed per-call so nothing
 *   else in the app changes transport.
 *
 * **The typed client stays, and that is the point of the shape.** The credential
 * middleware still runs — the `Authorization` header is the same one every other
 * call presents, and the app keeps ONE reader of the token (`src/api/client.ts`)
 * instead of a second one reaching into the session. The two casts are the honest
 * seam and neither hides a check: the generated body type is `{ files: string[] }`
 * because OpenAPI describes a multipart file field as a string, so no `FormData`
 * satisfies it in any client; and the part object is not a `Blob`, which is why
 * that cast is spelled out where it happens.
 *
 * ## Every call answers, and none of them throws
 *
 * `openapi-fetch` does not swallow a transport failure: `fetch` REJECTS and the
 * rejection travels straight through (`docs/MOBILE.md`, «Lo que encontró la
 * verificación»). So each call comes back as an `Answer` and the screen tells a
 * refusal from «there was no line» without a `try` of its own — the same shape
 * the offline queue and the session already read.
 */
export type PickedFile = {
  /** `file://…` in the app's cache — `copyToCacheDirectory` put it there. */
  uri: string;
  name: string;
  /** Bytes, as the picker measured them. `null` when the platform gave none. */
  size: number | null;
  mimeType: string | null;
};

export type BatchItem = components['schemas']['FlightImportBatchItem'];
export type Job = components['schemas']['FlightImportJobOut'];
export type Flight = components['schemas']['FlightOut'];
export type Equipment = components['schemas']['EquipmentOut'];
export type FlightIn = components['schemas']['FlightIn'];

/**
 * How many files travel in one request. **The API's number
 * (`logbook.py::MAX_FILES_PER_REQUEST`) and the only one this module copies.**
 *
 * It is copied because the chunking has to happen BEFORE the request: the
 * alternative is sending twenty-one and reading the refusal, which parks nothing
 * and tells the pilot off for what this screen could have arranged. Every other
 * frontier — the 20 MB, the sample count — arrives inside its own refusal and is
 * never written here.
 */
export const MAX_FILES_PER_REQUEST = 20;

/**
 * Two seconds between polls, against the studio's one.
 *
 * The web's importer polls at 1 s because it is a browser tab somebody is
 * watching on a desk. This is a phone on mobile data, and a poll it cannot skip
 * is a radio it cannot let sleep. The read it is waiting for takes seconds (0,88 s
 * of DJI keychain measured over 34 real records, plus the parse), so two seconds
 * costs at most one tick of lateness and halves the wake-ups.
 */
export const POLL_MS = 2000;

/** What a call answered, or why there is no answer at all. */
export type Answer<T> =
  | { ok: true; data: T }
  | {
      ok: false;
      /** No line: `fetch` rejected. The screen keeps what it is holding. */
      offline: boolean;
      /** The API's own sentence when there was one, else the caller's fallback. */
      detail: string;
    };

/** `[1..21]` into `[[1..20], [21]]`. Pure, so the arithmetic is testable. */
export function chunk<T>(items: readonly T[], size: number): T[][] {
  const out: T[][] = [];
  for (let index = 0; index < items.length; index += size) {
    out.push(items.slice(index, index + size) as T[]);
  }
  return out;
}

/** Bytes as a person reads them: `1536` → `1,5 kB`. Never `KiB`: nobody says it. */
export function formatBytes(bytes: number | null): string | null {
  if (bytes === null || !Number.isFinite(bytes) || bytes < 0) return null;
  if (bytes < 1000) return `${bytes} B`;
  if (bytes < 1000 * 1000) return `${(bytes / 1000).toFixed(1).replace('.', ',')} kB`;
  return `${(bytes / (1000 * 1000)).toFixed(1).replace('.', ',')} MB`;
}

/**
 * React Native's `XMLHttpRequest` dressed as a `fetch`, for ONE call.
 *
 * `openapi-fetch` takes a `fetch` per request and hands it the `Request` it built,
 * so the credential middleware has already run and the headers are the app's own.
 * What this cannot take from that object is the BODY — a `Request` under Expo's
 * runtime does not give the `FormData` back — so the form is closed over instead
 * of read out, which is also what keeps the parts as the platform wants them.
 *
 * `xhr.send(form)` is the whole trick: the native side reads each part's `uri` and
 * streams the file, so **a 20 MB record never becomes a JavaScript string**.
 *
 * The `Content-Type` is deliberately NOT set here. `XMLHttpRequest` writes it with
 * the boundary it chose, and a boundary written by us over a body the platform
 * assembled is a body the API cannot split — the exact failure this app would
 * rather not debug from a 422.
 *
 * **Exported since 2026-09-10 (wave 69, lane m)** because the spot sheet uploads a
 * photograph and a GPX and hits the SAME wall: the measurement above is about the
 * runtime and not about a flight record, so a second copy of it next door would be
 * a second thing to fix the day Expo's converter learns to stream a `uri`.
 */
export function xhrTransport(
  form: FormData,
  /**
   * Bytes sent so far against the body's total, from `xhr.upload.onprogress` — the
   * pre-flight video of #370 says «Subiendo 42 %» over a 20 MB clip on mobile data.
   * Optional, so every other caller is unchanged.
   */
  onProgress?: (sent: number, total: number) => void,
): (request: Request) => Promise<Response> {
  return (request) =>
    new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open(request.method, request.url);
      xhr.responseType = 'text';
      if (onProgress && xhr.upload) {
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable && event.total > 0) onProgress(event.loaded, event.total);
        };
      }
      request.headers.forEach((value, key) => {
        if (key.toLowerCase() !== 'content-type') xhr.setRequestHeader(key, value);
      });
      xhr.onload = () => {
        const headers = new Headers();
        for (const line of (xhr.getAllResponseHeaders() || '').trim().split(/[\r\n]+/)) {
          const at = line.indexOf(':');
          if (at > 0) headers.append(line.slice(0, at).trim(), line.slice(at + 1).trim());
        }
        resolve(new Response(xhr.response ?? '', { status: xhr.status, headers }));
      };
      // The two ways there is no answer at all, and they REJECT — which is what
      // `openapi-fetch` does with no line, so the caller's `catch` reads them the
      // same way it reads every other transport failure of this app.
      xhr.onerror = () => reject(new TypeError('Network request failed'));
      xhr.ontimeout = () => reject(new TypeError('Network request timed out'));
      xhr.send(form as unknown as Document);
    });
}

/**
 * Hand SEVERAL records to the API, in ONE request. **It creates no flight.**
 *
 * The batch answers **200 with a verdict per file** — partial success is the
 * normal case, not an error path — so the caller gets the items and reads each
 * `kind` for itself.
 */
export async function uploadRecords(
  client: AersetClient,
  files: readonly PickedFile[],
  fallback: string,
): Promise<Answer<BatchItem[]>> {
  const form = new FormData();
  for (const file of files) {
    // The React Native file part. See the header: this is not a `Blob` and the
    // cast is what says so out loud.
    form.append('files', {
      uri: file.uri,
      name: file.name,
      type: file.mimeType ?? 'text/plain',
    } as unknown as Blob);
  }
  try {
    const answer = await client.POST('/v1/flights/import/batch', {
      body: form as unknown as { files: string[] },
      // See the header: the global `fetch` of Expo SDK 57 cannot stream a `uri`
      // part. Per call, so no other request changes transport.
      fetch: xhrTransport(form),
    });
    if (answer.error || !answer.data) {
      return { ok: false, offline: false, detail: refusalText(answer.error, fallback) };
    }
    return { ok: true, data: answer.data.results };
  } catch (failure) {
    // Said out loud in development and nowhere else, which is the rule
    // `SessionProvider.identify` already writes down: a transport failure has a
    // cause — a wrong address, a blocked port, a part the platform could not
    // stream — and «sin conexión» is the right sentence for the pilot and the
    // wrong one for whoever is running this against a laptop.
    if (__DEV__) console.warn('import: transport failure', String(failure));
    return { ok: false, offline: true, detail: fallback };
  }
}

/**
 * How these reads are going, in ONE request.
 *
 * The ids travel as a REPEATED parameter (`?jobs=a&jobs=b`), which is what
 * FastAPI parses and validates as a list — and what `openapi-fetch`'s default
 * query serializer emits for an array (`style: form, explode: true`). **A job
 * that is not found is simply ABSENT**, never an error: this is a poll, and one
 * stale id must not turn the other nineteen into a red screen.
 */
export async function pollJobs(
  client: AersetClient,
  jobIds: readonly string[],
  fallback: string,
): Promise<Answer<Job[]>> {
  if (jobIds.length === 0) return { ok: true, data: [] };
  try {
    const answer = await client.GET('/v1/flights/import', {
      params: { query: { jobs: [...jobIds] } },
    });
    if (answer.error || !answer.data) {
      return { ok: false, offline: false, detail: refusalText(answer.error, fallback) };
    }
    return { ok: true, data: answer.data.jobs };
  } catch {
    return { ok: false, offline: true, detail: fallback };
  }
}

/** Create the flight a finished read proposed. **This is the write.** */
export async function confirmJob(
  client: AersetClient,
  jobId: string,
  body: FlightIn,
  fallback: string,
): Promise<Answer<Flight>> {
  try {
    const answer = await client.POST('/v1/flights/import/{job_id}/confirm', {
      params: { path: { job_id: jobId } },
      body,
    });
    if (answer.error || !answer.data) {
      return { ok: false, offline: false, detail: refusalText(answer.error, fallback) };
    }
    return { ok: true, data: answer.data };
  } catch {
    return { ok: false, offline: true, detail: fallback };
  }
}

/** The two categories that FLY, which are the enum's own (`DRONE_CATEGORIES`). */
const AIRCRAFT: ReadonlySet<string> = new Set(['DRONE_FPV', 'DRONE_STAB']);

/**
 * The fleet, narrowed to what can be the aircraft of a flight.
 *
 * Read ONLY when a proposal arrives with no `equipment_id`, which is the honest
 * case — the record's serial is not in the inventory, or it carried none. When
 * the proposal already knows, nothing is asked: `DESIGN.md` says a machine's
 * proposal is shown only when it DISAGREES, and re-asking what the record just
 * told us is the failure #254 reported on the web.
 *
 * A failure comes back as an empty fleet rather than an error: the screen already
 * has to say «no aircraft to choose from», and that sentence is also the honest
 * answer to «the list could not be read» — the alternative is a chooser that
 * spins for ever over a proposal that is otherwise perfect.
 */
export async function readAircraft(client: AersetClient): Promise<Equipment[]> {
  try {
    const answer = await client.GET('/v1/equipment');
    if (answer.error || !answer.data) return [];
    return answer.data.filter((item) => AIRCRAFT.has(item.category));
  } catch {
    return [];
  }
}
