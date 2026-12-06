// SPDX-License-Identifier: AGPL-3.0-or-later
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Text, View } from 'react-native';
import { refusalText } from '@/api/client';
import { formatCount, formatDate, formatMetres } from '@/format';
import type { SpotRecorderMessages } from '@/i18n/messages';
import { useSession } from '@/session/SessionProvider';
import { type RecordedTrackOut, uploadWalk } from '@/spots/recorder/api';
import {
  ageOf,
  canUpload,
  currentAccuracyM,
  elapsedMs,
  type Found,
  formatElapsed,
  foundWalk,
  idleMs,
  isStale,
  pauseWalk,
  recovered,
  resumeWalk,
  startWalk,
  stopWalk,
  toBody,
  type Walk,
  walkDistanceM,
} from '@/spots/recorder/model';
import {
  askToRecord,
  beginUpdates,
  endUpdates,
  forgetWalk,
  onWalk,
  saveWalk,
  storedWalk,
} from '@/spots/recorder/session';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Field,
  Loading,
  Notice,
  PageHeader,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * GRABAR LA RUTA A PIE A UN SPOT.
 *
 * The owner's sentence, and the whole reason this screen exists: «para el GPX ya
 * tenemos app móvil, no necesitamos recomendar apps de terceros». Until today the
 * only way an approach reached a spot was a file recorded somewhere else and
 * picked out of the phone's documents — so the copy had to send people to
 * somebody else's app to produce the thing this product asks them for.
 *
 * The person walks from the car to the point with the phone in a pocket. The app
 * files a fix every three metres, survives the screen locking and the app being
 * backgrounded, and at «Parar» offers to upload the walk as that spot's track.
 * **The GPX is still composed by the API** — `src/spots/gpx/index.ts`'s rule is
 * untouched and `src/spots/recorder/model.ts` says why.
 *
 * ## The four states this screen can be in, and none of them is a dialog
 *
 * - **Nothing recorded.** One action: «Empezar a grabar».
 * - **Walking.** The three figures in mono, the accuracy of the last fix, and
 *   pause / stop.
 * - **Stopped.** The name, the preview and «Subir». The walk is still on disk, so
 *   leaving the screen here loses nothing.
 * - **A walk found on disk.** The app died mid-walk. It comes back PAUSED — see
 *   `model.ts::recovered`, which refuses to bill the hours the phone was off as
 *   walking — and the three ways out are offered without one of them being taken.
 *
 * ## What the numbers here are, and are not
 *
 * They are the phone's own preview. The API recomputes distance over the points
 * it keeps — it drops the ones whose accuracy is not good enough and says how
 * many — so the figure on the sheet afterwards may be shorter than the one here,
 * and that is the API being the one authority rather than a disagreement. What is
 * printed after the upload is what it reported.
 *
 * ## Never a sentence of permission
 *
 * The background grant is described by what withholding it COSTS: «la grabación
 * se para al apagar la pantalla». It is never described as something the person
 * has to give, and the recorder works without it.
 */
export default function SpotWalkRecorderScreen() {
  const { account, accountFailure, client, copy, locale, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();
  const params = useLocalSearchParams<{ slug?: string }>();
  const slug = params.slug ?? '';
  const words = copy.spotRecorder;

  const [spot, setSpot] = useState<{ id: string; name: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [walk, setWalk] = useState<Walk | null>(null);
  /**
   * The walk the last run left on disk, as it was found and not yet judged.
   *
   * What it IS for this screen is DERIVED (`found`): whose it is, and whether it
   * is for this spot, can change after the first paint — `/v1/me` arrives — so the
   * verdict is recomputed and the disk is read once.
   */
  const [disk, setDisk] = useState<Walk | null>(null);
  const [diskRead, setDiskRead] = useState(false);
  /** Whether the other spot can be opened by THIS account. `null` until asked. */
  const [reachable, setReachable] = useState<boolean | null>(null);
  /** The row-style confirmation of discarding the stuck walk is open. */
  const [asking, setAsking] = useState(false);
  /** How long the adopted walk had been idle, when it is old enough to say so. */
  const [staleMs, setStaleMs] = useState<number | null>(null);
  const [resumedWalk, setResumedWalk] = useState(false);
  const [background, setBackground] = useState<boolean | null>(null);
  const [denied, setDenied] = useState(false);
  const [trackName, setTrackName] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** The upload failed with no line. The walk stays, and so does «Reintentar». */
  const [waiting, setWaiting] = useState(false);
  /**
   * The recording itself was refused, so sending it again cannot work.
   *
   * Holds the `recorded_track.*` key rather than a boolean, because what it is
   * for is being able to say WHICH refusal closed the door — see `send`.
   */
  const [refused, setRefused] = useState<string | null>(null);
  const [done, setDone] = useState<RecordedTrackOut | null>(null);
  /**
   * The second that is being painted.
   *
   * The elapsed time is not derived from the points — standing still stops the
   * fixes and does not stop the clock — so something has to ask for a repaint
   * once a second while the recording runs. It is a counter and not the time
   * itself: the time is computed by the model from the walk, which is the only
   * value that survives the app being killed.
   */
  const [second, setSecond] = useState(0);

  /** The spot, for its uuid — the route is keyed by it — and for its name. */
  useEffect(() => {
    if (!slug) return;
    let alive = true;
    void (async () => {
      try {
        const answer = await client.GET('/v1/spots/{slug}', { params: { path: { slug } } });
        if (!alive) return;
        if (answer.error || !answer.data) {
          setError(refusalText(answer.error, words.failed));
          return;
        }
        setSpot({ id: answer.data.id, name: answer.data.name });
      } catch {
        if (alive) setError(copy.common.networkDown);
      }
    })();
    return () => {
      alive = false;
    };
  }, [client, copy.common.networkDown, slug, words.failed]);

  /** Whatever the last run left behind, read once. */
  useEffect(() => {
    let alive = true;
    void (async () => {
      const stored = await storedWalk();
      if (!alive) return;
      setDisk(stored);
      setDiskRead(true);
    })();
    return () => {
      alive = false;
    };
  }, []);

  /**
   * WHOSE the walk on disk is, and what it is for this screen.
   *
   * The credential id is in the keychain, so it answers offline and at once; the
   * person (`account.user_id`) is what recognises the same account after a
   * re-link, and may still be on its way. See `model.ts::ownership`.
   */
  const tokenId = state.status === 'linked' ? state.tokenId : null;
  const userId = account?.user_id ?? null;
  const tenantId = account?.tenant_id ?? null;
  const settled = account !== null || accountFailure !== null;
  const found = useMemo(
    () => foundWalk(disk, slug, { userId, tenantId, tokenId, settled }),
    [disk, slug, userId, tenantId, tokenId, settled],
  );
  const blocked = found.kind === 'elsewhere' || found.kind === 'foreign';
  const blockedNow = useRef(blocked);
  blockedNow.current = blocked;

  /** A walk that is yours and for this spot is taken up — paused, never running. */
  useEffect(() => {
    if (found.kind !== 'mine' || !disk) return;
    const safe = recovered(disk);
    const at = new Date().toISOString();
    setWalk(safe);
    setResumedWalk(safe.points.length > 0);
    setStaleMs(isStale(safe, at) ? idleMs(safe, at) : null);
    if (safe.status === 'stopped') setTrackName(defaultName(safe, locale, words));
    setDisk(null);
  }, [disk, found.kind, locale, words]);

  /** Can the spot the stuck walk belongs to be opened from here? */
  useEffect(() => {
    if (found.kind !== 'elsewhere' || !disk) {
      setReachable(null);
      return;
    }
    let alive = true;
    void (async () => {
      try {
        const answer = await client.GET('/v1/spots/{slug}', {
          params: { path: { slug: disk.spotSlug } },
        });
        if (alive) setReachable(Boolean(answer.data) && !answer.error);
      } catch {
        if (alive) setReachable(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [client, disk, found.kind]);

  /**
   * Every fix, as the task files it. There may be none while the screen is gone.
   *
   * Only this spot's, and never while a stuck walk is on the screen: that walk is
   * somebody else's or another spot's, and a fix filed into it must not be
   * adopted as the walk in front of the person.
   */
  useEffect(
    () =>
      onWalk((next) => {
        if (next.spotSlug !== slug || blockedNow.current) return;
        setWalk(next);
      }),
    [slug],
  );

  useEffect(() => {
    if (walk?.status !== 'recording') return;
    const timer = setInterval(() => setSecond((value) => value + 1), 1000);
    return () => clearInterval(timer);
  }, [walk?.status]);

  /**
   * The radio is stopped when the screen goes, and the walk is NOT.
   *
   * Leaving this screen mid-walk is not a decision to stop recording — somebody
   * checks the airspace and comes back — so what is torn down here is only the
   * subscription. The task keeps filing and the walk keeps being written; that
   * is the whole point of it living on disk instead of in this component.
   */
  const persist = useCallback(async (next: Walk) => {
    setWalk(next);
    await saveWalk(next);
  }, []);

  /**
   * The instant the elapsed figure is measured against.
   *
   * `second` is the ONLY dependency and it is not read inside: the ticker exists
   * to make this value stale once a second, which is what a running clock is.
   *
   * It lives HERE, above the two early returns, and not beside the figure it
   * feeds — a hook after a conditional `return` is a hook that some renders run
   * and others do not, which React refuses with «rendered more hooks than during
   * the previous render». Found by rendering the screen while it was still
   * loading the spot.
   */
  // biome-ignore lint/correctness/useExhaustiveDependencies: `second` is the tick, on purpose.
  const now = useMemo(() => new Date().toISOString(), [second]);

  async function begin() {
    if (!spot) return;
    setNotice(null);
    setBusy(true);
    try {
      const granted = await askToRecord();
      setDenied(!granted.foreground);
      if (!granted.foreground) return;
      setBackground(granted.background);
      const fresh = startWalk({
        spotId: spot.id,
        spotSlug: slug,
        spotName: spot.name,
        at: new Date().toISOString(),
        // Who pressed «Empezar»: the walk is that account's, see `WalkOwner`.
        owner: { userId, tenantId, tokenId },
      });
      await persist(fresh);
      setResumedWalk(false);
      await beginUpdates(
        { notificationTitle: words.serviceTitle, notificationBody: words.serviceBody },
        granted.background,
      );
    } catch {
      setNotice(words.radioFailed);
    } finally {
      setBusy(false);
    }
  }

  async function pause() {
    if (!walk) return;
    await endUpdates();
    await persist(pauseWalk(walk, new Date().toISOString()));
  }

  async function resume() {
    if (!walk || !spot) return;
    setNotice(null);
    setBusy(true);
    try {
      const granted = await askToRecord();
      setDenied(!granted.foreground);
      if (!granted.foreground) return;
      setBackground(granted.background);
      await persist(resumeWalk(walk, new Date().toISOString()));
      await beginUpdates(
        { notificationTitle: words.serviceTitle, notificationBody: words.serviceBody },
        granted.background,
      );
    } catch {
      setNotice(words.radioFailed);
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    if (!walk) return;
    await endUpdates();
    const stopped = stopWalk(walk, new Date().toISOString());
    await persist(stopped);
    setResumedWalk(false);
    setTrackName(defaultName(stopped, locale, words));
  }

  async function discard() {
    await endUpdates();
    await forgetWalk();
    setWalk(null);
    setResumedWalk(false);
    setWaiting(false);
    setRefused(null);
    setStaleMs(null);
    setNotice(words.discarded);
  }

  /**
   * Throw away the walk that is blocking this screen, IN PLACE.
   *
   * Nothing is navigated: the person came to record THIS spot, and the way out of
   * a stuck walk that cost them the screen is not a trip to somewhere else. The
   * radio is stopped first because a walk that was left recording may still own
   * it. Afterwards `found` is `none` and the ordinary recorder is what renders.
   */
  async function discardStuck() {
    await endUpdates();
    await forgetWalk();
    setDisk(null);
    setAsking(false);
    setNotice(words.discarded);
  }

  async function send() {
    if (!walk || !spot) return;
    const body = toBody(walk, trackName);
    if (!body) {
      setNotice(words.tooFewPoints);
      return;
    }
    setBusy(true);
    setNotice(null);
    setRefused(null);
    const answer = await uploadWalk(client, spot.id, body, words.uploadFailed);
    setBusy(false);
    if (!answer.ok) {
      // The walk is NOT thrown away in any branch, and that is not what changes
      // here: on the other side is somebody who has just walked in from the car.
      //
      // **What changes is whether «Reintentar» is offered, and the answer comes
      // from the KEY and never from `detail`.** A dead line is worth another try
      // by definition — the body is fine and the walk is on disk. Every
      // `recorded_track.*` refusal is about the RECORDING: too few points, a
      // clock that runs backwards, impossible coordinates, more than a day,
      // never a GPS lock, nothing left after the accuracy drop, legs out of
      // order. Sending the identical body again cannot change any of them, so a
      // retry button there is a button that produces the same sentence for as
      // long as somebody keeps pressing it — which reads as a broken product
      // rather than as a refused recording. The two ways out stay on screen:
      // «Descartar» and going back.
      //
      // A refusal with NO key (a 404 on a spot that went away, a 402, anything
      // the API answers without one) keeps the old behaviour and is retriable:
      // this branch only closes the door on what it can name.
      const recordingRefused = (answer.code ?? '').startsWith('recorded_track.');
      setWaiting(answer.offline);
      setRefused(recordingRefused ? answer.code : null);
      setNotice(answer.offline ? copy.common.networkDown : answer.detail);
      return;
    }
    // It is on the server now, so the copy on the phone is the one that can go
    // stale. `forgetWalk` before anything else for that reason.
    await forgetWalk();
    setWaiting(false);
    setWalk(null);
    setDone(answer.data);
    setNotice(words.uploaded);
  }

  if (error) {
    return (
      <Screen header={<StudioHeader studio={state.status === 'linked' ? state.studio : null} />}>
        <PageHeader n="01" kicker={words.kicker} title={words.title} />
        <Notice tone="bad" kicker={copy.common.problem} title={error} />
      </Screen>
    );
  }

  if (!spot || !diskRead || found.kind === 'pending')
    return <Loading label={copy.common.loading} />;

  const running = walk?.status === 'recording';
  const paused = walk?.status === 'paused';
  const stopped = walk?.status === 'stopped';
  const accuracy = walk ? currentAccuracyM(walk) : null;

  return (
    <Screen header={<StudioHeader studio={state.status === 'linked' ? state.studio : null} />}>
      <PageHeader n="01" kicker={words.kicker} title={spot?.name ?? words.title} />

      {notice ? <Notice tone="neutral" title={notice} /> : null}
      {denied ? <Notice tone="warn" title={words.permissionDenied} /> : null}
      {background === false && !denied ? (
        <Notice tone="warn" kicker={words.foregroundOnlyKicker} title={words.foregroundOnly} />
      ) : null}
      {waiting ? <Notice tone="warn" kicker={words.pendingKicker} title={words.pending} /> : null}
      {resumedWalk ? (
        <Notice
          tone={staleMs === null ? 'info' : 'warn'}
          kicker={
            staleMs === null
              ? words.resumedKicker
              : words.staleKicker.replace('{age}', ageText(staleMs, words))
          }
          title={words.resumedTitle}
          description={staleMs === null ? words.resumedBody : words.staleBody}
        />
      ) : null}
      {disk && (found.kind === 'elsewhere' || found.kind === 'foreign') ? (
        <StuckWalk
          walk={disk}
          found={found}
          reachable={reachable}
          asking={asking}
          onAsk={() => setAsking(true)}
          onKeep={() => setAsking(false)}
          onDiscard={() => void discardStuck()}
          onGo={() => router.replace(`/studio/spots/${disk.spotSlug}/grabar`)}
        />
      ) : null}

      {/* ── 02 · what has been walked ────────────────────────────────────── */}
      {!blocked ? (
        <View style={{ marginBottom: space.xl }}>
          <SectionHeader n="02" label={words.liveLabel} />
          <Card>
            <View style={{ flexDirection: 'row', gap: space.lg }}>
              <Figure
                label={words.elapsed}
                value={formatElapsed(walk ? elapsedMs(walk, now) : 0)}
              />
              <Figure
                label={words.distance}
                value={formatMetres(
                  Math.round(walk ? walkDistanceM(walk) : 0),
                  locale,
                  copy.common.metresShort,
                )}
              />
              <Figure label={words.points} value={formatCount(walk?.points.length ?? 0, locale)} />
            </View>
            <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.lg }]}>
              {`${words.accuracy} · ${
                accuracy === null
                  ? words.accuracyWaiting
                  : formatMetres(Math.round(accuracy), locale, copy.common.metresShort)
              }`}
            </Text>
            {running && walk?.points.length === 0 ? (
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {words.waiting}
              </Text>
            ) : null}

            <View style={{ gap: space.sm, marginTop: space.lg }}>
              {!walk ? (
                <StudioButton label={words.start} busy={busy} onPress={() => void begin()} />
              ) : null}
              {running ? (
                <StudioButton label={words.pause} variant="outline" onPress={() => void pause()} />
              ) : null}
              {paused ? (
                <StudioButton label={words.resume} busy={busy} onPress={() => void resume()} />
              ) : null}
              {running || paused ? (
                <StudioButton label={words.stop} variant="outline" onPress={() => void stop()} />
              ) : null}
              {walk ? (
                <StudioButton
                  label={words.discard}
                  variant="quiet"
                  onPress={() => void discard()}
                  style={{ alignSelf: 'flex-start' }}
                />
              ) : null}
            </View>
          </Card>
        </View>
      ) : null}

      {/* ── 03 · sending it ──────────────────────────────────────────────── */}
      {stopped && walk ? (
        <View style={{ marginBottom: space.xl }}>
          <SectionHeader n="03" label={words.reviewLabel} />
          <Card>
            <Field
              label={words.nameLabel}
              value={trackName}
              onChangeText={setTrackName}
              autoCapitalize="sentences"
            />
            {/*
              «Reintentar» is the label ONLY when there is a line to wait for.
              A recording the API refused keeps saying «Subir» and is disabled:
              relabelling it would invite the one press that cannot work, and the
              refusal itself is already on screen above. See `send`.
            */}
            <StudioButton
              label={busy ? words.uploading : waiting ? words.retry : words.upload}
              busy={busy}
              disabled={!canUpload(walk) || refused !== null}
              onPress={() => void send()}
              style={{ marginTop: space.lg }}
            />
            {!canUpload(walk) ? (
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {words.tooFewPoints}
              </Text>
            ) : null}
          </Card>
        </View>
      ) : null}

      {/* ── 04 · what the API did with it, in its own figures ────────────── */}
      {done ? (
        <View style={{ marginBottom: space.xl }}>
          <Card>
            <Text style={[type.mono, { color: colors.foreground }]}>
              {[
                done.distance_m === null
                  ? null
                  : formatMetres(Math.round(done.distance_m), locale, copy.common.metresShort),
                done.point_count === null
                  ? null
                  : `${formatCount(done.point_count, locale)}${copy.spotSheet.track.pointsAfter}`,
              ]
                .filter(Boolean)
                .join(' · ')}
            </Text>
            {done.decimated ? (
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {words.decimated}
              </Text>
            ) : null}
            {done.dropped_low_accuracy > 0 ? (
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {`${words.droppedBefore}${formatCount(done.dropped_low_accuracy, locale)}${words.droppedAfter}`}
              </Text>
            ) : null}
            {/* The walk is uploaded; what is left is a way back, and a way back is not
              the verb this screen exists for. Rule (a), and rule (e): the fill
              that stood here a moment ago was «Subir». */}
            <StudioButton
              variant="outline"
              glyph="back"
              label={words.back}
              onPress={() => router.back()}
              style={{ marginTop: space.lg }}
            />
          </Card>
        </View>
      ) : null}
    </Screen>
  );
}

/**
 * ONE of the three figures. Top level, for the reason every card in this app is:
 * a component declared inside another is a new type on every render.
 *
 * Mono and large, which is the register the marca reserves for «lo que un
 * operador transcribe» — and here it is read at arm's length, walking.
 */
function Figure({ label, value }: { label: string; value: string }) {
  const { colors, space, type } = useTheme();
  return (
    <View style={{ flex: 1 }}>
      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{label}</Text>
      <Text
        style={[
          type.mono,
          { color: colors.foreground, fontSize: 22, lineHeight: 26, marginTop: space.xs },
        ]}
      >
        {value}
      </Text>
    </View>
  );
}

/**
 * «Ruta a pie · 10 sept 2026», out of the walk's own day.
 *
 * The day is the walk's and not today's: a recording that survived the night is
 * named after the walk and not after the morning somebody got round to sending
 * it. `formatDate` takes a date and `startedAt` is an instant, so the tail is cut
 * here — the same cut `sheet.ts::dayOf` makes, and for the same reason.
 */
function defaultName(
  walk: Walk,
  locale: Parameters<typeof formatDate>[1],
  words: { defaultNameBefore: string },
): string {
  return `${words.defaultNameBefore}${formatDate(walk.startedAt.slice(0, 10), locale)}`;
}

/** «hace 3 h», «hace 1 día», «hace 6 días» — from the catalogue, never composed here. */
function ageText(ms: number, words: SpotRecorderMessages): string {
  const { unit, n } = ageOf(ms);
  const template =
    unit === 'hours' ? words.ageHours : unit === 'day' ? words.ageDay : words.ageDays;
  return template.replace('{n}', String(n));
}

/**
 * A WALK ON DISK THAT THIS SCREEN WILL NOT TAKE UP, and the way out of it.
 *
 * It used to be a notice and nothing else («termínala o descártala desde la
 * ficha de ese spot») — and the ficha has no such button, so on 2026-10-19 the
 * owner stood on «Faro de Ajo» with a recording from the App Review demo account
 * in the phone and no action on the screen. A card that says there is a problem
 * and offers nothing is the defect; so the two exits live HERE:
 *
 * - **«Ir a esa grabación →»** — only for the person's OWN walk on another spot,
 *   and only when that spot can be opened by this account. It REPLACES this
 *   screen rather than stacking a second recorder on it.
 * - **«Descartar esa grabación»** — always, behind a confirmation that says what
 *   is lost. A walk that is another account's, or that does not say whose it is,
 *   has ONLY this: it is never resumed and never uploaded from here.
 *
 * ## Rule (e) of the action hierarchy, in a vertical stack
 *
 * The first tap lands on «Descartar» (or on its slot). Confirming swaps THAT slot
 * for the safe answer («Conservarla») and puts the destructive one a slot lower,
 * so a second tap in the same place cannot destroy anything. The sentence that
 * says what is lost is on screen BEFORE the first tap and does not change on the
 * second, so nothing shifts under the finger.
 */
function StuckWalk({
  walk,
  found,
  reachable,
  asking,
  onAsk,
  onKeep,
  onDiscard,
  onGo,
}: {
  walk: Walk;
  found: Extract<Found, { kind: 'elsewhere' | 'foreign' }>;
  reachable: boolean | null;
  asking: boolean;
  onAsk: () => void;
  onKeep: () => void;
  onDiscard: () => void;
  onGo: () => void;
}) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.spotRecorder;
  const unlabelled = found.kind === 'foreign' && found.unlabelled;
  const title =
    found.kind === 'elsewhere'
      ? words.otherSpotTitle
      : unlabelled
        ? words.unlabelledTitle
        : words.otherAccountTitle;
  const body =
    found.kind === 'elsewhere'
      ? words.otherSpotBody
      : unlabelled
        ? words.unlabelledBody
        : words.otherAccountBody;

  const count = walk.points.length;
  const points = (count === 1 ? words.pointsCountOne : words.pointsCount).replace(
    '{n}',
    formatCount(count, locale),
  );
  const day = formatDate(walk.startedAt.slice(0, 10), locale);
  const idle = idleMs(walk, new Date().toISOString());
  const old = isStale(walk, new Date().toISOString());

  return (
    <View style={{ marginBottom: space.xl }}>
      <Notice
        tone="warn"
        kicker={old ? words.staleKicker.replace('{age}', ageText(idle, words)) : undefined}
        title={title}
        description={`${walk.spotName} · ${day} · ${points}\n${body}`}
      />
      <Card>
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {words.discardLoses.replace('{points}', points).replace('{date}', day)}
        </Text>
        <View style={{ gap: space.sm, marginTop: space.lg }}>
          {found.kind === 'elsewhere' && reachable ? (
            <StudioButton
              label={words.goToIt}
              variant="outline"
              glyph="go"
              onPress={onGo}
              style={{ alignSelf: 'flex-start' }}
            />
          ) : null}
          {asking ? (
            <>
              <StudioButton
                label={words.keepIt}
                variant="outline"
                onPress={onKeep}
                style={{ alignSelf: 'flex-start' }}
              />
              <StudioButton
                label={words.discardConfirm}
                variant="danger"
                onPress={onDiscard}
                style={{ alignSelf: 'flex-start' }}
              />
            </>
          ) : (
            <StudioButton
              label={words.discardOther}
              variant="outline"
              onPress={onAsk}
              style={{ alignSelf: 'flex-start' }}
            />
          )}
        </View>
      </Card>
    </View>
  );
}
