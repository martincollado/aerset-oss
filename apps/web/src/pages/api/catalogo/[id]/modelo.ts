// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { api } from '@/lib/api';
import { getSession } from '@/lib/session';

/**
 * The 3D model of a catalogue aircraft, for the browser (issue #273).
 *
 * The twin of `imagen.ts` and for the same reasons: the browser holds no API
 * token, so the optimised `.glb` is forwarded with the session of whoever is
 * looking, under `/api/`, which is a prefix allowed on a tenant host.
 */
export const GET: APIRoute = async (context) => {
  const session = await getSession(context);
  if (!session) return new Response(null, { status: 401 });

  try {
    const res = await api.raw(`/v1/equipment-models/${context.params.id}/model`, session.token);
    if (!res.ok) return new Response(null, { status: res.status });
    return new Response(res.body, {
      status: 200,
      headers: {
        'content-type': 'model/gltf-binary',
        // Immutable because the ADDRESS carries the derivative's version
        // (`?v=<token>`, `modelUrl`): a rebuilt model is a new address. Until
        // 2026-09-21 the address named only the model and this header kept
        // every browser on the first derivative for a year — a re-processed
        // file was invisible. The query string is not forwarded: it exists
        // for the cache, the API serves whatever the row points at now.
        'cache-control': 'public, max-age=31536000, immutable',
      },
    });
  } catch {
    return new Response(null, { status: 502 });
  }
};
