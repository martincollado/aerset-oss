// SPDX-License-Identifier: AGPL-3.0-or-later
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { formatDate } from '@/format';
import type { ExpiringDocument } from '@/papers/model';
import { EXPIRY_HORIZON_DAYS, summaryTone } from '@/papers/model';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { expirySummary, firstBlockedShoot, panelNumeral, papersLine } from '@/today/panel';
import { Chip, Notice, SectionHeader } from '@/ui';

/**
 * `05 · PAPELES` — «2 caducados · 1 caduca pronto», with its tone, or «Todo en
 * vigor».
 *
 * ## Why «todo en vigor» is SAID and not left as an empty block
 *
 * The tempting rule is to hide the block when nothing is expiring, and it is the
 * wrong one: this is the screen where somebody checks whether the paperwork covers
 * the day, and silence is not an answer to that question — it is the same screen
 * whether the papers are in order or the read failed. `DESIGN.md` says say it, so
 * an `ok` chip says it, with the window it is true over: ninety days, the studio's
 * own (`@/papers/model`), and never a paper filed with no date, which this count
 * cannot see.
 *
 * ## `blocks_shoot_on` earns its own line
 *
 * It is the one field only `/v1/documents/expiring` can fill in — it crosses the
 * expiry with the shoot calendar, which the phone does not read — and on a panel
 * whose first block is today's shoot it is the sentence that closes the circle.
 * The earliest one is printed, because it is the one that bites first.
 */
export function PapersBlock({
  revision,
  onTransport,
}: {
  revision: number;
  onTransport: (failed: boolean) => void;
}) {
  const { client, copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [rows, setRows] = useState<ExpiringDocument[] | null>(null);
  const [failed, setFailed] = useState(false);

  const read = useCallback(async () => {
    try {
      const { data } = await client.GET('/v1/documents/expiring', {
        // The SAME window `/studio/documentos` asks for. Two thresholds would
        // paint one paper `warn` here and `ok` there.
        params: { query: { within_days: EXPIRY_HORIZON_DAYS } },
      });
      setRows(data ?? null);
      setFailed(!data);
      onTransport(false);
    } catch {
      setRows(null);
      setFailed(true);
      onTransport(true);
    }
  }, [client, onTransport]);

  // `revision` is a TRIGGER and not an input: the effect does not read it, and
  // every bump of it — a focus, a pull — is what has to make this block fresh.
  // Removing it would leave the block frozen at whatever it read on mount, which
  // is precisely the failure `field.tsx` writes down about a phone not reloading.
  // biome-ignore lint/correctness/useExhaustiveDependencies: see just above.
  useEffect(() => {
    void read();
  }, [read, revision]);

  const today = new Date();
  const summary = rows ? expirySummary(rows, today) : null;
  const tone = summary ? summaryTone(summary) : 'ok';
  const blocked = rows ? firstBlockedShoot(rows) : null;

  return (
    <View style={{ marginBottom: space.xl }}>
      <SectionHeader
        n={panelNumeral('papers')}
        label={copy.today.papersLabel}
        actionLabel={copy.today.openPapers}
        onAction={() => router.push('/(app)/studio/papeles')}
      />

      {failed ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={copy.today.papersFailed}
          actionLabel={copy.today.retry}
          onAction={() => void read()}
        />
      ) : summary === null ? null : tone === 'ok' ? (
        <Chip label={copy.papers.summaryAllValid} tone="ok" />
      ) : (
        <Notice
          tone={tone}
          kicker={copy.papers.summaryKicker}
          title={papersLine(summary, copy.papers)}
          {...(blocked
            ? { description: `${copy.papers.blocksShootBefore}${formatDate(blocked, locale)}` }
            : {})}
        />
      )}

      {failed || summary === null ? null : (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
          {copy.today.papersHorizon}
        </Text>
      )}
    </View>
  );
}
