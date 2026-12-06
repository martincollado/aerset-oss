// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from 'react';
import { useState } from 'react';
import type { ReplayMessages } from '@/lib/i18n/messages';
import { FLIGHT_PALETTE, flightColor } from '@/lib/replay/colors';

/**
 * WHAT A PERSON WROTE ON THIS FLIGHT — its name, its colour, its notes — and the
 * two things a person can delete from it.
 *
 * Everything else on this screen is what an aircraft measured. This row is the
 * only part of it a human decides, and that is why it is the only part that is
 * editable: a flight called «vuelo 412 · 03/10/2022» is a row nobody finds again,
 * and a flight called «Presa del Ebro, atardecer» is one somebody finds in a list
 * of four hundred.
 *
 * ## It saves WITHOUT reloading, and that is a house rule
 *
 * `feedback_responsive_ux`: after an edit the screen re-reads what changed and
 * paints it; it never reloads. So the save is a `fetch` to
 * `/studio/vuelos/<id>` (the only address the browser may call — the API token
 * lives on the server and never in the document) and what comes back is what got
 * STORED. The row paints the answer, not the form: a name the server trimmed
 * differently must show as the server holds it.
 *
 * ## No `<form>`, and it is not laziness
 *
 * Native constraint validation refuses to submit ANYTHING when one field fails,
 * so a 121-character name would block the notes and the colour with it — the rule
 * `DESIGN.md` writes three times and `test_native_validation.py` enforces. There
 * is no `<form>`, no `required`, no `maxlength` that blocks: the two limits are
 * checked by the endpoint, which can name the field in a sentence.
 *
 * ## THE TWO DELETIONS, in two steps, with the consequence written out
 *
 * Deleting the telemetry of a flight destroys the only copy of 4.323 samples: the
 * record it came from is not kept, so «volver a importarlo» means finding the file
 * again. Deleting the pilot's own trace destroys the measured VLOS distance. Both
 * are one button that opens a panel saying exactly what goes and exactly what
 * stays, and a second button that does it. Two steps, no typing a magic word —
 * what makes a destructive action safe is understanding it, and a person who has
 * read the sentence and pressed the second button has understood it.
 *
 * The copy says what is lost and does not soften it, and it does not pretend
 * there is a bin: there is not.
 *
 * ## What this row never says
 *
 * Nothing here judges the flight (#223). A colour is a label the reader chose,
 * not a verdict; the notes are printed as they were written.
 */

interface Props {
  copy: ReplayMessages;
  flightId: string;
  /** As the API holds them right now. */
  name: string | null;
  color: string | null;
  notes: string | null;
  /** Only offered when this flight actually carries the pilot's own series — which
   *  means only to whoever the API served it to. */
  hasPilotTrack: boolean;
  /** Called after the pilot's series has really been deleted, so the map can drop
   *  the layer and the figures can drop the VLOS distance. */
  onPilotDeleted: () => void;
  /** Only offered while the flight has photos; after the deletion the strip and
   *  the marks go with `onPhotosDeleted`, with no reload (wave 64b). */
  hasPhotos: boolean;
  onPhotosDeleted: () => void;
  /**
   * What sits at the END of this row: sharing and exporting (issue #248).
   *
   * A slot and not two more props, because those two are neither of this
   * component's business — one makes a caducable link, the other builds a file —
   * and they live here for one reason of placement: this is the only row of the
   * screen that is ABOUT the flight rather than about the instant the cursor is
   * on. A bar of their own underneath would take height off a cockpit.
   */
  actions?: ReactNode;
}

/** Which of the two destructive panels is open, if either. */
type Confirming = 'telemetry' | 'pilot' | 'photos' | null;
type Saving = 'idle' | 'saving' | 'saved';

export default function FlightIdentity({
  copy,
  flightId,
  name,
  color,
  notes,
  hasPilotTrack,
  onPilotDeleted,
  hasPhotos,
  onPhotosDeleted,
  actions,
}: Props) {
  const [storedName, setStoredName] = useState(name);
  const [storedColor, setStoredColor] = useState<string | null>(flightColor(color));
  const [storedNotes, setStoredNotes] = useState(notes);

  const [editing, setEditing] = useState(false);
  const [draftName, setDraftName] = useState(storedName ?? '');
  const [draftColor, setDraftColor] = useState<string | null>(storedColor);
  const [draftNotes, setDraftNotes] = useState(storedNotes ?? '');
  const [saving, setSaving] = useState<Saving>('idle');
  const [failure, setFailure] = useState<string | null>(null);

  const [confirming, setConfirming] = useState<Confirming>(null);
  const [pilotGone, setPilotGone] = useState(false);
  const [photosGone, setPhotosGone] = useState(false);
  const [busy, setBusy] = useState(false);

  const open = () => {
    setDraftName(storedName ?? '');
    setDraftColor(storedColor);
    setDraftNotes(storedNotes ?? '');
    setFailure(null);
    setSaving('idle');
    setEditing(true);
  };

  const save = async () => {
    setSaving('saving');
    setFailure(null);
    try {
      const response = await fetch(`/studio/vuelos/${flightId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          display_name: draftName.trim() === '' ? null : draftName,
          color: draftColor,
          notes: draftNotes.trim() === '' ? null : draftNotes,
        }),
      });
      const answer = (await response.json().catch(() => null)) as {
        display_name?: string | null;
        color?: string | null;
        notes?: string | null;
        error?: string;
      } | null;
      if (!response.ok) {
        setFailure(answer?.error ?? copy.identityFailed);
        setSaving('idle');
        return;
      }
      // What the SERVER holds, not what the form said. See the header.
      setStoredName(answer?.display_name ?? null);
      setStoredColor(flightColor(answer?.color));
      setStoredNotes(answer?.notes ?? null);
      setSaving('saved');
      setEditing(false);
    } catch {
      setFailure(copy.identityFailed);
      setSaving('idle');
    }
  };

  const remove = async (series: 'telemetry' | 'pilot' | 'photos') => {
    setBusy(true);
    setFailure(null);
    try {
      const response = await fetch(`/studio/vuelos/${flightId}?series=${series}`, {
        method: 'DELETE',
      });
      if (!response.ok) {
        const answer = (await response.json().catch(() => null)) as { error?: string } | null;
        setFailure(answer?.error ?? copy.deleteFailed);
        setBusy(false);
        return;
      }
      setConfirming(null);
      setBusy(false);
      if (series === 'photos') {
        // Same shape as the pilot's series: the strip and the marks go now, the
        // screen stays, because the flight is still here.
        setPhotosGone(true);
        onPhotosDeleted();
        return;
      }
      if (series === 'pilot') {
        // The layer, the switch and the VLOS figure go NOW, with no reload: the
        // series is gone on the server and the screen has to say the same thing.
        setPilotGone(true);
        onPilotDeleted();
        return;
      }
      // The telemetry IS this screen. With it gone there is nothing here to
      // repaint, so it goes back to the logbook — where the flight's row still
      // is, which is the point of the sentence in `deleteTelemetryBody`. An
      // `assign` and not a `reload`: the address changes because the answer to
      // «what is on this screen» changed.
      window.location.assign('/studio/vuelos');
    } catch {
      setFailure(copy.deleteFailed);
      setBusy(false);
    }
  };

  const button =
    'rounded-md border border-border px-2 py-1 text-[11px] text-foreground hover:bg-accent';
  /**
   * A swatch's own colour, as an inline style.
   *
   * Inline and not a class, which is the opposite of what this repository usually
   * does with colour — and the reason is that this one is DATA. It arrives from
   * the API as `#rrggbb` (`flights.color`, 0106), so there is no token to name and
   * no class Tailwind could have generated: a `bg-[${hex}]` is a class the
   * scanner never sees, which emits no CSS at all and paints nothing.
   * `test_web_tokens.py` guards the token NAMES this file reads, and this reads
   * none.
   */
  const swatch = (hex: string | null) =>
    hex === null ? undefined : ({ background: hex } as const);

  return (
    <div className="flex shrink-0 flex-col gap-2 border-b border-border bg-card px-3 py-2 md:px-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span
          aria-hidden="true"
          className="h-3 w-3 shrink-0 rounded-full border border-border"
          style={swatch(storedColor)}
        />
        <h2 className="min-w-0 font-display text-sm text-foreground">
          {storedName ?? <span className="text-muted-foreground">{copy.namePlaceholder}</span>}
        </h2>
        {!editing && (
          <button type="button" className={button} onClick={open}>
            {copy.identityEdit}
          </button>
        )}
        {saving === 'saved' && !editing && (
          <span className="text-[11px] text-ok" role="status">
            {copy.identitySaved}
          </span>
        )}
        {!editing && storedNotes && (
          <p className="min-w-0 flex-1 truncate text-[11px] text-muted-foreground">{storedNotes}</p>
        )}
        {/* `ml-auto` and not a `justify-between` on the row: the notes above are
            `flex-1` when they are there, and with them absent the actions would
            otherwise sit glued to the name. */}
        {actions && <span className="ml-auto flex shrink-0 items-center gap-2">{actions}</span>}
      </div>

      {editing && (
        <div className="flex flex-col gap-2">
          <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
            {copy.nameLabel}
            {/* `type="text"`, always. See the header. */}
            <input
              type="text"
              value={draftName}
              onChange={(event) => setDraftName(event.target.value)}
              placeholder={copy.namePlaceholder}
              className="w-full max-w-[36rem] rounded-md border border-border bg-background px-2 py-1 text-sm text-foreground"
            />
          </label>

          <fieldset className="border-0 p-0">
            <legend className="text-[11px] text-muted-foreground">{copy.colorLabel}</legend>
            <div className="mt-1 flex flex-wrap items-center gap-1">
              <button
                type="button"
                aria-pressed={draftColor === null}
                aria-label={copy.colorNone}
                title={copy.colorNone}
                onClick={() => setDraftColor(null)}
                className={`h-6 w-6 rounded-full border border-border ${
                  draftColor === null ? 'ring-2 ring-foreground' : ''
                }`}
              />
              {FLIGHT_PALETTE.map((choice) => (
                <button
                  key={choice.hex}
                  type="button"
                  aria-pressed={draftColor === choice.hex}
                  aria-label={copy.colorNames[choice.name] ?? choice.name}
                  title={copy.colorNames[choice.name] ?? choice.name}
                  onClick={() => setDraftColor(choice.hex)}
                  style={swatch(choice.hex)}
                  className={`h-6 w-6 rounded-full border border-border ${
                    draftColor === choice.hex ? 'ring-2 ring-foreground' : ''
                  }`}
                />
              ))}
              {/* A colour the row already holds that is not one of the six is
                  shown as a seventh swatch rather than silently dropped: it is a
                  legal value of the column, and a picker that could not show it
                  would make «save» look like it had cleared it. */}
              {draftColor && !FLIGHT_PALETTE.some((choice) => choice.hex === draftColor) && (
                <span
                  aria-hidden="true"
                  style={swatch(draftColor)}
                  className="h-6 w-6 rounded-full border border-border ring-2 ring-foreground"
                />
              )}
            </div>
          </fieldset>

          <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
            {copy.notesLabel}
            <textarea
              value={draftNotes}
              onChange={(event) => setDraftNotes(event.target.value)}
              rows={2}
              className="w-full max-w-[52rem] rounded-md border border-border bg-background px-2 py-1 text-sm text-foreground"
            />
          </label>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={save}
              disabled={saving === 'saving'}
              className="rounded-md bg-primary px-3 py-1 text-[11px] font-medium text-primary-foreground disabled:opacity-60"
            >
              {saving === 'saving' ? copy.identitySaving : copy.identitySave}
            </button>
            <button type="button" className={button} onClick={() => setEditing(false)}>
              {copy.identityCancel}
            </button>
          </div>
        </div>
      )}

      {/* --- The two deletions ------------------------------------------------- */}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          className="rounded-md border border-destructive/40 px-2 py-1 text-[11px] text-destructive hover:bg-destructive/10"
          onClick={() => setConfirming(confirming === 'telemetry' ? null : 'telemetry')}
          aria-expanded={confirming === 'telemetry'}
        >
          {copy.deleteTelemetryTitle}
        </button>
        {hasPilotTrack && !pilotGone && (
          <button
            type="button"
            className="rounded-md border border-destructive/40 px-2 py-1 text-[11px] text-destructive hover:bg-destructive/10"
            onClick={() => setConfirming(confirming === 'pilot' ? null : 'pilot')}
            aria-expanded={confirming === 'pilot'}
          >
            {copy.deletePilotTitle}
          </button>
        )}
        {pilotGone && (
          <span className="text-[11px] text-muted-foreground" role="status">
            {copy.deletePilotDone}
          </span>
        )}
        {hasPhotos && !photosGone && (
          <button
            type="button"
            className="rounded-md border border-destructive/40 px-2 py-1 text-[11px] text-destructive hover:bg-destructive/10"
            onClick={() => setConfirming(confirming === 'photos' ? null : 'photos')}
            aria-expanded={confirming === 'photos'}
          >
            {copy.deletePhotosTitle}
          </button>
        )}
        {photosGone && (
          <span className="text-[11px] text-muted-foreground" role="status">
            {copy.deletePhotosDone}
          </span>
        )}
      </div>

      {confirming && (
        <div className="max-w-[70ch] rounded-lg border border-destructive/50 bg-background p-3">
          <p className="text-xs text-foreground">
            {confirming === 'telemetry'
              ? copy.deleteTelemetryBody
              : confirming === 'photos'
                ? copy.deletePhotosBody
                : copy.deletePilotBody}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => remove(confirming)}
              /* `.btn-danger` and not a hand-rolled fill: the pair of tokens
                 behind it is the one `global.css` measured at 5,15:1, and
                 `test_text_contrast.py` is what keeps it that way. */
              className="btn-danger disabled:cursor-not-allowed disabled:opacity-50"
            >
              {confirming === 'telemetry'
                ? copy.deleteTelemetryConfirm
                : confirming === 'photos'
                  ? copy.deletePhotosConfirm
                  : copy.deletePilotConfirm}
            </button>
            <button type="button" className={button} onClick={() => setConfirming(null)}>
              {copy.deleteCancel}
            </button>
          </div>
        </div>
      )}

      {failure && (
        <p className="max-w-[70ch] text-[11px] text-destructive" role="alert">
          {failure}
        </p>
      )}
    </div>
  );
}
