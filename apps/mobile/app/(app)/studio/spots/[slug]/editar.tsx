// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useLocalSearchParams, useRouter } from 'expo-router';
import { useSession } from '@/session/SessionProvider';
import { SpotForm } from '@/spots/form/SpotForm';
import { OfflineBanner, Screen, StudioHeader, useLayout } from '@/ui';

/**
 * CORREGIR UN SPOT PROPIO — the frame, and nothing else.
 *
 * A screen of its own and not a form inside the sheet, which is the web's own
 * decision (`[slug]/editar.astro`): the sheet is what ANYBODY reads — the same
 * address serves somebody else's spot — and is already long. Putting the whole
 * form inside would duplicate it to show it to one person.
 *
 * ## «Yours» is decided by the API, and this screen only avoids offering a form
 * that cannot save
 *
 * The real frontier is the 0029 policy: somebody else's PUT matches no row. What
 * `SpotForm` does with `SpotDetail.mine` is refuse to paint the form, with the
 * same sentence a spot that does not exist gets — because another person's spot
 * sheet does exist and the screen to correct it does not.
 *
 * ## On saving it goes BACK to the sheet, at the same address
 *
 * The slug is NOT recomputed when the name changes (the API does not touch it),
 * so the card's address is still this one. Same decision as a studio's slug: a
 * published address does not break itself.
 *
 * The `Href` cast happens on this one line, for the reason `src/studio/sections.ts`
 * writes down: the router's typed hrefs come out of a generated, git-ignored file
 * that mid-wave describes whichever screens are on disk.
 */
export default function EditSpotScreen() {
  const { copy, state } = useSession();
  const router = useRouter();
  // `SpotForm` draws its own two columns on a regular window — the map at
  // `MASTER_WIDTH` and the fields under the reading cap — so `Screen`'s single
  // column would squeeze both into 720 pt. `wide` is «I manage my own columns»
  // and is ignored on a compact one, where there is only ever one.
  const { isRegular } = useLayout();
  const params = useLocalSearchParams<{ slug?: string }>();
  const slug = params.slug ?? '';

  return (
    <SpotForm
      slug={slug}
      onSaved={(saved) => router.replace(`/studio/spots/${saved}` as Href)}
      onCancel={() => router.back()}
      frame={({ offline, children }) => (
        <Screen
          wide={isRegular}
          header={
            <>
              <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
              <OfflineBanner label={copy.spotForm.offlineBanner} visible={offline} />
            </>
          }
        >
          {children}
        </Screen>
      )}
    />
  );
}
