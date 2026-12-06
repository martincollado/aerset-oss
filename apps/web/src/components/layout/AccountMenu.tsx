// SPDX-License-Identifier: AGPL-3.0-or-later
import { Check, ChevronsUpDown, ExternalLink } from 'lucide-react';
import { Fragment, useRef } from 'react';
import { avatarDataUri } from '@/components/spots/avatar';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { SidebarMenuButton, useSidebar } from '@/components/ui/sidebar';
import { DRAFT_LOCALES, LOCALE_NAMES, LOCALES, type Locale } from '@/lib/i18n';
import type { AccountMenuMessages } from '@/lib/i18n/messages';

/**
 * Everything about the person, behind their face.
 *
 * The header row had grown to six loose texts —email, public site, notices,
 * profile, account, settings, sign out— and at that size it stops being
 * navigation and becomes a list. What belongs to the person folds away here and
 * the row keeps the only things that need to be ALWAYS visible: the notices,
 * because they carry a count of the unread, and the theme.
 *
 * **Since #301 the face is the sidebar's last row** (`StudioSidebar.tsx`), with
 * Avisos and the theme as the rows above it; the trigger is a `SidebarMenuButton`
 * and it takes the rail's ink when Cuenta, Ajustes or Soporte is the open page.
 * The menu itself —its entries, its rule, its caps— did not move.
 *
 * ## One single island, and why
 *
 * Radix passes its state through React context, and context does NOT cross the
 * Astro→React boundary: composing the trigger in `.astro` and the content here
 * blows up at run time. That is why the whole menu —trigger, content and items—
 * lives in this single `.tsx` and the layout only mounts it.
 *
 * ## Signing out is still a POST
 *
 * The form goes INSIDE the menu item and is not turned into a link, because with
 * a GET any `<img>` from another site would end the session of whoever visited
 * it. `onSelect` fires the submission so that both the click and the keyboard
 * work, which is how an open menu is used with `Tab`.
 */

interface Props {
  name: string;
  email: string;
  /**
   * The name of the contracted plan («Free», «Pro»). Nothing is painted without.
   *
   * It is not a menu entry and so it does not touch the type's cap: it goes in
   * the header's label, with the name and the email, because it answers the same
   * question they do —who am I here— and because right underneath is Ajustes,
   * which is where the counters are seen and the plan is changed. Knowing the
   * plan without going to look for it is half of issue #65.
   *
   * `undefined` when it could not be read: it keeps quiet. Writing «Free» by
   * default would tell an Expert they are on the bare minimum.
   */
  plan?: string;
  /**
   * The menu's words in the account's language (issue #226).
   *
   * A slice handed down by `Studio.astro`, never an import: see the note above
   * `GRUPOS` for what an island importing the catalogue costs the browser.
   */
  copy: AccountMenuMessages;
  /**
   * The language this account is being served in (wave 81), so the switch below
   * can mark it. From `session.locale` — the row of migration 0096 — and never
   * from the address: `/studio` carries no locale prefix and must not.
   */
  locale: Locale;
  /**
   * Whether a language can actually be WRITTEN from here.
   *
   * `false` with `DEV_AUTH_BYPASS`, which synthesises a session and has no `user`
   * row behind it: `/studio/cuenta` skips its whole POST handler there, so the
   * options would land somebody on a settings page having changed nothing. Same
   * decision that screen's own `<select>` already takes, said in one line.
   */
  canChooseLanguage?: boolean;
  /**
   * The address of the open page when it is one of the ones in here (Cuenta,
   * Ajustes, Soporte), or `undefined`. It marks the face in ink —it is the
   * sidebar's current row for those three screens, since the entry itself is
   * behind a click— and the entry inside with `aria-current="page"`.
   */
  current?: string;
  /**
   * The ink of the sidebar's current row, owned by `StudioSidebar.tsx` so the
   * face and the rows cannot be marked two different ways.
   */
  currentRowClass: string;
}

/**
 * A menu destination. **It has no field for a hint, and that absence is rule
 * number 3 written into the type**: if an entry needs a subtitle so as not to be
 * confused with the one beside it, what is wrong is its name.
 */
interface Entrada {
  href: string;
  /** What the catalogue calls it. The wording is not written here. */
  key: keyof AccountMenuMessages['entries'];
}

/** At most two per group. The cap lives in the type, not in good intentions. */
type HastaDos<T> = readonly [T] | readonly [T, T];

interface Grupo {
  /** Which group heading answers for it. `null` in the footer, which has none. */
  readonly rotulo: keyof AccountMenuMessages['groups'] | null;
  readonly entradas: HastaDos<Entrada>;
}

/**
 * ## The entry rule — what may live in this menu (2026-08-11)
 *
 * This menu reached six destinations, and not because none of them made sense:
 * because there was NOTHING written saying what could come in, and in a menu
 * with no rule there is always room for one more. The rule is here, in the file
 * where the entry is added, and not in a document nobody opens at that moment.
 *
 * A new entry answers yes to the THREE questions, or it does not come in:
 *
 * 1. **Is it about YOU and about your dealings with Aerset** —who you are,
 *    how you get in, what you have contracted, how you talk to us when something
 *    fails— **and not about the work you do with the tool?** A shoot, a document
 *    or a filing are work: their place is a group of the sidebar.
 * 2. **Is it opened by exception?** When configuring, when changing plan, when
 *    something goes wrong. What is opened IN THE MIDDLE of an operation is a
 *    tool, and a tool is kept beside what is being done, not in the account
 *    drawer. That is what was happening to the MIR (below).
 * 3. **Is it told apart from the one beside it by its NAME**, without reading
 *    anything else? See `Entrada`: there is nowhere here to put a hint.
 *
 * And three caps, which are what makes the rule not depend on remembering:
 *
 * - **Three groups, not one more, and two entries per group.** It is in the type
 *   (`readonly [Grupo, Grupo, Grupo]` + `HastaDos`), so the seventh entry does
 *   not compile and somebody has to decide what leaves — checked by breaking it:
 *   `pnpm run check` answers «Source has 3 element(s) but target allows only
 *   2». A destination that does not fit in «tú», «tu organización» or the footer
 *   is not of this menu.
 * - **The footer is closed at two**: the shortcut to the public site and signing
 *   out. It is not a group to keep dropping things into.
 * - **Taking something out of here is NOT pushing it into the sidebar as a new
 *   group.** What leaves here goes INSIDE one of the groups of `studio-nav.ts`
 *   (#301), or it does not leave.
 *
 * ### What moved when the rule was written, and why
 *
 * - **The MIR went to Cumplimiento** (Documentos · MIR · Normativa · Formación).
 *   Its comment said it was here because buried in Ajustes nobody found it, and
 *   that is still true: what changes is the place it was rescued to.
 *   Communicating an operation to the Ministry is a filing, not an account
 *   preference, and it fails question 2 —it is opened in the middle of the
 *   operation—. It does not add a fifth group to the row: it goes inside one of
 *   the four, next to the other papers.
 * - **«Tu perfil» and «Tu cuenta» are now named by what they do.** «Cómo
 *   firmas» is the title of the section it leads to, and «Cuenta y acceso» says
 *   what is inside. They are told apart with no hint, which was the root problem.
 * - **Soporte stays**, and it is still below everything that gets configured, for
 *   the same reason written when it came in: it is where you go when the rest has
 *   not worked out. It passes the three questions —it is your dealings with us,
 *   it opens when something goes wrong, and its name resembles no other.
 *
 * The group labels do the work the six hints did, and answer along the way the
 * question that drags this whole area and that `/studio/cuenta` also answers
 * with cards: **is this mine or my organisation's?**
 */
/**
 * The three groups, by ADDRESS and by KEY (issue #226).
 *
 * The wording moved to the message catalogue and the structure stayed here,
 * which is the same split `lib/constants.ts` already made for the marketing
 * navbar: an `href` is the same in every language and a label is not. What did
 * NOT move is the cap this table exists to hold — three groups, two entries
 * each, in the type — so the seventh entry still fails to compile.
 *
 * The words arrive as a PROPERTY and this file imports the catalogue's TYPE
 * only. That is not tidiness: an island that imports the catalogue drags
 * `es.ts` and `en.ts` into the client bundle, marketing page copy included,
 * and property lookups do not tree-shake.
 */
const GRUPOS = [
  {
    rotulo: 'you',
    entradas: [
      // The account first and not the profile: besides your name and your
      // access, that page carries the index of «dónde está cada cosa», so it is
      // where to send somebody who does not know which of the two they want.
      { href: '/studio/cuenta', key: 'account' },
      // It leads to `/studio/spots#perfil`, whose section is titled exactly so.
      // The name does NOT say «comunidad»: Comunidad is the map and has its own
      // entry in the row, and promising the same here would send to two places
      // with the same promise. This answers «cómo me ven los demás».
      { href: '/studio/perfil', key: 'profile' },
    ],
  },
  {
    // A group of one, and on purpose: the boundary is what is being said.
    // Ajustes is plan, billing, members and public site — the organisation's,
    // not the person's. With the label in front it no longer needs its old hint.
    rotulo: 'organisation',
    entradas: [{ href: '/studio/ajustes', key: 'settings' }],
  },
  {
    // The footer carries no label: the end of a menu is understood without
    // being explained, and a label over «Salir» would weigh more than the exit.
    rotulo: null,
    entradas: [{ href: '/studio/soporte', key: 'support' }],
  },
] as const satisfies readonly [Grupo, Grupo, Grupo];

export default function AccountMenu({
  name,
  email,
  plan,
  copy,
  locale,
  canChooseLanguage = true,
  current,
  currentRowClass,
}: Props) {
  const { state, isMobile } = useSidebar();
  const salir = useRef<HTMLFormElement>(null);
  /**
   * One hidden form per language, submitted by the item that names it.
   *
   * **The form POSTs to `/studio/cuenta` and this menu writes nothing itself**,
   * which is the whole design of it: that page's `intent=idioma` handler is the one
   * caller of `rememberLocale`, the single writer of `user."preferredLanguage"`. A
   * write of its own here would be the second writer `test_account_language_web.py`
   * forbids, and the two would drift with **no error anywhere** — the only symptom
   * of the wrong answer being a mail in the wrong language.
   *
   * It is the same shape signing out already uses, and for the same two reasons:
   * `onSelect` fires the submission so mouse and keyboard both work, and the form
   * is empty of buttons so it cannot be submitted twice.
   */
  const idiomas = useRef<Record<string, HTMLFormElement | null>>({});

  return (
    <DropdownMenu>
      {/* THE FACE IS THE SIDEBAR'S FOOTER ROW since #301: avatar, name and plan,
          and collapsed to the icon rail only the avatar is left, with the name
          in its tooltip. It is still the ONE door to everything about the person
          — the rule and the cap below did not move an inch; what moved is where
          the door stands. */}
      <DropdownMenuTrigger asChild>
        <SidebarMenuButton
          size="lg"
          isActive={current !== undefined}
          tooltip={name || email}
          aria-label={copy.trigger}
          className={currentRowClass}
        >
          <img
            src={avatarDataUri(email, name)}
            alt=""
            width="32"
            height="32"
            className="size-8 shrink-0 rounded-md"
          />
          <span className="grid min-w-0 flex-1 text-left leading-tight">
            <span className="truncate text-sm">{name || email}</span>
            {/* The plan answers «en qué plan estoy» from any screen, right above
                Ajustes, which is where the counters are. With no readable plan
                it keeps quiet: guessing «Free» would tell an Expert they are tight. */}
            <span className="text-meta truncate">
              {plan ? `${copy.planPrefix} ${plan}` : email}
            </span>
          </span>
          <ChevronsUpDown aria-hidden="true" className="ml-auto size-4" />
        </SidebarMenuButton>
      </DropdownMenuTrigger>

      {/* Beside the rail when it is folded to icons (upwards it would cover the
          rows it has to sit next to), and upwards otherwise, as the panel does. */}
      <DropdownMenuContent
        side={state === 'collapsed' && !isMobile ? 'right' : 'top'}
        align={state === 'collapsed' && !isMobile ? 'end' : 'start'}
        className="min-w-60"
      >
        {/* Who you are, right at the top: with several Google accounts open
            —normal for anybody working— knowing which one you are in is the
            first question an account menu answers. */}
        <DropdownMenuLabel className="flex flex-col gap-0.5">
          <span className="truncate text-foreground">{name}</span>
          <span className="truncate text-xs font-normal text-muted-foreground">{email}</span>
          {/* The plan, in the brand's mono register and with no pill: it is a
              piece of the header, not a state claiming attention. */}
          {plan && (
            <span className="text-meta mt-1 text-muted-foreground">
              {copy.planPrefix} {plan}
            </span>
          )}
        </DropdownMenuLabel>

        {/* ── THE LANGUAGE, TWO LINES AND A LIST (wave 81) ──────────────────
            It is in this menu because it is about YOU — the first of the three
            questions the rule above asks — and it does not touch the cap of three
            groups of two, because that cap is about DESTINATIONS. This is a
            setting acted on IN PLACE, like the plan line at the top and like
            signing out, which is also a form and not a link.

            **The second line is not decoration.** A language control in a chrome
            menu reads as a toggle for the page being looked at, and this one is
            not: it writes the account, so the studio, the notices and the mails
            all move, for good. The hint is where that is said.

            The full screen stays at `/studio/cuenta` §04, which is the only place
            that can hold what is translated TODAY said whole — a list of two
            languages cannot carry that paragraph, and a switch that changes half a
            product without saying so is worse than no switch. */}
        <DropdownMenuSeparator />
        <DropdownMenuGroup aria-label={copy.language.label}>
          <DropdownMenuLabel
            aria-hidden="true"
            className="text-meta px-2.5 pt-1 pb-1.5 text-muted-foreground"
          >
            {copy.language.label}
            <span className="block normal-case tracking-normal">
              {canChooseLanguage ? copy.language.hint : copy.language.bypassHint}
            </span>
          </DropdownMenuLabel>
          {LOCALES.map((code) => {
            const current = code === locale;
            return (
              <DropdownMenuItem
                key={code}
                // The one being served is INERT and checked. Submitting it would
                // be a write that records what the row already says and would
                // walk somebody to `/studio/cuenta` for pressing the language
                // they are already reading. Recording «this one» deliberately is
                // what the offer band's own dismiss is for.
                disabled={current || !canChooseLanguage}
                aria-checked={current}
                onSelect={(event) => {
                  event.preventDefault();
                  idiomas.current[code]?.requestSubmit();
                }}
              >
                {/* The endonym, never translated: whoever is looking for their
                    language is by definition whoever cannot read the current one.
                    It comes from `lib/i18n`, which imports nothing, so this island
                    still does not drag the catalogue into the browser. */}
                {LOCALE_NAMES[code]}
                {DRAFT_LOCALES.includes(code) ? copy.language.draftMark : ''}
                {current && <Check aria-hidden="true" className="ml-auto size-3.5 shrink-0" />}
                {/* `data-astro-reload`: the whole document's language changes, so
                    the ClientRouter may not swap the body and leave the `<html
                    lang>` and the old chrome behind — and without it the router
                    eats the PRG redirect, which is the trap of #101 that
                    `/studio/cuenta` already writes down. */}
                <form
                  ref={(node) => {
                    idiomas.current[code] = node;
                  }}
                  method="POST"
                  action="/studio/cuenta"
                  data-astro-reload
                  className="hidden"
                >
                  <input type="hidden" name="intent" value="idioma" />
                  <input type="hidden" name="locale" value={code} />
                </form>
              </DropdownMenuItem>
            );
          })}
        </DropdownMenuGroup>

        {GRUPOS.map((grupo) => (
          <Fragment key={grupo.entradas[0].href}>
            <DropdownMenuSeparator />
            {/* The label is visible and the accessible name is carried by the
                group: announced ONCE on entering it, not again as loose text. */}
            <DropdownMenuGroup aria-label={grupo.rotulo ? copy.groups[grupo.rotulo] : undefined}>
              {grupo.rotulo && (
                <DropdownMenuLabel
                  aria-hidden="true"
                  className="text-meta px-2.5 pt-1 pb-1.5 text-muted-foreground"
                >
                  {copy.groups[grupo.rotulo]}
                </DropdownMenuLabel>
              )}
              {grupo.entradas.map((entrada) => (
                <DropdownMenuItem key={entrada.href} asChild>
                  <a
                    href={entrada.href}
                    aria-current={entrada.href === current ? 'page' : undefined}
                    className={
                      entrada.href === current ? 'font-semibold text-foreground' : undefined
                    }
                  >
                    {copy.entries[entrada.key]}
                    {entrada.href === current && (
                      <Check aria-hidden="true" className="ml-auto size-3.5 shrink-0" />
                    )}
                  </a>
                </DropdownMenuItem>
              ))}
            </DropdownMenuGroup>
          </Fragment>
        ))}

        {/* The shortcut to the public site, and NOTHING MORE than a shortcut.
            (No separator: it belongs to the same group as Soporte and Salir.)

            There were three attempts here and all three answered the wrong
            question. First it was «Ver el sitio público» in
            `text-muted-foreground`; then its weight was raised to match the
            rest; and since it still did not stand out it ended up a
            `.btn-primary`, an element with a FILL. Each step made it more
            visible, and the last managed it: it called louder than signing out.

            The right question was not «how do I make it stand out» but «how
            much weight does it deserve», and the answer is little: it is a door
            to another site, not what this menu is for. So it is an ordinary row
            again — the same type as Soporte or Salir — and what makes it
            findable is its place (the footer, by the other exits) and the arrow,
            not the colour. The arrow already says it opens outside; «se abre en
            una pestaña nueva» is redundant. `target`/`rel` stay.

            A whole fight disappears along the way: `.btn-primary` inside a menu
            item forced overriding Radix's `focus:bg-accent` and marking focus
            with a ring on the INSIDE, because the outer one was clipped by the
            dropdown's `overflow-hidden`. An ordinary row is highlighted with the
            same `focus:bg-accent` as all the others and there is nothing to
            override. */}
        <DropdownMenuItem asChild>
          <a href="/" target="_blank" rel="noopener noreferrer">
            {copy.entries.publicSite}
            <ExternalLink
              aria-hidden="true"
              className="ml-auto size-3.5 shrink-0 text-muted-foreground"
            />
          </a>
        </DropdownMenuItem>

        {/* The submission comes from ONE single place. With a <button
            type="submit"> inside the item it was submitted twice —once by
            Radix's `onSelect` and once by the button—, and both POSTs to
            `/salir` were seen in the network log. With the empty form and
            `requestSubmit()`, mouse and keyboard both come through here once. */}
        <DropdownMenuItem
          onSelect={(event) => {
            event.preventDefault();
            salir.current?.requestSubmit();
          }}
        >
          {copy.entries.signOut}
          <form ref={salir} method="POST" action="/salir" className="hidden" />
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
