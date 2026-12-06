// SPDX-License-Identifier: AGPL-3.0-or-later
import { Share as SystemShare } from 'react-native';

/**
 * THE SYSTEM'S SHARE SHEET, with an address in it.
 *
 * ## Why not `expo-sharing`, which this app already has
 *
 * Because `expo-sharing` shares a FILE. `Sharing.shareAsync` takes a local URI
 * and hands the bytes to another application — which is exactly right for the
 * two places this app already uses it (a paper's PDF, a spot's GPX) and exactly
 * wrong here. A share link is not a file: it is a string somebody pastes into a
 * message, and the sheet that offers Mensajes, Mail and «Copiar» for a string is
 * React Native's own `Share`.
 *
 * ## `url` and `message` both, and what each platform does with them
 *
 * On iOS the two are separate activity items: the URL is what Safari, Mensajes
 * and «Copiar» act on, and the message is the line that travels beside it. On
 * Android there is no `url` — the platform's `ACTION_SEND` carries one text — so
 * `Share` folds them into the message. So the address is put in BOTH, and the
 * Android line reads «<message> <url>» rather than losing the half that matters.
 *
 * ## The answer is «did the sheet close on an action», not «who got it»
 *
 * `dismissedAction` is the only outcome this app reads. Which application a
 * person chose is not information a flight log needs, and asking for it would be
 * asking the phone who somebody talks to.
 */
export type ShareSheet = (input: {
  url: string;
  message: string;
  title: string;
}) => Promise<boolean>;

export const systemShareSheet: ShareSheet = async ({ url, message, title }) => {
  try {
    const result = await SystemShare.share(
      // `message` carries the address too: see the header — Android has no `url`.
      { message: `${message}\n${url}`, url, title },
      // The title of the Android chooser. iOS ignores it, and it is the same
      // string, so the two platforms are never named different things.
      { dialogTitle: title },
    );
    return result.action !== SystemShare.dismissedAction;
  } catch {
    // The sheet refusing to open is not a reason to lose the link: the screen
    // still has it, and it is still listed under «Enlaces vivos».
    return false;
  }
};
