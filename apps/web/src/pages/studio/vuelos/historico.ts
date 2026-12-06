// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api, getHistoryExport, startHistoryExport } from '@/lib/api';
import { errorMessage, optStr, str } from '@/lib/forms';
import { copyFor } from '@/lib/i18n/messages';
import {
  type HistoryExportAsk,
  historyExportIsReady,
  isHistoryFormat,
  readHistoryExport,
} from '@/lib/replay/share';

/**
 * THE WHOLE LOGBOOK, as a ZIP with its telemetry or as a PDF (issues #248 and
 * #241 phase 3). Either way it is a JOB and not a download.
 *
 * Neither shape can be built inside a request — a ZIP of every flight's samples
 * is thousands of blobs, and a PDF of ten years of flights is a page count that
 * is not known until the last row is placed — so the API answers a job id and the
 * worker leaves an in-app notice when it is done. This handler is the two ends of
 * that:
 *
 *   - **POST** asks for the job and answers **303 back to the logbook**, with
 *     the id in the address. Post/Redirect/Get, so a reload of the answer cannot
 *     queue a second build of the same thing.
 *   - **GET `?trabajo=<id>`** is the «comprobar» link. If the file is there it
 *     is streamed straight through; if it is not, it goes back to the logbook
 *     saying so. Either way the reader ends on a page and never on a JSON body.
 *
 * The notice is what closes this properly and it belongs to the worker: this
 * link exists for whoever is in a hurry, not instead of it.
 *
 * ## The filters are read here and validated THERE
 *
 * What this handler does with the four fields is turn empty strings into absent
 * ones — a `<select>` nobody touched sends `''`, and `''` is not «the whole
 * book», it is a value the API would have to interpret. Everything else is the
 * API's: the range that runs backwards, the pilot who is not in the book and the
 * aircraft that is not in the inventory each have a sentence there, in the
 * reader's language, and a second copy of those checks here would be a second
 * set of rules that can disagree with the first.
 *
 * ## No plan gate, and that is written down rather than assumed
 *
 * «Tus datos son tuyos» has no door in front of it (#248). Nothing here reads an
 * entitlement, and the day somebody adds one this comment is what they have to
 * argue with.
 */

const LOGBOOK = '/studio/vuelos';

/** The form's four fields, as the API's request body. An empty field is left
 *  OUT rather than sent empty: absent means «no narrowing on that axis», and
 *  `''` would mean «a pilot whose name is the empty string». */
function askedFor(fd: FormData): HistoryExportAsk {
  const format = str(fd, 'format');
  const ask: HistoryExportAsk = {
    // A format the form did not send, or one this build does not know, falls back
    // to the ZIP — which is what the button did before there was a choice.
    format: isHistoryFormat(format) ? format : 'zip',
  };
  const from = optStr(fd, 'from_date');
  const to = optStr(fd, 'to_date');
  const pilot = optStr(fd, 'pilot');
  const aircraft = optStr(fd, 'aircraft');
  if (from) ask.from_date = from;
  if (to) ask.to_date = to;
  if (pilot) ask.pilot = pilot;
  if (aircraft) ask.aircraft = aircraft;
  return ask;
}

export async function POST(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const locale = context.locals.session.locale;
  try {
    const fd = await context.request.formData();
    const job = readHistoryExport(await startHistoryExport(askedFor(fd), token));
    if (!job) return context.redirect(`${LOGBOOK}?historico=fallo`, 303);
    return context.redirect(`${LOGBOOK}?historico=${encodeURIComponent(job.id)}`, 303);
  } catch (error) {
    /**
     * A refusal from the API is a SENTENCE for whoever filled the form in — «con
     * esos filtros no queda ningún vuelo», «esa aeronave no está en tu
     * inventario» — and answering all of them with `?historico=fallo` («no hemos
     * podido preparar el ZIP») would tell somebody our side broke when what
     * happened is that their filter caught nothing. It travels in the address,
     * like every other flash on this screen, and the logbook prints it.
     */
    // `errorMessage` and not `error.message`: an `ApiError`'s message is
    // «API 422: …» — a status code in front of a sentence written for the person
    // who filled the form in. `detail` is the sentence, in their language, and
    // anything that is not a refusal falls back to the screen's own wording.
    const detail = error instanceof ApiError ? errorMessage(error, locale) : '';
    if (detail) {
      return context.redirect(
        `${LOGBOOK}?historico=fallo&motivo=${encodeURIComponent(detail)}`,
        303,
      );
    }
    return context.redirect(`${LOGBOOK}?historico=fallo`, 303);
  }
}

export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const locale = context.locals.session.locale;
  const copy = copyFor(locale, 'flightExport');
  const jobId = context.url.searchParams.get('trabajo');
  if (!jobId) return context.redirect(LOGBOOK, 303);

  let job = null;
  try {
    job = readHistoryExport(await getHistoryExport(jobId, token));
  } catch {
    job = null;
  }

  if (!job) return context.redirect(`${LOGBOOK}?historico=fallo`, 303);
  if (job.status === 'failed') return context.redirect(`${LOGBOOK}?historico=fallo`, 303);

  if (!historyExportIsReady(job)) {
    return context.redirect(`${LOGBOOK}?historico=${encodeURIComponent(job.id)}&espera=1`, 303);
  }

  /**
   * The file itself, forwarded as a stream.
   *
   * `job.url` is the API's own path and it is called through the same client as
   * everything else, so the session token travels and the bucket is never
   * reached from the browser. A URL that is not one of ours is refused rather
   * than fetched: this address is reachable with a session, and following
   * wherever an answer points would make it a fetcher for whoever can write that
   * field.
   */
  const file = job.url;
  if (!file?.startsWith('/v1/')) {
    return context.redirect(`${LOGBOOK}?historico=fallo`, 303);
  }

  const upstream = await api.raw(file, token);
  if (!upstream.ok) return context.redirect(`${LOGBOOK}?historico=fallo`, 303);

  /**
   * The two headers come from UPSTREAM whenever it sends them, and the fallback
   * is per format: the API composes the PDF's name from the span the export
   * covers (`libro-de-vuelo-<desde>-<hasta>.pdf`), which is a name this handler
   * cannot compose because it does not know those dates. Falling back to the
   * ZIP's name for a PDF would hand somebody a `.zip` full of PDF.
   */
  const fallbackName = job.format === 'pdf' ? copy.history.pdfFilename : copy.history.filename;
  const fallbackType = job.format === 'pdf' ? 'application/pdf' : 'application/zip';

  return new Response(upstream.body, {
    status: 200,
    headers: {
      'Content-Type': upstream.headers.get('content-type') ?? fallbackType,
      'Content-Disposition':
        upstream.headers.get('content-disposition') ?? `attachment; filename="${fallbackName}"`,
      'Cache-Control': 'no-store',
    },
  });
}
