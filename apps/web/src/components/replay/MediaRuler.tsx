// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import { PLOT_INSET } from '@/components/replay/Chart';
import type { FlightMediaMessages } from '@/lib/i18n/messages';
import {
  type CardFile,
  clipAt,
  type FlightMedia,
  type MediaClip,
  type MediaShot,
  spanText,
  summaryText,
} from '@/lib/replay/media';
import { clock, type SharedZoom } from '@/lib/replay/model';
import type { ReplayPlayer } from '@/lib/replay/player';

/**
 * THE PHOTOS AND THE VIDEOS, ON THE GRAPHS' OWN AXIS (2026-10-01).
 *
 * Until this strip the record's 164 `photo` marks and 104 recording stretches
 * (measured in production) were rows of the event list, between the mode
 * changes. Here they are what they are: a DOT where the shutter fired and a BAND
 * where the camera was recording, on the same x as the graphs under them, so
 * «what was the aircraft doing while this clip was being shot» is one look.
 *
 * ## The shape says which is which, and the colour only repeats it
 *
 * A photo is a round mark on the upper lane; a video is a rectangle on the lower
 * one, as long as the recording. Both wear `--info` — «information, not a
 * condition» in DESIGN.md — because neither is a warning about the flight, and
 * neither may read as one. Someone who cannot tell the colours apart still tells
 * a dot from a bar.
 *
 * ## The summary sits above it, and the record's own figures are checked
 *
 * «12 fotos · 3 vídeos (4 min 20 s)» comes from the marks (`media.ts`), and when
 * the header's `photo_count` / `video_seconds` say something else the sentence
 * under it says what and which won. A clip with no stop mark is drawn to the end
 * of the record and the summary says how many.
 *
 * ## The keyboard: the ruler's own pattern
 *
 * One tab stop, a `toolbar` with a roving `tabIndex`, ← → Home End inside —
 * exactly `EventRuler`, for the same reason: a flight with forty photos must not
 * be forty tab stops. The four keys are stopped here so the scrubber's document
 * handler does not also nudge the cursor.
 *
 * ## The «now» highlight is written by hand
 *
 * Which mark is under the cursor changes ten times a second while playing; it is
 * two `classList` calls, never a re-render (the trade `PhotoStrip` makes).
 */

interface Props {
  media: FlightMedia;
  durationMs: number;
  player: ReplayPlayer;
  zoom: SharedZoom;
  copy: FlightMediaMessages;
  locale: NumberLocale;
  /** Extra content under the ruler: the card's files and their controls. */
  children?: ReactNode;
  /**
   * Open the viewer on a matched file of the card (0155). Its marks are drawn on
   * a third lane, as their own thumbnails, and pressing one seeks AND opens.
   */
  onOpenFile?: (file: CardFile) => void;
}

type Item =
  | { type: 'photo'; shot: MediaShot; at: number; key: string }
  | { type: 'video'; clip: MediaClip; at: number; key: string }
  | { type: 'file'; file: CardFile; at: number; key: string };

/** How close the cursor has to be to a photo for it to be «now». */
const LIVE_PHOTO_MS = 700;

const LIVE = ['ring-2', 'ring-foreground'];

function fill(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (whole, key: string) => values[key] ?? whole);
}

export default function MediaRuler({
  media,
  durationMs,
  player,
  zoom,
  copy,
  locale,
  children,
  onOpenFile,
}: Props) {
  const [range, setRange] = useState<[number, number] | null>(zoom.value);
  const [current, setCurrent] = useState(0);
  const [open, setOpen] = useState<number | null>(null);
  const marks = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    setRange(zoom.value);
    return zoom.subscribe(setRange);
  }, [zoom]);

  const count = (n: number) => formatDecimals(n, 0, '—', locale);
  const { summary } = media;
  const photosTotal = count(summary.photos);
  const videosTotal = count(summary.videos);

  const [fromMs, toMs] = useMemo<[number, number]>(
    () => (range ? [range[0] * 1000, range[1] * 1000] : [0, durationMs]),
    [range, durationMs],
  );

  /** Every mark, in time order, with the ones outside the stretch dropped. A clip
   *  that only overlaps the stretch is kept and clipped to it. */
  const visible = useMemo(() => {
    const span = Math.max(1, toMs - fromMs);
    const items: (Item & { start: number; left: string; width?: string })[] = [];
    media.shots.forEach((shot, at) => {
      if (shot.tMs < fromMs || shot.tMs > toMs) return;
      items.push({
        type: 'photo',
        shot,
        at,
        key: `p-${shot.n}`,
        start: shot.tMs,
        left: `${((shot.tMs - fromMs) / span) * 100}%`,
      });
    });
    media.clips.forEach((clip, at) => {
      if (clip.endMs < fromMs || clip.startMs > toMs) return;
      const a = Math.max(clip.startMs, fromMs);
      const b = Math.min(clip.endMs, toMs);
      items.push({
        type: 'video',
        clip,
        at,
        key: `v-${clip.n}`,
        start: clip.startMs,
        left: `${((a - fromMs) / span) * 100}%`,
        width: `${Math.max(0.4, ((b - a) / span) * 100)}%`,
      });
    });
    media.files.forEach((file, at) => {
      const end = file.tMs + (file.durationMs ?? 0);
      if (end < fromMs || file.tMs > toMs) return;
      const a = Math.max(file.tMs, fromMs);
      const b = Math.min(end, toMs);
      items.push({
        type: 'file',
        file,
        at,
        key: `f-${file.id}`,
        start: file.tMs,
        left: `${((a - fromMs) / span) * 100}%`,
        width: file.durationMs ? `${Math.max(0.4, ((b - a) / span) * 100)}%` : undefined,
      });
    });
    const rank = (t: Item['type']) => (t === 'video' ? 0 : t === 'photo' ? 1 : 2);
    return items.sort((x, y) => x.start - y.start || rank(x.type) - rank(y.type));
  }, [media, fromMs, toMs]);

  useEffect(() => {
    setCurrent((was) => (was < visible.length ? was : 0));
    setOpen(null);
  }, [visible.length]);

  // The mark of the moment, lit by hand from the clock.
  useEffect(() => {
    let lit: HTMLButtonElement | null = null;
    const paint = (tMs: number) => {
      let next: HTMLButtonElement | null = null;
      let best = LIVE_PHOTO_MS;
      for (let index = 0; index < visible.length; index++) {
        const item = visible[index];
        if (item.type !== 'photo') continue;
        const gap = Math.abs(item.shot.tMs - tMs);
        if (gap <= best) {
          best = gap;
          next = marks.current[index];
        }
      }
      if (!next) {
        const clip = clipAt(media.clips, tMs);
        if (clip >= 0) {
          const index = visible.findIndex((item) => item.type === 'video' && item.at === clip);
          next = index >= 0 ? marks.current[index] : null;
        }
      }
      if (next === lit) return;
      lit?.classList.remove(...LIVE);
      next?.classList.add(...LIVE);
      lit = next;
    };
    const unsubscribe = player.subscribe(paint);
    return () => {
      unsubscribe();
      lit?.classList.remove(...LIVE);
    };
  }, [visible, media.clips, player]);

  const nameOf = (item: Item): string => {
    if (item.type === 'file') {
      const { file } = item;
      const span = file.durationMs
        ? `${clock(file.tMs)} – ${clock(file.tMs + file.durationMs)}`
        : clock(file.tMs);
      return `${copy.cardHeading} · ${fill(copy.fileLabel, { name: file.filename, t: span })}`;
    }
    if (item.type === 'photo') {
      return `${fill(copy.photoLabel, { n: count(item.shot.n), total: photosTotal })} · ${clock(item.shot.tMs)}`;
    }
    const { clip } = item;
    const notes = [clip.openStart ? copy.openStart : null, clip.openEnd ? copy.openEnd : null]
      .filter(Boolean)
      .join(' · ');
    return `${fill(copy.videoLabel, { n: count(clip.n), total: videosTotal })} · ${clock(
      clip.startMs,
    )} – ${clock(clip.endMs)} · ${spanText(clip.endMs - clip.startMs, copy)}${notes ? ` · ${notes}` : ''}`;
  };

  const go = (index: number) => {
    const target = visible[index];
    if (!target) return;
    setCurrent(index);
    setOpen(index);
    player.seek(
      target.type === 'photo'
        ? target.shot.tMs
        : target.type === 'video'
          ? target.clip.startMs
          : target.file.tMs,
    );
    marks.current[index]?.focus();
    if (target.type === 'file') onOpenFile?.(target.file);
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
    if (!keys.includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    if (visible.length === 0) return;
    if (event.key === 'ArrowLeft') go(Math.max(0, current - 1));
    else if (event.key === 'ArrowRight') go(Math.min(visible.length - 1, current + 1));
    else if (event.key === 'Home') go(0);
    else go(visible.length - 1);
  };

  const notes: string[] = [];
  if (summary.photosDiffer && summary.declaredPhotos !== null) {
    notes.push(
      fill(copy.photosDiffer, {
        declared: (summary.declaredPhotos === 1 ? copy.photoOne : copy.photoMany).replace(
          '{n}',
          count(summary.declaredPhotos),
        ),
        counted: count(summary.photos),
      }),
    );
  }
  if (summary.videoDiffers && summary.declaredVideoSeconds !== null) {
    notes.push(
      fill(copy.videoDiffers, {
        declared: spanText(summary.declaredVideoSeconds * 1000, copy),
        counted: spanText(summary.videoMs, copy),
      }),
    );
  }
  if (summary.openEnds > 0) {
    notes.push(
      summary.openEnds === 1
        ? copy.openEndsOne
        : copy.openEndsMany.replace('{n}', count(summary.openEnds)),
    );
  }
  if (summary.openStarts > 0) {
    notes.push(
      summary.openStarts === 1
        ? copy.openStartsOne
        : copy.openStartsMany.replace('{n}', count(summary.openStarts)),
    );
  }

  const hasFiles = media.files.length > 0;
  const hasAny = summary.photos + summary.videos > 0 || hasFiles;
  const chosen = open !== null ? visible[open] : undefined;

  return (
    <section
      className="shrink-0 border-b border-border bg-card px-3 py-2 md:px-4"
      aria-labelledby="media-ruler-heading"
      data-media-ruler
    >
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 id="media-ruler-heading" className="text-meta text-muted-foreground">
          {copy.heading}
        </h2>
        {/* The summary is the answer to «how much did I shoot», so it is ink and
            the size of a figure, not a caption. */}
        <p className="font-mono text-sm tabular-nums text-foreground" data-media-summary>
          {summaryText(summary, copy, count)}
        </p>
        {hasAny && (
          <p className="ml-auto flex items-center gap-3 text-[11px] text-muted-foreground">
            <span className="flex items-center gap-1">
              <span aria-hidden="true" className="size-2.5 rounded-full bg-info" />
              {copy.legendPhoto}
            </span>
            <span className="flex items-center gap-1">
              <span
                aria-hidden="true"
                className="h-2 w-4 rounded-[2px] border border-info bg-info/30"
              />
              {copy.legendVideo}
            </span>
          </p>
        )}
      </div>
      {notes.map((note) => (
        <p key={note} className="mt-0.5 max-w-[90ch] text-[11px] text-muted-foreground">
          {note}
        </p>
      ))}

      {hasAny && (
        <>
          <p className="mt-1 text-[11px] text-muted-foreground">{copy.hint}</p>
          <div
            className={`relative mt-1 ${hasFiles ? 'h-[3.75rem]' : 'h-8'}`}
            style={{ marginLeft: PLOT_INSET.left, marginRight: PLOT_INSET.right }}
          >
            <div aria-hidden="true" className="absolute inset-x-0 top-[11px] h-px bg-border" />
            <div aria-hidden="true" className="absolute inset-x-0 top-[25px] h-px bg-border" />
            {visible.length === 0 ? (
              <p className="absolute inset-0 flex items-center text-[11px] text-muted-foreground">
                {copy.emptyRange}
              </p>
            ) : (
              <div
                role="toolbar"
                aria-label={copy.heading}
                aria-orientation="horizontal"
                onKeyDown={onKeyDown}
                className="absolute inset-0"
              >
                {visible.map((item, index) =>
                  item.type === 'file' ? (
                    <button
                      key={item.key}
                      type="button"
                      ref={(node) => {
                        marks.current[index] = node;
                      }}
                      tabIndex={index === current ? 0 : -1}
                      aria-pressed={open === index}
                      aria-label={nameOf(item)}
                      title={nameOf(item)}
                      onClick={() => go(index)}
                      data-media-file={item.file.kind}
                      className={`absolute top-[34px] flex h-6 items-center rounded-[3px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-foreground ${
                        item.file.durationMs ? 'border border-info bg-info/20' : '-translate-x-1/2'
                      }`}
                      style={{
                        left: item.left,
                        ...(item.width ? { width: item.width, minWidth: 26 } : {}),
                      }}
                    >
                      {item.file.thumbUrl ? (
                        <img
                          src={item.file.thumbUrl}
                          alt=""
                          loading="lazy"
                          className="h-6 w-6 shrink-0 rounded-[3px] border border-card bg-muted object-cover"
                        />
                      ) : (
                        <span className="h-6 w-6 shrink-0 rounded-[3px] border border-info bg-muted" />
                      )}
                    </button>
                  ) : item.type === 'photo' ? (
                    <button
                      key={item.key}
                      type="button"
                      ref={(node) => {
                        marks.current[index] = node;
                      }}
                      tabIndex={index === current ? 0 : -1}
                      aria-pressed={open === index}
                      aria-label={nameOf(item)}
                      title={nameOf(item)}
                      onClick={() => go(index)}
                      data-media-photo
                      className="absolute top-[5px] size-3 -translate-x-1/2 rounded-full border-2 border-card bg-info focus-visible:outline focus-visible:outline-2 focus-visible:outline-foreground"
                      style={{ left: item.left }}
                    />
                  ) : (
                    <button
                      key={item.key}
                      type="button"
                      ref={(node) => {
                        marks.current[index] = node;
                      }}
                      tabIndex={index === current ? 0 : -1}
                      aria-pressed={open === index}
                      aria-label={nameOf(item)}
                      title={nameOf(item)}
                      onClick={() => go(index)}
                      data-media-video
                      className={`absolute top-[20px] h-2.5 rounded-[2px] border border-info bg-info/30 focus-visible:outline focus-visible:outline-2 focus-visible:outline-foreground ${
                        item.clip.openEnd ? 'border-r-0 border-dashed' : ''
                      }`}
                      style={{ left: item.left, width: item.width, minWidth: 6 }}
                    />
                  ),
                )}
              </div>
            )}
          </div>
          {chosen && (
            <p className="mt-1 text-[11px] text-foreground" aria-live="polite">
              {nameOf(chosen)}
            </p>
          )}
        </>
      )}
      {children}
    </section>
  );
}
