// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';

/**
 * THE PERSON, and the one gesture in the product that cannot be undone.
 *
 * Mirrors `apps/web/src/pages/studio/cuenta.astro` and the island beside it,
 * `components/layout/BorrarCuenta.tsx`. What is here is the arithmetic those two
 * do; the words are in the catalogue and the four steps of the deletion are the
 * API's (`routes/account.py`).
 *
 * ## Two of the studio's five sections are READ-ONLY here, and it is said
 *
 * `user."preferredLanguage"` (migration 0096) and `user.notices_by_email`
 * (migration 0117) are Better Auth's columns and **Node is their only writer** —
 * `lib/account-language.ts` states the rule and `lib/account-notices.ts` repeats
 * it for the second column. The Python API exposes no route for either, not even
 * to read them: `GET /v1/me` answers `user_id`, `email`, `tenant_id` and `role`
 * and nothing else, which was checked in `routes/account.py` rather than assumed.
 *
 * So the phone cannot draw those two switches without becoming the second writer
 * of a preference about somebody's personal inbox — the exact thing those files
 * refuse — and it cannot even paint their current position, because it cannot
 * read it. It says where they are changed. **What is not known is not alleged**
 * is the rule `capacidades.ts` writes for the plan and `src/crew/model.ts` for
 * currency, and this is the same rule with a checkbox instead of a chip.
 */
export type Me = components['schemas']['Me'];
export type DeletionPreview = components['schemas']['DeletionPreview'];

/** One line of «qué se lleva», already counted by the function that deletes. */
export type PreviewLine = { key: string; label: string; value: string };

/**
 * What the deletion takes, as rows.
 *
 * The four figures come from `app_account_deletion_plan()` — the SAME function
 * `app_delete_account()` counts with, which is the whole point of #158: two sets
 * that can disagree about what an irreversible operation is going to destroy is
 * the failure that left somebody with a subscription still charging.
 *
 * **`spots_kept` is printed even when it is zero elsewhere, and it is printed
 * LAST**: whoever believes that deleting themselves withdraws their
 * contributions from the map is taking a decision other than the one that will
 * happen. It is dropped only when there are none, because then there is nothing
 * to reassure anybody about.
 */
export function previewLines(
  preview: DeletionPreview,
  words: {
    previewOrganizations: string;
    previewDocuments: string;
    previewSpotsKept: string;
  },
): PreviewLine[] {
  const lines: PreviewLine[] = [
    {
      key: 'organizations',
      label: words.previewOrganizations,
      value: String(preview.organizations),
    },
    { key: 'documents', label: words.previewDocuments, value: String(preview.documents) },
  ];
  if (preview.spots_kept > 0) {
    lines.push({
      key: 'spots_kept',
      label: words.previewSpotsKept,
      value: String(preview.spots_kept),
    });
  }
  return lines;
}

/**
 * Whether the destructive button may work at all.
 *
 * `preview !== null` is the half the studio's island had to add back in wave 66
 * (review #168, point 31): with a preview that could not be calculated, the old
 * `!preview?.blocked_by` read `undefined`, i.e. falsy, i.e. «not blocked», so the
 * button came alive on a screen that had just said it did not know what was going
 * to be deleted — and it silently dropped the brake that stops the sole owner of
 * a shared studio orphaning it.
 *
 * The API re-checks that brake, so nothing could be destroyed that should not
 * have been. What was wrong was asking somebody to confirm blind, and that is
 * what this function exists to make impossible on the phone as well.
 */
export function canDelete(preview: DeletionPreview | null): boolean {
  return preview !== null && !preview.blocked_by;
}
