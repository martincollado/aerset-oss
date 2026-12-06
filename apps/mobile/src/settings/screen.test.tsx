// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { Alert } from 'react-native';
import { es } from '@/i18n/es';
import { FONT } from '@/theme/tokens';
import SettingsScreen from '../../app/(app)/settings';

/**
 * Ajustes, driven — and the one thing it is really about is the confirmation.
 *
 * Unlinking is the only irreversible act this app has: it revokes the studio's
 * credential. So what is pinned here is not that a button exists but that
 * `DELETE /v1/extension-tokens/{id}` is reached ONLY through a decision, and
 * that the two ways out of that decision weigh the same — the AEPD rule of
 * `DESIGN.md`, which a dialogue with a bold «Cancelar» and a red «Borrar» does
 * not honour, however many buttons it has.
 */
const mockUnlink = jest.fn();
const mockReplace = jest.fn();
/** Where the rows of `// 03` send somebody. «Usuarios bloqueados» is one of them. */
const mockPush = jest.fn();
/** Carril A5: what the phone CAN do, and the one verb that flips the lock. */
const mockSetGuard = jest.fn(async (_on: boolean) => undefined);
const mockSession: Record<string, unknown> = {
  copy: es,
  locale: 'es',
  baseUrl: 'http://192.0.2.182:8010',
  client: {
    // Ajustes asks for the push registration on focus (#263). Answering «no
    // registrada» is the ordinary state of a phone that has not been asked yet.
    GET: async () => ({ data: { registered: false, notices_by_push: true } }),
    POST: async () => ({}),
    PATCH: async () => ({}),
    DELETE: async () => ({}),
  },
  queueStorage: { read: async () => null, write: async () => undefined },
  link: jest.fn(),
  unlink: () => mockUnlink(),
  canGuard: true,
  setGuard: (on: boolean) => mockSetGuard(on),
};

jest.mock('expo-router', () => ({
  // no navigator here: the header draws no way back (src/nav/back.ts)
  useSegments: () => [],
  useRouter: () => ({
    replace: (...args: unknown[]) => mockReplace(...args),
    push: (...args: unknown[]) => mockPush(...args),
  }),
  // `useFocusEffect` since issue #263: Ajustes re-reads the state of «Avisos en
  // este teléfono» on focus, because somebody who goes to the phone's own
  // settings to allow notifications comes back to THIS screen. The double runs it
  // once, like a real focus.
  useFocusEffect: (effect: () => void) => {
    const { useEffect } = require('react');
    useEffect(effect, [effect]);
  },
}));

/**
 * The push row's two sides. `expo-notifications` and `expo-device` import fine
 * under `jest-expo` but answer nothing useful in Node, so the OS's half is faked
 * and the API's comes from the client double below: what the row is FOR is that
 * the five states are told apart, and `push-state.test.ts` is where that is pinned
 * without a component at all.
 */
jest.mock('expo-device', () => ({ isDevice: false }));
jest.mock('expo-notifications', () => ({
  setNotificationHandler: jest.fn(),
  getPermissionsAsync: jest.fn(async () => ({ granted: false, canAskAgain: true })),
  requestPermissionsAsync: jest.fn(async () => ({ granted: false, canAskAgain: true })),
  getExpoPushTokenAsync: jest.fn(async () => ({ data: '' })),
  addNotificationReceivedListener: jest.fn(() => ({ remove: jest.fn() })),
  addNotificationResponseReceivedListener: jest.fn(() => ({ remove: jest.fn() })),
}));
jest.mock('@/session/SessionProvider', () => ({ useSession: () => mockSession }));

/**
 * The recorder's native half is doubled at ITS boundary: what Ajustes is asked
 * here is only whether a route recording is half done on the phone, and that
 * unlinking stops the radio WITHOUT forgetting the recording.
 */
const mockStoredWalk = jest.fn(async (): Promise<unknown> => null);
const mockEndUpdates = jest.fn(async () => undefined);
const mockForgetWalk = jest.fn(async () => undefined);
jest.mock('@/spots/recorder/session', () => ({
  storedWalk: () => mockStoredWalk(),
  endUpdates: () => mockEndUpdates(),
  forgetWalk: () => mockForgetWalk(),
}));

function linked(over: Record<string, unknown> = {}) {
  mockSession.state = {
    status: 'linked',
    token: 'aex_x',
    tokenId: 'tok-1',
    studio: 'Cierzo Films — Producción Aérea del Cantábrico',
    role: 'owner',
    // A5: how this phone HOLDS the credential. A handset linked by a build
    // older than the lock reports `plain`, which is the truth about it.
    guard: 'biometric',
    ...over,
  };
}

/** The last set of buttons `Alert.alert` was handed. */
function buttons(): { text: string; style?: string; onPress?: () => void }[] {
  const spy = Alert.alert as unknown as jest.Mock;
  return spy.mock.calls.at(-1)?.[2] ?? [];
}

describe('ajustes', () => {
  beforeEach(() => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => undefined);
    mockUnlink.mockReset();
    mockReplace.mockReset();
    mockPush.mockReset();
    mockSetGuard.mockClear();
    mockStoredWalk.mockReset();
    mockStoredWalk.mockResolvedValue(null);
    mockEndUpdates.mockClear();
    mockForgetWalk.mockClear();
    mockSession.canGuard = true;
    mockUnlink.mockResolvedValue({ revoked: true });
    linked();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('says the studio, the role in the studio’s own word, and this build', async () => {
    await render(<SettingsScreen />);
    // Twice: the crumb, where it is truncated on screen, and the row, which is
    // the one place the whole of it is legible. The row's is PROSE — a studio's
    // name is not a figure an operator transcribes.
    const names = screen.getAllByText('Cierzo Films — Producción Aérea del Cantábrico');
    expect(names).toHaveLength(2);
    expect(names.at(-1)).toHaveStyle({ fontFamily: FONT.text });
    expect(screen.getByText('Titular')).toBeTruthy();
    expect(screen.getByText('http://192.0.2.182:8010')).toBeTruthy();
    expect(screen.getByText('tok-1')).toBeTruthy();
    expect(screen.getByText(/VERSI/i)).toBeTruthy();
  });

  it('says WHOSE this credential is, from the same address as the «Servidor» row', async () => {
    // Wave 76a. Two builds of this app point at two backends (`eas.json`), and
    // the keychain now keeps one credential per host — so a build that switches
    // has to explain itself HERE instead of looking as if it had forgotten the
    // phone, which is precisely what «cada vez que actualizo la app me pide
    // enlazar otra vez» felt like.
    await render(<SettingsScreen />);
    expect(screen.getByText('Credencial de')).toBeTruthy();
    // The HOST of the address printed two rows above, derived from it rather
    // than read a second time, so the two can never contradict each other.
    expect(screen.getByText('192.0.2.182-8010')).toBeTruthy();
    expect(screen.getByText(/Cada servidor guarda su propia credencial/)).toBeTruthy();
  });

  it('says none of that with no credential to say it about', async () => {
    // A line about which server this phone's credential belongs to, printed on a
    // phone that holds none, is an answer to a question nobody asked.
    mockSession.state = { status: 'anonymous' };
    await render(<SettingsScreen />);
    expect(screen.queryByText('Credencial de')).toBeNull();
  });

  it('shows a role it does not know as the raw code instead of guessing', async () => {
    linked({ role: 'viewer' });
    await render(<SettingsScreen />);
    expect(screen.getByText('viewer')).toBeTruthy();
    expect(screen.queryByText('Titular')).toBeNull();
  });

  it('says out loud that a phone with no credential id cannot revoke itself', async () => {
    linked({ tokenId: null });
    await render(<SettingsScreen />);
    expect(screen.getByText(es.settings.credentialNone)).toBeTruthy();
  });

  it('opens «Usuarios bloqueados» at the ROOT address, not inside the tab group', async () => {
    // App Review guideline 1.2, wave 76b. The address matters as much as the row:
    // `app/(app)/` is a `Tabs` navigator whose bar is drawn from `state.routes`,
    // so the screen lives at `app/blocked.tsx` and a push to `/blocked` is what
    // reaches it. A `/settings/blocked` here would be a sixth tab with no icon.
    await render(<SettingsScreen />);
    fireEvent.press(screen.getByText(es.settings.blocked));
    expect(mockPush).toHaveBeenCalledWith('/blocked');
  });

  it('revokes NOTHING on the press: the button only asks', async () => {
    await render(<SettingsScreen />);
    fireEvent.press(screen.getByText(es.settings.unlink));
    expect(Alert.alert).toHaveBeenCalledTimes(1);
    expect(mockUnlink).not.toHaveBeenCalled();
  });

  it('weighs the two ways out the same (AEPD), and neither is «cancelar»', async () => {
    await render(<SettingsScreen />);
    fireEvent.press(screen.getByText(es.settings.unlink));
    const pair = buttons();
    expect(pair.map((each) => each.text)).toEqual([
      es.settings.confirmKeep,
      es.settings.confirmUnlink,
    ]);
    // `cancel` renders bold on iOS and `destructive` renders red: either one
    // turns a decision into a default plus an exception.
    expect(pair.every((each) => each.style === 'default')).toBe(true);
    // And each names its own action, so neither reads as «the way out».
    expect(pair.every((each) => /desenlazar/i.test(each.text))).toBe(true);
  });

  it('revokes on the CONFIRM, and only then, and leaves for the link screen', async () => {
    await render(<SettingsScreen />);
    fireEvent.press(screen.getByText(es.settings.unlink));
    buttons()[0]?.onPress?.();
    expect(mockUnlink).not.toHaveBeenCalled();

    buttons()[1]?.onPress?.();
    await waitFor(() => expect(mockUnlink).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/link'));
  });

  it('says nothing about a recording when there is none half done', async () => {
    await render(<SettingsScreen />);
    fireEvent.press(screen.getByText(es.settings.unlink));
    const body = (Alert.alert as unknown as jest.Mock).mock.calls.at(-1)?.[1];
    expect(body).toBe(es.settings.confirmBody);
  });

  it('SAYS, in the confirmation, that a half-done recording stays on the phone', async () => {
    mockStoredWalk.mockResolvedValue({ spotSlug: 'mirador-de-liencres' });
    await render(<SettingsScreen />);
    await waitFor(() => expect(mockStoredWalk).toHaveBeenCalled());
    // The read is async; the press must come after it has landed.
    await waitFor(() => {
      fireEvent.press(screen.getByText(es.settings.unlink));
      const body = (Alert.alert as unknown as jest.Mock).mock.calls.at(-1)?.[1];
      expect(body).toBe(`${es.settings.confirmBody}\n\n${es.settings.confirmWalk}`);
    });
  });

  it('stops the radio on unlink and does NOT throw the recording away', async () => {
    mockStoredWalk.mockResolvedValue({ spotSlug: 'mirador-de-liencres' });
    await render(<SettingsScreen />);
    fireEvent.press(screen.getByText(es.settings.unlink));
    buttons()[1]?.onPress?.();
    await waitFor(() => expect(mockUnlink).toHaveBeenCalledTimes(1));
    expect(mockEndUpdates).toHaveBeenCalledTimes(1);
    // The walk is stamped with its account and only that account resumes it, so
    // unlinking to link the same account again costs nobody their walk.
    expect(mockForgetWalk).not.toHaveBeenCalled();
  });

  it('says the credential is still alive when the studio could not be reached', async () => {
    // The phone is wiped either way; what changes is what the screen says.
    mockUnlink.mockResolvedValue({ revoked: false });
    await render(<SettingsScreen />);
    fireEvent.press(screen.getByText(es.settings.unlink));
    buttons()[1]?.onPress?.();
    await waitFor(() => expect(screen.getByText(es.settings.unlinkLocalOnly)).toBeTruthy());
    expect(mockReplace).not.toHaveBeenCalled();
  });

  /**
   * «Pedir Face ID al abrir» — carril **A5** of `docs/decisiones/acceso-movil-dossier.md`,
   * decided by the owner on 2026-09-11.
   *
   * The four states of that row are pinned without a renderer in
   * `src/auth/guard.test.ts`; what is pinned HERE is the half only the screen can
   * answer: that the row is drawn, that it says which of the two is TRUE of this
   * handset, and that pressing it asks the provider to rewrite the keychain entry
   * — which is the only way `requireAuthentication` can be flipped.
   */
  describe('la biometría delante de la credencial', () => {
    it('dice que está activada y ofrece apagarla', async () => {
      await render(<SettingsScreen />);

      expect(screen.getByText(es.guard.askIos)).toBeTruthy();
      expect(screen.getByText(es.guard.on)).toBeTruthy();
      expect(screen.getByRole('button', { name: es.guard.turnOff })).toBeTruthy();
    });

    it('dice que está apagada cuando la credencial está guardada sin ella', async () => {
      linked({ guard: 'plain' });
      await render(<SettingsScreen />);

      expect(screen.getByText(es.guard.off)).toBeTruthy();
      expect(screen.getByRole('button', { name: es.guard.turnOn })).toBeTruthy();
    });

    it('apagarla REESCRIBE la credencial, que es la única forma de quitar el flag', async () => {
      await render(<SettingsScreen />);
      fireEvent.press(screen.getByText(es.guard.turnOff));

      await waitFor(() => expect(mockSetGuard).toHaveBeenCalledWith(false));
    });

    it('encenderla la reescribe igual, en la dirección contraria', async () => {
      linked({ guard: 'plain' });
      await render(<SettingsScreen />);
      fireEvent.press(screen.getByText(es.guard.turnOn));

      await waitFor(() => expect(mockSetGuard).toHaveBeenCalledWith(true));
    });

    it('en un teléfono que no puede, se pinta DESHABILITADA y con el motivo', async () => {
      // «¿mi credencial está detrás de Face ID?» merece respuesta, y «no, y por
      // esto» es una. Un botón que no puede funcionar es lo que esta familia de
      // decisiones existe para evitar.
      mockSession.canGuard = false;
      await render(<SettingsScreen />);

      expect(screen.getByText(es.guard.unavailable)).toBeTruthy();
      expect(screen.getByText(es.guard.unavailableBody)).toBeTruthy();
      expect(screen.queryByRole('button', { name: es.guard.turnOn })).toBeNull();
      expect(screen.queryByRole('button', { name: es.guard.turnOff })).toBeNull();
    });

    it('no promete nada sobre lo que la biometría NO protege', async () => {
      // El teléfono desbloqueado con la app abierta sigue siendo el estudio: la
      // frase explica qué compra y no afirma que cierre nada más.
      await render(<SettingsScreen />);

      expect(screen.getByText(es.guard.explained)).toBeTruthy();
    });
  });
});
