// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the decisions the voice components take — how
 * «Preguntar» listens, what the indicator says, the rows of the parte card. Shared
 * with the phone in `packages/live-core/voice-ui.ts`.
 */
export {
  type AskAbilities,
  type AskMode,
  askMode,
  type BriefCardWords,
  type BriefRows,
  briefRows,
  clockOf,
  type IndicatorState,
  indicatorState,
  quotaShare,
  renewsLabel,
  SAMPLE_FACTS,
  SAMPLE_REASON,
  type Sector,
  type SystemWhy,
  sectorOf,
  shortDuration,
  type VoiceSource,
  voiceSource,
} from '../../../../packages/live-core/voice-ui.ts';
