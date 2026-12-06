// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReplayPhotoMessages } from '@/lib/i18n/messages';
import { clock, indexAt, type ReplayModel } from '@/lib/replay/model';
import type { PhotoMark } from '@/lib/replay/photos';

/**
 * One embedded JPEG, full screen INSIDE the page (issue #246).
 *
 * ## Why it is an overlay and not a link to the image
 *
 * The bytes live behind `GET /v1/flights/{id}/photos/{photo}`, which answers
 * `image/jpeg` — so a link would work, and it would open a browser tab showing a
 * photograph with no flight around it: no clock, no position, no height, and no
 * way back except the back button. The whole reason to look at one of these is
 * that it happened at a moment of a flight, and the moment is on this page.
 *
 * ## What is printed beside it, and where each figure comes from
 *
 * The row (0105) carries a slot, a position, a size and — usually not — a
 * millisecond. It carries NO camera settings: no zoom, no aperture, no gimbal.
 * So the three figures under the picture are read off the TELEMETRY at the
 * photo's instant — the height above the take-off point and the two gimbal
 * angles — and the panel says so out loud in one line, because a hover of half a
 * second either side is the same picture and a different angle. There is no zoom
 * line at all: `replay.v1` has no such column and a label with a dash beside it
 * would be this product claiming to know a figure nobody serves.
 *
 * A photo with no moment prints the words instead of a clock and gets no height
 * and no gimbal, for the same reason: there is no instant to read them at.
 *
 * ## The keyboard, and the one thing it must NOT reach
 *
 * `Escape` closes, `←`/`→` walk the photos, `Tab` cycles inside. That last one
 * is a hand-written trap and not a `<dialog>` for a measured reason: this screen
 * mounts inside an Astro island over a MapLibre canvas, and `showModal()` puts
 * the element in the top layer where the map's own overlays and this app's
 * `z-50` assistant button stop being predictable. The trap is fifteen lines and
 * behaves the same everywhere.
 *
 * **Every key is stopped from bubbling**, which is the part that would have been
 * a bug: `Scrubber` listens for `Space`, `←`, `→`, `Home` and `End` on the
 * DOCUMENT, so with the viewer open an arrow would page through the photos AND
 * nudge the flight one sample, and the space bar would start playing behind the
 * picture. The listener here is on the container, the focus is trapped inside
 * it, so `stopPropagation` is enough and the transport never hears a key meant
 * for this.
 *
 * ## DELETING THE ONE FRAME THAT IS OPEN (wave 82b, §6.7 of the deletion dossier)
 *
 * `DELETE /v1/flights/{id}/photos/{photo_id}` and the endpoint's
 * `?series=photos&photo=<id>` existed from wave 64 and **nothing composed that
 * address**, so the finest cut the product offers could not be pressed. It lands
 * here rather than on the strip for one reason: the frame being deleted has to be
 * the frame on the screen, and a 36-pixel thumbnail is not a thing to aim a
 * deletion at. The two steps are in the row, the consequence is written out before
 * the second press, and `Cancelar` sits beside the button that was just pressed —
 * the shape wave 80b gave the other five.
 *
 * **`remove` is optional and that absence is the permission.** `PublicReplay`
 * mounts this same component for whoever holds a share link, and they are not the
 * owner of anything: with no prop there is no control, rather than a control that
 * asks and gets a 404. The API is still the authority — only the owner or the
 * importer may delete a frame — and it answers 404 and not 403, because a refusal
 * would confirm the photo exists.
 *
 * ## The list is allowed to SHRINK under it, and that needed an effect
 *
 * `at` is an index into `marks`, which the parent owns. After a deletion the list
 * is one shorter, so the index can point past the end — and `return null` on a
 * missing mark is not enough: this component stays mounted, so the `overflow:
 * hidden` it put on the body would never be restored and the cockpit behind would
 * be frozen. It clamps, and closes when the last frame goes.
 *
 * The armed confirmation is keyed by the frame's ID for the mirror reason, and
 * that needs no effect at all: see `confirming` below.
 */

interface Props {
  copy: ReplayPhotoMessages;
  /** Every photo of the flight, in the order the strip lists them. */
  marks: PhotoMark[];
  /** Which one is open, as an index into `marks`. */
  at: number;
  onAt: (at: number) => void;
  onClose: () => void;
  /** The telemetry, for the three figures under the picture. */
  model: ReplayModel;
  locale: NumberLocale;
  /** What a figure the log did not carry is printed as. */
  absent: string;
  /**
   * Delete the frame that is open. ABSENT on a shared link — see the header: no
   * prop, no control.
   *
   * `run` answers with the sentence to show, or `null` when the frame is really
   * gone; the caller owns the address and the model, this owns the two steps. The
   * two shared sentences (`deleteCancel`, `deleteFailed`) come in through `copy`
   * so they are written once for the whole screen.
   */
  remove?: {
    copy: { action: string; body: string; confirm: string; cancel: string };
    run: (mark: PhotoMark) => Promise<string | null>;
  };
}

/** Everything the trap can land on. Written out rather than `[tabindex]`,
 *  because this dialog holds exactly buttons and one image. */
const FOCUSABLE = 'button:not([disabled]), a[href]';

export default function PhotoViewer({
  copy,
  marks,
  at,
  onAt,
  onClose,
  model,
  locale,
  absent,
  remove,
}: Props) {
  const box = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  /** The photos whose bytes did not arrive. A SET and not a flag: walking back
   *  to one that already failed must say so again without a second request. */
  const [failed, setFailed] = useState<ReadonlySet<string>>(() => new Set());
  /**
   * Which frame has a deletion asked for but not confirmed, BY ID and not as a
   * boolean — and that is what makes walking away disarm it with no effect and no
   * bookkeeping: an armed «yes, delete this one» that survived an arrow key would
   * be aimed at a picture the reader is no longer looking at. Same for the
   * sentence when it fails: it belongs to the frame it was said about.
   */
  const [confirming, setConfirming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [failure, setFailure] = useState<{ id: string; said: string } | null>(null);
  const mark = marks[at];

  const go = useCallback(
    (step: number) => {
      if (marks.length < 2) return;
      const next = (at + step + marks.length) % marks.length;
      onAt(next);
    },
    [at, marks.length, onAt],
  );

  // The first thing the reader lands on is the way out. It is also what makes
  // the trap below have something to cycle from on the very first `Tab`.
  useEffect(() => {
    closeButton.current?.focus();
  }, []);

  // The page behind must not scroll while this is over it: on a phone the
  // cockpit is one long scrolling column, and a drag on the photo would move it.
  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  // The list can shrink under this component (a deletion, or the whole set going
  // at once from the header). See the header: `return null` alone would leave the
  // body unscrollable for ever.
  useEffect(() => {
    if (marks.length === 0) {
      onClose();
      return;
    }
    if (at > marks.length - 1) onAt(marks.length - 1);
  }, [marks.length, at, onAt, onClose]);

  if (!mark) return null;

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    // See the header: the transport listens on the document, and it must not
    // hear anything typed at this dialog.
    event.stopPropagation();
    if (event.key === 'Escape') {
      event.preventDefault();
      onClose();
      return;
    }
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      go(-1);
      return;
    }
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      go(1);
      return;
    }
    if (event.key !== 'Tab') return;

    const stops = Array.from(box.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []);
    if (stops.length === 0) return;
    const first = stops[0];
    const last = stops[stops.length - 1];
    const active = document.activeElement;
    if (event.shiftKey && active === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  };

  const moment = mark.tMs === null ? null : clock(mark.tMs);
  const sample = mark.tMs === null ? null : indexAt(model, mark.tMs);
  const figure = (value: number | undefined, digits: number, unit: string) =>
    value === undefined ? absent : `${formatDecimals(value, digits, absent, locale)} ${unit}`;

  const rows: { name: string; value: string }[] = [
    { name: copy.momentLabel, value: moment ?? copy.noMoment },
    {
      name: copy.positionLabel,
      value:
        mark.lat === null || mark.lon === null
          ? copy.noPosition
          : `${formatDecimals(mark.lat, 5, absent, locale)}, ${formatDecimals(mark.lon, 5, absent, locale)}`,
    },
  ];
  if (sample !== null) {
    rows.push(
      { name: copy.heightLabel, value: figure(model.height[sample], 0, 'm') },
      { name: copy.gimbalPitchLabel, value: figure(model.gimbalPitch[sample], 0, '°') },
      { name: copy.gimbalYawLabel, value: figure(model.gimbalYaw[sample], 0, '°') },
    );
  }

  const arrow = (name: string, step: number, path: string) => (
    <button
      type="button"
      onClick={() => go(step)}
      aria-label={name}
      title={name}
      disabled={marks.length < 2}
      // `shrink-0`, and it cost a screenshot at 375 px to find: the picture is a
      // flex sibling with `max-w-full`, so it claims the whole row and squeezes
      // the two arrows down to a two-pixel sliver at each edge — still clickable,
      // still invisible.
      className="shrink-0 rounded-md border border-border bg-card p-2 text-foreground hover:bg-accent disabled:opacity-40"
    >
      <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true" className="size-4">
        <path d={path} />
      </svg>
    </button>
  );

  /**
   * The two steps, in the row, or nothing at all on a shared link.
   *
   * The TRIGGER stays put and the panel opens under it — the shape
   * `FlightIdentity` uses three times on this same screen, and `<details>` uses on
   * wave 80b's four forms. Replacing the pressed button outright would drop the
   * focus to the body in the middle of a destructive action, inside a dialog whose
   * `Tab` trap reads `document.activeElement`.
   */
  const removal =
    remove === undefined ? null : (
      <div className="mt-2 border-t border-border pt-2">
        {/* The three paints are `FlightIdentity`'s, character for character: it
            draws the same three deletions of the same flight one row up, and two
            paints for one decision is two products. So the trigger is the framed
            destructive of the photos one, the confirmation is `.btn-danger` —the
            pair of tokens `global.css` measured at 5,15:1, kept by
            `test_text_contrast.py`— and the way out is the framed neutral. None of
            them is `text-muted-foreground` with no frame, which is what rule (c)
            of DESIGN.md and `action_inventory.py --check` refuse: a control wearing
            the exact ink of the prose around it. */}
        <button
          type="button"
          onClick={() => setConfirming(confirming === mark.id ? null : mark.id)}
          aria-expanded={confirming === mark.id}
          className="rounded-md border border-destructive/40 px-2 py-1 text-[11px] text-destructive hover:bg-destructive/10"
        >
          {remove.copy.action}
        </button>
        {confirming === mark.id && (
          <div className="mt-2 flex flex-col gap-2">
            {/* What goes and what STAYS, before the second press and not after. */}
            <p className="max-w-[70ch] text-xs text-foreground">{remove.copy.body}</p>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={deleting}
                onClick={async () => {
                  setDeleting(true);
                  setFailure(null);
                  // The mark is read HERE and not from `marks[at]` inside the
                  // answer: by then the list is one shorter and `at` has been
                  // clamped, so the index would name a different photograph.
                  const said = await remove.run(mark);
                  setDeleting(false);
                  if (said !== null) {
                    setFailure({ id: mark.id, said });
                    return;
                  }
                  // Nothing else to do: the parent drops the frame from the model
                  // and the effect above clamps or closes. No reload — the flight
                  // is still here.
                  setConfirming(null);
                }}
                className="btn-danger disabled:cursor-not-allowed disabled:opacity-50"
              >
                {remove.copy.confirm}
              </button>
              {/* Beside the button that was just pressed, which is where the
                  second press of somebody going fast is going to land. */}
              <button
                type="button"
                disabled={deleting}
                onClick={() => {
                  setConfirming(null);
                  setFailure(null);
                }}
                className="rounded-md border border-border px-2 py-1 text-[11px] text-foreground hover:bg-accent disabled:cursor-not-allowed disabled:opacity-50"
              >
                {remove.copy.cancel}
              </button>
            </div>
          </div>
        )}
        {failure?.id === mark.id && (
          <p role="status" className="mt-2 text-[11px] text-destructive">
            {failure.said}
          </p>
        )}
      </div>
    );

  return (
    // `fixed inset-0` and a very high stack: the studio's assistant button sits
    // at `z-50` and the map's controls draw over everything inside their pane.
    <div
      ref={box}
      role="dialog"
      aria-modal="true"
      aria-label={copy.viewerLabel}
      onKeyDown={onKeyDown}
      className="fixed inset-0 z-[60] flex flex-col bg-background/95 backdrop-blur-sm"
    >
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-3 py-2">
        <p className="min-w-0 truncate text-sm text-foreground">
          <span className="font-mono tabular-nums">
            {copy.counterBefore}
            {mark.slot}
            {copy.counterBetween}
            {marks.length}
          </span>
          <span className="ml-2 text-muted-foreground">{moment ?? copy.noMoment}</span>
        </p>
        <button
          ref={closeButton}
          type="button"
          onClick={onClose}
          className="shrink-0 rounded-md border border-border px-3 py-1.5 text-xs text-foreground hover:bg-accent"
        >
          {copy.close}
        </button>
      </div>

      <div className="flex min-h-0 flex-1 items-center justify-center gap-2 p-3">
        {arrow(copy.previous, -1, 'M10.4 3.4 6 8l4.4 4.6 1.3-1.3L8.6 8l3.1-3.3z')}
        {/* At its own size and NEVER above it: a JPEG the record embedded is a
            few hundred pixels wide (480x320 in the fixture), and stretching it
            to the viewport makes a thumbnail look like a broken photograph. */}
        {failed.has(mark.id) ? (
          <p className="flex-1 text-center text-xs text-muted-foreground">{copy.imageFailed}</p>
        ) : (
          <img
            key={mark.id}
            src={mark.url}
            alt={moment === null ? copy.altNoMoment : `${copy.altBefore}${moment}`}
            // NO `flex-1`. A flex child with `flex: 1` GROWS, so the picture
            // came out at 1136x756 from a 480x320 source — an embedded thumbnail
            // blown up two and a half times, which reads as a broken photograph
            // rather than as a small one. Seen by opening the screenshot. The
            // two caps still shrink it into a short viewport.
            className="max-h-full min-h-0 min-w-0 max-w-full object-contain"
            onError={() => setFailed((seen) => new Set(seen).add(mark.id))}
          />
        )}
        {arrow(copy.next, 1, 'M5.6 3.4 10 8l-4.4 4.6-1.3-1.3L7.4 8 4.3 4.7z')}
      </div>

      <div className="shrink-0 border-t border-border bg-card px-3 py-2">
        <dl className="flex flex-wrap gap-x-6 gap-y-1">
          {rows.map((row) => (
            <div key={row.name} className="flex flex-col">
              <dt className="text-meta text-muted-foreground">{row.name}</dt>
              <dd className="font-mono text-xs tabular-nums text-foreground">{row.value}</dd>
            </div>
          ))}
        </dl>
        {sample !== null && (
          <p className="mt-1 text-[11px] text-muted-foreground">{copy.fromTelemetry}</p>
        )}
        {/* Under the figures and not up in the header: the header is the counter
            and the way out, and at 375 px a third control there wraps the row that
            says which photo this is. */}
        {removal}
      </div>
    </div>
  );
}
