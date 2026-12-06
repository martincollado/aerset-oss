// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useLocalSearchParams, useRouter } from 'expo-router';
import { useSession } from '@/session/SessionProvider';
import type { Point } from '@/spots/form/model';
import { SpotForm } from '@/spots/form/SpotForm';
import { OfflineBanner, Screen, StudioHeader, useLayout } from '@/ui';

/**
 * SUBIR UN SPOT — the frame, and nothing else.
 *
 * The eleven fields, the seven controlled lists and the one write live in
 * `src/spots/form/SpotForm.tsx`, because the same form is also the correction
 * screen next door. What is left here is what only a SCREEN has: the studio's
 * crumb, the offline band, the safe area and where to go afterwards.
 *
 * ## `?lat=&lon=` PREFILLS and does nothing else
 *
 * It is the shape `/studio/spots/nuevo?desde=` has on the web, and it arrives
 * from «Sitios donde ya vuelas»: the form is the same form, the person still
 * types the name and still presses «Publicar», and that press is the opt-in —
 * there is no column anywhere saying a studio agreed to be suggested places.
 *
 * **A parameter that does not parse is IGNORED, in silence.** What arrives is a
 * query string, i.e. something anybody can type: refusing to render the form
 * over it would turn a mistyped address into a screen nobody can use, and the
 * honest fallback — the empty form, which then asks the phone where it is — is
 * one line away.
 *
 * ## On 201 it pushes the SHEET and never the list
 *
 * The address is the one the API answered with (`SpotDetail.slug`), so nothing
 * here composes a slug out of a name — the API decides it, and it does not
 * recompute it on an edit. `replace` and not `push`: going «back» from the sheet
 * of a spot that now exists must not land on the form that created it.
 */
export default function NewSpotScreen() {
  const { copy, state } = useSession();
  const router = useRouter();
  // `SpotForm` draws its own two columns on a regular window — the map at
  // `MASTER_WIDTH` and the fields under the reading cap — so `Screen`'s single
  // column would squeeze both into 720 pt. `wide` is «I manage my own columns»
  // and is ignored on a compact one, where there is only ever one.
  const { isRegular } = useLayout();
  const params = useLocalSearchParams<{ lat?: string | string[]; lon?: string | string[] }>();

  const initialPoint = readPoint(first(params.lat), first(params.lon));

  return (
    <SpotForm
      initialPoint={initialPoint}
      onSaved={(slug) => router.replace(`/studio/spots/${slug}` as Href)}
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

/** expo-router hands a repeated query parameter as an array. */
function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/**
 * The coordinate of the address, read with a DOT and never with a separator of
 * anybody's language: it is a code that travelled inside a link, not a quantity
 * somebody typed. `src/fly/point.ts` writes the whole argument down. Out of
 * range is refused rather than clamped.
 */
function readPoint(rawLat?: string, rawLon?: string): Point | null {
  if (rawLat === undefined || rawLon === undefined) return null;
  const lat = Number(rawLat);
  const lon = Number(rawLon);
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
  return { lat, lon };
}
