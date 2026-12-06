// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from 'react';
import { Keyboard, Platform } from 'react-native';

/**
 * Whether the software keyboard is on screen. iOS announces it BEFORE it moves
 * (`keyboardWill…`), so a layout that changes with it moves together with the
 * keyboard; Android only says it afterwards (`keyboardDid…`).
 *
 * The tower's sheet (build 6, 2026-10-02) is why this exists: with the keyboard up on
 * a phone the calls grid, the talk button and the two permanent lines left the log a
 * strip a few lines tall. The sheet reads this to become a chat — the log above the
 * line to type — while the keyboard is there.
 */
export function useKeyboardShown(): boolean {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const show = Platform.OS === 'ios' ? 'keyboardWillShow' : 'keyboardDidShow';
    const hide = Platform.OS === 'ios' ? 'keyboardWillHide' : 'keyboardDidHide';
    const a = Keyboard.addListener(show, () => setShown(true));
    const b = Keyboard.addListener(hide, () => setShown(false));
    return () => {
      a.remove();
      b.remove();
    };
  }, []);
  return shown;
}

/**
 * For `onStartShouldSetResponder` on a container: a touch that lands on nothing
 * interactive closes the keyboard, and the container does NOT take the touch (a
 * button, the field itself or the scroll view still get theirs first, because the
 * question bubbles up from the deepest view).
 */
export function dismissOnBareTouch(): boolean {
  Keyboard.dismiss();
  return false;
}
