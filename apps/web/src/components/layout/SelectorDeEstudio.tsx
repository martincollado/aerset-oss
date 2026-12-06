// SPDX-License-Identifier: AGPL-3.0-or-later
import { ChevronsUpDown } from 'lucide-react';
import { useRef } from 'react';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { SidebarMenuButton, useSidebar } from '@/components/ui/sidebar';
import type { StudioPickerMessages } from '@/lib/i18n/messages';

/**
 * Which studio you are in, and how to switch (issue #185).
 *
 * ## Why it is in the header and not in Ajustes
 *
 * The issue asks for it in those words —«un selector VISIBLE, no escondido en
 * ajustes»— and the reason is what makes it blocking: whoever belongs to two
 * studios needs to know which one they are in **before** looking at anything,
 * because everything underneath (the shoots, the documents, the plan, the
 * paperwork it takes to fly) belongs to one or the other. A selector you have to
 * navigate to arrives late by definition.
 *
 * It goes at the top of the sidebar, under the brand, and not inside the account menu. Two
 * reasons: the account menu has a cap written IN THE TYPE —three groups of at
 * most two (`AccountMenu.tsx`)— and this is not an entry, it is the label of
 * where you are; and the question it answers is not «quién soy» but «dónde
 * estoy», which in any console is read top left, beside the mark.
 *
 * ## With ONE organisation nothing is painted
 *
 * The layout decides that, because it is the one holding the list. A dropdown
 * with a single item is noise in the header of every screen of the product, and
 * today that is practically everybody. The consequence has to be said: while
 * there is only one studio, this header looks exactly the same as before.
 *
 * ## Switching is a POST, and that is why there is a form in here
 *
 * Same rule as signing out and as accepting an invitation: a GET is fired on its
 * own by any link scanner, and here that means changing somebody's studio while
 * they work. The form is EMPTY except for the hidden field and it is submitted
 * with `requestSubmit()` from `onSelect`, which is what makes mouse and keyboard
 * both work without submitting twice — the bug already measured in `AccountMenu`
 * with a `<button type="submit">` inside the item.
 *
 * `data-astro-reload` is NOT decoration: switching studio changes the whole
 * header —the plan, the counters, the section marks— and the session cookie. A
 * client transition would leave half the screen talking about the previous one.
 *
 * ## The active one is marked by INK and BACKGROUND, never by colour
 *
 * It is the decision of the shoot's dot on the map and the assistant's thumb,
 * for the same reason: in this system `destructive` means «esto está mal» and
 * `ok` is operational state, so a third colour would invent a third meaning. And
 * `aria-current` says it for whoever sees neither of the two.
 */

export interface EstudioElegible {
  id: string;
  name: string;
  /** The role IN THAT studio: owner of one and team member of another. */
  role: string;
}

interface Props {
  estudios: EstudioElegible[];
  /** The id of the active studio. Always one of the above. */
  activo: string;
  /**
   * The selector's words in the account's language (issue #226).
   *
   * A slice handed down by `Studio.astro`, and the roles come with it: an
   * island that imported the catalogue would drag `es.ts` and `en.ts` into the
   * client bundle, and property lookups do not tree-shake.
   */
  copy: StudioPickerMessages;
}

/** Two letters for the folded rail: the first of the first two words. */
function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const letters = words.length > 1 ? words[0][0] + words[1][0] : (words[0] ?? '—').slice(0, 2);
  // The caps are `text-meta`'s, i.e. CSS (DESIGN.md: «la versal va en el CSS»).
  return letters;
}

export default function SelectorDeEstudio({ estudios, activo, copy }: Props) {
  /**
   * The role IN that studio, worded. The same three words as the invite
   * dropdown for `member` and `admin` — and one more, `owner`, which cannot be
   * invited and therefore is not in `invitaciones.ts`.
   *
   * An unknown role falls back to the raw value: the API answers what Better
   * Auth stored, and a fourth role invented there has to be visible rather than
   * blank. Same rule as before this was translated.
   */
  const papel = (role: string) => (copy.roles as Record<string, string>)[role] ?? role;
  const formulario = useRef<HTMLFormElement>(null);
  const campo = useRef<HTMLInputElement>(null);
  const actual = estudios.find((e) => e.id === activo);
  const { state, isMobile } = useSidebar();

  return (
    <>
      <DropdownMenu>
        {/* The top of the sidebar since #301, right under the brand: «dónde
            estoy» is still read top left. Collapsed to icons it keeps a square
            with the studio's initials and its name in the tooltip — somebody in
            two studios must not lose that answer by folding the menu. */}
        <DropdownMenuTrigger asChild>
          <SidebarMenuButton
            size="lg"
            tooltip={actual?.name ?? '—'}
            aria-label={`${copy.triggerBefore}${actual?.name ?? '—'}${copy.triggerAfter}`}
            className="border border-sidebar-border"
          >
            <span
              aria-hidden="true"
              className="text-meta flex size-8 shrink-0 items-center justify-center rounded-md bg-sidebar-accent text-sidebar-foreground"
            >
              {initials(actual?.name ?? '—')}
            </span>
            <span className="grid min-w-0 flex-1 text-left leading-tight">
              <span className="truncate text-sm">{actual?.name ?? '—'}</span>
              <span className="text-meta truncate">{actual ? papel(actual.role) : ''}</span>
            </span>
            <ChevronsUpDown aria-hidden="true" className="ml-auto size-4" />
          </SidebarMenuButton>
        </DropdownMenuTrigger>

        <DropdownMenuContent
          side={state === 'collapsed' && !isMobile ? 'right' : 'bottom'}
          align="start"
          className="min-w-60"
        >
          <DropdownMenuLabel
            aria-hidden="true"
            className="text-meta px-2.5 pt-1 pb-1.5 text-muted-foreground"
          >
            {copy.heading}
          </DropdownMenuLabel>
          <DropdownMenuGroup aria-label={copy.heading}>
            {estudios.map((estudio) => {
              const esElActivo = estudio.id === activo;
              return (
                <DropdownMenuItem
                  key={estudio.id}
                  aria-current={esElActivo ? 'true' : undefined}
                  className={esElActivo ? 'bg-accent text-foreground' : ''}
                  onSelect={(event) => {
                    event.preventDefault();
                    // Pressing the one already active sends nothing: a round
                    // trip to the server and a whole reload to end up where you
                    // already were reads as the screen doing something odd.
                    if (esElActivo) return;
                    if (!campo.current || !formulario.current) return;
                    campo.current.value = estudio.id;
                    formulario.current.requestSubmit();
                  }}
                >
                  <span className="truncate">{estudio.name}</span>
                  <span className="text-meta-xs ml-auto shrink-0 pl-3 text-muted-foreground">
                    {papel(estudio.role)}
                  </span>
                </DropdownMenuItem>
              );
            })}
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>

      {/* Outside the menu on purpose: Radix unmounts the content on closing,
          and a form that disappears in the same gesture that submits it submits
          nothing. */}
      <form
        ref={formulario}
        method="POST"
        action="/studio/api/organizacion"
        className="hidden"
        data-astro-reload
      >
        <input ref={campo} type="hidden" name="organizacion" defaultValue="" />
      </form>
    </>
  );
}
