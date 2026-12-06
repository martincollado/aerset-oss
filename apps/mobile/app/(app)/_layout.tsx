// SPDX-License-Identifier: AGPL-3.0-or-later
import { Redirect, Tabs, usePathname } from 'expo-router';
import { isCommandPost } from '@/nav/command-post';
import { useSession } from '@/session/SessionProvider';
import { Loading, NavRail, TABS, TabBar, useLayout } from '@/ui';

/**
 * Everything behind the credential. The gate is here and not on each screen, so
 * a 401 anywhere drops the whole group at once instead of leaving one tab
 * showing yesterday's data.
 *
 * **The navigator paints no chrome of its own** — no header, no tab bar. Both
 * come from the kit: `TabBar` because the default one cannot carry the brand's
 * typeface, and the header because the crumb that answers «dónde estoy» is
 * rendered by `Screen` inside each screen, which is also what owns the top safe
 * area. Two things drawing the top of the screen is how a title ends up under
 * the status bar again.
 *
 * ## The five tabs and their ORDER come from `TABS`, not from this file
 *
 * They used to be written out here while `TabBar` kept its own map of glyphs, so
 * the order on screen and the icon beside each label were two lists that could
 * drift with nothing failing. `TABS` (in `src/ui/TabBar.tsx`) is the one table:
 * route name, catalogue key and glyph, in reading order. This loop is what makes
 * that true — a `Tabs.Screen` written by hand next to it would be a sixth tab
 * with no entry, and therefore no icon.
 *
 * The order is the operator's day and not the alphabet: **Hoy** (what has to be
 * done, right now), **Volar** (what applies where I am standing), **Vuelos**
 * (what I already flew), **Estudio** (everything else) and **Ajustes** last,
 * which is the account-level end of the row on the web too.
 *
 * ## On a REGULAR window the row becomes a RAIL, and the ROUTES do not change
 *
 * The navigator is the same `Tabs`, the five `Tabs.Screen`s are the same, the
 * state is the same and a deep link resolves the same — what changes is which
 * component the `tabBar` prop returns and which EDGE the navigator puts it on.
 * That matters more than it looks: a second navigator for wide windows would be
 * a second routing table, and the two would come apart the first time somebody
 * added a screen to one of them.
 *
 * ### `tabBarPosition: 'left'`, and it was MEASURED rather than assumed
 *
 * The task allowed for a fallback — wrapping the navigator in a row `View` with
 * the rail as a sibling and `tabBar={() => null}` — and it is not needed.
 * expo-router 57 vendors its own copy of the bottom-tabs navigator (there is no
 * `@react-navigation/bottom-tabs` in the tree at all; it lives under
 * `expo-router/build/react-navigation/bottom-tabs`) and that copy supports the
 * option in full: `types.d.ts` declares
 * `tabBarPosition?: 'bottom' | 'left' | 'right' | 'top'`, and `BottomTabView.js`
 * reads it off the FOCUSED route's descriptor to flip its container to
 * `flexDirection: 'row'` and render the bar BEFORE the screens. It also stops
 * feeding `tabBarHeight` to the screens, which is what would otherwise leave a
 * 232 pt hole at the bottom of every one of them.
 *
 * So the option is what is used, and the fallback is what would have cost
 * something: a sibling `View` puts the rail OUTSIDE the navigator, where it has
 * no navigation state — it would have to be handed one, which is the second
 * routing table again by another door.
 *
 * It rides in `screenOptions` and not on each `Tabs.Screen` because the
 * navigator reads it from whichever route is focused: set per screen, a tab that
 * forgot it would move the rail to the bottom mid-session.
 */
export default function AppLayout() {
  const { state, copy } = useSession();
  // Before the early returns: a hook may not be called conditionally, and the
  // width is needed by the tree that renders after them.
  const { isRegular } = useLayout();
  // «Rodando» is a command post: the rail and the tab bar step aside while it is open.
  const chromeless = isCommandPost(usePathname());

  if (state.status === 'loading') return <Loading label={copy.common.loading} />;
  // A LOCKED phone goes back to the fork and not to `/link`: the credential is
  // still in the keychain and what it needs is the OS prompt again (A5), so the
  // studio stays closed and `app/index.tsx` paints «Desbloquear».
  if (state.status === 'locked') return <Redirect href="/" />;
  if (state.status !== 'linked') return <Redirect href="/link" />;

  return (
    <Tabs
      screenOptions={{ headerShown: false, tabBarPosition: isRegular ? 'left' : 'bottom' }}
      tabBar={(props) =>
        chromeless ? null : isRegular ? <NavRail {...props} /> : <TabBar {...props} />
      }
    >
      {TABS.map((tab) => (
        <Tabs.Screen key={tab.name} name={tab.name} options={{ title: copy.tabs[tab.copy] }} />
      ))}
    </Tabs>
  );
}
