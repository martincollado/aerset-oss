// SPDX-License-Identifier: AGPL-3.0-or-later
import { isCommandPost } from './command-post';

describe('the screens that hide the studio chrome', () => {
  it('is «Rodando», with or without a trailing slash', () => {
    expect(isCommandPost('/studio/rodajes/1e1421d1/rodando')).toBe(true);
    expect(isCommandPost('/studio/rodajes/1e1421d1/rodando/')).toBe(true);
  });

  it('is not the shoot sheet nor anything else of the studio', () => {
    expect(isCommandPost('/studio/rodajes/1e1421d1')).toBe(false);
    expect(isCommandPost('/studio/rodajes')).toBe(false);
    expect(isCommandPost('/flights')).toBe(false);
    expect(isCommandPost(null)).toBe(false);
  });
});
