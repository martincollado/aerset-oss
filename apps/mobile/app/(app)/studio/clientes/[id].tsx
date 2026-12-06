// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { type Client, type ClientProject, portfolioTone, projectCountLabel } from '@/clients/model';
import { formatDate } from '@/format';
import type { Locale } from '@/i18n';
import { calendarDay, statusTone } from '@/projects/model';
import { useSession } from '@/session/SessionProvider';
import { numeral } from '@/shoots/model';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  EmptyState,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Row,
  Screen,
  SectionHeader,
  StudioHeader,
} from '@/ui';

/**
 * ONE CLIENT — the record and the work that hangs off it.
 *
 * Mirrors `apps/web/src/pages/studio/clientes/[id].astro` minus its two writing
 * halves: the record's own form, and the deletion — which is this area's only
 * destructive act and the one that has to be READ, because it leaves projects
 * with no client. Both stay in the studio and the sheet says so.
 *
 * ## The work is `/v1/projects` filtered, NOT `/v1/clients/{id}/projects`
 *
 * That route exists and returns exactly the right shape; its `response_model` is
 * `list[dict]`, so the generated client types it as `{ [key: string]: unknown }[]`
 * and every field on this screen would be a hand-written cast — on the one screen
 * that prints somebody's history. `/v1/projects` is typed and already carries the
 * title, the status, `client_confidential` and the date, so the filter happens
 * here. Reported as a gap; see the note in `src/api/operations.ts`.
 *
 * ## The CIF warning is the API's sentence and is painted as it arrives
 *
 * It travels INSIDE the 200 and it is not a validation error: a check digit says
 * that something does not add up, never WHAT, and whoever holds the document
 * knows more than the algorithm. Only the kicker above it is ours, which is why
 * only the kicker is in the catalogue — `[id].astro`, word for word.
 */
export default function ClientScreen() {
  const { client, copy, locale, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();
  const params = useLocalSearchParams<{ id?: string }>();
  const id = params.id ?? '';
  const words = copy.clients;

  const [row, setRow] = useState<Client | null>(null);
  const [projects, setProjects] = useState<ClientProject[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    if (!id) return;
    const answers = await Promise.allSettled([
      client.GET('/v1/clients/{client_id}', { params: { path: { client_id: id } } }),
      client.GET('/v1/clients/{client_id}/projects', { params: { path: { client_id: id } } }),
    ]);
    const [record, work] = answers;

    setOffline(answers.every((answer) => answer.status === 'rejected'));

    if (record.status === 'rejected') return;
    if (record.value.error || !record.value.data) {
      setError(words.failed);
      return;
    }
    setError(null);
    setRow(record.value.data);
    setProjects(work.status === 'fulfilled' ? (work.value.data ?? null) : null);
  }, [client, id, words]);

  // On MOUNT: nothing on this phone writes a client record.
  useEffect(() => {
    void load();
  }, [load]);

  if (row === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const mine = projects ?? [];

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && row !== null} />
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
      <PageHeader n="01" kicker={words.detailKicker} title={row?.name ?? words.title} />

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && row === null ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      {row ? (
        <>
          {/* The API's own sentence, verbatim. It never blocks anything and it is
              not a validation error — `routes/clients.py::ClientWarningOut`. */}
          {row.warnings.map((warning) => (
            <View key={warning.campo} style={{ marginBottom: space.md }}>
              <Notice tone="warn" kicker={words.warningKicker} title={warning.mensaje} />
            </View>
          ))}

          <View style={{ marginBottom: space.xl }}>
            {/* The SINGULAR, for the reason the project's sheet writes down. */}
            <SectionHeader n={numeral(2)} label={words.detailKicker} />
            <Card>
              <Row label={words.taxIdLabel} value={row.tax_id ?? '—'} />
              {row.contact_name ? (
                <Row label={words.contactLabel} value={row.contact_name} mono={false} />
              ) : null}
              {row.contact_email ? (
                <Row label={words.emailLabel} value={row.contact_email} />
              ) : null}
              {row.contact_phone ? (
                <Row label={words.phoneLabel} value={row.contact_phone} />
              ) : null}
              {row.address ? (
                <Row label={words.addressLabel} value={row.address} mono={false} />
              ) : null}
              {row.notes ? <Row label={words.notesLabel} value={row.notes} mono={false} /> : null}
              <Row
                label={words.projectCount}
                value={projectCountLabel(row.project_count, words)}
                mono={false}
                divider={false}
              />
            </Card>
            <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
              {words.editedInStudio}
            </Text>
          </View>

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={numeral(3)} label={words.portfolioLabel} />
            <View style={{ flexDirection: 'row', marginBottom: space.sm }}>
              <Chip
                label={row.show_in_portfolio ? words.named : words.notNamed}
                tone={portfolioTone(row)}
              />
            </View>
            <Text style={[type.caption, { color: colors.mutedForeground }]}>
              {words.portfolioBody}
            </Text>
          </View>

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={numeral(4)} label={words.workTitle} />
            {mine.length === 0 ? (
              <EmptyState title={words.workEmpty} description={words.workEmptyBody} />
            ) : (
              mine.map((project) => (
                <WorkCard
                  key={project.id}
                  project={project}
                  locale={locale}
                  onPress={() => router.push(`/(app)/studio/proyectos/${project.id}` as Href)}
                />
              ))
            )}
          </View>
        </>
      ) : null}
    </Screen>
  );
}

/**
 * One piece of work done for this client. Top level for the reason every other
 * card in this app is: a component declared inside another is a new type on
 * every render.
 */
function WorkCard({
  project,
  locale,
  onPress,
}: {
  project: ClientProject;
  locale: Locale;
  onPress: () => void;
}) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();

  // `client_confidential` is read straight off the row and NOT through
  // `clientOnProject`: that function answers who the client IS, and this card is
  // already inside that client's own sheet. What it needs is the other half —
  // whether this particular piece of work is under NDA — which is a boolean on
  // the project and nothing else.
  const confidential = project.client_confidential;

  return (
    <Card onPress={onPress} accessibilityLabel={project.title} style={{ marginBottom: space.sm }}>
      <Text style={[type.heading, { color: colors.foreground }]}>{project.title}</Text>
      {/* The handle, which is the address the studio and every share link use.
          Mono because it is transcribed and not read — and it is here because
          `ClientProjectOut` carries it and no logline: what the projection holds
          is what this sheet needs, and a line invented for a field the route does
          not send would be the cast this screen just stopped writing. */}
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {project.slug}
      </Text>
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.sm }]}>
        {formatDate(calendarDay(project.created_at), locale)}
      </Text>
      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        <Chip label={copy.projects.statuses[project.status]} tone={statusTone()} />
        {confidential ? <Chip label={copy.clients.confidential} /> : null}
      </View>
    </Card>
  );
}
