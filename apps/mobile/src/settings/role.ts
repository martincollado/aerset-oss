// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { RoleMessages } from '@/i18n/messages';

/**
 * A member's role, in words.
 *
 * ## Why this is a function and not a lookup at the call site
 *
 * Because `TenantOut.role` is a STRING on the wire. The contract types it as
 * `MemberRole`, but what arrives is whatever the API sent, and the phone has no
 * way of refusing a value it does not know — the credential still works, the
 * studio is still there, and the only thing missing is a word. So the two
 * answers are separated here, once:
 *
 * - a role the catalogue knows comes out in the studio's own vocabulary, the
 *   one `apps/web/src/lib/i18n/es.ts::chrome.picker.roles` prints beside every
 *   studio in the picker — «Titular», «Administración», «Equipo»;
 * - anything else comes out as the RAW CODE, and the screen sets it in the
 *   monospace, which is what `DESIGN.md` reserves for «data an operator might
 *   transcribe». Inventing a translation for a role added next month would put
 *   a word in front of somebody that matches nothing in the studio.
 *
 * `null` is «not linked yet», which is a real state while the session resolves.
 */
export type MemberRole = components['schemas']['MemberRole'];

export type RoleLabel = {
  text: string;
  /**
   * Whether the value is a CODE and not a word. The row sets a code in the
   * monospace and a word in prose — the same split `Row`'s `mono` prop already
   * draws, decided here so the screen does not have to know the vocabulary.
   */
  code: boolean;
};

export function roleLabel(role: string | null, roles: RoleMessages): RoleLabel {
  if (!role) return { text: '—', code: true };
  // The lookup goes through `Object.hasOwn` and not `in`: `in` walks the
  // prototype, so a role called `toString` would come back as a word. The same
  // reading `numberLocale()` already had to make on the web.
  const known = Object.hasOwn(roles, role)
    ? (roles as unknown as Record<string, string>)[role]
    : undefined;
  return known ? { text: known, code: false } : { text: role, code: true };
}
