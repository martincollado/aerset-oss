#!/usr/bin/env node
// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Regenerate the typed API client from the LIVE contract. `pnpm --filter mobile
 * generate:api`.
 *
 * ## Why a script and not two lines in `package.json`
 *
 * Because the first of the two lines has to run from the REPOSITORY ROOT (the
 * generator is `scripts/gen_openapi.py` and it imports `aerset_api`), and the
 * second from here. A `cd ../..` inside a `package.json` string is the kind of
 * thing that works until somebody runs it from another directory.
 *
 * ## Where the document comes from, and why not from a running API
 *
 * From `app.openapi()` through `scripts/gen_openapi.py`, which is the ONE source
 * the repository already trusts (issue #89) — the same call
 * `apps/api/tests/test_openapi_contract.py` validates. Asking a running server
 * for `/openapi.json` would need the API up, a port, and a `Settings` that
 * serves the schema (it only does so in `local`), i.e. three ways of getting a
 * different document depending on the machine.
 *
 * ## What is committed and what is not
 *
 * `src/api/schema.ts` IS committed: it is the client, and CI has to typecheck
 * the app without booting Python. `src/api/openapi.json` is NOT: it is the
 * intermediate, it weighs more than the client it produces, and it is
 * reproducible from the same command. `.gitignore` says so too.
 *
 * The guard against this going stale is NOT here — a generator cannot notice
 * that nobody ran it. It is `apps/api/tests/test_mobile_openapi_client.py`,
 * which runs in the `python` job of CI, and that job carries **no path filter**:
 * a change to `apps/api` turns it red even though the `mobile` job is skipped.
 */
import { execFileSync } from 'node:child_process';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const app = resolve(here, '..');
const root = resolve(app, '..', '..');
const document = resolve(app, 'src/api/openapi.json');
const client = resolve(app, 'src/api/schema.ts');

const run = (command, args, cwd) =>
  execFileSync(command, args, { cwd, stdio: ['ignore', 'inherit', 'inherit'] });

console.log('1/2 · contract  →', document);
run(
  'uv',
  ['run', '--project', 'apps/api', 'python', 'scripts/gen_openapi.py', '--out', document],
  root,
);

console.log('2/2 · client    →', client);
run('pnpm', ['exec', 'openapi-typescript', document, '-o', client], app);
