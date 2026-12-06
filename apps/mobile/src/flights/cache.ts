// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';

export type Flight = components['schemas']['FlightOut'];

/**
 * The last logbook page that was read, kept in memory for the detail screen.
 *
 * ## Why this exists, and it is a fact about the contract and not a shortcut
 *
 * **There is no `GET /v1/flights/{id}` in contract 1.5.0.** That address exists
 * with `PATCH` and `DELETE` and with nothing else — checked against the
 * generated document, not assumed — so a detail screen has exactly two honest
 * options: carry the row it was opened with, or re-read the whole book to find
 * one line of it.
 *
 * It carries the row. And it falls back to re-reading when the cache is cold,
 * which is what happens on a deep link or after the app is killed, so the screen
 * still works on its own.
 *
 * The day the contract grows that route this file goes away, and it is one
 * import. What must NOT happen meanwhile is the phone inventing an address that
 * answers 405.
 */
let lastRead: Flight[] = [];

export function rememberFlights(flights: Flight[]): void {
  lastRead = flights;
}

export function rememberedFlight(id: string): Flight | null {
  return lastRead.find((flight) => flight.id === id) ?? null;
}

/**
 * The whole page, for a screen that has to OFFER a flight rather than show one —
 * the occurrence form, which links a report to a flight already in the book.
 *
 * It reads the same memory and not a second copy, so the list a person picks from
 * is literally the list they just scrolled in the logbook. Cold, it is empty, and
 * the form says «no hemos podido leer tu libro de vuelo» instead of an empty
 * chooser: a report with no flight linked is a normal report, so an empty cache
 * costs the link and never the report.
 */
export function rememberedFlights(): Flight[] {
  return lastRead;
}
