// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Escanear equipo» in Rodando on the phone and the tablet (issue #371).
 *
 * The SAME decision the browser makes (`packages/live-core/scan.ts`, through
 * `./core`): a scanned label's text names a piece, the shoot's kit line for that
 * piece is found among the lines the device holds (offline too), and:
 *
 * - a line to tick goes through `markHere`, the SAME write as a tap — a normal
 *   checklist event with its `occurred_at`, queued in the package with no signal;
 * - already ticked, not assigned, not one of our labels: SAID, nothing written;
 * - a code of ours not on the shoot is NAMED when there is a signal (the API looks
 *   it up under RLS; another studio's code is the same 404 as nobody's).
 *
 * The camera is `expo-camera`'s `CameraView`, the one «Enlazar la app» already
 * uses (and whose permission string now names the kit labels too). The viewfinder
 * fires on every frame the code is in view, so a text is let through once per
 * window (`scanGate`). Typing the code printed under the QR is always there: a
 * simulator, a refused permission or a scuffed label still has a way.
 *
 * Words never past «está aquí» (#223).
 */
import { CameraView, useCameraPermissions } from 'expo-camera';
import { useMemo, useRef, useState } from 'react';
import { Modal, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import type { LiveMessages } from '@/i18n/messages';
import { useTheme } from '@/theme/useTheme';
import { Checkbox, Field, StudioButton } from '@/ui';
import { scanGate, scanOutcome } from './core';
import type { LiveChecklistItem, ScannedPiece } from './model';
import type { TickResult } from './useRodando';

type Said = { tone: 'ok' | 'info' | 'warn'; text: string } | null;

function fill(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? `{${key}}`));
}

export function KitScanner({
  visible,
  lines,
  words,
  online,
  markHere,
  lookupPiece,
  onClose,
  fixtureSaid = null,
}: {
  visible: boolean;
  lines: LiveChecklistItem[];
  words: LiveMessages;
  online: boolean;
  markHere(line: LiveChecklistItem): Promise<TickResult>;
  lookupPiece(code: string): Promise<ScannedPiece | null>;
  onClose(): void;
  /** DEVELOPMENT ONLY: a frozen sentence for screenshots. */
  fixtureSaid?: Said;
}) {
  const t = words.scan;
  const { colors, radius, space, type, border } = useTheme();
  const [permission, requestPermission] = useCameraPermissions();
  const [said, setSaid] = useState<Said>(fixtureSaid);
  const [typed, setTyped] = useState('');
  const gate = useMemo(() => scanGate(), []);
  const linesRef = useRef(lines);
  linesRef.current = lines;
  const here = lines.filter((l) => l.state === 'DONE').length;
  const cameraAvailable = Platform.OS !== 'web';

  async function handle(text: string) {
    if (!gate(text, Date.now())) return;
    const outcome = scanOutcome(linesRef.current, text);
    if (outcome.kind === 'unreadable') {
      setSaid({ tone: 'warn', text: t.unreadable });
      return;
    }
    if (outcome.kind === 'already') {
      setSaid({ tone: 'info', text: fill(t.already, { label: outcome.line.label }) });
      return;
    }
    if (outcome.kind === 'not_assigned') {
      const piece =
        online && outcome.ref.kind === 'code' ? await lookupPiece(outcome.ref.code) : null;
      setSaid({
        tone: 'warn',
        text: piece
          ? fill(t.notAssignedNamed, { name: `${piece.brand ?? ''} ${piece.model}`.trim() })
          : t.notAssigned,
      });
      return;
    }
    const result = await markHere(outcome.line);
    const template = result === 'failed' ? t.failed : result === 'queued' ? t.queued : t.ticked;
    setSaid({
      tone: result === 'failed' ? 'warn' : 'ok',
      text: fill(template, { label: outcome.line.label }),
    });
  }

  function submit() {
    const text = typed.trim();
    if (!text) return;
    void handle(text);
    setTyped('');
  }

  const toneColour =
    said?.tone === 'ok' ? colors.ok : said?.tone === 'warn' ? colors.warn : colors.info;

  return (
    <Modal
      visible={visible}
      animationType="slide"
      presentationStyle="pageSheet"
      onRequestClose={onClose}
    >
      <View style={{ flex: 1, backgroundColor: colors.background }} testID="kit-scanner">
        <View
          style={{
            flexDirection: 'row',
            alignItems: 'flex-start',
            gap: space.md,
            padding: space.lg,
            borderBottomWidth: border.hairline,
            borderBottomColor: colors.border,
          }}
        >
          <View style={{ flex: 1 }}>
            <Text style={[type.heading, { color: colors.foreground }]} accessibilityRole="header">
              {t.title}
            </Text>
            <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.xs }]}>
              {fill(t.count, { here, total: lines.length })}
            </Text>
          </View>
          <StudioButton label={t.close} variant="outline" onPress={onClose} />
        </View>
        <ScrollView
          contentContainerStyle={{ padding: space.lg, gap: space.md }}
          keyboardShouldPersistTaps="handled"
        >
          {lines.length === 0 ? (
            <Text style={[type.body, { color: colors.foreground }]}>{t.noKit}</Text>
          ) : (
            <>
              {cameraAvailable && permission?.granted ? (
                <View
                  style={[
                    styles.viewfinder,
                    {
                      borderRadius: radius.lg,
                      borderColor: colors.border,
                      borderWidth: border.regular,
                    },
                  ]}
                >
                  <CameraView
                    style={StyleSheet.absoluteFill}
                    barcodeScannerSettings={{ barcodeTypes: ['qr'] }}
                    onBarcodeScanned={({ data }) => void handle(data)}
                  />
                </View>
              ) : null}
              {cameraAvailable && permission?.granted ? (
                <Text style={[type.caption, { color: colors.mutedForeground }]}>{t.pointHint}</Text>
              ) : cameraAvailable && permission && !permission.canAskAgain ? (
                <Text style={[type.caption, { color: colors.mutedForeground }]}>
                  {t.cameraDenied}
                </Text>
              ) : cameraAvailable ? (
                <View style={{ gap: space.sm }}>
                  <Text style={[type.caption, { color: colors.mutedForeground }]}>
                    {t.permissionAsk}
                  </Text>
                  <StudioButton
                    label={t.permissionGrant}
                    variant="outline"
                    onPress={() => void requestPermission()}
                  />
                </View>
              ) : null}

              <Field
                label={t.codeLabel}
                placeholder={t.codePlaceholder}
                value={typed}
                onChangeText={setTyped}
                onSubmitEditing={submit}
                autoCapitalize="characters"
                autoCorrect={false}
                returnKeyType="done"
                mono
              />
              <StudioButton label={t.submit} onPress={submit} disabled={!typed.trim()} />

              <View
                accessibilityLiveRegion="polite"
                style={{
                  minHeight: 24,
                  borderLeftWidth: 4,
                  borderLeftColor: said ? toneColour : 'transparent',
                  paddingLeft: space.sm,
                }}
              >
                <Text style={[type.body, { color: colors.foreground }]} testID="kit-scan-said">
                  {said?.text ?? ''}
                </Text>
              </View>

              <View
                style={{
                  borderWidth: border.hairline,
                  borderColor: colors.border,
                  borderRadius: radius.lg,
                }}
              >
                {lines.map((line, index) => (
                  <Pressable
                    key={line.id}
                    accessibilityRole="checkbox"
                    accessibilityState={{ checked: line.state === 'DONE' }}
                    accessibilityLabel={line.label}
                    onPress={() => {
                      if (line.state !== 'DONE') void markHere(line);
                    }}
                    style={{
                      flexDirection: 'row',
                      alignItems: 'center',
                      gap: space.sm,
                      minHeight: 44,
                      paddingHorizontal: space.md,
                      borderTopWidth: index === 0 ? 0 : border.hairline,
                      borderTopColor: colors.border,
                    }}
                  >
                    <Checkbox checked={line.state === 'DONE'} />
                    <Text style={[type.body, { flex: 1, color: colors.foreground }]}>
                      {line.label}
                    </Text>
                    <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                      {line.state === 'DONE' ? t.here : t.pending}
                    </Text>
                  </Pressable>
                ))}
              </View>
            </>
          )}
          <Text style={[type.caption, { color: colors.mutedForeground }]}>{t.scope}</Text>
        </ScrollView>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  viewfinder: { height: 260, overflow: 'hidden' },
});
