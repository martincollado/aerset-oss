// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { type Client, contactLine, portfolioTone, projectCountLabel } from '@/clients/model';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  EmptyState,
  Kicker,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Screen,
  StudioHeader,
} from '@/ui';

/**
 * CLIENTES — the address book, read where the work happens.
 *
 * Mirrors `apps/web/src/pages/studio/clientes/index.astro` with the half that
 * CREATES taken out: that screen's panel is seven fields plus an address and a
 * notes box, i.e. the record of a third party somebody transcribes from an
 * invoice with the invoice in front of them. The phone reads the book and opens
 * one record.
 *
 * ## The `<table>` becomes cards, and the tax id keeps its typeface
 *
 * At 393 pt a five-column table is a card. What does NOT change is that the
 * CIF/NIF is drawn in mono: it is what somebody transcribes into a form or an
 * invoice, and there a `0` cannot be taken for an `O` — the studio's own rule,
 * the same one the registrations and the coordinates already follow.
 *
 * The three ways it can be wrong are the logbook's, deliberately: a refusal
 * keeps whatever is on screen, no line with a book already read raises the band,
 * and no line with nothing read yet is the sentence.
 */
export default function ClientsScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [clients, setClients] = useState<Client[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    try {
      const { data, error: failed } = await client.GET('/v1/clients');
      if (failed || !data) {
        setOffline(false);
        setError(copy.clients.failed);
        return;
      }
      setOffline(false);
      setError(null);
      setClients(data);
    } catch {
      // A transport failure REJECTS out of `openapi-fetch`; the logbook's header
      // says why that is a band and never an uncaught rejection.
      setOffline(true);
    }
  }, [client, copy]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (clients === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const rows = clients ?? [];
  const countLine = `${rows.length} ${
    rows.length === 1 ? copy.clients.countClient : copy.clients.countClients
  }`;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={copy.clients.offlineBanner} visible={offline && rows.length > 0} />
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
      <PageHeader n="01" kicker={copy.clients.kicker} title={copy.clients.title} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
        {copy.clients.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.clients.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={copy.clients.offlineBanner}
          actionLabel={copy.clients.retry}
          onAction={() => void load()}
        />
      ) : null}

      {rows.length === 0 ? (
        error || offline ? null : (
          <EmptyState title={copy.clients.empty} description={copy.clients.emptyBody} />
        )
      ) : (
        <>
          <View style={{ marginBottom: space.md }}>
            <Kicker label={countLine} />
          </View>
          {rows.map((row) => (
            <ClientCard
              key={row.id}
              client={row}
              onPress={() => router.push(`/(app)/studio/clientes/${row.id}` as Href)}
            />
          ))}
        </>
      )}
    </Screen>
  );
}

/**
 * One client, as a card. Top level for the reason `FlightCard` is: a component
 * declared inside another is a new type on every render.
 */
function ClientCard({ client, onPress }: { client: Client; onPress: () => void }) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.clients;

  const contact = contactLine(client);

  return (
    <Card onPress={onPress} accessibilityLabel={client.name} style={{ marginBottom: space.sm }}>
      <Text style={[type.heading, { color: colors.foreground }]}>{client.name}</Text>
      {contact ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {contact}
        </Text>
      ) : null}
      {client.tax_id ? (
        <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {client.tax_id}
        </Text>
      ) : null}

      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        <Chip label={projectCountLabel(client.project_count, words)} />
        <Chip
          label={client.show_in_portfolio ? words.named : words.notNamed}
          tone={portfolioTone(client)}
        />
      </View>
    </Card>
  );
}
