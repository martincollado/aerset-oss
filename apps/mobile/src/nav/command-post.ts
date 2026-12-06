// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The screens that are a COMMAND POST and not a page of the studio (#341): «Rodando»
 * fills the window, so the studio's rail (tablet) and tab bar (phone) step aside
 * while it is open — on an 11″ iPad the rail alone took 380 pt and broke the shoot's
 * title into five lines. The screen carries its own way back («Resumen»).
 *
 * A pathname rule and not a per-screen option: the navigator reads `tabBar` from the
 * TABS level, and a nested stack screen cannot reach it. Kept as a list so a second
 * full-screen screen is one line here.
 */
const COMMAND_POSTS = [/^\/studio\/rodajes\/[^/]+\/rodando\/?$/];

export function isCommandPost(pathname: string | null | undefined): boolean {
  if (!pathname) return false;
  return COMMAND_POSTS.some((re) => re.test(pathname));
}
