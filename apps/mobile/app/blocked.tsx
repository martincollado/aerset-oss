// SPDX-License-Identifier: AGPL-3.0-or-later
import { Redirect, useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { RefreshControl, View } from 'react-native';
import { refusalText } from '@/api/client';
import { formatDate } from '@/format';
import { useSession } from '@/session/SessionProvider';
import { type Block, blockedRow } from '@/settings/blocked';
import { dayOf } from '@/spots/sheet';
import { useTheme } from '@/theme/useTheme';
import {
  EmptyState,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Row,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * «USUARIOS BLOQUEADOS» — the only way back from a block (App Review 1.2).
 *
 * Guideline 1.2 asks for a way to block abusive users; a block that could not be
 * undone would be a worse product than no block at all, because the only safe
 * thing to do with an irreversible control is not to press it. So this screen is
 * half of the feature and not a courtesy: the sheet's button says «puedes
 * deshacerlo en Ajustes» and this is what that sentence points at.
 *
 * ## Why it lives at the ROOT and NOT under `(app)/`
 *
 * The same reason `app/notices.tsx` does, and it is a routing fact rather than a
 * preference: `app/(app)/` is a `Tabs` navigator whose bar is drawn from
 * `state.routes`, so a file added there becomes a SIXTH TAB — with no icon,
 * labelled `blocked`, sitting beside Hoy, Volar, Vuelos, Estudio and Ajustes.
 * The five tabs and their order come from `TABS` (`src/ui/TabBar.tsx`) and a
 * screen reached from one row of Ajustes is not a peer of those five.
 *
 * The other two places it could have gone are worse for reasons of their own.
 * Under `(app)/studio/` it would inherit the studio stack — but that subtree is
 * the ORGANISATION's back office, and a block is the PERSON's and has no tenant
 * in it: `community_blocks` hangs off a user and nothing else (migration 0121).
 * And a screen of the studio would be a screen the studio's other members could
 * reasonably expect to read, which is the one thing this list must never be.
 *
 * Pushing it on the root stack is also how it BEHAVES: it covers the tabs and
 * pops back to Ajustes, where the row was. The address is identical either way —
 * `(app)` is a route GROUP and contributes nothing to the URL — so `/blocked`
 * means the same thing here as it would there.
 *
 * The credential gate is repeated here for the same reason `notices.tsx` repeats
 * it: `(app)/_layout.tsx` holds it for the tabs and this screen is outside them.
 *
 * ## What this screen is careful about
 *
 * - **A row with no name is the ORDINARY case**, not a load failure: somebody
 *   with their public page switched off can be blocked, and the API has to hand
 *   this list over through a definer precisely because the feature hides the
 *   blocked person's profile from the blocker. `src/settings/blocked.ts` folds
 *   the three states, so the screen never has to decide what a missing field
 *   means.
 * - **Unblocking re-reads rather than splicing**: `DELETE` is idempotent and a
 *   row that is not there is the state the caller asked for, so the truth comes
 *   from the route and not from arithmetic on a list.
 * - **Nothing here says anything about the other person.** They were not told
 *   they were blocked and they are not told they were unblocked.
 */
export default function BlockedScreen() {
  const { client, copy, locale, state } = useSession();
  const { colors, space } = useTheme();
  const words = copy.blocked;

  const [rows, setRows] = useState<Block[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  /** One transient sentence: what the last gesture did. */
  const [notice, setNotice] = useState<string | null>(null);
  /** The id being undone, so exactly one button spins. */
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const { data, error: failed } = await client.GET('/v1/spots/blocks');
      if (failed || !data) {
        setError(refusalText(failed, words.failed));
        setOffline(false);
        setRows((current) => current ?? []);
        return;
      }
      setRows(data.items);
      setError(null);
      setOffline(false);
    } catch {
      // A transport failure REJECTS out of `openapi-fetch` — the rule this app
      // learned once and applies everywhere. A band and not a red screen: what
      // is on display is the last list that WAS read.
      setOffline(true);
      setRows((current) => current ?? []);
    }
  }, [client, words]);

  const loader = useRef(load);
  loader.current = load;
  useFocusEffect(
    useCallback(() => {
      void loader.current();
    }, []),
  );

  async function unblock(id: string) {
    setBusy(id);
    setNotice(null);
    try {
      const { error: failed } = await client.DELETE('/v1/spots/blocks/{block_id}', {
        params: { path: { block_id: id } },
      });
      if (failed) {
        setNotice(refusalText(failed, words.unblockFailed));
        return;
      }
      // Re-read rather than dropping the row by hand: `DELETE` is idempotent, so
      // the route is the authority on what is left and a list edited here would
      // be a second one.
      await load();
      setNotice(words.unblocked);
    } catch {
      setNotice(copy.common.networkDown);
    } finally {
      setBusy(null);
    }
  }

  if (state.status === 'loading') return <Loading label={copy.common.loading} />;
  if (state.status !== 'linked') return <Redirect href="/link" />;
  if (rows === null) return <Loading label={copy.common.loading} />;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.studio} />
          <OfflineBanner label={words.offlineBanner} visible={offline} />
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
      <PageHeader n="01" kicker={words.kicker} title={words.title} />

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}
      {notice ? <Notice tone="neutral" title={notice} /> : null}

      <SectionHeader n="02" label={words.listLabel} />
      {/* Grey and with no tone: nothing here is wrong. It says the two things
          somebody reading this list needs and cannot see — that only they can
          read it, and that nobody on it has been told. */}
      <Notice title={words.explained} />

      {rows.length === 0 ? (
        <EmptyState title={words.empty} description={words.emptyBody} />
      ) : (
        rows.map((block) => {
          const row = blockedRow(block, words);
          const since = dayOf(block.created_at);
          return (
            <View key={block.id} style={{ marginBottom: space.md }}>
              <Row
                label={since ? `${words.sinceBefore}${formatDate(since, locale)}` : words.listLabel}
                value={row.title}
                mono={row.code}
              />
              {row.handle ? <Row label="handle" value={row.handle} /> : null}
              {/* `row` and not `default`: this belongs to a row of a list, and
                  it is not destructive — it GIVES BACK what a block took away.
                  The danger levels are for the button that blocks, which lives
                  on the spot's sheet. */}
              <StudioButton
                label={busy === block.id ? words.unblocking : words.unblock}
                variant="row"
                busy={busy === block.id}
                onPress={() => void unblock(block.id)}
                style={{ alignSelf: 'flex-start', marginTop: space.sm }}
              />
            </View>
          );
        })
      )}
    </Screen>
  );
}
