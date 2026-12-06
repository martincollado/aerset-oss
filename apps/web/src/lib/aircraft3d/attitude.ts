// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE AIRCRAFT'S ATTITUDE, turned into a rotation a 3D model can wear.
 *
 * This file imports NOTHING, on purpose: it is the one piece of the 3D viewer
 * that can be wrong in silence — a drone drawn nose-down while it climbed reads
 * as a perfectly plausible drone — so it is the piece that runs under
 * `node --test` without a renderer, and the renderer applies exactly what this
 * returns and decides nothing of its own.
 *
 * ## The log's convention, MEASURED and not assumed
 *
 * `replay.v1` carries `pitch`, `roll` and `yaw` in degrees at 0,1° (`djilog.py`,
 * `_SERIES`). Which way each one points is not written anywhere in the format,
 * so it was measured on the reference record (`src/fixtures/replay-sample.json`,
 * 4.323 samples of a Mini 3 Pro) against what the aircraft then DID, the same way
 * `lib/replay/sticks.ts` measured the four stick channels:
 *
 * | column  | crossed against                 | r      | samples |
 * |---------|---------------------------------|--------|---------|
 * | `pitch` | speed along its own nose        | −0,36  | 716     |
 * | `roll`  | speed towards its own right     | +0,37  | 162     |
 *
 * A multirotor flies forward by tipping its nose DOWN, so a negative correlation
 * means **positive pitch is nose UP**; and it slides right by dipping its right
 * side, so **positive roll is right side DOWN**. `yaw` runs −180…180 and is the
 * heading, clockwise from north, which is what a compass says. That is the
 * aeronautical convention, and it is written here because the three axes are
 * equally plausible upside down and nothing on screen would look broken.
 *
 * ## The model's frame
 *
 * The aircraft models this viewer loads are normalised so that the NOSE points
 * to +Z and UP is +Y, in metres, sitting on Y = 0 (see `models.ts` for how each
 * file gets there). three.js is right-handed, so with those two fixed the RIGHT
 * side of the aircraft is **−X** — facing north with up above you, east is on
 * your right, and `up × north = west`. With the right-hand rule:
 *
 *  - nose up (positive pitch) is a rotation about X that lifts +Z: rotating +Z
 *    by +θ about X sends it towards −Y, so the rotation is **−pitch**;
 *  - right side down (positive roll) is a rotation about Z that sends −X towards
 *    −Y: +θ about Z sends −X to −Y already, so the rotation is **+roll**;
 *  - heading clockwise seen from above is a NEGATIVE rotation about +Y in a
 *    right-handed frame, so the rotation is **−yaw** — and a heading of 90°
 *    (east) lands the nose on −X, which is where east is in this frame.
 *
 * The order is yaw, then pitch, then roll about the body's own axes — three.js
 * spells that `'YXZ'` — which is how an autopilot reports them.
 */

/** Degrees → radians. */
const RAD = Math.PI / 180;

export const EULER_ORDER = 'YXZ' as const;

export interface BodyRotation {
  /** Radians about X, the pitch axis. */
  x: number;
  /** Radians about Y, the yaw axis. */
  y: number;
  /** Radians about Z, the roll axis. */
  z: number;
  order: typeof EULER_ORDER;
}

/**
 * The rotation to give a model whose nose is +Z and whose up is +Y.
 *
 * A `NaN` in any input — a sample the log did not carry — comes out as ZERO on
 * that axis and not as a NaN rotation, which would blank the model: the aircraft
 * is drawn level on the axis nobody measured, and the caller says so in words
 * if it matters (`AircraftView` does).
 */
export function bodyRotation(pitchDeg: number, rollDeg: number, yawDeg: number): BodyRotation {
  const safe = (v: number) => (Number.isFinite(v) ? v : 0);
  return {
    x: -safe(pitchDeg) * RAD,
    y: -safe(yawDeg) * RAD,
    z: safe(rollDeg) * RAD,
    order: EULER_ORDER,
  };
}

/**
 * The gimbal's pitch as a rotation about the camera's own X axis, in the same
 * frame: the log's −90 is straight down, 0 is level, and a few degrees positive
 * is looking up. Same sign rule as the body's pitch.
 */
export function gimbalRotationX(gimbalPitchDeg: number): number {
  return -(Number.isFinite(gimbalPitchDeg) ? gimbalPitchDeg : 0) * RAD;
}

/**
 * Where the nose points after `rotation`, as a unit vector in the world frame.
 *
 * Only the test needs this, but it lives here and not in the test so that what
 * is checked is THIS module's idea of its own frame: intrinsic Y·X·Z applied to
 * the model's nose (0, 0, 1). Hand-rolled rotation matrices, no dependency.
 */
export function noseVector(r: BodyRotation): [number, number, number] {
  return rotate(r, [0, 0, 1]);
}

/** Where the right side points after `rotation` — (−1, 0, 0) in the body. */
export function rightVector(r: BodyRotation): [number, number, number] {
  return rotate(r, [-1, 0, 0]);
}

function rotate(r: BodyRotation, v: [number, number, number]): [number, number, number] {
  // Intrinsic YXZ: the body first yaws about world Y, then pitches about its
  // own X, then rolls about its own Z — which, as matrices, is R = Ry · Rx · Rz
  // applied to a body vector. So apply Z, then X, then Y.
  let [x, y, z] = v;
  // Rz
  [x, y] = [x * Math.cos(r.z) - y * Math.sin(r.z), x * Math.sin(r.z) + y * Math.cos(r.z)];
  // Rx
  [y, z] = [y * Math.cos(r.x) - z * Math.sin(r.x), y * Math.sin(r.x) + z * Math.cos(r.x)];
  // Ry
  [x, z] = [x * Math.cos(r.y) + z * Math.sin(r.y), -x * Math.sin(r.y) + z * Math.cos(r.y)];
  return [x, y, z];
}
