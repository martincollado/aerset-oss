// SPDX-License-Identifier: AGPL-3.0-or-later
import * as ImagePicker from 'expo-image-picker';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Image, Modal, ScrollView, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { AersetClient } from '@/api/client';
import type { LiveMessages } from '@/i18n/messages';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { LoadingLine, StudioButton } from '@/ui';
import type { LiveChecklist, LiveChecklistItem, SocketVideosPush } from './model';
import { PreflightRecorder } from './PreflightRecorder';
import { Numeral, Panel } from './parts';
import {
  type Clip,
  extractKeyframes,
  fetchFrame,
  isWorking,
  type Keyframe,
  libraryRefusal,
  listPreflightVideos,
  markableItem,
  newestFirst,
  POLL_MS,
  type PreflightFrame,
  type PreflightVideo,
  removePreflightVideo,
  shouldPoll,
  uploadPreflightVideo,
  wholeSecond,
} from './preflight-video';

type Words = LiveMessages['preflightVideo'];

export type UploadPhase =
  | { kind: 'idle' }
  | { kind: 'preparing' }
  | { kind: 'uploading'; fraction: number };

export type PreflightVideos = {
  videos: PreflightVideo[];
  phase: UploadPhase;
  error: string | null;
  canRetry: boolean;
  submit(clip: Clip): Promise<void>;
  retry(): void;
  dismiss(): void;
  remove(videoId: string): Promise<boolean>;
  fail(message: string): void;
};

/**
 * The card's behaviour: read the session's clips, poll every ~4 s while one is
 * queued or being read, upload a new one with its keyframes, remove one. A fixture
 * (development only) is served as it is and nothing is called.
 */
export function usePreflightVideos(options: {
  client: AersetClient;
  shootId: string;
  sessionId: string | null;
  fixture: PreflightVideo[] | null;
  words: Words;
  /** The live socket's last `videos` push (ADR-059). */
  pushed?: SocketVideosPush | null;
  /** The live socket is connected: the list is pushed, nothing polls. */
  socketLive?: boolean;
}): PreflightVideos {
  const { client, shootId, sessionId, fixture } = options;
  const socketLive = options.socketLive ?? false;
  const pushed = options.pushed ?? null;
  const words = useRef(options.words);
  words.current = options.words;
  const [videos, setVideos] = useState<PreflightVideo[]>(() => fixture ?? []);
  const [phase, setPhase] = useState<UploadPhase>({ kind: 'idle' });
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<{ clip: Clip; frames: Keyframe[] } | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const refresh = useCallback(async () => {
    if (fixture || !sessionId) return;
    const r = await listPreflightVideos(client, shootId, sessionId);
    if (!alive.current) return;
    if (r.ok) setVideos(newestFirst(r.data));
    // No line: the clips on screen stay as they are and the next poll tries again.
    else if (r.status !== null) setError(r.detail ?? words.current.readFailed);
  }, [client, fixture, sessionId, shootId]);

  useEffect(() => {
    if (fixture) return;
    setVideos([]);
    void refresh();
  }, [fixture, refresh]);

  // A push for THIS session replaces the list (ADR-059): the worker's reading arrives
  // the moment it is written, instead of on the next poll.
  useEffect(() => {
    if (fixture || !pushed || pushed.session_id !== sessionId) return;
    setVideos(newestFirst(pushed.videos));
  }, [fixture, pushed, sessionId]);

  // The poll is the FALLBACK of the live socket: only while it is down.
  const polling = !fixture && !socketLive && sessionId !== null && shouldPoll(videos);
  useEffect(() => {
    if (!polling) return;
    const id = setInterval(() => void refresh(), POLL_MS);
    return () => clearInterval(id);
  }, [polling, refresh]);

  const send = useCallback(
    async (clip: Clip, frames: Keyframe[]) => {
      if (!sessionId) return;
      setPhase({ kind: 'uploading', fraction: 0 });
      const r = await uploadPreflightVideo(
        client,
        { shootId, sessionId, clip, frames },
        (fraction) => {
          if (alive.current) setPhase({ kind: 'uploading', fraction });
        },
      );
      if (!alive.current) return;
      setPhase({ kind: 'idle' });
      if (r.ok) {
        setPending(null);
        setVideos((list) => newestFirst([r.data, ...list.filter((v) => v.id !== r.data.id)]));
        return;
      }
      if (r.status === null) {
        // The valley ate the signal: the clip and its frames are kept for a retry.
        setPending({ clip, frames });
        setError(words.current.offline);
        return;
      }
      // 402 (assistant quota), 409 (session ended), 422 (the clip): the API's sentence.
      setPending(null);
      setError(r.detail ?? words.current.uploadFailed);
    },
    [client, sessionId, shootId],
  );

  const submit = useCallback(
    async (clip: Clip) => {
      if (fixture || !sessionId) return;
      setError(null);
      setPending(null);
      setPhase({ kind: 'preparing' });
      const frames = await extractKeyframes(clip.uri, clip.durationMs);
      if (!alive.current) return;
      await send(clip, frames);
    },
    [fixture, send, sessionId],
  );

  const retry = useCallback(() => {
    if (!pending) return;
    setError(null);
    void send(pending.clip, pending.frames);
  }, [pending, send]);

  const remove = useCallback(
    async (videoId: string) => {
      if (fixture) {
        setVideos((list) => list.filter((v) => v.id !== videoId));
        return true;
      }
      const r = await removePreflightVideo(client, shootId, videoId);
      if (!alive.current) return false;
      if (r.ok) {
        setVideos((list) => list.filter((v) => v.id !== videoId));
        return true;
      }
      setError(r.detail ?? words.current.removeFailed);
      return false;
    },
    [client, fixture, shootId],
  );

  return {
    videos,
    phase,
    error,
    canRetry: pending !== null,
    submit,
    retry,
    dismiss: () => {
      setError(null);
      setPending(null);
    },
    remove,
    fail: (message) => setError(message),
  };
}

/**
 * «Vídeo del sitio» (#370): film the site before take-off and read what the
 * assistant SAW in it. It advises and never decides: every sentence of the reading
 * is the API's, the disclaimer travels with it, there is no verdict colour, and a
 * proposal is ticked by the PILOT through the screen's own checklist path
 * (`onTick` = `useRodando.tick`, the session event queued offline like any mark).
 * It never blocks the checklist.
 *
 * Two shapes, chosen by the screen:
 * - **inline** (phone, tablet portrait): the whole card in the column;
 * - **compact** (tablet landscape): one summary row that FITS the status column,
 *   which opens a sheet with the whole card — the column must not scroll.
 */
export function PreflightVideoCard({
  shootId,
  sessionId,
  checklist,
  onTick,
  compact,
  fixture,
  pushed = null,
  socketLive = false,
}: {
  shootId: string;
  sessionId: string | null;
  checklist: LiveChecklist | null;
  onTick(item: LiveChecklistItem): void;
  compact: boolean;
  fixture: PreflightVideo[] | null;
  /** The live socket's last `videos` push (ADR-059). */
  pushed?: SocketVideosPush | null;
  socketLive?: boolean;
}) {
  const { client, copy, baseUrl, state } = useSession();
  const words = copy.live.preflightVideo;
  const token = state.status === 'linked' ? state.token : null;
  const { colors, space, type } = useTheme();
  const v = usePreflightVideos({
    client,
    shootId,
    sessionId,
    fixture,
    words,
    pushed,
    socketLive,
  });
  const [sheet, setSheet] = useState(false);

  const body = (
    <CardBody
      v={v}
      words={words}
      sessionId={sessionId}
      checklist={checklist}
      onTick={onTick}
      fixture={fixture !== null}
      baseUrl={baseUrl}
      token={token}
    />
  );

  if (!compact) return <Panel testID="preflight-video">{body}</Panel>;

  const latest = v.videos[0] ?? null;
  const summary =
    v.phase.kind === 'uploading'
      ? words.uploading.replace('{n}', String(Math.round(v.phase.fraction * 100)))
      : v.phase.kind === 'preparing'
        ? words.preparing
        : latest
          ? latest.status_label
          : sessionId
            ? words.summaryNone
            : words.needsSession;
  return (
    <>
      <Panel testID="preflight-video-summary">
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
          <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
            <Numeral n="07" label={words.kicker} />
            <Text numberOfLines={2} style={[type.caption, { color: colors.foreground }]}>
              {summary}
            </Text>
          </View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <StudioButton label={words.open} variant="outline" onPress={() => setSheet(true)} />
          </View>
        </View>
      </Panel>
      <Modal
        visible={sheet}
        animationType="slide"
        presentationStyle="pageSheet"
        supportedOrientations={['portrait', 'portrait-upside-down', 'landscape']}
        onRequestClose={() => setSheet(false)}
      >
        <SafeAreaView
          edges={['top', 'left', 'right', 'bottom']}
          style={{ flex: 1, backgroundColor: colors.background }}
        >
          <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
            {body}
            <StudioButton label={words.close} variant="quiet" onPress={() => setSheet(false)} />
          </ScrollView>
        </SafeAreaView>
      </Modal>
    </>
  );
}

function CardBody({
  v,
  words,
  sessionId,
  checklist,
  onTick,
  fixture,
  baseUrl,
  token,
}: {
  v: PreflightVideos;
  words: Words;
  sessionId: string | null;
  checklist: LiveChecklist | null;
  onTick(item: LiveChecklistItem): void;
  fixture: boolean;
  baseUrl: string;
  token: string | null;
}) {
  const { colors, space, type } = useTheme();
  const [recorder, setRecorder] = useState(false);
  const busy = v.phase.kind !== 'idle';
  const closeRecorder = useCallback(() => setRecorder(false), []);

  const pick = async () => {
    v.dismiss();
    try {
      // No permission is asked: the system's picker (PHPicker on iOS 14+, the photo
      // picker on Android 13+) hands over only what the pilot chose.
      const picked = await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ['videos'],
        allowsMultipleSelection: false,
      });
      const asset = picked.canceled ? null : (picked.assets[0] ?? null);
      if (!asset) return;
      const refusal = libraryRefusal(asset);
      if (refusal) {
        v.fail(words[refusal]);
        return;
      }
      void v.submit({
        uri: asset.uri,
        mimeType: asset.mimeType ?? null,
        durationMs: Math.round(asset.duration ?? 0),
      });
    } catch {
      v.fail(words.pickFailed);
    }
  };

  return (
    <View style={{ gap: space.sm }}>
      <Numeral n="07" label={words.kicker} />
      {v.videos.length === 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{words.lead}</Text>
      ) : null}
      {sessionId === null && !fixture ? (
        <Text style={[type.caption, { color: colors.foreground }]}>{words.needsSession}</Text>
      ) : busy ? (
        <UploadLine phase={v.phase} words={words} />
      ) : (
        <View style={{ gap: space.sm }}>
          <StudioButton label={words.record} onPress={() => setRecorder(true)} />
          <StudioButton label={words.pick} variant="outline" onPress={() => void pick()} />
        </View>
      )}
      {v.error ? (
        <View
          accessibilityRole="alert"
          style={{
            gap: space.xs,
            borderLeftWidth: 4,
            borderLeftColor: colors.warn,
            paddingLeft: space.sm,
          }}
        >
          <Text style={[type.body, { color: colors.foreground }]}>{v.error}</Text>
          {v.canRetry ? (
            <StudioButton label={words.retry} variant="outline" onPress={v.retry} />
          ) : null}
          <StudioButton label={words.dismiss} variant="quiet" onPress={v.dismiss} />
        </View>
      ) : null}
      {v.videos.map((video) => (
        <VideoBlock
          key={video.id}
          video={video}
          words={words}
          checklist={checklist}
          onTick={onTick}
          onRemove={v.remove}
          fixture={fixture}
          baseUrl={baseUrl}
          token={token}
        />
      ))}
      <PreflightRecorder
        visible={recorder}
        words={words}
        onClose={closeRecorder}
        onError={v.fail}
        onDone={(clip) => {
          setRecorder(false);
          void v.submit(clip);
        }}
      />
    </View>
  );
}

function UploadLine({ phase, words }: { phase: UploadPhase; words: Words }) {
  const { colors, space } = useTheme();
  if (phase.kind === 'preparing') return <LoadingLine label={words.preparing} />;
  if (phase.kind !== 'uploading') return null;
  const percent = Math.round(phase.fraction * 100);
  return (
    <View style={{ gap: space.xs }} testID="preflight-uploading">
      <LoadingLine label={words.uploading.replace('{n}', String(percent))} />
      <View
        style={{ height: 4, borderRadius: 2, backgroundColor: colors.muted, overflow: 'hidden' }}
      >
        <View style={{ height: 4, width: `${percent}%`, backgroundColor: colors.foreground }} />
      </View>
    </View>
  );
}

function VideoBlock({
  video,
  words,
  checklist,
  onTick,
  onRemove,
  fixture,
  baseUrl,
  token,
}: {
  video: PreflightVideo;
  words: Words;
  checklist: LiveChecklist | null;
  onTick(item: LiveChecklistItem): void;
  onRemove(videoId: string): Promise<boolean>;
  fixture: boolean;
  baseUrl: string;
  token: string | null;
}) {
  const { colors, space, type, border } = useTheme();
  const [asking, setAsking] = useState(false);
  const [removing, setRemoving] = useState(false);
  const reading = video.reading;
  return (
    <View
      testID={`preflight-video-${video.id}`}
      style={{
        gap: space.sm,
        borderTopWidth: border.hairline,
        borderTopColor: colors.border,
        paddingTop: space.sm,
      }}
    >
      {isWorking(video) ? (
        <LoadingLine label={video.status_label} />
      ) : (
        <Text style={[type.meta, { color: colors.mutedForeground }]}>{video.status_label}</Text>
      )}
      {video.error ? (
        <Text style={[type.body, { color: colors.foreground }]}>{video.error}</Text>
      ) : null}
      {video.frames.length > 0 ? (
        <View style={{ flexDirection: 'row', gap: space.xs }}>
          {video.frames.map((frame) => (
            <FrameThumb
              key={frame.id}
              frame={frame}
              words={words}
              fixture={fixture}
              baseUrl={baseUrl}
              token={token}
            />
          ))}
        </View>
      ) : null}
      {reading ? (
        <View style={{ gap: space.sm }}>
          {/* The disclaimer sits ON the reading, never in the small print under it. */}
          <Text
            testID="preflight-disclaimer"
            style={[
              type.caption,
              {
                color: colors.foreground,
                borderLeftWidth: 4,
                borderLeftColor: colors.info,
                paddingLeft: space.sm,
              },
            ]}
          >
            {reading.disclaimer}
          </Text>
          {reading.observations.length > 0 ? (
            <View style={{ gap: space.sm }}>
              <Text style={[type.meta, { color: colors.mutedForeground }]}>
                {words.observationsTitle}
              </Text>
              {reading.observations.map((o) => (
                <View key={`${o.category}:${o.at_s ?? ''}:${o.seen}`} style={{ gap: 2 }}>
                  <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                    {o.category_label}
                  </Text>
                  <Text style={[type.body, { color: colors.foreground }]}>{o.seen}</Text>
                  <Text style={[type.caption, { color: colors.mutedForeground }]}>
                    {[
                      o.where,
                      o.at_s !== null
                        ? words.observationAt.replace('{s}', String(Math.round(o.at_s)))
                        : null,
                      o.confidence_label,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </Text>
                </View>
              ))}
            </View>
          ) : null}
          {reading.withheld_note ? (
            <Text style={[type.caption, { color: colors.mutedForeground }]}>
              {reading.withheld_note}
            </Text>
          ) : null}
          {reading.nothing_flagged_note ? (
            <Text style={[type.caption, { color: colors.foreground }]}>
              {reading.nothing_flagged_note}
            </Text>
          ) : null}
          {reading.proposals.length > 0 ? (
            <View style={{ gap: space.sm }}>
              <Text style={[type.meta, { color: colors.mutedForeground }]}>
                {reading.proposals_title}
              </Text>
              <Text style={[type.caption, { color: colors.mutedForeground }]}>
                {reading.proposals_hint}
              </Text>
              {reading.proposals.map((p) => {
                const item = markableItem(p, checklist);
                return (
                  <View key={p.ref} style={{ gap: 2 }} testID={`preflight-proposal-${p.ref}`}>
                    <Text style={[type.body, { color: colors.foreground }]}>{p.label}</Text>
                    <Text style={[type.caption, { color: colors.mutedForeground }]}>
                      {p.reason}
                    </Text>
                    {item ? (
                      <StudioButton
                        label={words.mark}
                        variant="outline"
                        onPress={() => onTick(item)}
                      />
                    ) : null}
                  </View>
                );
              })}
            </View>
          ) : null}
        </View>
      ) : null}
      <Text style={[type.caption, { color: colors.mutedForeground }]}>{video.retention_note}</Text>
      {asking ? (
        <View style={{ gap: space.xs }}>
          <Text style={[type.body, { color: colors.foreground }]}>{words.removeQuestion}</Text>
          <StudioButton
            label={words.removeConfirm}
            variant="danger"
            busy={removing}
            onPress={() => {
              setRemoving(true);
              void onRemove(video.id).then((ok) => {
                setRemoving(false);
                if (!ok) setAsking(false);
              });
            }}
          />
          <StudioButton
            label={words.removeCancel}
            variant="quiet"
            onPress={() => setAsking(false)}
          />
        </View>
      ) : (
        <StudioButton label={words.remove} variant="outline" onPress={() => setAsking(true)} />
      )}
    </View>
  );
}

/** One keyframe with its second. Downloaded behind the credential, or a grey box. */
function FrameThumb({
  frame,
  words,
  fixture,
  baseUrl,
  token,
}: {
  frame: PreflightFrame;
  words: Words;
  fixture: boolean;
  baseUrl: string;
  token: string | null;
}) {
  const { colors, space, type, radius } = useTheme();
  const [uri, setUri] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  // Keyed on the frame's id and address, never on the object: every poll hands
  // over a new object for the same frame, and a re-download per poll is waste.
  const frameId = frame.id;
  const frameUrl = frame.url;
  useEffect(() => {
    if (fixture || !frameUrl) return;
    let alive = true;
    void fetchFrame({ baseUrl, token, frame: { id: frameId, url: frameUrl } }).then((local) => {
      if (!alive) return;
      if (local) setUri(local);
      else setFailed(true);
    });
    return () => {
      alive = false;
    };
  }, [baseUrl, fixture, frameId, frameUrl, token]);
  const second = words.frameAt.replace('{s}', String(wholeSecond(frame.t_ms)));
  return (
    <View style={{ flex: 1, minWidth: 0, gap: space.xs }}>
      <View
        style={{
          aspectRatio: 16 / 9,
          borderRadius: radius.md,
          overflow: 'hidden',
          backgroundColor: colors.muted,
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {uri ? (
          <Image
            source={{ uri }}
            accessibilityLabel={second}
            style={{ width: '100%', height: '100%' }}
            resizeMode="cover"
          />
        ) : failed ? (
          <Text style={[type.metaXs, { color: colors.mutedForeground, textAlign: 'center' }]}>
            {words.frameMissing}
          </Text>
        ) : null}
      </View>
      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{second}</Text>
    </View>
  );
}
