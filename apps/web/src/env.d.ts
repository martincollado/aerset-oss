// SPDX-License-Identifier: AGPL-3.0-or-later
/// <reference types="astro/client" />

declare namespace App {
  interface Locals {
    session: import('@/lib/session').StudioSession;
    // `customDomain` lived here and was withdrawn on 2026-08-14: the middleware
    // wrote it right before rewriting the path and it did not survive that
    // rewrite, so the portfolio page on a custom domain resolved through the
    // sentinel and answered 404. The page reads the domain off the Host with
    // `lib/hosts.ts::customDomainOf`, which is where the measurement is.
  }
}
