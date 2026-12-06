// SPDX-License-Identifier: AGPL-3.0-or-later
import { useOptionalSession } from '@/session/context';
import { useTheme } from '@/theme/useTheme';
import { useLayout } from '@/ui/layout';
import { StudioButton } from '@/ui/StudioButton';

/**
 * The way back, in the LEADING slot of `StudioHeader`, on every pushed screen.
 *
 * ## Why it is the kit's `back` glyph and not a new «‹»
 *
 * `DESIGN.md` («Jerarquía de acciones», rule (b)) defines the glyph vocabulary
 * and `StudioButton` draws it: `→` inside the product, `↗` out of it, `↓` a
 * download and **`←` the way back, drawn in FRONT of the label**, which is the
 * one asymmetry in the set and exists for exactly this. A fifth glyph for the
 * same meaning would be a fifth thing to learn and a second answer to «what does
 * an arrow pointing left mean here» — and the app already draws this one at the
 * foot of ten screens.
 *
 * ## Why it is QUIET, which is the weakest level
 *
 * Because it is navigation and not the screen's work. `DESIGN.md` rule (c)
 * reserves the quiet level for «cancelar, descartar, retirar y las respuestas
 * “no”», and `action-hierarchy.test.ts` already writes down that **`back` is the
 * one glyph the quiet level may wear**: «a way back is a “no” answer». A framed
 * back in the header would compete with the primary of every screen it sits
 * above, which is the defect that wave 69m spent itself removing, only upside
 * down.
 *
 * The 44 pt floor is not lost with it: `quiet` keeps the drawn box at text
 * height — so the crumb's row does not grow and no screen's title moves down —
 * and grows the TARGET with `hitSlop`. Same trick as `NoticeBell` beside it.
 *
 * ## Why the label is «Atrás» and not the parent's name
 *
 * iOS writes the PREVIOUS screen's title on its back button, and this app cannot
 * know it: every navigator here is `headerShown: false` and carries no titles,
 * so the only name available is the parent TAB's — and that would be a lie on
 * the screens that are two deep. `/studio/spots/[slug]/editar` goes back to the
 * spot's sheet and not to «Estudio», and a control that names a destination it
 * does not go to is worse than one that names none. So it says what it does.
 *
 * With no session above it this paints nothing, the same rule `NoticeBell`
 * follows and for the same reason: the kit renders each of its pieces bare.
 *
 * ## On a REGULAR window it is framed — the owner's verdict on build 24, 2026-09-16
 *
 * Everything above is written for the phone, where a stacked screen is a
 * `formSheet` and the SYSTEM draws the pill that names the way out («baja desde
 * aquí»); beside that mark, a framed back would be a second voice. On the iPad
 * there is no sheet since build 24 (`stack.ts`, «What a regular window gets»):
 * the screen is a push, its gesture is the edge swipe, and iOS marks an edge
 * swipe with NOTHING — the platform's own cue for «this is how you leave a push»
 * is the back control in the header, and nothing else. The owner, on the real
 * iPad: «no se ve como en el móvil esa rayita que marca que la acción es bajar
 * desde ahí… en el iPad funciona con el dedo pero no se marca». So on a regular
 * window this control is the ONLY mark of the way out, and it wears the framed
 * secondary (`outline`, rule (b) of `DESIGN.md`): fill, 3:1 frame, 44 pt box.
 * Drawing a pill instead would name a gesture a push does not have.
 *
 * The width decides, never the device — the same rule as `Screen` and `NavRail`:
 * a phone on its side is regular, has no sheet, and gets the frame too.
 */
export function BackControl({ onPress }: { onPress: () => void }) {
  const session = useOptionalSession();
  const { space } = useTheme();
  const { isRegular } = useLayout();
  if (!session) return null;
  return (
    <StudioButton
      label={session.copy.common.back}
      glyph="back"
      variant={isRegular ? 'outline' : 'quiet'}
      onPress={onPress}
      // The gap to the crumb it now leads. The button's own box is inline text,
      // so this is the whole separation between «← ATRÁS» and the studio's name.
      style={{ marginRight: space.md }}
    />
  );
}
