// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { en } from '@/i18n/en';
import { es } from '@/i18n/es';
import { KitScanner } from './KitScanner';
import type { LiveChecklistItem } from './model';

/**
 * «Escanear equipo» on the phone (#371): the camera hands over a TEXT and the panel
 * decides with the shared rule (`packages/live-core/scan.ts`). The camera itself is
 * a stub that keeps the last `onBarcodeScanned`, so a «scan» here is the exact call
 * the viewfinder would make.
 */
const mockCamera: { onScan: ((event: { data: string }) => void) | null; granted: boolean } = {
  onScan: null,
  granted: true,
};
jest.mock('expo-camera', () => ({
  CameraView: (props: { onBarcodeScanned?: (event: { data: string }) => void }) => {
    mockCamera.onScan = props.onBarcodeScanned ?? null;
    return null;
  },
  useCameraPermissions: () => [
    { granted: mockCamera.granted, canAskAgain: true },
    jest.fn(async () => ({ granted: mockCamera.granted })),
  ],
}));

function line(over: Partial<LiveChecklistItem>): LiveChecklistItem {
  return {
    id: 'l-1',
    label: 'DJI Mini 4 Pro · 1581F6Z',
    section: 'Equipo',
    state: 'TODO',
    sort: 900,
    origin: 'OPERATIONAL',
    backing: 'OPERATIONAL',
    source_url: null,
    reviewed_at: null,
    item_key: 'equipment.e1',
    moment: null,
    phase: 'before_takeoff',
    equipment_id: 'e1',
    equipment_code: '7K2P9QX',
    equipment_category: 'DRONE_STAB',
    ...over,
  };
}

const LINES = [
  line({}),
  line({
    id: 'l-2',
    label: 'DJI Batería · B1',
    state: 'DONE',
    equipment_id: 'e2',
    equipment_code: 'B1T7Q2Z',
    item_key: 'equipment.e2',
  }),
];

async function paint(words = es.live, online = true) {
  const markHere = jest.fn(async () => 'sent' as const);
  const lookupPiece = jest.fn(async () => ({
    id: 'e9',
    code: 'ZZZZZZZ',
    category: 'DRONE_STAB' as const,
    brand: 'DJI',
    model: 'Air 3',
    serial: null,
  }));
  await render(
    <KitScanner
      visible
      lines={LINES}
      words={words}
      online={online}
      markHere={markHere}
      lookupPiece={lookupPiece}
      onClose={jest.fn()}
    />,
  );
  return { markHere, lookupPiece };
}

describe('scanning the kit', () => {
  beforeEach(() => {
    mockCamera.onScan = null;
    mockCamera.granted = true;
  });

  it('a scanned label ticks its line through the same write as a tap', async () => {
    const { markHere } = await paint();
    mockCamera.onScan?.({ data: 'https://app.aerset.com/q/7K2P9QX' });
    await waitFor(() => expect(markHere).toHaveBeenCalledWith(LINES[0]));
    expect(
      await screen.findByText(
        'DJI Mini 4 Pro · 1581F6Z: está aquí. Marcada en «antes de despegar».',
      ),
    ).toBeTruthy();
  });

  it('the viewfinder seeing the label twice is ONE scan', async () => {
    const { markHere } = await paint();
    mockCamera.onScan?.({ data: 'https://app.aerset.com/q/7K2P9QX' });
    mockCamera.onScan?.({ data: 'https://app.aerset.com/q/7K2P9QX' });
    await waitFor(() => expect(markHere).toHaveBeenCalledTimes(1));
  });

  it('an already-ticked piece is said and nothing is written', async () => {
    const { markHere } = await paint();
    mockCamera.onScan?.({ data: 'B1T7Q2Z' });
    expect(await screen.findByText('DJI Batería · B1: ya estaba marcada como aquí.')).toBeTruthy();
    expect(markHere).not.toHaveBeenCalled();
  });

  it('a piece of the studio not on this shoot is NAMED, and nothing is written', async () => {
    const { markHere, lookupPiece } = await paint();
    mockCamera.onScan?.({ data: 'https://app.aerset.com/q/ZZZZZZZ' });
    expect(
      await screen.findByText(/DJI Air 3 es de tu estudio, pero no está asignada/),
    ).toBeTruthy();
    expect(lookupPiece).toHaveBeenCalledWith('ZZZZZZZ');
    expect(markHere).not.toHaveBeenCalled();
  });

  it('offline, an unknown code is not looked up and is said neutrally', async () => {
    const { lookupPiece } = await paint(es.live, false);
    mockCamera.onScan?.({ data: 'ZZZZZZZ' });
    expect(await screen.findByText(es.live.scan.notAssigned)).toBeTruthy();
    expect(lookupPiece).not.toHaveBeenCalled();
  });

  it('a QR that is not a kit label is said, in English too', async () => {
    await paint(en.live);
    mockCamera.onScan?.({ data: 'WIFI:S:casa;T:WPA;P:x;;' });
    expect(await screen.findByText(en.live.scan.unreadable)).toBeTruthy();
  });

  it('the code printed under the QR can be typed, folded as a person types it', async () => {
    mockCamera.granted = false;
    const { markHere } = await paint();
    await fireEvent.changeText(screen.getByLabelText(es.live.scan.codeLabel), '7k2-p9qx');
    await fireEvent.press(screen.getByText(es.live.scan.submit));
    await waitFor(() => expect(markHere).toHaveBeenCalledWith(LINES[0]));
  });

  it('never says more than «está aquí» (#223)', () => {
    for (const words of [es.live.scan, en.live.scan]) {
      const all = Object.values(words).join(' ').toLowerCase();
      for (const forbidden of ['listo para volar', 'apto', 'ready to fly', 'puedes volar']) {
        expect(all).not.toContain(forbidden);
      }
    }
  });
});
