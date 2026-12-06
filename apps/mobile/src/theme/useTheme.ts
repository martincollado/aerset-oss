// SPDX-License-Identifier: AGPL-3.0-or-later
import { useColorScheme } from 'react-native';
import { BORDER, FONT, PALETTES, type Palette, RADIUS, SPACE, TOUCH, TYPE } from './tokens';

export type Theme = {
  colors: Palette;
  radius: typeof RADIUS;
  space: typeof SPACE;
  type: typeof TYPE;
  font: typeof FONT;
  border: typeof BORDER;
  touch: typeof TOUCH;
};

/**
 * The palette that matches the phone's own light/dark setting.
 *
 * The web decides the scheme with a `.dark` class the reader can toggle; a phone
 * has the setting one level up, in the operating system, and `useColorScheme`
 * is the same value the status bar and the keyboard already follow. So there is
 * no theme switch in this app on purpose — a third place to decide would be a
 * third answer.
 */
export function useTheme(): Theme {
  const scheme = useColorScheme();
  return {
    colors: PALETTES[scheme === 'dark' ? 'dark' : 'light'],
    radius: RADIUS,
    space: SPACE,
    type: TYPE,
    font: FONT,
    border: BORDER,
    touch: TOUCH,
  };
}
