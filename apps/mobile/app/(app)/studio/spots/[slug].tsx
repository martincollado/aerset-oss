// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, Redirect, useLocalSearchParams } from 'expo-router';
import { RefreshControl } from 'react-native';
import { useSession } from '@/session/SessionProvider';
import { SpotSheet } from '@/spots/SpotSheet';
import { useTheme } from '@/theme/useTheme';
import { OfflineBanner, Screen, StudioHeader, useLayout } from '@/ui';

/**
 * THE SHEET OF ONE SPOT AS A SCREEN — the frame, and nothing else.
 *
 * The eleven sections, the four reads and everything this address writes live in
 * `src/spots/SpotSheet.tsx`, because since wave 69m the same sheet is also the
 * right-hand pane of «Comunidad» on an iPad. What is left here is what only a
 * SCREEN has: the studio's crumb, the offline band, pull to refresh, the way
 * back, and the answer to a deep link that arrives on a window with two panes.
 *
 * ## `/studio/spots/<slug>` on a REGULAR window redirects to the list
 *
 * With the master-detail on screen, honouring this address literally would push
 * the sheet ON TOP of a layout that is already showing it — the list would slide
 * away and the same spot would be drawn a second time, in a narrower column,
 * with a «Volver» that goes back to where it already was. So on a regular window
 * the address is answered by the LIST carrying that selection, which is the same
 * screen the address was asking for, at the layout that window has.
 *
 * It is a `Redirect` and not a `router.replace` in an effect, which matters:
 * `replace` needs a mount to fire from, so the sheet would paint one frame before
 * being taken away. `Redirect` renders nothing at all.
 *
 * The address survives the rotation in the direction that costs something and not
 * in the other: opened compact and turned sideways, the pushed sheet stays as it
 * is — nothing is lost and nothing lies, and rewriting a reader's navigation
 * stack because they moved their hands is worse than a screen that is still
 * right. Turned back, it is the same screen it always was.
 *
 * The `Href` cast happens on this one line, for the reason `src/studio/sections.ts`
 * writes down: `expo-router`'s typed hrefs come out of a generated, git-ignored
 * file that mid-wave describes whichever screens are on disk.
 */
export default function SpotSheetScreen() {
  const { copy, state } = useSession();
  const { colors } = useTheme();
  const { isRegular } = useLayout();
  const params = useLocalSearchParams<{ slug?: string }>();
  const slug = params.slug ?? '';
  const words = copy.spotSheet;

  if (isRegular) {
    return <Redirect href={{ pathname: '/studio/spots', params: { slug } } as Href} />;
  }

  return (
    <SpotSheet
      slug={slug}
      frame={({ offline, refreshing, onRefresh, children }) => (
        <Screen
          header={
            <>
              <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
              <OfflineBanner label={words.offlineBanner} visible={offline} />
            </>
          }
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              tintColor={colors.mutedForeground}
              onRefresh={onRefresh}
            />
          }
        >
          {children}
        </Screen>
      )}
    />
  );
}
