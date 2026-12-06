// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Image, RefreshControl, Text, View } from 'react-native';
import type { Client } from '@/clients/model';
import { todayIso } from '@/field/today';
import { formatDate, formatMetres } from '@/format';
import type { Locale } from '@/i18n';
import {
  calendarDay,
  clientOnProject,
  type Frame,
  frameMeta,
  frameNumeral,
  type Project,
  type Storyboard,
  shootsOfProject,
} from '@/projects/model';
import { fetchSketch } from '@/projects/sketch';
import { useSession } from '@/session/SessionProvider';
import { numeral, type Shoot, statusTone as shootStatusTone } from '@/shoots/model';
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
 * ONE PROJECT — its record, its shoots, its client and its storyboard.
 *
 * Mirrors `apps/web/src/pages/studio/proyectos/[id].astro`, which is a FORM: the
 * title, the status, the client, the NDA switch, a logline and a sixteen-line
 * storyline, plus a deletion that takes the shoots with it. None of that crosses
 * — a storyline is prose and the deletion is the most destructive act in this
 * area of the product — so what is here is the reading half plus the one block
 * the web keeps on a page of its own: the storyboard.
 *
 * ## The storyboard is HERE and not behind a second screen, and that is the one
 * place this sheet departs from the web
 *
 * `/studio/proyectos/{id}/storyboard` is a page apart because the web's record is
 * already a long form and a grid of frames inside it would be a screen where
 * nothing can be found (its own header says so). Take the form out — which is
 * exactly what this screen does — and that argument evaporates: what is left is a
 * short sheet, and a phone scrolls. What does NOT cross is that page's whole
 * reason for existing as an island: writing a frame, dragging it into place and
 * asking for a sketch. So the strip READS, in the API's own order, and says where
 * a frame is written.
 *
 * ## Four reads, and only one of them may take the page down
 *
 * The project is the sheet. Its shoots, its client and its storyboard each fail
 * on their own and cost their own block — a storyboard that could not be read
 * leaves a notice inside its section and the record stays, which is
 * `localizaciones/[id].tsx`'s rule and the same sentence `[id].astro` writes for
 * the assessment.
 */
export default function ProjectScreen() {
  const { client, copy, locale, state, baseUrl } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();
  const params = useLocalSearchParams<{ id?: string }>();
  const id = params.id ?? '';
  const words = copy.projects;

  const [project, setProject] = useState<Project | null>(null);
  const [shoots, setShoots] = useState<Shoot[] | null>(null);
  const [customer, setCustomer] = useState<Client | null>(null);
  const [storyboard, setStoryboard] = useState<Storyboard | null>(null);
  const [storyboardFailed, setStoryboardFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    if (!id) return;
    const answers = await Promise.allSettled([
      client.GET('/v1/projects/{project_id}', { params: { path: { project_id: id } } }),
      client.GET('/v1/shoots'),
      client.GET('/v1/projects/{project_id}/client', { params: { path: { project_id: id } } }),
      client.GET('/v1/projects/{project_id}/storyboard', { params: { path: { project_id: id } } }),
    ]);
    const [row, diary, customerRow, board] = answers;

    setOffline(answers.every((answer) => answer.status === 'rejected'));

    if (row.status === 'rejected') return;
    if (row.value.error || !row.value.data) {
      setError(words.failed);
      return;
    }
    setError(null);
    setProject(row.value.data);
    setShoots(diary.status === 'fulfilled' ? ((diary.value.data as Shoot[]) ?? null) : null);
    // `null` is a legitimate ANSWER here and not a failure: the route returns it
    // for a project with no client, which is a state on purpose.
    setCustomer(customerRow.status === 'fulfilled' ? (customerRow.value.data ?? null) : null);
    setStoryboard(board.status === 'fulfilled' ? (board.value.data ?? null) : null);
    setStoryboardFailed(
      board.status === 'rejected' || Boolean(board.status === 'fulfilled' && board.value.error),
    );
  }, [client, id, words]);

  // On MOUNT and not on focus: nothing on this phone writes a project, so the
  // record cannot change while somebody is looking at another screen.
  useEffect(() => {
    void load();
  }, [load]);

  if (project === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const owner = project ? clientOnProject(project) : null;
  // ONE clock per render. Reading `todayIso()` inside the grouping would let two
  // shoots land on opposite sides of midnight.
  const mine = project && shoots ? shootsOfProject(shoots, project.id, todayIso()) : [];
  const frames = storyboard?.frames ?? [];

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && project !== null} />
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
      <PageHeader n="01" kicker={words.detailKicker} title={project?.title ?? words.title} />

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && project === null ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      {project ? (
        <>
          <View style={{ marginBottom: space.xl }}>
            {/* The SINGULAR, and it is `detailKicker` and not `title`: this
                sheet is about ONE project, so «Proyectos» over its record reads
                like a list that is not there — seen on the simulator. */}
            <SectionHeader n={numeral(2)} label={words.detailKicker} />
            <Card>
              {/* The status is a ROW here and a `Chip` on the list, on purpose:
                  this card is a table of facts about one record and a chip inside
                  it would be the only coloured thing in a column of values. Its
                  tone would be `neutral` anyway — see `@/projects/model`. */}
              <Row label={words.statusLabel} value={words.statuses[project.status]} mono={false} />
              <Row
                label={words.clientLabel}
                value={owner?.kind === 'none' ? words.noClient : (owner?.name ?? words.noClient)}
                mono={false}
                trailing={owner?.kind === 'text' ? <Chip label={words.noRecordTag} /> : null}
              />
              {project.logline ? (
                <Row label={words.loglineLabel} value={project.logline} mono={false} />
              ) : null}
              {project.storyline_md ? (
                <Row label={words.storylineLabel} value={project.storyline_md} mono={false} />
              ) : null}
              <Row
                label={words.createdLabel}
                value={formatDate(calendarDay(project.created_at), locale)}
              />
              <Row
                label={words.updatedLabel}
                value={formatDate(calendarDay(project.updated_at), locale)}
                divider={false}
              />
            </Card>
            {/* `DESIGN.md`: a closed door says it is closed. Nothing on this phone
                writes a project, so the sentence is what the screen offers instead
                of a button to a form that is not here. */}
            <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
              {words.editedInStudio}
            </Text>
          </View>

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={numeral(3)} label={words.portfolioTitle} />
            <Text style={[type.caption, { color: colors.mutedForeground }]}>
              {portfolioSentence(project, customer, words)}
            </Text>
          </View>

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={numeral(4)} label={words.clientTitle} />
            {customer ? (
              <Card
                onPress={() => router.push(`/(app)/studio/clientes/${customer.id}` as Href)}
                accessibilityLabel={customer.name}
              >
                <Text style={[type.heading, { color: colors.foreground }]}>{customer.name}</Text>
                {customer.contact_name ? (
                  <Text
                    style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                  >
                    {customer.contact_name}
                  </Text>
                ) : null}
                {customer.tax_id ? (
                  <Text
                    style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.sm }]}
                  >
                    {customer.tax_id}
                  </Text>
                ) : null}
                <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.md }]}>
                  {words.openClient}
                </Text>
              </Card>
            ) : (
              <EmptyState title={words.clientEmpty} />
            )}
          </View>

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={numeral(5)} label={words.shootsTitle} />
            {mine.length === 0 ? (
              <EmptyState title={words.shootsEmpty} description={words.shootsEmptyBody} />
            ) : (
              mine.map((shoot) => (
                <ShootCard
                  key={shoot.id}
                  shoot={shoot}
                  locale={locale}
                  onPress={() => router.push(`/(app)/studio/rodajes/${shoot.id}` as Href)}
                />
              ))
            )}
          </View>

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={numeral(6)} label={words.storyboardTitle} />
            {storyboardFailed ? (
              <Notice
                tone="bad"
                kicker={copy.common.problem}
                title={words.storyboardFailed}
                actionLabel={words.retry}
                onAction={() => void load()}
              />
            ) : frames.length === 0 ? (
              <EmptyState title={words.storyboardEmpty} description={words.storyboardEmptyBody} />
            ) : (
              <>
                {frames.map((frame) => (
                  <FrameCard
                    key={frame.id}
                    frame={frame}
                    vocabularies={storyboard?.vocabularies ?? {}}
                    locale={locale}
                    baseUrl={baseUrl}
                    token={state.status === 'linked' ? state.token : null}
                  />
                ))}
                <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
                  {words.boardInStudio}
                </Text>
              </>
            )}
          </View>
        </>
      ) : null}
    </Screen>
  );
}

/**
 * What this project is going to say about its client on `/p/<slug>`.
 *
 * Both switches have to be in favour and both are born off, so the sentence has
 * to say WHICH of the two is missing — «no se nombra» with no reason sends
 * somebody hunting for a switch blind, which is the exact wording of the web's
 * own comment. The ladder is `[id].astro`'s, decision for decision.
 */
function portfolioSentence(
  project: Project,
  customer: Client | null,
  words: {
    noClientNoName: string;
    namedBefore: string;
    namedAfter: string;
    confidentialSaid: string;
    clientDoesNotAllow: string;
  },
): string {
  if (!customer) return words.noClientNoName;
  if (project.client_confidential) return words.confidentialSaid;
  if (!customer.show_in_portfolio) return words.clientDoesNotAllow;
  return `${words.namedBefore}${customer.name}${words.namedAfter}`;
}

/**
 * One shoot of this project. `@/shoots/model` supplies the tone so the card
 * cannot wear one badge here and another in the diary.
 */
function ShootCard({
  shoot,
  locale,
  onPress,
}: {
  shoot: Shoot;
  locale: Locale;
  onPress: () => void;
}) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();

  return (
    <Card
      onPress={onPress}
      accessibilityLabel={`${shoot.scheduled_date} ${shoot.location_name}`}
      style={{ marginBottom: space.sm }}
    >
      <Text style={[type.mono, { color: colors.foreground }]}>
        {formatDate(shoot.scheduled_date, locale)}
      </Text>
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {shoot.location_name}
      </Text>
      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        <Chip label={copy.shoots.statuses[shoot.status]} tone={shootStatusTone()} />
      </View>
    </Card>
  );
}

/**
 * One frame of the storyboard: its numeral, its shot notes and its sketch.
 *
 * ## The picture, and the three states it can be in
 *
 * `has_sketch: false` is «nobody has drawn it», which is a fact about the
 * storyboard and never a failure — it prints «sin boceto» and asks for nothing.
 * With a sketch the bytes are downloaded once, with the credential, by
 * `@/projects/sketch` (see that module for the measurement that chose
 * `expo-file-system` over a new dependency); a download that did not arrive
 * prints «boceto en el estudio», which is the OTHER sentence and says where the
 * drawing can be seen instead of drawing a broken frame — the catalogue's own
 * decision for the aircraft photographs.
 *
 * The fetch is per frame and cancels on unmount, so scrolling away from a strip
 * of twelve does not leave twelve writes racing a component that is gone.
 */
function FrameCard({
  frame,
  vocabularies,
  locale,
  baseUrl,
  token,
}: {
  frame: Frame;
  vocabularies: Storyboard['vocabularies'];
  locale: Locale;
  baseUrl: string;
  token: string | null;
}) {
  const { copy } = useSession();
  const { colors, radius, space, type } = useTheme();
  const words = copy.projects;

  const [sketch, setSketch] = useState<string | null>(null);
  const [sketchFailed, setSketchFailed] = useState(false);

  useEffect(() => {
    if (!frame.has_sketch) return;
    let alive = true;
    void fetchSketch({ baseUrl, frameId: frame.id, token }).then((uri) => {
      if (!alive) return;
      if (uri) setSketch(uri);
      else setSketchFailed(true);
    });
    return () => {
      alive = false;
    };
  }, [baseUrl, frame.has_sketch, frame.id, token]);

  const meta = frameMeta(frame, vocabularies, (metres) =>
    formatMetres(metres, locale, copy.common.metresShort),
  );

  return (
    <Card style={{ marginBottom: space.sm }}>
      <Text style={[type.mono, { color: colors.mutedForeground }]}>
        {frameNumeral(frame.position)}
      </Text>

      {sketch ? (
        // 16:9, the aspect the board draws and the aspect the generator produces.
        <Image
          source={{ uri: sketch }}
          accessibilityLabel={`${words.sketchAlt} ${frameNumeral(frame.position)}`}
          resizeMode="cover"
          style={{
            width: '100%',
            aspectRatio: 16 / 9,
            borderRadius: radius.md,
            backgroundColor: colors.muted,
            marginTop: space.sm,
          }}
        />
      ) : (
        <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {frame.has_sketch
            ? sketchFailed
              ? words.sketchFailed
              : copy.common.loading
            : words.noSketch}
        </Text>
      )}

      {meta.length > 0 ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.md }]}>
          {meta.join(' · ')}
        </Text>
      ) : null}
      <Text style={[type.body, { color: colors.foreground, marginTop: space.sm }]}>
        {frame.description}
      </Text>
      {frame.notes ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {frame.notes}
        </Text>
      ) : null}
    </Card>
  );
}
