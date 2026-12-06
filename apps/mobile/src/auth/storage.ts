// SPDX-License-Identifier: AGPL-3.0-or-later
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';
import { apiBaseUrl } from '@/api/client';

/**
 * Where the device credential lives, WHAT STANDS IN FRONT OF IT, and — since
 * wave 76 — **WHICH STUDIO IT BELONGS TO**.
 *
 * On a phone: `expo-secure-store`, i.e. the iOS keychain and Android's
 * `EncryptedSharedPreferences`. It is a bearer credential that reads a whole
 * studio's data, so it does not belong in `AsyncStorage`, which is a plain file.
 *
 * ## Carril 76a: ONE CREDENTIAL PER API HOST, and that is the owner's bug
 *
 * «cada vez que actualizo la app me pide enlazar otra vez» (2026-09-11). The
 * cause was measured and it is not the keychain losing anything: TestFlight
 * builds alternate between two backends — build 10 points at
 * `https://api.lowlevel.studio` and build 11 at `https://api.lowlevel.now`
 * (`eas.json`) — and the keychain held ONE credential under ONE key. So the
 * staging build presented a production credential, the API answered **401**, and
 * a 401 unlinks this phone ON PURPOSE (dossier §2.13): the studio said no.
 * Installing the other build then did the same thing in reverse. Two correct
 * rules producing a wrong outcome, with no error anywhere.
 *
 * So the credential, its guard flag and the refresh half of carril B are keyed
 * by the **host of `EXPO_PUBLIC_API_URL`**, resolved at run time:
 *
 *     aerset.device-token.api.aerset.app     ← the credential
 *     aerset.device-guard.api.aerset.app     ← how it is held
 *
 * Each build finds its own and **cannot wipe the other's**.
 *
 * ### Why the host goes in the KEY NAME and not in `keychainService`
 *
 * Both would work; the four reasons below are read out of
 * `expo-secure-store@57.0.3`'s own sources on 2026-09-11, not guessed.
 *
 * 1. **The key charset is enforced in JS** (`SecureStore.ts::isValidKey`,
 *    `/^[\w.-]+$/`) and a host with a port carries a `:`, which that regex
 *    REJECTS with a thrown `Error`. That costs one sanitiser — `hostKey` — and
 *    not a design.
 * 2. **`keychainService` is not validated at all** and is part of the item's
 *    identity on BOTH platforms (iOS puts it in `kSecAttrService`; Android makes
 *    it the SharedPreferences prefix AND the KeyStore alias). A typo there is
 *    silent and reads back as «no credential», i.e. as an unlink. A wrong key
 *    name is at least a visibly different string in the one place the module
 *    already checks.
 * 3. **Every item is written with the DEFAULT service**, and iOS's
 *    `deleteValueWithKeyAsync` deletes the three aliases of ONE `(service, key)`
 *    pair. A per-host service would mean two option sets in play, and
 *    forgetting one leaves a live credential behind. With the host in the NAME
 *    every call carries the same options, which is what keeps
 *    `writeCredential`'s delete-before-write invariant (the Face ID loop fix)
 *    true without anybody thinking about it.
 * 4. **A per-host `keychainService` buys nothing on Android.** It would mint a
 *    KeyStore key per host and scope `removeAllEntriesUnderKeychainService` to
 *    one of them — which sounds better and is not: every one of those keys is
 *    created with `setUserAuthenticationRequired(true)`
 *    (`encryptors/AESEncryptor.kt`), so the same re-enrolment invalidates all of
 *    them anyway.
 *
 * **What the sanitiser costs, said out loud**: `hostKey` maps a larger alphabet
 * onto a smaller one, so it can collide in theory — a host literally named
 * `localhost-8000` would share a slot with `localhost:8000`. It is not reachable
 * from any address this product uses (`api.lowlevel.now`,
 * `api.lowlevel.studio`, `localhost:8000`, a LAN address), and a collision would
 * cost exactly what today's single key costs, which is the bug being fixed —
 * never anything worse.
 *
 * ## Carril A5: the credential sits behind Face ID / Touch ID / BiometricPrompt
 *
 * Decided by the owner on 2026-09-11 («me parece perfecto lo de la biometría,
 * vamos a por ello»), against §2.1 of `docs/decisiones/acceso-movil-dossier.md`:
 * a phone that is UNLOCKED handed the whole studio over, because `SecureStore`
 * protects at REST and an unlocked phone is not at rest. Two options now travel
 * with every write:
 *
 * - `requireAuthentication: true` — the OS asks before the value comes back.
 * - `keychainAccessible: WHEN_UNLOCKED_THIS_DEVICE_ONLY` — and the second half
 *   of that name matters as much as the first: the entry does not travel in an
 *   iCloud or iTunes backup, so a restore onto another handset does not carry
 *   the studio with it.
 *
 * ### The prompt happens ONCE, at cold start, and that is a measured property
 *
 * `SessionProvider` is the ONLY caller of `readCredential` in the app (measured
 * with `grep` on 2026-09-11: the other two hits are this file's own test and
 * `src/session/cold-start.test.tsx`). It reads once and holds the token in a
 * ref for the life of the process, so nothing re-reads the keychain per request
 * and nobody is asked for a fingerprint in the middle of a checklist.
 *
 * ### A refused prompt NEVER unlinks
 *
 * `readCredential` answers `{ outcome: 'locked' }` and the provider paints the
 * «Desbloquear» screen. Only a 401 or a 403 wipes this phone (§2.13), and that
 * rule is older than this lane: a cancelled prompt, a wet finger or a lockout
 * is not the studio saying no.
 *
 * ### How it was stored is REMEMBERED, in a sibling item
 *
 * `aerset.device-guard.<host>` holds `biometric` or `plain` and is ALWAYS
 * written unguarded, so reading it never raises a prompt of its own. It exists
 * because the screens have to SAY which of the two is true — a settings row
 * that claims Face ID on a handset that has none is worse than no row — and
 * because it is the only way to tell «this phone chose plain» from «this phone
 * was linked before A5 existed», which is what `chosen` reports.
 *
 * ### What the OS does that no code here can soften
 *
 * `.biometryCurrentSet` on iOS and `KeyPermanentlyInvalidatedException` on
 * Android mean the same thing: **enrolling a new face or a new fingerprint
 * invalidates the entry**, and the read then comes back EMPTY rather than
 * failing. This app therefore sees `{ outcome: 'none' }` and asks to link
 * again. It is not a bug and it is not recoverable from here; it is the price
 * of the option, and `docs/MOBILE.md` says it out loud so nobody debugs it.
 *
 * ## Carril 82e: the write is ATOMIC from the READER's side — two aliases, never zero
 *
 * 2026-09-13, the third half of «me pide enlazar cada dos por tres». The
 * delete-before-write above is the Face ID fix and it is not optional; what it
 * also was, until this wave, is **a window in which this phone had NO credential
 * in the keychain at all** — one per rotation, i.e. one every five minutes of use.
 * The app being killed there, or both writes failing, loses the credential
 * outright and the next cold start paints the link screen.
 *
 * So a host's credential lives under one of **TWO alternating aliases**, plus an
 * UNGUARDED pointer saying which one holds it:
 *
 *     aerset.device-token.api.aerset.app      ← alias «a»
 *     aerset.device-token.api.aerset.app.b    ← alias «b»
 *     aerset.device-slot.api.aerset.app       ← which of the two, unguarded
 *
 * A write goes to the alias that does NOT hold the credential, and the old one is
 * deleted afterwards, so there is no instant with nothing stored.
 *
 * **Alias «a» carries no suffix at all, and that absence is what makes this wave
 * deployable with no migration**: it IS the key every build from 10 to 14 wrote,
 * so a phone updating into this wave finds its credential exactly where it left
 * it. The cost is one unguarded read of a pointer that is not there yet, which
 * raises nothing and answers `null` — read as «wherever this app has always put
 * it», i.e. «a».
 *
 * ### The ORDER is the proof, and every state below is reachable by killing the app
 *
 * Delete the target → **MOVE THE POINTER** → add the value → delete the old one.
 *
 * | killed after… | «a» | «b» | pointer | what the reader answers |
 * |---|---|---|---|---|
 * | nothing (steady state) | live | — | a | «a», the live one |
 * | `delete(b)` | live | — | a | «a» ✓ |
 * | `pointer = b` | live | — | b | «b» is EMPTY → falls back to «a» ✓ |
 * | `add(b)` | live | NEW | b | «b», the new one ✓ |
 * | `delete(a)` | — | NEW | b | «b» ✓ |
 *
 * So **a pointer naming a filled alias always names the NEWEST credential, and a
 * pointer naming an empty one costs the reader a fallback and nothing else.** The
 * target is emptied BEFORE the pointer moves precisely to make the first half of
 * that true: a pointer moved onto an alias still holding a half-finished older
 * write would name a STALE credential.
 *
 * **And never preferring the older of two is worth more here than atomicity
 * itself.** A rotation SPENDS its refresh token server-side, so presenting the
 * previous one again is what `app_rotate_extension_token` reads as a copied
 * credential and answers by revoking the whole FAMILY, live head included (carril
 * B3). Losing a credential costs a link; handing back a stale one costs a link
 * **and** a revocation. That is also why `renew.ts`'s rule 4 refuses to adopt a
 * credential backwards — same hazard, one floor up, in memory.
 *
 * ### The prompt count is still exactly ONE, and that is the thing that was measured
 *
 * The cheap answer would have been «two aliases, two faces». Read out of
 * `expo-secure-store@57.0.3`'s own native sources on 2026-09-13:
 *
 * - **iOS** (`ios/SecureStoreModule.swift::get`, lines 69–87) searches the
 *   `:no-auth` service, then `:auth`, then the legacy one, as three separate
 *   `SecItemCopyMatching` calls **per key name**. A query that matches no item
 *   returns `errSecItemNotFound` *without evaluating any access control*, so there
 *   is no ACL to prompt for; one that matches a `biometryCurrentSet` item
 *   evaluates it and asks. Two OCCUPIED guarded items would be two faces.
 * - **Android** (`SecureStoreModule.kt::readJSONEncodedItem`) returns `null` on a
 *   missing SharedPreferences entry BEFORE it touches the KeyStore, and reaches
 *   `authenticationHelper.authenticateCipher` — i.e. opens a `BiometricPrompt` —
 *   only while decrypting an item whose stored JSON says `requireAuthentication`
 *   (`encryptors/AESEncryptor.kt`, line 131). Same arithmetic.
 *
 * So the cost is not «two aliases», it is «two OCCUPIED aliases», and only one is
 * ever occupied: the pointer is read first and is unguarded, the alias it names is
 * read first, and **the reader stops at the first hit**. One face, in every
 * reachable state — the same single face the cold start has always paid.
 *
 * ### What was NOT built, with the number that decided it
 *
 * A **journal** — keep the credential at one key for ever and stage the new value
 * under a second one — has the same never-zero property and needs TWO guarded
 * writes per rotation. On Android every guarded write opens a `BiometricPrompt`
 * (measured above), so that doubles the prompt a rotation already costs there.
 * Alternating aliases cost exactly one guarded write, which is what a rotation
 * costs today.
 *
 * A **generation counter** (`…:<n>`) would need the reader to enumerate the
 * keychain, and `expo-secure-store` exposes no way to list keys — so it would
 * need the same pointer plus an unbounded key space.
 *
 * ### What it costs, said out loud
 *
 * - **A stale alias can LINGER** if the final delete is interrupted. It is never
 *   read (the pointer names the other one), the next rotation deletes it before
 *   writing there, and the refresh token inside it is already spent, so what is at
 *   rest is a worthless secret in a guarded, non-backed-up item.
 * - **A write that fails on BOTH attempts points back** at the alias that still
 *   holds the credential. If that restore also fails, the next write is
 *   non-atomic exactly once — the pre-82e behaviour — and then the alternation
 *   resumes.
 * - **`.b` could collide with a host literally named `<something>.b`**, the same
 *   theoretical shape `hostKey`'s sanitiser already carries. There is no such TLD,
 *   no address this product uses ends that way, and a collision would cost what
 *   today's single key costs — which is the bug being fixed — never anything worse.
 * - **A re-enrolment still invalidates BOTH aliases at once**, because on Android
 *   they share one KeyStore key per `keychainService` and on iOS each carries its
 *   own `.biometryCurrentSet` ACL. Unchanged by this wave: see above.
 *
 * ## On the WEB it depends on `__DEV__`, and that is carril A4
 *
 * `expo start --web` is how this app is exercised on a machine with no Xcode
 * (see `docs/MOBILE.md`), and `SecureStore` throws there rather than degrading,
 * so the web needs somewhere else to put it. Until 2026-09-10 that somewhere was
 * `localStorage` in every build, defended by a comment saying it was «a
 * DEVELOPMENT convenience and never a shipped surface».
 *
 * **A sentence is not a guard** (dossier §2.3). `app.json` declares a web target
 * and `output: 'single'`, so a published web build was one deploy away, and what
 * it would have shipped is a credential that reads a whole studio sitting in
 * `localStorage`, which any XSS on that origin reads. Nothing structural said
 * no; the only thing that said no was a comment.
 *
 * So the fallback is now **narrowed to `__DEV__`**, which the bundler folds to a
 * constant: in a production web build the `localStorage` branch is not a branch
 * that is skipped, it is code that is not there. What a production web build
 * gets instead is `memoryStore` — the credential lives for as long as the tab
 * does and is never persisted anywhere. Reloading is a re-link, and the linking
 * screen SAYS so (`copy.link.webCredentialNotice`) rather than leaving somebody
 * to discover it.
 *
 * **There is no biometric guard on the web at all**, and that is not an
 * oversight: there is no keychain there to put one in front of. The guard of a
 * web build is that nothing is persisted.
 */
const CREDENTIAL_PREFIX = 'aerset.device-token.';

/**
 * The sibling items that remember HOW each credential above is held.
 *
 * A prefix of its OWN and not `aerset.device-token.guard.<host>`, so the two
 * namespaces are disjoint by construction: with a shared prefix a flag would be
 * indistinguishable from the credential of a host called `guard`.
 *
 * Written with the plain options on purpose. If they carried
 * `requireAuthentication` too, finding out whether a prompt is coming would
 * itself raise one, and the settings screen could not draw its row without
 * asking for a face first.
 */
const GUARD_PREFIX = 'aerset.device-guard.';

/**
 * The sibling items that remember WHICH OF THE TWO ALIASES holds the credential.
 *
 * A prefix of its own, for the same reason the guard flags have one: with a shared
 * prefix this item would be indistinguishable from the credential of a host called
 * `slot`, and — worse here — from a credential alias, which is the one thing a
 * refusal-narrowing predicate has to be able to tell apart.
 *
 * **Written and read with the PLAIN options, always.** That is not a detail, it is
 * the whole of why carril 82e costs no second Face ID: the pointer is what decides
 * which guarded item to read, so a guarded pointer would ask for a face in order
 * to find out whether a face is coming.
 */
const SLOT_PREFIX = 'aerset.device-slot.';

/**
 * The two aliases one host's credential alternates between.
 *
 * **«a» carries no suffix**, so it is byte for byte the key builds 10 to 14 wrote:
 * a phone updating into this wave finds its credential where it left it and there
 * is no migration to write. See the chapter at the top of this file for the order
 * the two are written in and why that order is the proof.
 */
type Slot = 'a' | 'b';
const SLOT_SUFFIX: Record<Slot, string> = { a: '', b: '.b' };

/**
 * Every alias a host can have, for the two operations that must reach ALL of them
 * rather than the live one: unlinking, and the fallback when the pointer is gone.
 */
const SLOTS: readonly Slot[] = ['a', 'b'];

/**
 * What a URL we cannot parse resolves to.
 *
 * It is a legal key segment, so a build with a broken `EXPO_PUBLIC_API_URL`
 * still stores and reads its credential consistently instead of throwing on the
 * way to the splash — which is the whole meaning of «a safe fallback that still
 * works». Two different unparseable addresses share this one slot, and that is
 * acceptable because neither of them can reach a backend at all: the app is
 * already broken for a reason this module cannot fix.
 */
export const UNKNOWN_HOST = 'unknown-host';

/**
 * The key segment that identifies a studio's API, from its base URL. PURE.
 *
 *     https://api.lowlevel.now   → api.lowlevel.now
 *     http://localhost:8000      → localhost-8000
 *     (anything unparseable)     → unknown-host
 *
 * **`host` and not `hostname`**: the port is part of WHICH backend this is — two
 * local APIs on 8000 and 8001 are two different studios, and folding them onto
 * one key would reproduce the owner's bug on a laptop.
 *
 * Everything outside the charset `expo-secure-store` accepts (`[A-Za-z0-9_.-]`,
 * measured in `SecureStore.ts::isValidKey`) becomes `-`; in practice that is the
 * colon in front of a port and nothing else. Lower-cased because a hostname is
 * case-insensitive and two spellings of one host must not be two credentials.
 */
export function hostKey(url: string): string {
  let host = '';
  try {
    host = new URL(url).host;
  } catch {
    host = '';
  }
  const sane = host.toLowerCase().replace(/[^a-z0-9._-]/g, '-');
  return sane || UNKNOWN_HOST;
}

/**
 * Which studio's API this build talks to, as the key segment that names it.
 *
 * Read per call and never cached: `apiBaseUrl()` is the one reader of
 * `EXPO_PUBLIC_API_URL`, the bundler folds that value into the build anyway, and
 * a module-level constant would pin whatever the environment happened to hold
 * when this file was first evaluated — which is a trap in the tests and nowhere
 * else, but there is nothing to buy by taking it.
 *
 * **Not exported, deliberately.** The settings screen says whose this credential
 * is by calling `hostKey` on the `baseUrl` the SESSION already publishes, which
 * is the same value by construction and, unlike a second reader of the
 * environment, cannot come to disagree with the «Servidor» row two lines above
 * it. One fact, one source, on the one screen where both are printed.
 */
function credentialHost(): string {
  return hostKey(apiBaseUrl());
}

function credentialKey(slot: Slot): string {
  return CREDENTIAL_PREFIX + credentialHost() + SLOT_SUFFIX[slot];
}

function guardKey(): string {
  return GUARD_PREFIX + credentialHost();
}

function slotKey(): string {
  return SLOT_PREFIX + credentialHost();
}

/**
 * The alias a write should go to, from the one holding the credential now.
 *
 * `null` — no pointer at all — resolves to «a», which is the two facts of this
 * wave read together: a phone that has never rotated keeps its credential under
 * the unsuffixed key, and a phone that has nothing stored has nothing to protect.
 * So the FIRST write of a host's life lands on «a» and only a rotation moves to
 * «b», which is what keeps a fresh link on the key every other test and every
 * field build already knows.
 */
function theOtherSlot(live: Slot | null): Slot {
  return live === 'a' ? 'b' : 'a';
}

/**
 * What this phone keeps between launches.
 *
 * **`token` is the bearer whatever KIND of credential it is** — a legacy `aex_`
 * or the short `aea_` of carril B — so every screen and the API client go on
 * reading one field. The other two are what a rotating pair adds:
 *
 * - `refreshToken` — `null` on a legacy credential, and that `null` IS the
 *   discriminator: rule (a) of B5 says a row with no refresh behaves exactly as
 *   it always did, so a phone with no refresh token is a phone that renews
 *   nothing and expires never.
 * - `expiresAt` — a LOCAL deadline in milliseconds (`Date.now()` plus the
 *   `expires_in` the API answered), and never an instant the server sent. The
 *   API deliberately answers a duration for that reason: a handset with a skewed
 *   clock would otherwise renew far too early or never at all, and what has to be
 *   compared against `Date.now()` has to have been computed from it.
 *
 * - `attestKeyId` — the App Attest key id this credential was minted with (carril
 *   **C2**), or `null` where the device did not attest. It is not a secret: the
 *   private half never left the Secure Enclave and cannot, and the id alone opens
 *   nothing. It lives HERE rather than in an item of its own so the two cannot
 *   survive each other — a key id with no credential signs nothing, and a
 *   credential whose key id was lost is a credential that has to re-link, which is
 *   exactly what unlinking should mean. Its presence is also how `renew.ts` knows
 *   this family is attested and therefore has to sign its rotations.
 *
 * A credential stored by a build older than carril B decodes with all three at
 * `null`, which reads as «legacy, never attested» — which is what it is.
 *
 * **It carries no host**, deliberately. Which studio a credential belongs to is
 * the KEY it is filed under and not a field inside it: a field could disagree
 * with the key, and then there would be two answers to «whose is this?».
 */
export type Stored = {
  token: string;
  tokenId: string | null;
  refreshToken?: string | null;
  expiresAt?: number | null;
  attestKeyId?: string | null;
};

/** How the credential is held on THIS device. `web` has no keychain at all. */
export type CredentialGuard = 'biometric' | 'plain' | 'web';

/**
 * Why the OS did not hand the credential back.
 *
 * - `refused` — a cancelled prompt, a failed match, a timeout, a temporary
 *   lockout. **Trying again is the answer**, and nothing was lost.
 * - `unavailable` — this handset can no longer authenticate at all: nothing
 *   enrolled, no hardware, a permanent lockout, or (in Expo Go) no
 *   `NSFaceIDUsageDescription` in the `Info.plist`. Trying again cannot work,
 *   so the screen offers linking afresh instead of only a retry.
 */
export type LockReason = 'refused' | 'unavailable';

export type CredentialRead =
  | { outcome: 'none' }
  | {
      outcome: 'found';
      credential: Stored;
      guard: CredentialGuard;
      /**
       * Whether this phone has ever decided. `false` means the sibling item is
       * missing, i.e. it was linked by a build older than A5 — the credential
       * is unguarded and the provider offers to fix that once.
       */
      chosen: boolean;
    }
  | { outcome: 'locked'; reason: LockReason };

type Store = {
  get(key: string): string | null;
  set(key: string, value: string): void;
  remove(key: string): void;
};

/**
 * The development-only web store. Reachable ONLY under `__DEV__`.
 *
 * It survives a reload, which is the whole point of it and the whole reason it
 * may not ship: what makes it convenient is exactly what makes it a credential
 * left on disk for any script on that origin to read.
 */
const devWebStore: Store = {
  get: (key) => globalThis.localStorage?.getItem(key) ?? null,
  set: (key, value) => globalThis.localStorage?.setItem(key, value),
  remove: (key) => globalThis.localStorage?.removeItem(key),
};

/**
 * The production web store: this tab, and nothing else.
 *
 * A `Map` and not `sessionStorage`, deliberately. `sessionStorage` is still
 * storage — it survives a reload, it is per-origin and it is readable by any
 * script on the page, so it would be the same exposure with a shorter fuse.
 * What is wanted here is «not persisted», and the honest spelling of that is
 * memory that dies with the JavaScript context.
 *
 * It is KEYED, which it was not before this wave: with one variable behind it,
 * two hosts on a web build would still have shared a slot and the bug this lane
 * exists to fix would survive on the one surface nobody would think to test.
 */
function createMemoryStore(): Store {
  const held = new Map<string, string>();
  return {
    get: (key) => held.get(key) ?? null,
    set: (key, value) => {
      held.set(key, value);
    },
    remove: (key) => {
      held.delete(key);
    },
  };
}

const memoryStore = createMemoryStore();

/** Whether this build keeps the credential across a reload of the web app. */
export function webCredentialIsRemembered(): boolean {
  return __DEV__;
}

/**
 * Whether the link screen has to SAY that this build does not remember the
 * credential. The sentence itself lives in the catalogue (`copy.link.webCredentialNotice`)
 * like every other piece of copy; this module only knows the fact.
 */
export function webCredentialShouldWarn(): boolean {
  return Platform.OS === 'web' && !webCredentialIsRemembered();
}

/** The store this build actually writes to. Web only; the phone never gets here. */
const webStore: Store = __DEV__ ? devWebStore : memoryStore;

/**
 * What every write carries, guarded or not.
 *
 * `WHEN_UNLOCKED_THIS_DEVICE_ONLY` is on BOTH paths and not only the guarded
 * one. Turning the biometric row off is a decision about the prompt, never a
 * decision to let the credential ride out of this handset in a backup.
 *
 * **No `keychainService`**, and that absence is the decision written at the top
 * of this file: the host lives in the key name, so every call in this module
 * carries the same options and the legacy item stays deletable.
 */
const PLAIN_OPTIONS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};

/**
 * Phrases that mean «this handset cannot authenticate», read out of
 * `expo-secure-store@57.0.3`'s own native sources on 2026-09-11 rather than
 * guessed: `ios/SecureStoreExceptions.swift` and, on Android,
 * `AuthenticationHelper.kt` (`assertBiometricsSupport`) and
 * `AuthenticationPrompt.kt` (`convertErrorCode`).
 *
 * Matching on a message is fragile and it is used for ONE thing only — which of
 * two sentences the locked screen shows. Both sentences offer a retry, so an
 * upgrade of the package that rewords an error costs a paragraph and never a
 * way out. It is deliberately NOT what decides the fallback on the write side:
 * that falls back on any failure at all (see `writeCredential`).
 *
 * `no user authentication method configured` is the tail of iOS's
 * `errSecAuthFailed` text, which ALSO covers a wrong passcode. Reading it as
 * «unavailable» is the safer half of the ambiguity: the screen then says the
 * handset may not be able to authenticate and still offers the retry that fixes
 * a mistyped code.
 */
const NO_AUTH_AVAILABLE = [
  'NSFaceIDUsageDescription',
  'no user authentication method configured',
  'No hardware available for biometric authentication',
  'No biometrics are currently enrolled',
  'No biometrics enrolled',
  'Biometric authentication is unsupported',
  'Biometric authentication status is unknown',
  'Biometric authentication requires Android API 23',
  'An update is required before the biometrics can be used',
  'Hardware not present',
  'Hardware unavailable',
  'No device credential',
  'Lockout permanent',
];

function lockReasonFor(failure: unknown): LockReason {
  const message = failure instanceof Error ? failure.message : String(failure);
  return NO_AUTH_AVAILABLE.some((phrase) => message.includes(phrase)) ? 'unavailable' : 'refused';
}

/**
 * Whether this handset CAN put a biometric in front of the credential.
 *
 * `canUseBiometricAuthentication()` is synchronous and answers `false` for the
 * three cases that matter: no hardware, nothing enrolled, and an enrolment the
 * OS does not consider strong enough. On the iOS simulator it follows
 * **Features → Face ID → Enrolled**, so it is `false` on a fresh simulator and
 * `true` the moment somebody enrols one — which is why this is read at write
 * time and never cached.
 */
export function canGuardCredential(): boolean {
  if (Platform.OS === 'web') return false;
  try {
    return SecureStore.canUseBiometricAuthentication();
  } catch {
    // A native module that is not there at all (a bare Node test, an older
    // client) is «cannot», not a crash on the way to the link screen.
    return false;
  }
}

/** One flag item, read unguarded so it never raises a prompt of its own. */
async function readFlag(key: string): Promise<'biometric' | 'plain' | null> {
  try {
    const raw = await SecureStore.getItemAsync(key, PLAIN_OPTIONS);
    return raw === 'biometric' || raw === 'plain' ? raw : null;
  } catch {
    return null;
  }
}

/**
 * What the phone WANTS, which is not the same question as how one entry is held.
 *
 * It is this host's flag, an unguarded read that can never raise a prompt.
 * `readCredential` reads the same flag for a different question: how THIS entry
 * was written, since a guarded write can fall back on one host and not on another.
 */
async function wantedGuard(): Promise<'biometric' | 'plain' | null> {
  return readFlag(guardKey());
}

async function rememberGuard(guard: 'biometric' | 'plain'): Promise<void> {
  try {
    await SecureStore.setItemAsync(guardKey(), guard, PLAIN_OPTIONS);
  } catch {
    // The credential itself is already stored. A lost flag costs the sentence a
    // screen says and one repeated upgrade attempt, never the session.
  }
}

/**
 * Which alias holds this host's credential, read UNGUARDED so it never prompts.
 *
 * **It is a HINT and never a dependency**, and that is what keeps it cheap to be
 * wrong about: an unreadable or missing pointer only changes the ORDER the two
 * aliases are tried in, and trying the empty one first costs nothing at all —
 * neither platform evaluates an access control for a query that matches no item.
 * So losing this item costs a read, never a credential.
 */
async function readSlot(): Promise<Slot | null> {
  try {
    const raw = await SecureStore.getItemAsync(slotKey(), PLAIN_OPTIONS);
    return raw === 'a' || raw === 'b' ? raw : null;
  } catch {
    return null;
  }
}

/**
 * Record which alias holds the credential — or, with `null`, that neither does.
 *
 * Swallows its own failure like `rememberGuard`, and for a reason one step
 * stronger: the pointer is a hint, so a lost write costs the next read a fallback.
 * What it must NOT do is throw out of the middle of `store`, where the value is
 * either already written or about to be.
 */
async function rememberSlot(slot: Slot | null): Promise<void> {
  try {
    if (slot === null) await SecureStore.deleteItemAsync(slotKey(), PLAIN_OPTIONS);
    else await SecureStore.setItemAsync(slotKey(), slot, PLAIN_OPTIONS);
  } catch {
    // See above.
  }
}

/**
 * What the NEXT write should do: the phone's own choice, or the default.
 *
 * The default is ON wherever the handset can, which is the owner's decision of
 * 2026-09-11. A phone that cannot gets `false` and the settings row is drawn
 * disabled with the reason instead of offering a switch that does nothing.
 */
export async function credentialGuardPreference(): Promise<boolean> {
  if (Platform.OS === 'web') return false;
  const chosen = await wantedGuard();
  return chosen === null ? canGuardCredential() : chosen === 'biometric';
}

function decode(raw: string | null, guard: CredentialGuard, chosen: boolean): CredentialRead {
  if (!raw) return { outcome: 'none' };
  try {
    const parsed = JSON.parse(raw) as Partial<Stored>;
    if (typeof parsed.token !== 'string') return { outcome: 'none' };
    return {
      outcome: 'found',
      // The two fields of carril B —and C2's third— are read defensively and fold
      // to `null`: an item written by a build older than this one has none of
      // them, and a phone whose stored JSON lost them is a phone with a legacy
      // credential, which is a state the product supports rather than an error.
      //
      // **`attestKeyId` folding to `null` is the SAFE direction and worth saying
      // why**: it reads as «this family never attested», so the phone sends no
      // assertion — and the studio refuses it only if the ROW says otherwise, which
      // is the one place that knows. Folding the other way would have the phone
      // asking Apple to sign with a key id it invented.
      credential: {
        token: parsed.token,
        tokenId: parsed.tokenId ?? null,
        refreshToken: typeof parsed.refreshToken === 'string' ? parsed.refreshToken : null,
        expiresAt: typeof parsed.expiresAt === 'number' ? parsed.expiresAt : null,
        attestKeyId: typeof parsed.attestKeyId === 'string' ? parsed.attestKeyId : null,
      },
      guard,
      chosen,
    };
  } catch {
    // A value that cannot be read is a value that is gone. Throwing here would
    // leave the app stuck on the splash with no way out but reinstalling.
    return { outcome: 'none' };
  }
}

/**
 * Put a raw credential under the CURRENT host's OTHER alias, guarded or not.
 *
 * The one writer, shared by `writeCredential` and by the migration, so the
 * alternation, delete-before-write and the Expo Go fallback exist once instead of
 * twice.
 *
 * **The alias ALTERNATES, which is carril 82e** (2026-09-13): the value goes to
 * whichever of the two the pointer says is not holding it, so there is no instant
 * in which this phone has no credential stored. The four steps and the state table
 * that proves each one are at the top of this file; the invariant they buy is that
 * **a reader is never handed the OLDER of two credentials**, because a rotation has
 * already spent the previous refresh token and presenting it again revokes the
 * family (carril B3).
 *
 * **Every write is still an `Add`, never an update, and that is the fix for a loop
 * measured on a real iPhone on 2026-09-11.** `expo-secure-store`'s iOS `set` does
 * `SecItemAdd` and, on `errSecDuplicateItem`, falls back to `SecItemUpdate` with
 * the authentication prompt — and updating an item guarded by `biometryCurrentSet`
 * asks for the face AGAIN, once per write. A link screen that wrote twice showed
 * Face ID twice, and a camera that kept scanning showed it in a loop until one
 * prompt failed and the fallback below stored the credential unguarded. With
 * alternation the target is empty by construction; the delete stays as the belt for
 * an interrupted earlier write (and it deletes all three aliases `expo-secure-store`
 * keeps for one key NAME: plain, guarded and legacy). A delete of a guarded item
 * does not prompt either, and neither does an add.
 */
async function store(
  raw: string,
  wanted: boolean,
  prompt: string | undefined,
): Promise<CredentialGuard> {
  const live = await readSlot();
  const target = theOtherSlot(live);
  const key = credentialKey(target);
  // The target is emptied FIRST, and it is doing two jobs at once. It keeps the
  // add an `Add` — the Face ID loop fix, now belt and braces, because with
  // alternation the target is empty by construction unless an earlier write was
  // interrupted. And it is what makes the pointer's promise true: moved onto an
  // alias still holding a half-finished older write, the pointer would be naming a
  // STALE credential, which is the one thing the reader may never be handed.
  await SecureStore.deleteItemAsync(key, PLAIN_OPTIONS);
  await rememberSlot(target);
  let guard: 'biometric' | 'plain';
  try {
    guard = await addTheValue(key, raw, wanted, prompt);
  } catch (failure) {
    // Nothing landed, so the pointer goes back to whatever is still there. Without
    // this the next write would target the LIVE alias — one non-atomic rotation,
    // i.e. the pre-82e window, reintroduced by a failure that already recovered.
    await rememberSlot(live);
    throw failure;
  }
  await rememberGuard(guard);
  // Last, and only now: from here on the reader answers from `target`, so the old
  // alias is a spent secret nobody reads. An interrupted delete leaves it lingering
  // and the next write to that alias removes it.
  if (live !== null && live !== target) {
    await SecureStore.deleteItemAsync(credentialKey(live), PLAIN_OPTIONS);
  }
  return guard;
}

/**
 * Put the value under ONE alias, guarded if asked and unguarded if the OS refuses.
 *
 * Split out of `store` so the fallback and the alternation are two things: this one
 * answers «how is it held», that one answers «where». The catch is deliberately
 * everything — see `writeCredential`.
 */
async function addTheValue(
  key: string,
  raw: string,
  wanted: boolean,
  prompt: string | undefined,
): Promise<'biometric' | 'plain'> {
  if (wanted && canGuardCredential()) {
    try {
      await SecureStore.setItemAsync(key, raw, {
        ...PLAIN_OPTIONS,
        requireAuthentication: true,
        authenticationPrompt: prompt,
      });
      return 'biometric';
    } catch {
      if (__DEV__) console.warn('credential: the OS refused to guard it, storing it unguarded');
    }
  }
  await SecureStore.setItemAsync(key, raw, PLAIN_OPTIONS);
  return 'plain';
}

/**
 * Read the credential of THIS host, raising the OS's own prompt when it is
 * guarded.
 *
 * `prompt` is the sentence the OS shows over its dialogue (iOS's
 * `kSecUseOperationPrompt`, Android's `BiometricPrompt` title). It comes from
 * the catalogue like every other user-facing string; this module holds no copy.
 *
 * **Neither platform offers an unguarded read of a guarded item**, and that was
 * measured rather than assumed: iOS's `get` searches the `:no-auth` service,
 * then the `:auth` one, then the legacy one, all inside the one call, and
 * Android carries `requireAuthentication` INSIDE the stored JSON. So there is no
 * second read to fall back to here — the fallback that does exist lives on the
 * write side, where `requireAuthentication` is actually an input.
 *
 * ## Two aliases, ONE face, and the reader stops at the first hit
 *
 * Carril 82e. The pointer is read first and is unguarded, so it costs nothing; the
 * alias it names is tried first; the other one is tried only when that came back
 * empty. **At most one alias is ever occupied, and an unoccupied one raises no
 * prompt on either platform** (the measurement is at the top of this file), so the
 * cold start pays exactly one face in every reachable state.
 *
 * Three consequences worth reading before touching the loop:
 *
 * - **A refusal answers `locked` immediately and does NOT try the other alias.** A
 *   cancelled prompt is not a verdict (§2.13) and it is not evidence about the
 *   other alias either; carrying on would raise a second face to learn nothing.
 * - **A value that does not parse falls through to the other alias**, where the
 *   single-key version answered `none`. An unreadable item is a value that is gone,
 *   and with a second place to look the honest thing is to look.
 * - **Finding the credential where the pointer did not say REPAIRS the pointer.**
 *   One unguarded write on a path that only a killed write reaches, and it is what
 *   keeps the alternation alive: a writer that trusted a stale pointer would target
 *   the alias holding the live credential, i.e. the pre-82e window.
 */
export async function readCredential(prompt?: string): Promise<CredentialRead> {
  if (Platform.OS === 'web') {
    // ONE alias on the web, deliberately: there is no delete-before-write here —
    // a `Map` or `localStorage` write replaces in place — so there is no window to
    // close and a second alias would buy nothing but a second place to look.
    const mine = webStore.get(credentialKey('a'));
    if (mine) return decode(mine, 'web', true);
    return { outcome: 'none' };
  }
  // This host's flag and only this host's: it describes how the entry below was
  // written, so `wantedGuard` would be answering another question — and a `chosen: true` taken from a flag that belongs to no entry
  // is what would stop `SessionProvider` offering the A5 upgrade it owes.
  const held = await readFlag(guardKey());
  const live = await readSlot();
  const order: readonly Slot[] = live === null ? SLOTS : [live, theOtherSlot(live)];
  for (const slot of order) {
    let raw: string | null;
    try {
      raw = await SecureStore.getItemAsync(credentialKey(slot), {
        ...PLAIN_OPTIONS,
        authenticationPrompt: prompt,
      });
    } catch (failure) {
      const reason = lockReasonFor(failure);
      // Said in development and nowhere else, and the REASON and not the message:
      // the message names the key and the keychain, never the value, but a log
      // line near a credential is a line worth keeping short on purpose.
      if (__DEV__) console.warn('credential: the OS did not hand it over', reason);
      return { outcome: 'locked', reason };
    }
    if (!raw) continue;
    const decoded = decode(raw, held ?? 'plain', held !== null);
    if (decoded.outcome !== 'found') continue;
    if (live !== slot) await rememberSlot(slot);
    return decoded;
  }
  return { outcome: 'none' };
}

/**
 * Store the credential of THIS host, guarded if this phone wants it and can.
 *
 * Returns how it ENDED UP stored, which is not always what was asked for — see
 * the fallback below — so the caller can put the truth on screen.
 *
 * `biometric` overrides the stored preference and is how the settings row flips
 * the flag: **rewriting the item is the only way to change
 * `requireAuthentication`**, because it is a property of the keychain entry and
 * not of the read.
 *
 * ## The fallback, and why it catches EVERYTHING and not only «no auth»
 *
 * A guarded write that throws falls back to an unguarded one. The case that
 * forced it is measured and is not hypothetical: **in Expo Go there is no
 * `NSFaceIDUsageDescription`**, so `setItemAsync` with `requireAuthentication`
 * raises `MissingPlistKeyException` — and `docs/MOBILE.md` documents Expo Go on
 * a simulator as a way this app is exercised. Without the fallback, linking
 * there would not fail with a message, it would reject inside `link()` and paint
 * a red screen.
 *
 * Narrowing the `catch` to the phrases in `NO_AUTH_AVAILABLE` was the other
 * option and it is the wrong one: every error it did not recognise would become
 * a phone that cannot link at all, and the cost of being wrong in this direction
 * is a credential stored unguarded **that says so on the settings screen**. The
 * loud failure is the one that must not happen; the quiet one is visible.
 */
export async function writeCredential(
  value: Stored,
  options: { biometric?: boolean; prompt?: string } = {},
): Promise<CredentialGuard> {
  const raw = JSON.stringify(value);
  if (Platform.OS === 'web') {
    // One alias, for the reason written in `readCredential`: nothing here is ever
    // deleted before it is written, so there is no window to close.
    webStore.set(credentialKey('a'), raw);
    return 'web';
  }
  const wanted = options.biometric ?? (await credentialGuardPreference());
  return store(raw, wanted, options.prompt);
}

/**
 * Wipe THIS host's credential and nothing else.
 *
 * **The other host's items are not touched**, which is the point of the wave: a
 * 401 from staging must not unlink the production build, and «Desenlazar este
 * móvil» revokes the credential of the studio this build talks to.
 */
export async function clearCredential(): Promise<void> {
  if (Platform.OS === 'web') {
    webStore.remove(credentialKey('a'));
    return;
  }
  // **BOTH aliases, and the pointer is NOT what decides which** — that is the one
  // place in this module where the hint may not be trusted. An unlink that removed
  // the alias the pointer named would leave a lingering one behind (an interrupted
  // final delete is exactly the state that produces one), and the next cold start
  // would read it and re-link a phone somebody just unlinked. So it walks `SLOTS`.
  //
  // The credential goes first: a flag left behind a deleted credential would make
  // the next link read a preference that belongs to nobody. iOS's
  // `deleteValueWithKeyAsync` removes the guarded alias of that key NAME, the
  // unguarded one and the legacy one, so one call per name covers every way it was
  // ever written.
  for (const slot of SLOTS) await SecureStore.deleteItemAsync(credentialKey(slot));
  await SecureStore.deleteItemAsync(guardKey());
  await SecureStore.deleteItemAsync(slotKey());
}
