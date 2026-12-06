// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { apiBaseUrl } from '@/api/client';
import type { components } from '@/api/schema';
import { formatDate } from '@/format';
import type { Messages } from '@/i18n/messages';
import { openDocumentFile } from '@/papers/file';
import {
  type Document,
  type ExpiringDocument,
  groupPapers,
  paperHolder,
  papersSummary,
  summaryTone,
  validityOf,
} from '@/papers/model';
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

type Operator = components['schemas']['TenantOut']['operator'];

/**
 * PAPELES — the studio's paperwork, read where it gets asked for.
 *
 * This is `/studio/documentos` with the half that is a CONTROL taken out. That
 * screen uploads, corrects a kind, confirms a date and deletes; none of those is
 * what somebody standing in a field with an inspector needs, and every one of
 * them is a decision about what the flight manual records as backed — which is a
 * decision with a keyboard and a document in front of it. The phone READS, and
 * opens the file.
 *
 * ## What it puts FIRST, and why it is not the list
 *
 * The summary notice, and then the operator's registration. The first question of
 * an inspection is the operator number, and the second is whether the insurance
 * is current: both are on the screen before the first card. The grouping, the
 * kinds and the ninety-day threshold are the studio's — see `src/papers/model.ts`
 * for why the phone did not invent four groups of its own.
 *
 * ## The three ways it can be wrong, and each says something else
 *
 * Same shape as the logbook, deliberately: a refusal is a `bad` notice with the
 * way back; no line with a page already on screen keeps the page and raises the
 * band, because somebody who opened their paperwork in a field does not stop
 * being able to read it because the aerial dropped; no line and nothing read yet
 * is the sentence.
 *
 * `Promise.allSettled` and not `all`: a transport failure REJECTS out of
 * `openapi-fetch`, so `all` would throw out of this callback and leave a red
 * screen where a sentence belongs. And each of the three reads fails on its own —
 * losing the shoot collisions or the operator's block cannot take down a list of
 * papers that did arrive.
 */
export default function PapersScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();

  const [papers, setPapers] = useState<Document[] | null>(null);
  const [expiring, setExpiring] = useState<ExpiringDocument[]>([]);
  const [operator, setOperator] = useState<Operator | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    const [filed, soon, studio] = await Promise.allSettled([
      client.GET('/v1/documents'),
      client.GET('/v1/documents/expiring', {
        // The SAME window the studio's screen asks for. See `model.ts`.
        params: { query: { within_days: 90 } },
      }),
      client.GET('/v1/tenant'),
    ]);

    if (filed.status === 'rejected') {
      // `setPapers` is deliberately not touched: see the header.
      setOffline(true);
      return;
    }
    if (filed.value.error || !filed.value.data) {
      setOffline(false);
      setError(copy.papers.failed);
      return;
    }
    setOffline(false);
    setError(null);
    setPapers(filed.value.data);

    // A failed re-read does not wipe what is already in hand.
    if (soon.status === 'fulfilled' && soon.value.data) setExpiring(soon.value.data);
    if (studio.status === 'fulfilled' && studio.value.data) {
      setOperator(studio.value.data.operator);
    }
  }, [client, copy]);

  // ON FOCUS and not on mount: coming back to this tab is exactly when somebody
  // has just filed a paper on the computer beside them.
  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (papers === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const rows = papers ?? [];
  // ONE clock per render, and it is what the summary prints beside its figures.
  // Reading `new Date()` inside each card would let a card land on the far side
  // of midnight from the notice above it.
  const today = new Date();
  const clashes = new Map(expiring.map((paper) => [paper.id, paper]));
  const groups = groupPapers(rows, {
    PILOT: copy.papers.folderPilot,
    FLIGHT_PERMIT: copy.papers.folderFlightPermit,
    unfiled: copy.papers.unfiledLabel,
  });
  const countLine = `${rows.length} ${
    rows.length === 1 ? copy.papers.countPaper : copy.papers.countPapers
  }`;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={copy.papers.offlineBanner} visible={offline && rows.length > 0} />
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
      <PageHeader n="01" kicker={copy.papers.kicker} title={copy.papers.title} />
      <Text
        style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}
        // The lead says what this screen does NOT do, which is where the studio's
        // own screen puts the same sentence.
      >
        {copy.papers.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.papers.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={copy.papers.offlineBanner}
          actionLabel={copy.papers.retry}
          onAction={() => void load()}
        />
      ) : null}

      {rows.length > 0 ? <ExpirySummary papers={rows} today={today} /> : null}
      {operator ? <OperatorBlock operator={operator} /> : null}

      {rows.length === 0 ? (
        error || offline ? null : (
          // No way out: nothing on this phone can file a paper.
          <EmptyState title={copy.papers.empty} description={copy.papers.emptyBody} />
        )
      ) : (
        <>
          <View style={{ marginBottom: space.md }}>
            <Kicker label={countLine} />
          </View>
          {groups.map((group) => (
            <View key={group.key} style={{ marginBottom: space.xl }}>
              <SectionHeader label={group.label} />
              {group.unfiled ? (
                <View
                  style={{
                    borderLeftWidth: 2,
                    borderLeftColor: colors.border,
                    paddingLeft: space.md,
                    marginBottom: space.md,
                  }}
                >
                  <Text style={[type.meta, { color: colors.mutedForeground }]}>
                    {copy.papers.unfiledStoredFolder}
                  </Text>
                  <Text style={[type.monoSmall, { color: colors.foreground, marginTop: space.xs }]}>
                    {group.key}
                  </Text>
                  <Text
                    style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                  >
                    {copy.papers.unfiledBody}
                  </Text>
                </View>
              ) : null}
              {group.items.length === 0 ? (
                <EmptyState
                  title={copy.papers.emptyFolder}
                  description={copy.papers.emptyFolderBody}
                />
              ) : (
                group.items.map((paper) => (
                  <PaperCard
                    key={paper.id}
                    paper={paper}
                    today={today}
                    clash={clashes.get(paper.id) ?? null}
                  />
                ))
              )}
            </View>
          ))}
        </>
      )}
    </Screen>
  );
}

/**
 * «2 caducados · 1 caduca pronto», or «Todo en vigor».
 *
 * The tone is the WORST of the two figures (`summaryTone`) and the source line is
 * not decoration: a count with no provenance reads as a verdict, and what this
 * one can honestly claim is «the papers filed in your studio, as this phone reads
 * them today».
 */
function ExpirySummary({ papers, today }: { papers: Document[]; today: Date }) {
  const { copy, locale } = useSession();
  const summary = papersSummary(papers, today);
  const tone = summaryTone(summary);
  const words = copy.papers;

  const parts: string[] = [];
  if (summary.expired > 0) {
    parts.push(
      `${summary.expired} ${
        summary.expired === 1 ? words.summaryExpiredOne : words.summaryExpiredMany
      }`,
    );
  }
  if (summary.soon > 0) {
    parts.push(
      `${summary.soon} ${summary.soon === 1 ? words.summarySoonOne : words.summarySoonMany}`,
    );
  }

  const asIsoDate = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(
    today.getDate(),
  ).padStart(2, '0')}`;

  return (
    <Notice
      tone={tone}
      kicker={tone === 'ok' ? words.summaryOkKicker : words.summaryKicker}
      title={parts.length > 0 ? parts.join(' · ') : words.summaryAllValid}
      description={`${words.summarySourceBefore}${formatDate(asIsoDate, locale)}`}
    />
  );
}

/**
 * The operator's registration and its insurance, first on the screen.
 *
 * It is a `Row` group and not a card with a chip, because these are FIELDS of the
 * studio's identity and not archived papers: their expiry is not tracked here and
 * claiming it were would be inventing a state. A field nobody has filled in says
 * so in grey — «sin rellenar» — and never in `destructive`: nothing is broken,
 * something is missing, and the screen that fixes it is on the computer.
 */
function OperatorBlock({ operator }: { operator: Operator }) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.papers;
  const value = (raw: string | null | undefined) => raw?.trim() || words.mirMissing;

  return (
    <View style={{ marginBottom: space.xl }}>
      <SectionHeader n="02" label={words.mirKicker} />
      <Card>
        <Text style={[type.heading, { color: colors.foreground }]}>{words.mirTitle}</Text>
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {words.mirBody}
        </Text>
        <Divider />
        <Row label={words.mirRegistration} value={value(operator.op_registration_number)} />
        <Row label={words.mirPolicy} value={value(operator.pil_insurance_policy)} />
        <Row label={words.mirInsurer} value={value(operator.pil_insurer)} mono={false} />
        <Row
          label={words.mirValidUntil}
          value={value(operator.pil_insurance_valid_until)}
          divider={false}
        />
      </Card>
    </View>
  );
}

/**
 * One paper, as a card, with its validity in a chip and its file one press away.
 *
 * Top level and not nested inside the screen: a component declared inside another
 * is a NEW type on every render, so React unmounts the whole list each time the
 * paperwork is re-read — a scroll position and a press state thrown away on every
 * focus. Same reason `FlightCard` lives beside its screen.
 */
function PaperCard({
  paper,
  today,
  clash,
}: {
  paper: Document;
  today: Date;
  clash: ExpiringDocument | null;
}) {
  const { copy, locale, state } = useSession();
  const { colors, space, type } = useTheme();
  const [opening, setOpening] = useState(false);
  const [openError, setOpenError] = useState<string | null>(null);
  const words = copy.papers;

  const validity = validityOf(paper.expires_on, today);
  const holder = paperHolder(paper);
  const kind = kindLabel(paper.kind, words);
  const subtitle = paper.doc_number ? `${kind} · ${paper.doc_number}` : kind;

  const open = async () => {
    setOpening(true);
    setOpenError(null);
    const result = await openDocumentFile({
      baseUrl: apiBaseUrl(),
      documentId: paper.id,
      token: state.status === 'linked' ? state.token : null,
      filename: paper.filename,
      contentType: paper.content_type,
    });
    setOpening(false);
    if (result === 'unsupported') setOpenError(words.openUnsupported);
    else if (result === 'failed') setOpenError(words.openFailed);
  };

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
        <View style={{ flexShrink: 1 }}>
          <Text style={[type.heading, { color: colors.foreground }]}>{paper.title}</Text>
          <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
            {subtitle}
          </Text>
        </View>
        <ValidityChip validity={validity} />
      </View>

      {holder ? (
        <Text style={[type.body, { color: colors.foreground, marginTop: space.sm }]}>{holder}</Text>
      ) : null}

      {/* An expiry is abstract until it collides with a job on the calendar, and
          that collision is the ONE thing only `/v1/documents/expiring` knows. */}
      {clash?.blocks_shoot_on ? (
        <Text style={[type.meta, { color: colors.destructive, marginTop: space.sm }]}>
          {words.blocksShootBefore}
          {formatDate(clash.blocks_shoot_on, locale)}
        </Text>
      ) : null}

      {/* The machine's reading, said as a proposal and in grey: it is not wrong,
          it is unconfirmed, and confirming it is a decision taken in the studio. */}
      {paper.expires_on && !paper.confirmed ? (
        <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {words.unconfirmed}
        </Text>
      ) : null}

      {openError ? (
        <Text style={[type.caption, { color: colors.destructive, marginTop: space.sm }]}>
          {openError}
        </Text>
      ) : null}

      {/* A paper is DOWNLOADED and then handed to the system viewer, so «↓» and
          not «↗»: what happens next is not navigation. And it belongs to the
          paper’s row, which is what `row` is scoped to. */}
      <StudioButton
        label={opening ? words.opening : words.view}
        variant="row"
        glyph="down"
        busy={opening}
        onPress={() => void open()}
        style={{ alignSelf: 'flex-start', marginTop: space.sm }}
      />
    </Card>
  );
}

/**
 * The kind's label, with the STORED value as the last resort.
 *
 * Answering with the raw value is what `labelOf` already does in the studio for a
 * kind filed outside its folder, and it is louder than a blank: the screen shows
 * `OPERATOR_REGISTRATION` rather than an empty line, which is what somebody
 * transcribes when they come to ask about it. The cast is confined to this one
 * function because `documents.kind` is a `varchar` on the wire, so a row written
 * before migration 0066 can carry a value the union does not have.
 */
function kindLabel(kind: string, words: Messages['papers']): string {
  return words.kinds[kind as keyof Messages['papers']['kinds']] ?? kind;
}

function ValidityChip({ validity }: { validity: ReturnType<typeof validityOf> }) {
  const { copy } = useSession();
  const words = copy.papers;

  if (validity.state === 'unknown') return <Chip label={words.chipNoExpiry} />;
  if (validity.state === 'valid') return <Chip label={words.chipValid} tone="ok" />;
  if (validity.state === 'expired') return <Chip label={words.chipExpired} tone="bad" />;

  const days = validity.days ?? 0;
  const label =
    days === 0
      ? words.chipSoonToday
      : `${words.chipSoonBefore}${days}${days === 1 ? words.chipSoonDay : words.chipSoonDays}`;
  return <Chip label={label} tone="warn" />;
}
