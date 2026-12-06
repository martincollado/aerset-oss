// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): how the live view writes its figures — the decimal comma, the
 * age of every datum, the countdown in hours and minutes, and the radio frequency
 * that keeps its DOT. Shared with the phone in `packages/live-core/format.ts`.
 */
export {
  type AgeUnits,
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
