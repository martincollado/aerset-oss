// SPDX-License-Identifier: AGPL-3.0-or-later
import * as Sentry from '@sentry/astro';

// Browser error reporting, ERRORS ONLY.
//
// The DSN is NOT baked into the bundle: the image is built once and deployed to
// pro and stg, each with its own project. The server renders `SENTRY_DSN` and
// `SENTRY_ENVIRONMENT` from its runtime environment into two `<meta>` tags in
// the layouts (`src/components/SentryMeta.astro`), and this reads them. No tag,
// no init: a laptop, a test run or a page outside those layouts sends nothing.
const meta = (name: string): string | undefined =>
  document.querySelector<HTMLMetaElement>(`meta[name="${name}"]`)?.content.trim() || undefined;

const dsn = meta('sentry-dsn');

if (dsn) {
  Sentry.init({
    dsn,
    environment: meta('sentry-environment'),
    // `sendDefaultPii: false` in spirit. SDK 11 dropped that option (it is not in
    // its types and the runtime ignores it) for `dataCollection`, whose defaults
    // COLLECT cookies, headers, the IP, query strings, bodies and local
    // variables. So every switch is written out and off: an error report
    // carries the stack and the message, not what the person was doing.
    dataCollection: {
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
      graphQL: { document: false, variables: false },
      genAI: { inputs: false, outputs: false },
      mcp: { inputs: false, outputs: false },
      databaseQueryData: false,
      queues: false,
      stackFrameVariables: false,
    },
    // No `enableLogs: false` either: SDK 11 has no such option and sends logs
    // only through `Sentry.logger` or a logging integration, and neither is used
    // here, and `beforeSendLog` drops any that would. The logs stay in the cluster.
    beforeSendLog: () => null,
    tracesSampleRate: 0,
    replaysSessionSampleRate: 0,
    replaysOnErrorSampleRate: 0,
  });
}
