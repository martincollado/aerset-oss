// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import { cva, type VariantProps } from 'class-variance-authority';
import { PanelLeftIcon } from 'lucide-react';
import { Slot } from 'radix-ui';
import * as React from 'react';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { useIsMobile } from '@/hooks/use-mobile';
import { cn } from '@/lib/utils';

/**
 * The studio's sidebar primitives (#301): shadcn's `radix-nova` sidebar — the
 * very one `apps/backoffice-web/src/components/ui/sidebar.tsx` vendors — trimmed
 * to the pieces the studio uses and ADAPTED, so it is NOT re-installable over.
 * What differs from the kit, and why:
 *
 * - **No `Button` from `@/components/ui/button`.** On this site that is
 *   Meridian's marketing pill, which mounts a WebGL canvas per button
 *   (`button-studio.tsx` tells the story); the trigger here is a plain `<button>`.
 * - **Every word comes from the caller.** The kit hard-codes «Toggle Sidebar»,
 *   «Sidebar» and «Displays the mobile sidebar.»; the studio is served in two
 *   languages, so the drawer's title and description are props and the trigger
 *   and the rail take their `aria-label` from the island.
 * - **The group label is the brand's meta register** (`text-meta`,
 *   `--muted-foreground`), not the kit's `text-sidebar-foreground/70`: an alpha on
 *   a text colour is forbidden in this repository (`test_text_contrast.py`).
 * - **The tooltip is the site's**, whose type is 16 px mono caps; the rail asks it
 *   for `text-xs` so a label beside a 32 px icon does not shout.
 * - **The cookie is `studio_sidebar`, SameSite=Lax**, not the kit's
 *   `sidebar_state`: on a laptop the panel and the studio share `localhost`, and a
 *   cookie is per host, not per port — the panel folding would fold the studio.
 * - **⌘/Ctrl + B does nothing while you type.** The studio is full of text
 *   fields; bold in a textarea must not fold the menu under the cursor.
 * - **The desktop rail is `print:hidden`**: a printed flight manual or the QR
 *   labels sheet (#281) is the page's content, not its navigation.
 *
 * The rest —the gap that pushes the content, the fixed container, the icon rail,
 * the `data-*` state— is the kit's, which is what makes the studio and the panel
 * look and behave as ONE product (chapter 063 of the panel, «La navegación del
 * estudio» in CLAUDE.md).
 */

export const SIDEBAR_COOKIE_NAME = 'studio_sidebar';
/**
 * Below this width a COMMAND POST (Rodando) paints the rail folded (ADR-058):
 * at 1194×834 an open rail took 255 px off a map that is the whole point.
 */
export const COMMAND_POST_RAIL_FOLDS_BELOW_PX = 1440;
const SIDEBAR_COOKIE_MAX_AGE = 60 * 60 * 24 * 365;
const SIDEBAR_WIDTH = '16rem';
const SIDEBAR_WIDTH_MOBILE = '18rem';
const SIDEBAR_WIDTH_ICON = '3rem';
const SIDEBAR_KEYBOARD_SHORTCUT = 'b';

type SidebarContextProps = {
  state: 'expanded' | 'collapsed';
  open: boolean;
  setOpen: (open: boolean) => void;
  openMobile: boolean;
  setOpenMobile: (open: boolean) => void;
  isMobile: boolean;
  toggleSidebar: () => void;
};

const SidebarContext = React.createContext<SidebarContextProps | null>(null);

function useSidebar() {
  const context = React.useContext(SidebarContext);
  if (!context) {
    throw new Error('useSidebar must be used within a SidebarProvider.');
  }
  return context;
}

/** Whether a key press is landing in something that takes text. */
function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return (
    target.isContentEditable ||
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement
  );
}

/**
 * Whether THIS screen folds the rail at this width. It starts `true` whenever
 * there is a threshold, on the server and in the first client render alike, so
 * the folded rail is what both paint (no hydration mismatch, and no jump at the
 * tablet width the threshold exists for); the media query then opens it on a
 * wide screen.
 */
function useFoldedHere(foldBelow: number | undefined): boolean {
  const [folded, setFolded] = React.useState(foldBelow !== undefined);
  React.useEffect(() => {
    if (foldBelow === undefined) {
      setFolded(false);
      return;
    }
    const mql = window.matchMedia(`(max-width: ${foldBelow - 1}px)`);
    const read = () => setFolded(mql.matches);
    read();
    mql.addEventListener('change', read);
    return () => mql.removeEventListener('change', read);
  }, [foldBelow]);
  return folded;
}

function SidebarProvider({
  defaultOpen = true,
  foldBelow,
  className,
  style,
  children,
  ...props
}: React.ComponentProps<'div'> & { defaultOpen?: boolean; foldBelow?: number }) {
  const isMobile = useIsMobile();
  const [openMobile, setOpenMobile] = React.useState(false);
  const [preferred, _setOpen] = React.useState(defaultOpen);
  // A command post folds the rail below `foldBelow` (ADR-058). What the person
  // does there lives in `openHere` and is forgotten on the way out: the folded
  // rail is the screen's decision, the cookie is the person's.
  const foldedHere = useFoldedHere(foldBelow);
  const [openHere, setOpenHere] = React.useState<boolean | null>(null);
  React.useEffect(() => {
    if (!foldedHere) setOpenHere(null);
  }, [foldedHere]);
  const open = foldedHere ? (openHere ?? false) : preferred;

  const setOpen = React.useCallback(
    (value: boolean | ((value: boolean) => boolean)) => {
      if (foldedHere) {
        setOpenHere((current) => (typeof value === 'function' ? value(current ?? false) : value));
        return;
      }
      _setOpen((current) => {
        const next = typeof value === 'function' ? value(current) : value;
        // Remembered per viewer, and read back by `Studio.astro` so the server
        // paints the rail at the width it is about to have: no jump on load.
        document.cookie = `${SIDEBAR_COOKIE_NAME}=${next}; path=/; max-age=${SIDEBAR_COOKIE_MAX_AGE}; SameSite=Lax`;
        return next;
      });
    },
    [foldedHere],
  );

  const toggleSidebar = React.useCallback(() => {
    return isMobile ? setOpenMobile((o) => !o) : setOpen((o) => !o);
  }, [isMobile, setOpen]);

  React.useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (
        event.key === SIDEBAR_KEYBOARD_SHORTCUT &&
        (event.metaKey || event.ctrlKey) &&
        !isTyping(event.target)
      ) {
        event.preventDefault();
        toggleSidebar();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [toggleSidebar]);

  const state = open ? 'expanded' : 'collapsed';

  const contextValue = React.useMemo<SidebarContextProps>(
    () => ({ state, open, setOpen, isMobile, openMobile, setOpenMobile, toggleSidebar }),
    [state, open, setOpen, isMobile, openMobile, toggleSidebar],
  );

  return (
    <SidebarContext.Provider value={contextValue}>
      <div
        data-slot="sidebar-wrapper"
        style={
          {
            '--sidebar-width': SIDEBAR_WIDTH,
            '--sidebar-width-icon': SIDEBAR_WIDTH_ICON,
            ...style,
          } as React.CSSProperties
        }
        className={cn('group/sidebar-wrapper flex min-h-svh w-full', className)}
        {...props}
      >
        {children}
      </div>
    </SidebarContext.Provider>
  );
}

function Sidebar({
  className,
  children,
  mobileTitle,
  mobileDescription,
  ...props
}: React.ComponentProps<'div'> & {
  /** The drawer's accessible title — Radix refuses a dialog without one. */
  mobileTitle: string;
  mobileDescription: string;
}) {
  const { isMobile, state, openMobile, setOpenMobile } = useSidebar();

  if (isMobile) {
    return (
      <Sheet open={openMobile} onOpenChange={setOpenMobile}>
        <SheetContent
          data-sidebar="sidebar"
          data-slot="sidebar"
          data-mobile="true"
          className="w-(--sidebar-width) p-0"
          style={{ '--sidebar-width': SIDEBAR_WIDTH_MOBILE } as React.CSSProperties}
          side="left"
        >
          <SheetTitle className="sr-only">{mobileTitle}</SheetTitle>
          <SheetDescription className="sr-only">{mobileDescription}</SheetDescription>
          <div className="flex h-full w-full flex-col">{children}</div>
        </SheetContent>
      </Sheet>
    );
  }

  return (
    <div
      className="group peer hidden text-sidebar-foreground md:block print:hidden"
      data-state={state}
      data-collapsible={state === 'collapsed' ? 'icon' : ''}
      data-variant="sidebar"
      data-side="left"
      data-slot="sidebar"
    >
      {/* The gap that pushes the content: the rail itself is `fixed`. */}
      <div
        data-slot="sidebar-gap"
        className="relative w-(--sidebar-width) bg-transparent transition-[width] duration-200 ease-linear group-data-[collapsible=icon]:w-(--sidebar-width-icon) motion-reduce:transition-none"
      />
      <div
        data-slot="sidebar-container"
        data-side="left"
        className={cn(
          'fixed inset-y-0 left-0 z-10 hidden h-svh w-(--sidebar-width) border-r border-sidebar-border transition-[width] duration-200 ease-linear group-data-[collapsible=icon]:w-(--sidebar-width-icon) md:flex motion-reduce:transition-none',
          className,
        )}
        {...props}
      >
        <div
          data-sidebar="sidebar"
          data-slot="sidebar-inner"
          className="flex size-full flex-col bg-sidebar"
        >
          {children}
        </div>
      </div>
    </div>
  );
}

function SidebarTrigger({ className, onClick, ...props }: React.ComponentProps<'button'>) {
  const { toggleSidebar } = useSidebar();
  return (
    <button
      type="button"
      data-sidebar="trigger"
      data-slot="sidebar-trigger"
      className={cn(
        'inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-md text-sidebar-foreground outline-hidden transition-colors hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-sidebar-ring [&_svg]:size-4',
        className,
      )}
      onClick={(event) => {
        onClick?.(event);
        toggleSidebar();
      }}
      {...props}
    >
      <PanelLeftIcon aria-hidden="true" />
    </button>
  );
}

/** The four-pixel drag edge of the kit. A gesture, never the only way to fold. */
function SidebarRail({ className, ...props }: React.ComponentProps<'button'>) {
  const { toggleSidebar } = useSidebar();
  return (
    <button
      type="button"
      data-sidebar="rail"
      data-slot="sidebar-rail"
      tabIndex={-1}
      onClick={toggleSidebar}
      className={cn(
        'absolute inset-y-0 -right-4 z-20 hidden w-4 -translate-x-1/2 cursor-w-resize transition-all ease-linear after:absolute after:inset-y-0 after:left-1/2 after:w-[2px] hover:after:bg-sidebar-border group-data-[collapsible=icon]:cursor-e-resize sm:flex',
        className,
      )}
      {...props}
    />
  );
}

function SidebarInput({ className, ...props }: React.ComponentProps<'input'>) {
  return (
    <input
      data-slot="sidebar-input"
      data-sidebar="input"
      className={cn(
        'h-8 w-full min-w-0 rounded-md border border-input bg-background px-2 text-sm text-foreground outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/50',
        className,
      )}
      {...props}
    />
  );
}

function SidebarHeader({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-slot="sidebar-header"
      data-sidebar="header"
      className={cn('flex flex-col gap-2 p-2', className)}
      {...props}
    />
  );
}

function SidebarFooter({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-slot="sidebar-footer"
      data-sidebar="footer"
      className={cn('flex flex-col gap-2 p-2', className)}
      {...props}
    />
  );
}

function SidebarSeparator({ className, ...props }: React.ComponentProps<'hr'>) {
  return (
    <hr
      data-slot="sidebar-separator"
      data-sidebar="separator"
      className={cn('mx-2 w-auto shrink-0 border-0 border-t border-sidebar-border', className)}
      {...props}
    />
  );
}

function SidebarContent({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-slot="sidebar-content"
      data-sidebar="content"
      // ADR-058: the rail's list scrolls ON PURPOSE when the window is shorter
      // than the sections (a 834 px tablet), on every screen, the command post's
      // included: it is the one region allowed to.
      data-allow-scroll="the rail's sections are longer than a short window"
      className={cn(
        // A thin scrollbar open (the rows below the fold have to look reachable)
        // and none folded: in a 3 rem rail a scrollbar's width is taken from the
        // icons, which came out clipped under it. It still scrolls either way.
        'flex min-h-0 flex-1 flex-col gap-0 overflow-auto [scrollbar-width:thin] group-data-[collapsible=icon]:overflow-x-hidden group-data-[collapsible=icon]:[scrollbar-width:none] group-data-[collapsible=icon]:[&::-webkit-scrollbar]:hidden',
        className,
      )}
      {...props}
    />
  );
}

function SidebarGroup({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-slot="sidebar-group"
      data-sidebar="group"
      className={cn('relative flex w-full min-w-0 flex-col p-2', className)}
      {...props}
    />
  );
}

function SidebarGroupLabel({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-slot="sidebar-group-label"
      data-sidebar="group-label"
      className={cn(
        'text-meta flex h-8 shrink-0 items-center rounded-md px-2 text-muted-foreground transition-[margin,opacity] duration-200 ease-linear group-data-[collapsible=icon]:-mt-8 group-data-[collapsible=icon]:opacity-0 motion-reduce:transition-none',
        className,
      )}
      {...props}
    />
  );
}

function SidebarGroupContent({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-slot="sidebar-group-content"
      data-sidebar="group-content"
      className={cn('w-full text-sm', className)}
      {...props}
    />
  );
}

function SidebarMenu({ className, ...props }: React.ComponentProps<'ul'>) {
  return (
    <ul
      data-slot="sidebar-menu"
      data-sidebar="menu"
      className={cn('flex w-full min-w-0 flex-col gap-0.5', className)}
      {...props}
    />
  );
}

function SidebarMenuItem({ className, ...props }: React.ComponentProps<'li'>) {
  return (
    <li
      data-slot="sidebar-menu-item"
      data-sidebar="menu-item"
      className={cn('group/menu-item relative', className)}
      {...props}
    />
  );
}

/**
 * A row of the rail. The CURRENT row is painted by the caller
 * (`StudioSidebar.tsx::CURRENT_ROW`), in ink: the kit's `data-active:` tint is
 * `--sidebar-accent`, which sits a hair off the rail's own surface — the same
 * invisible mark the back office measured at 1,00:1 (#277).
 */
const sidebarMenuButtonVariants = cva(
  'peer/menu-button group/menu-button flex w-full cursor-pointer items-center gap-2 overflow-hidden rounded-md p-2 text-left text-sm text-sidebar-foreground outline-hidden ring-sidebar-ring transition-[width,height,padding] group-has-data-[sidebar=menu-badge]/menu-item:pr-9 group-data-[collapsible=icon]:size-8! group-data-[collapsible=icon]:p-2! hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 active:bg-sidebar-accent disabled:pointer-events-none aria-disabled:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0 [&>span:last-child]:truncate',
  {
    variants: {
      size: {
        default: 'h-8 text-sm',
        lg: 'h-12 text-sm group-data-[collapsible=icon]:p-0!',
      },
    },
    defaultVariants: { size: 'default' },
  },
);

function SidebarMenuButton({
  asChild = false,
  isActive = false,
  size = 'default',
  tooltip,
  className,
  ...props
}: React.ComponentProps<'button'> & {
  asChild?: boolean;
  isActive?: boolean;
  tooltip?: string;
} & VariantProps<typeof sidebarMenuButtonVariants>) {
  const Comp = asChild ? Slot.Root : 'button';
  const { isMobile, state } = useSidebar();

  const button = (
    <Comp
      data-slot="sidebar-menu-button"
      data-sidebar="menu-button"
      data-size={size}
      data-active={isActive}
      className={cn(sidebarMenuButtonVariants({ size }), className)}
      {...props}
    />
  );

  if (!tooltip) return button;

  // Collapsed to icons, the tooltip is the ONLY thing saying where a row goes;
  // with the rail open it would repeat the label already on screen, so it hides.
  return (
    <Tooltip>
      <TooltipTrigger asChild>{button}</TooltipTrigger>
      <TooltipContent
        side="right"
        align="center"
        hidden={state !== 'collapsed' || isMobile}
        className="text-xs tracking-wider"
      >
        {tooltip}
      </TooltipContent>
    </Tooltip>
  );
}

function SidebarMenuBadge({ className, ...props }: React.ComponentProps<'span'>) {
  return (
    <span
      data-slot="sidebar-menu-badge"
      data-sidebar="menu-badge"
      className={cn(
        'pointer-events-none absolute top-1.5 right-1 flex h-5 min-w-5 items-center justify-center select-none group-data-[collapsible=icon]:hidden',
        className,
      )}
      {...props}
    />
  );
}

/**
 * The nested list under a row (shadcn's `SidebarMenuSub`, the shape
 * `@shadcnblocks/sidebar2` composes). Used by the studio for the screens of the
 * shoot being looked at (#338): they hang under «Rodajes» only while one is
 * open. Folded to icons it hides — there is no room for a second level in a
 * 3 rem rail — and the parent row carries the mark instead.
 */
function SidebarMenuSub({ className, ...props }: React.ComponentProps<'ul'>) {
  return (
    <ul
      data-slot="sidebar-menu-sub"
      data-sidebar="menu-sub"
      className={cn(
        'border-sidebar-border mx-3.5 flex min-w-0 translate-x-px flex-col gap-0.5 border-l px-2.5 py-0.5 group-data-[collapsible=icon]:hidden',
        className,
      )}
      {...props}
    />
  );
}

function SidebarMenuSubItem({ className, ...props }: React.ComponentProps<'li'>) {
  return (
    <li
      data-slot="sidebar-menu-sub-item"
      data-sidebar="menu-sub-item"
      className={cn('group/menu-sub-item relative', className)}
      {...props}
    />
  );
}

/** A row of the nested list. Its CURRENT mark is the caller's ink, like the rows'. */
function SidebarMenuSubButton({
  asChild = false,
  isActive = false,
  className,
  ...props
}: React.ComponentProps<'a'> & { asChild?: boolean; isActive?: boolean }) {
  const Comp = asChild ? Slot.Root : 'a';
  return (
    <Comp
      data-slot="sidebar-menu-sub-button"
      data-sidebar="menu-sub-button"
      data-active={isActive}
      className={cn(
        'text-sidebar-foreground ring-sidebar-ring hover:bg-sidebar-accent hover:text-sidebar-accent-foreground active:bg-sidebar-accent flex h-7 min-w-0 -translate-x-px items-center gap-2 overflow-hidden rounded-md px-2 text-sm outline-hidden focus-visible:ring-2 group-data-[collapsible=icon]:hidden [&>span:last-child]:truncate [&>svg]:size-3.5 [&>svg]:shrink-0',
        className,
      )}
      {...props}
    />
  );
}

export {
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
};
