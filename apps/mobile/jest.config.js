// SPDX-License-Identifier: AGPL-3.0-or-later
// `jest-expo` is what Expo documents for unit tests today, and it is what this
// app uses. The alternative measured was vitest: it has no first-party Expo
// preset, so the React Native module map, the `@/` alias and the transform of
// `.tsx` would all be hand-written here — three copies of what the preset
// already knows.
//
// The suite is deliberately made of PURE modules (the offline queue, the
// catalogue, the deep link, the tokens, the two stubs) plus the contract guard.
// None of them renders a component, so nothing here needs a native runtime — and
// that is why `pnpm --filter mobile test` runs in seconds on a laptop and on the
// runner.
//
// On CI, two knobs and why (2026-09-29, #317): the screen suites render a whole
// React Native tree, and the FIRST render of each file pays the renderer's cold
// start. Measured: 0.4 s on a laptop, over 5 s on the shared Mac runner
// (`aerset-mac-ci-2`, the same machine people work on) while the Linux runner
// passed. Jest's 5 s default then fails the first test of seven screen files with
// nothing wrong in them. 20 s per test on CI is margin for that cold start only —
// a real failure still fails.
//
// `maxWorkers: 2`, not '50%' (2026-11-25): on GitHub's 2-vCPU runner '50%' is ONE
// worker, and with one worker Jest runs the files in-band, in its own process.
// There a late `console.warn` from a provider's async effect («Cannot log after
// tests are done») turns the run red with 2016 of 2016 tests passing; in a worker
// it is only printed.
const onCI = Boolean(process.env.CI);

module.exports = {
  preset: 'jest-expo',
  ...(onCI ? { testTimeout: 20_000, maxWorkers: 2 } : {}),
  testEnvironment: 'node',
  testMatch: ['<rootDir>/src/**/*.test.ts', '<rootDir>/src/**/*.test.tsx'],
  moduleNameMapper: {
    '^@/(.*)$': '<rootDir>/src/$1',
  },
};
