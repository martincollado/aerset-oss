// SPDX-License-Identifier: AGPL-3.0-or-later
import { router } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { Pressable, View } from 'react-native';
import { useNoticeCount } from '@/notices/count';
import { phoneRoute } from '@/notices/feed';
import {
  configurePushHandler,
  enablePush,
  onPushReceived,
  onPushTapped,
  payloadOf,
} from '@/notices/push';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { Notice } from '@/ui';

/**
 * Everything the app does about a push that is not a screen: keep the
 * registration fresh, show a banner when one arrives while the app is open, and
 * follow one that is tapped.
 *
 * It renders in the root layout, above the navigator, so all three work wherever
 * somebody is. It paints nothing at all unless a notice has just arrived.
 *
 * ## The banner is OURS and not the system's
 *
 * `configurePushHandler` tells the OS not to draw its own while the app is in the
 * foreground, and the reason is that the ordinary case is somebody LOOKING at the
 * screen the notice is about: the system's banner would cover the thing it is
 * announcing, in a typeface that is not this product's. So a `Notice` of the kit
 * appears at the top instead, it can be tapped, and it goes away on its own.
 *
 * **What it shows is the notification's own title, which came from the API**, and
 * that is not a hole in the rule the push channel is built on: the title Expo
 * delivered is the CLASS's sentence («hay un archivo del libro de vuelo listo»),
 * composed by `jobs/notice_push.py` out of the mail catalogue. Nothing a person
 * typed ever reaches it.
 *
 * ## Registering: on link, and quietly on every start
 *
 * The «ask» is spent on the moment somebody has just linked this phone to a
 * studio, which is the one time the question explains itself. Afterwards a start
 * registers only if permission is already granted — iOS shows that dialogue once
 * ever, and an app that spends it on a launch nobody was reading has thrown it
 * away. `push.ts::enablePush` is where both halves are written down.
 */

/** How long the in-app banner stays. Long enough to read a line and tap it. */
const BANNER_MS = 6000;

type Arrived = { title: string; href: string | null };

export function PushGate() {
  const { client, state } = useSession();
  const count = useNoticeCount();
  const { space } = useTheme();
  const [arrived, setArrived] = useState<Arrived | null>(null);
  const linked = state.status === 'linked';
  // The credential itself and not just «linked»: re-linking to another studio has
  // to register again, because the row hangs off the credential (migration 0118).
  const credential = state.status === 'linked' ? state.tokenId : null;

  useEffect(() => {
    configurePushHandler();
  }, []);

  /**
   * Whether a credential has already been seen in this run of the app.
   *
   * It is what tells a COLD START from a LINK, and the two get different answers:
   * a start that finds a stored credential must not open a dialogue nobody asked
   * for (iOS grants that dialogue once, ever), while a credential appearing while
   * the app is running can only be somebody who has just scanned a code — the one
   * moment the question «may we tell you when something happens» explains itself.
   *
   * A ref and not state: changing it must not repaint anything.
   */
  const seen = useRef(false);

  // `credential` is a TRIGGER and not an input. The registration hangs off the
  // `extension_tokens` row (migration 0118), so a phone re-linked to another
  // studio has to register again — and the effect reads the credential from the
  // API's side of the cable, never from this variable. Dropping it would leave the
  // second studio unreachable.
  // biome-ignore lint/correctness/useExhaustiveDependencies: see just above.
  useEffect(() => {
    if (!linked) return;
    const ask = seen.current;
    seen.current = true;
    void enablePush(client, { ask });
  }, [client, linked, credential]);

  useEffect(() => {
    if (!linked) return;
    const received = onPushReceived((notification) => {
      const payload = payloadOf(notification.request.content.data);
      setArrived({
        title: notification.request.content.title ?? '',
        href: payload.href ?? null,
      });
      // The badge is now wrong by one, and this is the cheapest moment to know it.
      count?.refresh();
    });
    const tapped = onPushTapped((response) => {
      const payload = payloadOf(response.notification.request.content.data);
      const route = phoneRoute(payload.href);
      // A notice this app has a screen for goes straight there; anything else lands
      // on the list, which is where the sentence «esto vive en el estudio» is. What
      // is never done is nothing: a push that opens the app and shows the screen
      // somebody happened to leave it on is a push that lied.
      router.push((route ?? '/notices') as never);
      setArrived(null);
    });
    return () => {
      received.remove();
      tapped.remove();
    };
  }, [linked, count]);

  useEffect(() => {
    if (!arrived) return;
    const timer = setTimeout(() => setArrived(null), BANNER_MS);
    return () => clearTimeout(timer);
  }, [arrived]);

  if (!arrived) return null;

  return (
    <View
      // Pinned over whatever is on screen, below the status bar. `pointerEvents`
      // is the default on the band itself so the `Notice`'s action is tappable,
      // and the band is only as tall as its content, so nothing underneath is
      // captured.
      style={{
        position: 'absolute',
        top: 0,
        left: 0,
        right: 0,
        zIndex: 10,
        paddingHorizontal: space.lg,
        paddingTop: space.xxl,
      }}
    >
      {/* The whole band is the target, which is what a banner IS: a `Notice` has
          no `onPress` of its own (the kit is frozen) and adding a button inside
          would make the tappable thing smaller than the thing being tapped. */}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={arrived.title}
        onPress={() => {
          const route = phoneRoute(arrived.href);
          router.push((route ?? '/notices') as never);
          setArrived(null);
        }}
      >
        <Notice tone="info" title={arrived.title} />
      </Pressable>
    </View>
  );
}
