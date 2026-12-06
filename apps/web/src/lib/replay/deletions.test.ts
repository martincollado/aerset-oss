// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { readSeriesAsk, seriesAddress } from './deletions.ts';

/**
 * THE CROSS, and it is the whole point of the file under test.
 *
 * §6.7 of `docs/decisiones/borrado-dossier.md`: the endpoint accepted
 * `?series=photos&photo=<id>` and nothing in the product composed it, so the
 * finest deletion the API offers was unreachable — with six green tests over the
 * API route and a green `astro check` over the endpoint, because neither of them
 * can see that no caller exists.
 *
 * So the assertions here are not «the builder builds» and «the reader reads»:
 * they are that the reader ACCEPTS what the builder composed, and that what comes
 * out names the same photo that went in. That is the only shape that fails when
 * one of the two halves is changed alone.
 */

/** As the endpoint reads it: the search of the URL the browser called. */
function asked(address: string): ReturnType<typeof readSeriesAsk> {
  return readSeriesAsk(new URL(address, 'https://lowlevel.studio').searchParams);
}

const FLIGHT = '019fcbb1-6a46-7908-9648-588f438b2b2e';
const PHOTO = 'ea46e9be-2b2e-4b9f-8f2a-1d0f5c7a9b11';

describe('every address a screen can compose is one the endpoint accepts', () => {
  test('the three series, round trip', () => {
    for (const series of ['telemetry', 'pilot', 'photos'] as const) {
      assert.deepEqual(asked(seriesAddress(FLIGHT, series)), { series, photo: null });
    }
  });

  test('ONE frame keeps its id all the way across', () => {
    // The branch that was unreachable. The id has to survive composition and
    // reading: a builder that dropped it would silently delete every frame of
    // the flight, which is the failure this whole item is about.
    assert.deepEqual(asked(seriesAddress(FLIGHT, 'photos', PHOTO)), {
      series: 'photos',
      photo: PHOTO,
    });
  });

  test('the address is a page of this site and never the API', () => {
    // The browser holds no bearer. An address that started `/v1/` would be a
    // token leak waiting for somebody to add one.
    assert.ok(seriesAddress(FLIGHT, 'photos', PHOTO).startsWith('/studio/vuelos/'));
    assert.ok(!seriesAddress(FLIGHT, 'photos', PHOTO).includes('/v1/'));
  });
});

describe('what the endpoint refuses', () => {
  test('a series that is not one of the three is a refusal and not a wider deletion', () => {
    assert.equal(asked('/studio/vuelos/x?series=everything'), null);
    assert.equal(asked('/studio/vuelos/x?series='), null);
    assert.equal(asked('/studio/vuelos/x'), null);
  });

  test('`?photo=` outside `?series=photos` is refused and NOT dropped', () => {
    // Dropped, it would delete the whole black box of a flight for somebody who
    // asked for one frame of it.
    assert.equal(asked(`/studio/vuelos/x?series=telemetry&photo=${PHOTO}`), null);
    assert.equal(asked(`/studio/vuelos/x?series=pilot&photo=${PHOTO}`), null);
  });

  test('anything that is not the shape of a uuid never reaches an API path', () => {
    for (const bad of ['../../flights', '1', `${PHOTO}x`, 'zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz']) {
      assert.equal(
        asked(`/studio/vuelos/x?series=photos&photo=${encodeURIComponent(bad)}`),
        null,
        bad,
      );
    }
  });
});
