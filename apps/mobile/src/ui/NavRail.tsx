// SPDX-License-Identifier: AGPL-3.0-or-later
import { Pressable, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { NoticeBell } from '@/notices/NoticeBell';
import { useTheme } from '@/theme/useTheme';
import { RAIL_WIDTH } from './layout';
import { TAB_ICONS, type TabBarProps } from './TabBar';

/**
 * The row of sections, as a REGULAR window draws it: a rail down the left.
 *
 * ## It is the same table and the same rules as `TabBar`, turned ninety degrees
 *
 * The entries come from `TABS` through `TAB_ICONS`, the order is the operator's
 * day, the active one is marked by INK and WEIGHT and never by colour, the press
 * emits `tabPress` before navigating so a listener can cancel it, and every
 * entry clears the 44 pt floor. All of that is `TabBar`'s reasoning and it is
 * not repeated here — what follows is only what DIFFERS on a wide screen.
 *
 * ## Why a rail at all, and why it is not a wider tab bar
 *
 * A bottom bar spends the scarcest axis of a landscape window (an iPhone 16 Pro
 * on its side is 393 pt tall) on chrome, and on an iPad it puts the navigation
 * at the far end of a 1024 pt reach — the thumb is nowhere near the bottom of a
 * tablet held in two hands. The rail spends the axis there is plenty of, and it
 * is where every desktop-class application of this shape puts its sections,
 * including the studio's own row of section groups on the web.
 *
 * ## The label is 11 pt and not 9, which is the one token that changes
 *
 * `TabBar` uses `metaXs` because five labels have to share 393 pt. Here each one
 * has a line of its own inside a 232 pt column, so the register goes back to
 * `meta` — the same 11 pt mono the rest of the app uses for a label. Keeping 9 pt
 * would be carrying a phone's compromise onto a screen that does not have the
 * problem.
 *
 * ## The wordmark, and why the ink falls on the PRODUCT here
 *
 * `StudioHeader` writes «Aerset · Studio · <estudio>» with the studio's name in
 * `foreground` because there the active part of the crumb is which studio you are
 * in. The rail is not a crumb: it is the frame of the whole application, and what
 * it names is the PRODUCT. So `Aerset` takes the ink and `· Studio` stays grey.
 * The studio's name is not repeated — that is `StudioHeader`'s job and it keeps
 * it (see that file's header for what it drops on a regular window instead).
 *
 * ## The bell is at the BOTTOM, and it is the same one
 *
 * `NoticeBell` reads its own count from a context, so it can be rendered twice
 * with no prop and no screen changing — and that is exactly why it must NOT be:
 * two identical targets with the same number, on the same screen, is two answers
 * to «where do I go for this». On a regular window the rail keeps it, because the
 * rail is the chrome that is always there, and `StudioHeader` drops it.
 *
 * With no provider above it the bell renders nothing, which is what keeps this
 * piece renderable on its own in the kit's suite.
 */
export function NavRail({ state, descriptors, emitter, navigateToTab }: TabBarProps) {
  const { colors, space, type, font, border, touch } = useTheme();
  const quiet = { color: colors.mutedForeground } as const;

  return (
    <SafeAreaView
      // The rail draws the full height of the left edge, so it owns three of the
      // four insets: the notch above it, the bezel beside it and the home
      // indicator under it. `Screen` keeps asking for `top` only and the two sit
      // side by side, each one clear of the hardware on its own side.
      edges={['top', 'left', 'bottom']}
      style={{
        width: RAIL_WIDTH,
        backgroundColor: colors.background,
        borderRightWidth: border.hairline,
        borderRightColor: colors.border,
        paddingVertical: space.md,
      }}
    >
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          paddingHorizontal: space.lg,
          paddingBottom: space.lg,
        }}
      >
        <Text style={[type.meta, { color: colors.foreground }]}>AERSET</Text>
        <Text style={[type.meta, quiet]}>{'  ·  '}</Text>
        <Text style={[type.meta, quiet]}>Studio</Text>
      </View>

      {state.routes.map((route, index) => {
        // Read defensively for the same reason as the tab bar: a route with no
        // descriptor is not a state this navigator produces, and a mismatch
        // should show up as an untranslated label rather than as a crash on the
        // chrome of every screen.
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
              flexDirection: 'row',
              alignItems: 'center',
              gap: space.md,
              minHeight: touch,
              paddingHorizontal: space.lg,
              paddingVertical: space.xs,
            }}
          >
            {Icon ? <Icon size={20} color={ink} strokeWidth={focused ? 2.25 : 1.75} /> : null}
            <Text
              numberOfLines={1}
              style={[type.meta, { color: ink, fontFamily: focused ? font.monoStrong : font.mono }]}
            >
              {label}
            </Text>
          </Pressable>
        );
      })}

      {/* The rail's own gutter: the sections sit under the wordmark and the bell
          sits on the floor, whatever the height of the window. */}
      <View style={{ flexGrow: 1 }} />
      <View style={{ flexDirection: 'row', paddingHorizontal: space.lg, paddingTop: space.lg }}>
        <NoticeBell />
      </View>
    </SafeAreaView>
  );
}
