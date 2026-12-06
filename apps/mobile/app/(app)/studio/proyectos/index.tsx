// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { formatDate } from '@/format';
import type { Locale } from '@/i18n';
import { calendarDay, clientOnProject, type Project, statusTone } from '@/projects/model';
import { useSession } from '@/session/SessionProvider';
import type { Shoot } from '@/shoots/model';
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
 * PROYECTOS — the studio's work, read where the work happens.
 *
 * Mirrors `apps/web/src/pages/studio/proyectos/index.astro` with the half that
 * CREATES taken out. That screen's panel is title, status, client, an NDA switch
 * and a logline: five fields, and the last one is prose somebody composes with
 * the treatment open beside them. `DESIGN.md` would rather a closed door said so
 * than offer a `<textarea>` on a 393 pt screen, so the sheet says where a project
 * is written and this list only reads.
 *
 * ## What it ADDS to the register, and it is one column the web does not have
 *
 * The shoot count. `/studio/proyectos` does not carry it — its table is title,
 * status and client — and on a phone that is the one figure that tells a project
 * with a season behind it from one that is still a name: the web can afford not
 * to, because its «Añadir rodaje» button sits on the same row. Here it costs
 * ONE extra read (`GET /v1/shoots`, the same list the diary already asks for) and
 * it is counted in memory, never one query per row — the shape
 * `localizaciones/index.tsx` refused for the same reason.
 *
 * A count that could NOT be read is `null` and prints nothing at all: «este
 * proyecto no tiene rodajes» and «no pudimos preguntarlo» are two different
 * sentences and only one of them is about the project.
 *
 * ## The three ways it can be wrong, and each says something else
 *
 * The logbook's shape, deliberately: a refusal is a `bad` notice with the way
 * back, no line with a list already on screen keeps the list and raises the band,
 * and no line with nothing read yet is the sentence.
 */
export default function ProjectsScreen() {
  const { client, copy, locale, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [projects, setProjects] = useState<Project[] | null>(null);
  const [shootCounts, setShootCounts] = useState<Record<string, number> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    const answers = await Promise.allSettled([
      client.GET('/v1/projects'),
      client.GET('/v1/shoots'),
    ]);
    const [rows, diary] = answers;

    // The band is raised only when EVERY call rejected: one dead route with the
    // other answering is not «no tienes cobertura» — the fly screen's rule.
    setOffline(answers.every((answer) => answer.status === 'rejected'));

    if (rows.status === 'rejected') return;
    if (rows.value.error || !rows.value.data) {
      // `setProjects` is deliberately untouched: a refusal does not wipe a list
      // that is already on screen.
      setError(copy.projects.failed);
      return;
    }
    setError(null);
    setProjects(rows.value.data);

    if (diary.status === 'fulfilled' && diary.value.data) {
      const counts: Record<string, number> = {};
      for (const shoot of diary.value.data as Shoot[]) {
        counts[shoot.project_id] = (counts[shoot.project_id] ?? 0) + 1;
      }
      setShootCounts(counts);
    }
  }, [client, copy]);

  // ON FOCUS and not on mount: coming back to this tab is exactly when somebody
  // has just created a project on the computer beside them.
  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (projects === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const rows = projects ?? [];
  const countLine = `${rows.length} ${
    rows.length === 1 ? copy.projects.countProject : copy.projects.countProjects
  }`;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={copy.projects.offlineBanner} visible={offline && rows.length > 0} />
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
      <PageHeader n="01" kicker={copy.projects.kicker} title={copy.projects.title} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
        {copy.projects.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.projects.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={copy.projects.offlineBanner}
          actionLabel={copy.projects.retry}
          onAction={() => void load()}
        />
      ) : null}

      {rows.length === 0 ? (
        error || offline ? null : (
          // No action: nothing on this phone creates a project, so the way out is
          // the sentence and not a button to a door that is not here.
          <EmptyState title={copy.projects.empty} description={copy.projects.emptyBody} />
        )
      ) : (
        <>
          <View style={{ marginBottom: space.md }}>
            <Kicker label={countLine} />
          </View>
          {rows.map((project) => (
            <ProjectCard
              key={project.id}
              project={project}
              locale={locale}
              shootCount={shootCounts ? (shootCounts[project.id] ?? 0) : null}
              onPress={() =>
                // The cast happens at the ONE push site, which is the rule
                // `src/studio/sections.ts` writes down: `expo-router`'s typed
                // hrefs come out of a generated, git-ignored file.
                router.push(`/(app)/studio/proyectos/${project.id}` as Href)
              }
            />
          ))}
        </>
      )}
    </Screen>
  );
}

/**
 * One project, as a card. Top level for the reason `FlightCard` is: a component
 * declared inside another is a new type on every render, so the list would be
 * unmounted and rebuilt on every focus.
 */
function ProjectCard({
  project,
  locale,
  shootCount,
  onPress,
}: {
  project: Project;
  locale: Locale;
  shootCount: number | null;
  onPress: () => void;
}) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.projects;

  const client = clientOnProject(project);

  return (
    <Card onPress={onPress} accessibilityLabel={project.title} style={{ marginBottom: space.sm }}>
      <Text style={[type.heading, { color: colors.foreground }]}>{project.title}</Text>
      {/* The client goes right under the title, which is where the web's second
          column reads on a phone. `text` is the free text from before migration
          0065, shown as it IS and with its tag beside it: printing it plain would
          make one believe that client is already grouped. */}
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {client.kind === 'none' ? words.noClient : client.name}
        {client.kind === 'text' ? ` · ${words.noRecordTag}` : ''}
      </Text>
      {project.logline ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {project.logline}
        </Text>
      ) : null}
      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.sm }]}>
        {formatDate(calendarDay(project.created_at), locale)}
      </Text>

      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        <Chip label={words.statuses[project.status]} tone={statusTone()} />
        {shootCount !== null ? (
          <Chip
            label={
              shootCount === 0
                ? words.noShoots
                : `${shootCount} ${shootCount === 1 ? words.shootCountOne : words.shootCount}`
            }
          />
        ) : null}
      </View>
    </Card>
  );
}
