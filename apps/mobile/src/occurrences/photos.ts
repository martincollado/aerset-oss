// SPDX-License-Identifier: AGPL-3.0-or-later
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import type { PhotoToAttach } from './attachments';

/**
 * A PICKED PHOTOGRAPH, TURNED INTO SOMETHING THE ROUTE ACCEPTS.
 *
 * ## The measurement that made this file exist, on 2026-09-10
 *
 * An iPhone's library gives back **HEIC**. Driven on the simulator, the picker
 * handed over `IMG_0111.heic`, the form attached it as picked, and
 * `POST /v1/occurrences/{id}/attachments` refused it — `ATTACHMENT_TYPES` is
 * `image/jpeg`, `image/png`, `image/webp` and `application/pdf`, so HEIC is not
 * on the list. The report was written and the attachment list came back empty:
 * the screen said a picture had not made it, which is honest and is not the
 * product working. **Verified against the API, not assumed**: the created report
 * had its narrative, its section and its GPS position, and `items: []`.
 *
 * So the phone converts before sending. What it does NOT do is widen the route's
 * list: HEIC is Apple's, `Pillow` on the API side does not read it without a
 * plug-in, and the studio's own screens would then hold an attachment they cannot
 * show. The conversion belongs where the platform-specific format is produced.
 *
 * ## Why the picker cannot do it
 *
 * `ImagePickerOptions` in `expo-image-picker` 57 has no output-format field. The
 * one way to make iOS hand over a JPEG through the picker is `allowsEditing`,
 * which forces a crop screen and is **mutually exclusive with
 * `allowsMultipleSelection`** — so it would cost the ability to attach two
 * pictures of the same thing to buy a file format.
 *
 * ## What happens when the conversion fails
 *
 * The ORIGINAL is sent, and that is deliberate. A conversion can fail for a file
 * this module has no opinion about, and the honest arbiter of what may be
 * attached is the route: it answers with its own list, in the reader's language,
 * and the screen already says a picture did not make it. Swallowing the photo
 * here would be the phone refusing something the API might have taken.
 */
export async function asAttachable(
  uri: string,
  index: number,
  mimeType: string | undefined,
  fileName: string | null | undefined,
): Promise<PhotoToAttach> {
  const alreadyFine = mimeType === 'image/jpeg' || mimeType === 'image/png';
  if (alreadyFine) {
    return { uri, name: nameFor(index, mimeType, fileName), type: mimeType };
  }

  try {
    const rendered = await ImageManipulator.manipulate(uri).renderAsync();
    // 0.8 and not 1: a photograph off a phone is several megabytes and the route
    // caps an attachment at ten. It is a picture of what happened, not a plate.
    const saved = await rendered.saveAsync({ format: SaveFormat.JPEG, compress: 0.8 });
    // The picker's name survives as the STEM — it is how the photograph is called
    // in its owner's library, which is what makes it findable when somebody asks
    // about it — and only the extension follows what is really being sent.
    return {
      uri: saved.uri,
      name: nameFor(index, 'image/jpeg', fileName),
      type: 'image/jpeg',
    };
  } catch {
    // See the header: the route is the arbiter, not this module.
    return {
      uri,
      name: nameFor(index, mimeType, fileName),
      type: mimeType ?? 'image/jpeg',
    };
  }
}

/**
 * The name that travels, and it is derived from the TYPE and never from the
 * picker's `fileName` alone.
 *
 * That was the second half of the same measurement: the picker answers with the
 * LIBRARY asset's name (`IMG_0111.heic`) while the file it copied may be
 * something else — and once the phone converts, keeping that name would put a
 * `.heic` extension on a JPEG, which is a file the studio's own screens would
 * hand to a viewer that then refuses to open it. So the extension always matches
 * what is being sent; the picker's name is used only for its stem.
 */
export function nameFor(
  index: number,
  mimeType: string | undefined,
  fileName: string | null | undefined,
): string {
  const extension = mimeType?.split('/')[1]?.replace(/[^a-z0-9]/gi, '') || 'jpg';
  const stem = fileName?.trim().replace(/\.[A-Za-z0-9]+$/, '') || `foto-${index + 1}`;
  return `${stem}.${extension === 'jpeg' ? 'jpg' : extension}`.slice(0, 255);
}
