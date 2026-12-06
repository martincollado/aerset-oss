// SPDX-License-Identifier: AGPL-3.0-or-later
import { CloudOff } from 'lucide-react-native';
import { Text, View } from 'react-native';
import { useTheme } from '@/theme/useTheme';

/**
 * The «no connection» band. It has no equivalent on the web and that is the
 * point: a browser tab that loses the aerial shows a browser error, and a pilot
 * in a field ticking a checklist has to keep working.
 *
 * **It says what happens to the work, not that the network is down.** «Sin
 * conexión» alone leaves the one question that matters unanswered — is what I
 * just ticked lost? — and the honest answer already exists in the catalogue
 * (`field.offlineBanner`): what you tick is kept and sent when it comes back.
 * The queue behind it is `@/offline/queue`, which is pure and tested precisely
 * because that promise cannot be asserted about a component.
 *
 * The tone is `warn` and not `bad`: `destructive` in this system means «this
 * stops you flying», and having no signal does not. It is the `--warn` scale of
 * issue #212 doing its job — «applies and does not stop you».
 *
 * `accessibilityRole="alert"` is deliberate here and NOT on the other tones of
 * `Notice`: this band appears and disappears while somebody is looking at
 * something else, so it is the one case where interrupting is the service.
 */
export function OfflineBanner({ label, visible = true }: { label: string; visible?: boolean }) {
  const { colors, space, type, border } = useTheme();
  if (!visible) return null;
  return (
    <View
      accessible
      accessibilityRole="alert"
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        gap: space.sm,
        paddingHorizontal: space.lg,
        paddingVertical: space.sm,
        backgroundColor: colors.muted,
        borderBottomWidth: border.hairline,
        borderBottomColor: colors.border,
      }}
    >
      <CloudOff size={14} color={colors.warn} strokeWidth={2} />
      <Text style={[type.caption, { color: colors.foreground, flexShrink: 1 }]}>{label}</Text>
    </View>
  );
}
