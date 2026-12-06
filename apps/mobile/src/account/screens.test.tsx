// SPDX-License-Identifier: AGPL-3.0-or-later
import AsyncStorage from '@react-native-async-storage/async-storage';
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { Alert } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import AccountScreen from '../../app/(app)/studio/cuenta';
import PlanScreen from '../../app/(app)/studio/plan';

/**
 * CUENTA and PLAN, rendered.
 *
 * ## Where this file lives, and why it is not next to the screens
 *
 * `jest.config.js` matches `src/**` only, and `src/ui/safe-area.test.ts` walks
 * every `.tsx` under `app/` demanding it import `Screen` from the kit — so a test
 * placed beside a screen would be read as a screen and go red. The screens are
 * imported by relative path from here, which is the same tree either way.
 *
 * ## What is faked, and it is TWO seams
 *
 * `@/api/client`, so the client answers from a table — a path with no entry
 * REJECTS, because that is what `openapi-fetch` does with no line, and a resolved
 * «empty» answer would be a friendlier client than the real one. And
 * **`expo-web-browser`**, which is the whole point of the plan screen's one
 * action: what has to be asserted is that a Stripe URL leaves through the SYSTEM
 * browser and not through anything of ours.
 */
type Me = components['schemas']['Me'];
type DeletionPreview = components['schemas']['DeletionPreview'];
type Tenant = components['schemas']['TenantOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockGet: Record<string, () => Promise<Answer>> = {};
const mockPost: Record<string, () => Promise<Answer>> = {};
const mockDelete: Record<string, () => Promise<Answer>> = {};
/** The verb the two preference rows write with, and the bodies they sent. */
const mockPatch: Record<string, (body?: unknown) => Promise<Answer>> = {};
const patched: { path: string; body: unknown }[] = [];
const mockOpened: string[] = [];
/** Every path the screens asked for: the plan must never reach `/v1/billing`. */
const mockAsked: string[] = [];

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => mockRouter,
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => ({}),
  };
});

jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);

jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(async () => JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' })),
  setItemAsync: jest.fn(async () => undefined),
  deleteItemAsync: jest.fn(async () => undefined),
}));

jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'es' }] }));

jest.mock('expo-web-browser', () => ({
  openBrowserAsync: jest.fn(async (url: string) => {
    mockOpened.push(url);
    return { type: 'opened' };
  }),
}));

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (error: unknown, fallback: string) => {
    if (error && typeof error === 'object' && 'detail' in error) {
      const detail = (error as { detail?: unknown }).detail;
      if (typeof detail === 'string' && detail) return detail;
    }
    return fallback;
  },
  createApiClient: () => ({
    GET: (path: string) => {
      mockAsked.push(path);
      const answer = mockGet[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
    POST: (path: string) => {
      const answer = mockPost[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
    DELETE: (path: string) => {
      const answer = mockDelete[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
    PATCH: (path: string, options?: { body?: unknown }) => {
      // The BODY is recorded, because half of what this screen must be held to is
      // what it sends: never `{}`, and never both fields when one row moved.
      patched.push({ path, body: options?.body });
      const answer = mockPatch[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer(options?.body);
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const refused = (status: number, detail?: string) => () =>
  Promise.resolve({ error: detail ? { detail } : {}, response: { status } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

/** Typed against the generated client and NOT cast: a fixture that lied about
 *  the shape would keep these tests green through a field rename. */
function me(over: Partial<Me> = {}): Me {
  return {
    user_id: 'u-1',
    email: 'piloto@estudio.test',
    tenant_id: 't',
    role: 'owner',
    name: 'Marta Pérez',
    preferred_language: 'es',
    language_chosen: true,
    notices_by_email: true,
    live_mode: false,
    ...over,
  };
}

function preview(over: Partial<DeletionPreview> = {}): DeletionPreview {
  return {
    organizations: 1,
    documents: 8,
    spots_kept: 6,
    has_subscription: false,
    blocked_by: null,
    ...over,
  };
}

function tenant(over: Partial<Tenant> = {}): Tenant {
  return {
    tenant_id: 't',
    name: 'Estudio de pruebas',
    slug: 'pruebas',
    role: 'owner',
    plan: 'FREE',
    plan_name: 'Gratis',
    subscription_status: 'NONE',
    public_enabled: false,
    headline: null,
    bio_md: null,
    contact_email: null,
    location_label: null,
    operator: {},
    operator_warnings: [],
    members: 1,
    usage: {
      projects: { used: 1, limit: 1 },
      document_ocr_per_month: { used: 0, limit: 0 },
      shoots_per_month: { used: 1, limit: null },
    },
    ...over,
  };
}

/** Every string the screen renders, walked through `children` only. */
function renderedText(node: unknown): string {
  if (node === null || node === undefined) return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(renderedText).join(' ');
  const children = (node as { children?: unknown }).children;
  return children ? renderedText(children) : '';
}

/** The 393 pt phone this kit is composed for, so the header can ask for insets. */
const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

async function paint(node: ReactNode) {
  const { SessionProvider } = require('@/session/SessionProvider');
  return render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>{node}</SessionProvider>
    </SafeAreaProvider>,
  );
}

beforeEach(() => {
  for (const table of [mockGet, mockPost, mockDelete, mockPatch]) {
    for (const key of Object.keys(table)) delete table[key];
  }
  patched.length = 0;
  mockOpened.length = 0;
  mockAsked.length = 0;
  mockRouter.push.mockClear();
  mockRouter.replace.mockClear();
  mockGet['/v1/tenant'] = ok(STUDIO);
});

describe('cuenta', () => {
  it('paints the person the credential belongs to, in rows', async () => {
    mockGet['/v1/me'] = ok(me());
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Cuenta')).toBeTruthy());
    expect(screen.getByText('piloto@estudio.test')).toBeTruthy();
    expect(screen.getByText('Titular')).toBeTruthy();
  });

  it('prints the person NAME, off GET /v1/me and not off the credential', async () => {
    mockGet['/v1/me'] = ok(me({ name: 'Marta Pérez' }));
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Marta Pérez')).toBeTruthy());
    expect(screen.getByText('Nombre')).toBeTruthy();
    // The sentence that used to stand in for it is GONE, not merely unused: a
    // catalogue key nobody paints is a sentence that ages where nobody looks.
    expect(screen.queryByText(/Tu nombre se cambia en el estudio/)).toBeNull();
  });

  it('paints the language in FORCE and whether anybody chose it', async () => {
    // The phone is `es` in this suite, so an account that chose ENGLISH is the
    // shape that says the app follows the account and not the handset: every
    // sentence below is the English catalogue's.
    mockGet['/v1/me'] = ok(me({ preferred_language: 'en', language_chosen: true }));
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Your account’s language')).toBeTruthy());
    expect(screen.getByText('The app’s language')).toBeTruthy();
    // Both rows say English: since wave 81 they are the same fact seen twice —
    // what is in force, and whether it was chosen.
    expect(screen.getAllByText('English')).toHaveLength(2);
    expect(
      screen.getByText(/The app’s screens, the notices and the mails all follow/),
    ).toBeTruthy();
    // The sentence that said the app read the PHONE is gone, not merely unused:
    // it was true when the phone could not read the column and is a lie now.
    expect(screen.queryByText(/reads the phone’s language/)).toBeNull();
    // And the grey «solo desde el estudio» placeholders are still gone.
    expect(screen.queryByText(/se elige en el estudio/)).toBeNull();
  });

  it('says «Sin elegir» rather than the resolved language nobody picked', async () => {
    // The account resolves to `es` on the wire and NOBODY chose it. The row may
    // not print «Español» there: that would tell somebody they had picked a
    // language they were never asked about, which is the reason the column of
    // 0096 is nullable in the first place. The phone is `es` here, so the app is
    // in Spanish by the FALLBACK and not by the account.
    mockGet['/v1/me'] = ok(me({ preferred_language: 'es', language_chosen: false }));
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Idioma de tu cuenta')).toBeTruthy());
    expect(screen.getByText('Sin elegir')).toBeTruthy();
    // One «Español» and not two: the row in force says it, the account's does not.
    expect(screen.getAllByText('Español')).toHaveLength(1);
  });

  it('writes the LANGUAGE with one field, and the SCREEN changes in the act', async () => {
    mockGet['/v1/me'] = ok(me({ preferred_language: 'es', language_chosen: true }));
    mockPatch['/v1/me/preferences'] = ok({
      preferred_language: 'en',
      language_chosen: true,
      notices_by_email: true,
    });
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Cambiar a English')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: 'Cambiar a English' }));

    await waitFor(() => expect(patched).toHaveLength(1));
    expect(patched[0]?.path).toBe('/v1/me/preferences');
    // ONE field and never both, and never `{}` — which is the 422 this route
    // answers on purpose.
    expect(patched[0]?.body).toEqual({ preferred_language: 'en' });
    // **The whole screen moves, not one row.** This is the bug of wave 81: the
    // PATCH landed, the mails changed, and everything in front of the person
    // stayed exactly as it was. The answer is folded into the SESSION, so the
    // title, the section labels and the switch are all the other catalogue now.
    await waitFor(() => expect(screen.getByText('Account')).toBeTruthy());
    expect(screen.getByText('Switch to Español')).toBeTruthy();
    expect(screen.queryByText('Cuenta')).toBeNull();
  });

  it('writes the NOTICE MAIL with one field, and the row says which way it is set', async () => {
    mockGet['/v1/me'] = ok(me({ notices_by_email: true }));
    mockPatch['/v1/me/preferences'] = ok({ preferred_language: 'es', notices_by_email: false });
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Avisos por correo')).toBeTruthy());
    expect(screen.getByText('Encendidos')).toBeTruthy();

    await userEvent.press(screen.getByRole('button', { name: 'Apagar los avisos por correo' }));

    await waitFor(() => expect(patched).toHaveLength(1));
    expect(patched[0]?.body).toEqual({ notices_by_email: false });
    await waitFor(() => expect(screen.getByText('Apagados')).toBeTruthy());
  });

  it('prints the API own refusal, including the 422 for a body that changes nothing', async () => {
    mockGet['/v1/me'] = ok(me());
    // The screen never SENDS an empty body — each row sends its own field — but
    // this is the refusal that names the rule, and what has to be shown is the
    // API's sentence and not a second wording of ours.
    mockPatch['/v1/me/preferences'] = refused(
      422,
      'Dinos qué quieres cambiar: el idioma, los avisos por correo, o los dos',
    );
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Cambiar a English')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: 'Cambiar a English' }));

    await waitFor(() =>
      expect(
        screen.getByText('Dinos qué quieres cambiar: el idioma, los avisos por correo, o los dos'),
      ).toBeTruthy(),
    );
    // And the row did NOT move: nothing was written.
    expect(screen.getByText('Cambiar a English')).toBeTruthy();
  });

  it('points at Ajustes for push instead of drawing a second switch', async () => {
    mockGet['/v1/me'] = ok(me());
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Avisos en este teléfono')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: 'Ajustes' }));
    expect(mockRouter.push).toHaveBeenCalledWith('/settings');
  });

  it('reads the preview only when the danger zone is opened, and shows what it takes', async () => {
    mockGet['/v1/me'] = ok(me());
    mockGet['/v1/account/deletion-preview'] = jest.fn(ok(preview()));
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Cuenta')).toBeTruthy());
    // Nothing is counted unasked.
    expect(mockGet['/v1/account/deletion-preview']).not.toHaveBeenCalled();

    await userEvent.press(screen.getByRole('button', { name: 'Borrar mi cuenta' }));

    await waitFor(() => expect(screen.getByText('Documentos que se borran')).toBeTruthy());
    expect(screen.getByText('8')).toBeTruthy();
    // The spots STAY, and that is the sentence somebody decides on.
    expect(screen.getByText('Spots que SE QUEDAN en el mapa')).toBeTruthy();
    expect(screen.getByText(/siguen en el mapa, sin autor/)).toBeTruthy();
  });

  it('calls DELETE only after the confirmation, and unlinks afterwards', async () => {
    mockGet['/v1/me'] = ok(me());
    mockGet['/v1/account/deletion-preview'] = ok(preview());
    mockDelete['/v1/account'] = jest.fn(
      () => Promise.resolve({ response: { status: 204 } }) as Promise<Answer>,
    );
    const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => undefined);

    await paint(<AccountScreen />);
    await waitFor(() => expect(screen.getByText('Cuenta')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: 'Borrar mi cuenta' }));
    await waitFor(() => expect(screen.getByText('Documentos que se borran')).toBeTruthy());

    await userEvent.press(screen.getByRole('button', { name: 'Borrar mi cuenta' }));
    // Pressing opens the dialogue and writes NOTHING.
    expect(mockDelete['/v1/account']).not.toHaveBeenCalled();

    const buttons = alert.mock.calls[0]?.[2] ?? [];
    expect(buttons).toHaveLength(2);
    // Both buttons weigh the same: `DESIGN.md`'s AEPD rule. Neither is `cancel`
    // and neither is `destructive`, because iOS renders those as a default plus
    // an exception, and each names its own act.
    expect(buttons[0]?.style).toBe('default');
    expect(buttons[1]?.style).toBe('default');
    expect(buttons[0]?.text).toBe('No borrarla');
    expect(buttons[1]?.text).toBe('Borrar mi cuenta');

    buttons[1]?.onPress?.();
    await waitFor(() => expect(mockDelete['/v1/account']).toHaveBeenCalled());
    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith('/link'));
    alert.mockRestore();
  });

  it('throws away a half-done route recording with the account that owned it', async () => {
    // Nobody can ever resume or upload it: the person it belongs to is gone.
    await AsyncStorage.setItem(
      'aerset.spot-walk',
      JSON.stringify({ spotSlug: 'mirador-de-liencres' }),
    );
    mockGet['/v1/me'] = ok(me());
    mockGet['/v1/account/deletion-preview'] = ok(preview());
    mockDelete['/v1/account'] = jest.fn(
      () => Promise.resolve({ response: { status: 204 } }) as Promise<Answer>,
    );
    const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => undefined);

    await paint(<AccountScreen />);
    await waitFor(() => expect(screen.getByText('Cuenta')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: 'Borrar mi cuenta' }));
    await waitFor(() => expect(screen.getByText('Documentos que se borran')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: 'Borrar mi cuenta' }));
    alert.mock.calls[0]?.[2]?.[1]?.onPress?.();

    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith('/link'));
    expect(await AsyncStorage.getItem('aerset.spot-walk')).toBeNull();
    alert.mockRestore();
  });

  it('refuses to arm the button when the preview could not be calculated', async () => {
    mockGet['/v1/me'] = ok(me());
    mockGet['/v1/account/deletion-preview'] = refused(500);
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Cuenta')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: 'Borrar mi cuenta' }));

    await waitFor(() =>
      expect(screen.getByText(/no te lo vamos a preguntar a ciegas/)).toBeTruthy(),
    );
    // The button stays inert until the preview has ARRIVED: confirming blind is
    // the one outcome this block may not allow (review #168, point 31).
    expect(screen.getByRole('button', { name: 'Borrar mi cuenta' })).toBeDisabled();
  });

  it('prints the API refusal when the sole owner of a shared studio cannot leave', async () => {
    mockGet['/v1/me'] = ok(me());
    mockGet['/v1/account/deletion-preview'] = ok(
      preview({ blocked_by: 'sole_owner_with_members' }),
    );
    await paint(<AccountScreen />);

    await waitFor(() => expect(screen.getByText('Cuenta')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: 'Borrar mi cuenta' }));
    await waitFor(() => expect(screen.getByText(/Traspásalo o invita a alguien/)).toBeTruthy());
  });
});

describe('plan', () => {
  /**
   * Build 5 (2026-10-01): App Store guideline 3.1.1 and Google Play's payments
   * policy. Version 0.4.0 was rejected with this screen listing the plans above
   * with their price, the founders' offer and «Cambiar de plan». It now paints
   * the CURRENT plan and what it includes, and nothing that sells.
   */
  it('prints the plan and what it includes, with what has been used', async () => {
    mockGet['/v1/tenant'] = ok(tenant());
    await paint(<PlanScreen />);

    await waitFor(() => expect(screen.getByText('Gratis')).toBeTruthy());
    expect(screen.getByText(/lo que incluye/i)).toBeTruthy();
    expect(screen.getByText('Proyectos')).toBeTruthy();
    expect(screen.getByText('1/1')).toBeTruthy();
    expect(screen.getByText('1/∞')).toBeTruthy();
    // And the other half of issue #65, said as something the studio HAS.
    expect(screen.getByText(/Tu estudio tiene también el motor de permisos/)).toBeTruthy();
  });

  it('never draws what the plan lacks: a cap of 0 is simply not there', async () => {
    mockGet['/v1/tenant'] = ok(tenant());
    await paint(<PlanScreen />);

    await waitFor(() => expect(screen.getByText('Gratis')).toBeTruthy());
    expect(screen.queryByText('Documentos leídos este mes')).toBeNull();
    expect(screen.queryByText(/No incluido/i)).toBeNull();
    expect(screen.queryByText(/no se cobran/)).toBeNull();
  });

  it('paints no price, no other plan, no founders offer and no way to buy (App Store 3.1.1)', async () => {
    mockGet['/v1/tenant'] = ok(
      tenant({ subscription_status: 'PAST_DUE', plan: 'BASIC', plan_name: 'Piloto' }),
    );
    // Even if somebody wires the catalogue back, the screen must not ask for it.
    mockGet['/v1/billing/plans'] = ok([
      {
        plan: 'PRO',
        name: 'Productora',
        tagline: 'x',
        order: 2,
        month_cents: 2900,
        month_price_id: 'p',
      },
    ]);
    mockGet['/v1/billing/founders'] = ok({ activa: true, total: 25, quedan: 3 });
    const view = await paint(<PlanScreen />);

    await waitFor(() => expect(screen.getByText('Piloto')).toBeTruthy());
    expect(mockAsked.filter((path) => path.startsWith('/v1/billing'))).toEqual([]);
    const text = renderedText(view.toJSON());
    for (const banned of [
      '€',
      'Productora',
      'fundadores',
      'Quedan',
      'Cambiar de plan',
      'Pago pendiente',
      'portal',
      'ordenador',
      'Stripe',
      'precio',
      '/precios',
    ]) {
      expect(text).not.toContain(banned);
    }
    // No button and no link anywhere on the screen.
    expect(screen.queryAllByRole('button')).toHaveLength(0);
    expect(screen.queryAllByRole('link')).toHaveLength(0);
    expect(mockOpened).toEqual([]);
  });
});
