// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * `/llms-full.txt` — the same map with each rule's TEXT inlined.
 *
 * The two files are not «short and long versions of a summary». This one exists
 * for the agent that will make exactly ONE request: with the map alone it would
 * have the rule's title and would have to invent the rest, which is precisely the
 * failure this whole surface is built against. With this file it can quote the
 * rule with its article, its organism, its lead time, whether that lead time was
 * checked, and the date — the four things that make a regulatory claim safe to
 * repeat.
 *
 * ## It reads the SAME loader as `/llms.txt`
 *
 * `llmsInput` lives in `lib/agent-map.ts` and both files read it. Two loaders
 * would be two answers to «what is in the catalogue right now», and the
 * difference between the files has to be how much of each entry is printed and
 * nothing else — a map and a full text that disagreed about WHICH rules exist
 * would be worse than either.
 *
 * ## The rule text is printed as it ARRIVES
 *
 * `description_md` quotes articles of RD 517/2024 and of Reg. (UE) 2019/947. Not a
 * word is rewritten, reflowed or summarised here: a citation with a comma of ours
 * in it has stopped being a citation. The markdown bold stays as `**`, because
 * this is a markdown file and that is what it means in one.
 *
 * ## Size, measured
 *
 * The whole global catalogue is ~5.5 kB of `description_md` over ten rules, so
 * this file is a handful of kilobytes and needs no pagination. If it ever stops
 * being that, the fix is not truncation — a truncated regulatory text is a
 * misquote — it is `/llms.txt` plus the per-rule pages, which already exist.
 */

import type { APIRoute } from 'astro';
import { llmsInput, publiclyDiscoverable } from '@/lib/agent-map';
import { llmsFullTxt } from '@/lib/seo';

export const prerender = false;

export const GET: APIRoute = async ({ url }) => {
  if (!publiclyDiscoverable()) {
    return new Response('Not found', {
      status: 404,
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }

  const body = llmsFullTxt(await llmsInput(url.origin));

  return new Response(body, {
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      'Cache-Control': 'public, max-age=600',
    },
  });
};
