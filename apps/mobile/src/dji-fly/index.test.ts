// SPDX-License-Identifier: AGPL-3.0-or-later
import { DJI_FLY_FOLDER, DJI_RECORD_PREFIX, describeDoor, doorOf } from './index';

/**
 * THE DOOR, per platform.
 *
 * This file used to guard a stub — «if `listRecords()` starts answering
 * `granted: true`, come here and say so». The stub is gone (wave 68 carril f)
 * because its premise was false: there is no folder to enumerate on either
 * platform, so what there is to guard now is the OPPOSITE claim — that this
 * module keeps telling the truth about which of the two doors a phone has.
 *
 * The platform is passed in rather than mocked, which is the whole reason
 * `doorOf` takes an argument: `jest-expo` runs one platform per run, so a test
 * that read `Platform.OS` would leave the other platform's answer unasserted for
 * ever — and the Android answer is the one that is easy to get wrong, because it
 * is «there is no door» and it looks like a bug.
 */
const COPY = {
  doorIos: 'iOS: Archivos → En mi iPhone → DJI Fly → FlightRecords.',
  doorAndroid: 'Android: comparte el registro desde DJI Fly.',
  doorOther: 'Este aparato no guarda registros de DJI Fly.',
};

describe('the door to the DJI Fly records', () => {
  it('is the document picker on iOS, because the Files app reaches that folder', () => {
    expect(doorOf('ios')).toBe('ios-files-app');
    expect(describeDoor(COPY, 'ios')).toBe(COPY.doorIos);
  });

  it('is a handover on Android, because `Android/data` is closed to other apps', () => {
    // Not «not implemented» and not «denied»: nothing can grant it. The two
    // documented restrictions are cited in the module's header.
    expect(doorOf('android')).toBe('android-handover');
    expect(describeDoor(COPY, 'android')).toBe(COPY.doorAndroid);
  });

  it('says nothing about DJI Fly anywhere else, the web build included', () => {
    expect(doorOf('web')).toBe('other');
    expect(describeDoor(COPY, 'web')).toBe(COPY.doorOther);
  });

  it('keeps the two paths and the record prefix as data, so they can be grepped', () => {
    // The day DJI renames the app or moves the folder, this is what has to
    // change — and a path that only lived inside a paragraph would not be found.
    expect(DJI_FLY_FOLDER.android).toBe('Android/data/dji.go.v5/files/FlightRecord');
    expect(DJI_FLY_FOLDER.ios).toContain('FlightRecords');
    expect(DJI_RECORD_PREFIX).toBe('DJIFlightRecord_');
  });
});
