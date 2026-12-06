// SPDX-License-Identifier: AGPL-3.0-or-later
import { Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { BackControl } from '@/nav/BackControl';
import { useBack } from '@/nav/back';
import { NoticeBell } from '@/notices/NoticeBell';
import { useTheme } from '@/theme/useTheme';
import { useLayout } from './layout';

/**
 * «Aerset · Studio · <tu estudio>» — the third place in the header, the one
 * that answers «dónde estoy» (issue #185, `DESIGN.md`).
 *
 * The web's row of section groups says what can be done and the account menu
 * says who you are; since a person can belong to two studios, the first question
 * of the three is which one they are in. Everything below — the flights, the
 * checklist — belongs to one or the other.
 *
 * ## Three things that differ from the web, and only one is about space
 *
 * - **It is painted with ONE studio too.** The web deliberately paints nothing
 *   when `estudios.length === 1`, because a one-item dropdown in the header of
 *   33 screens is noise. A phone has no row of groups and no account menu to
 *   fall back on: with nothing here, the answer to «where am I» is nowhere on
 *   the screen. So the crumb is always there — what a phone does NOT have is
 *   the switcher, because this app links to one credential of one studio.
 * - **The active part is marked by INK, never by colour.** `Aerset` and the
 *   separators are grey and the studio's name is `foreground`. That is the same
 *   decision as the shoot's dot on the map and the assistant's thumb: here
 *   `destructive` means «this is wrong» and `ok` is operational state, so a
 *   third colour would invent a third meaning.
 * - **The name is TRUNCATED and never wrapped.** A studio called «Producciones
 *   Audiovisuales del Cantábrico» would push the crumb to two lines and shove
 *   the screen's own title down; one line that ends in an ellipsis still answers
 *   the question.
 *
 * ## The TAIL, measured on a phone (wave 68, lane c)
 *
 * The line above was true and the ellipsis was not being SEEN. Measured on an
 * iPhone 16 Pro (402 pt wide) with «Cierzo Films — Producción Aérea del
 * Cantábrico»: the name is drawn to the last pixel the padding allows, which is
 * x = 386, and Expo Go's floating dev control sits from x = 332 to x = 380. So
 * the tail — the ellipsis, the one glyph that says «there is more of this name»
 * — was underneath it, and what the owner saw was a name cut mid-word for no
 * stated reason. In a build of our own nothing floats there, but on a notched
 * device in landscape the same three tenths of an inch are the notch itself, and
 * this row does not get the horizontal safe-area inset: `Screen` asks for the
 * top edge only, on purpose (`Screen.tsx`).
 *
 * So the row reserves a TRAILING GUTTER and takes the horizontal edges of the
 * safe area itself. The gutter is one touch target plus the rhythm's largest
 * step — 68 pt, which clears the measured control — and it is not dead space in
 * disguise: it is where a trailing action in this header would go, and it is
 * what guarantees the ellipsis is the last thing read rather than the first
 * thing hidden. The insets come from a `SafeAreaView` of `left`/`right` and not
 * from `useSafeAreaInsets`, and that is not a preference: the hook THROWS
 * without a provider above it, so the kit's own suite — which renders each piece
 * on its own — could not render this one at all.
 *
 * The cost is written down rather than glossed: the name loses those 68 pt, so
 * on a 402 pt screen it is legible up to about fifteen characters and the studio
 * above shows as «CIERZO FILMS —…». That is the web's own decision («one line
 * that ends in an ellipsis still answers the question») and the FULL name is
 * read one tap away, in Ajustes, where it is prose and wraps. What is not
 * acceptable is the third state, which is what was shipping: a name cut with no
 * ellipsis, which reads as a bug and not as a truncation.
 *
 * ## The gutter is now OCCUPIED (wave 68, lane g)
 *
 * «It is where a trailing action in this header would go», said the paragraph
 * above, and the bell is that action (`NoticeBell`). So the fixed 68 pt of
 * padding is gone and the reservation is done by FLEXBOX instead — a growing
 * spacer with a minimum of one thumb — which is strictly stronger: padding
 * guaranteed that the ellipsis was visible under a control that might float
 * there, and a flex sibling makes it impossible for the name to reach the bell at
 * all. The measured cost above stands: what the name loses is the same width,
 * and it is now losing it to something.
 *
 * **The bell reads its own count and takes no prop**, so a screen cannot forget
 * it — the argument is in `NoticeBell`'s header, together with why it renders
 * nothing when there is no session, which is what keeps this piece renderable on
 * its own in the kit's suite.
 *
 * `null` is «not linked yet», which is a real state — the link screen renders no
 * header at all, so this only shows a dash while the session is resolving.
 *
 * ## On a REGULAR window it drops its first half AND its bell (wave 69m, lane a)
 *
 * `NavRail` draws «Aerset · Studio» at the top of the rail and the bell at its
 * foot, and on a regular window that rail is on screen behind every one of these
 * headers. So this row keeps ONLY the studio's name there.
 *
 * The two halves are dropped for different reasons and both are worth writing
 * down. The wordmark is REPETITION: the same three words twice on one screen,
 * eighty points apart, which reads as a mistake rather than as chrome. The bell
 * is worse than repetition — it is two identical targets carrying the same
 * number, so «where do I go to read a notice» has two answers, and the day the
 * two are ever a frame out of step it looks like two different counts. The rail
 * is the one that keeps it, because the rail is the chrome that is ALWAYS there:
 * this header is rendered by each screen and a two-pane screen may legitimately
 * draw none at all.
 *
 * What is left is the one thing a wider window makes the question again, and the
 * one thing the rail cannot answer, because the rail names the PRODUCT: which
 * studio.
 *
 * ## On a PUSHED screen the leading slot is the WAY BACK (wave 73, lane c)
 *
 * The owner, on 2026-09-11: «me encanta la navegación, pero no se sabe a
 * primeras que se vuelve atrás deslizando con los dedos; de primeras busco migas
 * de pan». So the gesture stays exactly as it is and the header grows the thing
 * that ANNOUNCES it — in the top-left corner, where every iOS application puts
 * it and where that hand is already going. `src/nav/back.ts` decides whether
 * there is one; this file only draws it. **No breadcrumbs**, and the reason is
 * written in that module and in `docs/MOBILE.md`.
 *
 * **It REPLACES the wordmark rather than sitting beside it**, and that is
 * measured rather than tidy. «Aerset · Studio · » is about 158 pt of `meta` on
 * a 402 pt screen; «← ATRÁS» is about 52. Beside it, a pushed screen would have
 * some 350 pt of chrome ahead of a studio name that this file already documents
 * as legible up to fifteen characters — the truncation would eat the name
 * whole. Instead of it, the name GAINS a hundred points on every pushed screen.
 * And the swap is the same argument the regular window already makes two
 * paragraphs above: the leading slot holds whatever best answers «where am I»,
 * and on a screen you arrived at, that is «and how do I leave».
 *
 * The studio's name stays in both shapes, because it is still the answer to the
 * question this row exists for.
 */
export function StudioHeader({ studio }: { studio: string | null }) {
  const { colors, space, type, border, touch } = useTheme();
  const { isRegular } = useLayout();
  const back = useBack();
  const quiet = { color: colors.mutedForeground } as const;

  return (
    <View style={{ backgroundColor: colors.background }}>
      <SafeAreaView
        edges={['left', 'right']}
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          paddingLeft: space.lg,
          paddingRight: space.lg,
          paddingVertical: space.md,
          borderBottomWidth: border.hairline,
          borderBottomColor: colors.border,
          backgroundColor: colors.background,
        }}
      >
        {back ? <BackControl onPress={back.go} /> : null}
        {back || isRegular ? null : (
          <>
            <Text style={[type.meta, quiet]}>AERSET</Text>
            <Text style={[type.meta, quiet]}>{'  ·  '}</Text>
            <Text style={[type.meta, quiet]}>Studio</Text>
            <Text style={[type.meta, quiet]}>{'  ·  '}</Text>
          </>
        )}
        <Text
          numberOfLines={1}
          // Explicit, and not left to the default: `tail` is what puts the
          // ellipsis where the gutter guarantees it can be seen. `head` or
          // `middle` would hide the distinctive half of a studio's name, which is
          // the front of it.
          ellipsizeMode="tail"
          style={[type.meta, { color: colors.foreground, flexShrink: 1 }]}
          accessibilityLabel={studio ?? undefined}
        >
          {studio ?? '—'}
        </Text>
        {/* The gutter, now that something lives in it. `flexGrow` and a minimum of
          one thumb: flexbox is what guarantees the name cannot run underneath the
          bell — which is what the fixed 68 pt was standing in for while the
          trailing action did not exist yet — and the minimum is what stops a very
          long studio name pushing the bell against the edge of the safe area. */}
        <View style={{ flexGrow: 1, minWidth: touch }} />
        {isRegular ? null : <NoticeBell />}
      </SafeAreaView>
    </View>
  );
}
