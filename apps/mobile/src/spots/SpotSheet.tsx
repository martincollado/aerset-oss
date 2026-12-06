// SPDX-License-Identifier: AGPL-3.0-or-later
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { useFocusEffect, useRouter } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { type ReactElement, type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { Image, Linking, ScrollView, Text, View } from 'react-native';
import { apiBaseUrl, refusalText } from '@/api/client';
import { formatPoint } from '@/fly/point';
import { formatCount, formatDate } from '@/format';
import { xhrTransport } from '@/import/api';
import { asAttachable } from '@/occurrences/photos';
import { useSession } from '@/session/SessionProvider';
import {
  canBlockAuthor,
  canRecheck,
  MAX_PHOTOS_PER_SPOT,
  photoSlotsLeft,
  reviewParts,
  waitMinutes,
  waitSeconds,
} from '@/spots/actions';
import { NoTrackForSpot, SharingUnavailable, spotGpx } from '@/spots/gpx';
import { communityProfileUrl, directionsUrl } from '@/spots/links';
import {
  aerodromeOf,
  dayOf,
  distributionBars,
  isFlewOn,
  judgedAtHeight,
  labelled,
  type Panel,
  type Photo,
  photoUrl,
  protectedAreasOf,
  REPORT_REASONS,
  REVIEWS_PER_PAGE,
  type ReportReason,
  type Review,
  reasonsOf,
  type SpotDetail,
  stars,
  type Track,
  videoUrl,
  zonesOf,
} from '@/spots/sheet';
import { VERDICT_TONE, verdictOf, verificationChip } from '@/spots/verdict';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  Divider,
  EmptyState,
  Field,
  Kicker,
  Loading,
  Notice,
  PageHeader,
  Row,
  SectionHeader,
  StudioButton,
} from '@/ui';

/**
 * What wraps the sheet's body, and it is a PROP because the two callers frame it
 * differently.
 *
 * `app/(app)/studio/spots/[slug].tsx` passes `Screen` — the app's own frame, with
 * the studio's crumb, the offline band and pull to refresh. The split pane of
 * `spots/index.tsx` passes a plain `ScrollView`, because there the crumb is
 * already drawn once at the top of the window and a second `Screen` inside a
 * `Screen` would be a second safe area and a second scroll.
 *
 * It is a render prop and not a `mode` flag for the reason this repository keeps
 * writing down: a component that renders one of two completely different trees
 * off an enum hides from its own call site which one it is getting. Here the
 * caller writes its frame, so the frame is readable where it is chosen.
 */
export type SpotSheetFrame = (frame: {
  /** True while the wire is down AND there is something already on screen. */
  offline: boolean;
  refreshing: boolean;
  onRefresh: () => void;
  children: ReactNode;
}) => ReactElement;

export type SpotSheetProps = {
  slug: string;
  frame: SpotSheetFrame;
  /**
   * The numeral this sheet's own header takes; its eleven blocks follow from it.
   *
   * `DESIGN.md` (#204): a screen's index starts at `01` and its sections follow
   * in reading order — an index that starts halfway is not an index, and two
   * indexes on one screen are two answers to «dónde estoy». In the PUSHED route
   * this sheet is the screen, so it opens at `01`. In the PANE the screen is
   * «Comunidad», whose master column has already spent `01` on its header, `02`
   * on «cerca de aquí» and `03` on «lo que ya vuelas»; so the sheet opens at
   * `04` and its blocks run from there. It is the same continuation the logbook
   * already does — `01` on the left, `02`–`05` on the right — and the defect it
   * fixes is a detail pane restarting at `01` beside a list that is on `03`.
   *
   * A NUMBER and not four strings, so the blocks are derived from one value
   * instead of being props that can disagree.
   */
  startAt?: number;
  /**
   * What to do once the spot this sheet is about has been withdrawn. Defaults to
   * popping the stack, which is right for a pushed screen and wrong for a pane —
   * there the address did not change, so what has to happen is that the
   * selection is dropped and the list re-read.
   */
  onWithdrawn?: () => void;
};

/**
 * THE FULL SHEET OF ONE SPOT, native — and since wave 69m it is a COMPONENT and
 * not a screen, because on an iPad it is drawn in two places.
 *
 * ## Why it moved out of `app/(app)/studio/spots/[slug].tsx`
 *
 * On a regular window «Comunidad» is master-detail: the list of what is nearby on
 * the left and the sheet of the chosen spot on the right, rendered IN PLACE with
 * no push. The alternative was a second copy of these eleven sections inside the
 * list screen, which is the one thing that cannot be allowed here — the sheet
 * writes reviews, photographs, tracks, reports and the withdrawal of a spot, so
 * two copies is two sets of rules about other people's work, drifting.
 *
 * So the body moved VERBATIM and what stayed behind is a wrapper of twenty
 * lines. Section `08` («la ruta») is another lane's in this same wave and was
 * relocated without one character being edited.
 *
 * What the split changed at all: the frame is a prop (`SpotSheetFrame`), the
 * slug arrives as one instead of being read from the address, and the two things
 * that only make sense on a pushed screen — the back button and popping the
 * stack after a withdrawal — are optional callbacks.
 *
 * Mirrors `apps/web/src/pages/studio/spots/[slug].astro` section by section and in
 * its numbering: the airspace at `04`, the card at `05`, getting there at `06`,
 * the photographs at `07`, the approach route at `08`, the place at `09`, the
 * review at `10` and what people say at `11` — with `02` and `03` kept for the two
 * destructive doors, exactly where the web keeps them.
 *
 * ## Why this screen exists, and what it replaces
 *
 * Until 2026-09-10 «Ver la ficha completa ↗» on the list opened the WEB in the
 * system browser. That was a hole and not a decision: this app carries an `aex_`
 * API credential and not a web session, so the browser could land on the studio's
 * login — and every route the sheet needs is a route this phone can already call.
 * `src/spots/links.ts` records what left with it.
 *
 * ## The four reads, in TWO rounds, and that is the API's shape and not a choice
 *
 * The sheet and the panel are keyed by SLUG, which is what the address carries.
 * The tracks and the reviews are keyed by the spot's UUID, which only arrives
 * inside the first answer — the finding `src/spots/gpx/index.ts` already wrote
 * down. So it is round one for the two that can be asked by name and round two for
 * the two that need the id, each an `allSettled`: **any secondary read may fail
 * and the sheet stays whole**, which is the rule `[slug].astro` states four times
 * over («with no photos the card is still whole»). Only the sheet itself is
 * load-bearing.
 *
 * The vocabularies come from the PANEL and not from `/v1/public/spots/vocabulary`:
 * `routes/spots.py::spot_panel` already folds every slug through `label_in` for
 * the locale it is asked for, so a second read would translate what arrived
 * translated. `src/spots/sheet.ts::labelled` holds the fallback.
 *
 * ## The LAST browser hand-off left in wave 71
 *
 * **Correcting the spot** used to open the studio's editor in the system browser,
 * with a sentence beside the button saying why. It is a screen of this app now
 * (`app/(app)/studio/spots/[slug]/editar.tsx`, another lane of this wave), so
 * «Editar» pushes and carries the `go` glyph rather than `out`. The argument that
 * kept it away — eleven fields, seven controlled vocabularies and a pin dragged
 * over a photograph is not the same gesture on a phone — stopped being true on
 * its own once the picker dropped a pin and the vocabularies arrived translated.
 * `src/spots/links.ts` records what left with it, and its `spotEditorUrl` now has
 * no caller in this app.
 *
 * What is STILL a hand-off is **somebody's public page** (`/u/{handle}`), which
 * only exists for whoever switched it on — so it is offered behind
 * `author_handle` and never composed out of a display name — and the video, which
 * is a page on YouTube or Vimeo.
 *
 * ## What this screen WRITES, and the one asymmetry in the destructive pair
 *
 * A review, a photograph, a GPX, a report, a re-check, a BLOCK, and the withdrawal
 * of your own spot. The withdrawal asks IN PLACE, with the counts of what goes in
 * front of the button — never a native dialog, which `DESIGN.md` refuses because
 * it is crossed with Enter without being read, and here what sits on the other
 * side is other people's work.
 *
 * The block (App Review guideline 1.2, wave 76) asks in place for the same reason
 * and answers a different question: a REPORT is «this is a problem for everybody»
 * and goes to a queue nobody works automatically, a BLOCK is «I do not want to see
 * this person» and takes effect at once for the reader and for nobody else. It is
 * the one write on this sheet that ENDS the sheet without deleting anything —
 * migration 0121 is a restrictive policy, so the spot stops existing for whoever
 * pressed it. `src/spots/actions::canBlockAuthor` holds both halves of that rule.
 *
 * ## What the phone cannot tell, reported rather than papered over
 *
 * `PhotoOut` carries no `mine` — id, width, height and caption, checked in
 * `routes/spots.py`, not assumed — while `TrackOut` does. So a photograph's
 * «Borrar» is offered on YOUR OWN spot and a track's on your own track: RLS is the
 * real arbiter in both cases (`spot_photos_escritura`, migration 0029), and
 * without `mine` on the payload this screen would otherwise be painting a
 * destructive button that answers 404 for most readers. The fix is one field on
 * `PhotoOut`.
 */
export function SpotSheet({ slug, frame, startAt = 1, onWithdrawn }: SpotSheetProps) {
  const { baseUrl, client, copy, locale, state } = useSession();
  const { colors, radius, space, type, border } = useTheme();
  const router = useRouter();
  const words = copy.spotSheet;
  /** What the sheet's ACTIONS say, as against what its sections are called. */
  const actions = copy.spotActions;
  /** `01` in the route, `04` in the pane, and the eleven blocks follow it. */
  const numeral = (offset: number) => String(startAt + offset).padStart(2, '0');
  const api = baseUrl || apiBaseUrl();

  const [spot, setSpot] = useState<SpotDetail | null>(null);
  const [panel, setPanel] = useState<Panel | null>(null);
  const [tracks, setTracks] = useState<Track[]>([]);
  const [reviews, setReviews] = useState<Review[]>([]);
  const [reviewTotal, setReviewTotal] = useState(0);
  const [reviewAverage, setReviewAverage] = useState<number | null>(null);
  const [spread, setSpread] = useState<{ stars: number; count: number }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  /** One transient sentence over the sheet: what the last gesture did. */
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const [reporting, setReporting] = useState(false);
  const [reason, setReason] = useState<ReportReason>('peligroso');
  const [detail, setDetail] = useState('');
  const [withdrawing, setWithdrawing] = useState(false);
  /**
   * «Bloquear a este usuario», pressed once, waiting for the second press.
   *
   * The same shape as `withdrawing` and as the two photo/track confirmations,
   * and for the same reason `DESIGN.md` gives: a destructive act confirms IN
   * PLACE and never through a native dialogue, which is crossed with Enter
   * without being read. Here what is on the other side is not other people's
   * work but the reader's own view of it — which is reversible, and the sentence
   * in front of the button is what says so.
   */
  const [blocking, setBlocking] = useState(false);
  /**
   * The photograph whose «Borrar» has been pressed once, waiting for the second.
   *
   * `DESIGN.md`: a destructive act confirms IN PLACE and never through a native
   * dialog, which is crossed with Enter without being read. One id and not a set,
   * because two half-open confirmations on one strip is two questions nobody
   * answered. A photograph's bytes are somebody's trip: it was the one
   * destructive control on this sheet that still fired on the first press.
   */
  const [confirmingPhoto, setConfirmingPhoto] = useState<string | null>(null);
  const [confirmingTrack, setConfirmingTrack] = useState<string | null>(null);
  /**
   * A photograph uploaded during THIS visit, which is the only one that can be
   * attributed to whoever is looking: `PhotoOut` carries no `mine`. It is the
   * floor of `reviewParts` and never a denial — see `src/spots/actions`.
   */
  const [photoAdded, setPhotoAdded] = useState(false);

  const [score, setScore] = useState<number | null>(null);
  const [comment, setComment] = useState('');
  const [flewOn, setFlewOn] = useState('');
  const [flewOnError, setFlewOnError] = useState<string | null>(null);
  const [moreReviews, setMoreReviews] = useState(false);

  /** The reviews, from an offset. Shared by the first read and by «ver más». */
  const readReviews = useCallback(
    async (spotId: string, offset: number) => {
      return await client.GET('/v1/spots/{spot_id}/ratings', {
        params: { path: { spot_id: spotId }, query: { limit: REVIEWS_PER_PAGE, offset } },
      });
    },
    [client],
  );

  const load = useCallback(async () => {
    if (!slug) return;
    // Round one: the two routes that answer to a NAME.
    const byName = await Promise.allSettled([
      client.GET('/v1/spots/{slug}', { params: { path: { slug } } }),
      client.GET('/v1/public/spots/{slug}/panel', {
        params: { path: { slug }, query: { locale } },
      }),
    ]);
    const [sheet, side] = byName;

    if (sheet.status === 'rejected') {
      // A transport failure REJECTS out of `openapi-fetch`. With no line the
      // screen keeps whatever it was already holding — the offline rule of every
      // other screen — and the band above says which state that is.
      setOffline(byName.every((answer) => answer.status === 'rejected'));
      return;
    }
    setOffline(false);
    if (sheet.value.error || !sheet.value.data) {
      // 404 is its own answer and not a failure to retry: a slug that is not
      // there is not going to be there on the next tap.
      if (sheet.value.response?.status === 404) {
        setMissing(true);
        setError(null);
        return;
      }
      setError(refusalText(sheet.value.error, words.failed));
      return;
    }

    const row = sheet.value.data;
    setError(null);
    setMissing(false);
    setSpot(row);
    setPanel(side.status === 'fulfilled' ? (side.value.data ?? null) : null);

    // Round two: the two routes keyed by the spot's uuid, which only exists now.
    const byId = await Promise.allSettled([
      client.GET('/v1/spots/{spot_id}/tracks', { params: { path: { spot_id: row.id } } }),
      readReviews(row.id, 0),
    ]);
    const [walked, said] = byId;
    if (walked.status === 'fulfilled' && walked.value.data) setTracks(walked.value.data);
    if (said.status === 'fulfilled' && said.value.data) {
      setReviews(said.value.data.items);
      setReviewTotal(said.value.data.total);
      setReviewAverage(said.value.data.average);
      setSpread(said.value.data.distribution);
    }
  }, [client, locale, readReviews, slug, words]);

  // On MOUNT and not on focus: what a sheet says changes when THIS screen writes
  // to it, and every one of those writes re-reads for itself. Re-reading on focus
  // would throw away a half-typed review every time somebody came back from the
  // browser they were sent to.
  useEffect(() => {
    void load();
  }, [load]);

  /**
   * Coming back from the RECORDER, the tracks — and ONLY the tracks.
   *
   * The rule above still holds and this is the narrow exception it allows: a
   * track is not editable state on this screen, so re-reading that one list
   * cannot throw away anything somebody typed, while `load()` would. It is what
   * makes «Grabar la ruta a pie» land back here with the new walk already
   * listed, and it also catches a track deleted from somewhere else.
   *
   * The FIRST focus is skipped, because that one is the mount and `load()` has
   * just read them.
   */
  const focused = useRef(false);
  useFocusEffect(
    useCallback(() => {
      if (!focused.current) {
        focused.current = true;
        return;
      }
      const id = spot?.id;
      if (!id) return;
      void (async () => {
        try {
          const walked = await client.GET('/v1/spots/{spot_id}/tracks', {
            params: { path: { spot_id: id } },
          });
          if (walked.data) setTracks(walked.data);
        } catch {
          // No line. The list on screen is the last one that was true, which is
          // the offline rule every other read of this screen already follows.
        }
      })();
    }, [client, spot?.id]),
  );

  /** Everything this screen writes goes through here: one busy flag, one sentence. */
  async function act(key: string, run: () => Promise<string | null>) {
    setBusy(key);
    setNotice(null);
    try {
      const said = await run();
      if (said) setNotice(said);
    } catch {
      // No line. The API's own sentence is what a refusal gets; this is the other
      // case, and it is the same one every screen of this app already names.
      setNotice(copy.common.networkDown);
    } finally {
      setBusy(null);
    }
  }

  /**
   * «Volver a comprobar», and then the sheet again: the verdict has moved.
   *
   * The one refusal on this screen that is NOT a failure. `RECLASSIFY_SPOT` is
   * 20/hour per user, and the 429 it answers with carries the seconds left in its
   * body — so a wait is said as a wait, in the reader's language, instead of
   * being painted as «no se ha podido» over the API's hard-coded Spanish
   * sentence. `src/spots/actions::waitSeconds` says why that field has to be read
   * off the bag.
   */
  async function recheck(id: string) {
    await act('recheck', async () => {
      const answer = await client.POST('/v1/spots/{spot_id}/reclassify', {
        params: { path: { spot_id: id } },
      });
      if (answer.error || !answer.data) {
        const wait = waitSeconds(answer.error);
        if (wait !== null) {
          const minutes = waitMinutes(wait);
          return minutes === 1
            ? actions.waitSoon
            : `${actions.waitMinutesBefore}${minutes}${actions.waitMinutesAfter}`;
        }
        return refusalText(answer.error, words.airspace.recheckFailed);
      }
      await load();
      return null;
    });
  }

  async function sendReport(id: string) {
    await act('report', async () => {
      const answer = await client.POST('/v1/spots/{spot_id}/report', {
        params: { path: { spot_id: id } },
        body: { reason, detail: detail.trim() || null },
      });
      if (answer.error) return refusalText(answer.error, words.report.failed);
      setReporting(false);
      setDetail('');
      return words.report.sent;
    });
  }

  /**
   * STOP SEEING WHAT THIS PERSON PUBLISHES, and then leave: the sheet has just
   * become invisible to whoever pressed it.
   *
   * App Review guideline 1.2. The body names the SLUG (`{spot}`) and never a
   * handle: `BlockIn` takes exactly one referent and refuses both or neither
   * (`block.name_one`), and the slug is the one this screen is certain of —
   * `author_handle` is deliberately `null` for anybody with their public page
   * switched off, and those people can be blocked too.
   *
   * Three things it does NOT do, each of them deliberate:
   *
   * - it does not re-read the sheet. Migration 0121 is a RESTRICTIVE policy, so
   *   the spot, its photographs, its tracks and its ratings stop existing for
   *   this reader the moment it commits — `load()` would answer 404 and repaint
   *   the screen as «No encontrado», which is a worse way of saying the same
   *   thing. What happens instead is the ending a withdrawal already has, for a
   *   different reason: `onWithdrawn` in the pane (the selection is dropped and
   *   the list re-read) and `router.back()` on the pushed route, where the list
   *   re-reads on focus and the spot is simply no longer in it. The sentence is
   *   set first so the gesture leaves a record of itself rather than reading as
   *   the app losing the page.
   * - it says nothing about the other person. They are not told, their map does
   *   not change and nothing in any response says a block exists
   *   (`routes/spots.py`), so no sentence here may suggest otherwise.
   * - it does not touch «Algo va mal». A report is what makes somebody else's
   *   problem stop too and stays immediate and unconfirmed; this one only
   *   changes what the person pressing it sees.
   *
   * The 429 is read as a WAIT and not as a failure, exactly as `recheck` does:
   * `BLOCK_A_MEMBER` is one bucket for the three doors of this feature and the
   * sentence the API sends with it is hard-coded Spanish, so `waitSeconds` reads
   * the seconds off the bag and the catalogue says the wait in the reader's
   * language.
   */
  async function blockAuthor(spotSlug: string) {
    await act('block', async () => {
      const answer = await client.POST('/v1/spots/blocks', { body: { spot: spotSlug } });
      if (answer.error || !answer.data) {
        const wait = waitSeconds(answer.error);
        if (wait !== null) {
          const minutes = waitMinutes(wait);
          return minutes === 1
            ? words.block.waitSoon
            : `${words.block.waitMinutesBefore}${minutes}${words.block.waitMinutesAfter}`;
        }
        return refusalText(answer.error, words.block.failed);
      }
      setBlocking(false);
      if (onWithdrawn) onWithdrawn();
      else router.back();
      return words.block.done;
    });
  }

  async function publishReview(id: string) {
    if (score === null) return;
    if (!isFlewOn(flewOn)) {
      setFlewOnError(words.rating.whenInvalid);
      return;
    }
    setFlewOnError(null);
    await act('rate', async () => {
      const answer = await client.POST('/v1/spots/{spot_id}/rating', {
        params: { path: { spot_id: id } },
        body: { rating: score, comment: comment.trim() || null, flew_on: flewOn.trim() || null },
      });
      // 204 and no body, so `data` says nothing: only `error` decides.
      if (answer.error) return refusalText(answer.error, words.rating.failed);
      // Re-read the FIRST page rather than splicing the new review in: the API
      // recomputes the average and the spread over the same rows, and a screen
      // that added a row by hand would show a histogram that does not add up.
      const said = await readReviews(id, 0);
      if (said.data) {
        setReviews(said.data.items);
        setReviewTotal(said.data.total);
        setReviewAverage(said.data.average);
        setSpread(said.data.distribution);
      }
      setComment('');
      setFlewOn('');
      return words.rating.saved;
    });
  }

  /** «Ver más»: the next page APPENDED, which is what a scroll expects. */
  async function readMore(id: string) {
    setMoreReviews(true);
    try {
      const said = await readReviews(id, reviews.length);
      if (said.data) {
        setReviews((current) => [...current, ...(said.data?.items ?? [])]);
        setReviewTotal(said.data.total);
      }
    } catch {
      setNotice(copy.common.networkDown);
    } finally {
      setMoreReviews(false);
    }
  }

  async function withdraw(id: string) {
    await act('delete', async () => {
      const answer = await client.DELETE('/v1/spots/{spot_id}', {
        params: { path: { spot_id: id } },
      });
      if (answer.error || !answer.data) return refusalText(answer.error, words.removal.failed);
      // Back to the list, which re-reads on focus: this address has just stopped
      // existing, so staying on it would be a screen about a row that is gone.
      // In a pane the address never changed, so what the caller does instead is
      // drop the selection — which is why this is a callback and not `back()`.
      if (onWithdrawn) onWithdrawn();
      else router.back();
      return null;
    });
  }

  /**
   * A PHOTOGRAPH, from the camera or the library.
   *
   * Two things are not obvious and both are measured elsewhere in this app:
   * an iPhone's library gives back **HEIC** and the API refuses it by SIGNATURE
   * (`community/media.py::sniff_image` has its own sentence for it), so
   * `asAttachable` converts to JPEG first; and the multipart body cannot go
   * through the global `fetch` of Expo SDK 57, which cannot stream a `uri` part —
   * hence `xhrTransport`, the same one the flight importer uses, passed per call so
   * nothing else changes transport.
   */
  async function addPhoto(id: string, from: 'camera' | 'library', taken: number) {
    setNotice(null);
    // BEFORE the camera and not after the upload. The cap is the API's
    // (`community/media.py::MAX_PER_SPOT`, refused as `spot.photo_cap`) and stays
    // the API's; what this buys is that nobody walks to a viewpoint, takes a
    // picture, waits through a re-encode and four megabytes of upload to be told
    // there was never a slot. The SIZE cap is deliberately not pre-checked —
    // `src/spots/actions` says why: the bytes that leave are not the bytes the
    // picker returned.
    if (photoSlotsLeft(taken) === 0) {
      setNotice(`${actions.photosFullBefore}${MAX_PHOTOS_PER_SPOT}${actions.photosFullAfter}`);
      return;
    }
    let picked: ImagePicker.ImagePickerResult;
    try {
      const permission =
        from === 'camera'
          ? await ImagePicker.requestCameraPermissionsAsync()
          : await ImagePicker.requestMediaLibraryPermissionsAsync();
      if (!permission.granted) {
        setNotice(words.photos.permissionDenied);
        return;
      }
      picked =
        from === 'camera'
          ? await ImagePicker.launchCameraAsync({ quality: 0.8 })
          : await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.8 });
    } catch {
      // A simulator with no camera THROWS here rather than answering «denied»,
      // which is a different sentence: the library still works.
      setNotice(from === 'camera' ? words.photos.noCamera : words.photos.permissionDenied);
      return;
    }
    if (picked.canceled || !picked.assets[0]) return;
    const asset = picked.assets[0];

    await act('photo', async () => {
      const ready = await asAttachable(asset.uri, 0, asset.mimeType, asset.fileName);
      const form = new FormData();
      form.append('file', {
        uri: ready.uri,
        name: ready.name,
        type: ready.type,
      } as unknown as Blob);
      const answer = await client.POST('/v1/spots/{spot_id}/photos', {
        params: { path: { spot_id: id } },
        // The generated body type is `{ file: string }` — OpenAPI describes a
        // multipart file field as a string — so no `FormData` satisfies it.
        body: form as unknown as { file: string },
        bodySerializer: (body) => body,
        fetch: xhrTransport(form),
      });
      if (answer.error || !answer.data) return refusalText(answer.error, words.photos.uploadFailed);
      // The half of a review this visit can see. Not a claim that there was not
      // one before — `PhotoOut` carries no `mine`, so there is no way to know.
      setPhotoAdded(true);
      await load();
      return words.photos.uploaded;
    });
  }

  async function removePhoto(photoId: string) {
    setConfirmingPhoto(null);
    await act(`photo:${photoId}`, async () => {
      const answer = await client.DELETE('/v1/spots/photos/{photo_id}', {
        params: { path: { photo_id: photoId } },
      });
      if (answer.error) return refusalText(answer.error, words.photos.removeFailed);
      await load();
      return words.photos.removed;
    });
  }

  /** The GPX of an approach, chosen from the phone's files. Same transport. */
  async function addTrack(id: string) {
    setNotice(null);
    let picked: DocumentPicker.DocumentPickerResult;
    try {
      picked = await DocumentPicker.getDocumentAsync({
        // `type` is a SUGGESTION on both platforms — anybody can pick «all files»
        // — so the arbiter is the API, which parses the document. `*/*` is not
        // widened here for laziness: a `.gpx` shared out of a watch app arrives
        // with half a dozen different mime types, and a narrow filter would grey
        // out the file somebody came to upload.
        type: ['application/gpx+xml', 'application/xml', 'text/xml', '*/*'],
        copyToCacheDirectory: true,
      });
    } catch {
      setNotice(words.track.uploadFailed);
      return;
    }
    if (picked.canceled || !picked.assets[0]) return;
    const file = picked.assets[0];

    await act('track', async () => {
      const form = new FormData();
      form.append('file', {
        uri: file.uri,
        name: file.name,
        type: file.mimeType ?? 'application/gpx+xml',
      } as unknown as Blob);
      const answer = await client.POST('/v1/spots/{spot_id}/tracks', {
        params: { path: { spot_id: id } },
        body: form as unknown as { file: string },
        bodySerializer: (body) => body,
        fetch: xhrTransport(form),
      });
      if (answer.error || !answer.data) return refusalText(answer.error, words.track.uploadFailed);
      await load();
      return words.track.uploaded;
    });
  }

  async function removeTrack(trackId: string) {
    setConfirmingTrack(null);
    await act(`track:${trackId}`, async () => {
      const answer = await client.DELETE('/v1/spots/tracks/{track_id}', {
        params: { path: { track_id: trackId } },
      });
      if (answer.error) return refusalText(answer.error, words.track.removeFailed);
      await load();
      return words.track.removed;
    });
  }

  /** «Llevar al campo»: the GPX door of `src/spots/gpx/index.ts`, unchanged. */
  async function toField() {
    setNotice(null);
    try {
      const track = await spotGpx.exportSpot(slug, {
        client,
        baseUrl: api,
        token: state.status === 'linked' ? state.token : null,
      });
      await spotGpx.openInMaps(track);
      setNotice(words.track.shared);
    } catch (failure) {
      if (failure instanceof NoTrackForSpot) setNotice(words.track.none);
      else if (failure instanceof SharingUnavailable) setNotice(words.track.unsupported);
      else setNotice(words.track.failed);
    }
  }

  /** Pull to refresh, handed to whichever frame the caller drew. */
  function refresh() {
    setRefreshing(true);
    void load().finally(() => setRefreshing(false));
  }

  if (missing) {
    return frame({
      offline: false,
      refreshing,
      onRefresh: refresh,
      children: (
        <>
          <PageHeader n={numeral(0)} kicker={words.kicker} title={words.notFound} />
        </>
      ),
    });
  }

  if (spot === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const photos: Photo[] = panel?.photos ?? [];
  const verdict = spot ? verdictOf(spot.difficulty, copy.spots) : null;
  const verification = spot ? verificationChip(spot.verification, copy.spots) : null;
  const zones = zonesOf(spot?.classification);
  const areas = protectedAreasOf(spot?.classification);
  const aerodrome = aerodromeOf(spot?.classification);
  const reasons = reasonsOf(spot?.classification);
  const height = judgedAtHeight(spot?.classification);
  const checkedOn = spot?.classified_at
    ? formatDate(dayOf(spot.classified_at) ?? '', locale)
    : null;
  const video = videoUrl(spot?.video_provider, spot?.video_id);
  const bars = distributionBars(spread);
  /** #221's frontier: the way out of «Sin comprobar», and never a refresh button. */
  const unchecked = canRecheck(spot?.difficulty);
  /** What this visit can see of a review. Never used to tell anybody it is not. */
  const review = reviewParts(comment, photoAdded);

  return frame({
    offline: offline && spot !== null,
    refreshing,
    onRefresh: refresh,
    children: (
      <>
        <PageHeader
          n={numeral(0)}
          // The coordinate as the kicker, which is where the web puts it: it is the
          // one fact somebody transcribes into ENAIRE before going.
          kicker={spot ? formatPoint(spot.lat, spot.lon) : words.kicker}
          title={spot?.name ?? words.kicker}
        />

        {error ? (
          <Notice
            tone="bad"
            kicker={copy.common.problem}
            title={error}
            actionLabel={words.retry}
            onAction={() => void load()}
          />
        ) : null}
        {offline && spot === null ? (
          <Notice
            tone="warn"
            kicker={copy.common.problem}
            title={copy.common.networkDown}
            actionLabel={words.retry}
            onAction={() => void load()}
          />
        ) : null}
        {notice ? <Notice tone="neutral" title={notice} /> : null}

        {spot ? (
          <>
            {/* The STACK of ways out, and it is a stack on purpose: `DESIGN.md`
              «Jerarquía de acciones» rule (d) — three actions scattered through the
              prose read as three sentences and none of the three is seen. The note
              about the editor used to sit BETWEEN two of them and now closes the
              group.

              None of these is the primary action, which is the web's own decision:
              what somebody does most on a spot is rate it and add a photograph, and
              both live in the sections that talk about them. What wave 69m changed
              is the LEVEL of the ones that were text: «cómo llegar» opens Maps and
              «editar» opens the studio in a browser, so both carry «↗»; «algo va
              mal» opens a form on this screen, so it is framed with «→». What stays
              quiet is only what rule (c) leaves there — and «retirar» keeps the
              per-row destructive, whose warning colour arrives on the PRESS so a
              sheet does not open with a red control on it. */}
            <View style={{ gap: space.sm, marginBottom: space.xl }}>
              <StudioButton
                label={words.howToGet}
                variant="row"
                glyph="out"
                onPress={() => void Linking.openURL(directionsUrl(spot.lat, spot.lon))}
              />
              {video ? (
                <StudioButton
                  label={words.video}
                  variant="row"
                  glyph="out"
                  onPress={() => void WebBrowser.openBrowserAsync(video)}
                />
              ) : null}
              {/* «Editar» goes to a SCREEN OF THIS APP since wave 71 and no
                longer to the browser. The hand-off was honest while there was
                nothing here to hand off to — eleven fields and seven controlled
                vocabularies are not the same gesture on a phone — but a person
                carrying an `aex_` credential and no web session could land on the
                studio's login, which is the hole `links.ts` records
                `studioSpotUrl` leaving over. So the glyph is `go` and not `out`:
                what it announces is where it lands. */}
              {spot.mine ? (
                <StudioButton
                  label={words.edit}
                  variant="row"
                  glyph="go"
                  onPress={() => router.push(`/studio/spots/${spot.slug}/editar`)}
                />
              ) : null}
              {reporting ? (
                <StudioButton
                  label={words.cancel}
                  variant="quiet"
                  style={{ alignSelf: 'flex-start' }}
                  onPress={() => setReporting(false)}
                />
              ) : (
                <StudioButton
                  label={words.report.open}
                  variant="outline"
                  glyph="go"
                  onPress={() => setReporting(true)}
                />
              )}
              {/* BLOQUEAR, beside «Algo va mal» and one level louder than it
                (App Review guideline 1.2). The two are siblings and the skin is
                what keeps them apart:

                - the REPORT is `outline` with «→» — it goes somewhere (a form on
                  this screen), it is reversible in the sense that nothing
                  happens until the studio works the queue, and rule (b) frames
                  every action that goes somewhere;
                - the BLOCK is `rowDanger`. It is more dangerous than a report in
                  the only sense this hierarchy measures — it takes effect on the
                  spot, with no queue and no review, and it removes a whole
                  person's work from this reader's product — so it wears the
                  destructive level. It is `rowDanger` and NOT `danger` because
                  `danger` is «truly destructive, the one presiding a section»
                  and this is one entry of a stack of five: `danger` here would
                  put a red control on a sheet that opens on somebody else's
                  photograph, which is the «red wall» `StudioButton`'s header
                  refuses. `rowDanger` rests as a row like every other and brings
                  the warning colour on the PRESS — the confirmation carries the
                  weight, exactly as `DESIGN.md` says for the studio's danger
                  zone. `row` would have been the report's own level for
                  something that is not undone by leaving the screen.

                No glyph: it opens nothing and goes nowhere, it asks in place.
                And it is not drawn on your own spot — `canBlockAuthor` says why
                a button whose only outcome is `block.yourself` is not a button. */}
              {canBlockAuthor(spot.mine) ? (
                blocking ? (
                  <View style={{ gap: space.xs }}>
                    {/* The «no» half takes the slot the opener was in — rule (c)
                      and rule (e): the second tap of somebody going fast lands
                      where the first one did, so what sits there has to be the
                      way out and the destructive one has to open where nothing
                      was. Same shape as a track's «Borrar». */}
                    <StudioButton
                      label={words.cancel}
                      variant="quiet"
                      style={{ alignSelf: 'flex-start' }}
                      onPress={() => setBlocking(false)}
                    />
                    <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                      {words.block.ask}
                    </Text>
                    <StudioButton
                      label={busy === 'block' ? words.block.blocking : words.block.confirm}
                      variant="danger"
                      busy={busy === 'block'}
                      onPress={() => void blockAuthor(spot.slug)}
                    />
                  </View>
                ) : (
                  <StudioButton
                    label={words.block.open}
                    variant="rowDanger"
                    onPress={() => setBlocking(true)}
                  />
                )
              ) : null}
              {spot.mine ? (
                withdrawing ? (
                  <StudioButton
                    label={words.cancel}
                    variant="quiet"
                    style={{ alignSelf: 'flex-start' }}
                    onPress={() => setWithdrawing(false)}
                  />
                ) : (
                  <StudioButton
                    label={words.removal.open}
                    variant="rowDanger"
                    onPress={() => setWithdrawing(true)}
                  />
                )
              ) : null}
              {spot.mine ? (
                <Text style={[type.caption, { color: colors.mutedForeground }]}>
                  {words.editNote}
                </Text>
              ) : null}
            </View>

            {/* ── 02 · withdrawing, with what goes in front of the button ──────── */}
            {spot.mine && withdrawing ? (
              <View style={{ marginBottom: space.xl }}>
                <SectionHeader n={numeral(1)} label={words.removal.kicker} />
                <Card>
                  <Bullet text={words.removal.cardGone} />
                  {photos.length > 0 ? (
                    <Bullet
                      text={
                        photos.length === 1
                          ? `${words.removal.photosOneBefore}${photos.length}${words.removal.photosOneAfter}`
                          : `${words.removal.photosManyBefore}${photos.length}${words.removal.photosManyAfter}`
                      }
                    />
                  ) : null}
                  {tracks.length > 0 ? (
                    <Bullet
                      text={
                        tracks.length === 1
                          ? `${words.removal.tracksOneBefore}${tracks.length}${words.removal.tracksOneAfter}`
                          : `${words.removal.tracksManyBefore}${tracks.length}${words.removal.tracksManyAfter}`
                      }
                    />
                  ) : null}
                  {reviewTotal > 0 ? (
                    <Bullet
                      text={
                        reviewTotal === 1
                          ? `${words.removal.ratingsOneBefore}${reviewTotal}${words.removal.ratingsOneAfter}`
                          : `${words.removal.ratingsManyBefore}${reviewTotal}${words.removal.ratingsManyAfter}`
                      }
                    />
                  ) : null}
                  {/* And what does NOT happen, which is as much part of the
                    decision: the ledger is history and is not rewritten. */}
                  <Text style={[type.caption, { color: colors.foreground, marginTop: space.sm }]}>
                    {`· ${words.removal.pointsStay}`}
                  </Text>
                  <View style={{ gap: space.sm, marginTop: space.lg }}>
                    <StudioButton
                      label={busy === 'delete' ? words.removal.deleting : words.removal.confirm}
                      variant="danger"
                      busy={busy === 'delete'}
                      onPress={() => void withdraw(spot.id)}
                    />
                    <StudioButton
                      label={words.cancel}
                      variant="quiet"
                      onPress={() => setWithdrawing(false)}
                      style={{ alignSelf: 'flex-start' }}
                    />
                  </View>
                </Card>
              </View>
            ) : null}

            {/* ── 03 · reporting, because we publish without reviewing ─────────── */}
            {reporting ? (
              <View style={{ marginBottom: space.xl }}>
                <SectionHeader n={numeral(2)} label={words.report.summary} />
                <Card>
                  <Kicker label={words.report.reasonLabel} />
                  <View style={{ marginTop: space.sm }}>
                    {REPORT_REASONS.map((value) => (
                      <Choice
                        key={value}
                        label={words.report.reasons[value] ?? value}
                        chosen={reason === value}
                        onPress={() => setReason(value)}
                      />
                    ))}
                  </View>
                  <Field
                    label={words.report.detailLabel}
                    value={detail}
                    onChangeText={setDetail}
                    placeholder={words.optional}
                    multiline
                    style={{ marginTop: space.lg }}
                  />
                  <StudioButton
                    label={busy === 'report' ? words.report.submitting : words.report.submit}
                    variant="outline"
                    busy={busy === 'report'}
                    onPress={() => void sendReport(spot.id)}
                    style={{ alignSelf: 'flex-start', marginTop: space.lg }}
                  />
                </Card>
              </View>
            ) : null}

            {/* ── 04 · the airspace, and it never grants permission ────────────── */}
            <View style={{ marginBottom: space.xl }}>
              <SectionHeader n={numeral(3)} label={words.airspace.label} />
              <Card>
                <View style={{ flexDirection: 'row', gap: space.sm, flexWrap: 'wrap' }}>
                  {verdict ? <Chip label={verdict.label} tone={VERDICT_TONE} /> : null}
                  {verification ? (
                    <Chip label={verification.label} tone={verification.tone} />
                  ) : null}
                </View>
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}
                >
                  {verdict?.hint}
                </Text>

                {reasons.length > 0 ? (
                  <View style={{ marginTop: space.md }}>
                    <Divider />
                    {reasons.map((line) => (
                      <Bullet key={line} text={line} />
                    ))}
                  </View>
                ) : null}

                {zones.length > 0 ? (
                  <View style={{ marginTop: space.md }}>
                    <Divider />
                    <Kicker label={words.airspace.zonesLabel} />
                    {zones.map((zone, index) => (
                      <Text
                        // A zone carries no id of its own — ENAIRE's `identifier` is
                        // absent on most of them — so the key is its name and its RANK
                        // in the answer, because two nameless zones over one point
                        // exist. The rule's own reason (reordering loses component
                        // state) does not apply: these are `Text` nodes with no state,
                        // and the whole list is re-derived from one payload at once.
                        // biome-ignore lint/suspicious/noArrayIndexKey: a zone's rank is its identity
                        key={`${zone.name}-${index}`}
                        style={[
                          type.monoSmall,
                          { color: colors.mutedForeground, marginTop: space.xs },
                        ]}
                      >
                        {zone.name || words.airspace.zoneUnnamed}
                        {zone.lower
                          ? `${words.airspace.zoneFloorBefore}${zone.lower}${
                              zone.lowerReference ? ` ${zone.lowerReference}` : ''
                            }`
                          : ''}
                        {/* «Checked and ruled out» is a FACT and not a gap, so it is
                          only printed for the explicit `false`. */}
                        {zone.appliesAtHeight === false ? words.airspace.zoneOutOfReach : ''}
                      </Text>
                    ))}
                  </View>
                ) : null}

                {areas.length > 0 ? (
                  <View style={{ marginTop: space.md }}>
                    <Divider />
                    <Kicker label={words.airspace.protectedLabel} />
                    {areas.map((name) => (
                      <Text
                        key={name}
                        style={[
                          type.caption,
                          { color: colors.mutedForeground, marginTop: space.xs },
                        ]}
                      >
                        {name}
                      </Text>
                    ))}
                  </View>
                ) : null}

                {aerodrome ? (
                  <View style={{ marginTop: space.md }}>
                    <Divider />
                    <Kicker label={words.airspace.aerodromeLabel} />
                    <Text
                      style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                    >
                      {aerodrome.name}
                      {aerodrome.km === null
                        ? ''
                        : ` · ${aerodrome.km.toFixed(1).replace('.', locale === 'es' ? ',' : '.')} ${copy.spots.kmShort}`}
                    </Text>
                  </View>
                ) : null}

                {/* The date is NOT a detail: a classification without it reads as a
                  present fact, and airspace changes. */}
                <View style={{ marginTop: space.md }}>
                  <Divider />
                  <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                    {checkedOn
                      ? `${words.airspace.checkedOnBefore}${checkedOn}${
                          height
                            ? `${words.airspace.heightBefore}${height}${words.airspace.heightAfter}`
                            : ''
                        }`
                      : words.airspace.notChecked}
                    {words.airspace.notLegalAdvice}
                  </Text>
                </View>

                {unchecked ? (
                  <View style={{ marginTop: space.md }}>
                    <Divider />
                    <StudioButton
                      label={
                        busy === 'recheck' ? words.airspace.rechecking : words.airspace.recheck
                      }
                      variant="outline"
                      busy={busy === 'recheck'}
                      onPress={() => void recheck(spot.id)}
                      style={{ alignSelf: 'flex-start' }}
                    />
                    <Text
                      style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}
                    >
                      {words.airspace.recheckNote}
                    </Text>
                  </View>
                ) : null}
              </Card>
            </View>

            {/* ── 05 · the card ───────────────────────────────────────────────── */}
            <View style={{ marginBottom: space.xl }}>
              <SectionHeader n={numeral(4)} label={words.data.label} />
              <Card>
                <Row
                  label={words.data.statusLabel}
                  value={
                    spot.verification === 'unverified' ? words.data.unverified : words.data.verified
                  }
                  mono={false}
                />
                <Row
                  label={words.data.ratingLabel}
                  value={
                    spot.rating_count > 0 &&
                    spot.rating_avg !== null &&
                    spot.rating_avg !== undefined
                      ? `${spot.rating_avg.toFixed(1)} / 5 · ${spot.rating_count}`
                      : words.data.ratingNone
                  }
                />
                <Row
                  label={words.data.uploadedBy}
                  value={spot.author ?? words.data.uploadedByUnknown}
                  mono={false}
                  last
                />
                {/* A link only when that person switched their page on. Whoever did
                  not still appears in the signature and cannot be followed. */}
                {spot.author_handle ? (
                  <StudioButton
                    label={words.data.profile}
                    variant="row"
                    glyph="out"
                    onPress={() =>
                      void WebBrowser.openBrowserAsync(
                        communityProfileUrl(spot.author_handle as string),
                      )
                    }
                    style={{ alignSelf: 'flex-start', marginTop: space.sm }}
                  />
                ) : null}
              </Card>

              {(
                [
                  ['drone_types', words.data.goodFor, panel?.drone_types, spot.drone_types],
                  ['environment', words.data.environment, panel?.environment, spot.environment],
                  ['obstacles', words.data.obstacles, panel?.obstacles, spot.obstacles],
                  ['cautions', words.data.cautions, panel?.cautions, spot.cautions],
                  ['best_time', words.data.bestTime, panel?.best_time, spot.best_time],
                ] as const
              )
                .map(([field, title, resolved, raw]) => ({
                  field,
                  title,
                  values: labelled(resolved as string[] | undefined, raw as string[]),
                }))
                .filter((block) => block.values.length > 0)
                .map((block) => (
                  <Card key={block.field} style={{ marginTop: space.sm }}>
                    <Kicker label={block.title} />
                    {block.values.map((value) => (
                      <Bullet key={value} text={value} />
                    ))}
                  </Card>
                ))}
            </View>

            {/* ── 06 · getting there ──────────────────────────────────────────── */}
            <View style={{ marginBottom: space.xl }}>
              <SectionHeader n={numeral(5)} label={words.access.label} />
              {spot.access_modes.length === 0 &&
              !spot.access_difficulty &&
              spot.access_minutes == null ? (
                <EmptyState title={words.access.empty} />
              ) : (
                <Card>
                  {spot.access_difficulty && words.access.scale[String(spot.access_difficulty)] ? (
                    <>
                      <Text style={[type.heading, { color: colors.foreground }]}>
                        {`${spot.access_difficulty} · ${words.access.scale[String(spot.access_difficulty)]?.name}`}
                      </Text>
                      <Text
                        style={[
                          type.caption,
                          { color: colors.mutedForeground, marginTop: space.xs },
                        ]}
                      >
                        {words.access.scale[String(spot.access_difficulty)]?.detail}
                      </Text>
                      <Divider />
                    </>
                  ) : null}
                  {spot.access_modes.length > 0 ? (
                    <Row
                      label={words.access.modesLabel}
                      value={labelled(panel?.access_modes, spot.access_modes).join(' · ')}
                      mono={false}
                    />
                  ) : null}
                  {spot.access_minutes !== null && spot.access_minutes !== undefined ? (
                    <Row
                      label={words.access.walkLabel}
                      value={
                        spot.access_minutes === 0
                          ? words.access.parkAtThePoint
                          : `${spot.access_minutes}${words.access.minutesAfter}`
                      }
                      mono={spot.access_minutes !== 0}
                      last={!spot.access_notes}
                    />
                  ) : null}
                  {spot.access_notes ? (
                    <Text
                      style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}
                    >
                      {spot.access_notes}
                    </Text>
                  ) : null}
                </Card>
              )}
            </View>

            {/* ── 07 · the photographs ────────────────────────────────────────── */}
            <View style={{ marginBottom: space.xl }}>
              <SectionHeader n={numeral(6)} label={words.photos.label} />
              {photos.length === 0 ? (
                <EmptyState title={words.photos.empty} />
              ) : (
                // Horizontal and not a grid: on 393 points a grid of thumbnails is
                // four pictures nobody can see. The FIRST is the cover, which is the
                // web's decision about which photograph is THE photograph.
                <ScrollView
                  horizontal
                  showsHorizontalScrollIndicator={false}
                  contentContainerStyle={{ gap: space.sm, paddingRight: space.lg }}
                >
                  {photos.map((photo, index) => (
                    <View key={photo.id} style={{ width: 260 }}>
                      <Image
                        source={{ uri: photoUrl(api, photo.id) }}
                        accessibilityLabel={
                          photo.caption ?? `${words.photos.altBefore}${spot.name}`
                        }
                        accessibilityIgnoresInvertColors
                        style={{
                          width: 260,
                          height: 195,
                          borderRadius: radius.lg,
                          borderWidth: border.regular,
                          borderColor: colors.border,
                          backgroundColor: colors.muted,
                        }}
                      />
                      <View
                        style={{
                          flexDirection: 'row',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: space.sm,
                          marginTop: space.xs,
                        }}
                      >
                        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                          {index === 0
                            ? words.photos.cover
                            : `${words.photos.numberBefore}${index + 1}`}
                        </Text>
                        {/* The confirmation is IN THE ROW and the destructive
                          button is NOT where the one just pressed was:
                          `DESIGN.md`, and the «Cancelar ocupa el sitio de la
                          papelera» lesson — the second tap of somebody in a hurry
                          lands where the first one did. So «Borrar» becomes
                          «Cancelar» in place, and «Sí, borrarla» opens underneath
                          the picture where nothing was. */}
                        {spot.mine ? (
                          confirmingPhoto === photo.id ? (
                            <StudioButton
                              label={words.cancel}
                              variant="quiet"
                              onPress={() => setConfirmingPhoto(null)}
                            />
                          ) : (
                            <StudioButton
                              label={words.photos.remove}
                              variant="rowDanger"
                              busy={busy === `photo:${photo.id}`}
                              onPress={() => setConfirmingPhoto(photo.id)}
                            />
                          )
                        ) : null}
                      </View>
                      {confirmingPhoto === photo.id ? (
                        <View style={{ marginTop: space.xs }}>
                          <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                            {actions.photoRemoveAsk}
                          </Text>
                          <StudioButton
                            label={actions.photoRemoveConfirm}
                            variant="danger"
                            busy={busy === `photo:${photo.id}`}
                            onPress={() => void removePhoto(photo.id)}
                            style={{ marginTop: space.xs }}
                          />
                        </View>
                      ) : null}
                    </View>
                  ))}
                </ScrollView>
              )}
              <View
                style={{
                  flexDirection: 'row',
                  gap: space.sm,
                  flexWrap: 'wrap',
                  marginTop: space.md,
                }}
              >
                <StudioButton
                  label={busy === 'photo' ? words.photos.uploading : words.photos.fromLibrary}
                  variant="outline"
                  busy={busy === 'photo'}
                  onPress={() => void addPhoto(spot.id, 'library', photos.length)}
                />
                <StudioButton
                  label={words.photos.fromCamera}
                  variant="outline"
                  disabled={busy === 'photo'}
                  onPress={() => void addPhoto(spot.id, 'camera', photos.length)}
                />
              </View>
              {/* How many still fit, and only once it is worth saying. Printed on
                every sheet it would be a counter nobody reads; printed at zero it
                is the reason the two buttons above are about to refuse. */}
              {photoSlotsLeft(photos.length) <= 2 ? (
                <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
                  {photoSlotsLeft(photos.length) === 0
                    ? `${actions.photosFullBefore}${MAX_PHOTOS_PER_SPOT}${actions.photosFullAfter}`
                    : photoSlotsLeft(photos.length) === 1
                      ? actions.photosLeftOne
                      : `${actions.photosLeftManyBefore}${photoSlotsLeft(photos.length)}${actions.photosLeftManyAfter}`}
                </Text>
              ) : null}
              <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {words.photos.hint}
              </Text>
            </View>

            {/* ── 08 · the approach route ─────────────────────────────────────── */}
            <View style={{ marginBottom: space.xl }}>
              <SectionHeader n={numeral(7)} label={words.track.label} />
              <Card>
                {tracks.length === 0 ? (
                  <Text style={[type.caption, { color: colors.mutedForeground }]}>
                    {words.track.empty}
                  </Text>
                ) : (
                  tracks.map((track, index) => (
                    <View key={track.id} style={{ marginTop: index === 0 ? 0 : space.md }}>
                      <Text style={[type.body, { color: colors.foreground }]}>{track.name}</Text>
                      <Text
                        style={[
                          type.monoSmall,
                          { color: colors.mutedForeground, marginTop: space.xs },
                        ]}
                      >
                        {[
                          track.distance_m === null
                            ? null
                            : track.distance_m >= 1000
                              ? `${(track.distance_m / 1000).toFixed(1)} ${copy.spots.kmShort}`
                              : `${formatCount(track.distance_m, locale)} ${copy.common.metresShort}`,
                          track.point_count === null
                            ? null
                            : `${formatCount(track.point_count, locale)}${words.track.pointsAfter}`,
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </Text>
                      {/* `mine` travels on a track — unlike a photograph — so this
                        button is only drawn where it can work. */}
                      {track.mine ? (
                        confirmingTrack === track.id ? (
                          <View style={{ marginTop: space.xs, gap: space.xs }}>
                            {/* Same shape as the photo above: «Borrar» becomes
                              «Cancelar» in its own slot and the destructive
                              button opens where nothing was. */}
                            <StudioButton
                              label={words.cancel}
                              variant="quiet"
                              onPress={() => setConfirmingTrack(null)}
                              style={{ alignSelf: 'flex-start' }}
                            />
                            <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                              {actions.trackRemoveAsk}
                            </Text>
                            <StudioButton
                              label={actions.trackRemoveConfirm}
                              variant="danger"
                              busy={busy === `track:${track.id}`}
                              onPress={() => void removeTrack(track.id)}
                            />
                          </View>
                        ) : (
                          <StudioButton
                            label={words.track.remove}
                            variant="rowDanger"
                            busy={busy === `track:${track.id}`}
                            onPress={() => setConfirmingTrack(track.id)}
                            style={{ alignSelf: 'flex-start', marginTop: space.xs }}
                          />
                        )
                      ) : null}
                    </View>
                  ))
                )}
                <View style={{ gap: space.sm, marginTop: space.lg }}>
                  {/* The FIRST of the two ways a route gets here, and the reason
                    this app exists for the owner: «para el GPX ya tenemos app
                    móvil». The file picker stays underneath as the second — a
                    walk somebody already recorded on a watch is still a walk. */}
                  <StudioButton
                    label={words.track.record}
                    onPress={() => router.push(`/studio/spots/${slug}/grabar`)}
                  />
                  <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                    {words.track.recordHint}
                  </Text>
                  {/* The share sheet hands over a file, which is a `↓` and not
                      a `→`: what happens next is not navigation. The same action
                      on `spots/index.tsx` already said so; this one did not. */}
                  <StudioButton
                    label={words.track.toField}
                    variant="row"
                    glyph="down"
                    onPress={() => void toField()}
                  />
                  <StudioButton
                    label={busy === 'track' ? words.track.uploading : words.track.upload}
                    variant="outline"
                    busy={busy === 'track'}
                    onPress={() => void addTrack(spot.id)}
                    style={{ alignSelf: 'flex-start' }}
                  />
                </View>
                <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
                  {words.track.uploadHint}
                </Text>
              </Card>
            </View>

            {/* ── 09 · the place, in its author's words ───────────────────────── */}
            {spot.description || spot.notes ? (
              <View style={{ marginBottom: space.xl }}>
                <SectionHeader n={numeral(8)} label={words.placeLabel} />
                {spot.description ? (
                  <Text style={[type.body, { color: colors.mutedForeground }]}>
                    {spot.description}
                  </Text>
                ) : null}
                {spot.notes ? (
                  <Text
                    style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}
                  >
                    {spot.notes}
                  </Text>
                ) : null}
              </View>
            ) : null}

            {/* ── 10 · your review ────────────────────────────────────────────── */}
            <View style={{ marginBottom: space.xl }}>
              <SectionHeader
                n={numeral(9)}
                label={spot.mine ? words.rating.mineLabel : words.rating.label}
              />
              {spot.mine ? (
                // A rule that is not explained reads as a bug: before the web said
                // this, whoever looked at their own spot saw nothing where others
                // see a form and concluded the feature did not exist.
                <Card>
                  <Text style={[type.caption, { color: colors.mutedForeground }]}>
                    {words.rating.mineNotice}
                  </Text>
                </Card>
              ) : (
                <Card>
                  <Kicker label={words.rating.howWas} />
                  <View style={{ marginTop: space.sm }}>
                    {[5, 4, 3, 2, 1].map((value) => (
                      <Choice
                        key={value}
                        label={words.rating.options[String(value)] ?? String(value)}
                        chosen={score === value}
                        onPress={() => setScore(value)}
                      />
                    ))}
                  </View>
                  <Field
                    label={words.rating.whenLabel}
                    value={flewOn}
                    onChangeText={(value) => {
                      setFlewOn(value);
                      setFlewOnError(null);
                    }}
                    // Typed, because there is no date picker in this app: the reason
                    // is in `src/spots/sheet.ts::isFlewOn`, together with the check.
                    mono
                    autoCapitalize="none"
                    autoCorrect={false}
                    placeholder={words.rating.whenPlaceholder}
                    hint={words.rating.whenHint}
                    error={flewOnError}
                    style={{ marginTop: space.lg }}
                  />
                  <Field
                    label={words.rating.commentLabel}
                    value={comment}
                    onChangeText={setComment}
                    placeholder={words.optional}
                    multiline
                    style={{ marginTop: space.lg }}
                  />
                  {/* WHAT COMPLETES A REVIEW, and never what it pays. #77 took
                    the price off the gesture precisely because pricing a star
                    made it the best-paid minute in the product; a sentence here
                    that said «+5 puntos» would put the defect back. So it names
                    the two halves — a comment and a photograph of yours of this
                    place — as what tells somebody who went from somebody who
                    scrolled past.

                    It is an INVITATION and not a verdict: `PhotoOut` carries no
                    `mine`, so a photograph uploaded on an earlier visit cannot be
                    seen from here, and telling that person their review is
                    incomplete would be this screen guessing about their account.
                    It is only withdrawn once both halves are visible from THIS
                    visit — see `src/spots/actions::reviewParts`. */}
                  {review.complete ? null : (
                    <Text
                      style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.lg }]}
                    >
                      {actions.reviewNeedsBoth}
                    </Text>
                  )}
                  <StudioButton
                    label={busy === 'rate' ? words.rating.submitting : words.rating.submit}
                    busy={busy === 'rate'}
                    disabled={score === null}
                    onPress={() => void publishReview(spot.id)}
                    style={{ marginTop: space.lg }}
                  />
                </Card>
              )}
            </View>

            {/* ── 11 · what people who have flown there say ───────────────────── */}
            <View>
              <SectionHeader n={numeral(10)} label={words.reviews.label} />
              {reviewTotal === 0 ? (
                // Honest empty state: there is none, and it says so. No decorative
                // stars, which would be showing a score where there is not one.
                <Card>
                  <Text style={[type.caption, { color: colors.mutedForeground }]}>
                    {words.reviews.empty}
                    {spot.mine ? '' : words.reviews.emptyInvite}
                  </Text>
                </Card>
              ) : (
                <>
                  <Card>
                    <Text style={[type.display, { color: colors.foreground }]}>
                      {reviewAverage === null ? '—' : reviewAverage.toFixed(1)}
                    </Text>
                    <Text
                      style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.xs }]}
                    >
                      {`${words.reviews.averageBefore}${reviewTotal}${
                        reviewTotal === 1
                          ? words.reviews.averageOneAfter
                          : words.reviews.averageManyAfter
                      }`}
                    </Text>
                    <View style={{ marginTop: space.md, gap: space.xs }}>
                      {bars.map((bar) => (
                        <View
                          key={bar.stars}
                          style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}
                        >
                          <Text
                            style={[type.monoSmall, { color: colors.mutedForeground, width: 28 }]}
                          >
                            {`${bar.stars}★`}
                          </Text>
                          {/* The bar is normalised by the TALLEST bucket and not by
                            the total: `distributionBars` says why. */}
                          <View
                            style={{
                              flex: 1,
                              height: 6,
                              borderRadius: radius.sm,
                              backgroundColor: colors.muted,
                              overflow: 'hidden',
                            }}
                          >
                            <View
                              style={{
                                width: `${bar.ratio * 100}%`,
                                height: '100%',
                                backgroundColor: colors.mutedForeground,
                              }}
                            />
                          </View>
                          <Text
                            style={[
                              type.monoSmall,
                              { color: colors.mutedForeground, width: 24, textAlign: 'right' },
                            ]}
                          >
                            {bar.count}
                          </Text>
                        </View>
                      ))}
                    </View>
                  </Card>

                  {reviews.map((review) => (
                    <ReviewCard key={review.id} review={review} />
                  ))}

                  {reviews.length < reviewTotal ? (
                    <StudioButton
                      label={moreReviews ? words.reviews.loading : words.reviews.more}
                      variant="outline"
                      busy={moreReviews}
                      onPress={() => void readMore(spot.id)}
                      style={{ alignSelf: 'flex-start', marginTop: space.md }}
                    />
                  ) : null}
                  <Text
                    style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}
                  >
                    {`${words.reviews.rangeBefore}${reviews.length}${words.reviews.rangeOf}${reviewTotal}`}
                  </Text>
                </>
              )}
            </View>
          </>
        ) : null}
      </>
    ),
  });
}

/** A `·` line, which is how the studio writes a list inside a card. */
function Bullet({ text }: { text: string }) {
  const { colors, space, type } = useTheme();
  return (
    <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
      {`· ${text}`}
    </Text>
  );
}

/**
 * One option of a controlled list, marked by INK and WEIGHT and never by colour
 * alone — `sucesos/nuevo.tsx`'s row, which is `TabBar`'s rule for the active tab.
 * There is no `<select>` on this platform and a picker is a native module; six
 * reasons and five rungs read fine as rows, and the chosen one stays on screen
 * while the box underneath is being typed into.
 */
function Choice({
  label,
  chosen,
  onPress,
}: {
  label: string;
  chosen: boolean;
  onPress: () => void;
}) {
  const { colors, font, space, type } = useTheme();
  return (
    <Card
      onPress={onPress}
      accessibilityLabel={label}
      accessibilityState={{ selected: chosen }}
      style={{ marginBottom: space.xs, paddingVertical: space.md }}
    >
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
        <Text style={[type.mono, { color: chosen ? colors.foreground : colors.mutedForeground }]}>
          {chosen ? '×' : '·'}
        </Text>
        <Text
          style={[
            type.body,
            chosen ? { fontFamily: font.monoStrong } : null,
            { color: chosen ? colors.foreground : colors.mutedForeground, flexShrink: 1 },
          ]}
        >
          {label}
        </Text>
      </View>
    </Card>
  );
}

/**
 * ONE REVIEW. Top level for the reason `SpotCard` is: a component declared inside
 * another is a new type on every render.
 *
 * `author_name` at `null` is NOT missing data — it is somebody with their public
 * page off — so it paints «Anónimo» and offers nothing to follow. The API sends
 * nobody's `user_id`, so there is no way to undo that decision here, not even by
 * accident.
 */
function ReviewCard({ review }: { review: Review }) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.spotSheet;
  const flew = dayOf(review.flew_on);
  const published = dayOf(review.created_at);

  return (
    <Card style={{ marginTop: space.sm }}>
      <View
        style={{
          flexDirection: 'row',
          justifyContent: 'space-between',
          alignItems: 'baseline',
          gap: space.sm,
        }}
      >
        <Text
          style={[type.mono, { color: colors.foreground }]}
          // The stars are a DRAWING; what a screen reader hears is the number.
          accessibilityLabel={`${review.rating}${words.reviews.outOfFive}`}
        >
          {stars(review.rating)}
        </Text>
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
          {/* Published, not flown: two different dates, and confusing them ages a
              place that has not changed. */}
          {published ? formatDate(published, locale) : ''}
          {flew ? `${words.reviews.flewOnBefore}${formatDate(flew, locale)}` : ''}
        </Text>
      </View>
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
        {review.comment ?? words.reviews.noComment}
      </Text>
      <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.md }]}>
        {review.author_name ?? words.reviews.anonymous}
        {review.mine ? words.reviews.mine : ''}
      </Text>
    </Card>
  );
}
