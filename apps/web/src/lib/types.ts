// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Types shared by the blocks of the Meridian template.
 *
 * The name and the shape the template ships with are kept: the components
 * sold with the licence are copied without touching them, and changing their
 * contract would mean rewriting them every time an update arrives.
 */

/** A blog article, exactly as the magazine layout paints it. */
export type BlogEntry = {
  slug: string;
  /** Unpublished. It only reaches `true` where the web reads drafts —local and
   *  stg—, and then the card says so: a draft that looks the same as a
   *  published article gets a text reviewed while believing it is already out. */
  borrador?: boolean;
  /** Archive number, «016». It is decorative, but it is shown on the polaroid. */
  num: string;
  /** `2026.04.27` — that is how the archive aligns it, with tabular figures. */
  date: string;
  /** `10:14`. */
  time: string;
  /** `2026.04`, the key the archive groups by. */
  monthKey: string;
  title: string;
  /** The short standfirst, under the headline. */
  dek: string;
  author: string;
  authorRole: string;
  authorImage: string;
  category: string;
  severity: 'info' | 'note' | 'warn';
  readMin: number;
  coverImage: string;
  /** Only the featured piece uses it: the first paragraph, in large type. */
  featuredLede?: string;
};
