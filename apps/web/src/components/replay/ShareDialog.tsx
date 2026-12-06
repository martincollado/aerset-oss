// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { formatDate } from '@/lib/dates';
import type { Locale } from '@/lib/i18n';
import type { FlightShareMessages } from '@/lib/i18n/messages';
import {
  type FlightShare,
  type FlightShareCreated,
  readShareCreated,
  readShares,
  SHARE_DEFAULT_DAYS,
  SHARE_MAX_DAYS,
  SHARE_MIN_DAYS,
} from '@/lib/replay/share';

/**
 * SHARING A REPLAY with a link that expires (issue #248).
 *
 * ## The two switches are UNTICKED, and that is the decision
 *
 * The pilot's own trace is the measured VLOS distance — where a person stood —
 * and the photographs are what a camera saw. Both stay in the studio unless
 * somebody ticks them, and each carries the sentence saying what it adds rather
 * than a bare label: a checkbox called «fotos» beside a link about to be sent to
 * a client is not informed consent, it is a checkbox.
 *
 * The state starts `false` here and the request forwards exactly what is held,
 * so nothing on the way can turn an untouched dialog into a shared trace.
 *
 * ## The link is shown ONCE
 *
 * `POST` answers the address; every later read answers the expiry and what the
 * link carries, never the token. That is what makes revoking mean anything, and
 * the panel says it out loud beside the copy button — a person who closes the
 * dialog assuming they can come back for it has lost the link and been told
 * nothing.
 *
 * ## It talks to `/studio/vuelos/<id>/compartir` and never to the API
 *
 * The browser holds no API token and never has. The same-origin proxy forwards
 * the session; what comes back is JSON, and a body that is not JSON is treated
 * as a failure with words rather than as an empty list.
 *
 * ## What it never says (#223)
 *
 * Nothing here rules on the flight. The page at the other end of the link shows
 * a track and its figures, and says on itself what it does not carry.
 */

interface Props {
  copy: FlightShareMessages;
  /** The row's id, from the address — the same one `FlightIdentity` writes to. */
  flightId: string;
  /** The reader's own language, for the expiry dates. */
  locale: Locale;
}

type Phase = 'idle' | 'working' | 'done';

export default function ShareDialog({ copy, flightId, locale }: Props) {
  const [open, setOpen] = useState(false);
  const [days, setDays] = useState(SHARE_DEFAULT_DAYS);
  const [withPilot, setWithPilot] = useState(false);
  const [withPhotos, setWithPhotos] = useState(false);
  const [phase, setPhase] = useState<Phase>('idle');
  const [created, setCreated] = useState<FlightShareCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const [shares, setShares] = useState<FlightShare[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<string | null>(null);
  const panel = useRef<HTMLDivElement>(null);
  const fieldId = useId();

  const endpoint = `/studio/vuelos/${flightId}/compartir`;

  const load = useCallback(async () => {
    setLoading(true);
    setFailure(null);
    try {
      const response = await fetch(endpoint, { headers: { Accept: 'application/json' } });
      const answer = (await response.json().catch(() => null)) as {
        shares?: unknown;
        error?: string;
      } | null;
      if (!response.ok) {
        setFailure(answer?.error ?? copy.failed);
        setShares(null);
      } else {
        setShares(readShares(answer?.shares));
      }
    } catch {
      setFailure(copy.failed);
      setShares(null);
    } finally {
      setLoading(false);
    }
  }, [endpoint, copy.failed]);

  // The list is read when the panel OPENS and not on mount: this is a cockpit
  // screen and a call nobody asked for is a call nobody sees fail.
  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  // Closing on a click outside is what a panel like this owes: it sits over the
  // map, and the alternative is a person losing the cursor behind it.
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

  const create = async () => {
    setPhase('working');
    setFailure(null);
    setCopied(false);
    try {
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        // Exactly what is held. See the header: nothing here fills a switch in.
        body: JSON.stringify({
          expires_in_days: days,
          includes_pilot: withPilot,
          includes_photos: withPhotos,
        }),
      });
      const answer = (await response.json().catch(() => null)) as {
        share?: unknown;
        error?: string;
      } | null;
      const share = readShareCreated(answer?.share);
      if (!response.ok || !share) {
        setFailure(answer?.error ?? copy.failed);
        setPhase('idle');
        return;
      }
      setCreated(share);
      setPhase('done');
      void load();
    } catch {
      setFailure(copy.failed);
      setPhase('idle');
    }
  };

  const revoke = async (shareId: string) => {
    setRevoking(shareId);
    setFailure(null);
    try {
      const response = await fetch(`${endpoint}?enlace=${encodeURIComponent(shareId)}`, {
        method: 'DELETE',
      });
      if (!response.ok) {
        setFailure(copy.failed);
        return;
      }
      // What the SERVER holds afterwards, never an optimistic removal: a studio
      // that repaints its own optimism is a studio showing a link as gone that
      // still opens.
      await load();
    } catch {
      setFailure(copy.failed);
    } finally {
      setRevoking(null);
    }
  };

  const copyLink = async () => {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.url);
      setCopied(true);
    } catch {
      // No clipboard permission: the address is on screen and selectable, which
      // is the fallback that always works. Nothing is claimed that did not
      // happen — `copied` stays false.
      setCopied(false);
    }
  };

  const button =
    'shrink-0 rounded-md border border-border px-2 py-1 text-[11px] text-foreground hover:bg-accent';

  const dateOf = (value: string | null) =>
    value ? formatDate(value, 'dayMonthYear', locale) : null;

  const expiryLine = (share: FlightShare): string | null => {
    if (share.expired) return copy.expiredLabel;
    const when = dateOf(share.expires_at);
    return when ? `${copy.expiresBefore}${when}${copy.expiresAfter}` : null;
  };

  const carries = (share: FlightShare) => {
    const parts: string[] = [];
    if (share.includes_pilot) parts.push(copy.includesPilot);
    if (share.includes_photos) parts.push(copy.includesPhotos);
    return parts.length > 0 ? parts.join(' · ') : copy.includesNothing;
  };

  return (
    <div className="relative" ref={panel}>
      <button
        type="button"
        className={button}
        aria-expanded={open}
        onClick={() => setOpen((was) => !was)}
      >
        {copy.action}
      </button>

      {open && (
        <div className="absolute right-0 z-30 mt-1 w-[22rem] max-w-[calc(100vw-1.5rem)] rounded-lg border border-border bg-card p-4 shadow-lg">
          <h3 className="font-display text-sm text-foreground">{copy.heading}</h3>
          <p className="mt-1 text-[11px] text-muted-foreground">{copy.lead}</p>

          {phase !== 'done' ? (
            <div className="mt-4 flex flex-col gap-3">
              <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
                {copy.daysLabel}
                {/* A range and not a text field: the answer is a small whole
                    number inside a fixed interval, so there is nothing to mistype
                    and nothing to refuse. */}
                <span className="flex items-center gap-2">
                  <input
                    id={`${fieldId}-days`}
                    type="range"
                    min={SHARE_MIN_DAYS}
                    max={SHARE_MAX_DAYS}
                    value={days}
                    onChange={(event) => setDays(Number(event.target.value))}
                    className="min-w-0 flex-1"
                  />
                  <span className="w-8 shrink-0 text-right font-mono text-sm text-foreground">
                    {days}
                  </span>
                </span>
                <span className="text-[11px] text-muted-foreground">{copy.daysHelp}</span>
              </label>

              <label className="flex items-start gap-2 text-[11px] text-muted-foreground">
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={withPilot}
                  onChange={(event) => setWithPilot(event.target.checked)}
                />
                <span>
                  <span className="block text-foreground">{copy.pilotLabel}</span>
                  {copy.pilotHelp}
                </span>
              </label>

              <label className="flex items-start gap-2 text-[11px] text-muted-foreground">
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={withPhotos}
                  onChange={(event) => setWithPhotos(event.target.checked)}
                />
                <span>
                  <span className="block text-foreground">{copy.photosLabel}</span>
                  {copy.photosHelp}
                </span>
              </label>

              <button
                type="button"
                className="rounded-md border border-border bg-accent px-2 py-1.5 text-xs text-accent-foreground"
                onClick={create}
                disabled={phase === 'working'}
              >
                {phase === 'working' ? copy.submitting : copy.submit}
              </button>
            </div>
          ) : (
            created && (
              <div className="mt-4 flex flex-col gap-2">
                <h4 className="text-meta text-muted-foreground">{copy.linkHeading}</h4>
                {/* Selectable and wrapped: the copy button is the fast way and
                    reading it off the screen is the one that always works. */}
                <code className="block break-all rounded-md border border-border bg-background px-2 py-1.5 font-mono text-[11px] text-foreground">
                  {created.url}
                </code>
                <p className="text-[11px] text-muted-foreground">{copy.linkOnce}</p>
                <div className="flex items-center gap-2">
                  <button type="button" className={button} onClick={copyLink}>
                    {copied ? copy.copied : copy.copy}
                  </button>
                  <button
                    type="button"
                    className={button}
                    onClick={() => {
                      setPhase('idle');
                      setCreated(null);
                      setWithPilot(false);
                      setWithPhotos(false);
                    }}
                  >
                    {copy.close}
                  </button>
                </div>
              </div>
            )
          )}

          {failure && <p className="mt-3 text-[11px] text-destructive">{failure}</p>}

          <div className="mt-5 border-t border-border pt-3">
            <h4 className="text-meta text-muted-foreground">{copy.listHeading}</h4>
            {loading ? (
              <p className="mt-2 text-[11px] text-muted-foreground">{copy.loading}</p>
            ) : shares === null || shares.length === 0 ? (
              <p className="mt-2 text-[11px] text-muted-foreground">{copy.listEmpty}</p>
            ) : (
              <ul className="mt-2 flex flex-col gap-2">
                {shares.map((share) => (
                  <li key={share.id} className="flex items-start justify-between gap-2">
                    <span className="min-w-0 text-[11px] text-muted-foreground">
                      {/* Expired is said first because it is what decides
                          whether the link does anything. A live link with no
                          readable date prints NO first line rather than a
                          «caduca el —»: an expiry we cannot read is not a claim
                          worth making about somebody's link. */}
                      {expiryLine(share) && (
                        <span className="block text-foreground">{expiryLine(share)}</span>
                      )}
                      {carries(share)}
                    </span>
                    <button
                      type="button"
                      className={button}
                      onClick={() => revoke(share.id)}
                      disabled={revoking === share.id}
                    >
                      {revoking === share.id ? copy.revoking : copy.revoke}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
