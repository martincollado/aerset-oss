// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import { applyCall, type Step } from '@agent-ui';
import {
  ArrowUp,
  Check,
  ChevronDown,
  History,
  Lock,
  Maximize2,
  Minimize2,
  Pencil,
  Plus,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Skeleton } from '@/components/ui/skeleton';
import { CITATION_SOURCE, citationNumbers, isFollowable } from '@/lib/citations';
import { formatDate } from '@/lib/dates';
// A TYPE import, so it is erased and this island still pulls no catalogue into
// the browser bundle — the same reason `AgentPanelMessages` comes in this way.
import type { Locale } from '@/lib/i18n';
import type { AgentPanelMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';
import { Activity, ActivitySummary, RotorStyle } from './Activity';

/**
 * The studio assistant, rebuilt for the redesign (F5).
 *
 * ## Why this is one big island
 *
 * Radix-style composition rules apply (context does not cross the Astro→React
 * boundary), and everything here shares state: the message list, the stream
 * reader, the open/maximized flags. One island, mounted once in Studio.astro
 * with `transition:persist`, so the conversation survives ClientRouter
 * navigations exactly like the old widget did.
 *
 * ## The words arrive as a PROPERTY (issue #226)
 *
 * This file imports the catalogue's TYPE and nothing else, and `Studio.astro`
 * resolves the slice once per render out of the SESSION's locale. It is not
 * tidiness: an island that imports the catalogue drags `es.ts` and `en.ts` into
 * the client bundle, marketing page copy included, because property lookups do
 * not tree-shake. Measured in the chrome wave and again in phase 1.
 *
 * **What the panel does NOT translate is most of what it shows.** The 402's
 * `detail` — counter included — and any `message` a stream error carries are
 * written by whoever refused and are printed exactly as they arrive; the
 * assistant's answer is the model's; and a source's title, publisher and
 * vintage come from `corpus_documents`, where a passage is quoted in the
 * language its authority published it in (#218). What is copy here is the
 * furniture around all three.
 *
 * ## Streaming
 *
 * POSTs to `/studio/api/agent/stream` (SSE piped from the API) and reads the
 * body with a ReadableStream reader. Events: `session` pins the thread id,
 * `call` shows which tool is being consulted while you wait, `delta` appends
 * text as the model produces it, `done` closes the turn, `error` renders a
 * retryable failure. A non-200 before the stream opens is the plan gate.
 *
 * ## A cap is not an outage
 *
 * The 402 and «the assistant is down» arrive by the same path and must NOT
 * look alike. A breakdown wears the destructive border and invites a retry; a
 * plan cap is painted like `PlanNotice` — hairline, grey, no fill — with its
 * counter (written by the same function that rejects) and the one exit that
 * exists: /precios while there is a rung above, Soporte at the top. See
 * `Msg.tone`.
 *
 * ## Honest rendering
 *
 * The model writes Markdown and the prompt asks it to (see `agent/chat.py`): this
 * is a compliance product and a condition you cannot see is a condition that
 * does not get met. `Markdown` paints it with headings, lists, bolds, tables,
 * quotes and code.
 *
 * **Never through `innerHTML`.** The incoming text may contain retrieved
 * normative corpus, that is, content we do not control, so React NODES are built
 * —which escape by definition— and only the closed list of constructions below
 * is interpreted. Nothing else is interpreted.
 *
 * And there is an exception that is a decision, not an oversight: **a link
 * written by the model is NOT made clickable**, because it may be made up; the
 * text and the address are shown in plain. The ONLY links that can be pressed
 * are those of the source list, which the model does not write: they come from
 * `corpus_documents`, from our own database.
 */

/** A corpus source, numbered by the API in the turn it was retrieved in. */
type Cite = {
  n: number;
  title?: string | null;
  source?: string | null;
  url?: string | null;
  vintage?: string | null;
};

/** One answer the assistant offers as a chip (the `ask` event, wave 92). */
type AskOption = { value: string; label: string };

/**
 * The question a turn ended on. Painted as chips under the answer of the LAST
 * model message only, and only while nothing else is being sent: a chip on an
 * old turn would send an answer to a question the conversation has moved past.
 */
type Ask = { question: string; options: AskOption[]; freeText: boolean };

type Msg = {
  /**
   * The `agent_messages` row, which is what gets rated. It arrives with the streaming
   * `done` event and with the transcript on reopening. While it is not there, voting
   * is not offered: a thumb with no destination would be a button that does nothing.
   */
  id?: string;
  /** `true` useful, `false` not useful, `null`/absent not voted. */
  feedback?: boolean | null;
  role: 'user' | 'model' | 'system';
  content: string;
  /**
   * What the turn consulted, with what each one took. Wave 93: it used to be a
   * list of NAMES, which could say what was looked at and never how long it
   * took nor whether it failed.
   */
  calls?: Step[];
  /**
   * The turn ran out of steps. It rides on the message and is painted as CHROME
   * — it used to be concatenated into `content`, so a sentence the model never
   * wrote read as the end of its answer.
   */
  truncated?: boolean;
  /**
   * The sources backing the answer. They arrive through the streaming `sources`
   * event and are recovered from the transcript on reopening the conversation.
   * Empty when `SHOW_CITATIONS=false`, which is when the prompt is also FORBIDDEN
   * to number: with no list, a dangling `[1]` looks like a broken answer.
   */
  citations?: Cite[];
  /**
   * Only system messages carry it, and it decides the FRAME (issue #163).
   *
   * `failure` is a breakdown — the assistant is down, the stream broke — and
   * wears the destructive border, because something is wrong and retrying is
   * the answer. `planCap` is the 402: nothing is broken, the plan's monthly
   * allowance ran out, and it is painted like `PlanNotice` — hairline on the
   * left, mono label, grey copy, the link as the only ink, no `destructive`
   * and no fill (`DESIGN.md`, which already said the assistant's cap message
   * should look like that notice).
   *
   * They travelled the same path until today, so a plan limit was framed in
   * red like an outage. That is the fourth time this repository has paid for
   * «un límite de plan comunicado como un fallo se lee como un producto roto»,
   * and the first time it was the frame rather than the words.
   */
  tone?: 'failure' | 'planCap';
  /** Only system messages carry it: a 402 with a rung above links to /precios. */
  upgrade?: boolean;
  /**
   * The question with options the assistant put to the reader (wave 92). It
   * arrives through the `ask` event, BEFORE the text; the text restates the
   * question, so a conversation reopened from the transcript keeps the question
   * and loses only the chips — there is no second channel to answer through.
   */
  ask?: Ask;
};

/**
 * A row of the history (issue #197).
 *
 * `mine` and `author` are not decoration: the list MIXES what is yours with what
 * a colleague shared, and a list that mixes without saying so is worse than one
 * that mixes nothing. `shared_at` is the date it has been shared from, or `null`
 * if it is private — which is how they are all born.
 */
type SessionRow = {
  id: string;
  title: string;
  updated_at: string;
  mine: boolean;
  shared_at: string | null;
  author: string | null;
};

/**
 * The API's tool name → what the catalogue calls it.
 *
 * The table stays here and the WORDING went to the catalogue, which is the same
 * split `AccountMenu.tsx` made with its addresses. It could not have gone the
 * other way round even if we had wanted it to: `search_regulation` names a
 * normative surface, and `test_i18n_frontier.py` refuses a catalogue key whose
 * segments do — so the row is keyed `lawCatalogue`, exactly as the navigation
 * keys the same word and for the reason written in `StudioSectionKey`.
 */
const TOOL_KEYS: Record<string, keyof AgentPanelMessages['toolLabels']> = {
  list_projects: 'projects',
  list_shoots: 'shoots',
  list_equipment: 'equipment',
  expiring_documents: 'documents',
  flight_hours: 'flightLog',
  search_regulation: 'lawCatalogue',
  find_aerodromes: 'aerodromes',
  drone_specs: 'droneCatalogue',
};

/**
 * What a tool is called, and what is shown when the table does not know it.
 *
 * The two callers answer that last question differently and both were already
 * doing so: a chip prints the raw name —it is an id we have not named yet, and
 * inventing a label would hide that— and the line that is being read WHILE the
 * turn runs prints an ellipsis, because a bare identifier mid-sentence reads
 * like a bug. That is why the fallback is a parameter and not a decision here.
 */
function toolLabel(name: string, copy: AgentPanelMessages, unknown = name): string {
  const key = TOOL_KEYS[name];
  return key ? copy.toolLabels[key] : unknown;
}

// --- Markdown -----------------------------------------------------------------
// A small renderer of our own instead of a library: it is ~150 lines, the
// grammar we accept is CLOSED on purpose (what is not here is painted as text)
// and a Markdown dependency in the browser brings by default exactly what we do
// not want, raw HTML and clickable links.

type Item = { text: string; depth: number };
type Block =
  | { kind: 'h'; level: number; text: string }
  | { kind: 'p'; text: string }
  | { kind: 'ul'; items: Item[] }
  | { kind: 'ol'; items: Item[] }
  | { kind: 'quote'; text: string }
  | { kind: 'code'; text: string }
  | { kind: 'table'; head: string[]; rows: string[][] }
  | { kind: 'hr' };

const RE_FENCE = /^\s*```/;
const RE_HEADING = /^(#{1,6})\s+(.*)$/;
const RE_UL = /^(\s*)[-*•]\s+(.*)$/;
const RE_OL = /^(\s*)\d+[.)]\s+(.*)$/;
const RE_HR = /^\s*(?:---+|\*\*\*+|___+)\s*$/;
const RE_QUOTE = /^\s*>\s?(.*)$/;
/** The dash row that turns two lines with pipes into a table. */
const RE_TABLE_SEP = /^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$/;

function cells(line: string): string[] {
  return line
    .replace(/^\s*\|/, '')
    .replace(/\|\s*$/, '')
    .split('|')
    .map((c) => c.trim());
}

function isTableHead(lines: string[], i: number): boolean {
  const next = lines[i + 1];
  return lines[i].includes('|') && next?.includes('|') === true && RE_TABLE_SEP.test(next);
}

/** Does another block start here? It is what cuts a paragraph with no blank line. */
function isBlockStart(lines: string[], i: number): boolean {
  const l = lines[i];
  if (!l.trim()) return true;
  if (RE_FENCE.test(l) || RE_HR.test(l) || RE_HEADING.test(l)) return true;
  if (RE_QUOTE.test(l) || RE_UL.test(l) || RE_OL.test(l)) return true;
  return isTableHead(lines, i);
}

function parseBlocks(text: string): Block[] {
  const lines = text.split('\n');
  const blocks: Block[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }

    if (RE_FENCE.test(line)) {
      const buf: string[] = [];
      i++;
      while (i < lines.length && !RE_FENCE.test(lines[i])) buf.push(lines[i++]);
      i++; // the closing fence; if it is missing, it closed itself at the end of the text
      blocks.push({ kind: 'code', text: buf.join('\n') });
      continue;
    }

    if (RE_HR.test(line)) {
      blocks.push({ kind: 'hr' });
      i++;
      continue;
    }

    const heading = RE_HEADING.exec(line);
    if (heading) {
      blocks.push({ kind: 'h', level: heading[1].length, text: heading[2] });
      i++;
      continue;
    }

    if (isTableHead(lines, i)) {
      const head = cells(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|'))
        rows.push(cells(lines[i++]));
      blocks.push({ kind: 'table', head, rows });
      continue;
    }

    if (RE_QUOTE.test(line)) {
      const buf: string[] = [];
      for (
        let q = RE_QUOTE.exec(lines[i]);
        q;
        q = i < lines.length ? RE_QUOTE.exec(lines[i]) : null
      ) {
        buf.push(q[1]);
        i++;
      }
      blocks.push({ kind: 'quote', text: buf.join('\n') });
      continue;
    }

    const ordered = RE_OL.test(line);
    if (ordered || RE_UL.test(line)) {
      const items: Item[] = [];
      while (i < lines.length) {
        const m = ordered ? RE_OL.exec(lines[i]) : RE_UL.exec(lines[i]);
        if (m) {
          // A two-space indent is one level. Only one nesting level: more
          // levels in a 400px bubble are not read, they are guessed.
          items.push({ text: m[2], depth: Math.min(1, Math.floor(m[1].length / 2)) });
          i++;
          continue;
        }
        // An indented line that does NOT open a bullet: it continues the previous one.
        const cont = lines[i];
        if (items.length && cont.trim() && /^\s{2,}/.test(cont) && !isBlockStart(lines, i)) {
          items[items.length - 1].text += ` ${cont.trim()}`;
          i++;
          continue;
        }
        break;
      }
      blocks.push({ kind: ordered ? 'ol' : 'ul', items });
      continue;
    }

    const buf = [lines[i++]];
    while (i < lines.length && !isBlockStart(lines, i)) buf.push(lines[i++]);
    blocks.push({ kind: 'p', text: buf.join('\n') });
  }

  return blocks;
}

/**
 * The formatted runs inside a line.
 *
 * The order of the alternatives IS the grammar: `code` first (so that nothing
 * inside it gets interpreted), then the Markdown link, then bold, then the
 * citation `[2]` and finally italics. Italics with `_` are left out on purpose:
 * `used_shared_only` carries two underscores and would be painted in italics.
 *
 * Assembled with `new RegExp` instead of written as a literal so the citation
 * shape lives in ONE place, `lib/citations.ts`, which is what `node --test` can
 * exercise: a `.tsx` island cannot be imported without a bundler, and a second
 * copy of that shape here is a copy that drifts. Every alternative is
 * non-capturing on purpose — `String.split` emits EVERY captured group, so an
 * inner group would inject stray runs into the token list.
 */
const INLINE = new RegExp(
  `(${[
    '`[^`\\n]+`', // `code`
    '\\[[^\\]\\n]+\\]\\([^)\\s]+\\)', // [text](url) — before the citation: `[1](url)` is a link
    '\\*\\*[^*\\n]+\\*\\*', // **bold**
    CITATION_SOURCE, // [1] · [2, 3] · [1 (AESA, Ed.02)]
    '\\*[^*\\n]+\\*', // *italics*
  ].join('|')})`,
);
const RE_LINK = /^\[([^\]\n]+)\]\(([^)\s]+)\)$/;

function inline(text: string, cites: Map<number, Cite>, prefix: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  text.split(INLINE).forEach((part, j) => {
    if (!part) return;
    const key = `${prefix}-${j}`;
    if (part.startsWith('`') && part.endsWith('`')) {
      out.push(
        <code key={key} className="bg-muted rounded px-1 font-mono text-[0.85em]">
          {part.slice(1, -1)}
        </code>,
      );
      return;
    }
    if (part.startsWith('**') && part.endsWith('**')) {
      out.push(
        <strong key={key} className="text-foreground font-semibold">
          {part.slice(2, -2)}
        </strong>,
      );
      return;
    }
    const link = RE_LINK.exec(part);
    if (link) {
      // See the header: a link from the model may be made up, so it is read but
      // not pressed.
      out.push(
        <span key={key}>
          {link[1]} <span className="text-muted-foreground break-all">({link[2]})</span>
        </span>,
      );
      return;
    }
    // The model also writes `[1 (AESA, Ed.02)]`, and its parenthesis is dropped
    // here rather than printed: the attribution beside a citation comes from
    // `corpus_documents`, and the model's own guess about which document it
    // read is the same class of unverified claim as the link above. See
    // `lib/citations.ts` for the whole reasoning.
    const numbers = citationNumbers(part);
    if (numbers) {
      for (const n of numbers) {
        out.push(<CiteMark key={`${key}-${n}`} n={n} cite={cites.get(n)} />);
      }
      return;
    }
    if (part.length > 2 && part.startsWith('*') && part.endsWith('*')) {
      out.push(<em key={key}>{part.slice(1, -1)}</em>);
      return;
    }
    out.push(<span key={key}>{part}</span>);
  });
  return out;
}

/** A paragraph or cell: loose line breaks are respected. */
function Lines({
  text,
  cites,
  prefix,
}: {
  text: string;
  cites: Map<number, Cite>;
  prefix: string;
}) {
  return (
    <>
      {text.split('\n').map((line, i) => (
        <span key={`${prefix}-l${i}`}>
          {i > 0 && <br />}
          {inline(line, cites, `${prefix}-l${i}`)}
        </span>
      ))}
    </>
  );
}

/** The top-level bullets with theirs hanging off them. */
function nest(items: Item[]): { text: string; children: string[] }[] {
  const top: { text: string; children: string[] }[] = [];
  for (const it of items) {
    if (it.depth > 0 && top.length) top[top.length - 1].children.push(it.text);
    else top.push({ text: it.text, children: [] });
  }
  return top;
}

function ListItems({
  items,
  cites,
  prefix,
}: {
  items: Item[];
  cites: Map<number, Cite>;
  prefix: string;
}) {
  return (
    <>
      {nest(items).map((it, i) => (
        <li key={`${prefix}-i${i}`}>
          <Lines text={it.text} cites={cites} prefix={`${prefix}-i${i}`} />
          {it.children.length > 0 && (
            <ul className="marker:text-muted-foreground mt-1 list-[circle] space-y-0.5 pl-4">
              {it.children.map((child, k) => (
                <li key={`${prefix}-i${i}-c${k}`}>
                  <Lines text={child} cites={cites} prefix={`${prefix}-i${i}-c${k}`} />
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </>
  );
}

function Markdown({ text, citations }: { text: string; citations?: Cite[] }) {
  const cites = new Map((citations ?? []).map((c) => [c.n, c]));
  return (
    <div className="space-y-2">
      {parseBlocks(text).map((b, i) => {
        const key = `b${i}`;
        switch (b.kind) {
          case 'h':
            return (
              <h4
                key={key}
                className={cn(
                  'font-display text-foreground pt-1 font-semibold first:pt-0',
                  b.level <= 2 ? 'text-[0.95rem]' : 'text-sm',
                )}
              >
                <Lines text={b.text} cites={cites} prefix={key} />
              </h4>
            );
          case 'ul':
            return (
              <ul key={key} className="marker:text-muted-foreground list-disc space-y-1 pl-4">
                <ListItems items={b.items} cites={cites} prefix={key} />
              </ul>
            );
          case 'ol':
            return (
              <ol key={key} className="marker:text-muted-foreground list-decimal space-y-1 pl-4">
                <ListItems items={b.items} cites={cites} prefix={key} />
              </ol>
            );
          case 'quote':
            return (
              <blockquote
                key={key}
                className="border-border text-muted-foreground border-l-2 pl-3 italic"
              >
                <Lines text={b.text} cites={cites} prefix={key} />
              </blockquote>
            );
          case 'code':
            return (
              <pre key={key} className="bg-muted overflow-x-auto rounded-md p-2">
                <code className="font-mono text-[0.75rem] leading-relaxed">{b.text}</code>
              </pre>
            );
          case 'table':
            // The table overflows INSIDE its box: in a 400px panel, a wide
            // table pushing the bubble breaks the whole conversation.
            return (
              <div key={key} className="-mx-1 overflow-x-auto px-1">
                <table className="text-[0.72rem]">
                  <thead>
                    <tr>
                      {b.head.map((h, j) => (
                        <th key={`${key}-h${j}`} className="px-0 py-1.5 pr-3 text-[0.6rem]">
                          <Lines text={h} cites={cites} prefix={`${key}-h${j}`} />
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {b.rows.map((row, r) => (
                      <tr key={`${key}-r${r}`}>
                        {row.map((cell, c) => (
                          <td key={`${key}-r${r}c${c}`} className="px-0 py-1.5 pr-3 text-[0.72rem]">
                            <Lines text={cell} cites={cites} prefix={`${key}-r${r}c${c}`} />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          case 'hr':
            return <hr key={key} className="border-border" />;
          default:
            return (
              <p key={key}>
                <Lines text={b.text} cites={cites} prefix={key} />
              </p>
            );
        }
      })}
    </div>
  );
}

/**
 * The `[2]` in the text, already resolved against the source list.
 *
 * If the number has no known source the bracket is painted as it is: linking it
 * to something else would be worse than leaving it without a link.
 */
function CiteMark({ n, cite }: { n: number; cite?: Cite }) {
  if (!cite) return <span className="text-muted-foreground">[{n}]</span>;
  const label = [cite.title, cite.source, cite.vintage].filter(Boolean).join(' · ');
  const chip = 'bg-primary/10 text-primary ml-0.5 rounded px-1 align-super font-mono text-[0.6rem]';
  // Only an address a browser can actually open becomes a link: most of the
  // corpus carries a stored-file identity rather than a location, and a link
  // that cannot be followed is the rule below with the failure on our side.
  // The scheme is spelled out in `isFollowable` and deliberately not here:
  // this file is the fixture of `test_comment_stripping.py`, and a pair of
  // slashes inside a comment of it moves where the naive lexer resynchronises,
  // which silently retires the very bug the fixture exists to reproduce.
  // The chip stays a chip, with the same tooltip.
  if (!isFollowable(cite.url)) {
    return (
      <span className={chip} title={label}>
        {n}
      </span>
    );
  }
  return (
    <a
      href={cite.url ?? undefined}
      target="_blank"
      rel="noopener noreferrer"
      title={label}
      className={cn(chip, 'hover:bg-primary/20 no-underline')}
    >
      {n}
    </a>
  );
}

/** The backing of the answer: what was cited and where it is. */
function Sources({ cites, copy }: { cites: Cite[]; copy: AgentPanelMessages }) {
  if (!cites.length) return null;
  return (
    <div className="border-border/60 mt-2.5 space-y-1 border-t pt-2">
      {/* The studio's mono-uppercase register: the section label is `.text-meta-xs`.
          The HEADING is ours and travels; everything under it —title, publisher,
          vintage— comes from `corpus_documents` and is printed as it is. */}
      <p className="text-meta-xs text-muted-foreground">{copy.sources.label}</p>
      {cites.map((c) => {
        const meta = [c.source, c.vintage].filter(Boolean).join(' · ');
        return (
          <div key={c.n} className="flex gap-1.5 text-[0.7rem] leading-snug">
            <span className="text-muted-foreground shrink-0 font-mono">[{c.n}]</span>
            <span className="min-w-0">
              {isFollowable(c.url) ? (
                <a
                  href={c.url ?? undefined}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="underline underline-offset-2"
                >
                  {c.title || c.url}
                </a>
              ) : (
                <span>{c.title || copy.sources.untitled}</span>
              )}
              {meta && <span className="text-muted-foreground"> · {meta}</span>}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/**
 * The assistant's question, as buttons (wave 92).
 *
 * `DESIGN.md`'s rule for actions applies — these are actions, not tags, so they
 * are framed like secondary buttons and not like the mono rows of the activity
 * above, which are labels. Pressing one SENDS the option's label as the next
 * message, through the same `send` the keyboard uses; the caption says whether
 * a typed answer is also fine.
 */
function AskChips({
  ask,
  copy,
  onPick,
}: {
  ask: Ask;
  copy: AgentPanelMessages;
  onPick: (value: string) => void;
}) {
  if (!ask.options.length) return null;
  return (
    <div className="mt-2.5 space-y-1.5">
      <p className="text-meta-xs text-muted-foreground">
        {ask.freeText ? copy.ask.pickOrType : copy.ask.pick}
      </p>
      <div className="flex flex-wrap gap-1.5">
        {ask.options.map((o) => (
          <button
            key={o.value}
            type="button"
            onClick={() => onPick(o.value)}
            className="border-foreground/30 bg-background text-foreground hover:bg-accent rounded-md border px-2.5 py-1 text-xs font-medium transition-colors"
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

/**
 * The thumb of an answer (issue #103).
 *
 * Three composition decisions, and all three come from `DESIGN.md`:
 *
 * · **Neither the thumb up nor the thumb down is coloured.** In this product red
 *   already means «this is broken or it affects you» and green is operational
 *   state; a thumb down is neither of those two things — it is an opinion about
 *   OUR answer. The marked vote is told apart by ink and weight, and the
 *   direction is said by the shape of the icon, not by a made-up colour.
 * · **Voting does not wait for the reason.** The thumb is sent as soon as it is
 *   pressed; the reason box opens afterwards and is optional. The other way
 *   round —opening the box and recording nothing until it is submitted— turns a
 *   click into a form, and then there are neither thumbs nor reasons.
 * · **A vote cannot be withdrawn.** Pressing the thumb that is already marked
 *   does nothing; changing your mind is pressing the other one. What already
 *   went out to LangSmith cannot be withdrawn from there, and offering a button
 *   here that only cleans our half would leave the two saying different things.
 */
function Feedback({
  value,
  onVote,
  copy,
}: {
  value: boolean | null | undefined;
  onVote: (useful: boolean, comment: string) => void;
  copy: AgentPanelMessages;
}) {
  const [comment, setComment] = useState('');
  const [sent, setSent] = useState(false);

  const vote = (useful: boolean) => {
    if (value === useful) return;
    setSent(false);
    onVote(useful, '');
  };

  const icon = (activo: boolean) =>
    cn(
      'rounded-md p-1 transition-colors',
      activo ? 'text-foreground bg-accent' : 'text-muted-foreground hover:text-foreground',
    );

  return (
    <div className="border-border/60 mt-2 border-t pt-1.5">
      <div className="flex items-center gap-0.5">
        <span className="text-meta-2xs text-muted-foreground mr-1">{copy.feedback.question}</span>
        <button
          type="button"
          onClick={() => vote(true)}
          aria-label={copy.feedback.usefulLabel}
          aria-pressed={value === true}
          title={copy.feedback.useful}
          className={icon(value === true)}
        >
          <ThumbsUp className="size-3.5" />
        </button>
        <button
          type="button"
          onClick={() => vote(false)}
          aria-label={copy.feedback.notUsefulLabel}
          aria-pressed={value === false}
          title={copy.feedback.notUseful}
          className={icon(value === false)}
        >
          <ThumbsDown className="size-3.5" />
        </button>
      </div>

      {value === false && !sent && (
        <form
          className="mt-1.5 flex items-end gap-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            const text = comment.trim();
            if (!text) return;
            onVote(false, text);
            setSent(true);
          }}
        >
          <textarea
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            rows={1}
            maxLength={1000}
            placeholder={copy.feedback.reasonPlaceholder}
            aria-label={copy.feedback.reasonLabel}
            className="border-input placeholder:text-muted-foreground max-h-24 flex-1 resize-none rounded-md border bg-transparent px-2 py-1 text-base outline-none sm:text-[0.72rem]"
            style={{ fieldSizing: 'content' } as React.CSSProperties}
          />
          {/* Keeps its width (ADR-058): this form's field and its action share
              ONE row, so the phone rule that stretches a submit to the form's
              width would squeeze the field to a letter. */}
          <button
            type="submit"
            data-intrinsic-width
            disabled={!comment.trim()}
            className="text-muted-foreground hover:text-foreground rounded-md p-1 transition-colors disabled:opacity-40"
            aria-label={copy.feedback.sendLabel}
            title={copy.feedback.send}
          >
            <Check className="size-3.5" />
          </button>
        </form>
      )}
      {sent && (
        <p className="text-muted-foreground mt-1 font-mono text-[0.6rem]">{copy.feedback.thanks}</p>
      )}
    </div>
  );
}

/**
 * A conversation from the history, with its two actions (issue #139).
 *
 * **Renaming is in place and with no dialog**: the title turns into a field.
 * Enter saves, Escape discards and leaving the field saves — it is what any
 * editable list does, and forcing someone to aim at a tiny button in a 400 px
 * panel would be worse.
 *
 * **Deleting is confirmed on the row itself and the button changes place**,
 * which is the written rule of `DESIGN.md`: a browser `confirm()` gets crossed
 * with Enter without reading it, and there is no wastebasket here — a thread
 * with the assistant can have hours of work behind it.
 *
 * **And since #197 a row may not be yours.** Then it carries no action at all
 * —neither rename, nor delete, nor share— and it does carry the name of whoever
 * had it. The buttons are not shown greyed out: a button you can see and that
 * does not respond is worse than one that is not there, and the API would answer
 * 403 anyway, which is where the real frontier lives.
 *
 * **Sharing is confirmed just like deleting, and for a reason of its own**:
 * withdrawing it later stops showing it, and it cannot undo what somebody already
 * read. The warning goes where it is useful —before— and not on withdrawing it.
 */
function SessionItem({
  row,
  active,
  onOpen,
  onRename,
  onDelete,
  onShare,
  copy,
  locale,
}: {
  row: SessionRow;
  active: boolean;
  onOpen: () => void;
  onRename: (title: string) => void;
  onDelete: () => void;
  onShare: (shared: boolean) => void;
  copy: AgentPanelMessages;
  locale: Locale;
}) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(row.title);
  const [confirming, setConfirming] = useState(false);
  const [sharing, setSharing] = useState(false);
  const fieldRef = useRef<HTMLInputElement>(null);

  // Focus is set with a ref and not with `autoFocus`: that attribute steals the
  // focus when the node mounts, which in an island that hydrates can happen
  // without anybody having asked for anything. Here the field appears ONLY after
  // pressing «Renombrar», so carrying the cursor over is continuing the gesture,
  // not interrupting it.
  useEffect(() => {
    if (editing) fieldRef.current?.focus();
  }, [editing]);

  // The words of this panel AND its date now travel in the account's language.
  //
  // The date used to be the exception, with the note that says why written right
  // here: `formatDate` has taken a locale since the foundations wave and this
  // island was handed a slice and never a locale, so it fell to the default. It
  // read `14 ago, 09:12` to somebody whose whole studio was in English, in the
  // one list where a date is the only thing telling two conversations apart.
  //
  // Passing it is the second property this island takes, and it is a STRING and
  // not a second slice — two characters, no catalogue behind it, so it costs the
  // browser nothing (the reason the copy comes down as a slice is written in the
  // header). It is the same locale `Studio.astro` already resolved once out of
  // the session, so there is no second answer to «what language is this person
  // reading» anywhere in the tree.
  const dateFmt = formatDate(row.updated_at, 'dayMonthTime', locale);

  if (editing) {
    return (
      <div className="bg-accent rounded-md px-2 py-2">
        <input
          ref={fieldRef}
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              setEditing(false);
              onRename(title);
            }
            if (e.key === 'Escape') {
              e.preventDefault();
              setTitle(row.title);
              setEditing(false);
            }
          }}
          onBlur={() => {
            setEditing(false);
            onRename(title);
          }}
          aria-label={copy.history.nameLabel}
          className="w-full bg-transparent text-sm outline-none"
        />
        <span className="text-muted-foreground font-mono text-[0.6rem]">
          {copy.history.nameHint}
        </span>
      </div>
    );
  }

  return (
    <div
      className={cn(
        'group hover:bg-accent flex items-center gap-1 rounded-md px-1 transition-colors',
        active && 'bg-accent',
      )}
    >
      <button type="button" onClick={onOpen} className="min-w-0 flex-1 px-2 py-2.5 text-left">
        <span className="block truncate text-sm">{row.title}</span>
        <span className="text-muted-foreground flex items-center gap-1.5 font-mono text-[0.65rem]">
          {dateFmt}
          {/* Whose it is, when it is not the viewer's. On your own ones the name
              is not labelled —they would all be the same and it would say
              nothing— and being shared is labelled, which is what does change. */}
          {!row.mine && row.author && (
            <span className="flex items-center gap-1">
              <Users className="size-3" />
              {row.author}
            </span>
          )}
          {row.mine && row.shared_at && (
            <span className="text-ok flex items-center gap-1 uppercase">
              <Users className="size-3" />
              {copy.history.shared}
            </span>
          )}
        </span>
      </button>

      {!row.mine ? (
        // Somebody else's thread carries no actions. The label says why it is
        // here, which is the only question that seeing it in your list raises.
        <span className="text-muted-foreground shrink-0 pr-2 font-mono text-[0.6rem] uppercase">
          {copy.history.readOnly}
        </span>
      ) : sharing ? (
        // It is confirmed like the deletion and with the same button order: what
        // appears under the cursor is `Cancelar`, not the action.
        <span className="flex shrink-0 items-center gap-1 pr-1">
          <button
            type="button"
            onClick={() => {
              setSharing(false);
              onShare(true);
            }}
            className="border-foreground hover:bg-foreground hover:text-background rounded-md border px-2 py-1 font-mono text-[0.6rem] uppercase transition-colors"
          >
            {copy.history.share}
          </button>
          <button
            type="button"
            onClick={() => setSharing(false)}
            className="text-muted-foreground hover:text-foreground rounded-md px-2 py-1 font-mono text-[0.6rem] uppercase"
          >
            {copy.history.cancel}
          </button>
        </span>
      ) : confirming ? (
        // **`Cancelar` goes ON THE RIGHT, which is where the bin was.** Measured
        // on screen: when confirming in place, the button that appears under the
        // cursor is the one that takes the second click of whoever was in a
        // hurry. With this order that click cancels; with the natural one
        // —destructive on the right— the confirmation confirmed nothing.
        <span className="flex shrink-0 items-center gap-1 pr-1">
          <button
            type="button"
            onClick={onDelete}
            className="border-destructive text-destructive hover:bg-destructive hover:text-background rounded-md border px-2 py-1 font-mono text-[0.6rem] uppercase transition-colors"
          >
            {copy.history.delete}
          </button>
          <button
            type="button"
            onClick={() => setConfirming(false)}
            className="text-muted-foreground hover:text-foreground rounded-md px-2 py-1 font-mono text-[0.6rem] uppercase"
          >
            {copy.history.cancel}
          </button>
        </span>
      ) : (
        <span className="flex shrink-0 items-center gap-0.5 pr-1">
          <button
            type="button"
            onClick={() => {
              setTitle(row.title);
              setEditing(true);
            }}
            aria-label={`${copy.history.renameBefore}${row.title}${copy.history.renameAfter}`}
            title={copy.history.rename}
            className="text-muted-foreground hover:text-foreground rounded-md p-1.5 transition-colors"
          >
            <Pencil className="size-3.5" />
          </button>
          {/* Sharing asks for confirmation; WITHDRAWING does not, because the
              failure only goes in one direction: stopping showing something is
              fixed by sharing it again, and showing it by accident is not. */}
          <button
            type="button"
            onClick={() => (row.shared_at ? onShare(false) : setSharing(true))}
            aria-label={
              row.shared_at
                ? `${copy.history.unshareBefore}${row.title}${copy.history.unshareAfter}`
                : `${copy.history.shareBefore}${row.title}${copy.history.shareAfter}`
            }
            title={row.shared_at ? copy.history.unshareTitle : copy.history.shareTitle}
            className={cn(
              'rounded-md p-1.5 transition-colors',
              row.shared_at
                ? 'text-ok hover:text-foreground'
                : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {row.shared_at ? <Users className="size-3.5" /> : <Lock className="size-3.5" />}
          </button>
          <button
            type="button"
            onClick={() => setConfirming(true)}
            aria-label={`${copy.history.deleteBefore}${row.title}${copy.history.deleteAfter}`}
            title={copy.history.delete}
            className="text-muted-foreground hover:text-destructive rounded-md p-1.5 transition-colors"
          >
            <Trash2 className="size-3.5" />
          </button>
        </span>
      )}
    </div>
  );
}

interface Props {
  /**
   * The panel's words in the account's language (issue #226).
   *
   * A slice handed down by `Studio.astro`, never an import: see the header for
   * what an island importing the catalogue costs the browser, and for the three
   * things this panel shows that are NOT in here.
   */
  copy: AgentPanelMessages;
  /**
   * The account's language, for the ONE thing here that is not a string of copy:
   * the date of each conversation in the history (issue #226).
   *
   * A locale code and not a second slice — `formatDate` composes the date from
   * it with `Intl`, and a slice would mean shipping month names this island
   * already gets for free. It is the same value `Studio.astro` resolved out of
   * the session to pick `copy`, handed down rather than resolved again: two
   * answers to «what language is this person reading», inside one render, is how
   * the words and the date end up disagreeing.
   */
  locale: Locale;
}

export default function AgentPanel({ copy, locale }: Props) {
  const [open, setOpen] = useState(false);
  const [maxi, setMaxi] = useState(false);
  const [view, setView] = useState<'chat' | 'history'>('chat');
  const [messages, setMessages] = useState<Msg[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [liveSteps, setLiveSteps] = useState<Step[]>([]);
  /**
   * `Date.now()` of when the turn started, or `null` when nothing is running.
   *
   * It is what the clock counts from. Held here and not in `Activity` because
   * the island is what knows a turn began — the component is chrome and a
   * component that started its own clock would restart it on every re-render,
   * which is once per streamed frame.
   */
  const [turnStartedAt, setTurnStartedAt] = useState<number | null>(null);
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  /**
   * Whether `sessions` is an ANSWER (issue #297). It used to be read as one at
   * all times: while the list was being fetched, and when the fetch failed, the
   * history said «Todavía no hay conversaciones» — the second of those a
   * statement about somebody's data made on no data at all. Now the empty
   * sentence is printed only on `ready`, a placeholder while `loading`, and a
   * failure is said as one.
   */
  const [historyState, setHistoryState] = useState<'loading' | 'ready' | 'failed'>('loading');
  /**
   * The failure of a deletion, which is the ONLY thing in this list that the
   * list itself cannot show (wave 80). It hangs over the history and not on the
   * row: the row it belongs to is still there, unchanged, and a complaint
   * pinned to it would read as a property of that conversation.
   */
  const [historyError, setHistoryError] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const scrollToEnd = useCallback(() => {
    requestAnimationFrame(() => {
      const node = scrollRef.current;
      if (node) node.scrollTop = node.scrollHeight;
    });
  }, []);

  useEffect(() => {
    if (open && view === 'chat') inputRef.current?.focus();
  }, [open, view]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  const loadSessions = useCallback(async () => {
    setHistoryState((current) => (current === 'ready' ? 'ready' : 'loading'));
    try {
      const res = await fetch('/studio/api/agent/sessions');
      if (!res.ok) throw new Error(String(res.status));
      setSessions(await res.json());
      setHistoryState('ready');
    } catch {
      // Keep what was on screen, if anything: a refresh that failed does not
      // make the conversations already listed stop existing.
      setHistoryState('failed');
      setHistoryError(copy.history.loadFailed);
    }
  }, [copy.history.loadFailed]);

  const openHistory = useCallback(() => {
    setView('history');
    setHistoryError(null);
    setHistoryState('loading');
    void loadSessions();
  }, [loadSessions]);

  const openSession = useCallback(
    async (id: string) => {
      try {
        const res = await fetch(`/studio/api/agent/messages?session_id=${id}`);
        if (!res.ok) return;
        // `calls` and `citations` come ALREADY parsed by the API. It used to read
        // a raw `tool_calls` that that endpoint has never returned, so a
        // reopened conversation silently lost its backing.
        const rows: {
          id: string;
          role: string;
          content: string;
          feedback?: boolean | null;
          calls?: { name: string }[];
          citations?: Cite[];
        }[] = await res.json();
        setMessages(
          rows.map((r) => ({
            id: r.id,
            role: r.role as Msg['role'],
            content: r.content,
            // The vote it already had. Without this, reopening a conversation would
            // offer to vote again on what was voted and lose the marked thumb.
            feedback: r.feedback ?? null,
            // A reopened transcript has the names and not the timings: the
            // row keeps what was looked at, and how long it took is a fact of
            // the turn that nobody had a reason to persist. `ms: 0` is the
            // honest value and the summary drops it rather than printing a 0.
            calls: (r.calls ?? []).map((c, n) => ({
              id: `${c.name}-${n}`,
              name: c.name,
              state: 'done' as const,
              ms: 0,
            })),
            citations: r.citations ?? [],
          })),
        );
        setSessionId(id);
        setView('chat');
        scrollToEnd();
      } catch {
        /* the conversation does not block the new chat */
      }
    },
    [scrollToEnd],
  );

  const newConversation = useCallback(() => {
    setMessages([]);
    setSessionId(null);
    setView('chat');
    inputRef.current?.focus();
  }, []);

  /**
   * Renaming and deleting (issue #139).
   *
   * Both of them ASK the server for the list again instead of patching up the
   * array they already have. It is the written rule: this is an island with state
   * and it cannot reload the page, so the state is remade with what the database
   * says — if the deletion never happened, the row reappears, which is the truth.
   * A `window.location.reload()` here would lose the open conversation.
   */
  const renameSession = useCallback(
    async (id: string, title: string) => {
      try {
        const res = await fetch(`/studio/api/agent/sessions?session_id=${id}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ title }),
        });
        if (!res.ok) return;
      } catch {
        /* the name did not change; the list below will show it as it was */
      }
      await loadSessions();
    },
    [loadSessions],
  );

  /**
   * Sharing with the studio, or withdrawing it (issue #197).
   *
   * It ASKS for the list again like the other two, and here it matters more: if
   * the server rejected the change —because the thread is not the presser's— the
   * row has to be repainted as it really is and not as the screen believed.
   */
  const shareSession = useCallback(
    async (id: string, shared: boolean) => {
      try {
        await fetch(`/studio/api/agent/sessions?session_id=${id}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ shared }),
        });
      } catch {
        /* the list below will say what there is */
      }
      await loadSessions();
    },
    [loadSessions],
  );

  /**
   * Delete, and SAY SO WHEN IT DOES NOT HAPPEN (wave 80, `borrado-dossier.md`
   * §6.5).
   *
   * It checked `res.ok` and returned in silence, **with the sentence already
   * written and already served by its own route** — `sessions.ts` answers
   * `{error}` with the refusal's own `detail` and falls back to
   * `studioApi.deleteConversationFailed`. What the person saw was the row
   * coming back on the next `loadSessions()` with nothing said, which is
   * indistinguishable from a deletion that worked and then undid itself. The
   * server's sentence is preferred because it is the one that knows WHY (a 403
   * on somebody else's thread reads nothing like a 502); the panel's own is for
   * the case with no server on the other end.
   *
   * `null` first on every press, so a second attempt does not stand under the
   * complaint of the first one.
   */
  const deleteSession = useCallback(
    async (id: string) => {
      setHistoryError(null);
      try {
        const res = await fetch(`/studio/api/agent/sessions?session_id=${id}`, {
          method: 'DELETE',
        });
        if (!res.ok) {
          // Never unconditional: the success is a 204 with no body, and a
          // refusal that came from outside this route may not be JSON either.
          const said = await res
            .json()
            .then((body: { error?: string }) => body?.error)
            .catch(() => null);
          setHistoryError(said || copy.history.deleteFailed);
          return;
        }
      } catch {
        setHistoryError(copy.history.deleteFailed);
        return;
      }
      // If the one that went is the one that is open, the screen cannot be left
      // showing the messages of something that no longer exists.
      setSessionId((abierta) => {
        if (abierta === id) setMessages([]);
        return abierta === id ? null : abierta;
      });
      await loadSessions();
    },
    [copy.history.deleteFailed, loadSessions],
  );

  /**
   * The thumb (issue #103).
   *
   * It is painted BEFORE the server answers and undone if it answers badly: a
   * rating button that takes half a second to mark gets pressed twice. And what
   * cannot happen —the issue says so— is that a failure here breaks the chat, so
   * there is no path in which this throws.
   */
  const vote = useCallback(async (id: string, useful: boolean, comment: string) => {
    setMessages((m) => m.map((x) => (x.id === id ? { ...x, feedback: useful } : x)));
    let ok = false;
    try {
      const res = await fetch(`/studio/api/agent/feedback?message_id=${id}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ useful, comment }),
      });
      ok = res.ok;
    } catch {
      ok = false;
    }
    if (!ok) {
      setMessages((m) => m.map((x) => (x.id === id ? { ...x, feedback: null } : x)));
    }
  }, []);

  /**
   * `text` is what a chip sends (the option's label); the keyboard sends `input`.
   * One path for both, deliberately: a chip is a typed answer somebody did not
   * have to type, and the transcript, the row and the API see no difference.
   */
  const send = useCallback(
    async (text?: string) => {
      const question = (text ?? input).trim();
      if (!question || busy) return;
      setInput('');
      setBusy(true);
      setLiveSteps([]);
      setTurnStartedAt(Date.now());
      setMessages((m) => [
        ...m,
        { role: 'user', content: question },
        { role: 'model', content: '' },
      ]);
      scrollToEnd();

      const appendToLast = (text: string) => {
        setMessages((m) => {
          const copy = m.slice();
          const last = copy[copy.length - 1];
          copy[copy.length - 1] = { ...last, content: last.content + text };
          return copy;
        });
        scrollToEnd();
      };
      /**
       * The sources arrive BEFORE the text that cites them (the API sends them as
       * soon as the tool answers), so the `[2]` already finds its 2 the moment it
       * is painted. They accumulate by number: two searches in a row in the same
       * turn extend the list, they do not replace it.
       */
      const addSources = (sources: Cite[]) => {
        setMessages((m) => {
          const copy = m.slice();
          const last = copy[copy.length - 1];
          const known = new Set((last.citations ?? []).map((c) => c.n));
          copy[copy.length - 1] = {
            ...last,
            citations: [...(last.citations ?? []), ...sources.filter((s) => !known.has(s.n))],
          };
          return copy;
        });
      };
      /**
       * The turn ended without an answer. `tone` is NOT cosmetic — see `Msg`:
       * `planCap` is a plan cap and must never wear the outage frame.
       */
      const failLast = (
        content: string,
        tone: 'failure' | 'planCap' = 'failure',
        upgrade = false,
      ) => {
        setMessages((m) => [...m.slice(0, -1), { role: 'system', content, tone, upgrade }]);
        scrollToEnd();
      };
      /** The `ask` event lands on the model bubble being written, chips included. */
      const askLast = (ask: Ask) => {
        setMessages((m) => {
          const rows = m.slice();
          const last = rows[rows.length - 1];
          rows[rows.length - 1] = { ...last, ask };
          return rows;
        });
        scrollToEnd();
      };

      try {
        const res = await fetch('/studio/api/agent/stream', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ message: question, session_id: sessionId }),
        });

        if (!res.ok || !res.body) {
          const err = await res
            .json()
            .catch(() => ({}) as { detail?: string; error?: string; upgradable?: boolean });
          // The 402 is the plan gate and nothing else here is, so the status
          // alone decides the frame — including the EXPERT ceiling, which is a
          // 402 with `upgradable: false` and was until today painted in red like
          // an outage twice over.
          //
          // The link to /precios only if there really is a plan above. The API
          // says so in the 402 (`upgradable`), because since issue #118 the top
          // plan has a ceiling too: offering a bigger allowance to an
          // Expert is sending them to a closed door, and that turns a deliberate
          // cap into a product that looks broken. Absent is read as `true`, which
          // is what happened before it existed.
          //
          // The counter («Has usado las 10 consultas…») rides inside `detail`,
          // written by the SAME function that rejects (`tenancy.py`). The panel
          // must not compose its own: a copied number drifts from the one that
          // says no, and then the screen lies about what it is counting. That is
          // also why `detail` is not translated here (issue #226): it arrives in
          // the reader's language and re-wording it would make this screen a
          // second authority on what happened. The fallback IS ours, because
          // there is no sentence to print when the body carried none.
          const planCap = res.status === 402;
          failLast(
            err.detail || err.error || copy.unavailable,
            planCap ? 'planCap' : 'failure',
            planCap && err.upgradable !== false,
          );
          return;
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        // Accumulated HERE and mirrored into state, because `applyCall` folds a
        // frame onto the list and reading that list out of `useState` inside
        // the loop would fold onto whatever React had rendered last.
        let turnSteps: Step[] = [];

        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const events = buffer.split('\n\n');
          buffer = events.pop() ?? '';
          for (const raw of events) {
            const line = raw.trim();
            if (!line.startsWith('data:')) continue;
            let ev: {
              type: string;
              session_id?: string;
              message_id?: string;
              name?: string;
              // The three of wave 93. Declared here even though they are read
              // in `applyCall`: this literal is what the panel says the wire
              // carries, and `test_agent_sse_vocabulary.py` crosses it against
              // what the panel reads — a field read and not declared is the
              // `/modelos` incident, and the guard says so.
              id?: string;
              state?: string;
              ms?: number;
              text?: string;
              message?: string;
              truncated?: boolean;
              sources?: Cite[];
              question?: string;
              options?: AskOption[];
              free_text?: boolean;
            };
            try {
              ev = JSON.parse(line.slice(5));
            } catch {
              continue;
            }
            if (ev.type === 'session' && ev.session_id) setSessionId(ev.session_id);
            else if (ev.type === 'call' && ev.name) {
              turnSteps = applyCall(turnSteps, ev);
              setLiveSteps(turnSteps);
            } else if (ev.type === 'sources' && ev.sources?.length) addSources(ev.sources);
            else if (ev.type === 'delta' && ev.text) appendToLast(ev.text);
            else if (ev.type === 'ask' && ev.question) {
              askLast({
                question: ev.question,
                options: (ev.options ?? []).filter((o) => o?.value && o.label),
                freeText: ev.free_text === true,
              });
            } else if (ev.type === 'done') {
              setMessages((m) => {
                // `rows` and not `copy`: the prop that carries this island's words
                // is called `copy`, and the local shadowed it — which is how the
                // truncation notice ended up being looked up on an array.
                const rows = m.slice();
                const last = rows[rows.length - 1];
                rows[rows.length - 1] = {
                  ...last,
                  calls: turnSteps,
                  // The row is already written, so from here on it can be voted
                  // on. Before the `done` it does not exist.
                  id: ev.message_id,
                  // A FLAG and never text appended to the answer: it describes
                  // the turn, not the subject, and the reader has to be able to
                  // tell those apart. Painted below the bubble as chrome.
                  truncated: ev.truncated === true,
                };
                return rows;
              });
            } else if (ev.type === 'error') {
              failLast(ev.message ?? copy.unfinished);
            }
          }
        }
      } catch {
        failLast(copy.connectionLost);
      } finally {
        setBusy(false);
        setLiveSteps([]);
        setTurnStartedAt(null);
        inputRef.current?.focus();
      }
    },
    [busy, copy, input, scrollToEnd, sessionId],
  );

  /**
   * The words the shared activity chrome paints, in this island's language.
   *
   * `@agent-ui` carries no catalogue on purpose — the studio is bilingual and
   * the panel is served in Spanish — so each side hands it its own. `thinking`
   * and `consultingPrefix` were already here; what is new is the rest.
   */
  const activityCopy = useMemo(
    () => ({
      thinking: copy.thinking,
      working: copy.activity.working,
      busyLabel: copy.activity.busyLabel,
      failed: copy.activity.failed,
      calls: copy.activity.calls,
    }),
    [copy],
  );
  const labelOf = useCallback((name: string) => toolLabel(name, copy, name), [copy]);

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        data-agent-launcher
        className="bg-foreground text-background fixed right-4 bottom-4 z-50 flex items-center gap-2 rounded-full px-4 py-2.5 shadow-lg transition-transform hover:scale-[1.03] print:hidden"
        aria-label={copy.open}
      >
        <Sparkles className="size-4" />
        <span className="text-sm font-medium">{copy.title}</span>
      </button>
    );
  }

  return (
    <div
      role="dialog"
      aria-label={copy.dialogLabel}
      className={cn(
        'border-border bg-background fixed z-50 flex flex-col overflow-hidden border shadow-2xl print:hidden',
        // Mobile: full screen always — a floating 400px panel on a phone is a
        // slot. Desktop: floating or maximised.
        'inset-0 rounded-none',
        maxi
          ? 'sm:inset-6 sm:rounded-lg'
          : 'sm:top-auto sm:right-4 sm:bottom-4 sm:left-auto sm:h-[600px] sm:max-h-[85vh] sm:w-[400px] sm:rounded-lg',
      )}
    >
      {/* The rotor's keyframes, declared once per mounted panel. Idempotent:
          the same animation name twice is the same animation. */}
      <RotorStyle />
      <header className="border-border flex items-center gap-1 border-b px-3 py-2">
        <Sparkles className="text-muted-foreground size-4" />
        <span className="font-display flex-1 truncate text-sm font-medium">
          {view === 'history' ? copy.header.historyTitle : copy.title}
        </span>
        <button
          type="button"
          onClick={newConversation}
          title={copy.header.newConversation}
          aria-label={copy.header.newConversation}
          className="text-muted-foreground hover:text-foreground hover:bg-accent rounded-md p-1.5 transition-colors"
        >
          <Plus className="size-4" />
        </button>
        <button
          type="button"
          onClick={view === 'history' ? () => setView('chat') : openHistory}
          title={copy.header.history}
          aria-label={copy.header.historyLabel}
          className={cn(
            'text-muted-foreground hover:text-foreground hover:bg-accent rounded-md p-1.5 transition-colors',
            view === 'history' && 'bg-accent text-foreground',
          )}
        >
          <History className="size-4" />
        </button>
        <button
          type="button"
          onClick={() => setMaxi((v) => !v)}
          title={maxi ? copy.header.restore : copy.header.maximise}
          aria-label={maxi ? copy.header.restoreLabel : copy.header.maximise}
          className="text-muted-foreground hover:text-foreground hover:bg-accent hidden rounded-md p-1.5 transition-colors sm:block"
        >
          {maxi ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
        </button>
        <button
          type="button"
          onClick={() => setOpen(false)}
          title={copy.header.minimise}
          aria-label={copy.header.minimiseLabel}
          className="text-muted-foreground hover:text-foreground hover:bg-accent rounded-md p-1.5 transition-colors"
        >
          <ChevronDown className="size-4 sm:hidden" />
          <X className="hidden size-4 sm:block" />
        </button>
      </header>

      {view === 'history' ? (
        <div className="flex-1 overflow-y-auto p-2">
          <div className="mx-auto w-full max-w-3xl">
            {historyError && (
              <p
                role="alert"
                className="border-destructive/40 text-muted-foreground mb-2 rounded-md border p-2 text-xs leading-relaxed"
              >
                {historyError}
              </p>
            )}
            {historyState === 'loading' && sessions.length === 0 && (
              <div role="status" aria-busy="true" className="space-y-1 p-1">
                <span className="sr-only">{copy.history.loading}</span>
                {/* Three rows the height of a conversation row: title and date. */}
                {[0, 1, 2].map((n) => (
                  <div key={n} aria-hidden="true" className="space-y-2 rounded-md px-3 py-2.5">
                    <Skeleton className="h-4 w-3/4" />
                    <Skeleton className="h-3 w-1/3" />
                  </div>
                ))}
              </div>
            )}
            {historyState === 'ready' && sessions.length === 0 && (
              <p className="text-muted-foreground p-4 text-center text-sm">{copy.history.empty}</p>
            )}
            {/* The promise, written where the list is read and not on a settings
              screen: whoever looks at their history is the one who wonders who
              else sees it. It is the same discipline as the plan notice stuck to
              the closed action. */}
            {sessions.length > 0 && (
              <p className="text-muted-foreground px-3 pb-2 font-mono text-[0.6rem] leading-relaxed">
                {copy.history.privacy}
              </p>
            )}
            {sessions.map((s) => (
              <SessionItem
                key={s.id}
                row={s}
                active={s.id === sessionId}
                onOpen={() => void openSession(s.id)}
                onRename={(title) => void renameSession(s.id, title)}
                onDelete={() => void deleteSession(s.id)}
                onShare={(shared) => void shareSession(s.id, shared)}
                copy={copy}
                locale={locale}
              />
            ))}
          </div>
        </div>
      ) : (
        <>
          {/* LA COLUMNA DE LECTURA, y existe por el modo maximizado.
              Maximizado el cajón es `inset-6`, o sea casi la ventana entera: en
              un monitor ancho eso repartía la conversación entre los dos bordes
              —la pregunta pegada a la derecha, la respuesta a la izquierda y
              1.200 px de blanco en medio— y una conversación así deja de leerse
              como una conversación. El `max-w` no hace NADA en el cajón flotante
              de 400 px, así que va sin condicional: una sola maqueta para los dos
              modos en vez de dos que se separan. */}
          <div ref={scrollRef} className="flex-1 overflow-y-auto p-3">
            <div className="mx-auto w-full max-w-3xl space-y-3">
              {messages.length === 0 && (
                <div className="text-muted-foreground flex h-full flex-col items-center justify-center gap-2 p-6 text-center">
                  <Sparkles className="size-6" />
                  <p className="text-sm">{copy.empty.lead}</p>
                  <p className="font-mono text-[0.65rem]">{copy.empty.examples}</p>
                </div>
              )}
              {messages.map((m, i) => (
                <div key={i} className={cn('flex', m.role === 'user' && 'justify-end')}>
                  <div
                    className={cn(
                      'max-w-[85%] rounded-lg px-3 py-2 text-sm leading-relaxed',
                      m.role === 'user' && 'bg-primary text-primary-foreground',
                      m.role === 'model' && 'bg-muted',
                      // Two frames, and the difference is what the message MEANS.
                      // A plan cap gets the `PlanNotice` register: hairline on
                      // the left, no fill, no `destructive` — there is nothing
                      // broken here and nothing to retry.
                      m.role === 'system' &&
                        (m.tone === 'planCap'
                          ? 'border-border text-muted-foreground w-full max-w-full rounded-none border-l-2 py-1 pr-0 pl-3'
                          : 'border-destructive/40 text-muted-foreground border'),
                    )}
                  >
                    {m.role === 'system' && m.tone === 'planCap' && (
                      <p className="text-meta text-muted-foreground">{copy.planCapLabel}</p>
                    )}
                    {/* While the turn runs, the LIVE block: the rotor, the
                      clock and every consultation as it happens. It replaces
                      the one-line «consultando rodajes», which said the last
                      tool and could say neither how long nor how many. */}
                    {!m.content && busy && i === messages.length - 1 && (
                      <Activity
                        steps={liveSteps}
                        startedAt={turnStartedAt}
                        copy={activityCopy}
                        label={labelOf}
                      />
                    )}
                    {m.content ? <Markdown text={m.content} citations={m.citations} /> : null}
                    {m.role === 'model' && !!m.content && (
                      <Sources cites={m.citations ?? []} copy={copy} />
                    )}
                    {/* And afterwards, the same list FOLDED. A finished turn's
                      steps left open turn a ten-turn transcript into a wall. */}
                    {m.role === 'model' && !!m.calls?.length && !!m.content && (
                      <ActivitySummary steps={m.calls} copy={activityCopy} label={labelOf} />
                    )}
                    {/* CHROME and not text: it is a fact about the turn, so it
                      goes beside the answer and never inside it. */}
                    {m.role === 'model' && m.truncated && !!m.content && (
                      <p className="text-muted-foreground border-border mt-1.5 border-l-2 pl-2 font-mono text-[0.65rem]">
                        {copy.truncatedNotice}
                      </p>
                    )}
                    {/* The question's chips: last model bubble only, and only
                      while nothing is in flight — the answer to a question is
                      the NEXT message, so an old question has no chips. */}
                    {m.role === 'model' && !!m.ask && !busy && i === messages.length - 1 && (
                      <AskChips ask={m.ask} copy={copy} onPick={(value) => void send(value)} />
                    )}
                    {/* Only when the row exists and the turn has finished: during
                      the streaming the answer is still being written and rating
                      it half-done would mean nothing. */}
                    {m.role === 'model' && !!m.content && !!m.id && (
                      <Feedback
                        value={m.feedback}
                        onVote={(useful, comment) => void vote(m.id as string, useful, comment)}
                        copy={copy}
                      />
                    )}
                    {/* The way out, and only the one that exists. With a rung
                      above, /precios; at the top of the ladder there is none,
                      so it points at Soporte — the same pair `PlanNotice` and
                      the 402 itself already use at both ends of this road. The
                      message for a top-plan ceiling points at support and had
                      no door to say it through. */}
                    {m.upgrade && (
                      <a
                        href="/precios"
                        className="text-foreground mt-2 block text-xs underline underline-offset-4"
                      >
                        {copy.planCapUpgrade}
                      </a>
                    )}
                    {m.tone === 'planCap' && !m.upgrade && (
                      <a
                        href="/studio/soporte"
                        className="text-foreground mt-2 block text-xs underline underline-offset-4"
                      >
                        {copy.planCapSupport}
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <form
            className="border-border border-t p-2"
            onSubmit={(e) => {
              e.preventDefault();
              void send();
            }}
          >
            <div className="border-input bg-background focus-within:ring-ring mx-auto flex w-full max-w-3xl items-end gap-1.5 rounded-lg border px-2 py-1.5 focus-within:ring-1">
              {/* 16 px on a phone, never less: iOS zooms the page into any
                  field set smaller when it takes focus, and the zoomed panel
                  pushed the send button off the right edge. No border or focus
                  shadow of its own: the row around it is the field (the house
                  `textarea` rule drew a second box inside it). */}
              <textarea
                ref={inputRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    void send();
                  }
                }}
                rows={1}
                placeholder={copy.input.placeholder}
                aria-label={copy.input.label}
                className="placeholder:text-muted-foreground max-h-32 flex-1 resize-none border-0 bg-transparent px-1 py-1 text-base shadow-none outline-none focus:shadow-none sm:text-sm"
                style={{ fieldSizing: 'content' } as React.CSSProperties}
              />
              {/* Keeps its width (ADR-058): without it the phone rule in
                  `global.css` stretched this button to the whole row and left
                  the question field one letter wide (owner, iPhone, 2026-10-31). */}
              <button
                type="submit"
                data-intrinsic-width
                disabled={busy || !input.trim()}
                aria-label={copy.input.send}
                className="bg-primary text-primary-foreground rounded-md p-1.5 transition-opacity disabled:opacity-40"
              >
                <ArrowUp className="size-4" />
              </button>
            </div>
            <p className="text-muted-foreground mx-auto mt-1.5 w-full max-w-3xl px-1 text-center font-mono text-[0.6rem]">
              {copy.disclaimer}
            </p>
          </form>
        </>
      )}
    </div>
  );
}
