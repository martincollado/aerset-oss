// SPDX-License-Identifier: AGPL-3.0-or-later
import { ChevronDownIcon } from 'lucide-react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { cn } from '@/lib/utils';

/**
 * The studio's dropdown, built with the kit's pieces (`ui/popover` +
 * `ui/command`) instead of with a `<select>`.
 *
 * ## Why it is ONE component and not an assembly from the `.astro`
 *
 * `Popover` and `Command` are Radix/cmdk compounds: they talk through React
 * context, and that context does NOT cross the Astro→React boundary. Passing
 * them their children from an `.astro` gives no compile error: it blows up at
 * run time, already in the browser. That is why the combobox is composed whole
 * here and the page only passes it flat, serialisable data (`options`).
 *
 * ## Why there is an `<input type="hidden">`
 *
 * The studio's mutations are HTML forms POSTing to their own page (the PRG
 * pattern). A component that only kept the value in React state would send the
 * field EMPTY and without saying anything: the page would answer 200 and the
 * data would be lost. The hidden input is what travels in the submission, and
 * the component keeps it in sync.
 *
 * That hidden input is also the point of contact with the page's JavaScript, in
 * both directions:
 *
 *   · **Outwards** — on choosing, `input` and `change` are fired with
 *     `bubbles: true`, so an ordinary listener finds out just as it used to find
 *     out from a `<select>`.
 *   · **Inwards** — writing `.value` on it from outside would change what is
 *     submitted but not what is read on the button, which is exactly the
 *     invisible bug this component exists to avoid. For that it listens to a
 *     `CustomEvent('combobox:set', { detail: { value } })` on itself and
 *     repaints. When it is given an `id`, the hidden input ends up as
 *     `id="<id>-value"` so it can be reached.
 *
 * ## Accessible name
 *
 * The name of a `<button>` comes from its CONTENT, not from a `<label for>`
 * (HTML-AAM). An `aria-label` with the field's label would hide the value. The
 * way out is `aria-labelledby="<label> <button>"`, which reads both things:
 * «Categoría, Dron FPV, cuadro combinado». That is why the page has to put an
 * `id` on its `<label>` and pass it in `labelId`.
 */

export interface ComboboxOption {
  value: string;
  label: string;
  /** Secondary text on the right: weight, class, specs. */
  hint?: string;
  /** Group heading. The order the options arrive in is respected. */
  group?: string;
  /** Text that counts when filtering without ever being painted. */
  keywords?: string;
}

interface Props {
  /** Options, already flat and in their final order. */
  options: ComboboxOption[];
  /**
   * The field's `name` in the POST. Without it nothing is submitted, which is
   * what an auxiliary control like the catalogue search wants.
   */
  name?: string;
  /**
   * Initial value. If it is not passed, the FIRST option is taken, just like a
   * `<select>` with no `selected`: otherwise a required field would go empty.
   */
  value?: string;
  /** The button's `id`, for the `<label>`'s `for`. */
  id?: string;
  /** The `<label>`'s `id`, to compose the accessible name. */
  labelId?: string;
  /** What is read when the chosen value is not in the list (or is empty). */
  placeholder?: string;
  /** Search box. Only where the list is a catalogue, not an enumeration. */
  searchable?: boolean;
  searchPlaceholder?: string;
  emptyText?: string;
  className?: string;
}

/**
 * cmdk treats an option's value as its identity, and with the empty string
 * («Sin anotar», «Equipo suelto») it stops recognising it as selected: its
 * checks are of truthiness, not of equality. It is replaced by a sentinel
 * indoors and the empty string is given back on the way out.
 */
const EMPTY = '__vacio__';
const toKey = (value: string) => (value === '' ? EMPTY : value);
const fromKey = (key: string) => (key === EMPTY ? '' : key);

/**
 * Without accents and in lower case: whoever searches «optica» or «bateria»
 * expects to find them. cmdk's default filter is fuzzy over the `value`, which
 * here is a uuid — searching «3» would hit half the catalogue.
 */
const fold = (text: string) =>
  text
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '')
    .toLowerCase();

export default function Combobox({
  options,
  name,
  value: initialValue,
  id,
  labelId,
  placeholder = 'Elegir…',
  searchable = false,
  searchPlaceholder = 'Buscar…',
  emptyText = 'Nada coincide',
  className,
}: Props) {
  const [value, setValue] = useState(initialValue ?? options[0]?.value ?? '');
  const [open, setOpen] = useState(false);
  // Highlighted option. On opening it lands on the already chosen one, like a
  // native `<select>`: always starting on the first one forces you to walk the
  // whole list to get back to where you already were.
  const [active, setActive] = useState(() => toKey(initialValue ?? options[0]?.value ?? ''));
  const hidden = useRef<HTMLInputElement>(null);
  const reactId = useId();
  const rootId = `${id ?? reactId}-cmdk`;
  const triggerId = id ?? `${reactId}-trigger`;
  // The accessible name is composed with the field's label PLUS the chosen
  // value: «Categoría, Dron FPV». It points at the value's `<span>` and not at
  // the button itself because a self-reference in `aria-labelledby` is not
  // resolved the same way by every browser, and what is lost there is the value.
  const valueId = `${triggerId}-etiqueta`;

  const selected = options.find((option) => option.value === value);

  // The groups are built by walking, not by grouping: that way the order of the
  // options —which the page has already decided— is the order of the list.
  const groups = useMemo(() => {
    const out: { label: string | null; items: ComboboxOption[] }[] = [];
    for (const option of options) {
      const group = option.group ?? null;
      const last = out.at(-1);
      if (last && last.label === group) last.items.push(option);
      else out.push({ label: group, items: [option] });
    }
    return out;
  }, [options]);

  useEffect(() => {
    const node = hidden.current;
    if (!node) return;
    const onSet = (event: Event) => {
      const next = (event as CustomEvent<{ value?: string }>).detail?.value ?? '';
      setValue(next);
      setActive(toKey(next));
    };
    node.addEventListener('combobox:set', onSet);
    return () => node.removeEventListener('combobox:set', onSet);
  }, []);

  function choose(key: string) {
    const next = fromKey(key);
    setValue(next);
    setActive(key);
    setOpen(false);
    const node = hidden.current;
    if (!node) return;
    // The value is written by hand on the node BEFORE notifying: React repaints
    // later, and whoever listens to `change` would still read the previous value.
    // Notifying happens only on the user's choices — doing it when the value
    // arrives from outside too would close the loop with whoever just wrote it.
    node.value = next;
    node.dispatchEvent(new Event('input', { bubbles: true }));
    node.dispatchEvent(new Event('change', { bubbles: true }));
  }

  return (
    <>
      <input
        type="hidden"
        data-combobox
        id={id ? `${id}-value` : undefined}
        name={name}
        value={value}
        ref={hidden}
      />
      <Popover
        open={open}
        onOpenChange={(next) => {
          if (next) setActive(toKey(value));
          setOpen(next);
        }}
      >
        <PopoverTrigger asChild>
          <button
            type="button"
            id={triggerId}
            role="combobox"
            aria-haspopup="listbox"
            aria-expanded={open}
            aria-labelledby={labelId ? `${labelId} ${valueId}` : undefined}
            className={cn(
              // The same measurements as an `<input>` of `global.css` (9px/12px,
              // 1rem, the system radius): in a column of fields, a control that
              // does not measure the same reads as another kind of thing.
              'flex w-full cursor-pointer items-center justify-between gap-2 rounded-md border border-input bg-transparent px-3 py-[9px] text-left text-base text-foreground outline-none',
              'focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/25',
              'data-[state=open]:border-ring',
              // 44px tall on touch screens, the same rule as `.btn-row`.
              '[@media(pointer:coarse)]:min-h-11',
              className,
            )}
          >
            <span id={valueId} className={cn('truncate', !selected && 'text-muted-foreground')}>
              {selected ? selected.label : placeholder}
            </span>
            <ChevronDownIcon className="size-3 shrink-0 text-muted-foreground" />
          </button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          sideOffset={4}
          // The width of the field, not the 72 of the generic popover: a
          // dropdown narrower than its own button reads as another control
          // that has appeared on top.
          className="w-(--radix-popover-trigger-width) gap-0 p-0"
          onOpenAutoFocus={(event) => {
            // With a search box, Radix focuses it, which is what is needed.
            // Without one there is nothing focusable inside and the arrows would
            // not reach cmdk: focus goes to its root, which is what listens.
            if (searchable) return;
            event.preventDefault();
            document.getElementById(rootId)?.focus();
          }}
        >
          <Command
            id={rootId}
            value={active}
            onValueChange={setActive}
            filter={(_value, search, keywords) => {
              const needle = fold(search.trim());
              if (!needle) return 1;
              const has = fold((keywords ?? []).join(' '));
              // Every word, in any order: «mavic 3» and «3 mavic» find the
              // same thing, which is how a model gets typed.
              return needle.split(/\s+/).every((word) => has.includes(word)) ? 1 : 0;
            }}
          >
            {searchable && <CommandInput placeholder={searchPlaceholder} />}
            {/* The list inherits the field's label. cmdk calls it
                «Suggestions» by default, which in a screen reader does not say
                what the list is of. */}
            <CommandList aria-labelledby={labelId}>
              <CommandEmpty>{emptyText}</CommandEmpty>
              {groups.map((group) => (
                <CommandGroup key={group.label ?? '·'} heading={group.label ?? undefined}>
                  {group.items.map((option) => (
                    <CommandItem
                      key={option.value}
                      value={toKey(option.value)}
                      keywords={[option.label, option.hint ?? '', option.keywords ?? '']}
                      data-checked={option.value === value}
                      onSelect={choose}
                      className="[@media(pointer:coarse)]:min-h-11"
                    >
                      <span className="truncate">{option.label}</span>
                      {option.hint && (
                        <span className="ml-auto shrink-0 font-mono text-xs text-muted-foreground">
                          {option.hint}
                        </span>
                      )}
                    </CommandItem>
                  ))}
                </CommandGroup>
              ))}
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </>
  );
}
