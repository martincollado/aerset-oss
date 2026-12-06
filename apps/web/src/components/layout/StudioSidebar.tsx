// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  Award,
  Bell,
  Briefcase,
  CircleDot,
  Clapperboard,
  ClipboardCheck,
  CloudSun,
  Compass,
  Contact,
  FileText,
  FileWarning,
  Film,
  FolderKanban,
  GraduationCap,
  Images,
  LayoutDashboard,
  LibraryBig,
  ListChecks,
  Map as MapIcon,
  MapPin,
  MapPinned,
  Menu,
  Moon,
  Package,
  PackageCheck,
  PanelsTopLeft,
  Plane,
  Scale,
  Search,
  Send,
  Sun,
  Users,
  X,
} from 'lucide-react';
import { type ComponentType, useEffect, useMemo, useState } from 'react';
import { AersetMark } from '@/components/icons/aerset-mark';
import AccountMenu from '@/components/layout/AccountMenu';
import SelectorDeEstudio, { type EstudioElegible } from '@/components/layout/SelectorDeEstudio';
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInput,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarProvider,
  SidebarRail,
  SidebarSeparator,
  SidebarTrigger,
  useSidebar,
} from '@/components/ui/sidebar';
import { TooltipProvider } from '@/components/ui/tooltip';
import type { Locale } from '@/lib/i18n';
import type {
  AccountMenuMessages,
  StudioPickerMessages,
  StudioSidebarMessages,
} from '@/lib/i18n/messages';

/**
 * THE STUDIO'S NAVIGATION: a rail with everything in view (issue #301).
 *
 * ## Why a rail, and why the panel's
 *
 * The studio had a header with TWO rows: four groups, and under them only the
 * sections of the group you were in. The owner, 2026-09-23: «tenemos demasiados
 * niveles y menús para solo tener la superior… el mismo diseño [que el back
 * office], con más cariño aún si hace falta». The back office already paid for
 * that shape — «Copiloto», one level down, had ZERO requests in three hours of a
 * pod's life (chapter 063) — and the studio had the same hole: from Vuelos nobody
 * saw that Storyboard or Formación existed.
 *
 * So this is the panel's `AdminSidebar.tsx` for the studio, composed the same way
 * (shadcnblocks `sidebar3` — every group drawn, no drawers — plus the visible
 * trigger of `application-shell5`, the workspace switcher of `sidebar7` and the
 * profile footer of `sidebar6`), and its traps carried over on purpose:
 *
 * - **`TooltipProvider` wraps the tree.** `SidebarMenuButton` draws a Radix
 *   tooltip and this site's `ui/tooltip.tsx` does not provide for itself: without
 *   the provider the first row throws and React tears the whole island down.
 *   `test_sidebar_tooltip_provider.py` checks both apps.
 * - **The icons travel as NAMES** (`studio-nav.ts`), because props cross a
 *   `JSON.parse` and a component does not survive it; `ICONS` below resolves
 *   them and `test_studio_sidebar.py` crosses both directions. An unknown name
 *   draws nothing — collapsed, a blank row.
 * - **The current row is INK** (`CURRENT_ROW`): `--foreground` fill,
 *   `--background` letters, weight 600, and `aria-current="page"` on the link.
 *   ONE row, chosen by `studio-current.ts` from the section the screen declares.
 *   The kit's `data-active:` tint sits a hair off the rail (the panel measured
 *   1,00:1, #277), and a grey-on-grey «active» is what DESIGN.md forbids.
 * - **The brand mark stays when folded**, stacked above the toggle: the rail is
 *   3 rem and the 2 rem mark fits exactly; the two in a row did not.
 *
 * ## What the header used to carry, and where it went
 *
 * - The **studio selector** (#185): top of the rail, under the brand, and still
 *   only with two or more studios (the layout decides, on the NUMBER).
 * - **Avisos** with its counter: a row of the footer, and the bell of the
 *   phone's top bar. The counter is this island's now — see `useUnread`.
 * - **The face** (`AccountMenu`, #185/#226): the footer's last row — account,
 *   language, public site, sign out. Its rule and its cap did not move.
 * - The **theme** switch: a footer row, through the same delegated
 *   `[data-theme-toggle]` handler `Base.astro` installs once for the whole site.
 * - The **plan marks** on closed sections (#65): the plan's name in a hairline
 *   pill on the row, the whole sentence in an `sr-only` inside the link, and —
 *   folded to icons— in the tooltip.
 *
 * ## It survives navigation, and the mark moves with it
 *
 * `Studio.astro` mounts it with `transition:persist`, so the ClientRouter keeps
 * this DOM and this React root across pages — no remount, no flicker, the filter
 * and the folded state intact — and Astro hands the island the NEW page's props
 * (`swap-functions.js` copies `props` onto the persisted `<astro-island>`, and
 * `@astrojs/react` re-renders the same root). That is what moves the ink to the
 * new row and the title of the phone's top bar: no `astro:after-swap` listener
 * of our own.
 *
 * ## On a phone: a top bar and a drawer, and nothing else
 *
 * Owner's rule: on mobile, the simplest possible. The bar carries the menu
 * button, the mark, the title of where you are and the bell; the drawer is this
 * same rail, without the filter (twenty-odd rows are read, not searched, on a
 * phone). A tap on any row closes it BEFORE the router swaps the page — the
 * drawer lives in a portal under `<body>`, and the router replaces `<body>`.
 */

/**
 * The current row. `data-[active=true]` and not `data-active:` so it does not
 * depend on `shadcn/tailwind.css` staying imported, and the `hover:`/`active:`
 * are repeated so the kit's tint never paints over the ink. Same string as the
 * panel's (`AdminSidebar.tsx`), measured by `test_studio_sidebar.py` against
 * THIS site's `global.css`.
 */
const CURRENT_ROW =
  'data-[active=true]:bg-foreground data-[active=true]:text-background data-[active=true]:font-semibold data-[active=true]:hover:bg-foreground data-[active=true]:hover:text-background data-[active=true]:active:bg-foreground data-[active=true]:active:text-background';

/** The label of the group holding the current row: ink, 600 and a 2 px bar. */
const CURRENT_GROUP_LABEL =
  'text-foreground relative font-semibold before:bg-foreground before:absolute before:inset-y-2 before:left-0 before:w-0.5 before:rounded-full';

/**
 * The section that holds the open shoot (#338): weight, not ink — the ink is on
 * the shoot's screen underneath. Folded to icons the nested list is hidden, so
 * there the parent takes the ink: one mark is always visible, and only one.
 */
const PARENT_OF_CURRENT =
  'font-semibold group-data-[collapsible=icon]:bg-foreground group-data-[collapsible=icon]:text-background';

/**
 * The icons BY NAME. An unknown name draws nothing instead of throwing: a
 * missing icon is a worse label, never a blank studio.
 */
const ICONS: Record<string, ComponentType<{ className?: string }>> = {
  panel: LayoutDashboard,
  projects: FolderKanban,
  clients: Contact,
  shoots: Clapperboard,
  storyboard: PanelsTopLeft,
  portfolio: Images,
  flights: Plane,
  occurrences: FileWarning,
  equipment: Package,
  crew: Users,
  catalogue: LibraryBig,
  locations: MapPin,
  documents: FileText,
  mir: Send,
  law: Scale,
  training: GraduationCap,
  map: MapIcon,
  contributions: Award,
  fly: Compass,
  jobBoard: Briefcase,
  library: Film,
  // The screens of the open shoot (#338, `studio-nav.ts::SHOOT_SCREENS`).
  shootSummary: ClipboardCheck,
  shootSite: MapPinned,
  shootSky: CloudSun,
  shootFilings: FileText,
  shootCrew: PackageCheck,
  shootChecklist: ListChecks,
  shootOnAir: CircleDot,
};

export interface SidebarSection {
  key: string;
  href: string;
  icon: string;
  label: string;
  /** The plan mark of a closed section (#65): the plan that opens it, and the sentence. */
  gate?: { label: string; help: string };
}

/** One screen of the open shoot, a row of the nested list under «Rodajes». */
export interface ShootRow {
  key: string;
  href: string;
  icon: string;
  label: string;
  /** `false` where the page asks a third party in its render (#292's rule). */
  prefetch: boolean;
}

/**
 * The shoot being looked at (#338): its screens hang under the row `parent`
 * («Rodajes») while it is open, and the ink moves to the screen.
 */
export interface ShootNav {
  parent: string;
  /** The shoot's name, heading the nested list. */
  label: string;
  /** `aria-label` of the nested list. */
  listLabel: string;
  rows: ShootRow[];
}

export interface SidebarGroupData {
  key: string;
  label: string;
  sections: SidebarSection[];
}

interface Props {
  nav: SidebarGroupData[];
  /** The key of THE current entry (`studio-current.ts`), or `undefined`. */
  current?: string;
  /** The open shoot's screens, nested under its section (#338). */
  shoot?: ShootNav;
  /** The page's path, only so a navigation inside one section still closes the drawer. */
  here: string;
  /** What the phone's top bar says: where you are. */
  title: string;
  /** Folded or not, read from the cookie by the layout so the first paint is right. */
  defaultOpen: boolean;
  /** A command post folds the rail below this width (Rodando, ADR-058). */
  foldBelow?: number;
  copy: StudioSidebarMessages;
  productName: string;
  /** The `<nav>`'s accessible name: «Secciones del estudio». */
  navLabel: string;
  notices: {
    href: string;
    label: string;
    /** Split around the count: «Avisos: 3 sin leer». */
    unreadBefore: string;
    unreadAfter: string;
    /** The server's count on this render; `null` when it could not be read. */
    unread: number | null;
  };
  /** The studios of this account. The layout passes them only with TWO or more. */
  studios: EstudioElegible[];
  activeStudio?: string;
  pickerCopy: StudioPickerMessages;
  account: {
    name: string;
    email: string;
    plan?: string;
    copy: AccountMenuMessages;
    locale: Locale;
    canChooseLanguage: boolean;
    /** The account screen being looked at (Cuenta, Ajustes, Soporte), if any. */
    current?: string;
  };
}

/** Where the counter re-reads itself. */
const COUNT = '/studio/api/avisos';
/**
 * A minute between reads: a backlog of notices deserves no more, and the bell
 * that has just rung (`aerset:flight-import-finished`) is asked at once.
 */
const EVERY_MS = 60_000;

/**
 * THE AVISOS COUNTER KEEPS COUNTING (#257), now owned by the island that paints it.
 *
 * It used to be a `<script>` in `Studio.astro` writing into the header's DOM.
 * Inside a React island that would be two authors of one node: after a
 * navigation React re-renders from the NEW page's count and leaves alone any
 * attribute its own tree did not change — so a number written from outside could
 * survive a render that says otherwise. Here the number is state:
 *
 *   1. the server's count on every render (a new page brings a new prop);
 *   2. the bell that has just rung (`aerset:flight-import-finished`);
 *   3. a slow tick, only with the tab VISIBLE, and once on coming back to it.
 *
 * **It never paints a number it does not have**: a failed read leaves it alone,
 * and a count the server could not read (`null`) paints no badge at all — an
 * unknown backlog is not zero.
 */
function useUnread(fromServer: number | null): number | null {
  const [unread, setUnread] = useState(fromServer);
  useEffect(() => {
    if (fromServer !== null) setUnread(fromServer);
  }, [fromServer]);

  useEffect(() => {
    let asking = false;
    const count = async () => {
      if (asking || document.visibilityState !== 'visible') return;
      asking = true;
      try {
        const res = await fetch(COUNT, { headers: { Accept: 'application/json' } });
        if (!res.ok) return;
        const answer = (await res.json()) as { unread?: number };
        if (typeof answer.unread === 'number') setUnread(answer.unread);
      } catch {
        // Left exactly as it is: a number we do not have is not zero.
      } finally {
        asking = false;
      }
    };
    const onVisible = () => {
      if (document.visibilityState === 'visible') void count();
    };
    const onBell = () => void count();
    document.addEventListener('aerset:flight-import-finished', onBell);
    document.addEventListener('visibilitychange', onVisible);
    const tick = window.setInterval(() => void count(), EVERY_MS);
    return () => {
      document.removeEventListener('aerset:flight-import-finished', onBell);
      document.removeEventListener('visibilitychange', onVisible);
      window.clearInterval(tick);
    };
  }, []);

  return unread;
}

/** «Avisos: 3 sin leer», or just «Avisos». */
function noticesName(notices: Props['notices'], unread: number | null): string {
  return unread && unread > 0
    ? `${notices.unreadBefore}${unread}${notices.unreadAfter}`
    : notices.label;
}

/** The counter pill: the kit's destructive badge look, the faint `/5` fill (#200). */
function Counter({ unread }: { unread: number | null }) {
  if (!unread) return null;
  return (
    <span
      aria-hidden="true"
      className="text-meta border-destructive bg-destructive/5 text-destructive inline-flex min-w-5 items-center justify-center rounded-full border px-1.5 py-px tabular-nums"
    >
      {unread}
    </span>
  );
}

export default function StudioSidebar(props: Props) {
  // ONE counter for the rail and the phone's bar: two would ask the API twice.
  const unread = useUnread(props.notices.unread);
  return (
    <TooltipProvider>
      <SidebarProvider
        defaultOpen={props.defaultOpen}
        foldBelow={props.foldBelow}
        className="contents"
      >
        <Rail {...props} unread={unread} />
        <TopBar {...props} unread={unread} />
      </SidebarProvider>
    </TooltipProvider>
  );
}

type Painted = Props & { unread: number | null };

/** The phone's bar: menu, mark, where you are, bell. `md:hidden`. */
function TopBar({ title, copy, notices, current, unread }: Painted) {
  const { setOpenMobile } = useSidebar();
  return (
    <div className="border-border bg-background sticky top-0 z-30 flex h-14 items-center gap-2 border-b px-3 md:hidden print:hidden">
      <button
        type="button"
        onClick={() => setOpenMobile(true)}
        aria-label={copy.openMenu}
        className="text-foreground hover:bg-accent focus-visible:ring-ring inline-flex size-10 shrink-0 cursor-pointer items-center justify-center rounded-md outline-hidden focus-visible:ring-2"
      >
        <Menu aria-hidden="true" className="size-5" />
      </button>
      <a
        href="/studio"
        className="bg-primary text-primary-foreground flex size-8 shrink-0 items-center justify-center rounded-md"
      >
        {/* The Aerset mark, the one the rail wears; the bar carried the old
            LOWLEVEL initials until #341 caught them on a phone screenshot. */}
        <AersetMark aria-hidden="true" className="size-8" />
        <span className="sr-only">{copy.home}</span>
      </a>
      <p className="text-meta text-foreground min-w-0 flex-1 truncate">{title}</p>
      <a
        href={notices.href}
        aria-label={noticesName(notices, unread)}
        aria-current={current === 'notificaciones' ? 'page' : undefined}
        className={`focus-visible:ring-ring relative inline-flex h-10 shrink-0 items-center gap-1.5 rounded-md px-2 outline-hidden focus-visible:ring-2 ${
          current === 'notificaciones' ? 'bg-foreground text-background' : 'text-foreground'
        }`}
      >
        <Bell aria-hidden="true" className="size-5" />
        <Counter unread={unread} />
      </a>
    </div>
  );
}

/**
 * The open shoot's screens (#338), nested under «Rodajes»: the shoot's name,
 * then one row per screen. The current one is INK, like any row, with
 * `aria-current="page"` — the same ONE mark, one level down.
 */
function ShootScreens({
  shoot,
  current,
  leave,
}: {
  shoot: ShootNav;
  current?: string;
  leave: () => void;
}) {
  return (
    <SidebarMenuSub aria-label={shoot.listLabel} className="mt-1">
      <li className="text-meta text-muted-foreground px-2 pt-1 pb-0.5 break-words">
        {shoot.label}
      </li>
      {shoot.rows.map((r) => {
        const Icon = ICONS[r.icon];
        const isCurrent = r.key === current;
        return (
          <SidebarMenuSubItem key={r.key}>
            <SidebarMenuSubButton asChild isActive={isCurrent} className={CURRENT_ROW}>
              <a
                href={r.href}
                aria-current={isCurrent ? 'page' : undefined}
                onClick={leave}
                data-astro-prefetch={r.prefetch ? undefined : 'false'}
              >
                {Icon ? <Icon aria-hidden="true" /> : null}
                <span>{r.label}</span>
              </a>
            </SidebarMenuSubButton>
          </SidebarMenuSubItem>
        );
      })}
    </SidebarMenuSub>
  );
}

/** The rail itself: desktop, and the drawer on a phone. */
function Rail({
  nav,
  current,
  here,
  copy,
  productName,
  notices,
  studios,
  activeStudio,
  pickerCopy,
  account,
  navLabel,
  unread,
  shoot,
}: Painted) {
  const { isMobile, setOpenMobile } = useSidebar();
  const [query, setQuery] = useState('');

  // A navigation inside the same section (a shoot → its buildings) does not move
  // `current`, and the drawer must close on it too.
  useEffect(() => {
    setOpenMobile(false);
  }, [here, setOpenMobile]);

  /**
   * The current row IN VIEW. On a laptop the rail is taller than the screen, and
   * the map, the job board or Volar live in the last group: arriving there with
   * the marked row below the fold is being told where you are in a place you
   * cannot see. Only the rail's own scroller moves — never the page — and only
   * when the row is out of it.
   */
  useEffect(() => {
    if (current === undefined) return;
    const row = document.querySelector<HTMLElement>(
      '[data-slot="sidebar-inner"] [data-sidebar="content"] [aria-current="page"]',
    );
    const scroller = row?.closest<HTMLElement>('[data-sidebar="content"]');
    if (!row || !scroller) return;
    const r = row.getBoundingClientRect();
    const s = scroller.getBoundingClientRect();
    if (r.top < s.top || r.bottom > s.bottom) {
      scroller.scrollTop += r.top - s.top - (s.height - r.height) / 2;
    }
  }, [current]);

  /**
   * The tree, filtered by what was typed. A group survives if IT matches or one
   * of its rows does, and then only the matching rows are drawn — otherwise
   * typing «mir» would answer with the four rows of Cumplimiento.
   */
  const shown = useMemo(() => {
    const q = query.trim().toLocaleLowerCase();
    if (!q) return nav;
    const has = (s: string) => s.toLocaleLowerCase().includes(q);
    return nav
      .map((g) => (has(g.label) ? g : { ...g, sections: g.sections.filter((s) => has(s.label)) }))
      .filter((g) => g.sections.length > 0);
  }, [nav, query]);

  // Over the WHOLE tree and not over `shown`: filtering does not change where you are.
  // With a shoot open the current row is one of ITS screens, and the group is
  // the one holding the shoot's section.
  const currentGroup = useMemo(
    () =>
      nav.find((g) => g.sections.some((s) => s.key === current || s.key === shoot?.parent))?.key,
    [nav, current, shoot?.parent],
  );

  /** Closing the drawer BEFORE the router swaps `<body>` (see the header). */
  const leave = () => {
    if (isMobile) setOpenMobile(false);
  };

  const row = (s: SidebarSection) => {
    const Icon = ICONS[s.icon];
    const isCurrent = s.key === current;
    // The section holding the open shoot: its screens hang under it and carry
    // the ink; this row only says «you are inside me» (weight), except folded
    // to icons, where the nested list is hidden and this row is the only one
    // left to carry the mark.
    const holdsShoot = shoot != null && s.key === shoot.parent;
    return (
      <SidebarMenuItem key={s.key}>
        <SidebarMenuButton
          asChild
          isActive={isCurrent}
          tooltip={s.gate ? `${s.label} · ${s.gate.label}` : s.label}
          className={CURRENT_ROW}
        >
          <a
            href={s.href}
            aria-current={isCurrent ? 'page' : undefined}
            onClick={leave}
            className={holdsShoot ? PARENT_OF_CURRENT : undefined}
          >
            {Icon ? <Icon aria-hidden="true" /> : null}
            <span>{s.label}</span>
            {s.gate ? (
              <>
                {/* The plan that opens it, visible; the whole sentence for a
                    reader, INSIDE the link — a `title` is not announced. */}
                <span
                  aria-hidden="true"
                  className="text-meta-xs ml-auto shrink-0 rounded-full border border-current px-1.5 py-px group-data-[collapsible=icon]:hidden"
                >
                  {s.gate.label}
                </span>
                <span className="sr-only"> — {s.gate.help}</span>
              </>
            ) : null}
          </a>
        </SidebarMenuButton>
        {holdsShoot && !query.trim() ? (
          <ShootScreens shoot={shoot} current={current} leave={leave} />
        ) : null}
      </SidebarMenuItem>
    );
  };

  return (
    <Sidebar mobileTitle={copy.drawerTitle} mobileDescription={copy.drawerDescription}>
      <SidebarHeader>
        <div className="flex items-center justify-between gap-2 group-data-[collapsible=icon]:flex-col group-data-[collapsible=icon]:justify-center">
          <a
            href="/studio"
            onClick={leave}
            className="focus-visible:ring-sidebar-ring flex min-w-0 items-center gap-2 rounded-md px-1 outline-hidden focus-visible:ring-2 group-data-[collapsible=icon]:px-0"
          >
            <span
              aria-hidden="true"
              className="bg-primary text-primary-foreground flex aspect-square size-8 shrink-0 items-center justify-center rounded-md"
            >
              <AersetMark className="size-8" />
            </span>
            <span
              aria-hidden="true"
              className="grid min-w-0 flex-1 text-left leading-tight group-data-[collapsible=icon]:hidden"
            >
              <span className="truncate font-mono text-sm font-medium tracking-[0.2em]">
                AERSET
              </span>
              <span className="text-meta text-muted-foreground truncate">{productName}</span>
            </span>
            <span className="sr-only">{copy.home}</span>
          </a>
          {isMobile ? (
            <button
              type="button"
              onClick={() => setOpenMobile(false)}
              aria-label={copy.closeMenu}
              className="text-sidebar-foreground hover:bg-sidebar-accent focus-visible:ring-sidebar-ring inline-flex size-10 shrink-0 cursor-pointer items-center justify-center rounded-md outline-hidden focus-visible:ring-2"
            >
              <X aria-hidden="true" className="size-5" />
            </button>
          ) : (
            <SidebarTrigger aria-label={copy.toggle} title={copy.toggle} />
          )}
        </div>
        {studios.length > 1 && activeStudio ? (
          <SidebarMenu>
            <SidebarMenuItem>
              <SelectorDeEstudio estudios={studios} activo={activeStudio} copy={pickerCopy} />
            </SidebarMenuItem>
          </SidebarMenu>
        ) : null}
      </SidebarHeader>

      <SidebarContent>
        {/* Hidden folded (a field two and a half rem wide is a field nobody can
            type in) and on a phone (the drawer is read, not searched). */}
        {isMobile ? null : (
          <SidebarGroup className="py-0 group-data-[collapsible=icon]:hidden">
            <SidebarGroupContent className="relative">
              <label className="sr-only" htmlFor="studio-nav-search">
                {copy.searchLabel}
              </label>
              <SidebarInput
                id="studio-nav-search"
                type="search"
                placeholder={copy.searchPlaceholder}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="pl-8"
              />
              <Search
                aria-hidden="true"
                className="text-muted-foreground pointer-events-none absolute top-1/2 left-2 size-4 -translate-y-1/2"
              />
            </SidebarGroupContent>
          </SidebarGroup>
        )}

        <nav aria-label={navLabel}>
          {shown.length === 0 ? (
            // An empty list with no word reads as a broken menu.
            <p className="text-muted-foreground px-4 py-6 text-sm group-data-[collapsible=icon]:hidden">
              {copy.nothingMatches}
            </p>
          ) : null}
          {shown.map((group, i) => {
            // A group of ONE row that is its own home (Panel) is a link, not a
            // heading: a heading that heads nothing is chrome that lies.
            const single = group.sections.length === 1 && group.sections[0].key === group.key;
            return (
              <SidebarGroup
                key={group.key}
                className={
                  i > 0
                    ? 'group-data-[collapsible=icon]:border-sidebar-border group-data-[collapsible=icon]:border-t'
                    : undefined
                }
              >
                {single ? null : (
                  <SidebarGroupLabel
                    className={group.key === currentGroup ? CURRENT_GROUP_LABEL : undefined}
                  >
                    {group.label}
                  </SidebarGroupLabel>
                )}
                <SidebarGroupContent>
                  <SidebarMenu>{group.sections.map(row)}</SidebarMenu>
                </SidebarGroupContent>
              </SidebarGroup>
            );
          })}
        </nav>
      </SidebarContent>

      <SidebarSeparator />

      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              asChild
              isActive={current === 'notificaciones'}
              tooltip={noticesName(notices, unread)}
              className={CURRENT_ROW}
            >
              <a
                href={notices.href}
                onClick={leave}
                aria-label={noticesName(notices, unread)}
                aria-current={current === 'notificaciones' ? 'page' : undefined}
              >
                <Bell aria-hidden="true" />
                <span>{notices.label}</span>
              </a>
            </SidebarMenuButton>
            <SidebarMenuBadge>
              <Counter unread={unread} />
            </SidebarMenuBadge>
          </SidebarMenuItem>
          <SidebarMenuItem>
            {/* The site's ONE theme handler lives in `Base.astro`, delegated from
                `document` on `[data-theme-toggle]`; this row is one more of its
                buttons and adds no second author of the class. */}
            <SidebarMenuButton
              type="button"
              tooltip={copy.theme}
              data-theme-toggle
              aria-label={copy.theme}
            >
              <Moon aria-hidden="true" className="dark:hidden" />
              <Sun aria-hidden="true" className="hidden dark:block" />
              <span>{copy.theme}</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
          <SidebarMenuItem>
            <AccountMenu
              name={account.name}
              email={account.email}
              plan={account.plan}
              copy={account.copy}
              locale={account.locale}
              canChooseLanguage={account.canChooseLanguage}
              current={account.current}
              currentRowClass={CURRENT_ROW}
            />
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>

      <SidebarRail aria-label={copy.toggle} title={copy.toggle} />
    </Sidebar>
  );
}
