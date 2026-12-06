// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The DJI vocabulary the log speaks, and the frontier between a CODE and a WORD.
 *
 * A flight log names its states in DJI's own identifiers — `GPSAtti`,
 * `RCOnekeyGoHome`, `Preascending`. They are not English and they are not
 * copy: they are the values the aircraft wrote, and printing them raw on a
 * screen is asking an operator to read a firmware enum.
 *
 * ## Where the lists come from, and why they are HERE and not in the catalogue
 *
 * Transcribed from `lvauvillier/dji-log-parser` (MIT), branch `master`, file
 * `dji-log-parser/src/record/osd.rs`, read on 2026-09-08: `FlightMode` (38 named
 * variants + `Unknown`), `FlightAction` (35 + `Unknown`) and `GoHomeStatus`
 * (7 + `Unknown`). Nothing of that crate is vendored or linked — this is the
 * NAMES, which are DJI's and not the crate's, the way an ICAO code is nobody's
 * copyright.
 *
 * The list of codes lives in this module and the WORDS live in
 * `i18n/{es,en}.ts` under `replay.*`, and that split is the whole point:
 *
 * - the codes are a fact about a file format and are the same in every
 *   language, so duplicating them per locale would be duplicating a fact that
 *   then drifts per locale (the rule `messages.ts` already states);
 * - the words are copy and belong where copy is reviewed and translated.
 *
 * What holds the two together is `dji.test.ts`, which fails when a locale is
 * short a code or carries one that does not exist. Without it the failure would
 * be silent and cosmetic — an operator reading `MCProtectGoHome` in the middle
 * of a Spanish sentence — which is exactly the class of bug nobody reports.
 *
 * ## An unknown code is PRINTED, never swallowed
 *
 * `label()` falls back to the raw code. DJI ships firmware faster than anybody
 * transcribes enums, and a mode this table has never heard of is still the mode
 * the aircraft was in: showing `Unknown(41)` is honest, showing nothing is a
 * hole in the timeline the reader cannot even see.
 */

/** `FlightMode`, in the crate's own order. `Unknown` closes the enum there and
 *  is a real value here: the parser emits it for a byte it does not know. */
export const FLIGHT_MODES = [
  'Manual',
  'Atti',
  'AttiCourseLock',
  'AttiHover',
  'Hover',
  'GPSBlake',
  'GPSAtti',
  'GPSCourseLock',
  'GPSHomeLock',
  'GPSHotPoint',
  'AssistedTakeoff',
  'AutoTakeoff',
  'AutoLanding',
  'AttiLanding',
  'GPSWaypoint',
  'GoHome',
  'ClickGo',
  'Joystick',
  'GPSAttiWristband',
  'Cinematic',
  'AttiLimited',
  'Draw',
  'GPSFollowMe',
  'ActiveTrack',
  'TapFly',
  'Pano',
  'Farming',
  'FPV',
  'GPSSport',
  'GPSNovice',
  'ConfirmLanding',
  'TerrainTracking',
  'NaviAdvGoHome',
  'NaviAdvLanding',
  'Tripod',
  'TrackHeadlock',
  'EngineStart',
  'GPSGentle',
  'Unknown',
] as const;

/** `FlightAction`: what the aircraft decided ON ITS OWN, and why. This is the
 *  list that makes an RTH readable — `SmartPowerGoHome` and `OutOfControlGoHome`
 *  are the same manoeuvre with two completely different causes. */
export const FLIGHT_ACTIONS = [
  'None',
  'WarningPowerGoHome',
  'WarningPowerLanding',
  'SmartPowerGoHome',
  'SmartPowerLanding',
  'LowVoltageLanding',
  'LowVoltageGoHome',
  'SeriousLowVoltageLanding',
  'RCOnekeyGoHome',
  'RCAssistantTakeoff',
  'RCAutoTakeoff',
  'RCAutoLanding',
  'AppAutoGoHome',
  'AppAutoLanding',
  'AppAutoTakeoff',
  'OutOfControlGoHome',
  'ApiAutoTakeoff',
  'ApiAutoLanding',
  'ApiAutoGoHome',
  'AvoidGroundLanding',
  'AirportAvoidLanding',
  'TooCloseGoHomeLanding',
  'TooFarGoHomeLanding',
  'AppWPMission',
  'WPAutoTakeoff',
  'GoHomeAvoid',
  'PGoHomeFinish',
  'VertLowLimitLanding',
  'BatteryForceLanding',
  'MCProtectGoHome',
  'MotorblockLanding',
  'AppRequestForceLanding',
  'FakeBatteryLanding',
  'RTHComingObstacleLanding',
  'IMUErrorRTH',
  'Unknown',
] as const;

/** `GoHomeStatus`: the PHASE of a return, which is what says whether the
 *  aircraft was still climbing to its RTH height or already coming back. */
export const GO_HOME_STATUS = [
  'Standby',
  'Preascending',
  'Align',
  'Ascending',
  'Cruise',
  'Braking',
  'Bypassing',
  'Unknown',
] as const;

export type FlightModeCode = (typeof FLIGHT_MODES)[number];
export type FlightActionCode = (typeof FLIGHT_ACTIONS)[number];
export type GoHomeStatusCode = (typeof GO_HOME_STATUS)[number];

/**
 * A code turned into a word, the code itself when the table has never heard of
 * it.
 *
 * It takes the dictionary rather than importing the catalogue: this module is
 * imported by the island, and an island that imports `i18n/messages` drags
 * `es.ts` AND `en.ts` — every page's copy — into the client bundle. Measured in
 * the chrome wave and written down in `messages.ts`; the slice travels as a
 * property, like everywhere else in the studio.
 */
export function label(dictionary: Readonly<Record<string, string>>, code: string | null): string {
  if (!code) return '';
  return dictionary[code] ?? code;
}
