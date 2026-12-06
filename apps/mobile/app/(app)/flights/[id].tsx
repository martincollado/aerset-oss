// SPDX-License-Identifier: AGPL-3.0-or-later
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect } from 'react';
import { FlightDetail } from '@/flights/FlightDetail';
import { useSession } from '@/session/SessionProvider';
import { Loading, Screen, StudioHeader, useLayout } from '@/ui';

/**
 * ONE FLIGHT, at its own address — and, on a REGULAR window, a door back to the
 * two-pane logbook rather than a second copy of it.
 *
 * The sheet itself is `@/flights/FlightDetail`, which is also what the logbook's
 * right pane mounts. This file is the frame: the safe area, the studio's name
 * and the way back.
 *
 * ## The decision: on a regular window this route REDIRECTS
 *
 * `/flights/<id>` still has to work — it is a deep link, it is where a cold
 * start lands, and it is what a phone pushes to before the iPad it was handed
 * to is rotated. On a regular window it answers by REPLACING itself with
 * `/flights?selected=<id>`, i.e. the logbook with that flight already open in
 * its pane. The two candidates were weighed:
 *
 * - **Render the split here.** Rejected: there would then be two routes that
 *   both draw the whole logbook and both own a selection, and «which flight is
 *   open» would have two answers that can disagree — the shape of drift this
 *   repository keeps paying for. It also grows the back stack by a whole screen
 *   per tap, so «atrás» from the fifth flight walks back through four identical
 *   logbooks.
 * - **Redirect, which is what happens.** One two-pane implementation, one place
 *   selection lives, and the address a person pasted resolves to exactly what
 *   they asked for. `replace` and not `push`, so the stack does not keep a
 *   screen nobody can ever see.
 *
 * It is keyed on the WIDTH CLASS and never on the device, like everything else
 * in this wave: rotating an iPhone into landscape while a sheet is open lands on
 * the split, which is the same drawing the same window would have got had it
 * been opened there.
 */
export default function FlightScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { copy, state } = useSession();
  const { isRegular } = useLayout();
  const router = useRouter();

  useEffect(() => {
    if (!isRegular || !id) return;
    router.replace({ pathname: '/(app)/flights', params: { selected: id } });
  }, [isRegular, id, router]);

  // `Loading` and not the frame with an empty body: what is on screen for the
  // one frame before the redirect lands should not be a header and a hole.
  if (isRegular) return <Loading label={copy.common.loading} />;

  return (
    <Screen header={<StudioHeader studio={state.status === 'linked' ? state.studio : null} />}>
      <FlightDetail id={id} />
    </Screen>
  );
}
