// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import type { Messages } from '@/i18n/messages';
import {
  boldSegments,
  type ChecklistTemplate,
  describeConditions,
  disabledCount,
  isSourced,
  type PermitRule,
  splitByOrigin,
  tagsOf,
} from '@/regulation/model';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  Divider,
  EmptyState,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * NORMATIVA — the catalogue of filings, read where it gets asked for.
 *
 * ## It is DATA and not a page of static prose, which the brief left open
 *
 * `/studio/normativa` is generated from two routes — `GET /v1/permit-rules` and
 * `GET /v1/checklist-templates` — so this screen READS them. The title of each
 * entry, its authority, its detail, its note about the deadline and its source all
 * arrive on the wire, and part of what arrives was typed by a TENANT into their own
 * catalogue. None of that is in this app's message catalogue and none of it may be.
 * The SOURCES the brief expected (ENAIRE, AESA, EU 2019/947) are the `source_url` of
 * each entry, and each one gets its «Abrir» — so the list of sources is the
 * catalogue's and not a table somebody wrote down here.
 *
 * ## The safety copy travels VERBATIM
 *
 * `DESIGN.md`: «safety copy travels verbatim when sections move — never paraphrase
 * fail-closed wording». The three lead fragments and the checklists' block are the
 * studio's own, byte for byte: they are the sentences that say this is not legal
 * advice, that the lead times are reference values, and that the operational
 * checklists are NOT regulation. That last frontier is not held up by a URL — it is
 * held up by `checklist_items.origin` in the database — and this screen says it out
 * loud exactly where the web says it.
 *
 * ## Read-only, and the reason is what a toggle would move
 *
 * Switching a rule off, deleting one and adding your own all change what the engine
 * applies to EVERY future shoot of the studio. That is a decision taken with the
 * catalogue in front of you, not a press in a field. Said once, in a `neutral`
 * notice, instead of on every row.
 */
export default function RegulationScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();

  const [rules, setRules] = useState<PermitRule[] | null>(null);
  const [templates, setTemplates] = useState<ChecklistTemplate[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    const [catalogue, checklists] = await Promise.allSettled([
      client.GET('/v1/permit-rules'),
      client.GET('/v1/checklist-templates'),
    ]);

    if (catalogue.status === 'rejected') {
      setOffline(true);
      return;
    }
    if (catalogue.value.error || !catalogue.value.data) {
      setOffline(false);
      setError(copy.regulation.failed);
      return;
    }
    setOffline(false);
    setError(null);
    setRules(catalogue.value.data);

    // A failed re-read does not wipe what is already in hand.
    if (checklists.status === 'fulfilled' && checklists.value.data) {
      setTemplates(checklists.value.data);
    }
  }, [client, copy]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (rules === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const catalogue = splitByOrigin(rules ?? []);
  const checklists = splitByOrigin(templates);
  const words = copy.regulation;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner
            label={words.offlineBanner}
            visible={offline && (rules?.length ?? 0) > 0}
          />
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

      {/* Verbatim, and the emphasis is where the studio puts it: «Esto no es
          asesoramiento legal» is the middle third of the sentence and not a footnote. */}
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
        {words.introBefore}
        <Text style={{ color: colors.foreground }}>{words.introStrong}</Text>
        {words.introAfter}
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
      {offline && (rules?.length ?? 0) === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      <View style={{ marginTop: space.md }}>
        <SectionHeader n="02" label={words.houseLabel} />
        {catalogue.house.map((rule) => (
          <RuleCard key={rule.id} rule={rule} />
        ))}
      </View>

      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="03" label={words.ownLabel} />
        {catalogue.own.length === 0 ? (
          <EmptyState title={words.ownEmpty} />
        ) : (
          catalogue.own.map((rule) => <RuleCard key={rule.id} rule={rule} />)
        )}
      </View>

      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="04" label={words.checklistsKicker} />
        <Text style={[type.heading, { color: colors.foreground, marginBottom: space.xs }]}>
          {words.checklistsHeading}
        </Text>
        {/* The frontier, said out loud: these are not filings and no body demands
            them. Verbatim, with its emphasis. */}
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {words.checklistsBodyBefore}
          <Text style={{ color: colors.foreground }}>{words.checklistsBodyStrong}</Text>
          {words.checklistsBodyAfter}
        </Text>
        <View style={{ marginTop: space.md }}>
          {checklists.house.map((template) => (
            <TemplateCard key={template.id} template={template} />
          ))}
        </View>
      </View>

      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="05" label={words.checklistsOwnLabel} />
        {checklists.own.length === 0 ? (
          <EmptyState title={words.checklistsOwnEmpty} />
        ) : (
          checklists.own.map((template) => <TemplateCard key={template.id} template={template} />)
        )}
      </View>

      <View style={{ marginTop: space.xl }}>
        <Notice tone="neutral" kicker={words.kicker} title={words.readOnly} />
      </View>
    </Screen>
  );
}

/**
 * One entry of the catalogue, with its detail one press away.
 *
 * Top level for the same reason every other card in this app is: a component
 * declared inside another is a new type on every render, so an open detail and a
 * scroll position are thrown away each time the catalogue is re-read.
 */
function RuleCard({ rule }: { rule: PermitRule }) {
  const { copy } = useSession();
  const { colors, space, type, touch } = useTheme();
  const [open, setOpen] = useState(false);
  const words = copy.regulation;

  const tags = tagsOf(rule, words);
  const detail = rule.description_md?.trim();

  return (
    <Card
      {...(detail ? { onPress: () => setOpen((was) => !was) } : {})}
      accessibilityLabel={rule.title}
      style={{ marginBottom: space.sm, minHeight: touch }}
    >
      <Text style={[type.meta, { color: colors.mutedForeground }]}>{rule.code}</Text>
      <Text style={[type.heading, { color: colors.foreground, marginTop: space.xs }]}>
        {rule.title}
      </Text>
      {rule.authority ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {rule.authority}
        </Text>
      ) : null}

      {tags.length > 0 ? (
        <View
          style={{
            flexDirection: 'row',
            flexWrap: 'wrap',
            gap: space.xs,
            marginTop: space.sm,
          }}
        >
          {tags.map((tag) => (
            <Chip key={tag.label} label={tag.label} tone={tag.tone} />
          ))}
        </View>
      ) : null}

      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.sm }]}>
        {describeConditions(rule.conditions, words)}
      </Text>

      {rule.reviewed_at ? (
        <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {`${words.reviewed} ${rule.reviewed_at}`}
        </Text>
      ) : null}

      {open && detail ? (
        <View style={{ marginTop: space.sm }}>
          <Divider />
          <Text style={[type.meta, { color: colors.mutedForeground, marginBottom: space.xs }]}>
            {words.detail}
          </Text>
          <Emphasised text={detail} />
          {/* A note that explains an UNVERIFIED deadline is the reason that figure is
              not accented on the row, so it is painted in the same ink as the chip. */}
          {rule.lead_time_note ? (
            <View
              style={{
                borderLeftWidth: 2,
                borderLeftColor: rule.lead_time_verified ? colors.border : colors.destructive,
                paddingLeft: space.md,
                marginTop: space.sm,
              }}
            >
              <Text
                style={[
                  type.caption,
                  { color: rule.lead_time_verified ? colors.mutedForeground : colors.destructive },
                ]}
              >
                {rule.lead_time_note}
              </Text>
            </View>
          ) : null}
          {rule.source_url ? (
            <StudioButton
              label={words.source}
              variant="row"
              glyph="out"
              onPress={() => void WebBrowser.openBrowserAsync(rule.source_url as string)}
              style={{ alignSelf: 'flex-start', marginTop: space.sm }}
            />
          ) : null}
        </View>
      ) : null}

      {detail ? (
        <StudioButton
          label={open ? copy.crew.closeRecord : words.detail}
          variant="row"
          glyph={open ? undefined : 'go'}
          onPress={() => setOpen((was) => !was)}
          style={{ alignSelf: 'flex-start', marginTop: space.sm }}
        />
      ) : null}
    </Card>
  );
}

/**
 * `description_md`, with its bold rendered as NODES and never as markup.
 *
 * Part of what travels here is a rule a tenant typed into their own catalogue, so
 * the text is escaped by the renderer — the rule `AgentPanel` already writes down
 * for the corpus it prints.
 *
 * **The emphasis is INK and not weight, and that is a gap and not a preference.**
 * On this phone a weight IS a family (`DESIGN.md`, measured: a variable `.ttf` does
 * not honour `fontWeight` on React Native 0.86 over iOS), and `FONT` has no
 * emphasised cut of the text family — only `monoStrong`. Space Grotesk mid-sentence
 * would be the display face inside running text, which is a different register, so
 * a bold run is painted at `--foreground` against the surrounding grey. It reads as
 * emphasis and it is honestly weaker than the web's `<strong>`.
 */
function Emphasised({ text }: { text: string }) {
  const { colors, type } = useTheme();
  const segments = boldSegments(text);

  return (
    <Text style={[type.caption, { color: colors.mutedForeground }]}>
      {segments.map((segment, index) => (
        <Text
          // The segments have no id of their own and their order IS their identity:
          // re-splitting the same string produces the same list.
          // biome-ignore lint/suspicious/noArrayIndexKey: a run's index is its identity
          key={index}
          style={segment.bold ? { color: colors.foreground } : null}
        >
          {segment.text}
        </Text>
      ))}
    </Text>
  );
}

/** One operational checklist of the studio, with its points one press away. */
function TemplateCard({ template }: { template: ChecklistTemplate }) {
  const { copy } = useSession();
  const { colors, space, type, touch } = useTheme();
  const [open, setOpen] = useState(false);
  const words = copy.regulation;

  const off = disabledCount(template);
  const kind =
    words.checklistKinds[template.kind as keyof Messages['regulation']['checklistKinds']];
  const line = [
    kind,
    `${template.items.length} ${words.points}`,
    off > 0 ? `${off} ${words.disabledSuffix}` : null,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <Card
      onPress={() => setOpen((was) => !was)}
      accessibilityLabel={template.title}
      style={{ marginBottom: space.sm, minHeight: touch }}
    >
      <Text style={[type.heading, { color: colors.foreground }]}>{template.title}</Text>
      <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {line}
      </Text>
      {template.description ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {template.description}
        </Text>
      ) : null}

      {open ? (
        <View style={{ marginTop: space.sm }}>
          <Divider />
          {template.items.map((item) => (
            <View key={item.key} style={{ marginBottom: space.md }}>
              <Text style={[type.meta, { color: colors.mutedForeground }]}>{item.section}</Text>
              <Text
                style={[
                  type.body,
                  {
                    color: item.disabled_by_tenant ? colors.mutedForeground : colors.foreground,
                    marginTop: space.xs,
                    textDecorationLine: item.disabled_by_tenant ? 'line-through' : 'none',
                  },
                ]}
              >
                {item.label}
              </Text>
              {isSourced(item) ? (
                <View
                  style={{
                    flexDirection: 'row',
                    flexWrap: 'wrap',
                    alignItems: 'center',
                    gap: space.xs,
                    marginTop: space.xs,
                  }}
                >
                  <Chip label={words.sourcedTag} tone="info" />
                  {item.reviewed_at ? (
                    <Text style={[type.meta, { color: colors.mutedForeground }]}>
                      {`${words.reviewed} ${item.reviewed_at}`}
                    </Text>
                  ) : null}
                  <StudioButton
                    label={words.source}
                    variant="row"
                    glyph="out"
                    onPress={() => void WebBrowser.openBrowserAsync(item.source_url as string)}
                  />
                </View>
              ) : null}
            </View>
          ))}
        </View>
      ) : null}

      <StudioButton
        label={open ? copy.crew.closeRecord : words.detail}
        variant="row"
        glyph={open ? undefined : 'go'}
        onPress={() => setOpen((was) => !was)}
        style={{ alignSelf: 'flex-start', marginTop: space.sm }}
      />
    </Card>
  );
}
