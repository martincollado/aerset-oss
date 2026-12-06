// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from 'react';
import ContextSection, { keyed } from '@/components/replay/ContextSection';
import type { ReplayMessages } from '@/lib/i18n/messages';
import type { DocumentStanding, PaperBlock, PaperOnTheDate } from '@/lib/replay/context';

/**
 * THE DOCUMENTS OF A FLIGHT, judged on the DAY IT WAS FLOWN (issue #244).
 *
 * Three blocks share this shape — the pilot's papers, the operator's and the
 * aircraft's — and each of them carries a lead of its own that the panel composes,
 * because what a block says about ITSELF is different in all three: which crew file
 * matched, whether the operator is the account holder, whether the serial in the
 * record is the one in the inventory.
 *
 * ## «Vigente» is about a DATE, and the date is printed twice
 *
 * Once as the label beside the badge («en la fecha del vuelo (3 de octubre de
 * 2022)») and once inside the API's own note for that document («consta vigente
 * hasta el 2027-04-18»). Neither is decoration: a badge with no date is a claim
 * about today, and a licence that lapsed last week was in force for a flight in
 * March.
 *
 * ## The three tones reinforce a WORD and never replace it
 *
 * `vigente` in the ok tone, `caducado` in the warning tone, `no consta` in the
 * muted one, and the word is always there — a coloured dot with no word is a
 * traffic light, and this screen does not have one (#223). And none of the three is
 * a tone about the FLIGHT: they are facts about three documents.
 *
 * **`no consta` is the floor and never `caducado`.** The wire sends `null` for a
 * document whose expiry was read by OCR and nobody has confirmed, and the API's
 * note says exactly that; turning a missing date into an accusation is the one
 * thing this block must not do.
 *
 * ## The words are the API's and the labels are ours
 *
 * `title` is what somebody typed in `/studio/documentos` and `note` is composed by
 * `routes/flight_papers.py` out of the shared catalogue in the reader's language.
 * Both are printed exactly as they arrive. A second wording on this side would be
 * two sentences about one fact, free to disagree — the #65 failure — and the one
 * that comes from the server is the one that wins.
 */

const TONE: Record<DocumentStanding, string> = {
  valid: 'text-ok',
  expired: 'text-warn',
  unknown: 'text-muted-foreground',
};

function standingWord(copy: ReplayMessages, standing: DocumentStanding): string {
  if (standing === 'valid') return copy.papers.standingValid;
  if (standing === 'expired') return copy.papers.standingExpired;
  return copy.papers.standingUnknown;
}

/** One document row. Exported because the permit requirements list documents too,
 *  and two renderings of one row is two readings of one date. */
export function PaperRow({
  copy,
  paper,
  flightDateText,
}: {
  copy: ReplayMessages;
  paper: PaperOnTheDate;
  flightDateText: string;
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="min-w-0 text-xs text-foreground">{paper.title}</span>
        <span className={`text-[11px] ${TONE[paper.standing]}`}>
          {standingWord(copy, paper.standing)}
        </span>
        <span className="text-[11px] text-muted-foreground">
          {copy.papers.onFlightDateLabel} ({flightDateText})
        </span>
        {/* An OCR'd date nobody has confirmed. It is judged just as strictly as a
            confirmed one — the API's decision, which fails towards the safe side —
            and it is SAID, which is the other half of it. */}
        {!paper.confirmed && (
          <span className="text-[11px] text-muted-foreground">
            · {copy.papers.unconfirmedLabel}
          </span>
        )}
      </div>
      {/* The API's own sentence, with its date. Printed as it arrives. */}
      {paper.note && <span className="text-[11px] text-muted-foreground">{paper.note}</span>}
    </div>
  );
}

interface Props {
  copy: ReplayMessages;
  title: string;
  block: PaperBlock;
  /** The flight's own date, already written the reader's way by the page. */
  flightDateText: string;
  /** What this block says about itself, composed by the panel. */
  lead?: ReactNode;
}

export default function PapersBlock({ copy, title, block, flightDateText, lead }: Props) {
  return (
    <ContextSection copy={copy} title={title} envelope={block}>
      {lead}
      {block.papers.length === 0 ? (
        <p className="max-w-[62ch] text-xs text-muted-foreground">{copy.papers.documentsEmpty}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {keyed(block.papers, (paper) => `${paper.id ?? ''}-${paper.kind}-${paper.title}`).map(
            ({ item, key }) => (
              <li key={key}>
                <PaperRow copy={copy} paper={item} flightDateText={flightDateText} />
              </li>
            ),
          )}
        </ul>
      )}
    </ContextSection>
  );
}
