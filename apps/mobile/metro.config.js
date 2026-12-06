// SPDX-License-Identifier: AGPL-3.0-or-later
// Metro, taught where the repository is.
//
// The brand's typefaces live in `packages/brand-fonts/` and are required from
// `src/theme/fonts.ts` with a relative path OUT of this app — the same shape
// `apps/web/astro.config.ts` already uses for the same three files
// (`src: ['../../packages/brand-fonts/…']`). Metro only watches and resolves
// inside `projectRoot` unless it is told otherwise, so without this file the
// bundle fails on that `require` rather than falling back to anything.
//
// Two things this does NOT do, on purpose:
//
// - It does not copy the fonts into `apps/mobile/assets/`. Two copies of a
//   typeface is two identities waiting to part, which is the whole argument of
//   `src/theme/tokens.ts` for the colours.
// - It does not set `disableHierarchicalLookup`. This app is the only member of
//   the root pnpm workspace, so nothing here shadows anything; turning the
//   normal lookup off would only buy a class of resolution failure.
const { getDefaultConfig } = require('expo/metro-config');
const path = require('node:path');

const projectRoot = __dirname;
const workspaceRoot = path.resolve(projectRoot, '../..');

const config = getDefaultConfig(projectRoot);

config.watchFolders = [workspaceRoot];
config.resolver.nodeModulesPaths = [
  path.resolve(projectRoot, 'node_modules'),
  path.resolve(workspaceRoot, 'node_modules'),
];

module.exports = config;
