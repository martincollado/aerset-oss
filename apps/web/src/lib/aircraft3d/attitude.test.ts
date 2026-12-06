// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { bodyRotation, gimbalRotationX, noseVector, rightVector } from './attitude.ts';

const near = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-9, `${a} ≠ ${b}`);

test('level and heading north, the nose points +Z and the right side −X (east)', () => {
  const r = bodyRotation(0, 0, 0);
  assert.deepEqual(
    noseVector(r).map((v) => Math.round(v) + 0),
    [0, 0, 1],
  );
  assert.deepEqual(
    rightVector(r).map((v) => Math.round(v) + 0),
    [-1, 0, 0],
  );
});

test('positive pitch lifts the nose (nose up), as the reference record measured', () => {
  const [, y] = noseVector(bodyRotation(30, 0, 0));
  assert.ok(y > 0, 'nose went down on positive pitch');
  near(y, Math.sin((30 * Math.PI) / 180));
});

test('negative pitch — forward flight — puts the nose down', () => {
  const [, y] = noseVector(bodyRotation(-20, 0, 0));
  assert.ok(y < 0);
});

test('positive roll dips the RIGHT side, which is how the aircraft slides right', () => {
  const [, y] = rightVector(bodyRotation(0, 25, 0));
  assert.ok(y < 0, 'right wing went up on positive roll');
});

test('yaw is a heading clockwise from north: 90° turns the nose to −X (east)', () => {
  const [x, , z] = noseVector(bodyRotation(0, 0, 90));
  near(x, -1);
  near(z, 0);
});

test('a heading of −90° turns the nose to +X (west)', () => {
  const [x] = noseVector(bodyRotation(0, 0, -90));
  near(x, 1);
});

test('a sample the log did not carry draws LEVEL on that axis, never a NaN', () => {
  const r = bodyRotation(Number.NaN, Number.NaN, Number.NaN);
  assert.deepEqual(
    [r.x, r.y, r.z].map((v) => v + 0),
    [0, 0, 0],
  );
  assert.equal(gimbalRotationX(Number.NaN) + 0, 0);
});

test('the gimbal at −90 looks straight down', () => {
  const rx = gimbalRotationX(-90);
  // A camera looking along +Z, pitched by rx about X: +Z → (0, −sin rx, cos rx).
  near(-Math.sin(rx), -1);
});

test('the order is the one an autopilot reports: yaw, then pitch, then roll', () => {
  const r = bodyRotation(10, 20, 30);
  assert.equal(r.order, 'YXZ');
});
