// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { included, type Tenant } from '@/account/plan';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Row,
  Screen,
  SectionHeader,
  StudioHeader,
} from '@/ui';

/**
 * PLAN — which plan this studio is on and what it includes. NOTHING ELSE.
 *
 * ## No price, no other plan, no way to pay: a STORE rule (build 5, 2026-10-01)
 *
 * App Store guideline 3.1.1 forbids an app from showing prices, offers or any
 * call to action — a button, a link, or a sentence saying where or how — for a
 * digital subscription bought outside Apple's in-app purchase; Google Play's
 * payments policy says the same for digital goods. Version 0.4.0 was rejected
 * with this screen still listing the plans above with their price in euros,
 * the founders' offer and «Cambiar de plan», and the owner's answer was «quita
 * precios». So this screen reads ONE route, `GET /v1/tenant`, and paints:
 *
 * - the plan's name;
 * - the counters it includes, with what has been used (`included()`: a cap of 0
 *   is not drawn — a list of what the plan lacks is a sales list without the
 *   price);
 * - the part of the product every studio has, said as something it HAS.
 *
 * Not the subscription status either: «pago pendiente» only makes sense next to
 * the place where one pays, and that place is the one thing this app may not
 * name. `/v1/billing/*` left `src/api/operations.ts` with it, and
 * `src/i18n/no-sale.test.ts` keeps the copy from growing a price back.
 *
 * ## The counters are read off the API and never off a table
 *
 * `src/account/plan.ts` carries the whole argument: a fourth copy of the
 * entitlements on this phone would be born out of step and nothing would say so.
 */
export default function PlanScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();

  const [tenant, setTenant] = useState<Tenant | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    const [row] = await Promise.allSettled([client.GET('/v1/tenant')]);

    if (row.status === 'rejected') {
      // Untouched on purpose: a plan already on screen stays readable when the
      // aerial drops.
      setOffline(true);
      return;
    }
    if (!row.value.data) {
      // `GET /v1/tenant` takes no parameters, so the generated client types its
      // `error` as `never` — there is no 422 to read. An absent body is the
      // whole of what can go wrong here, and the sentence is ours.
      setOffline(false);
      setError(copy.plan.failed);
      return;
    }
    setOffline(false);
    setError(null);
    setTenant(row.value.data);
  }, [client, copy]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (tenant === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const words = copy.plan;
  const linked = state.status === 'linked' ? state : null;
  const rows = tenant ? included(tenant) : [];

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={linked?.studio ?? null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && tenant !== null} />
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
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
        {words.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && tenant === null ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      {tenant ? (
        <>
          <SectionHeader n="02" label={words.planLabel} />
          <View style={{ flexDirection: 'row', gap: space.sm, marginBottom: space.sm }}>
            <Chip label={tenant.plan_name} tone="info" />
          </View>

          <View style={{ height: space.lg }} />

          <SectionHeader n="03" label={words.usageLabel} />
          {rows.map((counter) => (
            <Row
              key={counter.key}
              label={words.counters[counter.key] ?? counter.key}
              value={`${counter.used}/${counter.limit ?? '∞'}`}
              stacked={false}
            />
          ))}

          <View style={{ height: space.xl }} />

          <SectionHeader n="04" label={words.alsoLabel} />
          <Card>
            {/* The other half of issue #65: almost the whole compliance core is
                in every studio ON PURPOSE, and a product that never says so
                reads as an application with doors on every side. Said as what
                the studio HAS — never as what others pay for. */}
            <Text style={[type.caption, { color: colors.mutedForeground }]}>{words.freeCore}</Text>
          </Card>
        </>
      ) : null}
    </Screen>
  );
}
