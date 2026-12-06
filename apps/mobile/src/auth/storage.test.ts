// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Where the device credential is allowed to live, WHOSE it is, and WHAT STANDS
 * IN FRONT OF IT.
 *
 * Three carriles of `docs/decisiones/acceso-movil-dossier.md` meet in this file.
 *
 * **A4** (2026-09-10) measured the first hole: the web fell back to
 * `localStorage` in EVERY build, and what said it must not ship was a comment.
 *
 * **A5** (2026-09-11, the owner's decision) closes §2.1: an UNLOCKED phone
 * handed the studio over, because `SecureStore` protects at REST.
 *
 * **76a** (2026-09-11, the owner's bug: «cada vez que actualizo la app me pide
 * enlazar otra vez») closes the last one, and it is the one that cost a
 * credential every single update: TestFlight builds alternate between two
 * backends (`eas.json`: build 10 → `api.lowlevel.studio`, build 11 →
 * `api.lowlevel.now`) and the keychain held ONE credential under ONE key, so
 * each build presented the other's, got a 401, and a 401 unlinks on purpose.
 *
 * The properties pinned here are the ones that cannot be read off the file:
 *
 * 1. **Two hosts are two credentials**, and unlinking one leaves the other
 *    exactly where it is.
 * 2. **The pre-wave item is MOVED once** under the current host, flag and all,
 *    and the old key is gone afterwards.
 * 3. **A cancelled prompt over that legacy item answers `locked`, never
 *    `none`** — `none` would send the provider to `anonymous`, i.e. the phone
 *    would look unlinked because somebody dismissed a dialogue.
 * 4. **Every write is still preceded by a delete of its own key**, which is the
 *    Face ID loop fix and the invariant the migration must not break.
 * 5. A production web build never persists it; a development one still does.
 * 6. A phone that CAN authenticate stores it guarded, one that cannot does not,
 *    and which of the two happened is remembered.
 * 7. A guarded write the OS refuses falls back rather than leaving somebody
 *    unable to link at all — the Expo Go case.
 *
 * `__DEV__` is folded by the bundler, so the store is chosen when the module is
 * evaluated: every case re-imports it with `jest.isolateModules` after setting
 * the flag. A single `import` at the top would pin whichever value the runner
 * happened to have.
 */

/** The keychain, keyed — every item of every host lives in this one map. */
const keychain = new Map<string, string>();

/**
 * What reading a CREDENTIAL should do, so a case can make the OS refuse.
 *
 * Keyed on the credential keys on purpose: the sibling flag is read first and
 * unguarded, so a failure that applied to any key would be swallowed there and
 * never reach the branch under test — which is exactly how this test first
 * passed for the wrong reason. The flags wear a prefix of their own
 * (`aerset.device-guard.`) so that none of them can be mistaken for a credential.
 */
const nextRead: { fail: Error | null; key: string | null } = { fail: null, key: null };
/**
 * Every read the module made: the key, whether it carried the OS's sentence, and
 * whether it found anything AT THAT MOMENT.
 *
 * The last field is what makes a prompt COUNT measurable from a unit test. A read
 * that carries `authenticationPrompt` does not necessarily ask for a face: on iOS a
 * query matching no item returns `errSecItemNotFound` before any access control is
 * evaluated, and on Android a missing SharedPreferences entry returns `null` before
 * the KeyStore is touched (measured in `expo-secure-store@57.0.3` on 2026-09-13).
 * So «could this have prompted» is «did it carry the sentence AND find something».
 */
const readLog: { key: string; prompted: boolean; hit: boolean }[] = [];

/**
 * Every state the keychain passed through, one per mutation.
 *
 * This is how «the app was killed HERE» is modelled without a fake kill, and the
 * difference matters: making an operation THROW runs the module's own recovery —
 * the pointer restore, the unguarded fallback — which is exactly what a killed
 * process does not do. Replaying a snapshot into a fresh module is a cold start
 * over the keychain as it really was at that instant, with nothing having recovered.
 */
const snapshots: Map<string, string>[] = [];

/** Put the keychain back into one of those states, for a cold start over it. */
function rewindTo(state: Map<string, string>) {
  keychain.clear();
  for (const [key, value] of state) keychain.set(key, value);
}

/** The reads that would really have put a face on screen. */
const facesAskedFor = () => readLog.filter((read) => read.prompted && read.hit).map((r) => r.key);

/** What a GUARDED `setItemAsync` should do, so a case can reproduce Expo Go. */
const nextGuardedWrite: { fail: Error | null } = { fail: null };
/**
 * What the next write of a CREDENTIAL should do, guarded or not.
 *
 * Keyed on the credential the way `nextRead` is, and for a reason wave 82e made
 * sharper: `store` now writes an unguarded POINTER of its own, so a bare
 * `mockImplementationOnce` lands on that instead and the case that means to break
 * the credential write breaks nothing — the pointer swallows its own failures on
 * purpose. Measured on 2026-09-13 with a probe that stayed green.
 */
const nextCredentialWrite: { fail: Error | null } = { fail: null };

const isCredentialKey = (key: string) => key.startsWith('aerset.device-token.');

const mockSecureStore = {
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 3,
  canUseBiometricAuthentication: jest.fn(() => false),
  // The options are declared even though only one case reads them: a mock whose
  // signature is narrower than the real call makes `mock.calls` a one-tuple, and
  // then the assertion about WHICH reads carry the prompt cannot be typed at all.
  getItemAsync: jest.fn(async (key: string, _options?: { authenticationPrompt?: string }) => {
    // `key` narrows it to ONE item when a case needs the refusal to land on the
    // legacy read and not on the host read that happens first. Without that
    // narrowing the two are indistinguishable from outside, and the case that
    // means to exercise the MIGRATION exercises the ordinary read instead —
    // measured on 2026-09-11 with a probe that stayed green.
    const applies = nextRead.key === null ? isCredentialKey(key) : key === nextRead.key;
    if (applies && nextRead.fail) {
      const failure = nextRead.fail;
      nextRead.fail = null;
      nextRead.key = null;
      throw failure;
    }
    // Recorded here and not reconstructed afterwards, because WHETHER A READ COULD
    // HAVE PROMPTED is a fact about the instant it happened: the migration deletes
    // the legacy item and writes this host's, so asking the map at assertion time
    // answers about a keychain that no longer exists. That is how the first version
    // of the prompt-count assertion came out naming the wrong key.
    const value = keychain.get(key) ?? null;
    readLog.push({
      key,
      prompted: Boolean(_options?.authenticationPrompt),
      hit: value !== null,
    });
    return value;
  }),
  setItemAsync: jest.fn(
    async (key: string, value: string, options?: { requireAuthentication?: boolean }) => {
      if (options?.requireAuthentication && nextGuardedWrite.fail) {
        const failure = nextGuardedWrite.fail;
        nextGuardedWrite.fail = null;
        throw failure;
      }
      if (isCredentialKey(key) && nextCredentialWrite.fail) {
        const failure = nextCredentialWrite.fail;
        nextCredentialWrite.fail = null;
        throw failure;
      }
      keychain.set(key, value);
      snapshots.push(new Map(keychain));
    },
  ),
  deleteItemAsync: jest.fn(async (key: string) => {
    keychain.delete(key);
    snapshots.push(new Map(keychain));
  }),
};

/** Mutable so a case can move the platform without re-mocking the module. */
const mockPlatform = { OS: 'ios' as 'ios' | 'android' | 'web' };

jest.mock('expo-secure-store', () => mockSecureStore);
jest.mock('react-native', () => ({
  get Platform() {
    return mockPlatform;
  },
}));

type StorageModule = typeof import('./storage');

/** Loads `storage.ts` fresh, with `__DEV__` and the platform already decided. */
function load(options: { dev: boolean; os: 'ios' | 'android' | 'web' }): StorageModule {
  mockPlatform.OS = options.os;
  (globalThis as { __DEV__?: boolean }).__DEV__ = options.dev;
  let mod: StorageModule | null = null;
  jest.isolateModules(() => {
    mod = require('./storage') as StorageModule;
  });
  if (!mod) throw new Error('storage did not load');
  return mod;
}

/** The two backends `eas.json` really points builds at. */
const STG = 'https://api.aerset.app';
const PRO = 'https://api.aerset.com';

/** Point this build at a studio. Read per call, so no reload is needed. */
function pointAt(url: string) {
  process.env.EXPO_PUBLIC_API_URL = url;
}

/**
 * The two aliases one host's credential alternates between since wave 82e, and the
 * unguarded pointer that says which of them holds it.
 *
 * **`KEY` — alias «a» — has no suffix**, which is the compatibility half of that
 * wave: it is byte for byte the key builds 10 to 14 wrote, so a phone updating into
 * this wave finds its credential where it left it and the FIRST write of a host's
 * life still lands there. Only a rotation moves to `KEY_B`.
 */
const KEY = 'aerset.device-token.api.aerset.app';
const KEY_B = 'aerset.device-token.api.aerset.app.b';
const SLOT_KEY = 'aerset.device-slot.api.aerset.app';
const GUARD_KEY = 'aerset.device-guard.api.aerset.app';
const PRO_KEY = 'aerset.device-token.api.aerset.com';
const PRO_KEY_B = 'aerset.device-token.api.aerset.com.b';
const PRO_GUARD_KEY = 'aerset.device-guard.api.aerset.com';
const PRO_SLOT_KEY = 'aerset.device-slot.api.aerset.com';

/**
 * Every write of a CREDENTIAL, in the order the module made them, with the alias.
 *
 * Named rather than filtered by key at each call site because since 82e the alias
 * a write lands on is the module's business: a case that hard-codes one is pinning
 * the alternation instead of the property it means to pin.
 */
function credentialWrites(): { key: string; value: string; guarded: boolean; order: number }[] {
  return mockSecureStore.setItemAsync.mock.calls
    .map((call, index) => ({
      key: call[0],
      value: call[1],
      guarded: (call[2] as { requireAuthentication?: boolean })?.requireAuthentication === true,
      order: mockSecureStore.setItemAsync.mock.invocationCallOrder[index] ?? 0,
    }))
    .filter((call) => isCredentialKey(call.key));
}

/** Every DELETE the module made, in order, so a case can compare against a write. */
function deletesOf(key: string): number[] {
  return mockSecureStore.deleteItemAsync.mock.calls
    .map((call, index) => ({
      key: call[0],
      order: mockSecureStore.deleteItemAsync.mock.invocationCallOrder[index] ?? 0,
    }))
    .filter((call) => call.key === key)
    .map((call) => call.order);
}

const CREDENTIAL = { token: 'aex_una-credencial-de-prueba', tokenId: 'fila-1' };
const OTHER = { token: 'aex_la-credencial-del-otro-estudio', tokenId: 'fila-2' };

/**
 * What READING that credential back gives, which is not byte for byte what was
 * written, and the difference is a decision of carril B.
 *
 * `decode` folds the two fields a rotating pair adds (`refreshToken`,
 * `expiresAt`) —and carril C2's third, `attestKeyId`— to `null` when they are not
 * in the stored JSON, which is what an item written by a build older than this one
 * looks like, and what a LEGACY credential looks like for ever (rule (a) of B5).
 * `null` there is not a hole: the first two say «this credential does not rotate»
 * and the third says «this family never attested, so it signs nothing», and the app
 * reads all three that way rather than asking anybody.
 */
const asReadBack = (value: { token: string; tokenId: string }) => ({
  ...value,
  refreshToken: null,
  expiresAt: null,
  attestKeyId: null,
});
const AS_READ_BACK = asReadBack(CREDENTIAL);

/** Everything a browser can persist, so «not persisted» is a claim about all of it. */
function whatTheBrowserKept(): string {
  return JSON.stringify({
    local: { ...globalThis.localStorage },
    session: { ...globalThis.sessionStorage },
  });
}

function fakeWebStorage(): Storage {
  const held = new Map<string, string>();
  return {
    getItem: (key: string) => held.get(key) ?? null,
    setItem: (key: string, value: string) => {
      held.set(key, value);
    },
    removeItem: (key: string) => {
      held.delete(key);
    },
    clear: () => held.clear(),
    key: (index: number) => [...held.keys()][index] ?? null,
    get length() {
      return held.size;
    },
  } as unknown as Storage;
}

const originalDev = (globalThis as { __DEV__?: boolean }).__DEV__;
const originalApi = process.env.EXPO_PUBLIC_API_URL;

beforeEach(() => {
  jest.clearAllMocks();
  keychain.clear();
  nextRead.fail = null;
  nextRead.key = null;
  nextGuardedWrite.fail = null;
  nextCredentialWrite.fail = null;
  readLog.length = 0;
  snapshots.length = 0;
  pointAt(STG);
  mockSecureStore.canUseBiometricAuthentication.mockReturnValue(false);
  Object.defineProperty(globalThis, 'localStorage', {
    value: fakeWebStorage(),
    configurable: true,
    writable: true,
  });
  Object.defineProperty(globalThis, 'sessionStorage', {
    value: fakeWebStorage(),
    configurable: true,
    writable: true,
  });
});

afterAll(() => {
  (globalThis as { __DEV__?: boolean }).__DEV__ = originalDev;
  if (originalApi === undefined) delete process.env.EXPO_PUBLIC_API_URL;
  else process.env.EXPO_PUBLIC_API_URL = originalApi;
});

/**
 * The key segment that names a studio's API. PURE, so it is pinned on its own
 * before anything that depends on it.
 */
describe('the host a credential belongs to', () => {
  const hostKey = () => load({ dev: false, os: 'ios' }).hostKey;

  it('is the host of the API this build points at', () => {
    expect(hostKey()('https://api.lowlevel.now')).toBe('api.lowlevel.now');
    expect(hostKey()('https://api.lowlevel.studio')).toBe('api.lowlevel.studio');
  });

  it('keeps the PORT, because two local APIs are two studios', () => {
    // `host` and not `hostname`. Folding 8000 and 8001 onto one key would
    // reproduce the owner's bug on a laptop.
    expect(hostKey()('http://localhost:8000')).toBe('localhost-8000');
    expect(hostKey()('http://localhost:8001')).toBe('localhost-8001');
    expect(hostKey()('http://192.168.1.10:8000')).toBe('192.168.1.10-8000');
  });

  it('never yields a key `expo-secure-store` would refuse', () => {
    // Measured in `SecureStore.ts::isValidKey` on 2026-09-11: `/^[\w.-]+$/`,
    // which REJECTS the colon of a port with a thrown Error. A key this function
    // cannot legally produce is a link screen that crashes instead of linking.
    const legal = /^[\w.-]+$/;
    for (const url of [
      'https://api.lowlevel.now',
      'http://localhost:8000',
      'http://[::1]:8000',
      'https://user:pass@api.lowlevel.now:8443/v1/',
      'not a url at all',
      '',
    ]) {
      expect(`aerset.device-token.${hostKey()(url)}`).toMatch(legal);
    }
  });

  it('ignores the path, the scheme and the case', () => {
    // Two spellings of one host must not become two credentials.
    expect(hostKey()('https://API.LowLevel.NOW/v1/tenant?x=1')).toBe('api.lowlevel.now');
    expect(hostKey()('http://api.lowlevel.now')).toBe('api.lowlevel.now');
  });

  it('falls back to ONE safe slot that still works when the URL is rubbish', () => {
    // The app is already broken at that point — nothing can reach a backend —
    // so what this owes is a legal key, not a guess. Storing and reading stay
    // consistent instead of throwing on the way to the splash.
    const storage = load({ dev: false, os: 'ios' });
    expect(storage.hostKey('api.lowlevel.now')).toBe(storage.UNKNOWN_HOST);
    expect(storage.hostKey('')).toBe(storage.UNKNOWN_HOST);
    expect(storage.hostKey('   ')).toBe(storage.UNKNOWN_HOST);
  });

  it('is what the SCREEN reads too, from the address the session publishes', async () => {
    // Ajustes prints «Credencial de · <host>» under the credential's id, and it
    // gets that host by calling this on the `baseUrl` the session already
    // carries — not by reading the environment a second time. Same value by
    // construction, and it cannot drift from the «Servidor» row above it.
    const storage = load({ dev: false, os: 'ios' });
    expect(storage.hostKey('http://192.0.2.182:8010')).toBe('192.0.2.182-8010');
    expect(storage.hostKey(PRO)).toBe('api.aerset.com');
  });
});

/**
 * The owner's bug, from both sides. This is the block that would go red if the
 * key ever stopped carrying the host.
 */
describe('which build looks at which studio, read from `eas.json`', () => {
  /**
   * The second half of the owner's «me pide las credenciales cada dos por tres»
   * (2026-09-13), and it is not a bug: **TestFlight and the App Store are two
   * different servers**, so they are two different keychain keys and installing
   * one over the other finds nothing. What this pins is the pair of facts that
   * makes that true, because both live outside this module — the addresses are
   * in `eas.json` and the key is derived from them.
   *
   * It reads the file rather than restating the addresses: a profile repointed
   * without anybody noticing is exactly how `docs/MOBILE.md` would start lying
   * about which build asks to link.
   */
  const easJson = () =>
    JSON.parse(
      require('node:fs').readFileSync(
        require('node:path').join(__dirname, '../../eas.json'),
        'utf8',
      ),
    ) as {
      build?: Record<string, { extends?: string; env?: Record<string, string> }>;
    };

  const addressOf = (profile: string): string => {
    const build = easJson().build ?? {};
    let at: { extends?: string; env?: Record<string, string> } | undefined = build[profile];
    // `testflight` carries no `env` of its own: it extends `preview`. Following
    // the chain is the point — reading `env` straight off it answers `undefined`
    // and the whole question goes unasked.
    while (at && !at.env?.EXPO_PUBLIC_API_URL && at.extends) at = build[at.extends];
    return at?.env?.EXPO_PUBLIC_API_URL ?? '';
  };

  it('sends TestFlight to staging and the store to production', () => {
    expect(addressOf('testflight')).toBe(STG);
    expect(addressOf('production')).toBe(PRO);
  });

  it('turns those two addresses into two DIFFERENT keychain keys', () => {
    // The whole of it: one bundle id, one keychain, two keys — so a build finds
    // its own credential and never the other's, and finds nothing the first time.
    const storage = load({ dev: false, os: 'ios' });
    const testflight = `aerset.device-token.${storage.hostKey(addressOf('testflight'))}`;
    const store = `aerset.device-token.${storage.hostKey(addressOf('production'))}`;

    expect(testflight).toBe(KEY);
    expect(store).toBe(PRO_KEY);
    expect(testflight).not.toBe(store);
  });
});

describe('two builds pointing at two studios', () => {
  it('keeps TWO credentials, one per host', async () => {
    const storage = load({ dev: false, os: 'ios' });

    pointAt(STG);
    await storage.writeCredential(CREDENTIAL);
    pointAt(PRO);
    await storage.writeCredential(OTHER);

    expect(keychain.get(KEY)).toBe(JSON.stringify(CREDENTIAL));
    expect(keychain.get(PRO_KEY)).toBe(JSON.stringify(OTHER));
  });

  it('hands each build ITS OWN, which is the whole of the bug', async () => {
    const storage = load({ dev: false, os: 'ios' });
    pointAt(STG);
    await storage.writeCredential(CREDENTIAL);
    pointAt(PRO);
    await storage.writeCredential(OTHER);

    pointAt(STG);
    const stg = await storage.readCredential();
    expect(stg.outcome === 'found' && stg.credential).toEqual(AS_READ_BACK);

    pointAt(PRO);
    const pro = await storage.readCredential();
    expect(pro.outcome === 'found' && pro.credential).toEqual(asReadBack(OTHER));
  });

  it('reads NOTHING for a host it has never been linked on', async () => {
    // The state that used to be a 401: the staging build found production's
    // credential, presented it, and the studio said no — which unlinks on
    // purpose. «Nothing here» sends the phone to the link screen instead of
    // wiping the other build's credential.
    const storage = load({ dev: false, os: 'ios' });
    pointAt(STG);
    await storage.writeCredential(CREDENTIAL);

    pointAt(PRO);
    expect(await storage.readCredential()).toEqual({ outcome: 'none' });
  });

  it('UNLINKING one leaves the other exactly where it was', async () => {
    const storage = load({ dev: false, os: 'ios' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);
    pointAt(STG);
    await storage.writeCredential(CREDENTIAL);
    pointAt(PRO);
    await storage.writeCredential(OTHER);

    pointAt(STG);
    await storage.clearCredential();

    expect(keychain.get(KEY)).toBeUndefined();
    expect(keychain.get(GUARD_KEY)).toBeUndefined();
    expect(keychain.get(PRO_KEY)).toBe(JSON.stringify(OTHER));
    expect(keychain.get(PRO_GUARD_KEY)).toBe('biometric');
    pointAt(PRO);
    expect((await storage.readCredential()).outcome).toBe('found');
  });

  it('keeps the GUARD flags apart too, so one fallback does not speak for both', async () => {
    // A guarded write can fall back on one handset-and-host and not on another
    // (Expo Go, a keychain that refuses). The flag describes the ENTRY, so it is
    // filed with the entry.
    const storage = load({ dev: false, os: 'ios' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);

    pointAt(STG);
    nextGuardedWrite.fail = new Error('MissingPlistKeyException');
    expect(await storage.writeCredential(CREDENTIAL)).toBe('plain');
    pointAt(PRO);
    expect(await storage.writeCredential(OTHER)).toBe('biometric');

    expect(keychain.get(GUARD_KEY)).toBe('plain');
    expect(keychain.get(PRO_GUARD_KEY)).toBe('biometric');
  });
});

/**
 * CARRIL 82e: the rotation window. The third half of «me pide enlazar cada dos por
 * tres», and the only one of the three that is not about which studio a build
 * points at.
 *
 * What was there: `store` DELETED the credential and then ADDED it — the order is
 * the Face ID loop fix and it is not optional — so every rotation, i.e. one every
 * five minutes of use, left this phone with nothing stored for the width of one
 * guarded write. Killed there, the credential is gone and the next cold start paints
 * the link screen.
 *
 * What is there now: two alternating aliases plus an unguarded pointer. The cases
 * below are the properties that cannot be read off the file, and the important ones
 * are not «it works» but the two NEGATIVES — never nothing, and never the older of
 * two.
 */
describe('a rotation, which happens every five minutes of use', () => {
  const LINKED = {
    token: 'aea_1',
    tokenId: 'fila-1',
    refreshToken: 'aer_1',
    expiresAt: 1_000,
  };
  const ROTATED = {
    token: 'aea_2',
    tokenId: 'fila-1',
    refreshToken: 'aer_2',
    expiresAt: 2_000,
  };

  /** A cold start over the keychain exactly as it was at one instant. */
  async function coldStartOver(state: Map<string, string>) {
    rewindTo(state);
    readLog.length = 0;
    return load({ dev: false, os: 'ios' }).readCredential('Desbloquea');
  }

  it('leaves the keychain with a credential at EVERY instant, never with none', async () => {
    // The assertion of this file. Every mutation of the rotation is replayed as a
    // cold start, so «killed here» is measured at each of them rather than argued.
    const storage = load({ dev: false, os: 'ios' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);
    await storage.writeCredential(LINKED, { prompt: 'Desbloquea' });
    snapshots.length = 0;
    snapshots.push(new Map(keychain));
    await storage.writeCredential(ROTATED, { prompt: 'Desbloquea' });
    const duringTheRotation = snapshots.map((state) => new Map(state));
    expect(duringTheRotation.length).toBeGreaterThanOrEqual(4);

    for (const [step, state] of duringTheRotation.entries()) {
      const read = await coldStartOver(state);
      expect({ step, outcome: read.outcome }).toEqual({ step, outcome: 'found' });
    }
  });

  it('never hands back the OLDER of the two, which costs more than losing one', async () => {
    // A rotation SPENDS its refresh token server-side, so presenting the previous
    // one again is what `app_rotate_extension_token` reads as a copied credential:
    // it revokes the whole family, live head included (carril B3). Losing a
    // credential costs a link; handing back a stale one costs a link AND a
    // revocation. So at every instant where the new value is on disk, the read has
    // to answer the NEW one.
    const storage = load({ dev: false, os: 'ios' });
    await storage.writeCredential(LINKED);
    snapshots.length = 0;
    snapshots.push(new Map(keychain));
    await storage.writeCredential(ROTATED);
    const duringTheRotation = snapshots.map((state) => new Map(state));

    for (const [step, state] of duringTheRotation.entries()) {
      const newOneIsOnDisk = [...state.values()].some((value) => value.includes('aer_2'));
      const read = await coldStartOver(state);
      if (read.outcome !== 'found') throw new Error(`step ${step} lost the credential`);
      expect({ step, refresh: read.credential.refreshToken }).toEqual({
        step,
        refresh: newOneIsOnDisk ? 'aer_2' : 'aer_1',
      });
    }
  });

  it('costs ONE face at the cold start after a kill between the write and the delete', async () => {
    // The state both aliases are occupied in, which is the only one where «two
    // aliases» could have meant «two faces». It does not: the pointer already names
    // the new one, the reader stops at the first hit, and the stale alias is never
    // read at all.
    const storage = load({ dev: false, os: 'ios' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);
    await storage.writeCredential(LINKED, { prompt: 'Desbloquea' });
    snapshots.length = 0;
    await storage.writeCredential(ROTATED, { prompt: 'Desbloquea' });
    const bothOccupied = snapshots
      .map((state) => new Map(state))
      .filter((state) => state.has(KEY) && state.has(KEY_B));
    expect(bothOccupied.length).toBeGreaterThanOrEqual(1);

    for (const state of bothOccupied) {
      const read = await coldStartOver(state);
      expect(read.outcome === 'found' && read.credential.refreshToken).toBe('aer_2');
      expect(facesAskedFor()).toEqual([KEY_B]);
    }
  });

  it('deletes the old alias once the new one is written, so nothing piles up', async () => {
    const storage = load({ dev: false, os: 'ios' });
    await storage.writeCredential(LINKED);
    expect(keychain.has(KEY)).toBe(true);

    await storage.writeCredential(ROTATED);

    expect(keychain.get(KEY_B)).toBe(JSON.stringify(ROTATED));
    expect(keychain.has(KEY)).toBe(false);
    expect(keychain.get(SLOT_KEY)).toBe('b');
  });

  it('lands the PLAIN fallback on the new alias and still removes the old one', async () => {
    // The Expo Go case in the middle of a rotation: the guarded write raises, the
    // unguarded one lands, and the two things that must still be true are that it
    // landed on the NEW alias (so the pointer is not lying) and that the old one is
    // gone (so nothing stale is left to be read).
    const storage = load({ dev: false, os: 'ios' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);
    await storage.writeCredential(LINKED, { prompt: 'Desbloquea' });
    nextGuardedWrite.fail = new Error(
      'You must set `NSFaceIDUsageDescription` in your Info.plist file to use the `requireAuthentication` option',
    );

    expect(await storage.writeCredential(ROTATED, { prompt: 'Desbloquea' })).toBe('plain');

    expect(keychain.get(KEY_B)).toBe(JSON.stringify(ROTATED));
    expect(keychain.has(KEY)).toBe(false);
    expect(keychain.get(GUARD_KEY)).toBe('plain');
    const read = await storage.readCredential('Desbloquea');
    expect(read.outcome === 'found' && read.credential.refreshToken).toBe('aer_2');
    expect(read.outcome === 'found' && read.guard).toBe('plain');
  });

  it('points BACK when nothing lands, so the next write is still atomic', async () => {
    // A write that failed on both attempts has not moved the credential, so the
    // pointer must not claim it has. Left pointing at the empty alias, the NEXT
    // write would target the live one — the pre-82e window, reintroduced by a
    // failure that had already recovered.
    const storage = load({ dev: false, os: 'ios' });
    await storage.writeCredential(LINKED);
    nextCredentialWrite.fail = new Error('the keychain is having a bad day');

    await expect(storage.writeCredential(ROTATED)).rejects.toThrow('bad day');

    expect(keychain.get(KEY)).toBe(JSON.stringify(LINKED));
    expect(keychain.get(SLOT_KEY)).toBe('a');
    // And the rotation that follows is an Add on the empty alias, as always.
    await storage.writeCredential(ROTATED);
    expect(keychain.get(KEY_B)).toBe(JSON.stringify(ROTATED));
    expect(keychain.has(KEY)).toBe(false);
  });

  it('finds it and REPAIRS the pointer when the pointer is wrong', async () => {
    // The pointer is a HINT: losing it, or being killed after it moved and before
    // the value landed, costs a read order and never a credential. Repairing it is
    // what keeps the alternation alive afterwards.
    const storage = load({ dev: false, os: 'ios' });
    await storage.writeCredential(LINKED);
    keychain.delete(SLOT_KEY);
    readLog.length = 0;

    const read = await storage.readCredential('Desbloquea');

    expect(read.outcome === 'found' && read.credential.refreshToken).toBe('aer_1');
    expect(keychain.get(SLOT_KEY)).toBe('a');
    // And it cost exactly one face, because an empty alias raises nothing.
    expect(facesAskedFor()).toEqual([KEY]);
  });

  it('finds it in the OTHER alias when the pointer names an empty one', async () => {
    const storage = load({ dev: false, os: 'ios' });
    await storage.writeCredential(LINKED);
    keychain.set(SLOT_KEY, 'b');
    readLog.length = 0;

    const read = await storage.readCredential('Desbloquea');

    expect(read.outcome === 'found' && read.credential.refreshToken).toBe('aer_1');
    expect(keychain.get(SLOT_KEY)).toBe('a');
    expect(facesAskedFor()).toEqual([KEY]);
  });

  it('starts on the UNSUFFIXED key, which is why a phone updating needs no migration', async () => {
    // Alias «a» has no suffix, so it IS the key builds 10 to 14 wrote. A phone
    // seeded exactly as one of those left it — credential there, no pointer at all
    // — is found on the first read, with one face and no move.
    keychain.set(KEY, JSON.stringify({ token: 'aex_de-la-14', tokenId: 'fila-vieja' }));
    keychain.set(GUARD_KEY, 'biometric');
    const storage = load({ dev: false, os: 'ios' });

    const read = await storage.readCredential('Desbloquea');

    expect(read).toMatchObject({ outcome: 'found', guard: 'biometric', chosen: true });
    expect(read.outcome === 'found' && read.credential.token).toBe('aex_de-la-14');
    expect(facesAskedFor()).toEqual([KEY]);
    // Nothing was moved and nothing was written: the item is where it was.
    expect(keychain.get(KEY)).toContain('aex_de-la-14');
    expect(keychain.has(KEY_B)).toBe(false);
  });

  it('UNLINKS both aliases and the pointer, so nothing can re-link the phone', async () => {
    // The one place the pointer may NOT be trusted: an unlink that only removed the
    // alias it names would leave a lingering one behind — an interrupted final
    // delete is exactly the state that produces one — and the next cold start would
    // read it and re-link a phone somebody just unlinked.
    const storage = load({ dev: false, os: 'ios' });
    await storage.writeCredential(LINKED);
    await storage.writeCredential(ROTATED);
    keychain.set(KEY, JSON.stringify(LINKED)); // the lingering one

    await storage.clearCredential();

    expect(keychain.has(KEY)).toBe(false);
    expect(keychain.has(KEY_B)).toBe(false);
    expect(keychain.has(SLOT_KEY)).toBe(false);
    expect(keychain.has(GUARD_KEY)).toBe(false);
    expect(await storage.readCredential()).toEqual({ outcome: 'none' });
  });

  it('keeps the POINTERS of two studios apart, like everything else per host', async () => {
    const storage = load({ dev: false, os: 'ios' });
    pointAt(STG);
    await storage.writeCredential(LINKED);
    await storage.writeCredential(ROTATED);
    pointAt(PRO);
    await storage.writeCredential(OTHER);

    expect(keychain.get(SLOT_KEY)).toBe('b');
    expect(keychain.get(PRO_SLOT_KEY)).toBe('a');
    expect(keychain.get(KEY_B)).toBe(JSON.stringify(ROTATED));
    expect(keychain.get(PRO_KEY)).toBe(JSON.stringify(OTHER));
    expect(keychain.has(PRO_KEY_B)).toBe(false);
  });

  it('answers LOCKED over the alias it reads and does NOT try the other', async () => {
    // A refused prompt is not a verdict (§2.13) and it is not evidence about the
    // other alias either. Carrying on would raise a second face to learn nothing.
    const storage = load({ dev: false, os: 'ios' });
    await storage.writeCredential(LINKED);
    nextRead.fail = new Error('User canceled the operation.');
    nextRead.key = KEY;
    readLog.length = 0;

    expect(await storage.readCredential('Desbloquea')).toEqual({
      outcome: 'locked',
      reason: 'refused',
    });

    expect(readLog.filter((read) => isCredentialKey(read.key))).toHaveLength(0);
    expect(keychain.get(KEY)).toBe(JSON.stringify(LINKED));
  });
});

/**
 * The names before the rename of 2026-10-02 stopped being read on 2026-11-02:
 * a credential left there is NOT moved and NOT adopted — the phone asks to be
 * linked again, which the owner accepted.
 */
describe('the items a build from before the rename left behind', () => {
  const OLD_HOST_KEY = 'lowlevel.device-token.api.aerset.app'; // rename_aerset: keep (asserts the old name is ignored)
  const OLD_SINGLE_KEY = 'lowlevel.device-token'; // rename_aerset: keep (asserts the old name is ignored)

  it('are ignored, and left where they are', async () => {
    const storage = load({ dev: false, os: 'ios' });
    keychain.set(OLD_HOST_KEY, JSON.stringify(CREDENTIAL));
    keychain.set(OLD_SINGLE_KEY, JSON.stringify(CREDENTIAL));

    expect(await storage.readCredential('Desbloquea')).toEqual({ outcome: 'none' });
    expect(keychain.has(KEY)).toBe(false);
    expect(keychain.has(OLD_HOST_KEY)).toBe(true);
    expect(keychain.has(OLD_SINGLE_KEY)).toBe(true);
  });

  it('are ignored on the web too', async () => {
    const storage = load({ dev: true, os: 'web' });
    globalThis.localStorage.setItem(OLD_HOST_KEY, JSON.stringify(CREDENTIAL));

    expect(await storage.readCredential()).toEqual({ outcome: 'none' });
    expect(globalThis.localStorage.getItem(KEY)).toBeNull();
  });
});

describe('a production web build', () => {
  it('never persists the credential anywhere the browser keeps', async () => {
    const storage = load({ dev: false, os: 'web' });

    await storage.writeCredential(CREDENTIAL);

    expect(whatTheBrowserKept()).not.toContain(CREDENTIAL.token);
    expect(globalThis.localStorage.getItem(KEY)).toBeNull();
    expect(globalThis.sessionStorage.getItem(KEY)).toBeNull();
  });

  it('still serves it for as long as the tab lives', async () => {
    // The point is that it is not PERSISTED, not that it is unusable: somebody
    // who links can work until they close the tab.
    const storage = load({ dev: false, os: 'web' });

    expect(await storage.writeCredential(CREDENTIAL)).toBe('web');
    expect(await storage.readCredential()).toEqual({
      outcome: 'found',
      credential: AS_READ_BACK,
      guard: 'web',
      chosen: true,
    });

    await storage.clearCredential();
    expect(await storage.readCredential()).toEqual({ outcome: 'none' });
  });

  it('keeps the two hosts apart in memory as well', async () => {
    // The memory store is KEYED for this: with one variable behind it, a web
    // build would still have shared a slot and the bug would survive on the one
    // surface nobody would think to test.
    const storage = load({ dev: false, os: 'web' });
    pointAt(STG);
    await storage.writeCredential(CREDENTIAL);
    pointAt(PRO);
    await storage.writeCredential(OTHER);

    pointAt(STG);
    const stg = await storage.readCredential();
    expect(stg.outcome === 'found' && stg.credential).toEqual(AS_READ_BACK);
  });

  it('comes back empty on the next load, which is what makes it not persisted', async () => {
    const first = load({ dev: false, os: 'web' });
    await first.writeCredential(CREDENTIAL);

    // A fresh module evaluation is the closest a unit test gets to a reload:
    // the memory store dies with the JavaScript context, by construction.
    const second = load({ dev: false, os: 'web' });
    expect(await second.readCredential()).toEqual({ outcome: 'none' });
  });

  it('does not reach for the keychain either', async () => {
    // `SecureStore` throws on the web rather than degrading, and «not persisted»
    // must not be delivered by an exception nobody catches.
    const storage = load({ dev: false, os: 'web' });
    await storage.writeCredential(CREDENTIAL);
    await storage.readCredential();
    await storage.clearCredential();

    expect(mockSecureStore.setItemAsync).not.toHaveBeenCalled();
    expect(mockSecureStore.getItemAsync).not.toHaveBeenCalled();
    expect(mockSecureStore.deleteItemAsync).not.toHaveBeenCalled();
  });

  it('cannot guard anything, because there is no keychain to guard', () => {
    const storage = load({ dev: false, os: 'web' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);

    expect(storage.canGuardCredential()).toBe(false);
  });
});

describe('a development web build', () => {
  it('still remembers it, because that is what `expo start --web` is for', async () => {
    const storage = load({ dev: true, os: 'web' });

    await storage.writeCredential(CREDENTIAL);

    expect(globalThis.localStorage.getItem(KEY)).toContain(CREDENTIAL.token);
    const read = await storage.readCredential();
    expect(read.outcome === 'found' && read.credential).toEqual(AS_READ_BACK);
  });

  it('survives a reload, which is exactly why it may not ship', async () => {
    const first = load({ dev: true, os: 'web' });
    await first.writeCredential(CREDENTIAL);

    const second = load({ dev: true, os: 'web' });
    const read = await second.readCredential();
    expect(read.outcome === 'found' && read.credential).toEqual(AS_READ_BACK);
  });
});

describe('a phone that CAN put a biometric in front of the credential', () => {
  beforeEach(() => {
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);
  });

  it.each(['ios', 'android'] as const)('stores it guarded, by default (%s)', async (os) => {
    const storage = load({ dev: false, os });

    expect(await storage.writeCredential(CREDENTIAL, { prompt: 'Desbloquea' })).toBe('biometric');

    expect(mockSecureStore.setItemAsync).toHaveBeenCalledWith(
      KEY,
      JSON.stringify(CREDENTIAL),
      expect.objectContaining({
        requireAuthentication: true,
        // The second half of the name matters as much as the first: the entry
        // does not travel in a backup, so a restore onto another handset does
        // not carry the studio with it.
        keychainAccessible: mockSecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
        authenticationPrompt: 'Desbloquea',
      }),
    );
    expect(whatTheBrowserKept()).not.toContain(CREDENTIAL.token);
  });

  it('never writes a credential onto a key that already holds one, so nothing updates in place', async () => {
    // Measured on a real iPhone on 2026-09-11: `expo-secure-store`'s iOS `set`
    // falls back to `SecItemUpdate` on a duplicate, and updating an item guarded
    // by `biometryCurrentSet` asks for the face again — a scanner that wrote the
    // same credential twice showed Face ID in a loop. Since wave 82e the target
    // alias is EMPTY by construction and the delete is the belt; what this pins is
    // the property both mechanisms exist for, and it is stronger than either: no
    // guarded write is ever an update, so the prompt count of a write is ZERO.
    const storage = load({ dev: false, os: 'ios' });
    // Three, not two: two writes could alternate by accident and still be an
    // update on the third.
    await storage.writeCredential(CREDENTIAL, { prompt: 'Desbloquea' });
    await storage.writeCredential(CREDENTIAL, { prompt: 'Desbloquea' });
    await storage.writeCredential(CREDENTIAL, { prompt: 'Desbloquea' });

    const writes = credentialWrites();
    expect(writes).toHaveLength(3);
    // For each write: the key it lands on was emptied AFTER the previous write to
    // that same key and BEFORE this one. That is exactly «this is an Add», and it
    // holds whether the emptying came from the alternation or from the belt.
    for (const [index, write] of writes.entries()) {
      const previous = writes
        .slice(0, index)
        .filter((earlier) => earlier.key === write.key)
        .at(-1);
      const emptied = deletesOf(write.key).filter(
        (order) => order < write.order && order > (previous?.order ?? 0),
      );
      expect(emptied.length).toBeGreaterThanOrEqual(1);
    }
    // The alternation itself, said once: three writes over two aliases, and no two
    // in a row on the same one.
    expect(writes.map((write) => write.key)).toEqual([KEY, KEY_B, KEY]);
  });

  it('asks for NO face at all while it writes, which is the prompt count of a rotation', async () => {
    // The assertion the owner's loop bought (build 8, `8862bb0`) and wave 82e had
    // to keep: a rotation happens every five minutes of use, so a single face per
    // rotation would be unusable. A guarded ADD never prompts on iOS and a guarded
    // UPDATE always does, so «no write lands on an occupied key» IS «no face».
    const storage = load({ dev: false, os: 'ios' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);
    await storage.writeCredential(CREDENTIAL, { prompt: 'Desbloquea' });
    jest.clearAllMocks();
    readLog.length = 0;

    // Five rotations, i.e. twenty-five minutes of a checklist in the field.
    for (let n = 1; n <= 5; n += 1) {
      await storage.writeCredential(
        { ...CREDENTIAL, refreshToken: `aer_${n}`, expiresAt: 1_000 + n },
        { prompt: 'Desbloquea' },
      );
    }

    // Not one read of a guarded item, so not one face — a write never reads.
    expect(facesAskedFor()).toEqual([]);
    // And not one write onto an occupied key, so not one `SecItemUpdate`.
    for (const write of credentialWrites()) {
      const deletedBefore = deletesOf(write.key).filter((order) => order < write.order);
      expect(deletedBefore.length).toBeGreaterThanOrEqual(1);
    }
  });

  it('REMEMBERS which way it stored it, in a sibling item written unguarded', async () => {
    const storage = load({ dev: false, os: 'ios' });

    await storage.writeCredential(CREDENTIAL);

    expect(keychain.get(GUARD_KEY)).toBe('biometric');
    // Unguarded on purpose: if the flag itself needed a face, finding out
    // whether a prompt is coming would raise one.
    expect(mockSecureStore.setItemAsync).toHaveBeenCalledWith(
      GUARD_KEY,
      'biometric',
      expect.not.objectContaining({ requireAuthentication: true }),
    );
  });

  it('reads it back saying HOW it is held, so a screen can say it', async () => {
    const storage = load({ dev: false, os: 'ios' });
    await storage.writeCredential(CREDENTIAL);

    expect(await storage.readCredential('Desbloquea')).toEqual({
      outcome: 'found',
      credential: AS_READ_BACK,
      guard: 'biometric',
      chosen: true,
    });
  });

  it('falls back to an unguarded write when the OS refuses, and SAYS so', async () => {
    // The measured case: in Expo Go there is no `NSFaceIDUsageDescription`, so
    // the guarded write raises. Without this fallback, linking there would not
    // fail with a message — it would reject inside `link()` and paint red.
    const storage = load({ dev: false, os: 'ios' });
    nextGuardedWrite.fail = new Error(
      'You must set `NSFaceIDUsageDescription` in your Info.plist file to use the `requireAuthentication` option',
    );

    expect(await storage.writeCredential(CREDENTIAL)).toBe('plain');

    expect(keychain.get(GUARD_KEY)).toBe('plain');
    expect(keychain.get(KEY)).toBe(JSON.stringify(CREDENTIAL));
  });
});

describe('a phone that CANNOT', () => {
  it.each(['ios', 'android'] as const)(
    'stores it unguarded and still THIS DEVICE ONLY (%s)',
    async (os) => {
      const storage = load({ dev: false, os });

      expect(await storage.writeCredential(CREDENTIAL)).toBe('plain');

      expect(mockSecureStore.setItemAsync).toHaveBeenCalledWith(KEY, JSON.stringify(CREDENTIAL), {
        keychainAccessible: mockSecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
      });
      expect(keychain.get(GUARD_KEY)).toBe('plain');
    },
  );

  it('never asks the OS for a guarded write at all', async () => {
    const storage = load({ dev: false, os: 'ios' });

    await storage.writeCredential(CREDENTIAL);

    for (const call of mockSecureStore.setItemAsync.mock.calls) {
      expect(call[2]).not.toHaveProperty('requireAuthentication', true);
    }
  });
});

describe('the preference, which IS the sibling item', () => {
  it('defaults to ON where the handset can and OFF where it cannot', async () => {
    const able = load({ dev: false, os: 'ios' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);
    expect(await able.credentialGuardPreference()).toBe(true);

    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(false);
    expect(await able.credentialGuardPreference()).toBe(false);
  });

  it('is rewritten in BOTH directions, because that is the only way to flip it', async () => {
    const storage = load({ dev: false, os: 'ios' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);

    expect(await storage.writeCredential(CREDENTIAL, { biometric: true })).toBe('biometric');
    expect(await storage.credentialGuardPreference()).toBe(true);

    // Turning it OFF is a rewrite of the item without `requireAuthentication`:
    // the flag is a property of the keychain entry and not of the read.
    expect(await storage.writeCredential(CREDENTIAL, { biometric: false })).toBe('plain');
    expect(await storage.credentialGuardPreference()).toBe(false);
    // The last credential write, whichever alias it landed on: since 82e that is
    // the module's business, and naming a key here would pin the alternation
    // instead of the property (that turning the lock off REWRITES the item
    // unguarded).
    expect(credentialWrites().at(-1)?.guarded).toBe(false);

    // And back on again.
    expect(await storage.writeCredential(CREDENTIAL, { biometric: true })).toBe('biometric');
    expect(await storage.credentialGuardPreference()).toBe(true);
  });

  it('reports a credential with NO sibling item as unguarded and NOT chosen', async () => {
    // A phone linked by a build older than A5. The credential really is
    // unguarded, and `chosen: false` is what lets the provider offer to fix it
    // once instead of every cold start.
    const storage = load({ dev: false, os: 'ios' });
    keychain.set(KEY, JSON.stringify(CREDENTIAL));

    expect(await storage.readCredential()).toEqual({
      outcome: 'found',
      credential: AS_READ_BACK,
      guard: 'plain',
      chosen: false,
    });
  });
});

describe('when the OS will not hand it over', () => {
  it('answers LOCKED and CLEARS NOTHING — a cancelled prompt is not a verdict', async () => {
    const storage = load({ dev: false, os: 'ios' });
    keychain.set(KEY, JSON.stringify(CREDENTIAL));
    keychain.set(GUARD_KEY, 'biometric');
    nextRead.fail = new Error('User canceled the operation.');

    expect(await storage.readCredential()).toEqual({ outcome: 'locked', reason: 'refused' });

    // The whole of §2.13 in one assertion.
    expect(mockSecureStore.deleteItemAsync).not.toHaveBeenCalled();
    expect(keychain.get(KEY)).toBe(JSON.stringify(CREDENTIAL));
  });

  it.each([
    'User canceled the authentication. Cancel',
    'Could not Authenticate the user: Timeout. Too many attempts',
    'Authentication failed. Provided passphrase/PIN is incorrect',
  ])('reads a retryable refusal as `refused` (%s)', async (message) => {
    const storage = load({ dev: false, os: 'android' });
    keychain.set(KEY, JSON.stringify(CREDENTIAL));
    nextRead.fail = new Error(message);

    expect(await storage.readCredential()).toEqual({ outcome: 'locked', reason: 'refused' });
  });

  it.each([
    'You must set `NSFaceIDUsageDescription` in your Info.plist file to use the `requireAuthentication` option',
    'Could not Authenticate the user: No biometrics are currently enrolled',
    'Could not Authenticate the user: No hardware available for biometric authentication. Use expo-local-authentication',
    'Could not Authenticate the user: Lockout permanent. Too many attempts',
  ])('reads «no auth available» as `unavailable`, so the screen says so (%s)', async (message) => {
    const storage = load({ dev: false, os: 'ios' });
    keychain.set(KEY, JSON.stringify(CREDENTIAL));
    nextRead.fail = new Error(message);

    expect(await storage.readCredential()).toEqual({ outcome: 'locked', reason: 'unavailable' });
    expect(mockSecureStore.deleteItemAsync).not.toHaveBeenCalled();
  });
});

describe('a phone, unchanged by A4', () => {
  it('goes to the keychain in development too', async () => {
    const storage = load({ dev: true, os: 'ios' });

    await storage.writeCredential(CREDENTIAL);
    await storage.clearCredential();

    expect(mockSecureStore.setItemAsync).toHaveBeenCalled();
    expect(whatTheBrowserKept()).not.toContain(CREDENTIAL.token);
  });

  it('clears BOTH items, so a flag never outlives its credential', async () => {
    const storage = load({ dev: false, os: 'ios' });
    mockSecureStore.canUseBiometricAuthentication.mockReturnValue(true);
    await storage.writeCredential(CREDENTIAL);

    await storage.clearCredential();

    expect(mockSecureStore.deleteItemAsync).toHaveBeenCalledWith(KEY);
    expect(mockSecureStore.deleteItemAsync).toHaveBeenCalledWith(GUARD_KEY);
    expect(keychain.size).toBe(0);
  });

  it('treats an unreadable value as gone rather than throwing', async () => {
    // Unchanged behaviour: throwing would leave the app on the splash with no
    // way out but reinstalling.
    const storage = load({ dev: false, os: 'ios' });
    keychain.set(KEY, '{no es json');

    expect(await storage.readCredential()).toEqual({ outcome: 'none' });
  });
});

describe('what the screen has to say', () => {
  it('warns on a production web build', () => {
    const storage = load({ dev: false, os: 'web' });
    expect(storage.webCredentialIsRemembered()).toBe(false);
    expect(storage.webCredentialShouldWarn()).toBe(true);
  });

  it('says nothing where there is nothing to say', () => {
    // A notice about a case that does not apply is noise, and on a phone it
    // would be a lie: the keychain does remember.
    expect(load({ dev: true, os: 'web' }).webCredentialShouldWarn()).toBe(false);
    expect(load({ dev: false, os: 'ios' }).webCredentialShouldWarn()).toBe(false);
    expect(load({ dev: true, os: 'android' }).webCredentialShouldWarn()).toBe(false);
  });
});
