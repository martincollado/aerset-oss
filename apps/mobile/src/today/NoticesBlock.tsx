// SPDX-License-Identifier: AGPL-3.0-or-later
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { useNoticeCount } from '@/notices/count';
import { kindKicker, relativeTime } from '@/notices/feed';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { latestNotices, NOTICES_ON_PANEL, panelNumeral } from '@/today/panel';
import { Card, Chip, Notice, SectionHeader } from '@/ui';

/** The three fields of a notice this block reads. The list screen reads them all. */
type NoticeRow = {
  id: string;
  kind: string;
  title: string;
  created_at: string;
  read_at: string | null;
};

/**
 * `04 · AVISOS` — how many are unread, and the last three.
 *
 * ## The number and the list come from two different places, on purpose
 *
 * The figure is `useNoticeCount()` — the badge's own count, read from
 * `/v1/notifications/summary` by the provider in the root layout — and the rows
 * are a short read of `/v1/notifications`. It would be cheaper to count the rows,
 * and it would be wrong: this block asks for THREE, so counting them would put a
 * «3 sin leer» on the panel over an inbox holding thirty-six. That is exactly the
 * disagreement `/summary` exists to prevent, and it was measured once already on
 * this product (the bell said 36 while the list said 35).
 *
 * ## The rows are not tappable, and that is the honest version
 *
 * A notice's `href` is written for the studio and only three of them have a screen
 * on this phone (`feed.ts::phoneRoute`), so a card that opened «this notice»
 * would lead nowhere for most of them. One action, «ver todos», to the screen that
 * knows how to answer each kind — including saying that one lives in the studio.
 */
export function NoticesBlock({
  revision,
  onTransport,
}: {
  revision: number;
  onTransport: (failed: boolean) => void;
}) {
  const { client, copy } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();
  const count = useNoticeCount();

  const [rows, setRows] = useState<NoticeRow[] | null>(null);
  const [failed, setFailed] = useState(false);

  const read = useCallback(async () => {
    try {
      const { data } = await client.GET('/v1/notifications', {
        // `unread_only: false` — the panel says what has HAPPENED, which includes
        // what somebody already read. The unread figure is beside it.
        params: { query: { unread_only: false, limit: NOTICES_ON_PANEL } },
      });
      setRows(data ? latestNotices(data as NoticeRow[]) : null);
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

  const unread = count?.unread ?? 0;

  return (
    <View style={{ marginBottom: space.xl }}>
      <SectionHeader
        n={panelNumeral('notices')}
        label={copy.today.noticesLabel}
        actionLabel={copy.today.allNotices}
        onAction={() => router.push('/notices')}
      />

      {unread > 0 ? (
        <View style={{ marginBottom: space.md }}>
          <Chip label={`${unread} ${copy.notices.unread}`} tone="warn" />
        </View>
      ) : null}

      {failed ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={copy.today.noticesFailed}
          actionLabel={copy.today.retry}
          onAction={() => void read()}
        />
      ) : rows && rows.length === 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {copy.today.noticesNone}
        </Text>
      ) : (
        (rows ?? []).map((row) => {
          const kicker = kindKicker(row.kind, copy.notices);
          return (
            <Card key={row.id} style={{ marginBottom: space.sm, paddingVertical: space.md }}>
              <Text
                style={[
                  // A class this phone does not know prints ITSELF, in the mono
                  // register — the rule `feed.ts` writes down. A bell that
                  // swallowed an unknown kind would be neither ugly nor true.
                  kicker.code ? type.monoSmall : type.metaXs,
                  { color: colors.mutedForeground },
                ]}
              >
                {kicker.text}
                {' · '}
                {relativeTime(row.created_at, copy.notices)}
              </Text>
              <Text
                style={[
                  type.body,
                  {
                    color: row.read_at ? colors.mutedForeground : colors.foreground,
                    marginTop: space.xs,
                  },
                ]}
              >
                {row.title}
              </Text>
            </Card>
          );
        })
      )}
    </View>
  );
}
