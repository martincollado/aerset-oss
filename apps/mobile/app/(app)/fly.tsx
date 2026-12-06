// SPDX-License-Identifier: AGPL-3.0-or-later
import * as Location from 'expo-location';
import { useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useMemo, useRef, useState } from 'react';
import { RefreshControl, Text, TextInput, View } from 'react-native';
import {
  type AerodromeLookup,
  type AirspaceLookup,
  formatPoint,
  hourKey,
  hourNow,
  type Point,
  type ProtectedAreaLookup,
  parsePoint,
  plainText,
  type WeatherForecast,
  weatherSentence,
  weatherTone,
  type ZonesInBox,
  zoneBox,
  zoneClassesByName,
  zoneKindLabel,
  zoneLimits,
  zoneTone,
} from '@/fly/point';
import { MapView, ZonesLayer } from '@/map';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  Divider,
  Kicker,
  Notice,
  OfflineBanner,
  PageHeader,
  Row,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * «VOLAR AQUÍ» — what applies to the point this phone is standing on.
 *
 * ## What it mirrors
 *
 * The QUESTION is `apps/web/src/pages/studio/volar.astro`'s — «¿dónde puedo
 * volar?» — asked about here instead of about a place somebody types. The ANSWER
 * is the shoot's: `rodajes/[id]/operaciones.astro` prints the airspace lookup and
 * `rodajes/[id]/meteo.astro` the weather verdict and the Kp, and those two are the
 * only screens of the product that print these five routes. So the copy that
 * carries a judgement travels verbatim from `apps/web/src/lib/i18n` — the three
 * sentences of `weather.window`, its ceiling, and the whole Kp block — which is
 * `DESIGN.md`'s rule: «safety copy travels verbatim when sections move».
 *
 * ## Nothing here judges anything
 *
 * The weather verdict is `WeatherForecast.window`, i.e.
 * `aerset_domain.flight_conditions.assess` run over the hours of the window we
 * asked for, with its concerns already written in the reader's language. The rows
 * beside it are the API's own numbers for the current hour. A threshold re-derived
 * on the phone would be a second opinion about the same weather; what this screen
 * chooses is a colour and a word, and both tables live in `src/fly/point.ts`.
 *
 * The airspace is ENAIRE's, and **what a zone demands is ENAIRE's own sentence** —
 * printed as it arrives, with its markup removed and not one word rewritten. The
 * web never prints that field, so the fact that it is HTML is a finding of this
 * screen; see `plainText`.
 *
 * ## And since wave 70 it also DRAWS the point, natively
 *
 * The `03` section carries a real MapLibre map — the module the dev client makes
 * possible and Expo Go could not — with the polygons of `/v1/geo/public/zones`
 * over it, coloured by the same table the chips read. It answers what the cards
 * cannot: WHERE the zones are relative to the point. Two things about it are not
 * decoration. The IGN's orthophoto is a toggle and starts OFF, because this
 * screen is about airspace and the zone outlines read better over the vector base
 * map; and **the map is never load-bearing** — if its style will not download the
 * frame says so and every card, every limit and ENAIRE's own sentence are still
 * on screen. `src/locations/StaticMap.tsx` keeps every location card: that is the
 * picture of a place, this is the map somebody drags.
 *
 * ## And nothing here grants permission
 *
 * `DESIGN.md` «Taste rules»: the product ADVISES. Every section says its SOURCE
 * and its DATE in its own kicker, an absence is «en nuestras fuentes no consta» and
 * never «no hay», and the last word is ENAIRE's viewer, which the screen links to.
 *
 * ## It also answers about a point somebody HANDED it (`?lat&lon`)
 *
 * Two screens link here — a shoot's operations tab and a location's detail — and
 * until this pass they linked to the bare route and printed a note saying so:
 * «abre Volar aquí, que consulta el punto donde está este teléfono; todavía no
 * lleva las coordenadas». That note was the honest half of a handoff that did not
 * exist, and it was the right thing to write while it did not.
 *
 * It exists now. With `?lat` and `?lon` in the address this screen answers about
 * THAT coordinate and says so where it cannot be missed — in the `02` section,
 * which is the one that names the point every other section is about — with a
 * quiet way back to the phone's own position. Three properties are load-bearing:
 *
 * - **A link is read ONCE and does not follow you.** The device path re-reads on
 *   every focus because where somebody is standing changes while they are not
 *   looking; a coordinate that arrived inside an address does not. Re-locating on
 *   return would silently replace the shoot's point with wherever the phone is —
 *   the exact failure the old note existed to prevent, reintroduced by the fix.
 * - **A malformed link falls back to the phone, silently.** `parsePoint` refuses
 *   an out-of-range figure rather than clamping it, and there is nothing useful
 *   to say to somebody who did not type that address: what they wanted was this
 *   screen, and this screen without a point is exactly what it was before.
 * - **The section's own label changes, not a badge somewhere.** A screen that
 *   answers about somewhere else and looks identical is worse than one that
 *   cannot do it at all.
 */
type Failed = { airspace: boolean; weather: boolean };

/** expo-router hands a repeated query parameter as an array. */
function firstValue(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default function FlyScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type, radius, border } = useTheme();

  const params = useLocalSearchParams<{ lat?: string | string[]; lon?: string | string[] }>();
  const linkedLat = firstValue(params.lat);
  const linkedLon = firstValue(params.lon);
  const linked = useMemo<Point | null>(() => {
    if (linkedLat === undefined || linkedLon === undefined) return null;
    // The same parser the manual field uses, so a link and a typed pair are
    // refused for the same reasons and accepted with the same range checks.
    const parsed = parsePoint(`${linkedLat}, ${linkedLon}`);
    if (!parsed) return null;
    return {
      ...parsed,
      accuracy: null,
      at: new Date().toISOString(),
      // The union separates «this device's own fix» from «a coordinate that
      // arrived as text», and a link is the second one. Which SENDER it came
      // from is tracked by the screen, because it changes the label and not the
      // reading.
      source: 'typed',
    };
  }, [linkedLat, linkedLon]);
  const [ignoreLink, setIgnoreLink] = useState(false);
  const linkedActive = linked !== null && !ignoreLink;

  const [permission, setPermission] = useState<'unknown' | 'granted' | 'denied'>('unknown');
  const [point, setPoint] = useState<Point | null>(null);
  const [typed, setTyped] = useState('');
  const [typedInvalid, setTypedInvalid] = useState(false);
  const [locating, setLocating] = useState(false);
  const [locationFailed, setLocationFailed] = useState(false);

  const [airspace, setAirspace] = useState<AirspaceLookup | null>(null);
  const [zones, setZones] = useState<ZonesInBox | null>(null);
  const [weather, setWeather] = useState<WeatherForecast | null>(null);
  const [aerodromes, setAerodromes] = useState<AerodromeLookup | null>(null);
  const [protectedAreas, setProtectedAreas] = useState<ProtectedAreaLookup | null>(null);
  const [failed, setFailed] = useState<Failed>({ airspace: false, weather: false });
  const [orthophoto, setOrthophoto] = useState(false);
  const [offline, setOffline] = useState(false);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  /**
   * The five reads for one coordinate, in ONE round of `Promise.all`.
   *
   * `allSettled` and not `all`: a rejection is a transport failure — `fetch`
   * REJECTS out of `openapi-fetch` — and one dead route must not discard the four
   * that answered. The band is raised only when EVERY call rejected, because a
   * single failure with the rest answering is not «no tienes cobertura».
   */
  const read = useCallback(
    async (at: Point) => {
      const key = hourKey(new Date());
      const box = zoneBox(at.lat, at.lon);
      const answers = await Promise.allSettled([
        client.GET('/v1/geo/airspace', { params: { query: { lat: at.lat, lon: at.lon } } }),
        client.GET('/v1/geo/public/zones', { params: { query: box } }),
        client.GET('/v1/geo/weather', {
          params: {
            query: {
              lat: at.lat,
              lon: at.lon,
              date: key.date,
              start: key.hour,
              // The hour's own window. The API reduces it to its worst values, so
              // the verdict is about the hour somebody is standing in.
              end: `${key.hour.slice(0, 2)}:59`,
            },
          },
        }),
        client.GET('/v1/geo/aerodromes', {
          params: { query: { lat: at.lat, lon: at.lon, radius_km: 30, limit: 6 } },
        }),
        client.GET('/v1/geo/protected-areas', {
          params: { query: { lat: at.lat, lon: at.lon } },
        }),
      ]);

      const [air, box_, met, aero, prot] = answers;
      setOffline(answers.every((answer) => answer.status === 'rejected'));

      const airData = air.status === 'fulfilled' ? (air.value.data ?? null) : null;
      const metData = met.status === 'fulfilled' ? (met.value.data ?? null) : null;
      setAirspace(airData);
      setZones(box_.status === 'fulfilled' ? (box_.value.data ?? null) : null);
      setWeather(metData);
      setAerodromes(aero.status === 'fulfilled' ? (aero.value.data ?? null) : null);
      setProtectedAreas(prot.status === 'fulfilled' ? (prot.value.data ?? null) : null);
      // «No lo hemos podido preguntar» and «ENAIRE contestó que no sabe» are the
      // same thing on screen — we do not know — so both raise the same notice.
      setFailed({ airspace: airData === null, weather: metData === null });
    },
    [client],
  );

  /**
   * Ask the phone where it is, then read the point.
   *
   * The permission is requested here and not on mount, because the sentence that
   * says WHY is printed above the button that triggers it: a system dialog that
   * appears before anybody read anything is a dialog people deny.
   */
  const locate = useCallback(async () => {
    setLocating(true);
    setLocationFailed(false);
    try {
      const granted = await Location.requestForegroundPermissionsAsync();
      if (!granted.granted) {
        setPermission('denied');
        setLocating(false);
        return;
      }
      setPermission('granted');
      const fix = await Location.getCurrentPositionAsync({
        // `Balanced` and not `Highest`: a hundred metres does not change which UAS
        // zone a point falls in, and the highest setting keeps the GPS awake for
        // seconds on a phone that is out in a field with the battery that has to
        // last the shoot.
        accuracy: Location.Accuracy.Balanced,
      });
      const at: Point = {
        lat: fix.coords.latitude,
        lon: fix.coords.longitude,
        accuracy: fix.coords.accuracy ?? null,
        at: new Date(fix.timestamp).toISOString(),
        source: 'device',
      };
      setPoint(at);
      setLoading(true);
      await read(at);
    } catch {
      // A fix that never arrives is the ordinary case indoors, so it is a sentence
      // and never an uncaught rejection.
      setLocationFailed(true);
    } finally {
      setLocating(false);
      setLoading(false);
    }
  }, [read]);

  /**
   * Read again on FOCUS, and it is also the first read.
   *
   * Where somebody is standing is the one input of this screen that changes while
   * they are not looking at it: the tab is left for the checklist and comes back
   * two hundred metres away. The loader goes through a REF for the reason
   * `field.tsx` writes down — it closes over the point, so listing it as a
   * dependency would rebuild the callback and re-run the whole read on every fix.
   */
  const loader = useRef(locate);
  loader.current = locate;
  const reader = useRef(read);
  reader.current = read;
  /** Which link has already been read, so a return does not re-fetch it. */
  const linkRead = useRef<string | null>(null);
  useFocusEffect(
    useCallback(() => {
      if (linkedActive && linked) {
        const key = `${linked.lat},${linked.lon}`;
        if (linkRead.current === key) return;
        linkRead.current = key;
        setPoint(linked);
        setLoading(true);
        void reader.current(linked).finally(() => setLoading(false));
        return;
      }
      // Only the FIRST focus asks the system: re-asking on every return would put
      // a dialog in front of somebody who already answered.
      if (permission === 'denied') return;
      void loader.current();
    }, [permission, linkedActive, linked]),
  );

  function submitTyped() {
    const parsed = parsePoint(typed);
    if (!parsed) {
      setTypedInvalid(true);
      return;
    }
    setTypedInvalid(false);
    const at: Point = {
      ...parsed,
      accuracy: null,
      at: new Date().toISOString(),
      source: 'typed',
    };
    setPoint(at);
    setLoading(true);
    void read(at).finally(() => setLoading(false));
  }

  /**
   * The numerals close up behind whatever did NOT render — `DESIGN.md`'s rule for
   * the whole column. With no point there is no airspace and no weather, so a
   * screen that skipped straight to `06` would be an index that starts halfway.
   */
  let numeral = 1;
  const next = () => String(++numeral).padStart(2, '0');

  const classes = zoneClassesByName(zones);
  const key = hourKey(new Date());
  const now = hourNow(weather, key);
  const window = weather?.window ?? null;
  const kp = weather?.planetary_kp ?? null;
  const zoneList = airspace?.zones ?? [];

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={copy.fly.offlineBanner} visible={offline} />
        </>
      }
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          tintColor={colors.mutedForeground}
          onRefresh={() => {
            setRefreshing(true);
            const again = point ? read(point) : locate();
            void again.finally(() => setRefreshing(false));
          }}
        />
      }
    >
      <PageHeader n="01" kicker={copy.fly.kicker} title={copy.fly.title} />

      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.xl }]}>
        {copy.fly.lead}
      </Text>

      {/* WHY the location is being asked for, printed BEFORE the system dialog.
          The string in `app.json` is the same promise in the OS's own words; this
          is the one the product makes. */}
      {/* None of the three says anything while a link decides the point: this
          screen is not asking the phone where it is, so «sin ubicación» would be
          reporting a permission nobody needs. */}
      {permission === 'unknown' && !point && !linkedActive ? (
        <Notice tone="info" title={copy.fly.permissionAsk} />
      ) : null}

      {permission === 'denied' && !linkedActive ? (
        <Notice tone="neutral" kicker={copy.fly.permissionKicker} title={copy.fly.permissionBody} />
      ) : null}

      {locationFailed && !linkedActive ? (
        <Notice tone="warn" kicker={copy.common.problem} title={copy.fly.locationFailed} />
      ) : null}

      {/* // 02 · WHICH POINT every section below is about — this phone's, or the
          one an address handed over. The label is what says which, because a
          screen that answers about somewhere else and looks the same is worse
          than one that cannot do it at all. */}
      <View style={{ marginBottom: space.xl }}>
        <SectionHeader
          n={next()}
          label={linkedActive ? copy.fly.linkedLabel : copy.fly.whereLabel}
        />
        {linkedActive ? (
          <View style={{ marginBottom: space.md, gap: space.sm, alignItems: 'flex-start' }}>
            <Text style={[type.caption, { color: colors.mutedForeground }]}>
              {copy.fly.linkedBody}
            </Text>
            <StudioButton
              label={copy.fly.useMyPosition}
              variant="outline"
              onPress={() => {
                // The point is cleared with the link so the card says «buscando»
                // instead of holding the shoot's coordinates under a label that
                // now claims to be this phone's. The fix itself is asked for by
                // the focus effect, which re-runs because this flips its input —
                // one place decides how a device point is read.
                setIgnoreLink(true);
                setPoint(null);
              }}
            />
          </View>
        ) : null}
        {point ? (
          <Card>
            <Row
              label={copy.fly.coordinates}
              value={formatPoint(point.lat, point.lon)}
              // A handed-over point has nothing under it: no accuracy, because
              // nobody measured, and no hour, because there was no fix.
              last={linkedActive}
            />
            {point.accuracy !== null ? (
              <Row
                label={copy.fly.accuracy}
                value={`± ${Math.round(point.accuracy)} ${copy.common.metresShort}`}
              />
            ) : null}
            {/* «Medido» and its «actualizar» are about a FIX, so with a link
                deciding the point they would be saying that a coordinate
                somebody typed into an address was measured at 02:03 — and the
                shortcut back to this phone is already the one above, said in
                the words of what it does. */}
            {linkedActive ? null : (
              <Row
                label={copy.fly.measuredAt}
                value={point.at.slice(11, 16)}
                last
                // `row` and not `outline`: it belongs to the ROW it sits in,
                // which is what that level is scoped to. An `outline` inside a
                // `trailing` is a section-weight box in a table cell.
                trailing={
                  <StudioButton
                    label={copy.fly.update}
                    variant="row"
                    busy={locating || loading}
                    onPress={() => void locate()}
                  />
                }
              />
            )}
          </Card>
        ) : (
          <Text style={[type.caption, { color: colors.mutedForeground }]}>
            {locating ? copy.fly.locating : copy.fly.manualHint}
          </Text>
        )}

        {/* The manual fallback. It is always reachable and not only after a
            refusal: a phone can hold a permission and still fail to fix a
            position under a cliff, and somebody with the coordinates written down
            should not have to deny a dialog to use them. */}
        <View style={{ marginTop: space.lg, gap: space.sm }}>
          <Kicker label={copy.fly.manualLabel} />
          <TextInput
            value={typed}
            onChangeText={(text) => {
              setTyped(text);
              setTypedInvalid(false);
            }}
            placeholder={copy.fly.manualPlaceholder}
            placeholderTextColor={colors.mutedForeground}
            autoCapitalize="none"
            autoCorrect={false}
            // `decimal-pad` would give a keyboard with no minus sign, and half of
            // Spain's longitudes are negative.
            keyboardType="numbers-and-punctuation"
            accessibilityLabel={copy.fly.manualLabel}
            style={[
              type.mono,
              {
                color: colors.foreground,
                borderWidth: border.regular,
                borderColor: typedInvalid ? colors.destructive : colors.input,
                borderRadius: radius.button,
                paddingHorizontal: space.md,
                paddingVertical: space.md,
              },
            ]}
          />
          {typedInvalid ? (
            <Text style={[type.caption, { color: colors.destructive }]}>
              {copy.fly.manualInvalid}
            </Text>
          ) : null}
          {/* THE verb this screen exists for — «¿puedo volar aquí?» is a
              question you ask about a point, and this is the asking. It was an
              `outline` among five other outlines, so the screen had no filled
              action at all: rule (a) says one per screen, and an index with
              none is legitimate while a screen with a verb is not. */}
          <StudioButton
            label={copy.fly.manualSubmit}
            onPress={submitTyped}
            disabled={typed.trim().length === 0}
          />
        </View>
      </View>

      {point ? (
        <>
          {/* // 03 · ENAIRE. */}
          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={next()} label={copy.fly.airspaceLabel} />
            {/* The source and its date, in the kicker, per section. */}
            <Text style={[type.metaXs, { color: colors.mutedForeground, marginBottom: space.md }]}>
              {airspace ? copy.fly.airspaceSource : ''}
              {zoneList[0]?.updated
                ? `  ·  ${copy.fly.airspaceSourceBefore}${zoneList[0].updated.slice(0, 10)}`
                : ''}
            </Text>

            {/* THE MAP, NATIVE SINCE WAVE 70.
                It replaces nothing on this screen — there never was one here —
                and it answers the question the cards cannot: WHERE the polygons
                are relative to the point. The rings come from
                `/v1/geo/public/zones`, which is the only one of the two airspace
                routes that carries them as required, and their colour is the
                servAIS class through the same table the chips use.
                `src/locations/StaticMap.tsx` keeps every location card: this is
                the map somebody drags, not the picture of a place. */}
            <View style={{ marginBottom: space.md, gap: space.sm, alignItems: 'flex-start' }}>
              <MapView
                testID="fly-map"
                center={point}
                orthophoto={orthophoto}
                label={copy.map.flyLabel}
                loadingLabel={copy.map.loading}
                unavailableLabel={copy.map.unavailable}
              >
                <ZonesLayer zones={zones?.zones ?? []} />
              </MapView>
              <StudioButton
                label={orthophoto ? copy.map.orthophotoOff : copy.map.orthophotoOn}
                variant="row"
                onPress={() => setOrthophoto((on) => !on)}
              />
            </View>

            {failed.airspace ? (
              <Notice
                tone="bad"
                kicker={copy.common.problem}
                title={copy.fly.airspaceFailed}
                description={copy.fly.airspaceFailedBody}
                actionLabel={copy.fly.retry}
                onAction={() => void read(point)}
              />
            ) : airspace?.available === false ? (
              <Notice
                tone="bad"
                kicker={copy.common.problem}
                title={copy.fly.airspaceFailed}
                description={copy.fly.airspaceFailedBody}
              />
            ) : zoneList.length === 0 ? (
              <Notice
                tone="neutral"
                title={copy.fly.zonesNone}
                description={copy.fly.zonesNoneBody}
              />
            ) : (
              zoneList.map((zone) => {
                const limits = zoneLimits(zone);
                const demands = plainText(zone.message);
                const applies =
                  zone.applies_at_height === false
                    ? copy.fly.zoneDoesNotApply
                    : zone.applies_at_height === true
                      ? copy.fly.zoneApplies
                      : copy.fly.zoneCheck;
                return (
                  <Card
                    key={`${zone.identifier ?? ''}${zone.name ?? ''}`}
                    style={{ marginBottom: space.md }}
                  >
                    <View
                      style={{
                        flexDirection: 'row',
                        alignItems: 'center',
                        gap: space.sm,
                        flexWrap: 'wrap',
                      }}
                    >
                      {/* Two chips and they say two different things: the first is
                          the zone's CLASS, which is the severity the studio's map
                          colours by; the second is its TYPE, which is identity and
                          therefore always neutral. */}
                      <Chip label={zone.identifier ?? '—'} tone={zoneTone(zone, classes)} />
                      {zone.kind ? (
                        <Chip label={zoneKindLabel(zone.kind, copy.fly)} tone="neutral" />
                      ) : null}
                    </View>
                    <Text style={[type.heading, { color: colors.foreground, marginTop: space.sm }]}>
                      {zone.name ?? '—'}
                    </Text>
                    {limits ? (
                      <Text style={[type.monoSmall, { color: colors.foreground, marginTop: 4 }]}>
                        {limits}
                      </Text>
                    ) : null}
                    <Text
                      style={[
                        type.caption,
                        {
                          color:
                            zone.applies_at_height === false
                              ? colors.mutedForeground
                              : colors.foreground,
                          marginTop: space.sm,
                        },
                      ]}
                    >
                      {applies}
                    </Text>
                    {zone.applies_at_height === null ? (
                      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: 4 }]}>
                        {copy.fly.zoneCheckWhy}
                      </Text>
                    ) : null}
                    {/* What the zone DEMANDS, verbatim from ENAIRE with its markup
                        removed. Never paraphrased. */}
                    {demands ? (
                      <>
                        <Divider spacing={space.md} />
                        <Text style={[type.caption, { color: colors.foreground }]}>{demands}</Text>
                      </>
                    ) : null}
                    {zone.contact?.authority ? (
                      <Text
                        style={[
                          type.metaXs,
                          { color: colors.mutedForeground, marginTop: space.md },
                        ]}
                      >
                        {copy.fly.contactLabel}
                        {'  ·  '}
                        {zone.contact.authority}
                      </Text>
                    ) : null}
                  </Card>
                );
              })
            )}

            {/* The terrain figure the AMSL floors were judged against, shown
                rather than hidden: it is a 90 m grid and the operator is the one
                who can tell it is wrong for their spot. */}
            {airspace?.terrain_elevation_m !== null &&
            airspace?.terrain_elevation_m !== undefined &&
            zoneList.some((zone) => (zone.lower_reference ?? '').toUpperCase() !== 'AGL') ? (
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {copy.fly.terrainBefore}
                {Math.round(airspace.terrain_elevation_m)} {copy.common.metresShort}
                {copy.fly.terrainAfter}
              </Text>
            ) : null}
          </View>

          {/* // 04 · The forecast for the hour it is now. */}
          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={next()} label={copy.fly.weatherLabel} />
            <Text style={[type.metaXs, { color: colors.mutedForeground, marginBottom: space.md }]}>
              {weather?.attribution ?? ''}
              {'  ·  '}
              {copy.fly.weatherHourBefore}
              {key.hour}
            </Text>

            {failed.weather || weather?.available === false ? (
              <Notice
                tone="bad"
                kicker={copy.common.problem}
                title={copy.fly.weatherFailed}
                description={copy.fly.weatherFailedBody}
                actionLabel={copy.fly.retry}
                onAction={() => void read(point)}
              />
            ) : (
              <>
                {/* The verdict, in the studio's own words and with the API's own
                    concerns underneath. */}
                {window ? (
                  <Notice
                    tone={weatherTone(window.worst)}
                    kicker={copy.fly.weatherVerdictKicker}
                    title={weatherSentence(window.worst, {
                      stop: copy.fly.weatherStop,
                      caution: copy.fly.weatherCaution,
                      clear: copy.fly.weatherClear,
                    })}
                  />
                ) : null}
                {(window?.concerns ?? []).map((concern) => (
                  <Text
                    key={`${concern.factor}${concern.severity}`}
                    style={[
                      type.caption,
                      {
                        color: concern.severity === 'STOP' ? colors.destructive : colors.foreground,
                        marginBottom: space.sm,
                      },
                    ]}
                  >
                    · {concern.message}
                  </Text>
                ))}

                {now ? (
                  <Card>
                    <Row
                      label={copy.fly.wind}
                      value={
                        now.wind_ms === null || now.wind_ms === undefined
                          ? '—'
                          : `${now.wind_ms} m/s`
                      }
                    />
                    <Row
                      label={copy.fly.gusts}
                      value={
                        now.gusts_ms === null || now.gusts_ms === undefined
                          ? '—'
                          : `${now.gusts_ms} m/s`
                      }
                    />
                    <Row
                      label={copy.fly.rain}
                      value={
                        now.precipitation_probability === null ||
                        now.precipitation_probability === undefined
                          ? '—'
                          : `${now.precipitation_probability} %`
                      }
                    />
                    <Row
                      label={copy.fly.visibility}
                      value={
                        now.visibility_m === null || now.visibility_m === undefined
                          ? '—'
                          : `${(now.visibility_m / 1000).toFixed(1)} km`
                      }
                    />
                    <Row
                      label={copy.fly.temperature}
                      value={
                        now.temperature_c === null || now.temperature_c === undefined
                          ? '—'
                          : `${now.temperature_c} °C`
                      }
                      divider={false}
                    />
                  </Card>
                ) : (
                  <Text style={[type.caption, { color: colors.mutedForeground }]}>
                    {copy.fly.weatherNoHour}
                  </Text>
                )}

                {/* Said once, under the figures, verbatim from the studio. */}
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}
                >
                  {copy.fly.weatherCeiling}
                </Text>
              </>
            )}
          </View>

          {/* // 05 · The PLANET, not this point. */}
          {kp ? (
            <View style={{ marginBottom: space.xl }}>
              <SectionHeader n={next()} label={copy.fly.kp.label} />
              <Text
                style={[type.metaXs, { color: colors.mutedForeground, marginBottom: space.md }]}
              >
                {kp.attribution}
              </Text>
              {kp.available && kp.kp !== null && kp.kp !== undefined ? (
                <Card>
                  <Text style={[type.display, { color: colors.foreground, fontSize: 24 }]}>
                    Kp {Number.isInteger(kp.kp) ? kp.kp : kp.kp.toFixed(2)}
                  </Text>
                  <Text style={[type.caption, { color: colors.mutedForeground, marginTop: 4 }]}>
                    {copy.fly.kp.scaleLabel}
                    {': '}
                    {kp.scale && kp.scale in copy.fly.kp.scales
                      ? copy.fly.kp.scales[kp.scale as keyof typeof copy.fly.kp.scales]
                      : copy.fly.kp.quiet}
                  </Text>
                  {kp.observed_at ? (
                    <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: 4 }]}>
                      {copy.fly.kp.observedBefore}
                      {kp.observed_at}
                      {copy.fly.kp.observedAfter}
                    </Text>
                  ) : null}
                </Card>
              ) : (
                <Notice
                  tone="neutral"
                  kicker={copy.fly.kp.unavailableLabel}
                  title={copy.fly.kp.unavailableBody}
                />
              )}
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
                {copy.fly.kp.explanation}
              </Text>
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {copy.fly.kp.planetary}
              </Text>
              {/* No traffic light is derived from this figure, and the sentence
                  that says why is the studio's own. */}
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {copy.fly.kp.ceiling}
              </Text>
            </View>
          ) : null}

          {/* // 06 · Airfields and protected spaces. */}
          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={next()} label={copy.fly.nearbyLabel} />

            <Kicker label={copy.fly.aerodromesLabel} />
            <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: 4 }]}>
              {aerodromes?.attribution ?? ''}
              {aerodromes?.dataset_vintage ? `  ·  ${aerodromes.dataset_vintage}` : ''}
            </Text>
            {(aerodromes?.aerodromes ?? []).length === 0 ? (
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {copy.fly.aerodromesNone}
              </Text>
            ) : (
              (aerodromes?.aerodromes ?? []).map((field) => (
                <Card
                  key={`${field.icao ?? field.name}`}
                  style={{ marginTop: space.sm, paddingVertical: space.md }}
                >
                  <View
                    style={{
                      flexDirection: 'row',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: space.md,
                    }}
                  >
                    <View style={{ flexShrink: 1 }}>
                      <Text style={[type.monoSmall, { color: colors.foreground }]}>
                        {field.icao ?? '—'}
                      </Text>
                      <Text style={[type.caption, { color: colors.mutedForeground }]}>
                        {field.name}
                      </Text>
                      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                        {field.kind === 'HP'
                          ? copy.fly.aerodromeHeliport
                          : copy.fly.aerodromeAerodrome}
                        {field.city ? `  ·  ${field.city}` : ''}
                      </Text>
                    </View>
                    <Text style={[type.monoSmall, { color: colors.mutedForeground }]}>
                      {field.distance_km.toFixed(1)} km
                    </Text>
                  </View>
                  {/* The whole published table, approach first, exactly as the
                      studio prints it — and the notation is said, because a
                      channel designator is not the carrier. */}
                  {field.frequencies.map((frequency) => (
                    <Text
                      key={`${frequency.kind}${frequency.value}`}
                      style={[type.metaXs, { color: colors.foreground, marginTop: 4 }]}
                    >
                      {frequency.kind}
                      {'  '}
                      {frequency.value}
                      {frequency.notation === 'MHZ' ? ' MHz' : ''}
                    </Text>
                  ))}
                </Card>
              ))
            )}

            <View style={{ marginTop: space.lg }}>
              <Kicker label={copy.fly.protectedLabel} />
              <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: 4 }]}>
                {protectedAreas?.attribution ?? ''}
                {protectedAreas?.dataset_vintage ? `  ·  ${protectedAreas.dataset_vintage}` : ''}
              </Text>
              {/* `available: false` is «we could not ask» and is NEVER rendered as
                  «not protected» — the one answer that route must never give. */}
              {protectedAreas === null || protectedAreas.available === false ? (
                <View style={{ marginTop: space.sm }}>
                  <Notice
                    tone="warn"
                    kicker={copy.common.problem}
                    title={copy.fly.protectedUnavailable}
                  />
                </View>
              ) : protectedAreas.areas.length === 0 ? (
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}
                >
                  {copy.fly.protectedNone}
                </Text>
              ) : (
                <>
                  {protectedAreas.areas.map((area) => (
                    <Card
                      key={`${area.source}${area.name}`}
                      style={{ marginTop: space.sm, paddingVertical: space.md }}
                    >
                      <Text style={[type.body, { color: colors.foreground }]}>{area.name}</Text>
                      {area.designation ? (
                        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                          {area.designation}
                        </Text>
                      ) : null}
                      {area.authority ? (
                        <Text
                          style={[type.caption, { color: colors.mutedForeground, marginTop: 4 }]}
                        >
                          {copy.fly.contactLabel}
                          {'  ·  '}
                          {area.authority}
                        </Text>
                      ) : null}
                    </Card>
                  ))}
                  {/* Overflying a protected space is not forbidden: it needs the
                      manager's authorisation, which is why WHO to ask is what is
                      shown. RD 1180/2018 art. 19.2. */}
                  <Text
                    style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}
                  >
                    {copy.fly.protectedNoneBody}
                  </Text>
                </>
              )}
            </View>

            {/* The last word is theirs, and the screen says so by linking out. */}
            <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.lg }]}>
              {copy.fly.openEnaire}
              {'  ·  '}
              {airspace?.viewer_url ?? 'https://drones.enaire.es/'}
            </Text>
          </View>
        </>
      ) : null}
    </Screen>
  );
}
