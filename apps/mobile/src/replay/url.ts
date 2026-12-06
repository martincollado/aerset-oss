// SPDX-License-Identifier: AGPL-3.0-or-later
import { studioBaseUrl } from '@/notices/feed';

/**
 * THE ADDRESS OF A SHARED REPLAY, and there is only one of it.
 *
 * `apps/web/src/pages/p/vuelo/[token].astro` is the page: it takes a share token,
 * asks `GET /v1/public/replay/{token}` and draws the map, the scrubber, the
 * charts and the events. The phone does not draw any of that a second time — it
 * opens this address in a `WebView` — and it hands the SAME address to whoever a
 * person shares the flight with. One address, so nobody can be looking at one
 * thing and sending another.
 */
export const PUBLIC_REPLAY_PATH = '/p/vuelo';

/**
 * Where to point the `WebView` and the share sheet, or `''` when nobody said.
 *
 * ## Why the API's own `url` is not simply used
 *
 * It IS used, second. `ShareOut.url` is composed by `flight_share.py::_share_url`
 * against `public_site_url`, and that is the right authority for a deployed
 * studio: it is the same rule an invitation's link follows, and the reason the
 * studio never guesses its own domain.
 *
 * What it cannot be is the only authority **on a phone**, because the API's idea
 * of «the public site» is a fact about the API's host and not about the network
 * this device is on. Measured, not assumed: the local loop's `docker-compose.yml`
 * defaults `PUBLIC_SITE_URL` to `http://localhost:3000`, and `localhost` inside a
 * simulator is the simulator. A build that was told where its web is
 * (`EXPO_PUBLIC_STUDIO_URL`, the key `src/notices/feed.ts` already reads for the
 * bell's «ábrelo en el estudio») knows something the API does not.
 *
 * So: the build's own answer when there is one, the API's when there is not, and
 * **no production default in either direction** — the rule `apiBaseUrl()` and
 * `studioBaseUrl()` both live by. An invented host here is a `WebView` that
 * spins, and a link somebody sends a client that opens nothing.
 *
 * The env var is not read here. `studioBaseUrl()` is imported so this app keeps
 * ONE reader of `EXPO_PUBLIC_STUDIO_URL`; a second one is how a trailing slash
 * gets trimmed in one place and not the other.
 */
export function publicReplayUrl(share: { token?: string | null; url?: string | null }): string {
  const base = studioBaseUrl();
  const token = share.token?.trim();
  if (base && token) return `${base}${PUBLIC_REPLAY_PATH}/${encodeURIComponent(token)}`;
  return share.url?.trim() ?? '';
}
