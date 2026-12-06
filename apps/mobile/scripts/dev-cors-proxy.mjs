#!/usr/bin/env node
// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * A CORS-adding proxy in front of the local API, **for `expo start --web` and
 * for nothing else**.
 *
 * ## Why it has to exist, and why the API is not the one to change
 *
 * The API is internal (ADR-007): the browser never talks to it, the web proxies
 * it server-side, and it therefore carries **no CORS middleware at all** —
 * measured, not assumed: `OPTIONS /v1/tenant` answers `405` with `allow: GET`.
 * A phone does not care, because a native app has no origin and no preflight;
 * a BROWSER does, and `expo start --web` is a browser.
 *
 * So running the app on web against a local API fails at the first request with
 * «Failed to fetch», and the honest fix is not to open the API up for a
 * development convenience — that would be a change to the deployed surface for
 * the sake of a laptop. It is this: forty lines in front of it, on 8010, that
 * exist only while somebody is looking at the app in a browser.
 *
 *     node scripts/dev-cors-proxy.mjs &
 *     EXPO_PUBLIC_API_URL=http://localhost:8010 pnpm --filter mobile web
 *
 * It refuses to listen on anything but the loopback address, and it forwards to
 * `LL_API` (`http://localhost:8000` by default).
 */
import { createServer } from 'node:http';

const TARGET = process.env.LL_API ?? 'http://localhost:8000';
const PORT = Number(process.env.LL_PROXY_PORT ?? 8010);

const server = createServer(async (request, response) => {
  const origin = request.headers.origin ?? '*';
  const headers = {
    'access-control-allow-origin': origin,
    'access-control-allow-credentials': 'true',
    'access-control-allow-headers': 'authorization,content-type',
    'access-control-allow-methods': 'GET,POST,PATCH,PUT,DELETE,OPTIONS',
    'access-control-max-age': '600',
  };

  if (request.method === 'OPTIONS') {
    response.writeHead(204, headers);
    response.end();
    return;
  }

  const body =
    request.method === 'GET' || request.method === 'HEAD' ? undefined : await read(request);
  const upstream = await fetch(new URL(request.url ?? '/', TARGET), {
    method: request.method,
    headers: {
      ...(request.headers.authorization ? { authorization: request.headers.authorization } : {}),
      ...(request.headers['content-type']
        ? { 'content-type': request.headers['content-type'] }
        : {}),
    },
    body,
  });

  const payload = Buffer.from(await upstream.arrayBuffer());
  response.writeHead(upstream.status, {
    ...headers,
    'content-type': upstream.headers.get('content-type') ?? 'application/json',
  });
  response.end(payload);
});

function read(request) {
  return new Promise((resolve) => {
    const chunks = [];
    request.on('data', (chunk) => chunks.push(chunk));
    request.on('end', () => resolve(Buffer.concat(chunks)));
  });
}

// Loopback only. This adds permissive CORS in front of an API that deliberately
// has none, so it must not be reachable from another machine.
server.listen(PORT, '127.0.0.1', () => {
  console.log(`dev CORS proxy  127.0.0.1:${PORT}  →  ${TARGET}`);
});
