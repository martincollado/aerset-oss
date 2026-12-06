// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from 'react';
import type { ReplayMessages } from '@/lib/i18n/messages';
import type { SectionEnvelope } from '@/lib/replay/context';

/**
 * ONE BLOCK OF THE CONTEXT, with its state in plain sight (issue #244).
 *
 * Every section of `GET /v1/flights/{id}/context` and every block of
 * `/papers` is drawn through this component, and the whole reason it exists is
 * that **a section has three states and not two**:
 *
 * - **ready** — it was consulted; the children are what was found. A ready
 *   section with nothing in it still says so IN WORDS, because an empty box reads
 *   as «nothing there» and what it means is «our source answered nothing»
 *   (`test_no_promises.py`, and `geo.py` says the same about the same data).
 * - **not consultable** — the query could not be made. The badge says so and the
 *   sentence is the API's OWN, in the reader's language: the AIS does not publish
 *   NOTAM for a flight from 2022, and the people who know that wrote the sentence
 *   for it. Ours is the fallback for a refusal that carried none.
 * - **not worked out** — nobody has asked for the crossing. It is not a failure
 *   and it is not an absence, and the panel's own button is what it offers.
 *
 * ## THE SENTENCE IS PRINTED ON EVERY STATE, including `ready`
 *
 * That is the contract and not a convenience: migration 0107 makes it a numbered
 * point — «una sección DISPONIBLE puede llevar `reason_key`. `zones` lo lleva
 * siempre» — because ENAIRE publishes no temporal validity per zone, so what can
 * be answered is «the zones published today» and not «the ones in force at the hour
 * of the flight». A section that printed its sentence only when it failed would
 * drop exactly the sentence that says which of the two questions it answered. The
 * papers do the same: «el número de serie del registro no es el que consta en el
 * inventario» rides on an AVAILABLE block.
 *
 * ## The badge is a WORD and never a colour on its own
 *
 * There is no green tick and no red cross here, and that is the rule of #223 in
 * its most literal form: a coloured dot next to «zonas UAS» is a traffic light
 * about somebody's flight, which is a verdict this product does not give. What
 * carries the state is the word — read by everybody, including whoever cannot see
 * the tone — and the tone only ever reinforces it.
 *
 * ## The sources ride WITH the section and not in a footer
 *
 * A figure whose source is three screens away is an assertion. Every section
 * prints who was asked and with what date, immediately under the answer, which is
 * also what makes «con fecha X» available to the sentence above it.
 */

/**
 * A list with a key per row, worked out BEFORE the JSX.
 *
 * Every list on this panel comes from an API that owns no stable identifier for
 * half of it: a protected space has a name, a NOTAM usually has an id, a document
 * has neither on its own — two «Seguro de responsabilidad civil» rows are a
 * perfectly normal answer. So the key is the row's own content plus its position,
 * which is unique by construction.
 *
 * It is computed here and not inside the `map` for the reason `EventList` computes
 * its own in a `useMemo`: a key that is an index is the shape that breaks the day
 * somebody adds a filter, and doing it through a helper is what keeps that a
 * decision instead of a habit — `noArrayIndexKey` says the same thing with a
 * lint rule.
 */
export function keyed<T>(items: readonly T[], of: (item: T) => string): { item: T; key: string }[] {
  return items.map((item, at) => ({ item, key: `${of(item)}#${at}` }));
}

interface Props {
  copy: ReplayMessages;
  title: string;
  envelope: SectionEnvelope;
  /** What the section found. Only mounted when the state is `ready`. */
  children?: ReactNode;
}

export default function ContextSection({ copy, title, envelope, children }: Props) {
  const badge =
    envelope.state === 'unavailable'
      ? { text: copy.context.stateUnavailable, tone: 'text-warn' }
      : envelope.state === 'pending'
        ? { text: copy.context.statePending, tone: 'text-muted-foreground' }
        : null;

  return (
    <section className="border-b border-border px-3 py-3 last:border-b-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h3 className="text-meta text-foreground">{title}</h3>
        {badge && <span className={`text-[11px] ${badge.tone}`}>{badge.text}</span>}
      </div>

      {/* The API's sentence, on whichever state carries one. See the header: it is
          written by whoever knows what was and was not asked, and ours only covers
          a refusal that arrived with none. */}
      {(envelope.reason !== null || envelope.state === 'unavailable') && (
        <p className="mt-2 max-w-[62ch] text-xs text-muted-foreground">
          {envelope.reason ?? copy.context.reasonMissing}
        </p>
      )}

      {envelope.state === 'ready' && <div className="mt-2 flex flex-col gap-2">{children}</div>}

      {envelope.state === 'pending' && (
        /* No button of its own, and that is deliberate: the crossing is ONE
           computation for the whole flight, so eight sections would offer eight
           submits for the same work. The panel's own form sits above all of them,
           under the heading, where it is visible whichever section is missing. */
        <p className="mt-2 max-w-[62ch] text-xs text-muted-foreground">
          {copy.context.pendingBody}
        </p>
      )}

      {envelope.sources.length > 0 && (
        <dl className="mt-2 flex flex-col gap-0.5">
          <dt className="text-[11px] text-muted-foreground">{copy.context.sourcesLabel}</dt>
          {envelope.sources.map((source) => (
            <dd key={`${source.name}-${source.asOf ?? ''}`} className="text-[11px] text-foreground">
              {source.url ? (
                <a
                  href={source.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="underline underline-offset-2"
                >
                  {source.name}
                </a>
              ) : (
                source.name
              )}
              {/* A source with no date is an assertion, so the date is printed
                  wherever there is one and its absence is simply visible. */}
              {source.asOf && (
                <span className="text-muted-foreground">
                  {' '}
                  {copy.context.asOfLabel} {source.asOf}
                </span>
              )}
            </dd>
          ))}
        </dl>
      )}
    </section>
  );
}
