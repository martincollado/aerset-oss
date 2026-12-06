// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { refusalText } from '@/api/client';
import { formatDate } from '@/format';
import {
  type Application,
  applicationByPosting,
  applicationTone,
  canClose,
  canPublish,
  cardTags,
  isPlanRefusal,
  type Posting,
  type Projection,
  postingTone,
} from '@/jobs/model';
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
 * BOLSA — the community board, and this studio's own adverts.
 *
 * Mirrors `apps/web/src/pages/studio/bolsa/index.astro` and
 * `bolsa/anuncios/index.astro`, folded into one screen because the phone has no
 * `[id]` route here and does not need one: everything the web's card screen adds
 * is already in the list's answer, so a second screen would be a navigation that
 * fetches one thing — the projection — and pays for it with a typed href against
 * `.expo/types/router.d.ts`, which is generated and git-ignored. The card opens
 * in place, which is the pattern `tripulacion` already writes down.
 *
 * ## The board carries NO plan mark, and that is `DESIGN.md`
 *
 * «La bolsa: una pantalla que puede NO EXISTIR» ends by saying it out loud: what
 * a plan closes is PUBLISHING, and applying is free on all four plans. A marked
 * board would tell a Gratis they are off it, which is false. **Measured against
 * the dev studio on 2026-09-10 (plan `FREE`)**: the board and this studio's own
 * postings both answer 200, and `POST …/publicacion` answers 402 with a sentence
 * that already says applying stays free. So the screen is not hidden for a gated
 * plan — what the plan can close is one button on one row, and the grey notice
 * goes right beside it.
 *
 * ## The projection and the consent sentence are SERVED, never written here
 *
 * `job_applications.consent_text` stores what was SHOWN, byte for byte, so a copy
 * of that sentence in this app's catalogue would make the database record a yes
 * to words the phone never displayed. Same for every line of the projection,
 * which describes an ARCHIVE and never judges it — writing «cumple» about a third
 * party's paperwork is rule #223 in its most expensive form.
 *
 * ## Nothing here is a link
 *
 * Publishing, closing and applying are POSTs with their confirmation in the row.
 * On this phone that is not about link scanners — there are none — but about the
 * same property the web's rule protects: the button that confirms sits where the
 * one just pressed was not.
 */
export default function JobBoardScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();

  const [board, setBoard] = useState<Posting[] | null>(null);
  const [mine, setMine] = useState<Posting[] | null>(null);
  const [applications, setApplications] = useState<Application[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    const [tablon, anuncios, postulaciones] = await Promise.allSettled([
      client.GET('/v1/bolsa/tablon'),
      client.GET('/v1/bolsa/anuncios'),
      client.GET('/v1/bolsa/postulaciones'),
    ]);

    if (tablon.status === 'rejected') {
      setOffline(true);
      return;
    }
    if (tablon.value.error || !tablon.value.data) {
      setOffline(false);
      setError(refusalText(tablon.value.error, copy.jobs.failed));
      return;
    }
    setOffline(false);
    setError(null);
    setBoard(tablon.value.data);

    // `null` is «we could not read them» and `[]` is «your studio has published
    // nothing». Two facts, two sentences — the rule `crew` writes down.
    setMine(anuncios.status === 'fulfilled' && anuncios.value.data ? anuncios.value.data : null);
    setApplications(
      postulaciones.status === 'fulfilled' && postulaciones.value.data
        ? postulaciones.value.data
        : [],
    );
  }, [client, copy]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (board === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const words = copy.jobs;
  const linked = state.status === 'linked' ? state : null;
  const rows = board ?? [];
  const sent = applicationByPosting(applications);

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={linked?.studio ?? null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && rows.length > 0} />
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
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      <SectionHeader n="02" label={words.boardLabel} />
      {rows.length === 0 ? (
        error || offline ? null : (
          <EmptyState title={words.boardEmpty} description={words.boardEmptyBody} />
        )
      ) : (
        <>
          <View style={{ marginBottom: space.md }}>
            <Kicker
              label={`${rows.length} ${rows.length === 1 ? words.countOne : words.countMany}`}
            />
          </View>
          {rows.map((posting) => (
            <BoardCard
              key={posting.id}
              posting={posting}
              application={sent.get(posting.id) ?? null}
              onApplied={() => void load()}
            />
          ))}
        </>
      )}

      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="03" label={words.mineLabel} />
        {mine === null ? (
          // Read and failed. A sentence and not an empty state: there is no gap
          // to describe, we did not get an answer.
          <Notice tone="warn" kicker={copy.common.problem} title={words.failed} />
        ) : mine.length === 0 ? (
          <EmptyState title={words.mineEmpty} description={words.mineEmptyBody} />
        ) : (
          mine.map((posting) => (
            <OwnPostingCard key={posting.id} posting={posting} onChanged={() => void load()} />
          ))
        )}
        <Notice title={words.createInStudio} />
      </View>

      <View style={{ marginTop: space.xl }}>
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{words.disclaimer}</Text>
      </View>
    </Screen>
  );
}

/**
 * One published posting, with the projection one press away.
 *
 * Top level and not nested inside the screen: a component declared inside another
 * is a NEW type on every render, so React unmounts the whole list each time the
 * board is re-read — an open card and a scroll position thrown away on every
 * focus. Same reason `PersonCard` lives beside its screen.
 */
function BoardCard({
  posting,
  application,
  onApplied,
}: {
  posting: Posting;
  application: Application | null;
  onApplied: () => void;
}) {
  const { client, copy, locale } = useSession();
  const { colors, space, type, touch } = useTheme();
  const words = copy.jobs;

  const [open, setOpen] = useState(false);
  const [projection, setProjection] = useState<Projection | null>(null);
  const [projectionError, setProjectionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  /** The projection is asked for on OPENING: nothing is composed unasked. */
  async function toggle() {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    if (projection || application) return;
    try {
      const { data, error } = await client.GET('/v1/bolsa/tablon/{posting_id}/proyeccion', {
        params: { path: { posting_id: posting.id } },
      });
      if (error || !data) {
        setProjectionError(refusalText(error, words.projectionFailed));
        return;
      }
      setProjectionError(null);
      setProjection(data);
    } catch {
      setProjectionError(words.projectionFailed);
    }
  }

  async function apply() {
    setBusy(true);
    setFailed(null);
    try {
      const { error } = await client.POST('/v1/bolsa/tablon/{posting_id}/postulacion', {
        params: { path: { posting_id: posting.id } },
        body: {},
      });
      if (error) {
        // The API's own sentence: a posting published by one's own studio, a
        // second application, a posting that stopped being published. Three
        // different answers, and none of them is «no se ha podido enviar».
        setFailed(refusalText(error, words.applyFailed));
        return;
      }
      onApplied();
    } catch {
      setFailed(words.applyFailed);
    } finally {
      setBusy(false);
    }
  }

  const work = posting.work_hours ? `${posting.work_hours}${words.workSuffix}` : words.workUnknown;

  return (
    <Card style={{ marginBottom: space.sm, minHeight: touch }}>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.xs }}>
        {cardTags(posting, words).map((tag) => (
          <Chip key={tag} label={tag} />
        ))}
      </View>
      <Text style={[type.heading, { color: colors.foreground, marginTop: space.sm }]}>
        {formatDate(posting.flight_date, locale)}
      </Text>
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {posting.max_height_m
          ? `${work} · ${words.heightBefore}${posting.max_height_m}${words.heightAfter}`
          : work}
      </Text>
      {posting.description ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {posting.description}
        </Text>
      ) : null}
      {posting.required_labels.length > 0 ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {`${words.requires}: ${posting.required_labels.join(' · ')}`}
        </Text>
      ) : null}

      {application ? (
        <View style={{ flexDirection: 'row', marginTop: space.sm }}>
          <Chip
            label={words.applicationStates[application.state] ?? application.state}
            tone={applicationTone(application.state)}
          />
        </View>
      ) : null}

      {open ? (
        <View style={{ marginTop: space.sm }}>
          <Divider />
          <Kicker label={words.projectionLabel} />
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
            {words.projectionLead}
          </Text>
          {projectionError ? (
            <Notice tone="warn" kicker={copy.common.problem} title={projectionError} />
          ) : null}
          {projection ? (
            <>
              <Row label={words.projectionName} value={projection.display_name} mono={false} />
              {projection.declared_hours ? (
                <Row label={words.projectionHours} value={projection.declared_hours} mono={false} />
              ) : null}
              {projection.credentials.length === 0 ? (
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}
                >
                  {words.projectionNothing}
                </Text>
              ) : (
                projection.credentials.map((slot) => (
                  // Composed by the API and printed as it arrives: it describes
                  // an archive and never judges it.
                  <Text
                    key={slot.slot}
                    style={[type.caption, { color: colors.foreground, marginTop: space.sm }]}
                  >
                    {slot.sentence}
                  </Text>
                ))
              )}
              {/* Stored with the row byte for byte. Never written here. */}
              <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.md }]}>
                {projection.consent_text}
              </Text>
              {failed ? <Notice tone="bad" kicker={copy.common.problem} title={failed} /> : null}
              {application ? null : (
                <StudioButton
                  label={busy ? words.applying : words.apply}
                  busy={busy}
                  onPress={() => void apply()}
                  style={{ alignSelf: 'flex-start', marginTop: space.md }}
                />
              )}
            </>
          ) : null}
        </View>
      ) : null}

      <StudioButton
        // A row of the board, and the card it opens is the offer's own detail.
        // It used to be text, which put it at the same weight as the two grey
        // lines above it: `DESIGN.md` rule (b), and the owner's «ver la ficha».
        label={open ? words.closeCard : application ? words.applied : words.openCard}
        variant="row"
        glyph={open ? undefined : 'go'}
        onPress={() => void toggle()}
        style={{ alignSelf: 'flex-start', marginTop: space.sm }}
      />
    </Card>
  );
}

/**
 * One of this studio's own adverts, with the two acts a phone can honestly offer.
 *
 * Writing a posting is not one of them: it is twelve fields and a zone, and the
 * web itself calls it «una pantalla con decisiones». Publishing a draft already
 * written and closing one that no longer looks for anybody are single gestures
 * over a decision somebody already took.
 */
function OwnPostingCard({ posting, onChanged }: { posting: Posting; onChanged: () => void }) {
  const { client, copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.jobs;

  const [busy, setBusy] = useState<'publish' | 'close' | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  /** The plan's 402, painted GREY in the app's own words. See `src/jobs/model.ts`. */
  const [gated, setGated] = useState<string | null>(null);

  async function act(what: 'publish' | 'close') {
    setBusy(what);
    setFailed(null);
    setGated(null);
    try {
      const path =
        what === 'publish'
          ? ('/v1/bolsa/anuncios/{posting_id}/publicacion' as const)
          : ('/v1/bolsa/anuncios/{posting_id}/cierre' as const);
      const { error, response } = await client.POST(path, {
        params: { path: { posting_id: posting.id } },
      });
      if (error || response.status >= 400) {
        if (isPlanRefusal(response)) {
          // Grey, no fill, no `destructive`: nothing is broken, there is a closed
          // door — and the sentence says applying stays free, naming no plan.
          setGated(words.planGated);
          return;
        }
        setFailed(refusalText(error, words.actionFailed));
        return;
      }
      onChanged();
    } catch {
      setFailed(words.actionFailed);
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card style={{ marginBottom: space.sm }}>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: space.sm }}>
        <Text style={[type.heading, { color: colors.foreground, flexShrink: 1 }]}>
          {formatDate(posting.flight_date, locale)}
        </Text>
        <Chip
          label={words.postingStates[posting.status] ?? posting.status}
          tone={postingTone(posting.status)}
        />
      </View>
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {posting.region}
      </Text>
      {typeof posting.applications === 'number' ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {`${posting.applications}${
            posting.applications === 1 ? words.applicationsOne : words.applicationsMany
          }`}
        </Text>
      ) : null}
      {posting.expires_on ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {`${words.expiresBefore}${formatDate(posting.expires_on, locale)}`}
        </Text>
      ) : null}

      {gated ? <Notice kicker={words.planKicker} title={gated} /> : null}
      {failed ? <Notice tone="bad" kicker={copy.common.problem} title={failed} /> : null}

      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.sm, marginTop: space.sm }}>
        {canPublish(posting) ? (
          <StudioButton
            label={busy === 'publish' ? words.publishing : words.publish}
            variant="row"
            busy={busy === 'publish'}
            onPress={() => void act('publish')}
          />
        ) : null}
        {canClose(posting) ? (
          <StudioButton
            label={busy === 'close' ? words.closing : words.close}
            variant="rowDanger"
            busy={busy === 'close'}
            onPress={() => void act('close')}
          />
        ) : null}
      </View>
    </Card>
  );
}
