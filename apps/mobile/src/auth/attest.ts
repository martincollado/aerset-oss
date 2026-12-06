// SPDX-License-Identifier: AGPL-3.0-or-later
import { Platform } from 'react-native';

/**
 * App Attest on this handset: can it prove it is our app, and the proof itself.
 *
 * Carril **C1** of `docs/decisiones/acceso-movil-dossier.md` (issue #261). The
 * studio's half is `apps/api/src/aerset_api/routes/link.py` and the verifier
 * is `aerset_domain/app_attest.py`; this is the twenty lines that stand
 * between them and Apple.
 *
 * ## What it is FOR, in one paragraph
 *
 * Carriles A and B made the credential short, rotating and revocable, and gave
 * the product the ability to see a copy. None of that answers «is the thing
 * asking for a credential our app, on a real device?». App Attest answers it:
 * a key that lives in the Secure Enclave, a certificate chain Apple signs over
 * that key AND over a nonce the studio issued, and a server that checks the
 * chain before it mints anything. §5.2 of the dossier is why this and not a
 * second factor asked of the pilot — it asks the person for nothing.
 *
 * ## Four places where it does not exist, and none of them is a fault
 *
 * The iOS Simulator, the `expo start --web` build, Expo Go (the native module is
 * not in it) and — while Play Integrity is out of C1, because there is no Google
 * account for this product yet — **every Android handset**. So «cannot attest»
 * is the ordinary state of most of the ways this app is run, and every function
 * here is written to make that a STATE rather than an error: nothing throws,
 * nothing logs, and the screen says so in its own words (`app/link.tsx`).
 *
 * Whether a studio ACCEPTS an unattested phone is the server's decision
 * (`APP_ATTEST_REQUIRED`, off on a laptop and on in stg and pro), and the phone
 * does not try to predict it: it attests when it can, sends nothing when it
 * cannot, and lets the exchange answer.
 *
 * ## The native module is required LAZILY, and that is not caution
 *
 * `@expo/app-integrity` reads its constant at import time
 * (`Platform.OS === 'ios' ? ExpoAppIntegrity.isSupported : true`), so a top-level
 * import reaches `requireNativeModule` the moment this file is loaded — in Jest,
 * on the web build and inside Expo Go, all of which have no such module. The
 * `require` is therefore inside a function and inside a `try`, which is the same
 * shape `src/auth/storage.ts` uses for the keychain and for the same reason: a
 * module that throws on import takes down whatever imported it, and what imports
 * this is the link flow.
 *
 * ## What this file deliberately does NOT do
 *
 * - **It does not keep the key — the CREDENTIAL does.** `generateKeyAsync` mints a
 *   fresh one per link, because Apple allows a key to be attested exactly ONCE and
 *   linking is a once-per-phone act. Since carril **C2** the key id that came out of
 *   that act travels inside the stored credential (`Stored.attestKeyId`), because
 *   that is the only thing the key id is ever read for: signing the rotations of
 *   THAT credential. Filed with the credential rather than in an item of its own so
 *   the two cannot survive each other — a key id without a credential signs nothing,
 *   and a credential whose key id was lost is a credential that has to re-link,
 *   which is exactly what `clearCredential` should mean.
 * - **It does not compute a client data hash.** Expo's Swift module does that
 *   (`Data(SHA256.hash(data: Data(challenge.utf8)))`), so the server derives the
 *   same value from the challenge it issued. A hash travelling from here would
 *   be the verifier's expected value arriving from the thing being verified.
 * - **It does not sign every request.** `assertForRotation` below signs the ONE
 *   request carril C2 decided was worth it — the rotation — and Apple's own
 *   guidance is that this is how assertions are meant to be spent: «you typically
 *   reserve assertions for requests made at sensitive moments in your app's life
 *   cycle» (*Establishing your app's integrity*, read 2026-09-12). A DPoP-shaped
 *   proof on every call is still written down as an option and still not built;
 *   `docs/MOBILE.md` carries what it would cost.
 */

/** What this handset can do about proving itself, as a STATE and not an error. */
export type AttestationSupport =
  /** App Attest is there and the device supports it. */
  | 'available'
  /** iOS, and this device or build cannot attest — a simulator, or Expo Go. */
  | 'unsupported-device'
  /** Not iOS at all. Android waits for Play Integrity, which is out of C1. */
  | 'unsupported-platform';

/** The proof, as the exchange sends it: both halves base64, both from Apple. */
export type Attestation = {
  keyId: string;
  attestation: string;
};

type NativeAppIntegrity = {
  isSupported: boolean;
  generateKeyAsync(): Promise<string>;
  attestKeyAsync(keyId: string, challenge: string): Promise<string>;
  /**
   * Carril C2. **It takes a STRING and not a hash**, exactly like `attestKeyAsync`:
   * the Swift does `let clientDataHash = Data(SHA256.hash(data: Data(challenge.utf8)))`
   * (`ios/IntegrityModule.swift`, read at 57.0.2 on 2026-09-12), so the server
   * derives the same digest from the same string. Returns base64.
   */
  generateAssertionAsync(keyId: string, challenge: string): Promise<string>;
};

/**
 * The native module, or `null` where there is none.
 *
 * `require` and not `import`: see the header. The `try` covers Jest, the web
 * bundle and Expo Go, where the module is simply absent — and it catches
 * anything, because what a missing native module throws is not part of any
 * contract we can pin.
 */
function native(): NativeAppIntegrity | null {
  if (Platform.OS !== 'ios') return null;
  try {
    // biome-ignore lint/suspicious/noExplicitAny: the module is resolved at runtime or not at all.
    const loaded = require('@expo/app-integrity') as any;
    if (!loaded || typeof loaded.attestKeyAsync !== 'function') return null;
    return loaded as NativeAppIntegrity;
  } catch {
    return null;
  }
}

/**
 * Whether this build can prove itself, without asking Apple anything.
 *
 * Cheap and synchronous on purpose: `app/link.tsx` reads it once per render to
 * decide whether to explain the fallback, and a screen that had to await
 * something to know what to draw would flash the wrong state first.
 */
export function attestationSupport(): AttestationSupport {
  if (Platform.OS !== 'ios') return 'unsupported-platform';
  const module = native();
  if (!module) return 'unsupported-device';
  return module.isSupported ? 'available' : 'unsupported-device';
}

/**
 * Mint a key, have Apple attest it against the studio's nonce, hand back both.
 *
 * **`null` means «this handset cannot», never «something went wrong»**, and the
 * two are collapsed on purpose: from the link screen's point of view a simulator
 * with no App Attest, an Expo Go build with no native module and an Apple
 * service having a bad minute are the same fact — the phone has no proof to
 * send. The exchange goes out without one and the studio decides, which is the
 * only place that decision belongs (`APP_ATTEST_REQUIRED`).
 *
 * That means a transient Apple failure looks like an unattestable device where
 * attestation is required, and the cost is one more try: the refusal it earns
 * (`device_attest.required`) does not wipe anything, because nothing has been
 * linked yet.
 */
export async function attestForLink(challenge: string): Promise<Attestation | null> {
  const module = native();
  if (!module?.isSupported) return null;
  try {
    // ONE key per link, never stored: Apple attests a key exactly once, and
    // linking is a once-per-phone act.
    const keyId = await module.generateKeyAsync();
    const attestation = await module.attestKeyAsync(keyId, challenge);
    return { keyId, attestation };
  } catch {
    return null;
  }
}

/**
 * Sign a rotation with the key that linked this phone. Carril **C2**.
 *
 * `clientData` is **the refresh token being spent**, and that substitution is the
 * whole of C2's protocol: a refresh token is already a server nonce —32 bytes of
 * the API's CSPRNG, minted one rotation earlier, single-use— so there is no
 * challenge round trip on this path and no second nonce to store.
 * `apps/api/src/aerset_api/routes/link.py::refresh` carries the arithmetic for
 * why that matters at twelve rotations an hour.
 *
 * **`null` means «this handset cannot right now», never «refuse the rotation»**,
 * and what the caller does with it is the opposite of what `attestForLink`'s `null`
 * earns. At the link, no proof means «send the body anyway and let the studio
 * decide»: nothing has been linked yet, so a refusal costs one more try. Here the
 * credential already EXISTS and the studio's answer to an attested family that
 * rotates without a signature is to revoke the family — so `renew.ts` does not send
 * the rotation at all. See `createRenewal`'s `rotate`.
 *
 * It does not check `isSupported`: a handset that attested once has a key in its
 * Secure Enclave, and the honest failures here are the ones Apple lists — the app
 * was reinstalled, the device was migrated, the phone was restored from a backup —
 * none of which `isSupported` reports. They arrive as a throw and become `null`.
 */
export async function assertForRotation(keyId: string, clientData: string): Promise<string | null> {
  const module = native();
  if (!module) return null;
  try {
    return await module.generateAssertionAsync(keyId, clientData);
  } catch {
    // Apple's `invalidKey` lives here, and so does every other reason a key that
    // once existed no longer does. The caller treats it as «no line», which is the
    // §2.13 rule one level down: a local failure is not a verdict on a credential.
    return null;
  }
}
