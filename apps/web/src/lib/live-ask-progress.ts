// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando»: «Preguntar» streamed — the frames of `/v1/live/voice/ask/stream` and the
 * progress the card paints while it waits. The rules live once, in
 * `packages/live-core/ask-progress.ts`, because the phone reads the same stream.
 */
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
  type Step,
  startProgress,
  type ToolStepKey,
  toolStepKey,
} from '../../../../packages/live-core/ask-progress.ts';
