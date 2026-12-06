// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';

export const prerender = false;

/**
 * Liveness/readiness target for Kubernetes.
 *
 * It exists because probing `/` does not work here, and the reason is worth
 * writing down: kubelet requests the pod IP, so the `Host` header is
 * `10.42.x.y:3000`. `classifyHost()` does not recognise that as a platform
 * hostname, so — by design — it is treated as a tenant custom domain, and the
 * middleware answers 404 for any path outside `ALLOWED_ON_TENANT_HOST`. The
 * server is perfectly healthy and the probe fails forever:
 *
 *     Startup probe failed: HTTP probe failed with statuscode: 404
 *
 * `/api` is already in that allow-list (Better Auth answers on tenant hosts),
 * so this route is reachable whatever the Host header says. That is the whole
 * point — a health check must not depend on hostname classification, which is
 * exactly the part of the request the probe cannot reproduce.
 *
 * It reports that this process is serving HTTP, and nothing more. No database
 * check: the web can render the marketing site and every public portfolio from
 * cache-independent paths, and tying its readiness to Postgres would take the
 * whole front end out of rotation over a blip the user would never have seen.
 */
export const GET: APIRoute = () =>
  new Response('ok', {
    status: 200,
    headers: { 'content-type': 'text/plain', 'cache-control': 'no-store' },
  });
