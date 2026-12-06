// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, router, useFocusEffect } from 'expo-router';
import { ArrowUp, ChevronLeft, ThumbsDown, ThumbsUp } from 'lucide-react-native';
import { useCallback, useRef, useState } from 'react';
import {
  Pressable,
  ScrollView,
  type ScrollViewInstance,
  Text,
  TextInput,
  View,
} from 'react-native';
import { refusalText } from '@/api/client';
import {
  appendText,
  type Bubble,
  fromTranscript,
  mergeSources,
  pendingBubble,
  personBubble,
  type SessionRow,
  systemBubble,
  toolLabel,
} from '@/assistant/model';
import { type ChatEvent, type Cite, streamChat } from '@/assistant/stream';
import { formatDate } from '@/format';
import type { Locale } from '@/i18n';
import type { AssistantMessages } from '@/i18n/messages';
import { useSession } from '@/session/SessionProvider';
import { briefingBlocks } from '@/shoots/model';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  EmptyState,
  Loading,
  Notice,
  PageHeader,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * THE ASSISTANT — the same conversation as the studio's, on a phone.
 *
 * Mirrors `apps/web/src/components/agent/AgentPanel.tsx` turn for turn: the same
 * routes, the same events, the same two frames for a system message, the same
 * thumbs and the same standing legal line under the composer. What differs is
 * the SHAPE, and only because a panel is not a screen.
 *
 * ## On the web it is an island; here it is a screen, and that is the one change
 *
 * `Studio.astro` mounts the panel once with `transition:persist`, so the
 * conversation survives navigation and floats over whatever page you were asking
 * about. A phone has no «over»: a 400 pt panel on a 393 pt device is the screen,
 * so the floating half buys nothing and costs the context it was floating over.
 * Hence a route, reached from `/studio` like any other section — and hence
 * `src/studio/sections.ts` gaining a row the web does not have.
 *
 * ## Two views, one screen, and the composer decides which
 *
 * The thread and the list of conversations are the web's `view` state, kept.
 * The composer is pinned to the bottom with `Screen`'s footer in the thread and
 * absent in the list, which is what makes «where am I» answerable without
 * chrome: a screen you can type into is a conversation.
 *
 * ## What this screen does NOT translate, and it is most of what it shows
 *
 * The answer is the model's. A stream error carries its own sentence. The one
 * exception is the 402: its sentence IS copy here (`planCapReached`), because
 * the API's names the plans above and where to get them — the sales line App
 * Store 3.1.1 and Google Play's payments policy keep out of an app.
 * And a source's title comes from `corpus_documents`, where a passage is quoted
 * in the language its authority published it in (#218). What is copy here is
 * the furniture around all four.
 *
 * ## Honest rendering
 *
 * The model writes markdown and the prompt asks it to. It is painted with
 * `briefingBlocks` — the renderer this app already has for the shoot's briefing
 * — so the emphasis markers are removed, nothing is added, and the citation
 * markers stay exactly as written because they point at the sources block
 * underneath. **A link written by the model is not made pressable anywhere on
 * this screen**, which is the web's rule and the reason `briefingBlocks` prints
 * text and never a component.
 */
export default function AssistantScreen() {
  const { baseUrl, client, copy, locale, state } = useSession();
  const { border, colors, font, radius, space, touch, type } = useTheme();
  const words = copy.assistant;
  const token = state.status === 'linked' ? state.token : null;

  const [view, setView] = useState<'thread' | 'sessions'>('thread');
  const [sessions, setSessions] = useState<SessionRow[] | null>(null);
  const [sessionsError, setSessionsError] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [bubbles, setBubbles] = useState<Bubble[]>([]);
  const [threadError, setThreadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [liveCall, setLiveCall] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [working, setWorking] = useState<string | null>(null);
  /**
   * The failure of a DELETION, kept apart from `sessionsError` on purpose: that
   * one means the list could not be read and offers «Reintentar», and retrying
   * the list is not the answer to a thread that refused to go.
   */
  const [deleteError, setDeleteError] = useState<string | null>(null);

  // The INSTANCE type: with RN 0.88's typed API `ScrollView` is a function
  // component, and a ref to a function is not a thing that can `scrollToEnd`.
  const scroll = useRef<ScrollViewInstance>(null);

  const loadSessions = useCallback(async () => {
    // `null` is a TRANSPORT failure and nothing else: `openapi-fetch` REJECTS
    // with no line. A list already on screen stays readable.
    const answer = await client.GET('/v1/agent/sessions').catch(() => null);
    if (!answer || answer.error || !answer.data) {
      setSessionsError(words.sessionsFailed);
      return;
    }
    setSessionsError(null);
    setSessions(answer.data);
  }, [client, words]);

  useFocusEffect(
    useCallback(() => {
      void loadSessions();
    }, [loadSessions]),
  );

  const openSession = useCallback(
    async (id: string) => {
      setWorking(id);
      const answer = await client
        .GET('/v1/agent/sessions/{session_id}/messages', {
          params: { path: { session_id: id } },
        })
        .catch(() => null);
      setWorking(null);
      if (!answer || answer.error || !answer.data) {
        setThreadError(words.transcriptFailed);
        return;
      }
      setThreadError(null);
      setSessionId(id);
      setBubbles(fromTranscript(answer.data));
      setView('thread');
    },
    [client, words],
  );

  const newConversation = useCallback(() => {
    setSessionId(null);
    setBubbles([]);
    setThreadError(null);
    setInput('');
    setView('thread');
  }, []);

  /**
   * One turn. The person's bubble and an empty assistant bubble go in first, so
   * the wait has somewhere to happen; from there every event lands on the LAST
   * bubble, which is the one just pushed.
   */
  /**
   * `text` is what a chip sends (the option's label); the keyboard sends `input`.
   * ONE path for both, deliberately: a chip is a typed answer somebody did not
   * have to type, and the transcript, the row and the API see no difference.
   */
  const send = useCallback(
    async (text?: string) => {
      const question = (text ?? input).trim();
      if (!question || busy || !token) return;
      setInput('');
      setBusy(true);
      setLiveCall(null);
      setBubbles((rows) => [...rows, personBubble(question), pendingBubble()]);

      const turnCalls: string[] = [];
      const onLast = (change: (bubble: Bubble) => Bubble) =>
        setBubbles((rows) => {
          const next = rows.slice();
          const last = next[next.length - 1];
          if (!last) return rows;
          next[next.length - 1] = change(last);
          return next;
        });

      function onEvent(event: ChatEvent) {
        switch (event.type) {
          case 'session':
            setSessionId(event.session_id);
            break;
          case 'call':
            turnCalls.push(event.name);
            setLiveCall(event.name);
            onLast((bubble) => ({ ...bubble, calls: [...turnCalls] }));
            break;
          case 'sources':
            onLast((bubble) => mergeSources(bubble, event.sources));
            break;
          case 'delta':
            onLast((bubble) => appendText(bubble, event.text));
            break;
          case 'ask':
            // The question with options (wave 92): it arrives BEFORE the text and
            // lands on the bubble being written, whose buttons `BubbleView` paints
            // while it is the last one and nothing is in flight.
            onLast((bubble) => ({
              ...bubble,
              ask: { question: event.question, options: event.options, freeText: event.free_text },
            }));
            break;
          case 'done':
            onLast((bubble) => ({
              ...bubble,
              // The row is written, so from here on it can be voted on. Before
              // the `done` that identifier does not exist and a thumb would 404.
              messageId: event.message_id,
              calls: (event.calls ?? []).map((call) => call.name),
              text: bubble.text + (event.truncated ? `\n\n${words.truncatedNotice}` : ''),
            }));
            break;
          case 'error':
            // Something broke with the 200 already on the wire, so it cannot be a
            // status any more. It replaces the half-written bubble.
            setBubbles((rows) => [
              ...rows.slice(0, -1),
              systemBubble(event.message || words.unfinished, 'failure'),
            ]);
            break;
        }
      }

      const outcome = await streamChat({
        baseUrl,
        token,
        message: question,
        sessionId,
        onEvent,
        fallbackDetail: words.unavailable,
      });

      if (!outcome.ok) {
        // The 402 is the plan gate and nothing else here is, so the STATUS alone
        // decides the frame — the expert ceiling included, which is a 402 with
        // `upgradable: false` and would otherwise be painted like an outage.
        const refusal = outcome.refusal;
        const cap = refusal?.status === 402;
        setBubbles((rows) => [
          ...rows.slice(0, -1),
          cap && refusal
            ? systemBubble(words.planCapReached, 'planCap', refusal.upgradable)
            : systemBubble(refusal ? refusal.detail : words.connectionLost, 'failure'),
        ]);
      }
      setBusy(false);
      setLiveCall(null);
      void loadSessions();
    },
    [baseUrl, busy, input, loadSessions, sessionId, token, words],
  );

  /**
   * A thumb, painted BEFORE the server answers and undone only if it refuses.
   * A rating button that takes half a second to mark gets pressed twice
   * (`DESIGN.md`), and the vote is sent the moment it is pressed — the reason
   * box is the web's and is not asked for here, because a click that opens a
   * form is a click nobody makes.
   */
  const vote = useCallback(
    async (messageId: string, useful: boolean) => {
      setBubbles((rows) =>
        rows.map((row) => (row.messageId === messageId ? { ...row, feedback: useful } : row)),
      );
      const answer = await client
        .POST('/v1/agent/messages/{message_id}/feedback', {
          params: { path: { message_id: messageId } },
          body: { useful },
        })
        .catch(() => null);
      if (!answer || answer.error) {
        setBubbles((rows) =>
          rows.map((row) => (row.messageId === messageId ? { ...row, feedback: null } : row)),
        );
      }
    },
    [client],
  );

  /**
   * Renaming and deleting ask the SERVER for the list again rather than patching
   * the array in hand — the studio's own rule for this panel, and here it also
   * carries the default name back when the field was left empty, which only the
   * API can compute.
   */
  const rename = useCallback(
    async (id: string, title: string) => {
      setWorking(id);
      await client
        .PATCH('/v1/agent/sessions/{session_id}', {
          params: { path: { session_id: id } },
          body: { title },
        })
        .catch(() => null);
      setWorking(null);
      setRenaming(null);
      await loadSessions();
    },
    [client, loadSessions],
  );

  /**
   * Delete, and SAY SO WHEN IT DOES NOT HAPPEN (wave 80, `borrado-dossier.md`
   * §6.5).
   *
   * The answer went into a `.catch(() => null)` and **nothing ever looked at
   * it**: a 403 on somebody else's thread and a dead network both ended in
   * `loadSessions()`, so the row the person had just confirmed away came
   * straight back with not one word next to it. That is not a silent failure,
   * it is a failure that reads as a success followed by a ghost.
   *
   * The API's own `detail` first (`refusalText`), the catalogue's sentence when
   * there is no server on the other end to write one — the same division the
   * rest of this screen already makes. The confirmation is closed either way:
   * leaving it open under a complaint invites the second press that will fail
   * for the same reason.
   */
  const remove = useCallback(
    async (id: string) => {
      setWorking(id);
      setDeleteError(null);
      const answer = await client
        .DELETE('/v1/agent/sessions/{session_id}', {
          params: { path: { session_id: id } },
        })
        .catch(() => null);
      setWorking(null);
      setConfirming(null);
      if (!answer || answer.error) {
        setDeleteError(answer ? refusalText(answer.error, words.deleteFailed) : words.deleteFailed);
        await loadSessions();
        return;
      }
      if (sessionId === id) newConversation();
      await loadSessions();
    },
    [client, loadSessions, newConversation, sessionId, words],
  );

  if (sessions === null && sessionsError === null) return <Loading label={copy.common.loading} />;

  const waiting = liveCall
    ? `${words.consultingPrefix} ${toolLabel(liveCall, words.toolLabels, '…')}`
    : words.thinking;

  const composer = (
    // The horizontal padding is THIS view's and not the frame's: `Screen` gives
    // its footer the same padding as its body, and the body here is `padded=false`
    // because the thread scrolls with its own. Without this the composer and the
    // legal line under it run to the bezel.
    <View style={{ paddingHorizontal: space.lg }}>
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'flex-end',
          gap: space.sm,
        }}
      >
        <TextInput
          value={input}
          onChangeText={setInput}
          placeholder={words.placeholder}
          placeholderTextColor={colors.mutedForeground}
          accessibilityLabel={words.inputLabel}
          multiline
          style={{
            flex: 1,
            borderWidth: border.regular,
            borderColor: colors.input,
            borderRadius: radius.button,
            color: colors.foreground,
            backgroundColor: colors.card,
            minHeight: touch,
            maxHeight: 140,
            paddingHorizontal: space.md,
            paddingVertical: space.sm,
            fontFamily: font.text,
            fontSize: 15,
          }}
        />
        <StudioButton
          label={words.send}
          onPress={() => void send()}
          disabled={input.trim().length === 0}
          busy={busy}
          icon={<ArrowUp size={16} color={colors.primaryForeground} strokeWidth={2} />}
        />
      </View>
      {/* The standing sentence, VERBATIM from the web's catalogue and printed
          exactly where the web prints it: under the composer, on every turn.
          Safety copy travels verbatim when a section moves (`DESIGN.md`). */}
      <Text
        style={[
          finePrint(font),
          { color: colors.mutedForeground, marginTop: space.sm, textAlign: 'center' },
        ]}
      >
        {words.disclaimer}
      </Text>
    </View>
  );

  return (
    <Screen
      header={<StudioHeader studio={state.status === 'linked' ? state.studio : null} />}
      footer={view === 'thread' ? composer : undefined}
      scroll={false}
      padded={false}
    >
      <ScrollView
        ref={scroll}
        contentContainerStyle={{ padding: space.lg, paddingBottom: space.xxl }}
        keyboardShouldPersistTaps="handled"
        onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: true })}
      >
        <PageHeader
          n="01"
          kicker={words.kicker}
          title={words.title}
          action={
            <StudioButton
              label={view === 'thread' ? words.conversations : words.title}
              variant="row"
              // The action of a `PageHeader` falls UNDER the headline on a phone
              // and would otherwise stretch the width of the screen, which reads
              // as the screen's main action. This one is a switch of view.
              style={{ alignSelf: 'flex-start' }}
              onPress={() => setView(view === 'thread' ? 'sessions' : 'thread')}
              icon={
                view === 'thread' ? null : (
                  <ChevronLeft size={14} color={colors.mutedForeground} strokeWidth={2} />
                )
              }
            />
          }
        />

        {view === 'sessions' ? (
          <ConversationList
            words={words}
            locale={locale}
            sessions={sessions ?? []}
            error={sessionsError}
            deleteError={deleteError}
            activeId={sessionId}
            working={working}
            renaming={renaming}
            confirming={confirming}
            onRetry={() => void loadSessions()}
            onOpen={(id) => void openSession(id)}
            onNew={newConversation}
            onStartRename={(row) => setRenaming({ id: row.id, title: row.title })}
            onChangeRename={(title) => setRenaming((row) => (row ? { ...row, title } : row))}
            onSaveRename={(id, title) => void rename(id, title)}
            onCancelRename={() => setRenaming(null)}
            onAskDelete={(id) => setConfirming(id)}
            onCancelDelete={() => setConfirming(null)}
            onDelete={(id) => void remove(id)}
          />
        ) : (
          <>
            <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
              {words.lead}
            </Text>

            {threadError ? (
              <Notice
                tone="bad"
                kicker={copy.common.problem}
                title={threadError}
                actionLabel={words.retry}
                onAction={() => void loadSessions()}
              />
            ) : null}

            {bubbles.length === 0 ? (
              /* No way out on the card: the header already carries the ONE
                 action this screen has besides typing, and a second door to it
                 is how somebody ends up wondering which is the real one. */
              <EmptyState title={words.emptyLead} description={words.emptyExamples} />
            ) : null}

            {bubbles.map((bubble, index) => (
              <BubbleView
                key={bubble.id}
                bubble={bubble}
                words={words}
                waiting={waiting}
                pending={busy && index === bubbles.length - 1 && bubble.text === ''}
                // The chips of a question answer the LAST bubble only, and only
                // while nothing is in flight: the answer is the next message.
                answerable={!busy && index === bubbles.length - 1}
                onAnswer={(value) => void send(value)}
                onVote={(useful) => {
                  if (bubble.messageId) void vote(bubble.messageId, useful);
                }}
              />
            ))}
          </>
        )}
      </ScrollView>
    </Screen>
  );
}

/**
 * FINE PRINT: mono, small and NOT in capitals.
 *
 * `TYPE.metaXs` uppercases, because `.text-meta` is the studio's label register
 * — and these three are SENTENCES: the standing legal line, the privacy promise
 * over the list and the hint under the rename field. A sentence set in caps
 * reads as a label, which is the one thing the legal line must not look like.
 * The web sets exactly these three in `font-mono text-[0.6rem]` for the same
 * reason.
 */
function finePrint(font: ReturnType<typeof useTheme>['font']) {
  return { fontFamily: font.mono, fontSize: 10, lineHeight: 14 } as const;
}

/**
 * `Reglamento · Real Decreto 517/2024 · 2024`. What we know about a source, in
 * one string.
 *
 * `doc_type` leads, because it is the coarsest thing about a citation and the one
 * that tells a reader whether they are looking at a regulation, a guide or a
 * form before they read the name. It is `null` on **every transcript written
 * before contract 1.9.0** and it is not backfilled, so the piece is simply
 * dropped — an old thread keeps the two-part line it has always had rather than
 * wearing a placeholder for a field nobody stored.
 */
function sourceMeta(citation: Cite): string {
  return [citation.doc_type, citation.source, citation.vintage].filter(Boolean).join(' · ');
}

/**
 * ONE BUBBLE. The person's on the right in `card`, the assistant's on the left
 * with the markdown-lite renderer, and a system message with no bubble at all —
 * a plan cap is not a message from the assistant, it is the product saying what
 * it cannot do, so it wears the studio's plan notice and not a chat frame.
 */
function BubbleView({
  bubble,
  words,
  waiting,
  pending,
  answerable,
  onAnswer,
  onVote,
}: {
  bubble: Bubble;
  words: AssistantMessages;
  waiting: string;
  pending: boolean;
  /** Whether this bubble's question (if any) can still be answered by a chip. */
  answerable: boolean;
  onAnswer: (value: string) => void;
  onVote: (useful: boolean) => void;
}) {
  const { colors, radius, space, type, border } = useTheme();

  if (bubble.role === 'system') {
    // Two frames, and the difference is what the message MEANS. `DESIGN.md`:
    // «un límite de plan comunicado como un fallo se lee como un producto roto».
    const cap = bubble.tone === 'planCap';
    // No way to a plan from here, ever (App Store 3.1.1, Google Play payments):
    // a cap is said, not sold. Support is offered only at the very top, where
    // there is no plan above and «escríbenos» is the one honest next step.
    const help = cap && !bubble.upgradable;
    return (
      <View style={{ marginBottom: space.md }}>
        <Notice
          tone={cap ? 'neutral' : 'bad'}
          kicker={cap ? words.planCapLabel : undefined}
          title={bubble.text}
          {...(help
            ? {
                actionLabel: words.planCapSupport,
                onAction: () => router.push('/studio/soporte' as Href),
              }
            : {})}
        />
      </View>
    );
  }

  if (bubble.role === 'user') {
    return (
      <View style={{ alignItems: 'flex-end', marginBottom: space.md }}>
        <View
          style={{
            maxWidth: '85%',
            borderWidth: border.regular,
            borderColor: colors.border,
            borderRadius: radius.lg,
            backgroundColor: colors.card,
            paddingHorizontal: space.md,
            paddingVertical: space.sm,
          }}
        >
          <Text style={[type.body, { color: colors.foreground }]}>{bubble.text}</Text>
        </View>
      </View>
    );
  }

  const blocks = briefingBlocks(bubble.text);

  return (
    <View style={{ marginBottom: space.lg }}>
      {pending ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{waiting}</Text>
      ) : null}

      {blocks.map((block) => (
        <View
          // The key is the BLOCK's own id, minted in `briefingBlocks` — see there
          // for why position plus text is legitimate and why the renderer never
          // reaches for an array index.
          key={block.id}
          style={{
            flexDirection: 'row',
            gap: space.sm,
            marginTop: block === blocks[0] ? 0 : space.sm,
          }}
        >
          {block.kind === 'bullet' ? (
            <Text style={[type.body, { color: colors.mutedForeground }]}>·</Text>
          ) : null}
          <Text style={[type.body, { color: colors.foreground, flexShrink: 1 }]}>{block.text}</Text>
        </View>
      ))}

      {bubble.citations.length > 0 ? (
        <View style={{ marginTop: space.md }}>
          <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{words.sourcesLabel}</Text>
          {bubble.citations.map((citation) => (
            <View key={citation.n} style={{ marginTop: space.xs }}>
              <Text style={[type.monoSmall, { color: colors.foreground }]}>
                [{citation.n}] {citation.title || words.sourceUntitled}
              </Text>
              {/* The attribution shown is OURS: it comes from `corpus_documents`,
                  never from what the model wrote beside the number — the same
                  rule that keeps a link the model wrote from being pressable.
                  Since contract 1.9.0 `TranscriptCitation` carries `doc_type`
                  too, so the streamed source and the reopened one are the same
                  shape and there is nothing left to cast. It stays `null` on
                  every transcript written before this wave and is never
                  backfilled, so the label is painted only when it comes. */}
              {sourceMeta(citation) ? (
                <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                  {sourceMeta(citation)}
                </Text>
              ) : null}
            </View>
          ))}
        </View>
      ) : null}

      {bubble.calls.length > 0 && bubble.text !== '' ? (
        <View
          style={{
            flexDirection: 'row',
            flexWrap: 'wrap',
            gap: space.xs,
            marginTop: space.md,
          }}
        >
          <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
            {words.consultedLabel}
          </Text>
          {bubble.calls.map((call) => (
            <Chip key={call} label={toolLabel(call, words.toolLabels)} tone="neutral" />
          ))}
        </View>
      ) : null}

      {/* Only when the row exists and the turn has finished: during the streaming
          the answer is still being written and rating it half-done means nothing. */}
      {bubble.messageId && bubble.text !== '' ? (
        <Feedback value={bubble.feedback ?? null} words={words} onVote={onVote} />
      ) : null}
      {bubble.ask && answerable && bubble.ask.options.length > 0 ? (
        // The assistant's question as BUTTONS (wave 92). Actions and not tags,
        // so they wear `StudioButton` and not `Chip` — the rule of
        // `feedback_mobile_actions_must_stand_out`: an action reads as one.
        <View style={{ marginTop: space.sm, gap: space.xs }}>
          <Text style={[type.caption, { color: colors.mutedForeground }]}>
            {bubble.ask.freeText ? words.askPickOrType : words.askPick}
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.xs }}>
            {bubble.ask.options.map((option) => (
              <StudioButton
                key={option.value}
                label={option.label}
                variant="outline"
                style={{ alignSelf: 'flex-start' }}
                onPress={() => onAnswer(option.value)}
              />
            ))}
          </View>
        </View>
      ) : null}
    </View>
  );
}

/**
 * «¿Te ha servido?», and NEITHER thumb carries colour.
 *
 * `DESIGN.md`, verbatim decision: here `destructive` already means «this is
 * wrong or it affects you» and `ok` is an operational state, so a third meaning
 * — «this answer did not help somebody» — would have to invent a colour and
 * would compete with the two that already say something. The vote that was cast
 * is told apart by INK and by the button's own pressed state, the direction is
 * told by the shape of the icon, and `accessibilityState.selected` carries it
 * for whoever sees neither.
 */
function Feedback({
  value,
  words,
  onVote,
}: {
  value: boolean | null;
  words: AssistantMessages;
  onVote: (useful: boolean) => void;
}) {
  const { colors, space, type, touch } = useTheme();

  if (value !== null) {
    return (
      <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.md }]}>
        {words.feedbackThanks}
      </Text>
    );
  }

  return (
    <View
      style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm, marginTop: space.md }}
    >
      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{words.feedbackQuestion}</Text>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={words.usefulLabel}
        onPress={() => onVote(true)}
        style={{
          minHeight: touch,
          minWidth: touch,
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {({ pressed }) => (
          <ThumbsUp
            size={16}
            color={pressed ? colors.foreground : colors.mutedForeground}
            strokeWidth={1.75}
          />
        )}
      </Pressable>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={words.notUsefulLabel}
        onPress={() => onVote(false)}
        style={{
          minHeight: touch,
          minWidth: touch,
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {({ pressed }) => (
          <ThumbsDown
            size={16}
            color={pressed ? colors.foreground : colors.mutedForeground}
            strokeWidth={1.75}
          />
        )}
      </Pressable>
    </View>
  );
}

/**
 * THE CONVERSATIONS, as cards.
 *
 * The list MIXES what is yours with what a colleague shared, so every row says
 * whose it is — a label that only appears sometimes reads as a bug. Renaming and
 * deleting belong to the AUTHOR (#197), so a shared thread offers neither and
 * says «solo lectura» instead: sharing grants reading, not the pen.
 */
function ConversationList({
  words,
  locale,
  sessions,
  error,
  deleteError,
  activeId,
  working,
  renaming,
  confirming,
  onRetry,
  onOpen,
  onNew,
  onStartRename,
  onChangeRename,
  onSaveRename,
  onCancelRename,
  onAskDelete,
  onCancelDelete,
  onDelete,
}: {
  words: AssistantMessages;
  locale: Locale;
  sessions: SessionRow[];
  error: string | null;
  /** A deletion that did not happen. See `remove`. */
  deleteError: string | null;
  activeId: string | null;
  working: string | null;
  renaming: { id: string; title: string } | null;
  confirming: string | null;
  onRetry: () => void;
  onOpen: (id: string) => void;
  onNew: () => void;
  onStartRename: (row: SessionRow) => void;
  onChangeRename: (title: string) => void;
  onSaveRename: (id: string, title: string) => void;
  onCancelRename: () => void;
  onAskDelete: (id: string) => void;
  onCancelDelete: () => void;
  onDelete: (id: string) => void;
}) {
  const { border, colors, font, radius, space, touch, type } = useTheme();

  return (
    <>
      <View style={{ marginBottom: space.lg }}>
        <StudioButton label={words.newConversation} onPress={onNew} />
      </View>

      <SectionHeader n="02" label={words.conversations} />

      {error ? (
        <Notice tone="bad" title={error} actionLabel={words.retry} onAction={onRetry} />
      ) : null}

      {/* No action beside it: the list below was just re-read and already shows
          the thread still sitting there, which is the whole complaint. */}
      {deleteError ? <Notice tone="bad" title={deleteError} /> : null}

      {sessions.length === 0 && !error ? (
        <EmptyState title={words.historyEmpty} description={words.historyEmptyBody} />
      ) : null}

      {sessions.length > 0 ? (
        <Text style={[finePrint(font), { color: colors.mutedForeground, marginBottom: space.md }]}>
          {words.privacy}
        </Text>
      ) : null}

      {sessions.map((row) => {
        const editing = renaming?.id === row.id;
        const asking = confirming === row.id;
        return (
          <Card key={row.id} style={{ marginBottom: space.sm }}>
            {editing ? (
              <>
                <TextInput
                  value={renaming.title}
                  onChangeText={onChangeRename}
                  accessibilityLabel={words.renameLabel}
                  autoFocus
                  style={{
                    borderWidth: border.regular,
                    borderColor: colors.input,
                    borderRadius: radius.button,
                    color: colors.foreground,
                    backgroundColor: colors.background,
                    minHeight: touch,
                    paddingHorizontal: space.md,
                    paddingVertical: space.sm,
                    fontFamily: font.text,
                    fontSize: 15,
                  }}
                />
                {/* Empty gives back the default name, and the hint says so —
                    forcing something to be typed turns «I changed my mind» into
                    a dead end. */}
                <Text
                  style={[finePrint(font), { color: colors.mutedForeground, marginTop: space.xs }]}
                >
                  {words.renameHint}
                </Text>
                <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md }}>
                  <StudioButton label={words.cancel} variant="row" onPress={onCancelRename} />
                  <StudioButton
                    label={words.save}
                    variant="row"
                    busy={working === row.id}
                    onPress={() => onSaveRename(row.id, renaming.title)}
                  />
                </View>
              </>
            ) : (
              <>
                {/* The title stays tappable — a card whose headline does
                    nothing is a card people tap anyway — but wave 75 stopped it
                    being the ONLY way in. A `Pressable` whose whole body is a
                    `<Text>` is an action wearing the clothes of prose, which is
                    the antipattern the owner named twice; the button underneath
                    is the one that says out loud that this row opens. */}
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={row.title}
                  onPress={() => onOpen(row.id)}
                >
                  <Text style={[type.body, { color: colors.foreground }]}>{row.title}</Text>
                </Pressable>
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                >
                  {formatDate(row.updated_at, locale)}
                  {row.author ? ` · ${words.authorPrefix} ${row.author}` : ''}
                </Text>
                <View
                  style={{
                    flexDirection: 'row',
                    flexWrap: 'wrap',
                    alignItems: 'center',
                    gap: space.xs,
                    marginTop: space.sm,
                  }}
                >
                  {row.shared_at ? <Chip label={words.shared} tone="neutral" /> : null}
                  {row.mine ? null : <Chip label={words.readOnly} tone="neutral" />}
                  {activeId === row.id ? <Chip label={words.open} tone="neutral" /> : null}
                </View>

                {/* The way in, said as a control. It belongs to a row of a
                    list, so it is `row` and not `outline`, and it goes to
                    another screen of this app, so it wears `→`. */}
                <View style={{ flexDirection: 'row', marginTop: space.md }}>
                  <StudioButton
                    label={words.openThread}
                    variant="row"
                    glyph="go"
                    onPress={() => onOpen(row.id)}
                  />
                </View>

                {row.mine ? (
                  asking ? (
                    <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md }}>
                      {/* The destructive button goes where the delete action was
                          NOT — `DESIGN.md`: put under the finger that just
                          pressed, a fast second tap confirms without reading. */}
                      <StudioButton label={words.cancel} variant="row" onPress={onCancelDelete} />
                      <StudioButton
                        label={words.deleteConfirm}
                        variant="rowDanger"
                        busy={working === row.id}
                        onPress={() => onDelete(row.id)}
                      />
                    </View>
                  ) : (
                    <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md }}>
                      <StudioButton
                        label={words.rename}
                        variant="row"
                        onPress={() => onStartRename(row)}
                      />
                      <StudioButton
                        label={words.delete}
                        variant="rowDanger"
                        onPress={() => onAskDelete(row.id)}
                      />
                    </View>
                  )
                ) : null}
              </>
            )}
          </Card>
        );
      })}
    </>
  );
}
