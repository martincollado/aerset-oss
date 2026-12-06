// SPDX-License-Identifier: AGPL-3.0-or-later
import { useRouter } from 'expo-router';
import { useState } from 'react';
import { Platform } from 'react-native';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { Notice, PageHeader, Screen, StudioButton } from '@/ui';
import { lockNotice } from './guard';

/**
 * «DESBLOQUEAR» — what a cold start paints when the OS would not hand the
 * credential over.
 *
 * Carril **A5** of `docs/decisiones/acceso-movil-dossier.md`.
 *
 * ## The whole point of this screen is that NOTHING has been deleted
 *
 * §2.13 of the dossier: only a 401 or a 403 wipes this phone, and a cancelled
 * prompt is not the studio saying no. So this is not `/link` — the credential is
 * still in the keychain and the way forward is to try again, not to go and mint
 * a new one on a computer that is three hours away.
 *
 * It lives under `src/` and not under `app/` for the reason `src/auth/link-screen.test.tsx`
 * gives about its own subject: everything under `app/` is a ROUTE, and this is a
 * STATE of the app's single fork rather than an address somebody can reach. It
 * brings its own `Screen`, so `app/index.tsx` — which is exempt from the frame
 * rule precisely because it paints no frame of its own — keeps painting none.
 *
 * ## One primary action, and a second door only where retrying cannot work
 *
 * `refused` (cancelled, failed, timed out, locked out) gets the retry and
 * nothing else: offering a second door beside it invites somebody to burn a
 * credential over a mistyped passcode. `unavailable` — a handset that can no
 * longer authenticate at all — cannot be retried into working, so there the
 * second door is the only door, and it says out loud that the old credential
 * stays alive in the studio until somebody revokes it there.
 */
export function UnlockScreen() {
  const { state, copy, unlock } = useSession();
  const { space } = useTheme();
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  const reason = state.status === 'locked' ? state.reason : 'refused';
  const line = lockNotice(reason, Platform.OS, copy.guard);

  async function retry() {
    setBusy(true);
    await unlock();
    // No `setBusy(false)`: a successful unlock replaces this screen, and a
    // refused one comes back through `locked` and re-renders it from scratch.
    // Clearing the flag here would flash the button between the two.
  }

  return (
    <Screen edges={['top', 'bottom']}>
      <PageHeader kicker={line.kicker} title={line.title} />
      {/* `warn` and not `bad`: `destructive` in this system means «this stops
          you flying», and nothing here is broken — the phone is locked and the
          way in is one press away. */}
      <Notice tone="warn" title={line.body} />
      <StudioButton
        label={busy ? copy.guard.unlocking : line.retry}
        variant="default"
        busy={busy}
        onPress={() => void retry()}
      />
      {line.relink ? (
        <StudioButton
          label={line.relink}
          variant="outline"
          onPress={() => router.replace('/link')}
          style={{ marginTop: space.sm }}
        />
      ) : null}
    </Screen>
  );
}
