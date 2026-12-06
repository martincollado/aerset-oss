// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  EQUIPMENT_PARAM,
  EQUIPMENT_PATH,
  equipmentLink,
  equipmentQrSvg,
  isEquipmentId,
  shortLink,
  shortQrSvg,
} from './equipment-qr.ts';
import { encodeQr, MAX_VERSION, qrSvg } from './qr.ts';

/**
 * The label's QR carries the unit's address in the studio and NOTHING else (#281).
 *
 * The encoder itself is crossed against a reference implementation in
 * `qr.test.ts`, so what is pinned here is the PAYLOAD: the exact bytes, that
 * nothing but the origin, the path and the id can reach it, and that it fits the
 * encoder's ceiling on the longest origin this product serves.
 */

const ID = '019f8ec6-5398-7c3a-9b1e-0a1b2c3d4e5f';

describe('equipmentLink', () => {
  it('is the origin, the inventory path and the id, and nothing else', () => {
    assert.equal(
      equipmentLink('https://lowlevel.studio', ID),
      `https://lowlevel.studio/studio/equipo?pieza=${ID}`,
    );
  });

  it('carries exactly one query parameter, no fragment and no credentials', () => {
    const url = new URL(equipmentLink('https://lowlevel.studio', ID));
    assert.equal(url.pathname, EQUIPMENT_PATH);
    assert.deepEqual([...url.searchParams.keys()], [EQUIPMENT_PARAM]);
    assert.equal(url.searchParams.get(EQUIPMENT_PARAM), ID);
    assert.equal(url.hash, '');
    assert.equal(url.username + url.password, '');
  });

  it('folds the id to lower case, so one unit is one address', () => {
    assert.equal(
      equipmentLink('https://lowlevel.studio', ID.toUpperCase()),
      equipmentLink('https://lowlevel.studio', ID),
    );
  });

  it('keeps a port, which is what a laptop serves on', () => {
    assert.equal(
      equipmentLink('http://localhost:3000', ID),
      `http://localhost:3000/studio/equipo?pieza=${ID}`,
    );
  });

  it('REFUSES an origin that carries anything else, rather than stripping it', () => {
    for (const bad of [
      'https://lowlevel.studio/studio/equipo',
      'https://lowlevel.studio/?serial=SN-1',
      'https://lowlevel.studio/#eq-1',
      'https://owner:secret@lowlevel.studio',
      'javascript:alert(1)',
      'ftp://lowlevel.studio',
      'lowlevel.studio',
    ]) {
      assert.throws(() => equipmentLink(bad, ID), bad);
    }
  });

  it('refuses anything that is not a unit id', () => {
    for (const bad of ['', 'SN-12345', `${ID}&serial=SN-1`, '../../studio/ajustes']) {
      assert.throws(() => equipmentLink('https://lowlevel.studio', bad), bad);
      assert.equal(isEquipmentId(bad), false);
    }
    assert.equal(isEquipmentId(ID), true);
    assert.equal(isEquipmentId(null), false);
  });
});

describe('the symbol', () => {
  it('encodes exactly the link, drawn by the reference-checked encoder', () => {
    const link = equipmentLink('https://lowlevel.studio', ID);
    assert.equal(equipmentQrSvg('https://lowlevel.studio', ID, 'QR'), qrSvg(link, { label: 'QR' }));
  });

  it('fits the encoder on the longest origin this product serves', () => {
    for (const origin of [
      'https://lowlevel.studio',
      'https://lowlevel.now',
      'https://lowlevel-stg.operator.example.com',
      'http://localhost:3000',
    ]) {
      const { version } = encodeQr(equipmentLink(origin, ID));
      assert.ok(version <= MAX_VERSION, `${origin} → version ${version}`);
    }
  });

  it('prints the label only as the accessible name, never inside the code', () => {
    const svg = equipmentQrSvg('https://lowlevel.studio', ID, 'Código QR de «DJI Mini 4 Pro»');
    // The accessible name is escaped; the drawing is one path of modules.
    assert.match(svg, /aria-label="Código QR de «DJI Mini 4 Pro»"/);
    assert.equal((svg.match(/<path /g) ?? []).length, 1);
    assert.doesNotMatch(svg, /<text/);
  });
});

describe('the SHORT label of #371', () => {
  it('is the origin, /q/ and the folded code, and nothing else', () => {
    assert.equal(
      shortLink('https://app.aerset.com', '7k2-p9qx'),
      'https://app.aerset.com/q/7K2P9QX',
    );
    assert.throws(() => shortLink('https://app.aerset.com/studio', '7K2P9QX'));
    assert.throws(() => shortLink('https://app.aerset.com', 'not a code'));
  });

  it('is a version-3 symbol at level M on every origin we serve, against version 5', () => {
    for (const origin of [
      'https://app.aerset.com',
      'https://app.aerset.app',
      'http://localhost:4321',
    ]) {
      assert.equal(encodeQr(shortLink(origin, '7K2P9QX'), 'M').version, 3, origin);
      assert.equal(encodeQr(equipmentLink(origin, ID), 'M').version, 5, origin);
    }
  });

  it('draws at level M with the label as its accessible name only', () => {
    const svg = shortQrSvg('https://app.aerset.com', '7K2P9QX', 'Código QR de «Batería 1»');
    assert.equal(
      svg,
      qrSvg('https://app.aerset.com/q/7K2P9QX', { label: 'Código QR de «Batería 1»', level: 'M' }),
    );
    assert.match(svg, /viewBox="0 0 37 37"/);
  });
});
