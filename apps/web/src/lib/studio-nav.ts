// SPDX-License-Identifier: AGPL-3.0-or-later
import type { CapabilityKey } from '@/lib/capacidades';
import type { StudioGroupKey, StudioSectionKey, StudioShootScreenKey } from '@/lib/i18n/messages';
import { jobBoardIsOn } from '@/lib/job-board';
import { mediaLibraryIsOn } from '@/lib/media-library-switch';

/**
 * THE MAP OF THE STUDIO: its groups, their sections, and who is inside which.
 *
 * It lived inline in `layouts/Studio.astro` until wave 60 (issue #254) and left
 * because it has more than one reader:
 *
 *   - the studio's SIDEBAR (`components/layout/StudioSidebar.tsx`, issue #301),
 *     which the layout hands this table as data;
 *   - `components/PageHeader.astro` / `Breadcrumb.astro`, which build the trail
 *     «Operación › Vuelos › <la ficha>» from the same group and section;
 *   - `packages/shared-domain/tests/test_studio_sections.py`, which demands that
 *     every screen declares a `section` that EXISTS here, and
 *     `test_studio_sidebar.py`, which demands that every studio page is reachable
 *     from here (or from the account menu) and that every icon named here exists.
 *
 * Several readers of one table is the shape a module has; a copy of it is a
 * sidebar that marks one thing and a breadcrumb that says another.
 *
 * ## From a row of four groups to a rail with everything in view (#301)
 *
 * Until 2026-09-23 this table painted TWO rows in the header: the four groups,
 * and underneath only the sections of the group you were in. The owner: «tenemos
 * demasiados niveles y menús para solo tener la superior». It is the two-level
 * menu the back office already paid for — «Copiloto» was invisible from three
 * quarters of the panel (chapter 063) — and the studio had the same shape: from
 * Vuelos nobody saw that Storyboard or Formación existed.
 *
 * So the studio got the panel's rail, and with it the grouping could stop being
 * shaped by the WIDTH of a phone (the old «four groups fit any phone» rule, and
 * the three measurements of how Operación wrapped at 375 px). What shapes it now
 * is the question somebody asks, same criterion as `backoffice-web/nav.ts`:
 *
 *   - **Panel** alone at the top: the base of operations, one link.
 *   - **Producción**: what you are making — the chain project → shoot →
 *     storyboard → published piece, and who it is for.
 *   - **Operación**: what and whom you fly with, and what happened when you flew.
 *   - **Cumplimiento**: the paper you hand in or are asked for, and what the law
 *     says.
 *   - **Comunidad**: the map, what you contributed, where to fly, the job board.
 *     These used to hang off «Panel» because they open BEFORE any project exists
 *     («the door, not the work»); in a rail that reasoning holds by putting them
 *     in a group of their own at the bottom instead of mixing them into the home.
 *
 * The four screens that belong to the PERSON and not to the work (Avisos,
 * Cuenta, Ajustes, Soporte) are not here: Avisos is a row of the sidebar's footer
 * with its counter, and the other three live behind the face (`AccountMenu.tsx`).
 */

/**
 * One section of the rail.
 *
 * `key` is the section's IDENTITY: it is what each studio screen passes as
 * `section=` to say where it is, so it is a route name and it does not move.
 * `copyKey` is what the message catalogue calls it (`normativa` → `lawCatalogue`,
 * because the i18n frontier refuses a catalogue key that names a normative
 * surface — see `StudioSectionKey`).
 *
 * `capacidad` is the `entitlements.py` column that decides whether the section is
 * in the plan, and only a section a plan may NOT include carries it — today one,
 * Storyboard. Normativa is deliberately left without it: reading the catalogue is
 * compliance and free in all four plans; what is closed in there is writing a
 * rule of your own, and that is what the notice beside the form says.
 *
 * `icon` is a NAME, never a component: this table crosses into an island as
 * props, i.e. through a `JSON.parse`, and a function does not survive that. The
 * names are registered in `StudioSidebar.tsx::ICONS` and crossed both ways by
 * `test_studio_sidebar.py` — an unknown name draws nothing, and in the rail
 * collapsed to icons that is a blank row nobody can click with any idea of where
 * it goes.
 */
export interface Seccion {
  href: string;
  copyKey: StudioSectionKey;
  key: string;
  icon: string;
  capacidad?: CapabilityKey;
}

/**
 * A group of the rail. A group with ONE section whose key is its own is not a
 * group: it is a link (Panel), and the sidebar paints it as a row with no
 * heading over it — a heading that heads nothing is chrome that lies.
 */
export interface Grupo {
  key: StudioGroupKey;
  href: string;
  sections: Seccion[];
}

const GROUPS: Grupo[] = [
  {
    key: 'panel',
    href: '/studio',
    sections: [{ href: '/studio', copyKey: 'panel', key: 'panel', icon: 'panel' }],
  },
  {
    key: 'production',
    href: '/studio/proyectos',
    sections: [
      { href: '/studio/proyectos', copyKey: 'projects', key: 'proyectos', icon: 'projects' },
      { href: '/studio/clientes', copyKey: 'clients', key: 'clientes', icon: 'clients' },
      { href: '/studio/rodajes', copyKey: 'shoots', key: 'rodajes', icon: 'shoots' },
      // A section of its own and not a subpage of the project: hanging off the
      // project card it was invisible, and getting there meant knowing it was.
      {
        href: '/studio/storyboards',
        copyKey: 'storyboard',
        key: 'storyboard',
        icon: 'storyboard',
        capacidad: 'storyboards',
      },
      { href: '/studio/piezas', copyKey: 'portfolio', key: 'piezas', icon: 'portfolio' },
      // THE MEDIA LIBRARY (ADR-060, #383): the studio's photo and video originals,
      // beside the portfolio because both are the work's material. Only painted where
      // the library EXISTS (`MEDIA_LIBRARY_ENABLED`), the shape of the job board below.
      ...(mediaLibraryIsOn()
        ? [
            {
              href: '/studio/biblioteca',
              copyKey: 'library' as const,
              key: 'biblioteca',
              icon: 'library',
            },
          ]
        : []),
    ],
  },
  {
    key: 'operations',
    href: '/studio/vuelos',
    sections: [
      { href: '/studio/vuelos', copyKey: 'flights', key: 'vuelos', icon: 'flights' },
      // INCIDENCIAS (#239, F1) goes RIGHT AFTER Vuelos — decision 4 of that
      // issue: a report hangs off a flight, and whoever opens one is coming from
      // the logbook and not from the filing cabinet.
      {
        href: '/studio/incidencias',
        copyKey: 'occurrences',
        key: 'incidencias',
        icon: 'occurrences',
      },
      { href: '/studio/equipo', copyKey: 'equipment', key: 'equipo', icon: 'equipment' },
      // Tripulación (#114) is Operación and not Cumplimiento for the same reason
      // as Equipo: with what and with whom you fly, decided BEFORE any paper.
      { href: '/studio/tripulacion', copyKey: 'crew', key: 'tripulacion', icon: 'crew' },
      // Next to Equipo: you go in to look at what to fly with before buying or
      // assigning, which is an operations decision.
      { href: '/studio/catalogo', copyKey: 'catalogue', key: 'catalogo', icon: 'catalogue' },
      {
        href: '/studio/localizaciones',
        copyKey: 'locations',
        key: 'localizaciones',
        icon: 'locations',
      },
    ],
  },
  {
    key: 'compliance',
    href: '/studio/documentos',
    sections: [
      { href: '/studio/documentos', copyKey: 'documents', key: 'documentos', icon: 'documents' },
      // The MIR came here on 2026-08-11 from the account menu: communicating an
      // operation to the Ministry is a filing that opens in the middle of the
      // work, not an account preference. Second, behind Documentos: both are
      // paper you hand in or that is asked of you.
      { href: '/studio/mir', copyKey: 'mir', key: 'mir', icon: 'mir' },
      { href: '/studio/normativa', copyKey: 'lawCatalogue', key: 'normativa', icon: 'law' },
      // Formación is where somebody lands after reading they are missing an A2 —
      // and NOT inside the verdict, which is what keeps it apart from an advert.
      // See `SPONSORED_SURFACES`.
      { href: '/studio/formacion', copyKey: 'training', key: 'formacion', icon: 'training' },
    ],
  },
  {
    key: 'community',
    href: '/studio/spots/mapa',
    sections: [
      // The map is what gets navigated; one's own page (`/studio/spots`, which
      // only queries `/v1/spots/me/*`) is named for what it shows. Under a group
      // called «Comunidad» the map is «Mapa»: two rows saying «Comunidad» one on
      // top of the other would name nothing.
      { href: '/studio/spots/mapa', copyKey: 'map', key: 'mapa', icon: 'map' },
      { href: '/studio/spots', copyKey: 'contributions', key: 'spots', icon: 'contributions' },
      { href: '/studio/volar', copyKey: 'fly', key: 'volar', icon: 'fly' },
      // THE JOB BOARD (#231, F2). It carries no `capacidad`: APPLYING is free on
      // all four plans, and what is a plan capability —posting— lives inside,
      // next to the form it closes.
      //
      // **It is only painted where the board EXISTS.** With `JOB_BOARD_UI` off the
      // middleware answers 404 for the whole prefix, and a rail naming a section
      // that 404s is the «CTA a una puerta cerrada» of `DESIGN.md`.
      ...(jobBoardIsOn()
        ? [
            {
              href: '/studio/bolsa',
              copyKey: 'jobBoard' as const,
              key: 'jobBoard',
              icon: 'jobBoard',
            },
          ]
        : []),
    ],
  },
];

/**
 * The screens of the PERSON and not of the work. They are in no group, so they
 * paint no crumb of their own; each is marked somewhere else in the sidebar:
 * Avisos by its own footer row, the other three by the face (`AccountMenu`).
 */
export const PERSON_SECTIONS = {
  notificaciones: '/studio/notificaciones',
  cuenta: '/studio/cuenta',
  ajustes: '/studio/ajustes',
  soporte: '/studio/soporte',
} as const;

/**
 * The map, resolved for THIS request.
 *
 * A function and not a constant because `jobBoardIsOn()` is a runtime flag: with
 * `JOB_BOARD_UI` off the middleware answers 404 for the whole prefix, and a rail
 * naming a section that 404s is the «CTA a una puerta cerrada» of `DESIGN.md`.
 */
export function studioGroups(): Grupo[] {
  return GROUPS;
}

/**
 * The group a section belongs to, or `undefined` for the four screens that
 * belong to the PERSON and not to the work (see `PERSON_SECTIONS`).
 */
export function groupOfSection(section: string | undefined): Grupo | undefined {
  if (!section) return undefined;
  return studioGroups().find((g) => g.sections.some((s) => s.key === section));
}

/** The section itself, for whoever needs its href or its name in the catalogue. */
export function sectionByKey(section: string | undefined): Seccion | undefined {
  if (!section) return undefined;
  for (const group of studioGroups()) {
    const found = group.sections.find((s) => s.key === section);
    if (found) return found;
  }
  return undefined;
}

/** Every section key that exists, which is what the guard crosses the pages against. */
export function everySectionKey(): string[] {
  return studioGroups().flatMap((g) => g.sections.map((s) => s.key));
}

/**
 * THE SCREENS OF ONE SHOOT (#338), nested under «Rodajes» while a shoot is open.
 *
 * The owner, 2026-09-30: «siento que la UX del rodaje ahora mismo es muy mala».
 * A shoot had its own index in a right-hand column («En esta ficha», «Pantallas
 * del rodaje», a Planning/Shoot switch) that was painted differently on every
 * screen, beside the studio's rail: two navigations for one place. The shoot's
 * navigation now lives in ONE place, the rail, and the right column is gone.
 *
 * `key` is what a shoot screen declares to the layout (`shoot={{ screen }}`) —
 * like `section=`, the declaration wins over the path. `path` is appended to
 * `/studio/rodajes/<id>`. `prefetch: false` where the page itself asks a third
 * party in its render (ENAIRE, Open-Meteo): a hover over the rail must not
 * spend those calls (#292's rule for the 3D link).
 *
 * The order is the order of the work: what it is, where, the sky, the paper,
 * with what and whom, the lists — and the day itself last. «Rodando» is the
 * day's screen: what the record's old «Rodaje» mode showed (#315), now a screen
 * of its own instead of a CSS filter over the record.
 *
 * `icon` is a NAME (`StudioSidebar.tsx::ICONS`), crossed both ways by
 * `test_studio_sidebar.py` like the sections' icons.
 */
export type ShootScreenKey =
  | 'resumen'
  | 'sitio'
  | 'meteo'
  | 'tramites'
  | 'equipo'
  | 'checklists'
  | 'rodando';

export interface ShootScreen {
  key: ShootScreenKey;
  path: string;
  copy: StudioShootScreenKey;
  icon: string;
  prefetch: boolean;
}

export const SHOOT_SCREENS: readonly ShootScreen[] = [
  { key: 'resumen', path: '', copy: 'summary', icon: 'shootSummary', prefetch: true },
  { key: 'sitio', path: '/sitio', copy: 'site', icon: 'shootSite', prefetch: false },
  { key: 'meteo', path: '/meteo', copy: 'sky', icon: 'shootSky', prefetch: false },
  { key: 'tramites', path: '/operaciones', copy: 'filings', icon: 'shootFilings', prefetch: true },
  { key: 'equipo', path: '/equipo', copy: 'crew', icon: 'shootCrew', prefetch: true },
  {
    key: 'checklists',
    path: '/checklists',
    copy: 'checklists',
    icon: 'shootChecklist',
    prefetch: true,
  },
  // Not prefetched since #341: the live view asks the live answer, the traffic and
  // ENAIRE's zones on render, and a hover must not spend them.
  { key: 'rodando', path: '/rodando', copy: 'onAir', icon: 'shootOnAir', prefetch: false },
];

/**
 * The shoot's pages that are a STEP inside one of its screens and not a row of
 * their own, with the row they mark. The buildings and the 3D view are part of
 * «Sitio y espacio aéreo» (the owner's list names them there); drafting a
 * filing's letter is a step of «Trámites». `test_studio_sidebar.py` checks that
 * every page under `rodajes/[id]/` is a row or one of these, and that the row
 * really links to it.
 */
export const SHOOT_STEPS: Readonly<Record<string, ShootScreenKey>> = {
  '/edificios': 'sitio',
  '/3d': 'sitio',
  '/correo': 'tramites',
};

/** The address of one screen of one shoot. */
export function shootScreenHref(shootId: string, key: ShootScreenKey): string {
  const screen = SHOOT_SCREENS.find((s) => s.key === key);
  return `/studio/rodajes/${shootId}${screen?.path ?? ''}`;
}
