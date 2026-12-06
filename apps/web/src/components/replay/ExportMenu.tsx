// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef, useState } from 'react';
import type { FlightExportMessages } from '@/lib/i18n/messages';
import { EXPORT_FORMATS } from '@/lib/replay/share';

/**
 * TAKING THIS FLIGHT OUT — CSV, GPX, KML or GeoJSON (issue #248).
 *
 * ## Four plain links, and that is the whole mechanism
 *
 * Each one points at `/studio/vuelos/<id>/exportar?formato=…`, the same-origin
 * proxy that forwards the call with the session token the browser does not hold.
 * They are `<a>` and not a `fetch` into a Blob for the reason `hoja.ts` writes
 * down: the browser then treats it as a download of the old school, the file
 * lands on the device and it can be opened later with no coverage — and the
 * wait is the browser's own, which is the only kind of wait that cannot lie.
 *
 * `data-astro-prefetch="false"` because the `ClientRouter` is mounted on every
 * studio page: a prefetched download link is a file built for nobody.
 *
 * ## No plan gate
 *
 * «Tus datos son tuyos» has no door in front of it (#248). This component reads
 * no entitlement and the menu is painted for everybody.
 */

interface Props {
  copy: FlightExportMessages;
  flightId: string;
}

export default function ExportMenu({ copy, flightId }: Props) {
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (event: MouseEvent) => {
      if (panel.current && !panel.current.contains(event.target as Node)) setOpen(false);
    };
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', away);
    document.addEventListener('keydown', onEscape);
    return () => {
      document.removeEventListener('mousedown', away);
      document.removeEventListener('keydown', onEscape);
    };
  }, [open]);

  return (
    <div className="relative" ref={panel}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((was) => !was)}
        className="shrink-0 rounded-md border border-border px-2 py-1 text-[11px] text-foreground hover:bg-accent"
      >
        {copy.action}
      </button>

      {open && (
        <div className="absolute right-0 z-30 mt-1 w-[19rem] max-w-[calc(100vw-1.5rem)] rounded-lg border border-border bg-card p-4 shadow-lg">
          <h3 className="font-display text-sm text-foreground">{copy.heading}</h3>
          <p className="mt-1 text-[11px] text-muted-foreground">{copy.lead}</p>
          <ul className="mt-3 flex flex-col gap-1">
            {EXPORT_FORMATS.map((format) => (
              <li key={format}>
                <a
                  href={`/studio/vuelos/${flightId}/exportar?formato=${format}`}
                  data-astro-prefetch="false"
                  className="flex items-baseline gap-2 rounded-md px-2 py-1.5 hover:bg-accent"
                >
                  <span className="w-16 shrink-0 font-mono text-xs text-foreground">
                    {copy.formats[format]}
                  </span>
                  <span className="min-w-0 text-[11px] text-muted-foreground">
                    {copy.hints[format]}
                  </span>
                </a>
              </li>
            ))}
          </ul>
          {/* Said once, here: the pilot's own trace is not in any of the four. */}
          <p className="mt-3 border-t border-border pt-3 text-[11px] text-muted-foreground">
            {copy.pilotNote}
          </p>
        </div>
      )}
    </div>
  );
}
