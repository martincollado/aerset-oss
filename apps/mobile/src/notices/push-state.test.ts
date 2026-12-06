// SPDX-License-Identifier: AGPL-3.0-or-later
import { es } from '@/i18n/es';
import {
  type ExpoEnvironment,
  type PushFacts,
  projectIdOf,
  pushNudge,
  pushRow,
  pushState,
  runsInExpoGo,
} from './push-state';

/**
 * The six states of «Avisos en este teléfono», the ORDER they are decided in —
 * which is the half that matters: telling somebody to press a switch when the OS
 * has already refused would be a screen sending them round a loop — and, since
 * wave 75, the THREE SHAPES of `expo-constants` the three runtimes produce.
 */
const able: PushFacts = {
  device: true,
  expoGo: false,
  project: true,
  permission: 'granted',
  registered: true,
  wanted: true,
};

/** The id `app.json` carries. Written out so a shape below can be wrong on purpose. */
const PROJECT = 'd9b5d0a0-28fa-42ea-bbce-3be0ddcdd7f4';

/**
 * THE THREE HOSTS, as `expo-constants` actually reports them.
 *
 * Each shape is taken from the source in this tree and not invented:
 *
 * - **Expo Go** — `appOwnership: 'expo'` (the ONE field that says so;
 *   `executionEnvironment` is `'storeClient'` here and in a dev client alike).
 *   The manifest is served by `ExpoGoManifestHandlerMiddleware`, which writes
 *   the id into BOTH `extra.eas` and `extra.expoClient.extra.eas` — so the id is
 *   present, and it is still the wrong application to ring.
 * - **a development client** — `appOwnership: null`. The id arrives in
 *   `easConfig` (`manifest2.extra.eas`); `expoConfig` here is the `app.config`
 *   BAKED INTO THE BINARY on an embedded launch, i.e. the tree the client was
 *   compiled from, which is why it is drawn WITHOUT the `eas` block. That is the
 *   exact shape the old gate refused, and the defect wave 75 fixes.
 * - **a store or TestFlight build** — `appOwnership: null`, no served manifest,
 *   so `easConfig` is null and the id comes from the embedded config, which for
 *   a build made after the `eas` block existed does carry it.
 */
const EXPO_GO: ExpoEnvironment = {
  appOwnership: 'expo',
  easConfig: { projectId: PROJECT },
  expoConfig: { extra: { eas: { projectId: PROJECT } } },
};

const DEV_CLIENT: ExpoEnvironment = {
  appOwnership: null,
  easConfig: { projectId: PROJECT },
  expoConfig: { extra: {} },
};

const STORE_BUILD: ExpoEnvironment = {
  appOwnership: null,
  easConfig: null,
  expoConfig: { extra: { eas: { projectId: PROJECT } } },
};

describe('which host is this', () => {
  it('finds the project id in EITHER place, which is where Expo looks', () => {
    // `getExpoPushTokenAsync` resolves `easConfig?.projectId ||
    // expoConfig?.extra?.eas?.projectId`. Reading only the second is what made a
    // development client say «no disponibles en Expo Go» with the id in hand.
    expect(projectIdOf(DEV_CLIENT)).toBe(PROJECT);
    expect(projectIdOf(STORE_BUILD)).toBe(PROJECT);
    expect(projectIdOf(EXPO_GO)).toBe(PROJECT);
  });

  it('answers «no id» only when BOTH places are empty, and never on a blank one', () => {
    expect(projectIdOf({ appOwnership: null, easConfig: null, expoConfig: null })).toBeNull();
    expect(projectIdOf({ easConfig: { projectId: '   ' }, expoConfig: { extra: {} } })).toBeNull();
  });

  it('names Expo Go by what it IS and not by something it lacks', () => {
    // The id is present in all three shapes: if this were decided on the id, the
    // Expo Go sentence would be unreachable and the dev client would get it.
    expect(runsInExpoGo(EXPO_GO)).toBe(true);
    expect(runsInExpoGo(DEV_CLIENT)).toBe(false);
    expect(runsInExpoGo(STORE_BUILD)).toBe(false);
  });

  it('sends the three hosts to the three states the row draws', () => {
    const row = (env: ExpoEnvironment, device = true) =>
      pushState({
        ...able,
        device,
        expoGo: runsInExpoGo(env),
        project: projectIdOf(env) !== null,
        registered: false,
        // A build nobody has been asked about yet, which is what a fresh install
        // IS. Leaving `granted` here would land on `failed` and say the
        // registration broke on a phone that was never asked.
        permission: 'undetermined',
      });

    expect(row(EXPO_GO)).toBe('unavailable');
    // The two that MUST register: the whole point of the wave.
    expect(row(DEV_CLIENT)).toBe('off');
    expect(row(STORE_BUILD)).toBe('off');
    // And a simulator is decided before any of it, whichever host it runs.
    expect(row(DEV_CLIENT, false)).toBe('unsupported');
    expect(row(EXPO_GO, false)).toBe('unsupported');
  });
});

describe('what the row says', () => {
  it('is «on» only when everything is', () => {
    expect(pushState(able)).toBe('on');
    // Granted, wanted, and nothing listening is NOT «off»: see the loop below.
    expect(pushState({ ...able, registered: false })).toBe('failed');
    expect(pushState({ ...able, wanted: false })).toBe('off');
  });

  it('reports the OS’s refusal before anything this screen could change', () => {
    expect(pushState({ ...able, permission: 'denied', registered: false })).toBe('denied');
    // It DOES offer a button, and the button leaves: the OS never asks twice, so
    // its own settings are the only door left. The rule «no button that cannot
    // work» stands — `Linking.openSettings()` works.
    expect(pushRow('denied', es.notices).action).toBe('abrir los ajustes del teléfono');
    expect(pushRow('denied', es.notices).opensSettings).toBe(true);
  });

  it('separates «granted and still not registered» from «off», which was a loop', () => {
    // The state measured on a real phone on 2026-09-21: permission given, nothing
    // listening, switch on. It used to fold into `off`, whose button asks somebody
    // to do the thing they have just done.
    const granted = { ...able, permission: 'granted', registered: false, wanted: true } as const;
    expect(pushState(granted)).toBe('failed');
    expect(pushRow('failed', es.notices).value).toBe('Permitidos, pero sin registrar');
    expect(pushRow('failed', es.notices).value).not.toBe(pushRow('off', es.notices).value);
    expect(pushRow('failed', es.notices).action).toBe('volver a intentarlo');
    // It is NOT the door out of `denied`: this one is fixed inside the app.
    expect(pushRow('failed', es.notices).opensSettings).toBeUndefined();
  });

  it('still calls it «off» when the person turned it off, however granted it is', () => {
    // The discriminator is the PERSON's switch: without it, somebody who said «no
    // pushes» would be told the registration failed.
    expect(pushState({ ...able, permission: 'granted', registered: false, wanted: false })).toBe(
      'off',
    );
    // And an undetermined permission is «off» too: nobody has been asked yet.
    expect(
      pushState({ ...able, permission: 'undetermined', registered: false, wanted: true }),
    ).toBe('off');
  });

  it('reports Expo Go before the project id, so the honest sentence is reachable', () => {
    // Inside Expo Go the id IS there and it is beside the point: the installed
    // application is Expo Go, so a token minted here rings Expo's app.
    expect(pushState({ ...able, expoGo: true, permission: 'denied' })).toBe('unavailable');
    expect(pushRow('unavailable', es.notices).action).toBeNull();
    expect(pushRow('unavailable', es.notices).value).toBe('No disponibles en Expo Go');
  });

  it('separates a build of ours with no id from Expo Go', () => {
    expect(pushState({ ...able, project: false, permission: 'denied' })).toBe('unconfigured');
    expect(pushRow('unconfigured', es.notices).action).toBeNull();
    expect(pushRow('unconfigured', es.notices).value).toBe('Esta compilación no los lleva');
    // The two sentences must not be the same sentence: that was the whole defect.
    expect(pushRow('unconfigured', es.notices).value).not.toBe(
      pushRow('unavailable', es.notices).value,
    );
  });

  it('reports a simulator before everything, because nothing else is true there', () => {
    expect(pushState({ ...able, device: false, expoGo: true, project: false })).toBe('unsupported');
  });
});

describe('the button, when there is one', () => {
  it('offers the opposite of what is happening', () => {
    expect(pushRow('off', es.notices).action).toBe('Encender los avisos');
    expect(pushRow('off', es.notices).on).toBe(false);
    expect(pushRow('on', es.notices).action).toBe('Apagar los avisos');
    expect(pushRow('on', es.notices).on).toBe(true);
  });

  it('offers nothing at all in the three states nobody can act on', () => {
    // `denied` left this list on 2026-09-21: it CAN be acted on, just not here.
    for (const state of ['unsupported', 'unavailable', 'unconfigured'] as const) {
      expect(pushRow(state, es.notices).action).toBeNull();
      expect(pushRow(state, es.notices).on).toBe(false);
    }
  });

  it('explains what a push carries, in both of the states that have one', () => {
    for (const state of ['off', 'on'] as const) {
      expect(pushRow(state, es.notices).explain).toBe(es.notices.pushExplained);
    }
  });
});

describe('the nudge in the bell’s own list', () => {
  it('speaks for the three states somebody can still act on, and for no other', () => {
    for (const state of ['off', 'denied', 'failed'] as const) {
      expect(pushNudge(state, es.notices)).not.toBeNull();
    }
    for (const state of ['on', 'unsupported', 'unavailable', 'unconfigured', null] as const) {
      expect(pushNudge(state, es.notices)).toBeNull();
    }
  });

  it('says a DIFFERENT thing in each of the three, because the fix is different', () => {
    const said = (['off', 'denied', 'failed'] as const).map((s) => pushNudge(s, es.notices)?.title);
    expect(new Set(said).size).toBe(3);
    // The one whose fix is not in this app names the phone's settings.
    expect(pushNudge('denied', es.notices)?.title).toContain('ajustes del sistema');
  });

  it('offers ONE verb, and it is the same one, because all three are fixed on one screen', () => {
    const actions = (['off', 'denied', 'failed'] as const).map(
      (s) => pushNudge(s, es.notices)?.action,
    );
    expect(new Set(actions).size).toBe(1);
  });

  it('never says the bell itself is broken', () => {
    // What the nudge is about is the LOCK SCREEN. The list it sits in keeps
    // working, and every sentence has to say so or it reads as an outage.
    for (const state of ['off', 'denied', 'failed'] as const) {
      expect(pushNudge(state, es.notices)?.title).toMatch(/campana de aquí sigue funcionando/);
    }
  });
});
