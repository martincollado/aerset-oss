// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): the queue of alerts — the web's door to the SHARED queue.
 *
 * The rules live once, in `packages/live-core/alerts.ts`, because the phone
 * (`apps/mobile`, the same command post on an iPad) has to announce exactly what
 * this screen announces, in the same order and on the same policy. Two copies of
 * «when may this key be said again» would be two voices disagreeing over one sky.
 *
 * What stays here is what only the web has: its wire types (`LiveAlert`, paired
 * with the API in `test_wire_field_names.py`) bound onto the generic queue, and
 * `emptyFacts`, which spells every field of the web's `LiveAlertFacts`.
 */

import type {
  QueueEntry as CoreQueueEntry,
  Reconciled as CoreReconciled,
} from '../../../../packages/live-core/alerts.ts';
import type { LiveAlert, LiveAlertFacts } from './live.ts';

export {
  type AlertTone,
  byQueueOrder,
  CONNECTION_LOST_KEY,
  connectionLost,
  DEFAULT_POLICY,
  type Memories,
  type Memory,
  mergeAlerts,
  rankOf,
  reconcile,
  SEVERITY_RANK,
  splitSentence,
  toneOf,
} from '../../../../packages/live-core/alerts.ts';

export type QueueEntry = CoreQueueEntry<LiveAlert>;
export type Reconciled = CoreReconciled<LiveAlert>;

/** Facts with every field empty, for an alert the CLIENT builds. */
export function emptyFacts(): LiveAlertFacts {
  return {
    distance_km: null,
    bearing_deg: null,
    sector: null,
    closing: null,
    track_deg: null,
    ground_speed_kt: null,
    altitude_ft: null,
    altitude_kind: null,
    category: null,
    count: null,
    band_from_ground: null,
    factor: null,
    factors: null,
    measured_ms: null,
    limit_ms: null,
    hour: null,
    own_limit: null,
    aircraft: null,
    height_m: null,
    notam_id: null,
    floor_text: null,
    schedule_known: null,
    activates_at: null,
    event: null,
    threshold_min: null,
    minutes: null,
    clock: null,
    kp: null,
    scale: null,
    source: null,
    age_s: null,
  };
}
