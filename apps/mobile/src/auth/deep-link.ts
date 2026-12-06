// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The link the studio hands the phone, read.
 *
 * TWO shapes arrive here and both are accepted on purpose:
 *
 * - `aerset://link?code=aec_…` — what `/studio/ajustes` prints (issue #261). A ONE-TIME code that lives ten minutes and is exchanged for a
 *   pair of tokens, so a photograph of the settings screen stops working: before
 *   this the QR *was* the credential, so the picture worked for as long as the
 *   credential did and scanning it twice linked two phones with nobody the wiser.
 * - `aerset://link?token=aex_…&id=<uuid>` — the LEGACY shape, still read. Every
 *   phone linked before wave 75 holds one of those credentials and it keeps
 *   working (rule (a) of B5), so a link printed by a studio that has not been
 *   redeployed yet has to keep working too. **That is a transition and not a
 *   second supported shape**: the day no `aex_` is left in the field, this branch
 *   and `buildDeviceLink`'s `token` arm go together.
 *
 * The scheme is declared in `app.json`, so both a tapped link and a scanned QR
 * arrive here as the same string.
 *
 * ## Why the id travelled beside the legacy token, and why the code needs none
 *
 * Because «unlink» had to REVOKE, and the only door for that was
 * `DELETE /v1/extension-tokens/{token_id}`, which asks for the row's id — the
 * plaintext exists in exactly one response and the API never hands it back, so an
 * app that only kept the token could not tell which of the studio's credentials
 * was its own. It would have to guess, and guessing there means revoking somebody
 * else's laptop.
 *
 * `POST /v1/auth/revoke` (carril B4, RFC 7009) takes **the secret the phone
 * holds** and never a row id, so the new shape carries no id at all. That is the
 * wart §3.1 of the access dossier named, removed rather than worked around.
 */

/** The one-time code of carril B2. Ten minutes, one use, no bearer value. */
export type LinkCode = { kind: 'code'; code: string };

/** The legacy credential, with the row id it needed to be able to revoke. */
export type LegacyLink = { kind: 'legacy'; token: string; tokenId: string | null };

export type DeviceLink = LinkCode | LegacyLink;

/**
 * The prefix `auth.py` matches on to route a bearer to the device credentials.
 * The spelling before the rename of 2026-10-02 stopped being accepted by the API
 * on 2026-11-02, so a link carrying it is not ours any more.
 */
const LEGACY_PREFIX = 'aex_';

/** The prefix of a one-time link code — NOT a bearer, `auth.py` refuses it by shape. */
const CODE_PREFIX = 'aec_';

function hasPrefix(value: string | null, prefix: string): value is string {
  return value?.startsWith(prefix) === true;
}

export function parseDeviceLink(url: string): DeviceLink | null {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  // `aerset://` is the link the studio prints. `exp://` and `exps://` are the
  // SAME link as Expo Go hands it to the app while there is no native build yet
  // (`docs/MOBILE.md`): the scheme is Expo Go's and the app's path rides after
  // `/--/`. Measured in the simulator on 2026-09-10 — without this, a link opened
  // into Expo Go navigated to this screen and was then refused as not ours.
  const ownScheme = parsed.protocol === 'aerset:';
  if (!ownScheme && !['exp:', 'exps:'].includes(parsed.protocol)) return null;
  const path = parsed.pathname.replace(/^\/--\//, '/');
  // `aerset://link?…` parses with `link` as the HOST, not as the path, which
  // is why this compares `hostname` and not `pathname`. Measured with WHATWG
  // `URL`, which is what both React Native and the browser use.
  const where = ownScheme ? parsed.hostname || path.replace(/^\/+/, '') : path.replace(/^\/+/, '');
  if (where !== 'link') return null;

  // The code is read FIRST, so a studio that prints both during the transition
  // gets the phone onto the shape that expires. A link carrying both is not a
  // shape anybody prints; preferring the code there is the safe reading of it.
  const code = parsed.searchParams.get('code');
  if (hasPrefix(code, CODE_PREFIX)) return { kind: 'code', code };

  const token = parsed.searchParams.get('token');
  if (!hasPrefix(token, LEGACY_PREFIX)) return null;

  return { kind: 'legacy', token, tokenId: parsed.searchParams.get('id') };
}

/** The same shape the studio prints, so the two cannot drift. Used by the tests. */
export function buildDeviceLink(link: DeviceLink): string {
  if (link.kind === 'code') {
    return `aerset://link?${new URLSearchParams({ code: link.code }).toString()}`;
  }
  const query = new URLSearchParams({ token: link.token });
  if (link.tokenId) query.set('id', link.tokenId);
  return `aerset://link?${query.toString()}`;
}
