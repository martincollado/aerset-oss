// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { useEffect, useState } from 'react';
import { toneFor, toneLocale } from '@/components/spots/maps';
import type { Pin } from '@/components/spots/SpotsMap';
import { Badge } from '@/components/ui/badge';
import { studioButtonVariants } from '@/components/ui/button-studio';
import { Separator } from '@/components/ui/separator';
import { formatDate } from '@/lib/dates';
import type { SpotPanelMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

/**
 * The spot's card, beside the map.
 *
 * It used to be a small card at the bottom right whose real content was a
 * button: to know anything about the place you had to go to another page, and on
 * coming back you had lost the framing. Now the map stays in view and the card
 * opens beside it, which is how people already know how to read a map.
 *
 * ## The media goes first
 *
 * Product decision (2026-08-04): the photos and the video are the FIRST thing
 * seen, and they are seen with no account. A spot with no image is a pair of
 * coordinates; what makes somebody drive for an hour is seeing what can be seen
 * from there. Hiding that behind sign-up is hiding the bait, not the reward.
 *
 * What still asks for an account is the detail —zones one by one, the full
 * classification, uploading things—, and that is where the final link goes.
 *
 * ## The data is asked for separately
 *
 * The map's pin brings the bare minimum because it is multiplied by every spot
 * in view. This asks for `/panel` when it opens, so the full information is paid
 * for once and only for the spot that was actually pressed.
 */
interface Photo {
  id: string;
  width: number | null;
  height: number | null;
  caption: string | null;
}

interface TrackBrief {
  id: string;
  name: string;
  distance_m: number | null;
  point_count: number | null;
}

interface Panel extends Pin {
  description: string | null;
  notes: string | null;
  takeoff_notes: string | null;
  access_modes: string[];
  access_minutes: number | null;
  access_difficulty: number | null;
  access_notes: string | null;
  // They already arrive translated from the API: it owns the vocabulary, and
  // resolving it there is what stops «puesta_sol» ending up on screen here.
  environment: string[];
  drone_types: string[];
  obstacles: string[];
  cautions: string[];
  best_time: string[];
  photos: Photo[];
  video_provider: string | null;
  video_id: string | null;
  tracks: TrackBrief[];
  reasons: string[];
  zone_names: string[];
  protected_areas: string[];
  nearest_aerodrome: string | null;
  nearest_aerodrome_km: number | null;
  judged_at_height_m: number | null;
  created_at: string | null;
  classified_at: string | null;
}

/**
 * The verdict's dot, with a pulse.
 *
 * The idea is taken from a shadcnblocks block (`product-detail5`, its stock
 * indicator) and keeping only that is deliberate: that whole block is an
 * e-commerce product page with photoswipe, react-hook-form and zod, and it
 * neither fits nor makes sense in a 380 px column. The registry was searched
 * —repo rule before writing UI by hand— and the honest answer was to take the
 * good detail, not the block.
 *
 * The pulse is done only by the verdict's colour: a decoration that moves on
 * everything stops signalling anything.
 */
function Pulso({ color }: { color: string }) {
  return (
    <span className="relative inline-block size-2.5 shrink-0" aria-hidden="true">
      <span
        style={{ backgroundColor: color }}
        className="absolute inset-0 animate-ping rounded-full opacity-60"
      />
      <span style={{ backgroundColor: color }} className="absolute inset-0 rounded-full" />
    </span>
  );
}

/**
 * A spec-sheet row: label on the left, value on the right.
 *
 * Aligned in two columns and not one under the other because that way it READS
 * as a table of specifications — the eye goes down the column of labels and
 * stops at the one it cares about. In a single column everything has to be read.
 */
function Spec({ etiqueta, children }: { etiqueta: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <span className="text-meta shrink-0 text-muted-foreground">{etiqueta}</span>
      <span className="text-right text-sm text-foreground">{children}</span>
    </div>
  );
}

/** A block with its title. Repeating the layout eight times is how the margins
 *  drift apart without anybody knowing when it happened. */
function Block({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-border p-4">
      <p className="text-meta text-muted-foreground">{titulo}</p>
      <div className="mt-2.5 space-y-2">{children}</div>
    </div>
  );
}

/** Label and value. The label small and the value readable: the other way round
 *  «Obstáculos» is read first and then one has to look for which obstacles. */
function Row({ etiqueta, valor }: { etiqueta: string; valor: string }) {
  return (
    <div>
      <span className="text-meta text-muted-foreground">{etiqueta}</span>
      <p className="text-sm text-foreground">{valor}</p>
    </div>
  );
}

export default function SpotPanel({
  pin,
  onClose,
  locale = 'es',
  copy,
}: {
  pin: Pin;
  onClose: () => void;
  /**
   * In what convention the figures are printed (issue #226, migration 0096).
   *
   * It comes down as a property through `SpotsMap` from the page, which is the
   * only one with a session. The type is `@numbers`'s and not the site's
   * `Locale`: what this island needs is the convention `formatDecimals` takes,
   * and importing the site's i18n module from a browser bundle drags both
   * message catalogues in with it.
   */
  locale?: NumberLocale;
  /**
   * This card's words (issue #226, phase 3), handed down by `SpotsMap`, which
   * got them from the page. Never imported: an island that imports the
   * catalogue drags both locale files into the browser bundle.
   */
  copy: SpotPanelMessages;
}) {
  const [datos, setDatos] = useState<Panel | null>(null);
  const [fallo, setFallo] = useState(false);

  useEffect(() => {
    // The pin already brings the basics, so the panel is painted instantly with
    // that and completed when the rest arrives. Waiting for the answer to show
    // anything would make pressing a pin look like it had done nothing.
    setDatos(null);
    setFallo(false);
    let vigente = true;
    // The locale rides in the QUERY, because the tags come back TRANSLATED
    // (issue #226): the API turns the stored slugs into words and it has to do
    // it in the language the two spot forms offered them in — otherwise
    // somebody who ticked «Best at sunset» twenty minutes ago reads «Ideal para
    // puesta de sol» on the pin, which is one vocabulary printed two ways. It is
    // also part of the CACHE KEY of the card's proxy, which is why it is a
    // query parameter and not a header.
    //
    // The STUDIO door (`/studio/api/spots/panel/…`): with the session, so the
    // photos and tracks of somebody this person blocked are not on the card.
    fetch(
      `/studio/api/spots/panel/${encodeURIComponent(pin.slug)}?locale=${encodeURIComponent(toneLocale(locale))}`,
    )
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d: Panel) => vigente && setDatos(d))
      .catch(() => vigente && setFallo(true));
    return () => {
      vigente = false;
    };
  }, [pin.slug, locale]);

  // Escape closes. It is what everybody does with an open panel, and not having
  // it forces hunting for the × with the mouse.
  useEffect(() => {
    const alPulsar = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', alPulsar);
    return () => window.removeEventListener('keydown', alPulsar);
  }, [onClose]);

  // The tone's language out of `@numbers`'s wider union; see `SpotsMap`.
  const tono = toneFor(pin.difficulty, toneLocale(locale));
  const photos = datos?.photos ?? [];
  /** What the header reads: the pin, completed by the card's answer. */
  const head = { ...pin, ...(datos ?? {}) };

  return (
    <aside
      aria-label={`${copy.sheetOfBefore}${pin.name}`}
      className="pointer-events-auto absolute inset-x-0 bottom-0 z-30 flex max-h-[75%] flex-col border-t border-border bg-card shadow-2xl md:inset-y-0 md:right-0 md:left-auto md:max-h-none md:w-[380px] md:border-t-0 md:border-l lg:w-[34%] lg:max-w-[520px]"
    >
      {/* Fixed header: the name and the verdict must not leave on scrolling,
          they are the answer to «¿qué estoy mirando?». */}
      <header className="flex shrink-0 items-start justify-between gap-4 border-b border-border px-5 py-4">
        <div className="min-w-0">
          {/* The verdict as a badge and with its real colour: it is the fact
              that decides whether one keeps reading, and grey decides nothing. */}
          <Badge
            variant="outline"
            className="gap-1.5 border-current/25"
            style={{ color: tono.color }}
          >
            <Pulso color={tono.color} />
            {tono.label}
          </Badge>
          <h2 className="font-display mt-2 truncate text-xl tracking-tight text-foreground">
            {pin.name}
          </h2>
          {/* Verification and rating come from the card's own fetch when the
              pin did not bring them: the clustered map reads the COMPACT answer
              (issue #299), which carries only slug, name, point and verdict. A
              badge that is not known yet is not painted — «sin verificar»
              before knowing would be a claim. */}
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {head.verification !== undefined && (
              <Badge variant={head.verification === 'unverified' ? 'outline' : 'soft'}>
                {head.verification === 'unverified' ? copy.unverified : copy.verified}
              </Badge>
            )}
            {(head.rating_count ?? 0) > 0 && (
              <Badge variant="soft">
                ★ {formatDecimals(head.rating_avg ?? null, 1, '—', locale)} · {head.rating_count}
              </Badge>
            )}
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={copy.closeLabel}
          className={cn(
            '-mr-1 shrink-0 text-lg leading-none',
            studioButtonVariants({ variant: 'quiet' }),
          )}
        >
          ×
        </button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {/* The media, right at the top and full bleed. */}
        {datos?.video_id && (
          <div className="aspect-video w-full bg-muted">
            <iframe
              // The URL is built HERE from provider + id, both validated in the
              // API. A URL written by a person is never stored nor used: that is
              // an `<iframe src>` to wherever they like.
              src={
                datos.video_provider === 'vimeo'
                  ? `https://player.vimeo.com/video/${datos.video_id}`
                  : `https://www.youtube-nocookie.com/embed/${datos.video_id}`
              }
              title={`${copy.videoOfBefore}${pin.name}`}
              allow="accelerometer; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
              allowFullScreen
              loading="lazy"
              className="size-full border-0"
            />
          </div>
        )}

        {photos.length > 0 && (
          <div className={photos.length === 1 ? '' : 'grid grid-cols-2 gap-px bg-border'}>
            {photos.map((foto, i) => (
              <a
                key={foto.id}
                href={`/api/spots/foto/${foto.id}`}
                target="_blank"
                rel="noopener noreferrer"
                // The first one full width: it is the cover, and in a two-column
                // grid they are all worth the same and none stands out.
                className={photos.length > 1 && i === 0 ? 'col-span-2' : ''}
              >
                <img
                  src={`/api/spots/foto/${foto.id}`}
                  alt={foto.caption ?? `${copy.photoOfBefore}${pin.name}`}
                  // With the real size the box is reserved before loading and
                  // the card does not jump you into pressing the wrong thing.
                  width={foto.width ?? undefined}
                  height={foto.height ?? undefined}
                  loading={i === 0 ? 'eager' : 'lazy'}
                  className="aspect-[4/3] w-full bg-muted object-cover"
                />
              </a>
            ))}
          </div>
        )}

        <div className="space-y-5 px-5 py-5">
          {datos === null && !fallo && (
            <p className="text-meta text-muted-foreground">{copy.loading}</p>
          )}

          <p className="text-sm text-muted-foreground">{tono.hint}</p>

          {datos?.reasons && datos.reasons.length > 0 && (
            <div>
              <p className="text-meta text-muted-foreground">{copy.whyLabel}</p>
              <ul className="mt-2 space-y-1.5">
                {datos.reasons.map((razon) => (
                  <li key={razon} className="text-sm text-muted-foreground">
                    {razon}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {datos?.description && <p className="text-sm text-foreground">{datos.description}</p>}

          {/* What is in the air. The zone names go HERE and the breakdown with
              heights and conditions stays behind the account: knowing there is a
              CTR above changes the plan; knowing it runs from 0 to 1500 ft is
              what gets paid for. */}
          {datos && (datos.zone_names.length > 0 || datos.protected_areas.length > 0) && (
            <Block titulo={copy.aboveTitle}>
              {datos.zone_names.length > 0 && (
                <Row etiqueta={copy.uasZones} valor={datos.zone_names.join(' · ')} />
              )}
              {datos.protected_areas.length > 0 && (
                <Row etiqueta={copy.protectedAreas} valor={datos.protected_areas.join(' · ')} />
              )}
              {datos.nearest_aerodrome && (
                <Row
                  etiqueta={copy.nearestAerodrome}
                  valor={
                    datos.nearest_aerodrome_km != null
                      ? `${datos.nearest_aerodrome} · a ${formatDecimals(datos.nearest_aerodrome_km, 1, '—', locale)} km`
                      : datos.nearest_aerodrome
                  }
                />
              )}
              {datos.judged_at_height_m != null && (
                <Row
                  etiqueta={copy.judgedAt}
                  valor={`${datos.judged_at_height_m}${copy.metresAgl}`}
                />
              )}
            </Block>
          )}

          {/* How to get there, with the track if somebody uploaded it. */}
          {datos &&
            (datos.access_modes.length > 0 ||
              datos.access_difficulty != null ||
              datos.tracks.length > 0 ||
              datos.access_notes != null) && (
              <Block titulo={copy.accessTitle}>
                {datos.access_difficulty && (
                  <p className="text-sm text-foreground">
                    {/* Index = the stored rung minus one. The scale is
                        calibrated for carrying gear to a take-off point, which
                        is why it travels with its sentence. */}
                    {copy.accessScale[datos.access_difficulty - 1]}
                  </p>
                )}
                {datos.access_modes.length > 0 && (
                  <Row etiqueta={copy.accessMode} valor={datos.access_modes.join(' · ')} />
                )}
                {datos.access_minutes != null && (
                  <Row
                    etiqueta={copy.walkFromCar}
                    valor={
                      datos.access_minutes === 0
                        ? copy.parkAtPoint
                        : `${datos.access_minutes}${copy.minSuffix}`
                    }
                  />
                )}
                {datos.access_notes && (
                  <p className="text-sm text-muted-foreground">{datos.access_notes}</p>
                )}
                {/* The approach track: it goes to the sheet where it can be
                    downloaded, so it is a control with a frame and the ↓ is
                    `aria-hidden` — it used to be the literal first character of
                    the label, which a screen reader reads out. DESIGN.md,
                    «Jerarquía de acciones» (b) and (f). */}
                {datos.tracks.map((track) => (
                  <a
                    key={track.id}
                    href={`/studio/spots/${pin.slug}`}
                    className="btn-row w-full justify-start"
                  >
                    <span aria-hidden="true">↓</span> {track.name}
                    {track.distance_m != null &&
                      ` · ${
                        track.distance_m >= 1000
                          ? `${formatDecimals(track.distance_m / 1000, 1, '—', locale)} km`
                          : `${track.distance_m} m`
                      }`}
                  </a>
                ))}
              </Block>
            )}

          {/* What one finds on arriving. */}
          {datos &&
            (datos.environment.length > 0 ||
              datos.drone_types.length > 0 ||
              datos.best_time.length > 0) && (
              <Block titulo={copy.placeTitle}>
                {datos.environment.length > 0 && (
                  <Row etiqueta={copy.environment} valor={datos.environment.join(' · ')} />
                )}
                {datos.drone_types.length > 0 && (
                  <Row etiqueta={copy.droneTypes} valor={datos.drone_types.join(' · ')} />
                )}
                {datos.best_time.length > 0 && (
                  <Row etiqueta={copy.bestTime} valor={datos.best_time.join(' · ')} />
                )}
                {datos.takeoff_notes && (
                  <Row etiqueta={copy.takeoffPoint} valor={datos.takeoff_notes} />
                )}
              </Block>
            )}

          {/* What has to be dodged and what has to be watched, apart and with
              their own tone: the part one is grateful for BEFORE arriving. */}
          {datos && (datos.obstacles.length > 0 || datos.cautions.length > 0) && (
            <Block titulo={copy.beforeFlyingTitle}>
              {datos.obstacles.length > 0 && (
                <Row etiqueta={copy.obstacles} valor={datos.obstacles.join(' · ')} />
              )}
              {datos.cautions.length > 0 && (
                <Row etiqueta={copy.cautions} valor={datos.cautions.join(' · ')} />
              )}
            </Block>
          )}

          {datos?.notes && <p className="text-sm text-muted-foreground">{datos.notes}</p>}

          {/* The spec sheet. Everything measurable together and in the same
              format: it is where one looks twice before deciding. */}
          <div>
            {/* `specsTitle` and `nearestAerodromeSpec` are the unaccented
                spellings this card has served since before the migration. They
                are separate catalogue keys so the Spanish does not change
                inside a translation diff; in English they are the same words as
                their accented twins, which is where the divergence shows. */}
            <p className="text-meta text-muted-foreground">{copy.specsTitle}</p>
            <div className="mt-1 divide-y divide-border">
              <Spec etiqueta={copy.coordinates}>
                <span className="font-mono">
                  {pin.lat.toFixed(5)}, {pin.lon.toFixed(5)}
                </span>
              </Spec>
              {datos?.judged_at_height_m != null && (
                <Spec etiqueta={copy.judgedAt}>
                  {datos.judged_at_height_m}
                  {copy.metresAgl}
                </Spec>
              )}
              {datos?.nearest_aerodrome_km != null && (
                <Spec etiqueta={copy.nearestAerodromeSpec}>
                  {formatDecimals(datos.nearest_aerodrome_km, 1, '—', locale)} km
                </Spec>
              )}
              <Spec etiqueta={copy.uasZonesAbove}>
                {datos?.zone_names.length ? datos.zone_names.length : copy.none}
              </Spec>
              <Spec etiqueta={copy.photos}>{photos.length || '—'}</Spec>
              <Spec etiqueta={copy.gpxTracks}>{datos?.tracks.length || '—'}</Spec>
              {datos?.created_at && (
                <Spec etiqueta={copy.onMapSince}>
                  {formatDate(datos.created_at, 'monthYear', toneLocale(locale))}
                </Spec>
              )}
            </div>
          </div>

          <Separator />

          {/* The date is not decoration: a classification with no date is a
              legal claim, and this product makes none. */}
          {datos?.classified_at && (
            <p className="text-meta text-muted-foreground">
              {copy.checkedOnBefore}
              {formatDate(datos.classified_at, 'dayMonthYearLong', toneLocale(locale))}
              {copy.checkedOnAfter}
            </p>
          )}
        </div>
      </div>

      {/* The actions, fixed at the bottom: there is no scrolling to the end to
          find the button. */}
      <footer className="shrink-0 space-y-2 border-t border-border p-4">
        <a href={`/studio/spots/${pin.slug}`} className="btn-primary w-full">
          {copy.fullSheet}
          {/* Decorative: the label already says where it goes. DESIGN.md (f). */}
          <span aria-hidden="true">&rarr;</span>
        </a>
        <a
          href={`https://www.google.com/maps/search/?api=1&query=${pin.lat},${pin.lon}`}
          target="_blank"
          rel="noopener noreferrer"
          className="btn-line w-full"
        >
          {copy.howToGet}
          {/* The character itself and not `&nearr;`: that is an HTML5 entity the
              JSX compiler does not decode, so the button read «CÓMO LLEGAR
              &NEARR;» (seen 2026-09-23 while checking #299). */}
          <span aria-hidden="true">↗</span>
        </a>
      </footer>
    </aside>
  );
}
