// SPDX-License-Identifier: AGPL-3.0-or-later
import { setRefusalLocale } from '@/i18n';
import { createApiClient, isPlanLimit, refusalText } from './client';

describe('the credential middleware', () => {
  const answer = (status: number) =>
    new Response(
      status === 200
        ? JSON.stringify({ tenant_id: 't', name: 'S', slug: 's', role: 'owner' })
        : '{}',
      {
        status,
        headers: { 'content-type': 'application/json' },
      },
    );

  it('lets a 200 through untouched instead of throwing inside openapi-fetch', async () => {
    // The trap: returning the SAME `Response` from `onResponse` makes 0.17 throw
    // «must return new Response()», and the screen read that as no connection.
    const calls: Request[] = [];
    const fetchSpy = jest.fn(async (input: Request) => {
      calls.push(input);
      return answer(200);
    });
    const client = createApiClient(
      () => 'aex_abc',
      () => undefined,
    );
    const { data, error } = await client.GET('/v1/tenant', {
      fetch: fetchSpy as unknown as typeof fetch,
    });
    expect(error).toBeUndefined();
    expect(data?.slug).toBe('s');
    expect(calls[0]?.headers.get('authorization')).toBe('Bearer aex_abc');
  });

  it('rings the unauthorised handler on a 401 and still answers', async () => {
    const rang = jest.fn();
    const client = createApiClient(() => 'aex_gone', rang);
    const { response } = await client.GET('/v1/tenant', {
      fetch: (async () => answer(401)) as unknown as typeof fetch,
    });
    expect(response.status).toBe(401);
    expect(rang).toHaveBeenCalledTimes(1);
  });
});

/**
 * Carril **B6**: the credential may rotate now, so a 401 stops being a verdict
 * on its own — the access token lives five minutes and the phone holds the
 * refresh token that fixes it. Dropping the session there would unlink a
 * perfectly good handset every five minutes.
 */
describe('the renewal, wired into the same middleware', () => {
  const ok = () =>
    new Response(JSON.stringify({ tenant_id: 't', name: 'S', slug: 's', role: 'owner' }), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    });
  const refused = () =>
    new Response('{}', { status: 401, headers: { 'content-type': 'application/json' } });

  it('awaits the renewal BEFORE the request and presents what it left', async () => {
    let token = 'aea_viejo';
    const renewer = {
      renew: jest.fn(async () => {
        token = 'aea_nuevo';
        return 'renewed';
      }),
    };
    const sent: Request[] = [];
    const client = createApiClient(
      () => token,
      () => undefined,
      renewer,
    );

    await client.GET('/v1/tenant', {
      fetch: (async (request: Request) => {
        sent.push(request);
        return ok();
      }) as unknown as typeof fetch,
    });

    expect(renewer.renew).toHaveBeenCalledTimes(1);
    // The token is read AFTER the renewal, or the request would go out with the
    // very token that was about to expire.
    expect(sent[0]?.headers.get('authorization')).toBe('Bearer aea_nuevo');
  });

  it('asks for ONE forced renewal on a 401 and does NOT unlink when it works', async () => {
    // Clock skew, a deadline lost in a half-written keychain, a rotation that
    // raced a request: one extra round trip instead of a logout.
    const rang = jest.fn();
    const renewer = { renew: jest.fn(async () => 'renewed') };
    const client = createApiClient(() => 'aea_x', rang, renewer);

    const { response } = await client.GET('/v1/tenant', {
      fetch: (async () => refused()) as unknown as typeof fetch,
    });

    expect(response.status).toBe(401);
    expect(renewer.renew).toHaveBeenCalledWith({ force: true });
    expect(rang).not.toHaveBeenCalled();
  });

  it('unlinks when the forced renewal is itself REFUSED', async () => {
    const rang = jest.fn();
    const client = createApiClient(() => 'aea_x', rang, { renew: async () => 'unlinked' });

    await client.GET('/v1/tenant', {
      fetch: (async () => refused()) as unknown as typeof fetch,
    });
    expect(rang).toHaveBeenCalledTimes(1);
  });

  it('does NOT unlink when there was no line to ask on', async () => {
    // §2.13, inherited whole: a transport failure is not a verdict on the
    // credential, and the pilot with no coverage keeps the checklist.
    const rang = jest.fn();
    const client = createApiClient(() => 'aea_x', rang, { renew: async () => 'network' });

    await client.GET('/v1/tenant', {
      fetch: (async () => refused()) as unknown as typeof fetch,
    });
    expect(rang).not.toHaveBeenCalled();
  });

  it('unlinks straight away for a LEGACY credential, which renews nothing', async () => {
    // Rule (a) of B5: an `aex_` dies the three ways it always did, and a 401
    // there means exactly what it always meant.
    const rang = jest.fn();
    const client = createApiClient(() => 'aex_x', rang, { renew: async () => 'nothing-to-renew' });

    await client.GET('/v1/tenant', {
      fetch: (async () => refused()) as unknown as typeof fetch,
    });
    expect(rang).toHaveBeenCalledTimes(1);
  });

  it('keeps the pre-carril-B behaviour with NO renewer at all', async () => {
    const rang = jest.fn();
    const client = createApiClient(() => 'aex_gone', rang);
    await client.GET('/v1/tenant', {
      fetch: (async () => refused()) as unknown as typeof fetch,
    });
    expect(rang).toHaveBeenCalledTimes(1);
  });
});

/**
 * Build 5 (2026-10-01): the API's 402 sentences name the plans above and end in
 * «Mejora de plan para…». App Store 3.1.1 and Google Play's payments policy keep
 * that out of an app, so a 402 is said in the app's OWN words.
 */
describe('a 402 is said in the app’s own words', () => {
  afterEach(() => setRefusalLocale('es'));

  const quota = {
    status: 402,
    detail: 'El plan Piloto permite 1 proyectos. Mejora de plan para añadir más.',
    upgradable: true,
  };

  it('never paints the API sentence of a 402', () => {
    expect(isPlanLimit(quota)).toBe(true);
    const text = refusalText(quota, 'No se ha podido guardar.');
    expect(text).toBe('Esto no entra en tu plan, o ya has llegado a su tope.');
    expect(text).not.toMatch(/mejora|Piloto|precio|€/i);
  });

  it('follows the session language', () => {
    setRefusalLocale('en');
    expect(refusalText(quota, 'x')).toBe(
      'This is not included in your plan, or you have reached its limit.',
    );
  });

  it('never paints a FastAPI 422 list: the catalogue says it, in the session language', () => {
    const pydantic = {
      status: 422,
      detail: [
        {
          type: 'uuid_parsing',
          loc: ['body', 'project_id'],
          msg: 'Input should be a valid UUID, invalid length: expected length 32 for simple format, found 0',
        },
      ],
    };
    const es = refusalText(pydantic, 'x');
    expect(es).toBe('Hay un dato que el servidor no ha aceptado. Revísalo y vuelve a intentarlo.');
    expect(es).not.toMatch(/Input should|UUID/);
    setRefusalLocale('en');
    expect(refusalText(pydantic, 'x')).toBe(
      'Something you sent was not accepted. Check it and try again.',
    );
  });

  it('still paints every OTHER refusal as the API wrote it', () => {
    expect(refusalText({ status: 409, detail: 'Ya existe.' }, 'x')).toBe('Ya existe.');
    expect(isPlanLimit({ status: 409 })).toBe(false);
    expect(isPlanLimit(null)).toBe(false);
  });
});
