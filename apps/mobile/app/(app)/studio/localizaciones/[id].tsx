// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { formatPoint, plainText } from '@/fly/point';
import { formatCount } from '@/format';
import {
  areaTone,
  CONDITION_BOXES,
  hectares,
  type Location,
  type LocationArea,
  type LocationAssessment,
  labelOr,
  measuredArea,
  type ProtectedOverlap,
  percent,
  sourceChip,
  type ZoneOverlap,
} from '@/locations/model';
import { StaticMap } from '@/locations/StaticMap';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  Divider,
  EmptyState,
  Kicker,
  Loading,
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
 * THE ZONE OF OPERATION of one location — «zona de actuación» — read on a phone.
 *
 * Mirrors `apps/web/src/pages/studio/localizaciones/[id].astro` (issue #260, wave
 * 65c). What does NOT come across is the half of that screen that is a FORM:
 * drawing a polygon with a thumb over a 345-point square is not the same gesture,
 * and the override — the one write in this area with legal weight, because it is
 * what the permit engine reads — is a decision somebody takes with the record in
 * front of them. So this screen READS and says where the record is edited, which
 * is the frontier `src/locations/model.ts` writes down.
 *
 * ## The three reads, and the one that is allowed to fail
 *
 * The location and its areas are OURS. The assessment is a call to ENAIRE and to
 * MITECO per area, so it goes in the same round of `allSettled` and its failure
 * costs the sections that depend on it and nothing else — `[id].astro` writes the
 * same sentence: «a provider's bad minute must not take the page with it», and
 * `null` renders as «we could not ask» and never as «nothing is on record».
 *
 * ## The map, and why it is a picture and not an engine
 *
 * `src/locations/tiles.ts` carries the measurement that chose a composed PNOA
 * raster grid over a `WebView` and over a native MapLibre, with the numbers. The
 * ring colours and the fill opacity are the web's own values, and the tone of each
 * area is decided by the same rule `[id].astro` decides it with.
 */
export default function LocationScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();
  const params = useLocalSearchParams<{ id?: string }>();
  const id = params.id ?? '';
  const words = copy.locations;

  const [location, setLocation] = useState<Location | null>(null);
  const [areas, setAreas] = useState<LocationArea[] | null>(null);
  const [assessment, setAssessment] = useState<LocationAssessment | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    if (!id) return;
    const answers = await Promise.allSettled([
      client.GET('/v1/locations/{location_id}', { params: { path: { location_id: id } } }),
      client.GET('/v1/locations/{location_id}/areas', { params: { path: { location_id: id } } }),
      client.GET('/v1/locations/{location_id}/assessment', {
        params: { path: { location_id: id } },
      }),
    ]);
    const [row, shapes, crossing] = answers;

    // The band is raised only when EVERY call rejected: one dead route with the
    // rest answering is not «no tienes cobertura» — the fly screen's rule.
    setOffline(answers.every((answer) => answer.status === 'rejected'));

    if (row.status === 'rejected') return;
    if (row.value.error || !row.value.data) {
      setError(words.failed);
      return;
    }
    setError(null);
    setLocation(row.value.data);
    setAreas(shapes.status === 'fulfilled' ? (shapes.value.data ?? null) : null);
    setAssessment(crossing.status === 'fulfilled' ? (crossing.value.data ?? null) : null);
  }, [client, id, words]);

  // On MOUNT and not on focus: the record of a location does not change while
  // somebody is looking at another screen — nothing on this phone writes it.
  useEffect(() => {
    void load();
  }, [load]);

  if (location === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const shapes = areas ?? [];
  const point =
    location?.lat != null && location?.lon != null
      ? { lat: location.lat, lon: location.lon }
      : null;
  const reason = labelOr(words.reasons, assessment?.reason_key);

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && location !== null} />
        </>
      }
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          tintColor={colors.mutedForeground}
          onRefresh={() => {
            setRefreshing(true);
            void load().finally(() => setRefreshing(false));
          }}
        />
      }
      footer={
        <>
          <StudioButton
            label={words.flyHere}
            glyph="go"
            onPress={() =>
              // The point travels now: `app/(app)/fly.tsx` reads `?lat&lon` and
              // answers about THAT coordinate, saying so in its own `02` section.
              // Without a coordinate on this location the bare route is still
              // right — the fly screen then does what it always did and asks the
              // phone where it is.
              router.push(
                (point ? `/(app)/fly?lat=${point.lat}&lon=${point.lon}` : '/(app)/fly') as Href,
              )
            }
          />
          <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
            {words.flyHereNote}
          </Text>
        </>
      }
    >
      <PageHeader n="01" kicker={words.detailKicker} title={location?.name ?? words.title} />

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && location === null ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      {location ? (
        <>
          <Card style={{ marginBottom: space.xl }}>
            <Row
              label={words.environment}
              value={words.environments[location.environment]}
              mono={false}
            />
            <Row label={words.region} value={location.region || words.noRegion} mono={false} />
            <Row
              label={words.coordinates}
              value={point ? formatPoint(point.lat, point.lon) : words.noCoordinates}
            />
            {location.notes ? (
              <Row label={words.notes} value={location.notes} mono={false} divider={false} />
            ) : null}
          </Card>

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n="02" label={words.mapTitle} />
            <Card>
              <StaticMap
                rings={shapes.map((area) => ({
                  id: area.id,
                  ring: area.ring,
                  tone: areaTone(measuredArea(assessment, area.id)),
                }))}
                point={point}
                emptyLabel={words.mapEmpty}
                label={words.mapLabel}
              />
            </Card>
          </View>

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n="03" label={words.areasTitle} />
            {shapes.length === 0 ? (
              <EmptyState title={words.areasEmpty} description={words.areasEmptyBody} />
            ) : (
              <>
                {shapes.map((area) => (
                  <AreaCard key={area.id} area={area} assessment={assessment} />
                ))}
                <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
                  {words.editedInStudio}
                </Text>
              </>
            )}
          </View>

          {shapes.length > 0 ? (
            <View style={{ marginBottom: space.xl }}>
              <SectionHeader n="04" label={words.assessmentTitle} />
              {/* A caveat is said ONCE over the whole screen and never per ring. */}
              {reason ? <Notice tone="info" title={reason} /> : null}
              {!assessment ? (
                <Notice
                  tone="warn"
                  kicker={copy.common.problem}
                  title={
                    words.reasons['location_areas.zones.unreachable'] ?? copy.common.networkDown
                  }
                  actionLabel={words.retry}
                  onAction={() => void load()}
                />
              ) : (
                <Assessment assessment={assessment} />
              )}
            </View>
          ) : null}

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n="05" label={words.conditionsTitle} />
            <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
              {words.conditionsLead}
            </Text>
            <Card>
              <View style={{ marginBottom: space.md }}>
                <Chip
                  label={words.sources[location.conditions_source]}
                  tone={sourceChip(location.conditions_source, words)?.tone ?? 'neutral'}
                />
              </View>
              {CONDITION_BOXES.map((box, index) => {
                const measured = assessment?.conditions.measured;
                const value = `${words.storedPrefix}: ${location[box] ? '✓' : '—'}${
                  measured ? ` · ${words.measuredPrefix}: ${measured[box] ? '✓' : '—'}` : ''
                }`;
                return (
                  <Row
                    key={box}
                    label={words.boxes[box]}
                    value={value}
                    divider={index < CONDITION_BOXES.length - 1}
                  />
                );
              })}
            </Card>
            {assessment?.conditions.differs ? (
              <View style={{ marginTop: space.md }}>
                <Notice tone="bad" kicker={copy.common.problem} title={words.differs} />
              </View>
            ) : null}
            {location.override_reason ? (
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
                {location.override_reason}
              </Text>
            ) : null}
          </View>
        </>
      ) : null}
    </Screen>
  );
}

/** One stored area, with the zones it crosses under its name — the web's layout. */
function AreaCard({
  area,
  assessment,
}: {
  area: LocationArea;
  assessment: LocationAssessment | null;
}) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.locations;
  const measured = measuredArea(assessment, area.id);
  const tone = areaTone(measured);

  return (
    <Card style={{ marginBottom: space.sm }}>
      <Text style={[type.heading, { color: colors.foreground }]}>{area.name}</Text>
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {hectares(area.area_m2, locale, words.hectaresShort)}
      </Text>
      {measured && measured.zones.length > 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {measured.zones
            .map(
              (zone) =>
                `${zone.name ?? '—'} · ${percent(zone.coverage, locale)} · ${
                  labelOr(words.bands, zone.band) ?? ''
                }`,
            )
            .join(' — ')}
        </Text>
      ) : null}
      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        <Chip label={words.kinds[area.kind]} />
        {/* The tone rides on a chip with a WORD, never on a colour alone: the ring
            on the map above carries the same tone, and `DESIGN.md` requires the
            label wherever a colour says something. `ok` — nothing on record — is
            the ordinary case and wears no chip, so the ones that do are read. */}
        {tone === 'info' || tone === 'warn' || tone === 'bad' ? (
          <Chip label={words.areaTones[tone]} tone={tone} />
        ) : null}
      </View>
    </Card>
  );
}

/** What is on record over the zone: worst case, zones, protected spaces, sources. */
function Assessment({ assessment }: { assessment: LocationAssessment }) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.locations;

  return (
    <>
      <Card style={{ marginBottom: space.md }}>
        <Text style={[type.meta, { color: colors.mutedForeground }]}>{words.worstTitle}</Text>
        <Text style={[type.body, { color: colors.foreground, marginTop: space.xs }]}>
          {assessment.worst_case.limit_basis === 'ZONE'
            ? `${words.limitZone} ${assessment.worst_case.limit_zone ?? '—'} · ${formatCount(
                assessment.worst_case.limit_m,
                locale,
              )} m AGL`
            : words.limitCatalogue}
        </Text>
      </Card>

      <Kicker label={words.zonesTitle} />
      {assessment.zones.length === 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {words.zonesNone}
        </Text>
      ) : (
        <View style={{ marginTop: space.sm }}>
          {assessment.zones.map((zone, index) => (
            <ZoneLine key={zone.identifier ?? `${zone.name}-${index}`} zone={zone} />
          ))}
        </View>
      )}

      <View style={{ marginTop: space.lg }}>
        <Kicker label={words.protectedTitle} />
        {assessment.protected_areas.length === 0 ? (
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
            {words.protectedNone}
          </Text>
        ) : (
          <View style={{ marginTop: space.sm }}>
            {/* No id travels on a `ProtectedOverlapOut`, so the key is the row's
                own facts: MITECO's designation, its name and its coverage. An
                index would reorder the list under a re-read. */}
            {assessment.protected_areas.map((overlap) => (
              <ProtectedLine
                key={`${overlap.source}-${overlap.designation_code}-${overlap.name}`}
                overlap={overlap}
              />
            ))}
          </View>
        )}
      </View>

      <Divider />
      {/* The attributions are a LICENCE condition wherever the data is shown, and
          they carry their vintage: a source without its date is an assertion. */}
      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{assessment.attribution}</Text>
      <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {words.attributionPrefix} {assessment.protected_attribution}
        {assessment.protected_as_of ? `${words.vintagePrefix}${assessment.protected_as_of}` : ''}
      </Text>
      <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {words.enaireViewer}
      </Text>
    </>
  );
}

function ZoneLine({ zone }: { zone: ZoneOverlap }) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.locations;
  // ENAIRE's `message` is HTML and it is printed as TEXT, with its paragraph
  // breaks kept: `plainText` (the fly screen's) is where that measurement lives.
  const message = plainText(zone.message);

  return (
    <View
      style={{
        borderLeftWidth: 2,
        borderLeftColor: colors.border,
        paddingLeft: space.md,
        marginBottom: space.md,
      }}
    >
      <Text style={[type.body, { color: colors.foreground }]}>
        {zone.name ?? zone.identifier ?? '—'}
      </Text>
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {words.coveragePrefix} {percent(zone.coverage, locale)} ·{' '}
        {labelOr(words.bands, zone.band) ?? ''}
        {zone.lower_limit ? ` · ${words.lowerPrefix} ${zone.lower_limit}` : ''}
        {zone.upper_limit ? ` · ${words.upperPrefix} ${zone.upper_limit}` : ''}
        {zone.updated_at ? ` · ${words.updatedPrefix} ${zone.updated_at.slice(0, 10)}` : ''}
      </Text>
      {message ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {message}
        </Text>
      ) : null}
    </View>
  );
}

function ProtectedLine({ overlap }: { overlap: ProtectedOverlap }) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.locations;

  return (
    <View
      style={{
        borderLeftWidth: 2,
        borderLeftColor: colors.border,
        paddingLeft: space.md,
        marginBottom: space.md,
      }}
    >
      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
        {overlap.designation_code ?? overlap.source}
      </Text>
      <Text style={[type.body, { color: colors.foreground, marginTop: space.xs }]}>
        {overlap.name}
      </Text>
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {words.coveragePrefix} {percent(overlap.coverage, locale)} ·{' '}
        {labelOr(words.bands, overlap.band) ?? ''}
        {overlap.authority ? ` · ${words.authorityPrefix} ${overlap.authority}` : ''}
      </Text>
    </View>
  );
}
