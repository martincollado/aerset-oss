// SPDX-License-Identifier: AGPL-3.0-or-later
import { usePathname } from 'expo-router';
import { type ReactNode, useCallback, useEffect, useMemo, useState } from 'react';
import { AppState } from 'react-native';
import { NoticeCountContext } from '@/notices/count';
import { useSession } from '@/session/SessionProvider';

/**
 * Keeps the bell's number up to date, one cheap query at a time.
 *
 * It sits in the root layout, beside the navigator, so the count is read once for
 * the whole app instead of once per screen that draws the header.
 *
 * ## When it reads, and why not `useFocusEffect`
 *
 * Every screen of this app re-reads on focus (`field.tsx` writes down why: a phone
 * does not reload). This cannot use that hook — it lives OUTSIDE the navigator, as
 * a sibling of `<Stack>`, and `useFocusEffect` needs a screen. What it uses instead
 * is the two events that mean the same thing here:
 *
 * - **the path changed**, which is every navigation, including coming back from the
 *   list. `usePathname` reads the router's store rather than a navigator's context,
 *   so it works from up here;
 * - **the app came back to the foreground**, which is the other moment a badge can
 *   be stale — the interesting one for a push, because the notice that woke the
 *   phone was written while the app was closed.
 *
 * And `refresh`, for the screen that MARKS things read: it is on the same path, so
 * neither of the two above would fire.
 *
 * A failure is silent. The bell is chrome on every screen, and a red line about a
 * count nobody asked for would sit on top of whatever somebody was doing; the list
 * behind the bell says what is wrong when they get there.
 */
export function NoticeCountProvider({ children }: { children: ReactNode }) {
  const { client, copy, state } = useSession();
  const [unread, setUnread] = useState(0);
  const path = usePathname();
  const linked = state.status === 'linked';

  const read = useCallback(async () => {
    if (!linked) {
      setUnread(0);
      return;
    }
    try {
      const { data } = await client.GET('/v1/notifications/summary');
      if (data) setUnread(data.unread);
    } catch {
      // No line: keep the last number known, which is the least wrong of the
      // three answers available.
    }
  }, [client, linked]);

  // `path` is a TRIGGER and not an input. The effect does not read it: every
  // navigation is what has to make the count fresh, and this hook lives outside
  // the navigator, so the path changing is the only «somebody moved» event it can
  // see. Removing it would leave the badge frozen at whatever it was on start-up.
  // biome-ignore lint/correctness/useExhaustiveDependencies: see just above.
  useEffect(() => {
    void read();
  }, [read, path]);

  useEffect(() => {
    const subscription = AppState.addEventListener('change', (next) => {
      if (next === 'active') void read();
    });
    return () => subscription.remove();
  }, [read]);

  const value = useMemo(
    () => ({
      unread,
      refresh: () => void read(),
      label: copy.notices.bell,
      unreadWord: copy.notices.unread,
    }),
    [unread, read, copy],
  );

  return <NoticeCountContext.Provider value={value}>{children}</NoticeCountContext.Provider>;
}
