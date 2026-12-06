// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef, useState } from 'react';
import { Command, CommandGroup, CommandItem, CommandList } from '@/components/ui/command';
import type { FlyPlaceMessages } from '@/lib/i18n/messages';

/**
 * The «tu ciudad» field, with suggestions from Places.
 *
 * ## The session token is 90% of the bill
 *
 * Places charges per SESSION —from when you start typing until you choose— and
 * that session only exists if the same token travels in every request. Here one
 * is generated when typing starts and it is THROWN AWAY as soon as a place is
 * chosen: the next search opens another. Reusing it across different searches is
 * as bad as not having it, because Google ends up billing them loose anyway.
 *
 * With the figures from `aerset_domain.costs`, 10.000 searches a month are
 * 25,90 € with a token and 233,10 € without one.
 *
 * ## And the other two brakes
 *
 * A keystroke is NOT a request: it waits until you stop typing. And below three
 * letters it does not even ask — Google returns noise and the request is already
 * paid for.
 *
 * ## It is still a form
 *
 * The value that travels in the GET is the `<input type="hidden">`: the chosen
 * text, not the one being typed. If no suggestion is chosen what was typed by
 * hand counts, and the server resolves it with the usual geocoder — so typing
 * «Sierra de Gredos» and pressing search still works.
 */
interface Lugar {
  id: string;
  label: string;
}

const MINIMO = 3;
const ESPERA_MS = 300;

export default function BuscadorLugar({
  inicial,
  copy,
}: {
  inicial: string;
  /** This island's one word, handed down by the page. `import type` is erased,
   *  so the catalogue never reaches the browser bundle. */
  copy: FlyPlaceMessages;
}) {
  const [texto, setTexto] = useState(inicial);
  const [elegido, setElegido] = useState(inicial);
  const [lugares, setLugares] = useState<Lugar[]>([]);
  const [abierto, setAbierto] = useState(false);
  const session = useRef<string>('');
  const temporizador = useRef<number | null>(null);

  useEffect(() => {
    if (temporizador.current) window.clearTimeout(temporizador.current);
    if (texto.trim().length < MINIMO || texto === elegido) {
      setLugares([]);
      return;
    }
    temporizador.current = window.setTimeout(async () => {
      // One session per search. It opens on the first useful keystroke.
      if (!session.current) session.current = crypto.randomUUID();
      try {
        const r = await fetch(
          `/api/lugares?q=${encodeURIComponent(texto)}&session=${session.current}`,
        );
        const d = await r.json();
        setLugares(d.lugares ?? []);
        setAbierto(true);
      } catch {
        // With no suggestions one can still type and search: it is an aid.
        setLugares([]);
      }
    }, ESPERA_MS);
  }, [texto, elegido]);

  return (
    <div className="relative">
      {/* No alpha: `/70` measures 2,71:1 in light at 11 px and this labels the
          screen's main field. See `DESIGN.md`. */}
      <span className="text-meta text-muted-foreground">{copy.label}</span>
      {/* What travels in the GET. The server resolves it just as always, so
          typing by hand a place name Places does not suggest still works. */}
      <input type="hidden" name="lugar" value={elegido || texto} />
      {/* An ordinary `<input>` and NOT shadcn's `CommandInput`: that one wraps
          itself in its own container with `h-8!` and a grey background, and
          those `!` cannot be overridden from outside — hence the odd frame
          between the magnifier and the text. This way it inherits the style of
          the rest of the form and measures the same as the dropdowns beside it.

          `cmdk` does not need its input: with `shouldFilter={false}` the list
          only paints what we give it, already filtered by Google. */}
      <input
        type="text"
        value={texto}
        onChange={(e) => {
          setTexto(e.target.value);
          setElegido('');
        }}
        // Proper nouns, and the engine covers Spain only, so an English reader
        // searches exactly these same names. They stay here for the reason the
        // mock-up's names stayed on `/en`: a value duplicated per locale is a
        // value that drifts per locale.
        placeholder="Santander, Zamora, Sierra de Gredos…"
        autoComplete="off"
        className="mt-1.5 h-11 w-full rounded-md border border-border bg-background px-3 text-base text-foreground"
      />
      <Command shouldFilter={false} className="overflow-visible bg-transparent">
        {abierto && lugares.length > 0 && (
          <div className="absolute top-full right-0 left-0 z-30 mt-1 rounded-md border border-border bg-popover shadow-xl">
            <CommandList>
              <CommandGroup>
                {lugares.map((l) => (
                  <CommandItem
                    key={l.id}
                    value={l.label}
                    onSelect={() => {
                      setTexto(l.label);
                      setElegido(l.label);
                      setAbierto(false);
                      // The session closes on choosing: the next search opens
                      // another. Dragging it along would be billing too much.
                      session.current = '';
                    }}
                    className="py-2.5 text-base"
                  >
                    {l.label}
                  </CommandItem>
                ))}
              </CommandGroup>
            </CommandList>
          </div>
        )}
      </Command>
    </div>
  );
}
