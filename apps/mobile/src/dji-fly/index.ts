// SPDX-License-Identifier: AGPL-3.0-or-later
import { Platform } from 'react-native';

/**
 * The door to the DJI Fly folder on the phone — **measured, and it is a DOOR and
 * not a folder** (issue #90, answered in wave 68 carril f).
 *
 * ## What this module used to be, and why it changed
 *
 * It shipped empty, with an interface (`listRecords`, `readRecord`) built on one
 * assumption: «the person grants access to a folder, and afterwards we can
 * enumerate it». That assumption is FALSE on both platforms, and the two facts
 * below are the reason. There is nothing to enumerate on either, so an interface
 * shaped around enumeration was an interface that could never be implemented —
 * which is exactly the redesign of the calling code it existed to avoid.
 *
 * So what this module holds now is what is TRUE per platform, and the sentence
 * the import screen prints under its picker. The import itself is the document
 * picker plus `POST /v1/flights/import/batch`; see `src/import/`.
 *
 * ## iOS: the records ARE reachable, through the Files app, one folder deep
 *
 * DJI Fly publishes its own documents directory to the Files app, so the records
 * sit at **En mi iPhone › DJI Fly › FlightRecords**, named
 * `DJIFlightRecord_YYYYMMDD_HHMMSS.txt`. That is the path DJI's own support
 * article and every third-party analyser tell people to walk, and it is the same
 * folder iTunes/Finder file sharing exposes.
 *
 * - DJI, «DJI Fly and DJI GO 4 Flight Record & Flight Controller Data Export
 *   Guide» — <https://support.dji.com/help/content?customId=en-us03400006894>
 * - Airdata's own instructions name the same three taps:
 *   «open the Files app, then Browse, then On My iPhone → DJI Fly →
 *   FlightRecords» — <https://app.airdata.com/main?a=upload>
 *
 * So the door on iOS is the **document picker**, which browses the same
 * providers the Files app does. What this module cannot do is put the picker
 * THERE: `expo-document-picker`'s options are `type`, `copyToCacheDirectory`,
 * `multiple` and `base64` and there is no initial directory among them (checked
 * against the installed `expo-document-picker@57.0.1` types, not remembered), and
 * `UIDocumentPickerViewController` under it only remembers where the person was
 * last. **Hence a sentence and not a shortcut**: the screen says where to go, and
 * the person's second import opens where their first one ended.
 *
 * ## Android: there is no door at all, and it is not our permission to ask for
 *
 * DJI Fly on Android writes its records to
 * `Android/data/dji.go.v5/files/FlightRecord`, i.e. inside another app's
 * app-specific directory on external storage. Two documented restrictions close
 * that, and neither of them is a permission a user can grant us:
 *
 * 1. **Direct reads: Android 11 (API 30).** «On Android 11, apps can no longer
 *    access files in *any* other app's dedicated, app-specific directory within
 *    external storage» —
 *    <https://developer.android.com/about/versions/11/privacy/storage>
 * 2. **The picker: the same page, and the same version.** «On Android 11 (API
 *    level 30) and higher, you cannot use the `ACTION_OPEN_DOCUMENT_TREE` intent
 *    action to request that the user select individual files from … the
 *    `Android/data/` directory and all subdirectories» —
 *    <https://developer.android.com/training/data-storage/shared/documents-files>
 *    On real devices the subdirectory half of that block was not enforced until
 *    **Android 13**, which is why file managers went on reaching `Android/data`
 *    for two releases after it was documented as closed
 *    (<https://www.esper.io/blog/android-dessert-bites-28-file-manager-loophole-closed-73891524>).
 *    Building on that gap would have been building on a bug that has since been
 *    fixed.
 *
 * What is left is what DJI Fly itself offers: **share the record to Aerset**,
 * or copy it out of the app once to somewhere the picker can reach. So the
 * Android sentence asks for that, and it says WHY — a phone that offers no
 * explanation for a missing feature gets blamed for a platform's decision.
 *
 * ## Why the sentence comes from the catalogue and not from here
 *
 * Because it is copy, and copy lives in `src/i18n`. This module owns which of
 * the three sentences is TRUE on the phone it is running on; it does not own
 * their wording, and it does not own their language.
 */

/** Which door this phone has. The three cases are the three sentences. */
export type Door =
  /** The document picker, browsing «En mi iPhone › DJI Fly › FlightRecords». */
  | 'ios-files-app'
  /** No door: `Android/data` is closed to us, so the record has to be handed over. */
  | 'android-handover'
  /** Anything else — the web build of this app, above all. */
  | 'other';

/**
 * The folder DJI Fly writes to, per platform, kept as DATA and not as prose.
 *
 * It is exported because it is the fact both sentences are about, and because a
 * path that only exists inside a paragraph is a path nobody can grep for the day
 * DJI renames the app. `dji.go.v5` is DJI Fly's Android package.
 */
export const DJI_FLY_FOLDER = {
  ios: 'En mi iPhone › DJI Fly › FlightRecords',
  android: 'Android/data/dji.go.v5/files/FlightRecord',
} as const;

/** What a DJI Fly record is called. Recognised by its HEADER by the API, never
 *  by this — see `logbook.py::looks_like_a_dji_record`. It is here for the copy's
 *  sake: «se llaman `DJIFlightRecord_…`» is what makes a folder findable. */
export const DJI_RECORD_PREFIX = 'DJIFlightRecord_';

/**
 * The door of the platform this is running on.
 *
 * `Platform.OS` is read through an argument with a default so the truth of each
 * platform can be asserted from a test on a laptop — `jest-expo` reports one
 * platform per run, and a module that only tells the truth about that one is a
 * module whose Android half is never checked.
 */
export function doorOf(platform: string = Platform.OS): Door {
  if (platform === 'ios') return 'ios-files-app';
  if (platform === 'android') return 'android-handover';
  return 'other';
}

/** The three sentences, as the catalogue holds them. A structural type and not
 *  `ImportMessages` itself: this module has no business knowing what else the
 *  import screen says. */
export type DoorCopy = {
  doorIos: string;
  doorAndroid: string;
  doorOther: string;
};

/**
 * «Cómo llegar al registro en este teléfono», worded for THIS phone.
 *
 * One function and not a `switch` at the call site, because the day a third
 * platform gains a door there has to be exactly one place that decides which
 * sentence is true.
 */
export function describeDoor(copy: DoorCopy, platform: string = Platform.OS): string {
  switch (doorOf(platform)) {
    case 'ios-files-app':
      return copy.doorIos;
    case 'android-handover':
      return copy.doorAndroid;
    case 'other':
      return copy.doorOther;
  }
}
