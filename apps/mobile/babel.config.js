// SPDX-License-Identifier: AGPL-3.0-or-later
// The Expo preset, and nothing else: `expo-router` and the `@/` alias of
// `tsconfig.json` are both resolved by it (SDK 50+), so a second copy of that
// alias here would be a second place that can disagree with the first.
module.exports = (api) => {
  api.cache(true);
  return { presets: ['babel-preset-expo'] };
};
