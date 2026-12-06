// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { useCallback, useMemo, useState } from 'react';
import { RefreshControl, Text, TextInput, View } from 'react-native';
import {
  type EquipmentModel,
  onlyAircraft,
  type SpecLabels,
  search,
  specsOf,
} from '@/catalogue/model';
import type { Locale } from '@/i18n';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Divider,
  EmptyState,
  Kicker,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Row,
  Screen,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * CATÁLOGO — what one can fly with, and what it demands.
 *
 * Mirrors `apps/web/src/pages/studio/catalogo/index.astro`. On a 393 pt phone the
 * web's two columns — a scrolling list of models beside a ficha — do not fit, so the
 * shape becomes a single list of cards whose ficha folds open in place. Nothing is
 * fetched for a ficha: `GET /v1/equipment-models` already answers with every field
 * that screen paints, `open_category` included.
 *
 * ## The search filters LOCALLY, and the route has no query parameter
 *
 * That is not a shortcut: this is reference data, the same for every studio, ordered
 * by the API, and asking again per keystroke would be a request per letter for a
 * list already in hand. The web does it with a `GET` form because it re-renders on
 * the server; here the state is a `TextInput`.
 *
 * ## What is NOT this app's to write
 *
 * The whole `open_category` block. The summary, the two sentences and the
 * requirement lines are composed by the permit engine and painted as they arrive —
 * the frontier is not this screen's to cross. What IS in the catalogue is the
 * sentence above them (`derivedGap`), and it goes ABOVE and not in small print: this
 * summary is derived from the weight and the class marking alone, so without that
 * line «el régimen es A1» reads as «this flight is fine», which is issue #223.
 */
export default function CatalogueScreen() {
  const { client, copy, locale, state } = useSession();
  const { border, colors, font, radius, space, touch, type } = useTheme();

  const [models, setModels] = useState<EquipmentModel[] | null>(null);
  const [query, setQuery] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    // `null` is a TRANSPORT failure and nothing else: `openapi-fetch` REJECTS with
    // no line, and a catalogue already on screen stays readable.
    const answer = await client.GET('/v1/equipment-models').catch(() => null);
    if (!answer) {
      setOffline(true);
      return;
    }
    if (answer.error || !answer.data) {
      setOffline(false);
      setError(copy.catalogue.failed);
      return;
    }
    setOffline(false);
    setError(null);
    setModels(answer.data);
  }, [client, copy]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  const aircraft = useMemo(() => onlyAircraft(models ?? []), [models]);
  const shown = useMemo(() => search(aircraft, query), [aircraft, query]);

  if (models === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const words = copy.catalogue;
  const countLine = `${shown.length} ${shown.length === 1 ? words.countOne : words.countMany}`;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && aircraft.length > 0} />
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
      <PageHeader n="01" kicker={words.kicker} title={words.title} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
        {words.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && aircraft.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      {aircraft.length === 0 ? (
        error || offline ? null : (
          <EmptyState title={words.empty} description={words.emptyBody} />
        )
      ) : (
        <>
          <TextInput
            value={query}
            onChangeText={setQuery}
            placeholder={words.searchPlaceholder}
            placeholderTextColor={colors.mutedForeground}
            accessibilityLabel={words.searchLabel}
            autoCapitalize="none"
            autoCorrect={false}
            // `search` and not `default`: iOS draws the clear button and a «Buscar»
            // return key, which is what a field that filters as you type wants.
            returnKeyType="search"
            clearButtonMode="while-editing"
            style={{
              borderWidth: border.regular,
              borderColor: colors.input,
              borderRadius: radius.button,
              color: colors.foreground,
              backgroundColor: colors.card,
              minHeight: touch,
              paddingHorizontal: space.md,
              paddingVertical: space.sm,
              fontFamily: font.text,
              fontSize: 15,
            }}
          />
          <View style={{ marginTop: space.md, marginBottom: space.md }}>
            <Kicker label={countLine} />
          </View>

          {query.trim() && shown.length > 0 ? (
            <StudioButton
              label={words.clearFilter}
              variant="quiet"
              onPress={() => setQuery('')}
              style={{ alignSelf: 'flex-start', marginBottom: space.md }}
            />
          ) : null}

          {shown.length === 0 ? (
            <EmptyState
              title={`${words.noMatchBefore}${query.trim()}${words.noMatchAfter}`}
              actionLabel={words.clearFilter}
              onAction={() => setQuery('')}
            />
          ) : (
            shown.map((model) => <ModelCard key={model.id} model={model} locale={locale} />)
          )}
        </>
      )}
    </Screen>
  );
}

/**
 * One aircraft, with its ficha one press away.
 *
 * Top level and not nested inside the screen: a component declared inside another is
 * a NEW type on every render, so every keystroke of the search would unmount the
 * whole list and close whatever ficha was open.
 *
 * **There is no photograph.** `GET /v1/equipment-models/{id}/image` is served behind
 * the credential, so an `<Image>` would need the token in a header — which
 * `openBrowserAsync` cannot carry and `Image` does not offer as a first-class
 * source; `src/papers/file.ts` already wrote down that trap for a document. The
 * card says so with the catalogue's own words rather than drawing a broken frame.
 */
function ModelCard({ model, locale }: { model: EquipmentModel; locale: Locale }) {
  const { copy } = useSession();
  const { colors, space, type, touch } = useTheme();
  const [open, setOpen] = useState(false);
  const words = copy.catalogue;

  const labels: SpecLabels = {
    year: words.year,
    weight: words.weight,
    classMarking: words.classMarking,
    unmarked: words.unmarked,
    endurance: words.endurance,
    topSpeed: words.topSpeed,
    windLimit: words.windLimit,
    temperature: words.temperature,
    temperatureJoin: words.temperatureJoin,
    ingress: words.ingress,
    classNote: words.classNote,
  };
  const specs = specsOf(model, labels, (value) => decimals(value, locale));

  return (
    <Card
      onPress={() => setOpen((was) => !was)}
      accessibilityLabel={`${model.brand} ${model.model}`}
      style={{ marginBottom: space.sm, minHeight: touch }}
    >
      <Text style={[type.meta, { color: colors.mutedForeground }]}>{model.brand}</Text>
      <Text style={[type.heading, { color: colors.foreground, marginTop: space.xs }]}>
        {model.model}
      </Text>
      {/* THE TWO FACTS THAT DECIDE THE REGIME, on the closed card. The web's list
          column carries make and model alone because its ficha sits right beside it;
          on a phone the ficha is a press away, so a card with two words is a card
          nobody can scan. These two are the ones `open_category` is derived from and
          the only ones that are never absent — `weight_g` is `NOT NULL` and an
          unmarked aircraft says so, because that is a REGIME and not a missing
          figure.

          The marking goes BARE here and keeps its note inside the ficha: «135 g · C0
          · menos de 250 g» puts two weights on one line and reads as a contradiction
          — measured by looking at it. */}
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {`${model.weight_g} g · ${model.eas_class ?? words.unmarked}`}
      </Text>

      {open ? (
        <View style={{ marginTop: space.sm }}>
          <Divider />
          {specs.map((spec, index) => (
            <Row
              key={spec.label}
              label={spec.label}
              value={spec.value}
              stacked={false}
              divider={index < specs.length - 1}
            />
          ))}

          {model.open_category ? (
            <View style={{ marginTop: space.lg }}>
              {/* Painted as the engine composed it. */}
              <Text style={[type.body, { color: colors.foreground }]}>
                {model.open_category.summary}
              </Text>
              {/* Up here and NOT in the small print at the end: without this line the
                  summary reads as a verdict about a flight. */}
              {/* `caption` and not `meta`: `.text-meta` is mono, uppercase and wide-tracked,
                  which the brand reserves for LABELS — four lines of prose in that register
                  is a wall, measured by looking at it on the simulator. The web sets the same
                  sentence in `text-xs text-muted-foreground`. */}
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {words.derivedGap}
              </Text>

              <View style={{ marginTop: space.lg }}>
                <Text style={[type.meta, { color: colors.mutedForeground }]}>
                  {words.openCategory}
                </Text>
                <Text style={[type.heading, { color: colors.foreground, marginTop: space.xs }]}>
                  {words.cityHeading}
                </Text>
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                >
                  {model.open_category.city}
                </Text>
              </View>

              <View style={{ marginTop: space.lg }}>
                <Text style={[type.meta, { color: colors.mutedForeground }]}>
                  {words.openCategory}
                </Text>
                <Text style={[type.heading, { color: colors.foreground, marginTop: space.xs }]}>
                  {words.fieldHeading}
                </Text>
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                >
                  {model.open_category.field}
                </Text>
              </View>

              {model.open_category.requirements.length > 0 ? (
                <View style={{ marginTop: space.lg }}>
                  <Text style={[type.meta, { color: colors.mutedForeground }]}>
                    {words.requirements}
                  </Text>
                  {model.open_category.requirements.map((requirement) => (
                    <Text
                      key={requirement}
                      style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                    >
                      {`· ${requirement}`}
                    </Text>
                  ))}
                </View>
              ) : null}
            </View>
          ) : null}

          <Divider />
          {/* The same warning as the rest of the product: curated against the maker's
              spec sheet, and not advice. */}
          <Text style={[type.caption, { color: colors.mutedForeground }]}>{words.disclaimer}</Text>
          {model.reviewed_at ? (
            <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
              {`${words.reviewed} ${model.reviewed_at}`}
            </Text>
          ) : null}
          {model.has_image ? null : (
            <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
              {words.noPhoto}
            </Text>
          )}
          {model.source_url ? (
            <StudioButton
              label={words.officialSheet}
              variant="row"
              glyph="out"
              onPress={() => void WebBrowser.openBrowserAsync(model.source_url as string)}
              style={{ alignSelf: 'flex-start', marginTop: space.sm }}
            />
          ) : null}
        </View>
      ) : null}

      <StudioButton
        label={open ? words.close : words.open}
        variant="row"
        glyph={open ? undefined : 'go'}
        onPress={() => setOpen((was) => !was)}
        style={{ alignSelf: 'flex-start', marginTop: space.sm }}
      />
    </Card>
  );
}

/**
 * A wind limit, with one decimal and the reader's separator.
 *
 * Wrapped like everything in `src/format.ts` and for the same reason: `Intl` needs
 * ICU and this product has already been bitten by its absence, silently. The
 * fallback is the plain number — worse-looking, never wrong. The decimals are FIXED
 * at one, which is what `formatDecimals` does on the web: a figure whose comma moves
 * between rows is a figure nobody can compare.
 */
function decimals(value: number, locale: Locale): string {
  try {
    return new Intl.NumberFormat(locale === 'es' ? 'es-ES' : 'en-GB', {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    }).format(value);
  } catch {
    return value.toFixed(1);
  }
}
