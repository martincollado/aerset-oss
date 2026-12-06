// SPDX-License-Identifier: AGPL-3.0-or-later
import { serverOffset, sessionClock } from './core';

/**
 * #369: the time on air counts on the SERVER's clock (`shoot_sessions.started_at`),
 * corrected by what `/live`'s own stamp says, and keeps counting with no line.
 */
describe('the session clock', () => {
  const start = '2026-10-01T15:00:00Z';

  it('corrects a device that runs fast and keeps the correction offline', () => {
    const offset = serverOffset('2026-10-01T15:12:40Z', Date.parse('2026-10-01T15:14:10Z'), 0);
    expect(offset).toBe(-90_000);
    expect(sessionClock(start, Date.parse('2026-10-01T15:14:10Z'), offset)).toBe('00:12:40');
    expect(sessionClock(start, Date.parse('2026-10-01T17:14:10Z'), offset)).toBe('02:12:40');
  });

  it('ignores a stamp it cannot trust and never goes below zero', () => {
    expect(serverOffset(undefined, 0, 1234)).toBe(1234);
    expect(serverOffset('2026-10-05T00:00:00Z', Date.parse(start), 1234)).toBe(1234);
    expect(sessionClock(start, Date.parse('2026-10-01T14:00:00Z'), 0)).toBe('00:00:00');
  });
});
