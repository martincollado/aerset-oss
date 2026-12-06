// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { formatPoint } from '@/fly/point';
import { conditionTags, type Location, sourceChip } from '@/locations/model';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  EmptyState,
  Kicker,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Screen,
  StudioHeader,
} from '@/ui';

/**
 * LOCALIZACIONES — the studio's places, read on a phone.
 *
 * Mirrors `apps/web/src/pages/studio/localizaciones/index.astro`. Since wave 65c a
 * location is a ZONE with areas, so this list is the header of each zone and the
 * shape lives on the sheet: name, surroundings, the three condition chips and
 * where those three came from, plus how many areas it has.
 *
 * ## The web's `<table>` becomes cards, and the dash is a FACT
 *
 * The row prints `—` for «none of the three», because an empty cell reads as
 * «nobody has looked at this row» — which is exactly what the `conditions_source`
 * chip beside it exists to tell apart (issue #260). `Row` is not used here: at
 * 393 pt a four-column table is a card, and the values on this screen are a name,
 * a word and a coordinate rather than a column of figures to line up.
 *
 * ## The count of areas costs one read per location, and it is worth it
 *
 * `GET /v1/locations` does not carry it — `LocationOut` is the header row and
 * nothing else, checked in `routes/locations.py` — so the areas are asked for per
 * location, in ONE round of `allSettled`. The web pays the same shape for MITECO
 * on this screen. What is NOT asked for here is the assessment: that is a call to
 * ENAIRE per area, and putting it behind every row of a list somebody opened to
 * read is what `[id].astro` refuses to do for the same reason.
 *
 * A count that could not be read is `null` and prints «sin áreas» nowhere: it
 * prints nothing, because «this zone has no areas» and «we could not ask» are two
 * different sentences and only one of them is about the location.
 */
export default function LocationsScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [locations, setLocations] = useState<Location[] | null>(null);
  const [areas, setAreas] = useState<Record<string, number>>({});
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    let list: Location[];
    try {
      const answer = await client.GET('/v1/locations');
      if (answer.error || !answer.data) {
        setOffline(false);
        setError(copy.locations.failed);
        return;
      }
      list = answer.data;
    } catch {
      // The page STAYS: the logbook's header says why a lost aerial does not
      // throw away what the phone is already holding.
      setOffline(true);
      return;
    }

    setOffline(false);
    setError(null);
    setLocations(list);

    const counts = await Promise.allSettled(
      list.map((location) =>
        client.GET('/v1/locations/{location_id}/areas', {
          params: { path: { location_id: location.id } },
        }),
      ),
    );
    const next: Record<string, number> = {};
    counts.forEach((answer, index) => {
      const location = list[index];
      if (!location) return;
      if (answer.status === 'fulfilled' && answer.value.data) {
        next[location.id] = answer.value.data.length;
      }
    });
    setAreas(next);
  }, [client, copy]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (locations === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const rows = locations ?? [];
  const countLine = `${rows.length} ${
    rows.length === 1 ? copy.locations.countLocation : copy.locations.countLocations
  }`;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner
            label={copy.locations.offlineBanner}
            visible={offline && rows.length > 0}
          />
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
    >
      <PageHeader n="01" kicker={copy.locations.kicker} title={copy.locations.title} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
        {copy.locations.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.locations.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={copy.locations.offlineBanner}
          actionLabel={copy.locations.retry}
          onAction={() => void load()}
        />
      ) : null}

      {rows.length === 0 ? (
        error || offline ? null : (
          // No action: nothing on this phone can create a location, so the way
          // out is the sentence and not a button to a door that is not here.
          <EmptyState title={copy.locations.empty} description={copy.locations.emptyBody} />
        )
      ) : (
        <>
          <View style={{ marginBottom: space.md }}>
            <Kicker label={countLine} />
          </View>
          {rows.map((location) => (
            <LocationCard
              key={location.id}
              location={location}
              areaCount={areas[location.id] ?? null}
              onPress={() =>
                // The cast happens at the ONE push site, which is the rule
                // `src/studio/sections.ts` writes down: `expo-router`'s typed
                // hrefs come out of a generated, git-ignored file.
                router.push(`/(app)/studio/localizaciones/${location.id}` as Href)
              }
            />
          ))}
        </>
      )}
    </Screen>
  );
}

/**
 * One zone, as a card. Top level for the reason `FlightCard` is: a component
 * declared inside another is a new type on every render, so the list would be
 * unmounted and rebuilt on every focus.
 */
function LocationCard({
  location,
  areaCount,
  onPress,
}: {
  location: Location;
  areaCount: number | null;
  onPress: () => void;
}) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.locations;

  const tags = conditionTags(location, words);
  const source = sourceChip(location.conditions_source, words);
  const point =
    location.lat != null && location.lon != null
      ? formatPoint(location.lat, location.lon)
      : words.noCoordinates;

  return (
    <Card onPress={onPress} accessibilityLabel={location.name} style={{ marginBottom: space.sm }}>
      <Text style={[type.heading, { color: colors.foreground }]}>{location.name}</Text>
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {words.environments[location.environment]}
        {location.region ? ` · ${location.region}` : ''}
      </Text>
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.sm }]}>
        {point}
      </Text>
      {location.notes ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {location.notes}
        </Text>
      ) : null}

      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        {tags.length === 0 ? <Chip label={words.noneTag} /> : null}
        {tags.map((label) => (
          <Chip key={label} label={label} />
        ))}
        {source ? <Chip label={source.label} tone={source.tone} /> : null}
        {areaCount !== null ? (
          <Chip label={`${areaCount} ${areaCount === 1 ? words.areaCountOne : words.areaCount}`} />
        ) : null}
      </View>
    </Card>
  );
}
