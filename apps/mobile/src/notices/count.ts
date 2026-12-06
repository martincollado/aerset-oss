// SPDX-License-Identifier: AGPL-3.0-or-later
import { createContext, useContext } from 'react';

/**
 * How many notices are unread, and how to ask again — as a context with NO
 * dependencies of its own.
 *
 * ## Why this is a file on its own, and it is not architecture for its own sake
 *
 * `StudioHeader` renders the bell, and `src/ui/ui.test.tsx` renders every piece of
 * the kit ON ITS OWN, under Node, with no provider above it. So whatever the bell
 * imports, the kit's suite imports too — and reaching `SessionProvider` from there
 * pulls in AsyncStorage's native module, which does not exist in that environment.
 * Measured, not feared: the kit's suite went red on the first attempt with exactly
 * that stack, five frames deep.
 *
 * So the bell consumes THIS, which is React and nothing else, and the provider that
 * fills it (`NoticeCountProvider`) is what knows about the session. `null` is the
 * legitimate answer for a tree with no provider: the bell then renders nothing, and
 * the crumb stays testable in isolation.
 */
export type NoticeCount = {
  unread: number;
  /**
   * Read the count again. Handed to whoever CHANGES it — the list, when something
   * is marked read — because the badge and that screen are two readers of one
   * number and a badge that lags behind the list it links to is the failure
   * `routes/notifications.py` writes its `/summary` route to avoid.
   */
  refresh: () => void;
  /**
   * What the bell announces to a screen reader, and the word after the number.
   *
   * **The COPY travels in the context too, and that is what keeps the kit
   * copy-free.** Every piece of `src/ui` takes its words as props from the screen
   * that renders it, and this one is rendered by `StudioHeader`, which has no
   * catalogue and must not grow two props that 33 screens would have to pass down.
   * The provider is app code and already holds the catalogue, so the words arrive
   * by the same cable as the number.
   */
  label: string;
  unreadWord: string;
};

export const NoticeCountContext = createContext<NoticeCount | null>(null);

/** The count if a provider is above, `null` otherwise. Never throws. */
export function useNoticeCount(): NoticeCount | null {
  return useContext(NoticeCountContext);
}
