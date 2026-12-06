// SPDX-License-Identifier: AGPL-3.0-or-later
import { useLocalSearchParams } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { WebView } from 'react-native-webview';
import { refusalText } from '@/api/client';
import { rememberedFlight } from '@/flights/cache';
import { formatDate } from '@/format';
import { type FlightContext, loadContext } from '@/replay/context';
import { FlightSummary, numeralsAfterSummary } from '@/replay/FlightSummary';
import { loadReplay, type Replay } from '@/replay/telemetry';
import { publicReplayUrl } from '@/replay/url';
import { useSession } from '@/session/SessionProvider';
import { ensureShare, loadShares, revokeShare } from '@/share/api';
import { carries, expiryDay, liveShares, type Share } from '@/share/model';
import { forgetShare, readRemembered, tokenFor } from '@/share/store';
import { useTheme } from '@/theme/useTheme';
import {
  Divider,
  Loading,
  Notice,
  PageHeader,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
  useLayout,
} from '@/ui';

/**
 * THE REPLAY ON THE PHONE — a SUMMARY on a compact window, the page on a wide one.
 *
 * ## The owner looked at it and said it did not work
 *
 * «El visor de reproducir vuelo en el móvil queda fatal; en un dispositivo tan
 * pequeño no aporta. En el móvil un resumen, y si quieres ver más, ábrelo en el
 * iPad o en la web.» (wave 69m). He is describing what the previous version of
 * this file did: a `WebView` onto `apps/web/src/pages/p/vuelo/[token].astro`, a
 * MapLibre map with the track in three dimensions, a scrubber, the charts and the
 * events — on 393 points of width, with the band and the header above it, so the
 * map got about half a phone screen and every control in it is drawn for a mouse.
 *
 * ## So the screen is ONE `useLayout()` switch and not a second route
 *
 * On a **compact** window this draws `FlightSummary`: the figures the black box
 * measured, the track as a still picture, the timeline, and what the platform
 * knows about that day. Then the way out — «ver la reproducción completa», which
 * MINTS the link at that moment and opens the public page in the SYSTEM BROWSER
 * with the sentence saying it was designed for a bigger screen.
 *
 * On a **regular** window (an iPad, a phone on its side) the `WebView` stays
 * exactly as it was, full height, `<Screen wide>`: there the replay is the right
 * answer and always was.
 *
 * One route, because the two are the same ANSWER at two sizes. Two routes would
 * be two addresses for one flight, two places for a fix to land, and a share
 * sheet that has to decide which one to send.
 *
 * ## The link is minted BY THE TAP on a compact window, and not by arriving
 *
 * Minting one of the links you would send a client is a live capability over
 * this flight — bounded by the API at a week, revocable, and openable by anyone
 * holding the string. On a **regular** window it is still minted on mount, and
 * that is not an oversight but an order of operations: the `WebView` has nothing
 * to load until the address exists, so opening the replay IS asking for the link.
 *
 * On a **compact** window nothing of the kind is true any more. The summary is
 * drawn from `/telemetry` and `/context` and needs no link at all, so a phone
 * that minted one on mount was handing out a live, revocable capability because
 * somebody opened a screen — and then telling them so in a band above the
 * figures they had actually come for. So: the tap on «Ver la reproducción
 * completa» is what calls `ensureShare`, and the band appears only once a link of
 * this flight EXISTS — the one that tap made, or one made from the studio.
 *
 * Where the band sits is the same decision seen from the other end. It is no
 * longer the frame around the screen, so it is not printed above the content: it
 * is `// NN · El enlace`, the last block of the column, beside the way out that
 * created it. `numeralsAfterSummary` numbers the whole column in one place, and
 * the link's block takes the LAST numeral so that pressing «Verlo entero» never
 * renumbers «Verlo entero».
 *
 * `neutral` and not `warn`: nothing is wrong. This is how the feature works.
 *
 * ## Reuse, and the one sentence the contract forced
 *
 * `ensureShare` re-offers the live link this phone still holds the plaintext of.
 * It cannot re-offer one minted from the studio, because `token` comes back once
 * — `src/share/store.ts` carries that argument — so such a link is listed, can be
 * revoked, and says «hecho desde otro sitio» instead of wearing a button that
 * would open a 404.
 *
 * ## The address
 *
 * `src/replay/url.ts`. With no `EXPO_PUBLIC_STUDIO_URL` and no address from the
 * API, the screen says the build does not know where the web is and offers no
 * «reintentar»: nothing the reader does fixes a fact about the build.
 */
export default function FlightReplayScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { client, copy, locale, queueStorage, state } = useSession();
  const { colors, radius, space, type, border } = useTheme();
  const { isRegular } = useLayout();

  const [url, setUrl] = useState<string | null>(null);
  const [openShareId, setOpenShareId] = useState<string | null>(null);
  const [shares, setShares] = useState<Share[]>([]);
  const [mine, setMine] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [fatal, setFatal] = useState(false);
  const [revoked, setRevoked] = useState(false);
  const [busyShareId, setBusyShareId] = useState<string | null>(null);
  const [showLinks, setShowLinks] = useState(false);
  /** The tap on «Ver la reproducción completa», while the link is being asked for. */
  const [opening, setOpening] = useState(false);
  const [pageBroken, setPageBroken] = useState(false);

  /** The black box, once read. `undefined` while the read is still in flight. */
  const [replay, setReplay] = useState<Replay | null | undefined>(undefined);
  const [replayBroken, setReplayBroken] = useState(false);
  const [context, setContext] = useState<FlightContext | null>(null);

  // How long the page took to answer, for the `__DEV__` band and nothing else.
  // The clock is a `ref` and only the RESULT is state: a re-render per tick
  // while a WebGL map loads would change the thing being measured.
  const startedAt = useRef<number>(0);
  const [loadedInMs, setLoadedInMs] = useState<number | null>(null);

  /** The links of this flight, re-read, plus which of them this phone can open. */
  const readShares = useCallback(async () => {
    if (!id) return;
    const listed = await loadShares(client, id);
    if (!listed.ok) return;
    const remembered = await readRemembered(queueStorage);
    setShares(listed.value);
    setMine(new Set(listed.value.filter((row) => tokenFor(remembered, row.id)).map((r) => r.id)));
  }, [client, id, queueStorage]);

  /**
   * Re-offer this flight's live link, or mint one, and hand back the address.
   *
   * `null` on a refusal, and the sentence is already on screen by then. Split out
   * of `prepare` because the two halves ask for it at different MOMENTS: a
   * regular window on mount, a compact one on the tap that opens the browser.
   */
  const linkFor = useCallback(async (): Promise<string | null> => {
    if (!id) return null;
    setError(null);
    setFatal(false);
    const made = await ensureShare({ client, storage: queueStorage, flightId: id });
    if (!made.ok) {
      setError(
        made.offline ? copy.common.networkDown : refusalText(made.detail, copy.replay.failed),
      );
      return null;
    }
    const address = publicReplayUrl({ token: made.value.token, url: made.value.share.url });
    if (!address) {
      setError(copy.replay.noBase);
      // No «reintentar»: the build is what is missing, not the connection.
      setFatal(true);
      return null;
    }
    setOpenShareId(made.value.share.id);
    startedAt.current = Date.now();
    setUrl(address);
    await readShares();
    return address;
  }, [client, copy, id, queueStorage, readShares]);

  const prepare = useCallback(async () => {
    setPageBroken(false);
    await linkFor();
  }, [linkFor]);

  /**
   * On mount a REGULAR window asks for the link, because the `WebView` cannot be
   * pointed anywhere until it exists. A compact one asks only WHICH links this
   * flight already has: it draws a summary that needs none, and minting one
   * unasked is the thing this screen stopped doing.
   */
  useEffect(() => {
    if (isRegular) void prepare();
    else void readShares();
  }, [isRegular, prepare, readShares]);

  /**
   * The way out, on a compact window: the link, then the system browser.
   *
   * The address is reused within the screen — `ensureShare` would re-offer the
   * same one anyway, and a second round trip per tap buys nothing — so a link
   * revoked here goes back to `null` and the next tap mints again.
   */
  const openFull = useCallback(async () => {
    setOpening(true);
    const address = url ?? (await linkFor());
    setOpening(false);
    if (address) await WebBrowser.openBrowserAsync(address);
  }, [linkFor, url]);

  /**
   * The black box and the context of that day, read ONLY on a compact window.
   *
   * A regular window draws the page, which asks the API for all of this itself —
   * reading it here too would be the same flight fetched twice, and the second
   * copy is the largest body this API serves.
   *
   * The two reads are independent on purpose and only the first can fail out
   * loud: the summary's spine is what the aircraft measured, and a weather
   * service that did not answer must not turn a flight's figures into an error.
   */
  const readSummary = useCallback(async () => {
    if (!id || isRegular) return;
    setReplayBroken(false);
    const [black, day] = await Promise.all([loadReplay(client, id), loadContext(client, id)]);
    if (black.state === 'ready') setReplay(black.replay);
    else {
      setReplay(null);
      setReplayBroken(black.state === 'unreadable');
    }
    setContext(day);
  }, [client, id, isRegular]);

  useEffect(() => {
    void readSummary();
  }, [readSummary]);

  const revoke = useCallback(
    async (shareId: string) => {
      if (!id) return;
      setBusyShareId(shareId);
      const done = await revokeShare(client, id, shareId);
      setBusyShareId(null);
      if (!done.ok) {
        setError(
          done.offline
            ? copy.common.networkDown
            : refusalText(done.detail, copy.share.revokeFailed),
        );
        return;
      }
      // The plaintext goes with the row it named. Keeping it would leave this
      // phone holding a string that opens nothing and looks like it should.
      await forgetShare(queueStorage, shareId);
      setError(null);
      // Revoking the link this screen is LOOKING THROUGH closes the window: the
      // page behind it stopped answering, so leaving it mounted would show a
      // cached map of a flight nobody can open any more.
      //
      // A compact window is looking through nothing — the summary is read from
      // the API and a revoked link takes none of it away — so there the screen
      // stays where it is and only forgets the address. The next «Verlo entero»
      // mints a new one, which is what `revokedBody` would have sent the reader
      // back to the flight's sheet to do.
      if (shareId === openShareId) {
        setUrl(null);
        setOpenShareId(null);
        if (isRegular) setRevoked(true);
      }
      await readShares();
    },
    [client, copy, id, isRegular, openShareId, queueStorage, readShares],
  );

  const studio = state.status === 'linked' ? state.studio : null;
  const live = liveShares(shares);

  const header = <StudioHeader studio={studio} />;

  /**
   * The band and its «Revocar» — the same words on both halves, in different
   * places: the frame above the page on a regular window, the last block of the
   * column on a compact one.
   *
   * The action is offered only for a link this screen HOLDS the plaintext of. A
   * compact window can now be showing this band over a link minted in the studio
   * and never opened here — `token` comes back once — and a «Revocar» that named
   * nothing would be a button that does nothing. Those rows revoke from the list
   * underneath, which is where they say «hecho desde otro sitio».
   */
  const band = (
    <Notice
      title={copy.replay.noticeTitle}
      description={copy.replay.noticeBody}
      {...(openShareId
        ? {
            actionLabel: busyShareId === openShareId ? copy.replay.revoking : copy.replay.revoke,
            onAction: () => void revoke(openShareId),
          }
        : {})}
    />
  );

  /** Whatever went wrong, which the two halves put in different places. */
  const problem = error ? <Notice tone="bad" kicker={copy.common.problem} title={error} /> : null;

  /** «Enlaces vivos · N», folded, with its rows. Identical on both halves. */
  const links = (
    <>
      {/* Wave 75: this was the one `quiet` in the app that was NOT a «no»
          answer. It folds and unfolds a list of live links — an action that DOES
          something — and rule (c) leaves the bare level to cancel, discard,
          retire and «no». It goes nowhere, so it takes no glyph: demanding one
          would be demanding a lie about a destination. */}
      <StudioButton
        label={`${copy.share.listHeading} · ${live.length}`}
        variant="outline"
        onPress={() => setShowLinks((open) => !open)}
      />
      {showLinks ? (
        <ScrollView style={{ maxHeight: 220, marginTop: space.sm }}>
          {live.length === 0 ? (
            <Text style={[type.caption, { color: colors.mutedForeground }]}>
              {copy.share.listEmpty}
            </Text>
          ) : (
            live.map((share, index) => (
              <View key={share.id}>
                <View
                  style={{
                    flexDirection: 'row',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: space.md,
                    paddingVertical: space.sm,
                  }}
                >
                  <View style={{ flexShrink: 1 }}>
                    <Text style={[type.body, { color: colors.foreground }]}>
                      {`${copy.share.expiresBefore}${formatDate(expiryDay(share), locale)}`}
                    </Text>
                    <Text style={[type.caption, { color: colors.mutedForeground }]}>
                      {carries(share, copy.share)}
                      {mine.has(share.id) ? '' : ` · ${copy.share.elsewhere}`}
                    </Text>
                  </View>
                  {/* «Retirar» is inside rule (c)'s vocabulary, so the quiet
                      level was not a violation — it was a waste. Revoking a link
                      somebody is holding is destructive AND it belongs to a row,
                      which is the exact pair `rowDanger` exists for: a row like
                      any other at rest, the warning colour on the press. */}
                  <StudioButton
                    label={busyShareId === share.id ? copy.share.revoking : copy.share.revoke}
                    variant="rowDanger"
                    busy={busyShareId === share.id}
                    onPress={() => void revoke(share.id)}
                  />
                </View>
                {index < live.length - 1 ? <Divider /> : null}
              </View>
            ))
          )}
        </ScrollView>
      ) : null}
    </>
  );

  if (!isRegular) {
    // The date IS the name of a flight, and `display_name` — what a black box
    // called it — takes its place when there is one. Read from the logbook page
    // this screen was opened from; cold, the headline is the summary's own title
    // rather than a second read of the whole book for one line of it.
    const flight = rememberedFlight(id ?? '');
    const name =
      flight?.display_name?.trim() ||
      (flight ? formatDate(flight.flown_on, locale) : copy.replay.summaryTitle);
    // The whole column, numbered in one place. See `numeralsAfterSummary`.
    const numerals = numeralsAfterSummary(context);

    return (
      <Screen header={header}>
        <PageHeader n="01" kicker={copy.replay.kicker} title={name} />

        {replay === undefined ? (
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
            {copy.replay.summaryLoading}
          </Text>
        ) : replay === null ? (
          <Notice
            tone={replayBroken ? 'bad' : 'neutral'}
            {...(replayBroken ? { kicker: copy.common.problem } : {})}
            title={replayBroken ? copy.replay.summaryFailed : copy.flights.noTelemetry}
            description={replayBroken ? undefined : copy.flights.noTelemetryBody}
            {...(replayBroken
              ? { actionLabel: copy.replay.retry, onAction: () => void readSummary() }
              : {})}
          />
        ) : (
          <FlightSummary replay={replay} context={context} copy={copy} locale={locale} />
        )}

        <View style={{ height: space.xl }} />
        <SectionHeader n={numerals.full} label={copy.replay.blockFull} />
        {/* The tap is what MINTS the link — see the header — and then the system
            browser and NOT a `WebView`: the sentence says this page is for a
            bigger screen, so opening it inside the same 393 pt column would be
            contradicting it in the same gesture. `expo-web-browser` also gives
            the reader the address bar, i.e. somewhere to send the link from. */}
        <StudioButton label={copy.replay.openFull} busy={opening} onPress={() => void openFull()} />
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {copy.replay.openFullBody}
        </Text>
        {/* No «reintentar» of its own on this half: the button right above IS the
            retry, and two controls that do the same thing side by side is one
            question asked twice. */}
        {problem}

        {/* Only once a link of this flight EXISTS — the tap above made one, or
            the studio did. Last block of the column, so the way out keeps its
            numeral whether or not this one is drawn. */}
        {live.length > 0 ? (
          <>
            <View style={{ height: space.xl }} />
            <SectionHeader n={numerals.link} label={copy.replay.blockLink} />
            {band}
            {links}
          </>
        ) : null}
      </Screen>
    );
  }

  if (revoked) {
    return (
      <Screen header={header}>
        <PageHeader n="01" kicker={copy.replay.kicker} title={copy.replay.title} />
        <Notice title={copy.replay.revokedTitle} description={copy.replay.revokedBody} />
      </Screen>
    );
  }

  if (error && !url) {
    return (
      <Screen header={header}>
        <PageHeader n="01" kicker={copy.replay.kicker} title={copy.replay.title} />
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          {...(fatal ? {} : { actionLabel: copy.replay.retry, onAction: () => void prepare() })}
        />
      </Screen>
    );
  }

  if (!url) return <Loading label={copy.replay.preparing} />;

  return (
    // `scroll={false}`: the page inside pans a map, and a `ScrollView` around a
    // `WebView` takes the drag the map needed. Everything on this screen that
    // scrolls does so in its own box.
    //
    // `wide`: this screen manages its own column — the page fills the window and
    // caps nothing, so `Screen`'s 720 pt reading measure would draw a strip of
    // map down the middle of an iPad.
    <Screen header={header} scroll={false} wide>
      <View style={{ padding: space.lg, paddingBottom: 0 }}>
        <PageHeader n="01" kicker={copy.replay.kicker} title={copy.replay.title} />
        {band}
        {problem}
      </View>

      <View
        style={{
          flex: 1,
          marginHorizontal: space.lg,
          borderWidth: border.regular,
          borderColor: colors.border,
          borderRadius: radius.lg,
          overflow: 'hidden',
          backgroundColor: colors.card,
        }}
      >
        {pageBroken ? (
          <View style={{ padding: space.lg }}>
            <Notice tone="bad" kicker={copy.common.problem} title={copy.replay.pageFailed} />
          </View>
        ) : (
          <WebView
            testID="replay-webview"
            source={{ uri: url }}
            // The page is one address on one host. Anything else a tap could
            // reach is somebody else's site, and a share link is not a browser.
            originWhitelist={['https://*', 'http://*']}
            // WebGL: WKWebView draws it, and the map is the whole page. Measured
            // in the simulator on 2026-09-10 — see `docs/MOBILE.md`.
            javaScriptEnabled
            domStorageEnabled
            allowsInlineMediaPlayback
            // The map's own gestures. Without this iOS zooms the DOCUMENT and the
            // pinch never reaches MapLibre.
            scalesPageToFit={false}
            startInLoadingState
            renderLoading={() => <Loading label={copy.replay.preparing} />}
            onLoadEnd={() => setLoadedInMs(Date.now() - startedAt.current)}
            onError={() => setPageBroken(true)}
            onHttpError={({ nativeEvent }) => {
              // A 404 here is «ya no está disponible», which is a real answer of
              // that page and not a failure — it renders its own sentence. Only a
              // server that could not answer at all becomes ours.
              if (nativeEvent.statusCode >= 500) setPageBroken(true);
            }}
          />
        )}
      </View>

      <View style={{ padding: space.lg }}>
        {links}
        {__DEV__ && loadedInMs !== null ? (
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
            {`webview ${loadedInMs} ms`}
          </Text>
        ) : null}
      </View>
    </Screen>
  );
}
