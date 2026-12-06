// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from 'react';
import { Text, TextInput, View } from 'react-native';
import type { ImportMessages } from '@/i18n/messages';
import { useTheme } from '@/theme/useTheme';
import { SectionHeader, StudioButton } from '@/ui';

/**
 * The two things the import screen cannot be driven into from a laptop, and
 * NOTHING ELSE.
 *
 * ## Why this exists at all
 *
 * The document picker is a system view: `xcrun simctl` cannot tap it, and the
 * simulator's Files app cannot reach the Mac's disk, so on a simulator there is
 * no way to put a record into this screen. Two actions cover the two halves that
 * therefore go unlooked-at:
 *
 * - **«Seguir los últimos trabajos del estudio»** takes job ids and writes them
 *   through the same `rememberJobs` a real upload uses, so the resume path — the
 *   one that makes leaving the screen safe — is exercised with REAL jobs of the
 *   local studio (upload a record with the API's own script, read the ids back).
 *   It is the pending-list path and not a fixture: a fake job would prove that
 *   the card renders and nothing about the storage.
 * - **«Medir el envío multipart»** hands the batch route one tiny part, which is
 *   what measures the transport described in `src/import/api.ts`'s header. The API
 *   answers a per-file refusal for it, and that refusal IS the measurement: it
 *   means the body was split into parts, i.e. the boundary was right.
 *
 * ## Why it is a component and not two buttons inside the screen
 *
 * Because `__DEV__` guards it here, once, and a screen that carried the guard
 * inline would grow a second one the day somebody adds a third action. `__DEV__`
 * is a compile-time constant, so a production bundle drops this whole tree.
 *
 * Its Spanish lives in the catalogue for the reason `DevMessages` writes down: the
 * alternative is Spanish inside a `.tsx`, and the rule gets no exception on the
 * screen where following it is inconvenient.
 */
export function DevImportTools({
  copy,
  onFollow,
  onMeasure,
}: {
  copy: ImportMessages;
  onFollow: (jobIds: string[]) => void;
  onMeasure: () => void;
}) {
  const { colors, radius, space, type, border } = useTheme();
  const [raw, setRaw] = useState('');

  if (!__DEV__) return null;

  const ids = raw
    .split(/[\s,]+/)
    .map((value) => value.trim())
    .filter(Boolean);

  return (
    <View style={{ marginTop: space.xxl }}>
      {/* `04` continues the screen's own index (`01`, `02`, `03`), which is the rule
          of #204. In a production bundle this whole tree is dropped, so the index
          reads `01`-`03` there and `01`-`04` on a laptop — a section that only
          exists in development is the one place that is honest. */}
      <SectionHeader n="04" label={copy.devFollow} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.sm }]}>
        {copy.devFollowHint}
      </Text>
      <TextInput
        value={raw}
        onChangeText={setRaw}
        autoCapitalize="none"
        autoCorrect={false}
        multiline
        style={[
          type.mono,
          {
            color: colors.foreground,
            borderWidth: border.regular,
            borderColor: colors.input,
            borderRadius: radius.md,
            padding: space.md,
            minHeight: 72,
          },
        ]}
      />
      <StudioButton
        label={copy.devFollow}
        variant="outline"
        disabled={ids.length === 0}
        onPress={() => onFollow(ids)}
        style={{ marginTop: space.sm }}
      />
      <StudioButton
        label={copy.devMeasure}
        variant="outline"
        onPress={onMeasure}
        style={{ marginTop: space.sm }}
      />
    </View>
  );
}
