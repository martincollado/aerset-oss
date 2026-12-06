// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  currentEntry,
  currentGroupKey,
  currentRow,
  liesUnder,
  type NavShape,
  SHOOT_ROW_PREFIX,
  shootScreenOf,
} from './studio-current.ts';

/**
 * A slice of `studio-nav.ts` with the shapes that make the question hard: a
 * section whose address is a PREFIX of another's (`/studio/spots` and
 * `/studio/spots/mapa`), the home that every address lies under, and a group of
 * one. The real table cannot be imported here (it reads `astro:env` through the
 * job board's flag); `test_studio_sidebar.py` walks the real pages against the
 * real table.
 */
const NAV: NavShape[] = [
  { key: 'panel', href: '/studio', sections: [{ key: 'panel', href: '/studio' }] },
  {
    key: 'production',
    href: '/studio/proyectos',
    sections: [
      { key: 'proyectos', href: '/studio/proyectos' },
      { key: 'rodajes', href: '/studio/rodajes' },
      { key: 'storyboard', href: '/studio/storyboards' },
    ],
  },
  {
    key: 'operations',
    href: '/studio/vuelos',
    sections: [{ key: 'vuelos', href: '/studio/vuelos' }],
  },
  {
    key: 'community',
    href: '/studio/spots/mapa',
    sections: [
      { key: 'mapa', href: '/studio/spots/mapa' },
      { key: 'spots', href: '/studio/spots' },
    ],
  },
];

const PERSON = {
  notificaciones: '/studio/notificaciones',
  cuenta: '/studio/cuenta',
  ajustes: '/studio/ajustes',
  soporte: '/studio/soporte',
};

test('the declared section wins over the path', () => {
  // A spot's card lies under /studio/spots («Tus aportaciones») by its path, and
  // it is a spot of the MAP — which is what the screen says.
  assert.equal(currentEntry(NAV, PERSON, 'mapa', '/studio/spots/faro-del-caballo'), 'mapa');
  // The storyboard of a project hangs off /studio/proyectos and is Storyboard.
  assert.equal(
    currentEntry(NAV, PERSON, 'storyboard', '/studio/proyectos/abc/storyboard'),
    'storyboard',
  );
});

test('a nested route of a section is that section, and only that one', () => {
  for (const path of [
    '/studio/rodajes/019f/edificios',
    '/studio/rodajes/019f/operaciones',
    '/studio/rodajes/019f',
    '/studio/rodajes/',
  ]) {
    assert.equal(currentEntry(NAV, PERSON, 'rodajes', path), 'rodajes', path);
    // …and with no section at all, the path alone lands on the same row.
    assert.equal(currentEntry(NAV, PERSON, undefined, path), 'rodajes', path);
  }
});

test('without a section, the LONGEST destination wins and a bare prefix does not', () => {
  assert.equal(currentEntry(NAV, PERSON, undefined, '/studio/spots/mapa'), 'mapa');
  assert.equal(currentEntry(NAV, PERSON, undefined, '/studio/spots/nuevo'), 'spots');
  assert.equal(currentEntry(NAV, PERSON, undefined, '/studio/vuelos-viejos'), undefined);
  assert.equal(currentEntry(NAV, PERSON, undefined, '/studio'), 'panel');
  // Every studio address lies under /studio; only the home itself is the home.
  assert.equal(currentEntry(NAV, PERSON, undefined, '/studio/desconocida'), undefined);
});

test('an unknown section falls back to the path instead of marking nothing', () => {
  assert.equal(currentEntry(NAV, PERSON, 'hangar', '/studio/vuelos/importar'), 'vuelos');
});

test('the screens of the person answer with their own key and no group', () => {
  assert.equal(currentEntry(NAV, PERSON, 'ajustes', '/studio/ajustes'), 'ajustes');
  assert.equal(currentEntry(NAV, PERSON, undefined, '/studio/soporte/42'), 'soporte');
  assert.equal(currentGroupKey(NAV, 'ajustes'), undefined);
  assert.equal(
    currentEntry(NAV, PERSON, 'notificaciones', '/studio/notificaciones'),
    'notificaciones',
  );
});

test('the group is derived from the entry, so the two cannot disagree', () => {
  assert.equal(currentGroupKey(NAV, 'mapa'), 'community');
  assert.equal(currentGroupKey(NAV, 'rodajes'), 'production');
  assert.equal(currentGroupKey(NAV, 'panel'), 'panel');
  assert.equal(currentGroupKey(NAV, undefined), undefined);
});

test('exactly one entry is current for every section and every sampled path', () => {
  const keys = NAV.flatMap((g) => g.sections.map((s) => s.key));
  for (const section of [...keys, ...Object.keys(PERSON)]) {
    const entry = currentEntry(NAV, PERSON, section, '/studio/anything');
    assert.equal(entry, section);
    // One row: the marked key is unique across the rail.
    assert.equal(keys.filter((k) => k === entry).length + (entry in PERSON ? 1 : 0), 1);
  }
});

test('liesUnder is exact-or-child, never a bare prefix', () => {
  assert.equal(liesUnder('/studio/vuelos', '/studio/vuelos'), true);
  assert.equal(liesUnder('/studio/vuelos/1/analisis', '/studio/vuelos'), true);
  assert.equal(liesUnder('/studio/vuelosx', '/studio/vuelos'), false);
  assert.equal(liesUnder('/studio/vuelos', '/studio'), false);
  assert.equal(liesUnder('/studio/', '/studio'), true);
});

/**
 * The screens of ONE shoot (#338), a slice of `studio-nav.ts::SHOOT_SCREENS`
 * with the shape that makes it hard: the summary is the EMPTY path, which every
 * other screen's path starts after. `test_studio_sidebar.py` crosses the real
 * table with the real pages.
 */
const SHOOT = [
  { key: 'resumen', path: '' },
  { key: 'sitio', path: '/sitio' },
  { key: 'meteo', path: '/meteo' },
  { key: 'tramites', path: '/operaciones' },
  { key: 'rodando', path: '/rodando' },
];
const STEPS = { '/edificios': 'sitio', '/3d': 'sitio', '/correo': 'tramites' };

test('with a shoot open, the ONE ink row is its screen and never «Rodajes»', () => {
  const entry = currentEntry(NAV, PERSON, 'rodajes', '/studio/rodajes/019f/meteo');
  assert.equal(entry, 'rodajes');
  assert.equal(currentRow(entry, 'meteo'), `${SHOOT_ROW_PREFIX}meteo`);
  assert.notEqual(currentRow(entry, 'meteo'), 'rodajes');
  // With no shoot, the entry itself: every other screen of the studio is untouched.
  assert.equal(currentRow(entry, undefined), 'rodajes');
  assert.equal(currentRow('vuelos'), 'vuelos');
});

test('a shoot row key cannot collide with a section key', () => {
  const sections = NAV.flatMap((g) => g.sections.map((s) => s.key));
  for (const s of SHOOT) assert.ok(!sections.includes(currentRow(undefined, s.key) ?? ''));
});

test('each page of a shoot lands on exactly one of its screens', () => {
  assert.equal(shootScreenOf(SHOOT, STEPS, ''), 'resumen');
  assert.equal(shootScreenOf(SHOOT, STEPS, '/'), 'resumen');
  assert.equal(shootScreenOf(SHOOT, STEPS, '/meteo?dia=2026-10-03'), 'meteo');
  assert.equal(shootScreenOf(SHOOT, STEPS, '/operaciones#permisos'), 'tramites');
  // A step marks the row it belongs to.
  assert.equal(shootScreenOf(SHOOT, STEPS, '/edificios'), 'sitio');
  assert.equal(shootScreenOf(SHOOT, STEPS, '/3d'), 'sitio');
  assert.equal(shootScreenOf(SHOOT, STEPS, '/correo'), 'tramites');
  // Not a bare prefix, and an unknown page marks nothing rather than a guess.
  assert.equal(shootScreenOf(SHOOT, STEPS, '/meteorologia'), undefined);
  assert.equal(shootScreenOf(SHOOT, STEPS, '/dossier'), undefined);
});
