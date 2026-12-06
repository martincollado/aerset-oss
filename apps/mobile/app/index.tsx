// SPDX-License-Identifier: AGPL-3.0-or-later
import { Redirect } from 'expo-router';
import { UnlockScreen } from '@/auth/UnlockScreen';
import { useSession } from '@/session/SessionProvider';
import { Loading } from '@/ui';

/**
 * The only fork in the app: is there a live credential or not.
 *
 * It waits for the check rather than guessing — a phone that painted the logbook
 * and then bounced to the link screen half a second later reads as a crash.
 *
 * **The label is «comprobando la credencial» and not «cargando», and that is the
 * whole point of `Loading` taking one.** This wait is a round trip to
 * `GET /v1/tenant` on every cold start (`SessionProvider` checks the stored
 * credential instead of trusting it), so on a bad line it is the longest wait in
 * the app — and its two possible endings are the logbook and a screen asking to
 * link again. A spinner says something is happening; this says what.
 *
 * ## The THIRD ending, since carril A5: the credential is there and locked
 *
 * A cancelled Face ID prompt is not an answer about the credential (dossier
 * §2.13), so it may not send anybody to `/link` — that screen asks somebody to
 * go and mint a new credential on a computer, over a lock that a second press
 * opens. `UnlockScreen` paints that state, and it brings its OWN `Screen`, which
 * is what keeps this file's exemption in `src/ui/safe-area.test.ts` true: the
 * fork still paints no frame of its own, it just has one more branch.
 */
export default function Index() {
  const { state, copy } = useSession();
  if (state.status === 'loading') return <Loading label={copy.link.checking} />;
  if (state.status === 'locked') return <UnlockScreen />;
  return <Redirect href={state.status === 'linked' ? '/(app)/flights' : '/link'} />;
}
