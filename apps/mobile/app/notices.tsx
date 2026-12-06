// SPDX-License-Identifier: AGPL-3.0-or-later
import * as Linking from 'expo-linking';
import { Redirect, useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { refusalText } from '@/api/client';
import { useNoticeCount } from '@/notices/count';
import { isBillingNotice, kindKicker, phoneRoute, relativeTime, studioUrl } from '@/notices/feed';
import { readPushFacts } from '@/notices/push';
import { type PushState, pushNudge, pushState } from '@/notices/push-state';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  EmptyState,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Screen,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * The bell's list: both fronts, newest first, and what a tap can actually do.
 *
 * The register is `/studio/notificaciones`: the studio's warnings and the person's
 * own merged into one list (the API does the merging — two tables, two frontiers,
 * `routes/notifications.py`), each row saying which SECTION it is about, when, and
 * whether it has been read. Marking one read is explicit, because a warning that
 * vanishes on sight is a warning that was never delivered.
 *
 * ## Why it lives at the ROOT and not under `(app)`
 *
 * The bell is chrome, not a section. `app/(app)/` is a `Tabs` navigator whose bar
 * is drawn from `state.routes`, so a file added there becomes a FOURTH TAB — with
 * no icon, labelled `notices`, next to the logbook and the field. A screen reached
 * from the header of every other screen is not a peer of those three, and pushing
 * it on the root stack is also how it BEHAVES: it covers the tabs and pops back to
 * wherever the bell was rung.
 *
 * The address is identical either way — `(app)` is a route GROUP and contributes
 * nothing to the URL — so `/notices` and the deep link `exp://…/--/notices` mean
 * the same thing here as they would there.
 *
 * The credential gate is repeated here for the same reason: `(app)/_layout.tsx`
 * holds it for the tabs and this screen is outside them, so it makes its own check.
 * One line, and the alternative is a list that renders empty for somebody who is
 * not linked.
 *
 * ## What a tap does, and the third case is the interesting one
 *
 * Marking read comes FIRST and always, because it is the part that is true
 * whatever happens next. Then: a notice whose `href` this app has a screen for is
 * navigated to; one that does not — most of the studio — gets a sentence and the
 * address, because a tap that appears to do nothing is worse than one that
 * explains where the thing lives. With no `EXPO_PUBLIC_STUDIO_URL` there is no
 * address to offer and the sentence names the path instead: a button that leads
 * nowhere is worse than no button (`feed.ts::studioBaseUrl`).
 */

/** What `GET /v1/notifications` answers, per row. */
type NoticeRow = {
  id: string;
  kind: string;
  severity: string;
  title: string;
  body: string | null;
  href: string | null;
  created_at: string;
  read_at: string | null;
};

export default function NoticesScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type, font } = useTheme();
  const router = useRouter();
  /**
   * The badge in the header, so it can be told when this screen changes it.
   *
   * The provider refreshes on every navigation and on every return to the
   * foreground, and neither of those happens here: marking something read leaves
   * the path exactly where it was. Measured on the simulator on 2026-09-10 — the
   * list said «35 sin leer» over a bell that still said 36, which is precisely the
   * disagreement `/v1/notifications/summary` exists to avoid.
   */
  const count = useNoticeCount();

  const [rows, setRows] = useState<NoticeRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [busy, setBusy] = useState(false);
  /** The notice whose `href` lives in the studio, once somebody has tapped it. */
  const [elsewhere, setElsewhere] = useState<NoticeRow | null>(null);
  /**
   * Whether this handset is going to ring, read on every visit.
   *
   * Here and not only in Ajustes because of what wave 21/09 measured on a real
   * phone: a reinstall of an ALREADY linked app cold-starts linked, `PushGate`
   * correctly does not ask, and the only sentence saying the permission was never
   * given sat in a row nobody had a reason to open. The list that exists to say
   * «something is waiting» is the one place that can also say «and this phone
   * will not wake you for it».
   */
  const [push, setPush] = useState<PushState | null>(null);

  const load = useCallback(async () => {
    try {
      // `unread_only=false`: this is the whole list and not the backlog. The badge
      // counts the unread and this screen is where somebody comes to see what has
      // happened, including what they have already seen — which is the studio's
      // own reading of its inbox.
      const {
        data,
        error: failed,
        response,
      } = await client.GET('/v1/notifications', {
        params: { query: { unread_only: false, limit: 100 } },
      });
      if (failed || !data) {
        setError(refusalText(failed, copy.notices.failed));
        setOffline(false);
        if (response?.status) setRows((current) => current ?? []);
        return;
      }
      // Nothing about paying is drawn on the phone: see `isBillingNotice`.
      setRows((data as NoticeRow[]).filter((row) => !isBillingNotice(row.kind)));
      setError(null);
      setOffline(false);
    } catch {
      // A transport failure REJECTS out of `openapi-fetch` — the rule this app
      // learned once and applies everywhere. It is a band and not a red screen:
      // what is on display is the last list that WAS read.
      setOffline(true);
      setRows((current) => current ?? []);
    }
  }, [client, copy]);

  /**
   * The push state, folded by the pure module. It NEVER throws and it never
   * blocks the list: a handset whose state cannot be read shows no nudge, which
   * is the same thing it showed before this existed.
   */
  const readPush = useCallback(async () => {
    try {
      const { data } = await client.GET('/v1/devices/push-token');
      setPush(
        pushState(await readPushFacts(data?.registered ?? false, data?.notices_by_push ?? true)),
      );
    } catch {
      setPush(null);
    }
  }, [client]);

  const loader = useRef(load);
  loader.current = load;
  const pushLoader = useRef(readPush);
  pushLoader.current = readPush;
  useFocusEffect(
    useCallback(() => {
      void loader.current();
      void pushLoader.current();
    }, []),
  );

  /** One marked read, in the list and in the database. Idempotent both sides. */
  const markRead = useCallback(
    async (row: NoticeRow) => {
      if (row.read_at) return;
      // The list moves FIRST: the row is already read as far as the person who
      // just tapped it is concerned, and waiting for a round trip to show that is
      // how a tap comes to feel broken on a bad line.
      setRows(
        (current) =>
          current?.map((each) =>
            each.id === row.id ? { ...each, read_at: new Date().toISOString() } : each,
          ) ?? current,
      );
      try {
        await client.POST('/v1/notifications/{notification_id}/read', {
          params: { path: { notification_id: row.id } },
        });
        count?.refresh();
      } catch {
        // Left as it looks. The next focus re-reads the truth, and the cost of
        // being wrong here is one row that reappears unread.
      }
    },
    [client, count],
  );

  async function open(row: NoticeRow) {
    await markRead(row);
    const route = phoneRoute(row.href);
    if (route) {
      setElsewhere(null);
      router.push(route as never);
      return;
    }
    setElsewhere(row);
  }

  async function markAll() {
    setBusy(true);
    try {
      await client.POST('/v1/notifications/read-all');
      await load();
      count?.refresh();
    } catch {
      setOffline(true);
    } finally {
      setBusy(false);
    }
  }

  if (state.status === 'loading') return <Loading label={copy.common.loading} />;
  if (state.status !== 'linked') return <Redirect href="/link" />;
  if (rows === null) return <Loading label={copy.common.loading} />;

  const unread = rows.filter((row) => !row.read_at).length;
  const address = studioUrl(elsewhere?.href);

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.studio} />
          <OfflineBanner label={copy.notices.offlineBanner} visible={offline} />
        </>
      }
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          tintColor={colors.mutedForeground}
          onRefresh={() => {
            setRefreshing(true);
            void load().finally(() => setRefreshing(false));
          }}
        />
      }
    >
      <PageHeader n="01" kicker={copy.notices.kicker} title={copy.notices.title} />

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.notices.retry}
          onAction={() => void load()}
        />
      ) : null}

      {/* «Este teléfono no suena». `info` and not `warn`: nothing is broken, a
          channel is simply off — and the tap goes to Ajustes, which is where the
          sentence for each of the three states already lives, even the one whose
          button then leaves for the OS. */}
      {(() => {
        const nudge = pushNudge(push, copy.notices);
        if (!nudge) return null;
        return (
          <Notice
            tone="info"
            kicker={nudge.kicker}
            title={nudge.title}
            actionLabel={nudge.action}
            onAction={() => router.push('/settings')}
          />
        );
      })()}

      {/* The count and the quiet way to clear it. The number is the LIST's own —
          the badge in the header counts the same thing from the database, and the
          two agree because this screen re-reads on focus. */}
      {rows.length > 0 ? (
        <View
          style={{
            flexDirection: 'row',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: space.md,
            marginBottom: space.lg,
          }}
        >
          <Text style={[type.monoSmall, { color: colors.foreground }]}>
            {unread} {copy.notices.unread}
          </Text>
          {/* The one verb this screen has. Everything else here READS, and a
              screen whose only action wears the secondary level is a screen that
              never says what it is for — rule (a). */}
          {unread > 0 ? (
            <StudioButton
              label={busy ? copy.notices.markingAll : copy.notices.markAll}
              busy={busy}
              onPress={() => void markAll()}
            />
          ) : null}
        </View>
      ) : null}

      {/* «Esto vive en el estudio»: the notice about a notice. `info` and not
          `warn` — nothing is wrong, there is simply a screen this app does not
          have — and the address is offered only when somebody told us where the
          studio is. */}
      {elsewhere ? (
        <Notice
          tone="info"
          kicker={copy.notices.inTheStudio}
          title={copy.notices.inTheStudioBody}
          description={address || (elsewhere.href ?? undefined)}
          {...(address
            ? {
                actionLabel: copy.notices.openInStudio,
                onAction: () => void Linking.openURL(address),
              }
            : {})}
        />
      ) : null}

      {rows.length === 0 && !error ? (
        <EmptyState title={copy.notices.empty} description={copy.notices.emptyBody} />
      ) : null}

      {rows.map((row) => {
        const fresh = !row.read_at;
        const kicker = kindKicker(row.kind, copy.notices);
        return (
          <Card
            key={row.id}
            onPress={() => void open(row)}
            // The state travels in the label because `Card` publishes
            // `accessibilityRole="button"` and takes no state, so a screen reader
            // would announce a read and an unread notice identically.
            accessibilityLabel={fresh ? `${row.title} · ${copy.notices.unread}` : row.title}
            style={{ marginBottom: space.sm }}
          >
            <View
              style={{
                flexDirection: 'row',
                alignItems: 'baseline',
                justifyContent: 'space-between',
                gap: space.md,
              }}
            >
              <Text
                numberOfLines={1}
                style={[
                  type.meta,
                  {
                    // INK and WEIGHT, never colour: `DESIGN.md`, the same decision
                    // `TabBar` takes for the active tab. A `warn` kicker here
                    // would say «this one is wrong» about a notice that is merely
                    // new, and would leave nothing to say when one really is.
                    color: fresh ? colors.foreground : colors.mutedForeground,
                    fontFamily: kicker.code || fresh ? font.monoStrong : font.mono,
                    flexShrink: 1,
                  },
                ]}
              >
                {kicker.text}
              </Text>
              <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                {relativeTime(row.created_at, copy.notices)}
              </Text>
            </View>
            <Text
              style={[
                // The display face for an unread one and the running text for a
                // read one: the second half of «ink and weight», and the only
                // pair of faces this kit has that can carry emphasis without
                // inventing a colour.
                fresh ? type.heading : type.body,
                {
                  color: fresh ? colors.foreground : colors.mutedForeground,
                  marginTop: space.xs,
                },
              ]}
            >
              {row.title}
            </Text>
            {row.body ? (
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
                {row.body}
              </Text>
            ) : null}
          </Card>
        );
      })}
    </Screen>
  );
}
