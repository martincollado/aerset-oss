// SPDX-License-Identifier: AGPL-3.0-or-later
import * as DocumentPicker from 'expo-document-picker';
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';
import { describeDoor } from '@/dji-fly';
import { formatClock, formatCount, formatDate, formatDuration } from '@/format';
import {
  type BatchItem,
  chunk,
  confirmJob,
  type Equipment,
  formatBytes,
  type Job,
  MAX_FILES_PER_REQUEST,
  type PickedFile,
  POLL_MS,
  pollJobs,
  readAircraft,
  uploadRecords,
} from '@/import/api';
import { DevImportTools } from '@/import/dev';
import { forgetJobs, type PendingJob, readPending, rememberJobs } from '@/import/pending';
import { confirmBody, isConfirmable, type Proposal, readProposal } from '@/import/proposal';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  type ChipTone,
  Divider,
  EmptyState,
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
 * IMPORTING THE AIRCRAFT'S OWN FLIGHT RECORD, from the phone.
 *
 * ## «Se ve antes de mandarlo», and here that rule is the whole screen
 *
 * `DESIGN.md`: choosing is not sending. The picker fills a list — name and size,
 * one card each, each removable — and the upload is a SECOND button. The studio's
 * own logbook importer already argues why this one does not get the catalogue's
 * drag-and-drop apparatus (that screen is used dozens of times in a row; this one
 * once per flight), and on a phone half of it does not exist anyway: there is no
 * `dragover` to `preventDefault` and no upload progress `fetch` could report.
 * What survives is the rule the others come from.
 *
 * ## Leaving must not lose the batch
 *
 * A DJI record is read by a worker, not inside the request: the API answers 202
 * with a job id and the read takes seconds to a minute. On a phone that is a
 * locked screen, so the ids live in `AsyncStorage` (`src/import/pending.ts`) and
 * reopening this screen resumes the poll — with «N sin confirmar» over the list,
 * because a proposal nobody confirmed is work that is still owed.
 *
 * ## What is NOT asked, and it is the rule of `DESIGN.md`
 *
 * **A machine's proposal is shown only when it DISAGREES.** So when the job
 * carries `equipment_id` — the record's serial matched the inventory — the
 * aircraft is settled and no picker appears; the chooser exists only for the
 * honest case, a serial this studio has not registered. And the shoot, the
 * activity, the pilot and the notes are never asked for: they are the four things
 * a record cannot know, they are ADR-026's whole argument, and a phone that
 * demanded a shoot before it would save a flight would be a phone that stops
 * flights being written down.
 *
 * ## The three ways this screen can be wrong
 *
 * A refusal is a `Notice tone="bad"` with the API's own sentence. No line with
 * jobs already on screen is the `OfflineBanner` and the list STAYS — the reads
 * are happening at the server whatever this phone can reach. And a transport
 * failure on the upload KEEPS the picked files, because losing them would mean
 * walking back into the Files app for nothing.
 *
 * ## On an iPad this stays ONE column, and that is a decision
 *
 * It does not ask `Screen` for `wide`, so on a regular window it gets the kit's
 * default: the 720 pt reading column, centred, with a step wider gutters. There
 * is nothing here to put in a second pane — the screen is a queue of cards read
 * top to bottom, and every one of them is a paragraph — and a two-pane importer
 * would be a list of file names beside a sheet of one file's proposal, i.e. one
 * more place to tap for a screen used once per flight. Checked at 720 pt: the
 * only row in the file is the card's name-and-chip header, which shrinks its
 * title (`flexShrink: 1`) and carries a `gap`, so nothing overflows and nothing
 * is written in a fixed number of points.
 */
export default function ImportScreen() {
  const { client, copy, state, queueStorage } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [picked, setPicked] = useState<PickedFile[]>([]);
  const [picking, setPicking] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [names, setNames] = useState<Record<string, string | null>>({});
  /** Per-file refusals and CSVs read inside the request: neither has a job. */
  const [asides, setAsides] = useState<BatchItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  /** How many proposals were already waiting when the screen was opened. */
  const [resumed, setResumed] = useState(0);
  const [fleet, setFleet] = useState<Equipment[]>([]);

  // The ids the poll asks about, in a ref: the interval below is installed once
  // and must read the ids OF THE MOMENT, not the ones captured when it was set.
  const watching = useRef<string[]>([]);
  watching.current = jobs
    .filter((job) => job.status === 'queued' || job.status === 'running')
    .map((job) => job.job_id);

  const remember = useCallback(
    (rows: PendingJob[]) => {
      setNames((current) => {
        const next = { ...current };
        for (const row of rows) next[row.jobId] = row.filename;
        return next;
      });
      void rememberJobs(queueStorage, rows);
    },
    [queueStorage],
  );

  /** One tick of the poll, and also what the resume does on mount. */
  const tick = useCallback(
    async (ids: readonly string[]) => {
      if (ids.length === 0) return;
      const answer = await pollJobs(client, ids, copy.common.networkDown);
      if (!answer.ok) {
        setOffline(answer.offline);
        if (!answer.offline) setError(answer.detail);
        return;
      }
      setOffline(false);
      // A job that is not found is ABSENT, so the answer is folded over what is
      // on screen rather than replacing it: an id that names nothing must not
      // make the other rows disappear.
      const fresh = new Map(answer.data.map((job) => [job.job_id, job]));
      setJobs((current) => current.map((job) => fresh.get(job.job_id) ?? job));
      const done = answer.data.filter((job) => job.status === 'confirmed').map((job) => job.job_id);
      if (done.length > 0) void forgetJobs(queueStorage, done);
    },
    [client, copy, queueStorage],
  );

  // The resume, on mount and once. `useFocusEffect` is deliberately NOT used:
  // this screen holds a list of picked files that has not been sent, and a
  // re-read on every focus would fight with it for no gain — the poll below is
  // what keeps the readings fresh.
  useEffect(() => {
    let alive = true;
    (async () => {
      const pending = await readPending(queueStorage);
      if (!alive || pending.length === 0) return;
      setNames(Object.fromEntries(pending.map((row) => [row.jobId, row.filename])));
      const ids = pending.map((row) => row.jobId);
      const answer = await pollJobs(client, ids, copy.common.networkDown);
      if (!alive) return;
      if (!answer.ok) {
        setOffline(answer.offline);
        return;
      }
      setJobs(answer.data);
      setResumed(answer.data.filter((job) => job.status === 'done').length);
    })();
    return () => {
      alive = false;
    };
  }, [client, copy, queueStorage]);

  // The poll: every two seconds WHILE something is queued or running, and it
  // stops when nothing is. An interval that kept ticking over a settled list
  // would be a radio a phone cannot let sleep for no answer at all.
  const anyReading = watching.current.length > 0;
  useEffect(() => {
    if (!anyReading) return;
    const timer = setInterval(() => {
      void tick(watching.current);
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [anyReading, tick]);

  const pick = useCallback(async () => {
    setPicking(true);
    try {
      const answer = await DocumentPicker.getDocumentAsync({
        // `multiple`, because nobody flies once: a card comes back with eleven.
        multiple: true,
        // `text/plain` is what a DJI record IS, and `*/*` is there because a UTI
        // filter GREYS OUT files iOS does not classify as text — the failure #254
        // reported on the web, where an `accept` hid the pilot's own `.txt` in the
        // macOS dialog. The API decides what a file is from its first twelve
        // bytes (`logbook.py::looks_like_a_dji_record`), never from its name.
        type: ['text/plain', '*/*'],
        // The default, and it is load-bearing: a picked document's own URL lives
        // outside the app's sandbox and needs coordinated access, so the copy in
        // the cache is what the upload can stream from.
        copyToCacheDirectory: true,
      });
      if (answer.canceled) return;
      const files = answer.assets.map((asset) => ({
        uri: asset.uri,
        name: asset.name,
        size: typeof asset.size === 'number' ? asset.size : null,
        mimeType: asset.mimeType ?? null,
      }));
      // Appended and de-duplicated by URI: picking twice in a row is how somebody
      // adds the second half of a card, and it must not replace the first.
      setPicked((current) => {
        const seen = new Set(current.map((file) => file.uri));
        return [...current, ...files.filter((file) => !seen.has(file.uri))];
      });
    } finally {
      setPicking(false);
    }
  }, []);

  const upload = useCallback(
    async (files: readonly PickedFile[]) => {
      if (files.length === 0) return;
      setUploading(true);
      setError(null);
      try {
        // Chunks of twenty, which is the API's cap. A chunk that fails STOPS the
        // rest and keeps every file that has not been handed over: carrying on
        // against a dead connection is how a queue loses work.
        const left: PickedFile[] = [...files];
        for (const batch of chunk(files, MAX_FILES_PER_REQUEST)) {
          const answer = await uploadRecords(client, batch, copy.import.uploadFailed);
          if (!answer.ok) {
            setOffline(answer.offline);
            if (!answer.offline) setError(answer.detail);
            setPicked(left);
            return;
          }
          setOffline(false);
          for (const file of batch) {
            const index = left.findIndex((candidate) => candidate.uri === file.uri);
            if (index >= 0) left.splice(index, 1);
          }
          const queued = answer.data.filter((item) => item.kind === 'queued' && item.job);
          setJobs((current) => [
            ...queued.map((item) => item.job as Job),
            ...current.filter(
              (job) => !queued.some((item) => (item.job as Job).job_id === job.job_id),
            ),
          ]);
          remember(
            queued.map((item) => ({
              jobId: (item.job as Job).job_id,
              filename: item.filename ?? null,
              at: new Date().toISOString(),
            })),
          );
          setAsides((current) => [
            ...answer.data.filter((item) => item.kind !== 'queued'),
            ...current,
          ]);
          setPicked(left);
        }
      } finally {
        setUploading(false);
      }
    },
    [client, copy, remember],
  );

  // The fleet is read ONLY when a proposal arrived without an aircraft. See
  // `readAircraft`: asking again for what the record already told us is the
  // failure `DESIGN.md` forbids, and this is where that decision is enforced.
  const needsFleet = jobs.some(
    (job) => job.status === 'done' && readProposal(job.proposal).equipmentId === null,
  );
  useEffect(() => {
    if (!needsFleet || fleet.length > 0) return;
    let alive = true;
    void readAircraft(client).then((rows) => {
      if (alive) setFleet(rows);
    });
    return () => {
      alive = false;
    };
  }, [needsFleet, fleet.length, client]);

  const readings = jobs.length > 0 || asides.length > 0;
  const totalBytes = picked.reduce((sum, file) => sum + (file.size ?? 0), 0);
  const pickedLine = `${picked.length} ${
    picked.length === 1 ? copy.import.chosenOne : copy.import.chosenMany
  }${totalBytes > 0 ? ` · ${formatBytes(totalBytes)}` : ''}`;
  const resumedLine =
    resumed > 0
      ? `${resumed} ${resumed === 1 ? copy.import.unconfirmedOne : copy.import.unconfirmedMany}`
      : null;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={copy.import.offlineBanner} visible={offline && readings} />
        </>
      }
    >
      <PageHeader n="01" kicker={copy.import.kicker} title={copy.import.title} />
      <Text style={[type.body, { color: colors.mutedForeground, marginBottom: space.xl }]}>
        {copy.import.intro}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.import.retry}
          onAction={() => void upload(picked)}
        />
      ) : null}
      {offline && !readings ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={copy.import.offlineBanner}
        />
      ) : null}

      <SectionHeader n="02" label={copy.import.blockPick} />
      {/* `outline` and not the fill: picking files PREPARES the work and «subir»
        is the work, and rule (a) allows exactly one filled action per section.
        Two fills side by side is a screen that has not decided. */}
      <StudioButton
        label={copy.import.pick}
        variant="outline"
        onPress={() => void pick()}
        busy={picking}
      />
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
        {copy.import.accepts}
      </Text>
      <View style={{ marginTop: space.lg, marginBottom: space.xl }}>
        <Text style={[type.meta, { color: colors.mutedForeground }]}>{copy.import.doorTitle}</Text>
        <Text style={[type.caption, { color: colors.foreground, marginTop: space.xs }]}>
          {describeDoor(copy.import)}
        </Text>
      </View>

      {picked.length > 0 ? (
        <View style={{ marginBottom: space.xl }}>
          <View style={{ marginBottom: space.md }}>
            <Kicker label={pickedLine} />
          </View>
          {picked.map((file) => (
            <Card key={file.uri} style={{ marginBottom: space.sm }}>
              <Text style={[type.body, { color: colors.foreground }]}>{file.name}</Text>
              {formatBytes(file.size) ? (
                <Text style={[type.monoSmall, { color: colors.mutedForeground }]}>
                  {formatBytes(file.size)}
                </Text>
              ) : null}
              <StudioButton
                label={copy.import.remove}
                variant="rowDanger"
                style={{ alignSelf: 'flex-start', marginTop: space.sm }}
                onPress={() =>
                  setPicked((current) => current.filter((other) => other.uri !== file.uri))
                }
              />
            </Card>
          ))}
          <StudioButton
            label={picked.length === 1 ? copy.import.uploadOne : copy.import.uploadMany}
            busy={uploading}
            onPress={() => void upload(picked)}
            style={{ marginTop: space.sm }}
          />
          {picked.length > MAX_FILES_PER_REQUEST ? (
            <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
              {copy.import.inBatches}
            </Text>
          ) : null}
          {picked.length > 1 ? (
            <StudioButton
              label={copy.import.clear}
              variant="quiet"
              onPress={() => setPicked([])}
              style={{ alignSelf: 'flex-start', marginTop: space.sm }}
            />
          ) : null}
        </View>
      ) : null}

      <SectionHeader n="03" label={copy.import.blockJobs} />
      {resumedLine ? (
        <View style={{ marginBottom: space.md }}>
          <Kicker label={resumedLine} />
        </View>
      ) : null}

      {asides.map((item) => (
        <Notice
          key={`${item.kind}-${item.filename ?? ''}-${item.error_code ?? ''}`}
          tone={item.kind === 'refused' ? 'bad' : 'info'}
          kicker={item.kind === 'refused' ? copy.import.refusedKicker : copy.import.csvKicker}
          title={item.filename ?? copy.import.unnamedRecord}
          description={
            item.kind === 'refused'
              ? (item.error_message ?? copy.import.failedFallback)
              : copy.import.csvBody
          }
        />
      ))}

      {jobs.length === 0 ? (
        <EmptyState title={copy.import.empty} description={copy.import.emptyBody} />
      ) : (
        jobs.map((job) => (
          <JobCard
            key={job.job_id}
            job={job}
            filename={names[job.job_id] ?? null}
            fleet={fleet}
            onConfirmed={(flightId) => {
              void forgetJobs(queueStorage, [job.job_id]);
              router.push(`/(app)/flights/${flightId}`);
            }}
          />
        ))
      )}

      <DevImportTools
        copy={copy.import}
        onFollow={(ids) => {
          remember(ids.map((jobId) => ({ jobId, filename: null, at: new Date().toISOString() })));
          setJobs(
            ids.map((jobId) => ({ job_id: jobId, status: 'queued', battery_in_inventory: false })),
          );
          void tick(ids);
        }}
        onMeasure={() =>
          void upload([
            {
              // A `data:` URI, which React Native's own request handler streams
              // exactly like a `file://` one. It is what lets the multipart path
              // be measured on a simulator, where the document picker cannot be
              // driven — the API answers a per-file refusal for it, which is the
              // proof the body was split.
              uri: 'data:text/plain;base64,bWVkaWNpb24=',
              name: 'medicion-multipart.txt',
              size: 8,
              mimeType: 'text/plain',
            },
          ])
        }
      />
    </Screen>
  );
}

const TONE: Record<Job['status'], ChipTone> = {
  // `queued` and `running` are NEUTRAL: a state that is merely a state is not an
  // operational verdict, which is the kit's own rule for a chip's tone.
  queued: 'neutral',
  running: 'neutral',
  done: 'ok',
  failed: 'bad',
  confirmed: 'ok',
  duplicate: 'info',
};

/**
 * One reading, as a card. Top level and not nested inside the screen: a component
 * declared inside another is a NEW type on every render, so React would unmount
 * and remount every card on each poll — a press state and a chooser thrown away
 * twice a second.
 */
function JobCard({
  job,
  filename,
  fleet,
  onConfirmed,
}: {
  job: Job;
  filename: string | null;
  fleet: Equipment[];
  onConfirmed: (flightId: string) => void;
}) {
  const { client, copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [chosen, setChosen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  const label: Record<Job['status'], string> = {
    queued: copy.import.statusQueued,
    running: copy.import.statusRunning,
    done: copy.import.statusDone,
    failed: copy.import.statusFailed,
    confirmed: copy.import.statusConfirmed,
    duplicate: copy.import.statusDuplicate,
  };

  const proposal: Proposal | null = job.status === 'done' ? readProposal(job.proposal) : null;
  const aircraftId = proposal?.equipmentId ?? chosen;

  const confirm = useCallback(async () => {
    if (!proposal || !aircraftId) return;
    setBusy(true);
    setFailure(null);
    const answer = await confirmJob(
      client,
      job.job_id,
      confirmBody(proposal, aircraftId),
      copy.import.confirmFailed,
    );
    setBusy(false);
    if (!answer.ok) {
      setFailure(answer.detail);
      return;
    }
    onConfirmed(answer.data.id);
  }, [client, copy, job.job_id, proposal, aircraftId, onConfirmed]);

  return (
    <Card style={{ marginBottom: space.md }}>
      <View
        style={{
          flexDirection: 'row',
          justifyContent: 'space-between',
          alignItems: 'baseline',
          gap: space.sm,
        }}
      >
        <Text style={[type.heading, { color: colors.foreground, flexShrink: 1 }]}>
          {filename ?? copy.import.unnamedRecord}
        </Text>
        <Chip label={label[job.status]} tone={TONE[job.status]} />
      </View>

      {job.status === 'queued' || job.status === 'running' ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {copy.import.readingBody}
        </Text>
      ) : null}

      {job.status === 'failed' ? (
        <Text style={[type.body, { color: colors.foreground, marginTop: space.sm }]}>
          {/* The API's own sentence, already in the reader's language. */}
          {job.error_message ?? copy.import.failedFallback}
        </Text>
      ) : null}

      {job.status === 'duplicate' ? (
        <>
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
            {copy.import.duplicateBody}
          </Text>
          {job.flight_id ? (
            <StudioButton
              label={copy.import.duplicateLink}
              variant="row"
              glyph="go"
              style={{ alignSelf: 'flex-start' }}
              onPress={() => router.push(`/(app)/flights/${job.flight_id}`)}
            />
          ) : null}
        </>
      ) : null}

      {proposal ? (
        <View style={{ marginTop: space.md }}>
          <Divider />
          {proposal.flownOn ? (
            <Row label={copy.import.date} value={formatDate(proposal.flownOn, locale)} />
          ) : null}
          {proposal.startTime && proposal.endTime ? (
            <Row
              label={copy.import.time}
              value={`${formatClock(proposal.startTime)} – ${formatClock(proposal.endTime)}`}
            />
          ) : null}
          {proposal.durationMin !== null ? (
            <Row
              label={copy.import.duration}
              value={formatDuration(proposal.durationMin, copy.common.minutesShort)}
            />
          ) : null}
          <Row
            label={copy.import.place}
            value={proposal.place ?? copy.import.unknownPlace}
            mono={false}
          />
          {proposal.trackPoints !== null ? (
            <Row
              label={copy.import.samples}
              value={formatCount(proposal.trackPoints, locale)}
              stacked={false}
            />
          ) : null}
          <Row
            label={copy.import.aircraft}
            value={proposal.aircraftName ?? copy.flights.aircraft}
            mono={false}
            divider={false}
            trailing={
              proposal.equipmentId ? <Chip label={copy.import.aircraftMatched} tone="ok" /> : null
            }
          />

          {/* Said once, and only when the two clock times exist: a time that IS
              UTC and looks local is the one error nobody catches by reading. */}
          {proposal.startTime && proposal.timesZone ? (
            <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
              {`${copy.import.timesZoneBefore}${proposal.timesZone}${copy.import.timesZoneAfter}`}
            </Text>
          ) : null}
          {proposal.startTime && !proposal.timesZone ? (
            <Text style={[type.caption, { color: colors.warn, marginTop: space.sm }]}>
              {copy.import.timesNotConverted}
            </Text>
          ) : null}

          {/* The chooser exists ONLY when the proposal disagrees, i.e. when the
              record's serial is not in this studio's inventory. */}
          {proposal.equipmentId === null ? (
            <View style={{ marginTop: space.lg }}>
              <Text style={[type.meta, { color: colors.mutedForeground }]}>
                {copy.import.chooseAircraft}
              </Text>
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
                {copy.import.chooseAircraftBody}
              </Text>
              {fleet.length === 0 ? (
                <Text style={[type.caption, { color: colors.warn, marginTop: space.sm }]}>
                  {copy.import.noAircraft}
                </Text>
              ) : (
                fleet.map((aircraft) => (
                  <StudioButton
                    key={aircraft.id}
                    label={`${aircraft.brand ?? ''} ${aircraft.model}`.trim()}
                    variant={chosen === aircraft.id ? 'outline' : 'row'}
                    style={{ alignSelf: 'stretch', marginTop: space.sm }}
                    onPress={() => setChosen(aircraft.id)}
                  />
                ))
              )}
            </View>
          ) : null}

          {failure ? (
            <Text style={[type.caption, { color: colors.destructive, marginTop: space.sm }]}>
              {failure}
            </Text>
          ) : null}

          <StudioButton
            label={busy ? copy.import.confirming : copy.import.confirm}
            busy={busy}
            disabled={!isConfirmable(proposal, chosen)}
            onPress={() => void confirm()}
            style={{ marginTop: space.lg }}
          />
        </View>
      ) : null}
    </Card>
  );
}
