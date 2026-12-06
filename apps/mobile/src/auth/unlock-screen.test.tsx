// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { es } from '@/i18n/es';
import { UnlockScreen } from './UnlockScreen';

/**
 * «DESBLOQUEAR», rendered — carril **A5** of the access dossier.
 *
 * The seam here is the SESSION and not `@/api/client`, which is the difference
 * with `link-screen.test.tsx`: this screen never talks to the studio. What it is
 * about is the state the provider is in and the one way out of it, so a fake
 * session is the honest double — and `src/session/cold-start.test.tsx` is where
 * the state itself is measured against a real keychain refusal.
 */

const mockReplace = jest.fn();
const mockUnlock = jest.fn(async () => undefined);
const mockSession: Record<string, unknown> = {
  copy: es,
  locale: 'es',
  state: { status: 'locked', reason: 'refused' },
  unlock: () => mockUnlock(),
};

jest.mock('expo-router', () => ({
  // no navigator here: the header draws no way back (src/nav/back.ts)
  useSegments: () => [],
  useRouter: () => ({ replace: (...args: unknown[]) => mockReplace(...args) }),
}));
jest.mock('@/session/SessionProvider', () => ({ useSession: () => mockSession }));

const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

/** `await`ed on purpose: RNTL 14 populates `screen` on a concurrent root. */
async function paint(node: ReactNode) {
  return render(<SafeAreaProvider initialMetrics={METRICS}>{node}</SafeAreaProvider>);
}

beforeEach(() => {
  mockReplace.mockReset();
  mockUnlock.mockClear();
  mockSession.state = { status: 'locked', reason: 'refused' };
});

describe('a phone whose prompt was REFUSED', () => {
  it('says nothing was lost, and offers exactly one thing to press', async () => {
    await paint(<UnlockScreen />);

    expect(screen.getByText(es.guard.lockedTitle)).toBeTruthy();
    expect(screen.getByText(/No se ha borrado nada/)).toBeTruthy();
    expect(screen.getByRole('button', { name: es.guard.retry })).toBeTruthy();
    // A second door here would invite burning a credential over a mistyped code.
    expect(screen.queryByRole('button', { name: es.guard.relink })).toBeNull();
  });

  it('does NOT send anybody to link again, because there is nothing to link', async () => {
    // `/link` asks somebody to go and mint a credential on a computer, over a
    // lock that a second press opens. That is the failure §2.13 exists to stop.
    await paint(<UnlockScreen />);

    expect(mockReplace).not.toHaveBeenCalled();
  });

  it('asks the OS again when «Desbloquear» is pressed', async () => {
    await paint(<UnlockScreen />);

    await userEvent.press(screen.getByRole('button', { name: es.guard.retry }));

    expect(mockUnlock).toHaveBeenCalledTimes(1);
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it('announces the wait instead of leaving the button looking dead', async () => {
    // The OS dialogue is modal and takes as long as a person takes, so the
    // button has to say something is happening — and it must not be pressable
    // twice, which on iOS would be a second `SecItemCopyMatching` in flight.
    // Held in a box and not in a plain `let`: TypeScript narrows a `let` written
    // only inside a callback to `never` at the call site, which is a true
    // observation about the analysis and a false one about the test.
    const held: { release: (() => void) | null } = { release: null };
    mockUnlock.mockImplementationOnce(
      () =>
        new Promise<undefined>((resolve) => {
          held.release = () => resolve(undefined);
        }),
    );
    await paint(<UnlockScreen />);

    await userEvent.press(screen.getByRole('button', { name: es.guard.retry }));

    // `StudioButton` swaps the label for a spinner while busy, so what is
    // observable is the accessibility state the kit publishes — the label is
    // still handed over for the frame before and after.
    const button = screen.getByRole('button');
    expect(button.props.accessibilityState).toMatchObject({ busy: true, disabled: true });
    expect(mockUnlock).toHaveBeenCalledTimes(1);
    held.release?.();
  });
});

describe('a phone that can no longer authenticate at all', () => {
  beforeEach(() => {
    mockSession.state = { status: 'locked', reason: 'unavailable' };
  });

  it('says so, and opens the second door — retrying cannot work here', async () => {
    await paint(<UnlockScreen />);

    expect(screen.getByText(es.guard.unavailableTitle)).toBeTruthy();
    expect(screen.getByRole('button', { name: es.guard.relink })).toBeTruthy();
    // The retry stays: telling a refusal from «no auth available» is a guess
    // about the OS's wording, so the cheap way out is never taken away.
    expect(screen.getByRole('button', { name: es.guard.retry })).toBeTruthy();
  });

  it('says the old credential stays alive until somebody revokes it', async () => {
    await paint(<UnlockScreen />);

    expect(screen.getByText(/la anterior sigue viva hasta que la revoques/)).toBeTruthy();
  });

  it('goes to the link screen only when that second door is pressed', async () => {
    await paint(<UnlockScreen />);

    await userEvent.press(screen.getByRole('button', { name: es.guard.relink }));

    expect(mockReplace).toHaveBeenCalledWith('/link');
  });
});
