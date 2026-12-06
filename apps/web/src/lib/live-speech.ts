// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): WHEN the voice speaks — the owner's rule. It lives once, in
 * `packages/live-core/speech.ts`, shared with the phone: the iPad's command post
 * must keep the same silence before take-off and the same parte every 15 minutes.
 */
export {
  BRIEF_EVERY_MIN,
  type BriefFacts,
  type BriefWords,
  briefing,
  minutesToBrief,
  nextBriefAt,
  type PhasedChecklist,
  spokenDuration,
  type VoiceState,
  voiceState,
} from '../../../../packages/live-core/speech.ts';
