// SPDX-License-Identifier: AGPL-3.0-or-later
import * as Location from 'expo-location';
import { type Href, useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Linking, RefreshControl, ScrollView, Text, View } from 'react-native';
import { apiBaseUrl } from '@/api/client';
import type { components } from '@/api/schema';
import { formatPoint } from '@/fly/point';
import { formatDate } from '@/format';
import { useSession } from '@/session/SessionProvider';
import { NoTrackForSpot, SharingUnavailable, spotGpx } from '@/spots/gpx';
import { directionsUrl } from '@/spots/links';
import { formatDistance, NEAR_RADIUS_KM, nearParam, type Point, type SpotPin } from '@/spots/near';
import { SpotSheet, type SpotSheetFrame } from '@/spots/SpotSheet';
import { VERDICT_TONE, verdictOf, verificationChip } from '@/spots/verdict';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  Divider,
  EmptyState,
  Kicker,
  MASTER_WIDTH,
  Notice,
  OfflineBanner,
  PageHeader,
  paneSplit,
  Screen,
  SectionHeader,
  SplitPane,
  StudioButton,
  StudioHeader,
  useLayout,
} from '@/ui';

type Suggestion = components['schemas']['SpotSuggestionOut'];

/**
 * COMUNIDAD — the spots around this phone, and the fields this studio already
 * flies from.
 *
 * Mirrors two halves of the web: the community map's sheet
 * (`components/spots/SpotPanel.tsx`, `studioCommunityMap.panel`) for what a spot
 * IS, and `/studio/spots`'s «Sitios donde ya vuelas» for the suggestions. What
 * does NOT come across is the map itself and the form that uploads a spot: eleven
 * fields, seven controlled vocabularies and a pin dragged over a photograph, none
 * of which is what somebody standing in a field needs.
 *
 * **The FULL SHEET does come across, since 2026-09-10 (wave 69, lane m).** «Ver la
 * ficha completa» used to open the WEB in the system browser, which was a hole and
 * not a decision — this app carries an API credential and not a web session, so
 * that browser could land on the studio's login. It now pushes
 * `app/(app)/studio/spots/[slug].tsx`, which reads the same four routes the web's
 * card reads. The `Href` cast happens at that ONE push site, for the reason
 * `src/studio/sections.ts` writes down: the router's typed hrefs come out of a
 * generated, git-ignored file that mid-wave describes whichever screens are on
 * disk.
 *
 * ## The question this screen answers is «what is around me», and the ROUTE
 * answers it now (wave 70)
 *
 * `GET /v1/public/spots` takes `near=<lat>,<lon>&radius_km=<n>` since contract
 * 1.9.0: PostGIS measures, the route orders by distance and every pin carries
 * `distance_km`. So the box this screen used to draw and the sort it used to do
 * in JavaScript are both gone, and with them the cost `src/spots/near.ts` had
 * written down — a dense city could be truncated at `MAX_PINS` by RATING and
 * leave out something closer, because the cap applied before the phone had
 * measured anything.
 *
 * **`distance_km` is nullable, and `null` is not zero.** The box door leaves it
 * empty, so a pin with no distance is one we cannot place against this phone;
 * zero means standing on it. The card keeps those apart rather than printing
 * «0 m» for «we do not know».
 *
 * ## Nothing here grants permission
 *
 * The verdict chip carries the word the web carries, verbatim, and its sentence
 * names ENAIRE and MITECO and hands the check back («Verifica el espacio aéreo
 * antes de volar»). `src/spots/verdict.ts` says why that table had to be copied at
 * all — no route serves those words — and why all six chips are `neutral`.
 */
export default function SpotsScreen() {
  const { baseUrl, client, copy, locale, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();
  const layout = useLayout();
  const words = copy.spots;

  /**
   * TWO PANES, and only where two panes fit.
   *
   * `paneSplit` measures what is left of the window after the rail and the
   * gutters against `MASTER_WIDTH`, so an iPad in PORTRAIT and a phone on its
   * side stay one column and keep pushing the sheet — they are regular by width
   * class and they do not have the room for a list and a sheet at once.
   */
  const panes = paneSplit(layout, space.lg, 0, MASTER_WIDTH);

  /**
   * WHICH SPOT THE RIGHT PANE IS ABOUT, and where the address goes on a wide
   * window.
   *
   * `/studio/spots/<slug>` on a regular window redirects HERE carrying the slug
   * (see `spots/[slug].tsx` for why), so a deep link, a share link and a tap on
   * «Ver la ficha completa» all end up in the same place: this screen, with that
   * spot selected. On a compact window the parameter is never set and the sheet
   * is pushed, exactly as before.
   */
  const params = useLocalSearchParams<{ slug?: string }>();
  const [selected, setSelected] = useState<string | null>(params.slug ?? null);

  const [permission, setPermission] = useState<'unknown' | 'granted' | 'denied'>('unknown');
  const [at, setAt] = useState<Point | null>(null);
  const [locating, setLocating] = useState(false);
  const [locationFailed, setLocationFailed] = useState(false);

  const [near, setNear] = useState<SpotPin[] | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[] | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const [dismissError, setDismissError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [trackNotice, setTrackNotice] = useState<string | null>(null);

  /**
   * The two reads, in ONE round of `allSettled`.
   *
   * The suggestions do not depend on where the phone is — they are computed over
   * the studio's own take-off points — so they are asked for even when there is no
   * fix, which is what keeps this screen useful indoors.
   */
  const read = useCallback(
    async (from: Point | null) => {
      const answers = await Promise.allSettled([
        from
          ? client.GET('/v1/public/spots', {
              params: {
                query: {
                  // The near door and the box door are EXCLUSIVE: a corner sent
                  // alongside this pair is a 422 (`spot.bad_near`). The radius is
                  // the one this screen has always used and never the edge's own
                  // ceiling — asking for 150 km would be three times the rows for
                  // a question nobody asked.
                  near: nearParam(from),
                  radius_km: NEAR_RADIUS_KM,
                  locale,
                },
              },
            })
          : Promise.resolve(null),
        client.GET('/v1/spots/suggestions'),
      ]);
      const [pins, fields] = answers;

      // Offline only when EVERY call that was made rejected: the fly screen's rule.
      const attempted = answers.filter((_answer, index) => index !== 0 || from !== null);
      setOffline(attempted.length > 0 && attempted.every((answer) => answer.status === 'rejected'));

      if (from) {
        if (pins.status === 'fulfilled' && pins.value?.data) {
          setError(null);
          // Painted in the order the route answered: it ordered by distance,
          // measured on the geography. Re-sorting here would be a second
          // authority on the same question.
          setNear(pins.value.data);
        } else if (pins.status === 'fulfilled') {
          setError(words.failed);
        }
      }
      if (fields.status === 'fulfilled' && fields.value.data) setSuggestions(fields.value.data);
    },
    [client, locale, words],
  );

  /**
   * Ask the phone where it is, then read.
   *
   * The permission is requested from a BUTTON with the sentence that says why
   * printed above it — `fly.tsx`'s decision, and the same reason: a system dialog
   * that appears before anybody read anything is a dialog people deny, and iOS
   * shows it once in a lifetime.
   */
  const locate = useCallback(async () => {
    setLocating(true);
    setLocationFailed(false);
    try {
      const granted = await Location.requestForegroundPermissionsAsync();
      if (!granted.granted) {
        setPermission('denied');
        // The suggestions still work with no fix, so the read happens anyway.
        await read(null);
        return;
      }
      setPermission('granted');
      const fix = await Location.getCurrentPositionAsync({
        // `Balanced` and not `Highest`: a hundred metres does not change which spot
        // is nearest, and the highest setting keeps the GPS awake for seconds on a
        // phone whose battery has to last the shoot.
        accuracy: Location.Accuracy.Balanced,
      });
      const point: Point = { lat: fix.coords.latitude, lon: fix.coords.longitude };
      setAt(point);
      await read(point);
    } catch {
      setLocationFailed(true);
      await read(null);
    } finally {
      setLocating(false);
    }
  }, [read]);

  // Read again on FOCUS, and it is also the first read: where somebody is standing
  // is the one input of this screen that changes while they are not looking at it.
  // The loader goes through a REF for the reason `field.tsx` writes down.
  const loader = useRef(locate);
  loader.current = locate;
  useFocusEffect(
    useCallback(() => {
      if (permission === 'denied') return;
      void loader.current();
    }, [permission]),
  );

  /** «No sugerir». A POST, never a link — see `src/api/operations.ts`. */
  async function dismiss(key: string) {
    setDismissError(null);
    try {
      const answer = await client.POST('/v1/spots/suggestions/{key}/dismiss', {
        params: { path: { key } },
      });
      if (answer.error || !answer.data) {
        setDismissError(words.dismissError);
        return;
      }
      // Removed from the list HERE rather than by re-reading: the API computes
      // suggestions live, so a re-read would answer the same thing minus this row
      // — one more round trip for a list somebody is looking at. `announced:
      // false` is a real answer and stops nothing (migration 0117): the silence
      // has a row of its own, so this works on a field the weekly sweep has not
      // announced yet.
      setSuggestions((rows) => (rows ?? []).filter((row) => row.key !== key));
      setDismissed(true);
    } catch {
      setDismissError(words.dismissError);
    }
  }

  /** «Llevar al campo»: the GPX door of `src/spots/gpx/index.ts`. */
  async function toField(slug: string) {
    setTrackNotice(null);
    try {
      const track = await spotGpx.exportSpot(slug, {
        client,
        baseUrl: baseUrl || apiBaseUrl(),
        token: state.status === 'linked' ? state.token : null,
      });
      await spotGpx.openInMaps(track);
      setTrackNotice(words.trackShared);
    } catch (failure) {
      // Three outcomes and three sentences, because they send somebody to three
      // places: no uploaded track (nothing to try again, the sheet is the way
      // out), a phone that cannot hand a file to another application (a property
      // of the platform), and everything else — a 404 on a ghost, a 401 the
      // client's middleware already turned into «link again», or no line.
      if (failure instanceof NoTrackForSpot) setTrackNotice(words.trackNone);
      else if (failure instanceof SharingUnavailable) setTrackNotice(words.trackUnsupported);
      else setTrackNotice(words.trackFailed);
    }
  }

  const rows = near ?? [];
  const fields = suggestions ?? [];
  const countLine = `${rows.length} ${rows.length === 1 ? words.countSpot : words.countSpots}`;

  /**
   * THE LIST, named once and placed twice.
   *
   * The same JSX is the whole of a compact screen and the LEFT pane of a
   * regular one — a fragment adds no host node, so the compact tree is exactly
   * the one this screen has always had.
   */
  const listColumn = (
    <>
      <PageHeader
        n="01"
        kicker={words.kicker}
        title={words.title}
        action={
          /* The way into the form, for whoever is standing somewhere worth
             sharing and has no suggestion to start from. **Framed and not
             filled**, which is `DESIGN.md` rule (b) and not a hedge: an action
             that GOES to another screen of the product is a framed secondary
             with its «→», and the filled level on this screen belongs to the
             verb it exists for. The primary lives in `nuevo.tsx`, where it is
             «Publicar». */
          <StudioButton
            label={copy.spotForm.newSpot}
            variant="outline"
            glyph="go"
            onPress={() => router.push('/studio/spots/nuevo' as Href)}
          />
        }
      />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
        {words.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void locate()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void locate()}
        />
      ) : null}
      {trackNotice ? <Notice tone="neutral" title={trackNotice} /> : null}

      <View style={{ marginBottom: space.xl }}>
        <SectionHeader n="02" label={words.nearTitle} />

        {permission === 'denied' ? (
          <Notice tone="warn" title={words.permissionDenied} />
        ) : at === null ? (
          <Card>
            <Text style={[type.heading, { color: colors.foreground }]}>
              {words.permissionTitle}
            </Text>
            <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
              {words.permissionBody}
            </Text>
            <StudioButton
              label={locating ? words.locating : words.locate}
              busy={locating}
              onPress={() => void locate()}
              style={{ alignSelf: 'flex-start', marginTop: space.md }}
            />
            {locationFailed ? (
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {words.locationFailed}
              </Text>
            ) : null}
          </Card>
        ) : rows.length === 0 ? (
          error || offline ? null : (
            <EmptyState title={words.empty} description={words.emptyBody} />
          )
        ) : (
          <>
            <View style={{ marginBottom: space.md }}>
              <Kicker label={countLine} />
            </View>
            {rows.map((row) => (
              <SpotCard
                key={row.slug}
                spot={row}
                onToField={() => void toField(row.slug)}
                onOpen={() => {
                  // In place on two panes, pushed on one. The `Href` cast happens
                  // at this ONE push site, for the reason `src/studio/sections.ts`
                  // writes down.
                  if (panes.split) setSelected(row.slug);
                  else router.push(`/studio/spots/${row.slug}` as Href);
                }}
              />
            ))}
            <Divider />
            {/* Said ONCE under the list, verbatim from the community map's foot. */}
            <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{words.sources}</Text>
          </>
        )}
      </View>

      <View>
        <SectionHeader n="03" label={words.suggestionsTitle} />
        <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
          {words.suggestionsLead}
        </Text>
        {dismissed ? <Notice tone="ok" title={words.dismissed} /> : null}
        {dismissError ? (
          <Notice tone="bad" kicker={copy.common.problem} title={dismissError} />
        ) : null}
        {fields.length === 0 ? (
          <EmptyState title={words.suggestionsEmpty} description={words.suggestionsEmptyBody} />
        ) : (
          fields.map((field) => (
            <SuggestionCard
              key={field.key}
              field={field}
              onPublish={() =>
                router.push(`/studio/spots/nuevo?lat=${field.lat}&lon=${field.lon}` as Href)
              }
              onDismiss={() => void dismiss(field.key)}
            />
          ))
        )}
      </View>
    </>
  );

  /**
   * The sheet, framed as a PANE: its own scroll, no crumb and no safe area.
   *
   * The crumb is drawn once at the top of the window by the `Screen` around both
   * panes, and the band that says the wire is down is raised there too, over the
   * list, because it is the list's read that fails first. A second `Screen` in
   * here would be a second safe area inside one that already has it.
   */
  const paneFrame: SpotSheetFrame = ({ refreshing: busy, onRefresh, children }) => (
    <ScrollView
      contentContainerStyle={{ paddingHorizontal: space.lg, paddingBottom: space.xxl }}
      refreshControl={
        <RefreshControl
          refreshing={busy}
          tintColor={colors.mutedForeground}
          onRefresh={onRefresh}
        />
      }
    >
      {children}
    </ScrollView>
  );

  if (panes.split) {
    return (
      <Screen
        wide
        scroll={false}
        header={
          <>
            <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
            <OfflineBanner label={words.offlineBanner} visible={offline && rows.length > 0} />
          </>
        }
      >
        <SplitPane
          emptyTitle={words.pickTitle}
          emptyDescription={words.pickBody}
          master={
            <ScrollView
              contentContainerStyle={{ paddingRight: space.lg, paddingBottom: space.xxl }}
              refreshControl={
                <RefreshControl
                  refreshing={refreshing}
                  tintColor={colors.mutedForeground}
                  onRefresh={() => {
                    setRefreshing(true);
                    void locate().finally(() => setRefreshing(false));
                  }}
                />
              }
            >
              {listColumn}
            </ScrollView>
          }
          {...(selected
            ? {
                detail: (
                  <SpotSheet
                    // KEYED BY SLUG, and it is not decoration: without it, picking a
                    // second spot would reuse the first one's state — its half-typed
                    // review, its open report form, its photographs — while the four
                    // reads for the new one were still in flight.
                    key={selected}
                    slug={selected}
                    frame={paneFrame}
                    // The detail pane CONTINUES the master's index and does not
                    // restart it: the column on the left has spent `01`, `02` and
                    // `03`, so the sheet opens at `04`. `DESIGN.md` (#204) and the
                    // logbook's own two panes. Before wave 69m this pane began at
                    // `01` beside a list already on `03`, which is two indexes on
                    // one screen.
                    startAt={4}
                    // No «Volver»: the list is two centimetres to the left.
                    onWithdrawn={() => {
                      setSelected(null);
                      void locate();
                    }}
                  />
                ),
              }
            : {})}
        />
      </Screen>
    );
  }

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && rows.length > 0} />
        </>
      }
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          tintColor={colors.mutedForeground}
          onRefresh={() => {
            setRefreshing(true);
            void locate().finally(() => setRefreshing(false));
          }}
        />
      }
    >
      {listColumn}
    </Screen>
  );
}

/**
 * One spot, as a card. Top level for the reason `FlightCard` is: a component
 * declared inside another is a new type on every render.
 */
function SpotCard({
  spot,
  onToField,
  onOpen,
}: {
  spot: SpotPin;
  onToField: () => void;
  onOpen: () => void;
}) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.spots;
  const verdict = verdictOf(spot.difficulty, words);
  const verification = verificationChip(spot.verification, words);

  return (
    <Card style={{ marginBottom: space.sm }}>
      <View
        style={{
          flexDirection: 'row',
          justifyContent: 'space-between',
          alignItems: 'baseline',
          gap: space.sm,
        }}
      >
        <Text style={[type.heading, { color: colors.foreground, flexShrink: 1 }]}>{spot.name}</Text>
        {/* The distance in MONO, which is the register this product reserves for a
            figure an operator reads off a screen and acts on. It is the ROUTE's
            figure, measured with PostGIS.

            `null` is not zero and the two are painted apart: `null` is the box
            door, where nothing was measured against this phone, and zero means
            standing on it. Printing «0 m» for «we do not know» is the failure
            worth the extra branch. */}
        <Text style={[type.mono, { color: colors.foreground }]}>
          {spot.distance_km === null || spot.distance_km === undefined
            ? words.distanceUnknown
            : formatDistance(spot.distance_km, locale, {
                kmShort: words.kmShort,
                metresShort: copy.common.metresShort,
              })}
        </Text>
      </View>

      {/* The spot's own handle — the address the web, the map and every share link
          use. In mono because it is transcribed, not read. */}
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {spot.slug}
      </Text>
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {formatPoint(spot.lat, spot.lon)}
      </Text>

      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        <Chip label={verdict.label} tone={VERDICT_TONE} />
        <Chip label={verification.label} tone={verification.tone} />
        <Chip
          label={
            spot.rating_avg === null || spot.rating_avg === undefined
              ? words.ratingNone
              : `${spot.rating_avg.toFixed(1)} · ${spot.rating_count}`
          }
        />
      </View>

      {/* The sentence, and it never ends without handing the check back. */}
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
        {verdict.hint}
      </Text>

      {/* The three actions of a spot, one stack, all of them framed: this is a
          ROW of a list, so `row` and not `outline` — ten spots with ten outlined
          boxes are eighty boxes competing, which is why the fourth level exists.
          «Llevar al campo» hands over a file, «cómo llegar» opens Maps, «ver la
          ficha completa» opens a SCREEN of this app: three destinations, three
          glyphs. The last one used to be text, which is what the owner saw. */}
      <View style={{ gap: space.sm, marginTop: space.md }}>
        <StudioButton label={words.toField} variant="row" glyph="down" onPress={onToField} />
        <StudioButton
          label={words.howToGet}
          variant="row"
          glyph="out"
          onPress={() => void Linking.openURL(directionsUrl(spot.lat, spot.lon))}
        />
        <StudioButton label={words.fullSheet} variant="row" glyph="go" onPress={onOpen} />
      </View>
    </Card>
  );
}

/** One field this studio already flies from, with «No sugerir» beside it. */
function SuggestionCard({
  field,
  onPublish,
  onDismiss,
}: {
  field: Suggestion;
  onPublish: () => void;
  onDismiss: () => void;
}) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.spots;

  return (
    <Card style={{ marginBottom: space.sm }}>
      <Text style={[type.body, { color: colors.foreground }]}>
        {field.place ?? words.unnamedPlace}
      </Text>
      {/* Five decimals with a DOT in both languages: a coordinate is a code
          somebody transcribes into ENAIRE and into the Ministry's form. */}
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {formatPoint(field.lat, field.lon)}
      </Text>
      <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.md }]}>
        {field.flights}
        {words.countMiddle}
        {field.days}
        {words.countAfter}
      </Text>
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {words.betweenBefore}
        {formatDate(field.first_flown_on, locale)}
        {words.betweenMiddle}
        {formatDate(field.last_flown_on, locale)}
      </Text>
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {field.max_altitude_m === null || field.max_altitude_m === undefined
          ? words.heightUnknown
          : `${words.heightBefore}${field.max_altitude_m}${words.heightAfter}`}
      </Text>

      <View style={{ gap: space.sm, marginTop: space.md }}>
        {/* Since wave 71 the form is a screen of this app, so this stays HERE
            («go», not «out») and carries the field's own coordinate with it: the
            suggestion already knows where somebody takes off, and re-dropping
            that pin by hand is the one piece of work it could save. It prefills
            and nothing else — the person still names it and still presses
            «Publicar», and that press is the opt-in. */}
        <StudioButton label={words.createHere} variant="row" glyph="go" onPress={onPublish} />
        {/* «No sugerir» is a «no» answer, so it is the level rule (c) reserves. */}
        <StudioButton label={words.dismiss} variant="quiet" onPress={onDismiss} />
      </View>
    </Card>
  );
}
