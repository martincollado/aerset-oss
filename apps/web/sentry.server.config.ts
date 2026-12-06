// SPDX-License-Identifier: AGPL-3.0-or-later
import * as Sentry from '@sentry/astro';

// Server error reporting, ERRORS ONLY.
//
// `process.env` and not `import.meta.env`: the image is built once and deployed
// to pro and stg, so the DSN has to be read when the process starts, never
// inlined at build time. The cluster sets `SENTRY_DSN` (this app's project) and
// `SENTRY_ENVIRONMENT`; without a DSN the SDK is never started.
const dsn = process.env.SENTRY_DSN?.trim();

if (dsn) {
  Sentry.init({
    dsn,
    environment: process.env.SENTRY_ENVIRONMENT?.trim() || undefined,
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
  });
}
