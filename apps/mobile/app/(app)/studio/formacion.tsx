// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  asHours,
  hasCrewRecord,
  type PilotHours,
  type Placement,
  windowsOf,
} from '@/training/model';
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
 * FORMACIÓN — the two halves of `apps/web/src/pages/studio/formacion.astro`.
 *
 * ## READ-ONLY, and it is not a shortcut: there is nothing on this screen to write
 *
 * The brief asked for training records with expiry chips and a minimal form if the
 * web allowed adding one. **It does not, and there is no record to add.** Measured
 * against the contract before writing a line: there is no `training` route, no
 * `training_records` table and no expiry for a course anywhere in `schema.ts`. What
 * that screen is, is a SPONSORED listing of schools plus the hours each person has
 * actually flown, read off the logbook — so this screen is read-only because both
 * halves are readings, and the summary at the top is not an expiry verdict but the
 * sentence that says these slots are paid for.
 *
 * ## The advertising label goes FIRST and on every card
 *
 * Not in small print at the foot, which is the studio's own decision and the harder
 * half of it: whoever comes in has to know in the first second what they are looking
 * at, and somebody may land here from a direct link having never read the lead. It
 * is what makes it defensible to show this inside a product that also says which
 * paperwork is compulsory.
 *
 * ## `null` is «we could not read it» and `[]` is «there is nothing here»
 *
 * Two facts, two sentences, and each half fails on its own — losing the hours cannot
 * take down the listing, and vice versa. With the array starting empty and a `catch`
 * swallowing, a placements endpoint that was down would tell whoever looked «todavía
 * no hay centros», i.e. a screen inventing something about the world on the one
 * section of the product that is commercial.
 */
export default function TrainingScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();

  const [offers, setOffers] = useState<Placement[] | null>(null);
  const [byPilot, setByPilot] = useState<PilotHours[] | null>(null);
  const [read, setRead] = useState(false);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    const [placements, stats] = await Promise.allSettled([
      client.GET('/v1/partners/placements/{surface}', {
        // `formacion` is the only sponsorable surface this app asks for, and
        // `partners.py` answers a non-sponsorable one with an EMPTY LIST rather than
        // a 404 — so «there are none» and «we could not ask» stay two answers.
        params: { path: { surface: 'formacion' } },
      }),
      // No window: `from`/`to` default to the last 365 days and the three windows
      // inside `by_pilot` are fixed regardless, so narrowing would only make the
      // answer's own `range` disagree with the figures it carries.
      client.GET('/v1/flights/stats'),
    ]);

    // No line at all on BOTH reads is the one case that is about the phone and not
    // about a section, so it is the only one that raises the band.
    setOffline(placements.status === 'rejected' && stats.status === 'rejected');

    if (placements.status === 'fulfilled' && placements.value.data) {
      setOffers(placements.value.data);
    } else {
      setOffers(null);
    }
    if (stats.status === 'fulfilled' && stats.value.data) {
      setByPilot(stats.value.data.by_pilot);
    } else {
      setByPilot(null);
    }
    setRead(true);
  }, [client]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (!read) return <Loading label={copy.common.loading} />;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={copy.training.offlineBanner} visible={offline} />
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
      <PageHeader n="01" kicker={copy.training.kicker} title={copy.training.title} />

      {/* The whole sentence, verbatim from the studio's catalogue, and the middle
          third is the one that cannot be softened: it says the centres pay us. */}
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
        {copy.training.leadBefore}
        <Text style={{ color: colors.foreground }}>{copy.training.leadSponsored}</Text>
        {copy.training.leadAfter}
      </Text>

      {offers === null ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.training.unavailable}
          actionLabel={copy.training.retry}
          onAction={() => void load()}
        />
      ) : offers.length === 0 ? (
        <EmptyState title={copy.training.empty} description={copy.training.emptyBody} />
      ) : (
        offers.map((offer) => <OfferCard key={offer.id} offer={offer} />)
      )}

      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
        {copy.training.disclaimer}
      </Text>

      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="02" label={copy.training.hoursKicker} />
        <Text style={[type.heading, { color: colors.foreground, marginBottom: space.xs }]}>
          {copy.training.hoursTitle}
        </Text>
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {copy.training.hoursLead}
        </Text>
        {/* Where the figures come from, and the sentence that has to stay honest: it
            counts everything written down, typed by hand or read from an import. */}
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {copy.training.hoursSourceNote}
        </Text>

        <View style={{ marginTop: space.md }}>
          {byPilot === null ? (
            <Notice
              tone="warn"
              kicker={copy.common.problem}
              title={copy.training.hoursUnavailable}
              actionLabel={copy.training.retry}
              onAction={() => void load()}
            />
          ) : byPilot.length === 0 ? (
            <EmptyState
              title={copy.training.hoursEmpty}
              description={copy.training.hoursEmptyBody}
            />
          ) : (
            <>
              <View style={{ marginBottom: space.md }}>
                <Kicker
                  label={`${byPilot.length} ${
                    byPilot.length === 1 ? copy.crew.countOne : copy.crew.countMany
                  }`}
                />
              </View>
              {byPilot.map((person) => (
                <PersonHours key={person.pilot_name} person={person} />
              ))}
            </>
          )}
        </View>

        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
          {copy.training.hoursMatchNote}
        </Text>
        {/* Under the figures and never in a footnote, because that is where somebody
            has just read a number and is about to decide with it. */}
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {copy.training.hoursCountedNotJudged}
        </Text>
      </View>
    </Screen>
  );
}

/**
 * One sponsored slot, with its label on the card and not only in the lead.
 *
 * The link opens in the system's browser (`expo-web-browser`) and points at the
 * partner's own address, never through us — same as the web, whose endpoint records
 * a click and deliberately does not redirect. **The click is NOT counted here**:
 * `POST /v1/partners/placements/{id}/click` is a write, and the web counts it with
 * `sendBeacon` because the browser is already leaving; adding a write to this app
 * would put a metric in the path of a press that has to work offline-ish and would
 * be the only write on a read-only screen.
 */
function OfferCard({ offer }: { offer: Placement }) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();

  return (
    <Card style={{ marginBottom: space.sm }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
        <Chip label={copy.training.sponsored} tone="info" />
        <Text style={[type.meta, { color: colors.mutedForeground, flexShrink: 1 }]}>
          {offer.partner}
        </Text>
      </View>
      <Text style={[type.heading, { color: colors.foreground, marginTop: space.sm }]}>
        {offer.title}
      </Text>
      {offer.body ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {offer.body}
        </Text>
      ) : null}
      <StudioButton
        label={offer.cta || copy.training.openOffer}
        variant="row"
        glyph="out"
        onPress={() => void WebBrowser.openBrowserAsync(offer.url)}
        style={{ alignSelf: 'flex-start', marginTop: space.sm }}
      />
    </Card>
  );
}

/**
 * One person's three windows, as rows.
 *
 * Zero minutes is «has not flown in that window» and it is SAID: `0 h 00 min` reads
 * as a measurement of nothing and a dash reads as «not measured», and both are wrong
 * about the same fact. The last-flight column of the web is not here at all — the
 * wire carries windows and not a date, and its own table prints a dash for it.
 */
function PersonHours({ person }: { person: PilotHours }) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.training;

  const windows = windowsOf(person, {
    days30: words.days30,
    days90: words.days90,
    days365: words.days365,
  });

  return (
    <Card style={{ marginBottom: space.sm }}>
      <View
        style={{
          flexDirection: 'row',
          justifyContent: 'space-between',
          alignItems: 'flex-start',
          gap: space.sm,
        }}
      >
        {/* A name is somebody's: kept as it was written on the flight. */}
        <Text style={[type.heading, { color: colors.foreground, flexShrink: 1 }]}>
          {person.pilot_name}
        </Text>
        {hasCrewRecord(person) ? <Chip label={words.crewMatched} tone="info" /> : null}
      </View>
      {hasCrewRecord(person) ? null : (
        // A statement of fact and never a warning: a freelance who flew one afternoon
        // has no reason to be on the register.
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {words.noCrewRecord}
        </Text>
      )}
      <Divider />
      {windows.map((window, index) => (
        <Row
          key={window.label}
          label={window.label}
          value={
            window.minutes > 0 ? asHours(window.minutes, copy.common.minutesShort) : words.never
          }
          stacked={false}
          divider={index < windows.length - 1}
        />
      ))}
      <Row
        label={words.flights365}
        value={String(person.flights_365)}
        stacked={false}
        divider={false}
      />
    </Card>
  );
}
