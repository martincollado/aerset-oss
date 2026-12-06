// SPDX-License-Identifier: AGPL-3.0-or-later
import { router } from 'expo-router';
import { Bell } from 'lucide-react-native';
import { Pressable, Text } from 'react-native';
import { useNoticeCount } from '@/notices/count';
import { useTheme } from '@/theme/useTheme';

/**
 * The bell, in the trailing gutter of `StudioHeader`.
 *
 * ## Why it reads a CONTEXT instead of taking the count as a prop
 *
 * Because the alternative is every screen in the app passing a number down, and a
 * screen that forgets is a screen with no bell — silently, and differently from its
 * neighbours. The chrome that answers «dónde estoy» is the same on all of them; so
 * is the chrome that answers «hay algo esperándote». `StudioHeader` renders this
 * and no screen changes.
 *
 * With no provider above it — which is how the kit's own suite renders every piece
 * — the count is `null` and this paints NOTHING. That is what keeps `StudioHeader`
 * renderable on its own; the reasoning, and the native module that made it
 * necessary, is in `count.ts`.
 *
 * ## The badge is a NUMBER and never a coloured dot
 *
 * `DESIGN.md`, and the same decision `TabBar` writes down for the active tab: in
 * this system `destructive` means «this is wrong» and `ok` is operational state, so
 * a red dot on the navigation would invent a third meaning — and it would say
 * «something» where a figure says «three things». Unread is marked by INK and
 * WEIGHT: the glyph and the number go to `foreground` in the emphasised mono, and
 * with nothing waiting the glyph alone sits in `muted-foreground`.
 *
 * `router` is the imperative object and not `useRouter()`, for the same reason as
 * the context: it needs nothing above it.
 */

/** How many unread the badge will print before it gives up counting. */
const BADGE_CEILING = 99;

export function NoticeBell() {
  const count = useNoticeCount();
  const { colors, space, type, font, touch } = useTheme();
  if (!count) return null;

  const waiting = count.unread > 0;
  const ink = waiting ? colors.foreground : colors.mutedForeground;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={
        waiting ? `${count.label} · ${count.unread} ${count.unreadWord}` : count.label
      }
      // The visual box is small so the crumb's row does not grow: this header is
      // 15 pt of `meta` plus its padding, and a 44 pt control would push every
      // screen's title down. `hitSlop` is what makes the TARGET the thumb-sized one
      // `DESIGN.md` asks for — the standard answer, and an honest one: the
      // pressable area really is that big.
      hitSlop={Math.round((touch - 16) / 2)}
      onPress={() => router.push('/notices')}
      style={{ flexDirection: 'row', alignItems: 'center', gap: space.xs }}
    >
      <Bell size={16} color={ink} strokeWidth={waiting ? 2.25 : 1.75} />
      {waiting ? (
        <Text style={[type.metaXs, { color: ink, fontFamily: font.monoStrong }]}>
          {count.unread > BADGE_CEILING ? `${BADGE_CEILING}+` : String(count.unread)}
        </Text>
      ) : null}
    </Pressable>
  );
}
