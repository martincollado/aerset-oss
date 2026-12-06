// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, TextInput, View } from 'react-native';
import { refusalText } from '@/api/client';
import { formatDate } from '@/format';
import { useSession } from '@/session/SessionProvider';
import {
  canSend,
  kindCopyKey,
  pathFromPhone,
  stateCopyKey,
  TICKET_KINDS,
  type Ticket,
  type TicketKind,
} from '@/support/model';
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
 * SOPORTE — telling us something from where it happened, and seeing what came of
 * what was already told.
 *
 * Mirrors `apps/web/src/pages/studio/soporte/index.astro` with the half that
 * READS A THREAD taken out, and that is not screen size: what one does inside a
 * thread is WRITE a reply, and a reply about what broke is typed with the screen
 * that broke in front of you. What a phone genuinely adds is the opposite gesture
 * — telling us the moment it happens, in a field, where the studio is not — so
 * this screen opens a ticket and lists where each one stands.
 *
 * ## The context attaches itself, and it is SAID
 *
 * The plan and the environment are filled in by the server (`routes/support.py`:
 * a plan that travels in a request body is a plan that can be written by hand).
 * What this app contributes is `path`, spelled with an `app:` prefix so an inbox
 * row says «esto pasó en el móvil» without a second column for it. Collecting
 * context in silence is what stops a support form from being used, so the form
 * says what travels with it.
 *
 * ## Three ways to be wrong, and each says something else
 *
 * Same shape as the logbook and the crew screen, deliberately: a rejected read is
 * a sentence with a retry, no line is a banner over the list that was already
 * there, and a refused SEND prints the API's own words — `clean_ticket` writes
 * «Hace falta un asunto», which is worth more than «no se ha podido enviar».
 */
export default function SupportScreen() {
  const { client, copy, locale, state } = useSession();
  const { colors, space, type, radius, border } = useTheme();

  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const [writing, setWriting] = useState(false);
  const [kind, setKind] = useState<TicketKind>(TICKET_KINDS[0]);
  const [subject, setSubject] = useState('');
  const [body, setBody] = useState('');
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);

  const load = useCallback(async () => {
    try {
      const { data, error: refused } = await client.GET('/v1/support/tickets');
      if (refused || !data) {
        setOffline(false);
        setError(refusalText(refused, copy.support.failed));
        return;
      }
      setOffline(false);
      setError(null);
      setTickets(data);
    } catch {
      // A list already on screen stays readable when the aerial drops.
      setOffline(true);
    }
  }, [client, copy]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  async function send() {
    setSending(true);
    setSendError(null);
    try {
      const { error: refused } = await client.POST('/v1/support/tickets', {
        body: {
          subject: subject.trim(),
          kind,
          body: body.trim(),
          // The one piece of context this client contributes.
          path: pathFromPhone('/studio/soporte'),
        },
      });
      if (refused) {
        // The domain writes sentences a person can read; a second wording here
        // would be this screen becoming a second authority on what happened.
        setSendError(refusalText(refused, copy.support.sendFailed));
        return;
      }
      setSubject('');
      setBody('');
      setKind(TICKET_KINDS[0]);
      setWriting(false);
      setSent(true);
      await load();
    } catch {
      setSendError(copy.support.sendFailed);
    } finally {
      setSending(false);
    }
  }

  if (tickets === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const words = copy.support;
  const linked = state.status === 'linked' ? state : null;
  const rows = tickets ?? [];

  const field = {
    borderWidth: border.regular,
    borderColor: colors.input,
    borderRadius: radius.sm,
    backgroundColor: colors.background,
    color: colors.foreground,
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
    marginTop: space.xs,
  } as const;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={linked?.studio ?? null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && rows.length > 0} />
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
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}
      {sent ? <Notice tone="ok" title={words.sent} /> : null}

      <SectionHeader n="02" label={words.writeLabel} />
      {writing ? (
        <Card>
          <Text style={[type.meta, { color: colors.mutedForeground }]}>{words.kindLabel}</Text>
          <View
            style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.sm, marginTop: space.sm }}
          >
            {TICKET_KINDS.map((option) => (
              <StudioButton
                key={option}
                label={words.kinds[kindCopyKey(option)]}
                // The chosen one carries the studio's outline; the rest are row
                // actions. There is no `Segmented` in the kit and inventing one
                // here would be a second control for a three-way choice.
                variant={option === kind ? 'outline' : 'row'}
                onPress={() => setKind(option)}
              />
            ))}
          </View>

          <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.md }]}>
            {words.subjectLabel}
          </Text>
          <TextInput
            style={[type.body, field]}
            value={subject}
            onChangeText={setSubject}
            placeholder={words.subjectPlaceholder}
            placeholderTextColor={colors.mutedForeground}
            maxLength={120}
            accessibilityLabel={words.subjectLabel}
          />

          <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.md }]}>
            {words.bodyLabel}
          </Text>
          <TextInput
            style={[type.body, field, { minHeight: 140, textAlignVertical: 'top' }]}
            value={body}
            onChangeText={setBody}
            placeholder={words.bodyPlaceholder}
            placeholderTextColor={colors.mutedForeground}
            multiline
            maxLength={4000}
            accessibilityLabel={words.bodyLabel}
          />

          {sendError ? <Notice tone="bad" kicker={copy.common.problem} title={sendError} /> : null}

          <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.md }]}>
            {words.attached}
          </Text>

          <View
            style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.sm, marginTop: space.md }}
          >
            <StudioButton
              label={sending ? words.sending : words.send}
              busy={sending}
              disabled={!canSend(subject, body)}
              onPress={() => void send()}
            />
            {/* The second half of a pair: rule (c). */}
            <StudioButton
              label={words.cancel}
              variant="quiet"
              onPress={() => {
                setWriting(false);
                setSendError(null);
              }}
            />
          </View>
        </Card>
      ) : (
        <StudioButton
          label={words.write}
          onPress={() => {
            setWriting(true);
            setSent(false);
          }}
          style={{ alignSelf: 'flex-start' }}
        />
      )}

      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="03" label={words.threadsLabel} />
        {rows.length === 0 ? (
          error || offline ? null : (
            <EmptyState
              title={words.emptyThreads}
              description={words.emptyThreadsBody}
              actionLabel={words.write}
              onAction={() => setWriting(true)}
            />
          )
        ) : (
          rows.map((ticket) => (
            <Card key={ticket.id} style={{ marginBottom: space.sm }}>
              <Text style={[type.meta, { color: colors.mutedForeground }]}>
                {`${words.kinds[kindCopyKey(ticket.kind)]} · ${formatDate(
                  ticket.created_at.slice(0, 10),
                  locale,
                )}`}
              </Text>
              <Text style={[type.heading, { color: colors.foreground, marginTop: space.xs }]}>
                {ticket.subject}
              </Text>
              <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.sm }}>
                <Chip
                  label={words.states[stateCopyKey(ticket.status)]}
                  tone={ticket.status === 'resolved' ? 'ok' : 'neutral'}
                />
                {/* «Te hemos contestado» is NOT deduced from the state: a ticket
                    in progress may be waiting on us or waiting on you, and those
                    are two different things. */}
                {ticket.answered ? <Chip label={words.answered} tone="info" /> : null}
              </View>
              <Divider spacing={space.md} />
              <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                {`${ticket.messages} ${
                  ticket.messages === 1 ? words.messageOne : words.messageMany
                }${words.lastActivity}${formatDate(ticket.last_activity.slice(0, 10), locale)}`}
              </Text>
            </Card>
          ))
        )}
        <Notice title={words.readInStudio} />
      </View>
    </Screen>
  );
}
