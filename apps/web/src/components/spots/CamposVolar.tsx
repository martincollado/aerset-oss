// SPDX-License-Identifier: AGPL-3.0-or-later
import { Check, ChevronsUpDown } from 'lucide-react';
import { useState } from 'react';
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandItem,
  CommandList,
} from '@/components/ui/command';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import type { FlyFieldsMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

/**
 * The wizard's dropdowns, with our own design.
 *
 * ## Why this is no longer shadcn's `Select`
 *
 * It was, and it did not fit. Three attempts and two things that never let
 * themselves be fixed, both MEASURED on screen and not assumed:
 *
 *  · The list came out 122 px wide against the field's 376, and
 *    `w-[var(--radix-select-trigger-width)]` set from outside did not win.
 *  · Each option's `padding-left` computed to 0 px despite the class —our
 *    `global.css` reset overrides it— and the selection indicator sits at
 *    `position:absolute; left:0`, so it was painted ON TOP of the first letter:
 *    it read «Ðron estabilizado».
 *
 * Built on `Popover` + `Command`, the control is ours and there is no fighting
 * with anybody's internal styles: the width is set by the trigger, the slot for
 * the indicator is a real column, and everything inherits the size of the
 * form.
 *
 * ## Everything in ONE island
 *
 * Radix's compounds talk through React context and context does NOT cross the
 * Astro→React boundary: passing them children from an `.astro` blows up at run
 * time. Repo rule, written after breaking it.
 *
 * ## And it is still a form
 *
 * This paints a button and a list; it does not fill in a `<form>`. Each field
 * carries its own `<input type="hidden">` with the real value, which is what
 * travels in the GET — so the page still gives a shareable, indexable URL.
 */
interface Option {
  valor: string;
  texto: string;
}

function Field({
  nombre,
  etiqueta,
  opciones,
  inicial,
  vacio,
}: {
  nombre: string;
  etiqueta: string;
  opciones: Option[];
  inicial: string;
  /** What the list says when it has nothing to show. It comes down from the
   *  page like everything else this island paints. */
  vacio: string;
}) {
  const [valor, setValor] = useState(inicial);
  const [abierto, setAbierto] = useState(false);
  const elegida = opciones.find((o) => o.valor === valor) ?? opciones[0];

  return (
    <div>
      {/* The field's label goes with NO alpha: `/70` is 2,71:1 in light at
          11 px (`DESIGN.md`), and this is the label of a form field — the last
          thing that may be hard to read. */}
      <span className="text-meta text-muted-foreground">{etiqueta}</span>
      <input type="hidden" name={nombre} value={valor} />
      <Popover open={abierto} onOpenChange={setAbierto}>
        <PopoverTrigger asChild>
          {/* The measurements are those of the page's `input`, checked: 44 px
              tall, 16 px of type and 8 px of radius. Without matching them, two
              controls in the same row look like they come from two different
              applications, which is exactly what was happening. */}
          <button
            type="button"
            role="combobox"
            aria-expanded={abierto}
            className="mt-1.5 flex h-11 w-full items-center justify-between rounded-md border border-border bg-background px-3 text-base text-foreground"
          >
            {elegida?.texto}
            <ChevronsUpDown className="size-4 shrink-0 text-muted-foreground" />
          </button>
        </PopoverTrigger>
        {/* The width is set by the trigger. It is the variable Radix exposes
            for this, and here it DOES work because the container is ours. */}
        <PopoverContent align="start" className="w-[var(--radix-popover-trigger-width)] p-0">
          <Command>
            <CommandList>
              <CommandEmpty>{vacio}</CommandEmpty>
              <CommandGroup>
                {opciones.map((o) => (
                  <CommandItem
                    key={o.valor}
                    value={o.texto}
                    onSelect={() => {
                      setValor(o.valor);
                      setAbierto(false);
                    }}
                    className="gap-2 py-2.5 text-base"
                  >
                    {/* The indicator's slot is a COLUMN, not an absolute
                        position on top of the text. That was the bug that made
                        the previous one unreadable. */}
                    <Check
                      className={cn(
                        'size-4 shrink-0',
                        valor === o.valor ? 'opacity-100' : 'opacity-0',
                      )}
                    />
                    {o.texto}
                  </CommandItem>
                ))}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </div>
  );
}

export default function CamposVolar({
  radio,
  dron,
  andar,
  copy,
}: {
  radio: string;
  dron: string;
  andar: string;
  /** This island's words (issue #226, phase 3), handed down by the page. */
  copy: FlyFieldsMessages;
}) {
  return (
    <>
      {/* The `valor` of every option is what travels in the GET and is NEVER
          copy: `_` is the sentinel Radix forces —it refuses an empty value— and
          `micro_fpv` is the API's vocabulary. Only the `texto` moves. The radius
          options carry no `texto` in the catalogue either: «25 km» is a number
          and a unit, the same in both languages. */}
      <Field
        nombre="radio"
        etiqueta={copy.radiusLabel}
        vacio={copy.noResults}
        inicial={radio}
        opciones={[
          { valor: '25', texto: '25 km' },
          { valor: '50', texto: '50 km' },
          { valor: '100', texto: '100 km' },
          { valor: '150', texto: '150 km' },
        ]}
      />
      <Field
        nombre="dron"
        etiqueta={copy.droneLabel}
        vacio={copy.noResults}
        inicial={dron || '_'}
        opciones={[
          { valor: '_', texto: copy.droneAny },
          { valor: 'estabilizado', texto: copy.droneStabilised },
          { valor: 'micro_fpv', texto: copy.droneMicroFpv },
          { valor: 'long_range', texto: copy.droneLongRange },
          { valor: 'freestyle', texto: copy.droneFreestyle },
          { valor: 'ala_fija', texto: copy.droneFixedWing },
        ]}
      />
      <Field
        nombre="andar"
        etiqueta={copy.walkLabel}
        vacio={copy.noResults}
        inicial={andar || '_'}
        opciones={[
          { valor: '_', texto: copy.walkAny },
          { valor: '0', texto: copy.walkParkNext },
          { valor: '15', texto: copy.walk15 },
          { valor: '45', texto: copy.walk45 },
        ]}
      />
    </>
  );
}
