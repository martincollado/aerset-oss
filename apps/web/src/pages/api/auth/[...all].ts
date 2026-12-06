// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { devAuthBypassActive } from '@/lib/config';

export const ALL: APIRoute = async (context) => {
  if (devAuthBypassActive) {
    return new Response('Auth disabled: DEV_AUTH_BYPASS is on', { status: 404 });
  }
  const { auth } = await import('@/lib/auth');
  return auth.handler(context.request);
};
