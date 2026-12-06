// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The one validator for a `next=`-style redirect target (issue #220, from the
 * #160 sweep). NO imports on purpose: `node --test` runs it without a bundler,
 * and the panel carries a byte-identical copy that a shared-domain test crosses
 * against this one — two workspaces, no shared package, same rule.
 *
 * Why `startsWith('/') && !startsWith('//')` was NOT enough, measured in a real
 * browser against production: browsers treat `\` as `/` when parsing an
 * address, and STRIP tab/CR/LF before parsing. So `/\evil.com`,
 * `/<TAB>/evil.com` and `/<LF>/evil.com` all pass that check and resolve to
 * `http://evil.com/` — an open redirector wearing the login's credibility.
 * `searchParams.get()` percent-decodes first, so `%5C` and `%09` arrive here
 * as the raw characters and are caught the same way.
 *
 * The rule: one leading slash, and not a single character a browser could
 * re-read as an authority separator. No legitimate studio path carries a
 * backslash or a control character, so the whole value is discarded — never
 * "cleaned", because a cleaner is a second parser waiting to disagree with
 * the browser's.
 */
export const internalPath = (raw: string | null | undefined, fallback: string): string => {
  if (!raw) return fallback;
  if (!raw.startsWith('/') || raw.startsWith('//')) return fallback;
  // Checked by char code, not a regex: a `\` or any control character
  // (0x00-0x1f, or DEL 0x7f) discards the whole value. By `charCodeAt` because
  // a regex holding literal control characters is exactly what biome's
  // noControlCharactersInRegex forbids — and here those characters ARE the
  // thing being looked for.
  for (let i = 0; i < raw.length; i++) {
    const code = raw.charCodeAt(i);
    if (raw[i] === '\\' || code <= 0x1f || code === 0x7f) return fallback;
  }
  return raw;
};
