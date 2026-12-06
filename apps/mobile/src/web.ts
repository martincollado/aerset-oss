// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Where the studio lives, for the two places the phone hands off to a browser.
 *
 * `EXPO_PUBLIC_WEB_URL` with the production address as the default, which is the
 * opposite of `apiBaseUrl()` — and the asymmetry is the point: the web IS on the
 * internet and has been since the beginning, while the API is internal (ADR-007,
 * issue #87). So there is an honest default for one and none for the other.
 */
const DEFAULT_WEB_URL = 'https://app.aerset.com';

export function webBaseUrl(): string {
  const declared = process.env.EXPO_PUBLIC_WEB_URL;
  return declared?.trim() ? declared.trim().replace(/\/+$/, '') : DEFAULT_WEB_URL;
}

/** The replay screen of one flight, `/studio/vuelos/{id}/reproducir`. */
export function studioReplayUrl(flightId: string): string {
  return `${webBaseUrl()}/studio/vuelos/${flightId}/reproducir`;
}
