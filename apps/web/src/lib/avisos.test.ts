// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { PANEL_NOTICE_CAP, panelNotices } from './avisos.ts';

// The shape MEASURED on the development studio on 2026-09-09 (review #161): a
// bulk export wrote sixteen identical `INFO` notices, and because the panel kept
// the API's own order —newest first, severity ignored— the two `CRITICAL` ones
// about an expired EARO and a lapsed insurance policy came LAST.
const wall = [
  ...Array.from({ length: 16 }, (_, i) => ({
    severity: 'INFO',
    created_at: `2026-09-09T14:${String(30 + i).padStart(2, '0')}:00Z`,
    id: `export-${i}`,
  })),
  { severity: 'WARN', created_at: '2026-09-09T13:21:00Z', id: 'export-failed' },
  { severity: 'CRITICAL', created_at: '2026-08-11T06:30:00Z', id: 'earo' },
  { severity: 'CRITICAL', created_at: '2026-07-24T16:37:00Z', id: 'seguro' },
];

test('lo rojo sale primero aunque sea lo más viejo', () => {
  const shown = panelNotices(wall);
  assert.deepEqual(
    shown.map((n) => n.id),
    ['earo', 'seguro', 'export-failed', 'export-15', 'export-14'],
  );
});

test('corta por el tope y no toca la lista de quien llama', () => {
  const before = wall.map((n) => n.id);
  assert.equal(panelNotices(wall).length, PANEL_NOTICE_CAP);
  assert.equal(panelNotices(wall, 2).length, 2);
  assert.deepEqual(
    wall.map((n) => n.id),
    before,
  );
});

test('con menos avisos que el tope salen todos', () => {
  const pair = [
    { severity: 'INFO', created_at: '2026-09-01T10:00:00Z', id: 'a' },
    { severity: 'CRITICAL', created_at: '2026-08-01T10:00:00Z', id: 'b' },
  ];
  assert.deepEqual(
    panelNotices(pair).map((n) => n.id),
    ['b', 'a'],
  );
  assert.deepEqual(panelNotices([]), []);
});

// A severity the panel cannot colour must not be able to push a red one off the
// cut: it sorts after the three that are known, never before them.
test('una severidad desconocida no adelanta a las rojas', () => {
  const raros = [
    { severity: 'BLOCKER', created_at: '2026-09-09T23:00:00Z', id: 'raro' },
    { severity: 'CRITICAL', created_at: '2026-01-01T00:00:00Z', id: 'rojo' },
    { severity: 'INFO', created_at: '2026-01-01T00:00:00Z', id: 'nota' },
  ];
  assert.deepEqual(
    panelNotices(raros).map((n) => n.id),
    ['rojo', 'nota', 'raro'],
  );
});
