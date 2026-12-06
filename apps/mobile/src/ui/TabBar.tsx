// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Tabs } from 'expo-router';
import {
  BookOpen,
  ClipboardCheck,
  LayoutGrid,
  type LucideIcon,
  Radar,
  Settings,
} from 'lucide-react-native';
import type { ComponentProps } from 'react';
import { Pressable, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTheme } from '@/theme/useTheme';

/**
 * The row of sections, as a phone draws it. Mirrors the studio's
 * `layouts/Studio.astro` row — the piece that answers «qué se puede hacer».
 *
 * ## The icons are the WEB'S icons, by name
 *
 * `apps/web` draws with `lucide-react`; this is `lucide-react-native`, the same
 * project and the same glyph set, so the logbook is `BookOpen` on both surfaces
 * and the field checklist is `ClipboardCheck` on both. Keeping the NAME is what
 * makes that true after a redraw: two icons chosen separately for the same thing
 * drift, and nothing fails when they do.
 *
 * Before this wave the tab bar had no icons at all — the default was a
 * triangular placeholder — which on a phone is the most visible half of the
 * chrome wearing no identity.
 *
 * ## The active tab is marked by INK and WEIGHT, never by colour
 *
 * `DESIGN.md`, issue #185: in this system `destructive` means «this is wrong»
 * and `ok` is operational state, so a third colour on the navigation would
 * invent a third meaning. The active entry gets `foreground` instead of
 * `muted-foreground`, the mono SemiBold cut instead of the regular one, and a
 * heavier stroke on the glyph. `accessibilityState.selected` says it for
 * whoever sees neither.
 *
 * ## Why the bar is custom rather than `tabBarIcon` + `tabBarActiveTintColor`
 *
 * The navigator's own options can carry a colour and an icon, and they cannot
 * carry a FAMILY: the label would keep the platform's text face while the rest
 * of the app wears JetBrains Mono, and a chrome that is 90% the brand reads
 * worse than one that is 0%. The 44 pt target and the bottom safe-area inset
 * come along for free once the row is ours.
 */
export type TabBarProps = Parameters<NonNullable<ComponentProps<typeof Tabs>['tabBar']>>[0];

/**
 * THE ROW OF SECTIONS, IN ORDER, AND IT IS DECLARED ONCE.
 *
 * `app/(app)/_layout.tsx` maps over this to render its `Tabs.Screen`s, so the
 * order on screen and the order here cannot come apart — which they could while
 * the layout wrote its five entries by hand and this file kept a separate map of
 * glyphs. `name` is the file name under `app/(app)/`, `copy` is the key of
 * `TabsMessages`, and a tab added without an entry here is a tab with no icon:
 * visible on the first run, which is the failure mode to prefer over a
 * placeholder that looks deliberate.
 *
 * ## The icons, and the two the web has no answer for
 *
 * Three of the five are the WEB'S icons by name (`ClipboardCheck`, `BookOpen`,
 * `Settings`) — see the header above for why the name is what travels. The other
 * two could not be taken from anywhere, and that is measured rather than
 * assumed: `apps/web`'s row of sections (`layouts/Studio.astro` through
 * `lib/studio-nav.ts`) draws NO icons at all, and the eleven files that import
 * `lucide-react` there are dropdowns, dialogs and a navbar. So these two are
 * chosen here and written down: `Radar` for «Volar aquí», which scans the
 * airspace over one point, and `LayoutGrid` for «Estudio», which is that row of
 * section groups reduced to a screen. The day the studio grows icons of its own,
 * these two are what has to move.
 */
export type TabDefinition = {
  /** The route's file name under `app/(app)/`. */
  name: string;
  /** The key of `TabsMessages` that names it. */
  copy: 'field' | 'fly' | 'flights' | 'studio' | 'settings';
  icon: LucideIcon;
};

export const TABS: readonly TabDefinition[] = [
  { name: 'field', copy: 'field', icon: ClipboardCheck },
  { name: 'fly', copy: 'fly', icon: Radar },
  { name: 'flights', copy: 'flights', icon: BookOpen },
  { name: 'studio', copy: 'studio', icon: LayoutGrid },
  { name: 'settings', copy: 'settings', icon: Settings },
] as const;

/**
 * Route name → glyph, derived from the table above so there is one order.
 *
 * Exported since wave 69m: `NavRail` draws the same five entries down the left
 * of a regular window, and a second `Object.fromEntries` over `TABS` next door
 * would be a second copy of the same derivation — which is the shape of drift
 * `TABS` itself exists to remove.
 */
export const TAB_ICONS: Record<string, LucideIcon> = Object.fromEntries(
  TABS.map((tab) => [tab.name, tab.icon]),
);

export function TabBar({ state, descriptors, emitter, navigateToTab }: TabBarProps) {
  const { colors, space, type, font, border, touch } = useTheme();
  const insets = useSafeAreaInsets();

  return (
    <View
      style={{
        flexDirection: 'row',
        backgroundColor: colors.background,
        borderTopWidth: border.hairline,
        borderTopColor: colors.border,
        paddingTop: space.sm,
        // The home indicator lives inside the bar's own padding: a fixed number
        // would leave a gap on a phone with a physical button and swallow the
        // labels on one without.
        paddingBottom: Math.max(insets.bottom, space.sm),
      }}
    >
      {state.routes.map((route, index) => {
        // A route with no descriptor is not a state this navigator produces; it
        // is read defensively so a mismatch shows up as an untranslated label
        // rather than as a crash on the chrome of every screen.
        const title = descriptors[route.key]?.options?.title;
        const label = typeof title === 'string' ? title : route.name;
        const focused = state.index === index;
        const Icon = TAB_ICONS[route.name];
        const ink = focused ? colors.foreground : colors.mutedForeground;

        return (
          <Pressable
            key={route.key}
            accessibilityRole="tab"
            accessibilityState={{ selected: focused }}
            accessibilityLabel={label}
            onPress={() => {
              // `emit` first: a listener may cancel the navigation (that is how
              // a tab scrolls itself to the top instead of re-navigating).
              const event = emitter.emit({
                type: 'tabPress',
                target: route.key,
                canPreventDefault: true,
              });
              if (!focused && !event.defaultPrevented) {
                navigateToTab(route.key);
              }
            }}
            style={{
              flex: 1,
              minHeight: touch,
              alignItems: 'center',
              justifyContent: 'center',
              gap: space.xs,
              paddingVertical: space.xs,
            }}
          >
            {Icon ? <Icon size={20} color={ink} strokeWidth={focused ? 2.25 : 1.75} /> : null}
            <Text
              numberOfLines={1}
              style={[
                type.metaXs,
                { color: ink, fontFamily: focused ? font.monoStrong : font.mono },
              ]}
            >
              {label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}
