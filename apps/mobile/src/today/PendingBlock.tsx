// SPDX-License-Identifier: AGPL-3.0-or-later
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { type PendingJob, readPending } from '@/import/pending';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { panelNumeral } from '@/today/panel';
import { Notice, Row, SectionHeader } from '@/ui';

/**
 * `06 · PENDIENTE` — what is waiting ON THIS PHONE, and it is the only block that
 * is not about the studio.
 *
 * Two things live here and they are the two the app can hold on its own:
 *
 * - **Imports nobody has confirmed.** `@/import/pending` keeps the job ids in
 *   `AsyncStorage` precisely so a read that finished while the screen was locked
 *   is not lost; without a line on the home screen, a proposal sitting on the
 *   server is reachable only by whoever remembers to open that tab. The file was
 *   uploaded and the money was spent at DJI — that is worth a line.
 * - **Checklist ticks that have not reached the API.** The figure comes DOWN from
 *   the screen rather than being read again here: the checklist above owns the
 *   queue, and a second reader of `AsyncStorage` on the same screen is a second
 *   number that can disagree with the chip four blocks up.
 *
 * With neither, it says so. An empty block would leave the panel ending in
 * silence, and «nada esperando» is the answer somebody came for.
 */
export function PendingBlock({
  unsentTicks,
  revision,
  onTransport,
}: {
  /** Queued ticks for the shoot on screen, counted by the checklist block. */
  unsentTicks: number;
  revision: number;
  /**
   * Declared for the shape every block shares, and this one can never raise it:
   * `AsyncStorage` is not the wire. A read that fails is empty and says so.
   */
  onTransport: (failed: boolean) => void;
}) {
  const { copy, queueStorage } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [jobs, setJobs] = useState<PendingJob[] | null>(null);
  const [failed, setFailed] = useState(false);

  const read = useCallback(async () => {
    try {
      setJobs(await readPending(queueStorage));
      setFailed(false);
    } catch {
      // `readPending` already answers `[]` for an unreadable file; this catches a
      // storage that throws, which is a different failure and not the wire's.
      setJobs(null);
      setFailed(true);
    }
    onTransport(false);
  }, [onTransport, queueStorage]);

  // `revision` is a TRIGGER and not an input: the effect does not read it, and
  // every bump of it — a focus, a pull — is what has to make this block fresh.
  // Removing it would leave the block frozen at whatever it read on mount, which
  // is precisely the failure `field.tsx` writes down about a phone not reloading.
  // biome-ignore lint/correctness/useExhaustiveDependencies: see just above.
  useEffect(() => {
    void read();
  }, [read, revision]);

  const imports = jobs?.length ?? 0;
  const nothing = !failed && imports === 0 && unsentTicks === 0;

  return (
    <View style={{ marginBottom: space.xl }}>
      <SectionHeader
        n={panelNumeral('pending')}
        label={copy.today.pendingLabel}
        {...(imports > 0
          ? {
              actionLabel: copy.today.openImports,
              onAction: () => router.push('/(app)/flights/import'),
            }
          : {})}
      />

      {failed ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.today.pendingFailed}
          actionLabel={copy.today.retry}
          onAction={() => void read()}
        />
      ) : nothing ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {copy.today.pendingNothing}
        </Text>
      ) : (
        <>
          {imports > 0 ? (
            <Row
              label={imports === 1 ? copy.today.pendingImportsOne : copy.today.pendingImportsMany}
              value={`${imports}`}
              stacked={false}
              divider={unsentTicks > 0}
            />
          ) : null}
          {unsentTicks > 0 ? (
            <Row
              label={copy.today.pendingTicks}
              value={`${unsentTicks}`}
              stacked={false}
              divider={false}
            />
          ) : null}
        </>
      )}
    </View>
  );
}
