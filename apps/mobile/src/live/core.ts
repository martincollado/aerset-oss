// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341) on the phone: the SHARED rules, through one door.
 *
 * The queue of alerts, the owner's rule of when the voice speaks, the announcer and
 * the formats live in `packages/live-core` and are the SAME files the web's command
 * post runs (`apps/web/src/lib/live-*.ts` re-export them). A tablet in the field and
 * a browser on the same shoot must announce the same alerts in the same order, keep
 * the same silence before take-off and say the same words: two copies of those rules
 * would be two voices disagreeing over one sky.
 *
 * They are pure TypeScript with no import but `packages/numbers` (and, for the streamed
 * «Preguntar», `packages/agent-ui/activity-core.ts`), so Metro (whose
 * `watchFolders` already reach the repository root, `metro.config.js`) and Jest both
 * take them as they are. This is the only file of the app that spells the path, so a
 * move of the package is one line here.
 */

// The studio assistant's own stopwatch format, in whole seconds (`activity-core.ts`):
// the card counts the same way the chat panel does. `format.ts`'s `elapsed` below is
// the SESSION's clock (`00:12:40`), so this one travels under another name.
export {
  elapsed as elapsedSeconds,
  took,
} from '../../../../packages/agent-ui/activity-core.ts';
export * from '../../../../packages/live-core/alerts.ts';
export {
  type AnnouncedAlert,
  type AnnouncerLocale,
  type AnnouncerStyle,
  announce,
  announcerFor,
  compose,
  DEFAULT_STYLE,
  INTENT_SOUNDS,
  INTENTS,
  intentOf,
  normalise,
  REASONS,
  REPORT_REASON,
  reportAlert,
  reportFacts,
  STYLES,
  type VoiceIntent,
} from '../../../../packages/live-core/announcer.ts';
export {
  type AskProgress,
  type AskStreamAnswer,
  type AskStreamEvent,
  applyAskEvent,
  currentStep,
  type OwnStepKey,
  type ProgressRow,
  parseAskFrames,
  progressRows,
  readAskFrame,
  STEP_KEYS,
  startProgress,
  type ToolStepKey,
  toolStepKey,
} from '../../../../packages/live-core/ask-progress.ts';
export {
  applyTranscript,
  byLogOrder,
  CALL_SENT_SHOW_MS,
  type CallPress,
  type CallPresses,
  type CallStatus,
  type ChannelMessage,
  CREW_HOLD_MS,
  CREW_PRIORITY,
  CREW_TYPE,
  type CrewQueueAlert,
  callGroupStatus,
  callKey,
  callStatus,
  crewAlertsOf,
  crewKey,
  lastId,
  mergeMessages,
  nextNote,
  nextPruneIn,
  PENDING_GIVES_UP_MS,
  pressBegin,
  pressDone,
  pressPrune,
  SHARED_ANSWER_KIND,
  sharedAnswerOf,
  speaks,
  type TranscriptState,
  transcriptState,
  unreadCount,
} from '../../../../packages/live-core/crew.ts';
export {
  type EarconDeps,
  type EarconPlayer,
  earconOf,
  earconPlayer,
  silentEarcons,
} from '../../../../packages/live-core/earcons.ts';
export {
  ageShort,
  clockOf,
  countdown,
  countdownText,
  elapsed,
  liveFrequency,
  serverOffset,
  sessionClock,
  sizeShort,
  windFigure,
  windScale,
} from '../../../../packages/live-core/format.ts';
export {
  type LivePackage,
  PACKAGE_VERSION,
  type PackedZone,
  pack,
  packageKey,
  unpack,
} from '../../../../packages/live-core/package.ts';
export {
  kitLinesOf,
  normalizeCode,
  readScan,
  type ScanLine,
  type ScanOutcome,
  scanGate,
  scanOutcome,
} from '../../../../packages/live-core/scan.ts';
export {
  backoffMs as socketBackoffMs,
  CLOSE,
  FINAL_CLOSES,
  FIRST_CONNECT_GRACE_MS,
  type LiveSocket,
  openLiveSocket,
  SERVER_MESSAGES,
  type ServerMessage,
  type SocketEnvironment,
  type SocketLike,
  type SocketOptions,
  type SocketState,
  socketCovers,
  socketUrl,
  type TicketAnswer,
} from '../../../../packages/live-core/socket.ts';
export * from '../../../../packages/live-core/speaker.ts';
export * from '../../../../packages/live-core/speech.ts';
export {
  type AskMode,
  askMode,
  type BriefCardWords,
  briefRows,
  type IndicatorState,
  indicatorState,
  quotaShare,
  renewsLabel,
  SAMPLE_FACTS,
  SAMPLE_REASON,
  type SystemWhy,
  sectorOf,
  shortDuration,
  type VoiceSource,
  type VoiceStatus as CoreVoiceStatus,
  voiceSource,
} from '../../../../packages/live-core/voice-ui.ts';
