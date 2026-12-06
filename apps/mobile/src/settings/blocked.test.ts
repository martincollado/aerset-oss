// SPDX-License-Identifier: AGPL-3.0-or-later
import { es } from '@/i18n/es';
import { type Block, blockedRow } from './blocked';

/**
 * WHAT ONE ROW OF «USUARIOS BLOQUEADOS» SAYS.
 *
 * The fold is pinned here rather than through the screen for the reason
 * `push-state.test.ts` gives for the push row: the three states differ by one
 * nullable field each, and a screen test can only reach them one render at a
 * time. What would be wrong without failing is a row that prints a dash where
 * there is no public name — which reads as «this did not load» on the one screen
 * where a nameless row is the ORDINARY case.
 */
function block(over: Partial<Block> = {}): Block {
  return {
    id: 'bl-1',
    handle: 'ana',
    name: 'Ana Ruiz',
    created_at: '2026-09-11T10:00:00Z',
    ...over,
  };
}

describe('what to call somebody on the blocked list', () => {
  it('uses the NAME, which is what the blocker saw when they pressed the button', () => {
    expect(blockedRow(block(), es.blocked)).toEqual({
      title: 'Ana Ruiz',
      code: false,
      handle: 'ana',
    });
  });

  it('falls back to the HANDLE, and does not then print it twice', () => {
    // A handle is an address, so it is a code and the row sets it in the
    // monospace — the same split `roleLabel` decides. And it stops being the
    // second line: a row that shows one fact must not look as if it showed two.
    expect(blockedRow(block({ name: null }), es.blocked)).toEqual({
      title: 'ana',
      code: true,
      handle: null,
    });
  });

  it('names the state when there is neither, instead of a dash', () => {
    // Somebody with their public page switched off can be blocked — the sheet
    // names the SPOT, not a handle — so this is the ordinary row of this screen
    // and not a load failure. The id is what unblocks them, and it is enough.
    expect(blockedRow(block({ name: null, handle: null }), es.blocked)).toEqual({
      title: es.blocked.unnamed,
      code: false,
      handle: null,
    });
  });

  it('does not take whitespace for a name or for a handle', () => {
    expect(blockedRow(block({ name: '   ', handle: '  ' }), es.blocked).title).toBe(
      es.blocked.unnamed,
    );
    expect(blockedRow(block({ name: '  Ana Ruiz  ' }), es.blocked).title).toBe('Ana Ruiz');
  });

  it('says out loud, in both languages, that the list is private and silent', () => {
    // The whole privacy argument of the feature — one direction and no oracle —
    // is a property of `community_blocks` (readable only by its own author,
    // 0121) that nobody can see from the screen. So it is SAID, and pinned in
    // both languages because a translation that drops half of it drops the half
    // somebody is deciding on.
    const { en } = require('@/i18n/en') as { en: typeof es };
    expect(es.blocked.explained).toMatch(/solo la ves tú/);
    expect(es.blocked.explained).toMatch(/a nadie se le avisa/);
    expect(en.blocked.explained).toMatch(/Only you can see this list/);
    expect(en.blocked.explained).toMatch(/nobody is told/);
  });
});
