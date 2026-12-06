// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AircraftModel3D } from '@/lib/aircraft3d/models';
import type { Model3DMessages } from '@/lib/i18n/messages';

/**
 * The line every 3D model is drawn with. With a credit it is a licence
 * obligation (CC BY) and a statement of what the model IS — the community's,
 * not the maker's; without one it is own work and only the statement remains.
 * Written once for the two screens that draw one. See `lib/aircraft3d/models.ts`.
 */
export default function ModelCredit({
  aircraft,
  copy,
  compact = false,
}: {
  aircraft: AircraftModel3D;
  copy: Model3DMessages;
  /** In the cockpit's bar: author and licence only, the rest in the tooltip. */
  compact?: boolean;
}) {
  const credit = aircraft.credit;
  if (!credit) {
    // Own work: nothing to attribute. The cockpit's 64 px row has no room for
    // a note nobody asked for; the catalogue and the analysis screen print it.
    if (compact) return null;
    return (
      <p className="truncate font-mono text-[11px] text-muted-foreground" title={copy.ownNote}>
        {copy.ownNote}
      </p>
    );
  }
  const licenceLabel = credit.licence || copy.licenceUnknown;
  const full = `${copy.creditBefore}${credit.author} · ${licenceLabel}. ${copy.communityNote}`;
  const author = credit.sourceUrl ? (
    <a href={credit.sourceUrl} rel="noopener noreferrer" target="_blank" className="underline">
      {credit.author}
    </a>
  ) : (
    <span>{credit.author}</span>
  );
  if (compact) {
    // The cockpit's 64 px row: the author's name, linked to the work — whose
    // page states the licence — with the whole credit in the tooltip.
    return (
      <p className="truncate font-mono text-[11px] text-muted-foreground" title={full}>
        {author}
      </p>
    );
  }
  return (
    <p className="truncate font-mono text-[11px] text-muted-foreground" title={full}>
      {copy.creditBefore}
      {author}
      {' · '}
      {credit.licenceUrl ? (
        <a href={credit.licenceUrl} rel="noopener noreferrer" target="_blank" className="underline">
          {licenceLabel}
        </a>
      ) : (
        <span>{licenceLabel}</span>
      )}
    </p>
  );
}
