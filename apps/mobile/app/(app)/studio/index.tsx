// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useRouter } from 'expo-router';
import { ChevronRight } from 'lucide-react-native';
import { Text, View } from 'react-native';
import { useSession } from '@/session/SessionProvider';
import { everyEntry, groupNumeral, STUDIO_GROUPS, type StudioEntry } from '@/studio/sections';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  CONTENT_MAX_WIDTH,
  columnsFor,
  Grid,
  Notice,
  PageHeader,
  Screen,
  SectionHeader,
  StudioHeader,
  useLayout,
} from '@/ui';

/**
 * THE STUDIO'S OTHER SECTIONS, as a list of cards.
 *
 * ## What it mirrors
 *
 * `apps/web/src/lib/studio-nav.ts` — the studio's own map — group by group and in
 * its order. On the web that table is a row of four labels with a second row of
 * siblings once you are inside one; on a phone there is no room for two rows of
 * chrome, so it becomes a screen: the groups are the numbered sections and each
 * section's entries are cards. `src/studio/sections.ts` holds the table and says
 * what is deliberately missing from it and why.
 *
 * ## A section with no screen says so, and is not a target
 *
 * Ten of the thirteen entries have no route on the phone yet. They are painted
 * with a `Chip` «En camino» and are NOT pressable — `DESIGN.md`'s honesty rule:
 * «un CTA a una puerta cerrada es peor que decir que la puerta está cerrada». The
 * `neutral` tone is the one that says it, and it is deliberate: there is nothing
 * wrong here and nothing that stops anybody flying, so `warn` and `destructive`
 * would both invent a severity. Where they DO open is said once, in a `neutral`
 * notice at the top, instead of on ten rows.
 *
 * ## The `Href` cast, and why it is one line and not thirteen
 *
 * The table holds plain strings because `expo-router`'s typed hrefs come out of a
 * generated, git-ignored file that does not exist in CI and that, mid-wave,
 * describes whichever screens are on disk. The whole reasoning is in
 * `sections.ts`; what matters here is that the cast happens exactly once, on the
 * one line that pushes, so a route that stops existing shows up as a failed
 * navigation and never as a type that quietly widened.
 *
 * ## On a regular window each group becomes a GRID (wave 69m)
 *
 * Thirteen full-width rows down a 1180 pt display is a column of buttons with
 * nine tenths of the line empty, and — because the groups are what the numerals
 * name — a reader has to scroll past a whole group to find out there is another
 * one. `Grid` lays each group's entries out two or three across, so the map of
 * the studio is a map again: the numbered headings stay exactly where they were
 * and what changes is how many entries fit under each.
 *
 * The screen asks for `wide`, so the cards take the window; the lead paragraph
 * keeps the reading measure on its own, because it is the only prose here.
 * **On a compact window `Grid` renders its children bare** — no wrapper, no
 * style — so this screen's suite still passes with no edit at all.
 */
export default function StudioIndexScreen() {
  const { copy, state } = useSession();
  const { colors, space, type, touch } = useTheme();
  const router = useRouter();
  const layout = useLayout();
  /**
   * How many entries fit across, asked ONCE and reused: `Grid` computes it too,
   * from the same pure function and the same window, and what this copy decides
   * is the one thing the grid cannot — that a card in a grid drops the bottom
   * margin it carries in a column, because there the gap belongs to the grid.
   */
  const columns = columnsFor(layout);

  const pending = everyEntry().filter((entry) => entry.route === null).length;

  function open(entry: StudioEntry) {
    if (!entry.route) return;
    router.push(entry.route as Href);
  }

  return (
    <Screen
      wide={layout.isRegular}
      header={<StudioHeader studio={state.status === 'linked' ? state.studio : null} />}
    >
      <PageHeader n="01" kicker={copy.studio.kicker} title={copy.studio.title} />

      {/* The one paragraph on this screen, so the one thing that keeps the
          reading measure while the cards below take the whole window. */}
      <Text
        style={[
          type.caption,
          { color: colors.mutedForeground, marginBottom: space.xl },
          layout.isRegular ? { maxWidth: CONTENT_MAX_WIDTH } : null,
        ]}
      >
        {copy.studio.lead}
      </Text>

      {/* Said ONCE. Ten rows each carrying the same sentence is how a sentence
          stops being read — and the rows already carry the chip that names the
          state. */}
      {pending > 0 ? (
        <Notice tone="neutral" kicker={copy.studio.soonKicker} title={copy.studio.soonBody} />
      ) : null}

      {STUDIO_GROUPS.map((group, index) => (
        <View key={group.key} style={{ marginTop: space.xl }}>
          <SectionHeader n={groupNumeral(index)} label={copy.studio.groups[group.key]} />
          <Grid>
            {group.entries.map((entry) => {
              const Icon = entry.icon;
              const open_ = entry.route !== null;
              return (
                <Card
                  key={entry.key}
                  {...(open_ ? { onPress: () => open(entry) } : {})}
                  accessibilityLabel={copy.studio.sections[entry.key]}
                  style={{
                    minHeight: touch,
                    marginBottom: columns > 1 ? 0 : space.sm,
                    paddingVertical: space.md,
                    // A card in a grid is as tall as the tallest of its row, so the
                    // chevron of a one-line entry would float in the middle of a
                    // box drawn for a two-line one.
                    ...(columns > 1 ? { flex: 1 } : {}),
                  }}
                >
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.md }}>
                    <Icon
                      size={20}
                      color={open_ ? colors.foreground : colors.mutedForeground}
                      strokeWidth={1.75}
                    />
                    <View style={{ flexShrink: 1, gap: space.xs }}>
                      <Text
                        style={[
                          type.body,
                          { color: open_ ? colors.foreground : colors.mutedForeground },
                        ]}
                      >
                        {copy.studio.sections[entry.key]}
                      </Text>
                      <Text style={[type.caption, { color: colors.mutedForeground }]}>
                        {copy.studio.lines[entry.key]}
                      </Text>
                      {open_ ? null : <Chip label={copy.studio.soon} tone="neutral" />}
                    </View>
                    {/* The chevron is drawn only where there is somewhere to go: an
                      affordance on a row that does nothing is the closed door
                      wearing the look of an open one. */}
                    {open_ ? (
                      <View style={{ marginLeft: 'auto' }}>
                        <ChevronRight size={18} color={colors.mutedForeground} strokeWidth={1.75} />
                      </View>
                    ) : null}
                  </View>
                </Card>
              );
            })}
          </Grid>
        </View>
      ))}
    </Screen>
  );
}
