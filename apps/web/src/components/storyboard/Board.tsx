// SPDX-License-Identifier: AGPL-3.0-or-later
import { combine } from '@atlaskit/pragmatic-drag-and-drop/combine';
import {
  draggable,
  dropTargetForElements,
  monitorForElements,
} from '@atlaskit/pragmatic-drag-and-drop/element/adapter';
import { formatNumber, type NumberLocale, readNumber, UnreadableNumber } from '@numbers';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import type { BoardMessages } from '@/lib/i18n/messages';
import { type FrameLight, frameLightLine } from '@/lib/light';

/**
 * A project's storyboard: frames, their order and their sketches.
 *
 * ## Why this one IS an island
 *
 * The rest of the studio is forms POSTing to their own page, and that is fine:
 * creating a project is one action and one reload. Not here. Reordering is many
 * small movements in a row, and generating a sketch takes five to fifteen
 * seconds with a progress bar that has to be watched. With reloads, moving four
 * frames would be four full round trips and you would lose your place each time.
 *
 * ## Sketches are asked for ONE at a time, never in a batch
 *
 * There is no «generar todas». Each frame really costs 0,041 €, and a button
 * that fires twelve calls is a button that gets pressed by accident and shows up
 * on the bill. That it costs twelve clicks is the intention: twelve decisions.
 *
 * ## The dropdowns are shadcn's Select, not `<select>`
 *
 * `SelectEnhancer` dresses every `<select>` on the page, but it runs ONCE on
 * `astro:page-load` and an island is painted afterwards: its own were left with
 * the operating system's dropdown, which is exactly what that component exists
 * to avoid. And making the enhancer watch the DOM is no good either — it wraps
 * the `<select>` in nodes of its own, and inside React that is fighting the
 * reconciler over who rules that piece of the tree.
 *
 * In `.astro`, a native `<select>`. In an island, this component. It is the rule.
 *
 * ## And why the notice is always in view
 *
 * The sketch is a PROPOSAL OF WORK. A convincing image beside a project ends up
 * being shown to a client, and that is the moment an invented drawing passes for
 * a preview of what is going to be filmed.
 *
 * ## Its words arrive as a PROPERTY, and the only i18n it may import is a TYPE
 *
 * This is a `client:load` island, so importing the catalogue would drag `es.ts`
 * AND `en.ts` — marketing page copy included — into the browser bundle, because
 * property lookups do not tree-shake. The page resolves the slice with the
 * account's locale and hands it down; the `import type` above is erased at
 * build. Same shape as `AccountMenu.tsx` and `BorrarCuenta.tsx`.
 *
 * What is NOT in that slice, and each absence is a decision: everything the API
 * answers (an error `detail`, the sentence a 402 carries with how many sketches
 * are left, the vocabularies of the four dropdowns, a shoot's title, a piece of
 * equipment's), what a person typed into a frame, and the sentence `@numbers`
 * composes around the height — see `buildPayload`.
 */

interface Frame {
  id: string;
  position: number;
  description: string;
  notes: string | null;
  shot_source: string | null;
  shot_type: string | null;
  camera_move: string | null;
  time_of_day: string | null;
  altitude_m: number | null;
  shoot_id: string | null;
  equipment_id: string | null;
  has_sketch: boolean;
  sketch_generated_at: string | null;
}

type Vocab = Record<string, Record<string, string>>;

interface Props {
  projectId: string;
  /**
   * The project's shoots. `light` is that shoot's day as `GET /v1/geo/light`
   * computed it on the server (issue #279) — `null` when the location has no
   * coordinates or the call failed, and then the frame says nothing about it.
   */
  shoots: { id: string; title: string; light?: FrameLight | null }[];
  equipo: { id: string; title: string }[];
  /**
   * The board's words in the account's language (issue #226).
   *
   * A slice handed down by the page, never an import: see the note above about
   * what an island importing the catalogue costs the browser.
   */
  copy: BoardMessages;
  /**
   * In what convention this person writes numbers (issue #226, migration 0096).
   *
   * It comes down as a PROPERTY from the page, which has the session; an island
   * cannot read it. And it is the type from `@numbers` and not the site's
   * `Locale` on purpose: what this island needs is the convention the two
   * functions below take, and importing the site's i18n module from a browser
   * bundle is what the chrome wave measured as dragging both message
   * catalogues along with it.
   *
   * **The round trip of #178 lives HERE more than anywhere else**: `editar()`
   * paints the height into the field and `payload()` reads it back out of that
   * same field. Two different conventions across those two lines is a height
   * that changes value on being re-saved, with no error — which on this field
   * is a number the permit engine reads.
   */
  locale?: NumberLocale;
}

/**
 * «Sin elegir», as a value.
 *
 * Radix forbids `value=""` on a `SelectItem` —the empty string is how it marks
 * «nothing selected» internally, and using it blows up at run time— so the
 * option to clear needs a sentinel that is translated to `""` on saving.
 */
const NO_VALUE = '__ninguno__';

const EMPTY = {
  description: '',
  notes: '',
  shot_source: '',
  shot_type: '',
  camera_move: '',
  time_of_day: '',
  altitude_m: '',
  shoot_id: '',
  equipment_id: '',
};

/**
 * A frame, draggable.
 *
 * A component of its own and not loose JSX inside the `map` because Pragmatic
 * registers the drag on a concrete ELEMENT: it needs its `ref` and its effect,
 * and that asks for a component. Along the way the card stops being a hundred
 * lines inside another function.
 *
 * ## It drags, and it also moves up and down
 *
 * The arrows stay. Reordering by dragging alone leaves out whoever navigates by
 * keyboard, and on a phone —where the page also scrolls— dragging is one of the
 * interactions that turn out worst. The drag is the shortcut for the mouse, not
 * the only path.
 */
function Vineta({
  frame,
  index,
  total,
  projectId,
  version,
  dibujando,
  label,
  onDibujar,
  onEditar,
  onBorrar,
  onMover,
  copy,
  locale,
  lightLine,
}: {
  frame: Frame;
  index: number;
  total: number;
  projectId: string;
  version: number;
  dibujando: string | null;
  label: (campo: string, valor: string | null) => string | null;
  onDibujar: (id: string) => void;
  onEditar: (f: Frame) => void;
  onBorrar: (id: string) => void;
  onMover: (i: number, d: -1 | 1) => void;
  /** The card's own words, handed down. The narrow slice and not the whole
   *  board's: a card cannot paint a form's label, and the type says so. */
  copy: BoardMessages['frame'];
  /** The board's convention, handed down (issue #226). Not resolved here: one
   *  answer per board, never one per frame. */
  locale: NumberLocale;
  /**
   * The light of the frame's shoot day, already composed by the board (issue
   * #279): the hours its time of day is about. `null` writes nothing.
   */
  lightLine: string | null;
}) {
  const box = useRef<HTMLLIElement>(null);
  const [arrastrando, setArrastrando] = useState(false);
  const [encima, setEncima] = useState(false);
  /**
   * Whether «Borrar» has been pressed once and is waiting for the second press.
   *
   * It fired on the FIRST press until wave 80 (`borrado-dossier.md` §6.3), on the
   * one card of this product whose deletion costs MONEY to undo: the sketch is
   * 0,041 € of somebody's plan and regenerating it spends another one. Local to
   * the card and not lifted to the board, because two half-open confirmations on
   * a twelve-card grid is two questions nobody answered — the same shape and the
   * same reason as the phone's spot sheet.
   */
  const [confirmando, setConfirmando] = useState(false);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    // `combine` returns ONE cleanup function for both subscriptions. Without it
    // one would have to remember to undo both, and forgetting one leaves
    // listeners hanging on every re-render.
    return combine(
      draggable({
        element: el,
        getInitialData: () => ({ frameId: frame.id, index }),
        onDragStart: () => setArrastrando(true),
        onDrop: () => setArrastrando(false),
      }),
      dropTargetForElements({
        element: el,
        canDrop: ({ source }) => source.data.frameId !== frame.id,
        getData: () => ({ frameId: frame.id, index }),
        onDragEnter: () => setEncima(true),
        onDragLeave: () => setEncima(false),
        onDrop: () => setEncima(false),
      }),
    );
  }, [frame.id, index]);

  return (
    <li
      ref={box}
      className={`flex flex-col rounded-lg border bg-card transition-[opacity,border-color] ${
        arrastrando ? 'border-border opacity-40' : encima ? 'border-foreground' : 'border-border'
      }`}
    >
      <div className="relative aspect-video overflow-hidden rounded-t-lg border-b border-border bg-accent">
        {frame.has_sketch ? (
          <img
            src={`/api/storyboard/${projectId}/frame/${frame.id}/sketch?v=${version}`}
            alt={`${copy.sketchAltPrefix} ${frame.description}`}
            className="size-full object-cover"
            loading="lazy"
          />
        ) : (
          <div className="flex size-full items-center justify-center">
            <span className="text-meta text-muted-foreground">{copy.noSketch}</span>
          </div>
        )}
        <span className="text-meta absolute top-2 left-2 rounded bg-background/90 px-2 py-1 backdrop-blur">
          {frame.position}
        </span>
        {/* The hint that it can be dragged. Only with a fine pointer: on touch
            the gesture is not there, so announcing it would be lying. */}
        <span
          className="text-meta pointer-events-none absolute top-2 right-2 rounded bg-background/90 px-2 py-1 opacity-0 backdrop-blur transition-opacity not-coarse:group-hover/vineta:opacity-100"
          aria-hidden="true"
        >
          {copy.dragHint}
        </span>
      </div>

      <div className="flex flex-1 flex-col p-4">
        <p className="text-meta flex flex-wrap gap-x-3 gap-y-1 text-muted-foreground">
          {label('shot_sources', frame.shot_source) && (
            <span className="text-foreground">{label('shot_sources', frame.shot_source)}</span>
          )}
          {label('shot_types', frame.shot_type) && (
            <span>{label('shot_types', frame.shot_type)}</span>
          )}
          {label('camera_moves', frame.camera_move) && (
            <span>{label('camera_moves', frame.camera_move)}</span>
          )}
          {frame.altitude_m != null && <span>{formatNumber(frame.altitude_m, locale)} m</span>}
          {label('times_of_day', frame.time_of_day) && (
            <span>{label('times_of_day', frame.time_of_day)}</span>
          )}
        </p>
        {lightLine && <p className="mt-1 font-mono text-xs text-muted-foreground">{lightLine}</p>}
        <p className="mt-2 flex-1 text-sm">{frame.description}</p>
        {frame.notes && <p className="mt-2 text-sm text-muted-foreground">{frame.notes}</p>}

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="btn-row"
            onClick={() => onDibujar(frame.id)}
            disabled={dibujando !== null}
          >
            {dibujando === frame.id
              ? copy.drawing
              : frame.has_sketch
                ? copy.regenerate
                : copy.generateSketch}
          </button>
          <button type="button" className="btn-row" onClick={() => onEditar(frame)}>
            {copy.edit}
          </button>
          <button
            type="button"
            className="btn-row"
            onClick={() => onMover(index, -1)}
            disabled={index === 0}
            aria-label={copy.moveUp}
          >
            ↑
          </button>
          <button
            type="button"
            className="btn-row"
            onClick={() => onMover(index, 1)}
            disabled={index === total - 1}
            aria-label={copy.moveDown}
          >
            ↓
          </button>
          {/* **`Cancelar` takes the slot «Borrar» was in**, which is the rule
              DESIGN.md writes twice and the reason it is written: on an in-place
              confirmation the button that appears under the cursor is the one
              that gets the second click of whoever is in a hurry. With this
              order that click cancels; with the destructive one there the
              confirmation confirmed nothing. Same order as `AgentPanel.tsx`. */}
          {confirmando ? (
            <>
              <button type="button" className="btn-row" onClick={() => setConfirmando(false)}>
                {copy.cancel}
              </button>
              <button
                type="button"
                className="btn-row btn-row-danger"
                onClick={() => {
                  setConfirmando(false);
                  onBorrar(frame.id);
                }}
              >
                {copy.removeConfirm}
              </button>
            </>
          ) : (
            <button
              type="button"
              className="btn-row btn-row-danger"
              onClick={() => setConfirmando(true)}
            >
              {copy.remove}
            </button>
          )}
        </div>
        {/* What goes with it, said BEFORE the press and not inside a dialogue.
            The sketch is the expensive half and the sentence names it. */}
        {confirmando && <p className="text-meta-xs mt-2 text-muted-foreground">{copy.removeAsk}</p>}
      </div>
    </li>
  );
}

export default function Board({ projectId, shoots, equipo, copy, locale = 'es' }: Props) {
  const [frames, setFrames] = useState<Frame[]>([]);
  const [vocab, setVocab] = useState<Vocab>({});
  const [cargando, setCargando] = useState(true);
  /**
   * What has gone wrong, with its way out if there is one. **One single piece of
   * state, and on purpose.**
   *
   * A plan cap and an outage are not painted alike: a failure goes in
   * `destructive`, and a plan limit painted red reads as a broken product — the
   * lesson this repository has written down four times. The cap goes in grey and
   * with the door that does exist beside it.
   *
   * With the way out in its own `useState` one had to clear it in the other five
   * places that write a message, or a network failure would inherit the previous
   * cap's «ver planes». Together there is nothing to remember.
   *
   * Which door that is is said by the API and not by this screen: `upgradable`
   * travels in the 402 and is `false` when there is no plan above. There no
   * upgrade is offered, it sends to Support. Same as `AgentPanel.tsx`.
   */
  const [aviso, setAviso] = useState<{
    mensaje: string;
    salida?: 'precios' | 'soporte';
  } | null>(null);
  const [form, setForm] = useState({ ...EMPTY });
  const [editando, setEditando] = useState<string | null>(null);
  const [guardando, setGuardando] = useState(false);
  /** Which frame is being drawn right now. One at a time, on purpose. */
  const [dibujando, setDibujando] = useState<string | null>(null);
  /** Changes on regenerating to skip the browser's cache. */
  const [version, setVersion] = useState(0);

  const cargar = useCallback(async () => {
    try {
      const r = await fetch(`/api/storyboard/${projectId}`);
      if (!r.ok) throw new Error();
      const d = await r.json();
      setFrames(d.frames);
      setVocab(d.vocabularies);
      setAviso(null);
    } catch {
      setAviso({ mensaje: copy.errors.load });
    } finally {
      setCargando(false);
    }
  }, [projectId, copy.errors.load]);

  useEffect(() => {
    cargar();
  }, [cargar]);

  function buildPayload() {
    return {
      description: form.description,
      notes: form.notes || null,
      shot_source: form.shot_source || null,
      shot_type: form.shot_type || null,
      camera_move: form.camera_move || null,
      time_of_day: form.time_of_day || null,
      // `readNumber` and not `Number()`: the field is `text` + `inputmode`, so
      // the comma anybody types in Spanish arrives here (#178). The 0–500 limit
      // is the same one `FrameIn` has in the API (`routes/storyboard.py`).
      //
      // **The label stays SPANISH and is not `copy.form.altitudeLabel`**, which
      // is the one place in this file where the translation stops. `@numbers`
      // composes the sentence around it — «No hemos podido leer «X»: …» — and
      // that sentence is Spanish whatever `locale` says: the parameter picks the
      // number convention and nothing else. Feeding it an English label would
      // produce one error box in two languages, which is the failure
      // `howManyMembers` is written to avoid. It moves the day `@numbers`
      // composes in more than one language, and not before.
      altitude_m: readNumber(form.altitude_m, {
        label: 'Altura (m)',
        integer: true,
        min: 0,
        max: 500,
        locale,
      }),
      shoot_id: form.shoot_id || null,
      equipment_id: form.equipment_id || null,
    };
  }

  async function guardar(e: React.FormEvent) {
    e.preventDefault();
    setGuardando(true);
    setAviso(null);
    let payload: ReturnType<typeof buildPayload>;
    try {
      payload = buildPayload();
    } catch (err) {
      // What could not be read is said, with the field named, and NO `null` is
      // sent that the API would store as «no consta».
      setAviso({ mensaje: err instanceof UnreadableNumber ? err.message : copy.errors.save });
      setGuardando(false);
      return;
    }
    try {
      const url = editando
        ? `/api/storyboard/${projectId}/frame/${editando}`
        : `/api/storyboard/${projectId}`;
      const r = await fetch(url, {
        method: editando ? 'PATCH' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!r.ok) {
        setAviso({
          mensaje: (await r.json().catch(() => null))?.detail ?? copy.errors.save,
        });
        return;
      }
      setForm({ ...EMPTY });
      setEditando(null);
      await cargar();
    } finally {
      setGuardando(false);
    }
  }

  async function remove(id: string) {
    const r = await fetch(`/api/storyboard/${projectId}/frame/${id}`, { method: 'DELETE' });
    if (r.ok) await cargar();
    else setAviso({ mensaje: copy.errors.remove });
  }

  /**
   * Saves a new order, whether it comes from an arrow or from a drag.
   *
   * It is optimistic: the order is the only thing the person sees move, and
   * waiting for the server to paint the movement makes it look like it did not
   * work. If the server says no, the whole list is reloaded and it is said.
   */
  const saveOrder = useCallback(
    async (order: Frame[]) => {
      setFrames(order.map((f, i) => ({ ...f, position: i + 1 })));
      const r = await fetch(`/api/storyboard/${projectId}/order`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ frame_ids: order.map((f) => f.id) }),
      });
      if (!r.ok) {
        setAviso({ mensaje: copy.errors.reorder });
        await cargar();
      }
    },
    [projectId, cargar, copy.errors.reorder],
  );

  /**
   * The drag. One single monitor for the whole list instead of logic in every
   * frame: who drops and where is known here, so the order's computation lives
   * in one place and not spread over twelve cards.
   *
   * It moves the source to the destination's POSITION and shifts the rest —
   * which is what people expect from dragging one card over another. Swapping
   * the two would be easier to write and it feels wrong: you drop the fourth on
   * the first and you expect the others to go down, not the first one to jump to
   * fourth place.
   */
  useEffect(() => {
    return monitorForElements({
      canMonitor: ({ source }) => typeof source.data.frameId === 'string',
      onDrop({ source, location }) {
        const target = location.current.dropTargets[0];
        if (!target) return;
        const from = frames.findIndex((f) => f.id === source.data.frameId);
        const to = frames.findIndex((f) => f.id === target.data.frameId);
        if (from < 0 || to < 0 || from === to) return;
        const order = [...frames];
        const [movida] = order.splice(from, 1);
        order.splice(to, 0, movida);
        saveOrder(order);
      },
    });
  }, [frames, saveOrder]);

  async function mover(indice: number, direccion: -1 | 1) {
    const target = indice + direccion;
    if (target < 0 || target >= frames.length) return;
    const order = [...frames];
    [order[indice], order[target]] = [order[target], order[indice]];
    await saveOrder(order);
  }

  async function dibujar(id: string) {
    setDibujando(id);
    setAviso(null);
    try {
      const r = await fetch(`/api/storyboard/${projectId}/frame/${id}/sketch`, { method: 'POST' });
      if (!r.ok) {
        const errorBody: { detail?: string; upgradable?: boolean } | null = await r
          .json()
          .catch(() => null);
        // The 402 brings the plan message already written by the API: how many
        // sketches are left and what to do. Repeating it here would invent one.
        //
        // What the screen does supply is the WAY OUT, which the message does not
        // carry. An absent `upgradable` reads as `true`, as in the assistant.
        setAviso({
          mensaje: errorBody?.detail ?? copy.errors.sketch,
          ...(r.status === 402
            ? {
                salida:
                  errorBody?.upgradable === false ? ('soporte' as const) : ('precios' as const),
              }
            : {}),
        });
        return;
      }
      setVersion((v) => v + 1);
      await cargar();
    } finally {
      setDibujando(null);
    }
  }

  function editar(f: Frame) {
    setEditando(f.id);
    setForm({
      description: f.description,
      notes: f.notes ?? '',
      shot_source: f.shot_source ?? '',
      shot_type: f.shot_type ?? '',
      camera_move: f.camera_move ?? '',
      time_of_day: f.time_of_day ?? '',
      altitude_m: formatNumber(f.altitude_m, locale),
      shoot_id: f.shoot_id ?? '',
      equipment_id: f.equipment_id ?? '',
    });
    window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' });
  }

  // The domain decides who flies (`flies`), but the web does not import Python:
  // the slug is compared here and the day there is another viewpoint with height
  // —a crane— both places have to be touched. It is the price of not having the
  // domain shared between languages.
  const vuela = form.shot_source === 'dron';

  const label = (campo: string, valor: string | null) =>
    valor ? (vocab[campo]?.[valor] ?? valor) : null;

  if (cargando) return <p className="text-meta text-muted-foreground">{copy.loading}</p>;

  /** The light line of a frame: its shoot's day, read through its time of day
   *  (issue #279). The hours come from the API; the island only picks. */
  const lightOf = (f: Frame): string | null => {
    const light = f.shoot_id ? shoots.find((s) => s.id === f.shoot_id)?.light : null;
    return light ? frameLightLine(f.time_of_day, light, copy.light) : null;
  };

  return (
    <div>
      {aviso &&
        (aviso.salida ? (
          /* A plan cap is NOT an outage, so it does not carry the red: the
             system's only warm colour is reserved for what is wrong
             (DESIGN.md). Grey, the message the API wrote and the door that
             really exists. Same register as `PlanNotice.astro`, which is what
             whoever enters this screen without the plan sees. */
          <div className="mb-6 border-l-2 border-border py-1 pl-3" role="alert">
            <p className="text-sm text-muted-foreground">{aviso.mensaje}</p>
            <a
              href={aviso.salida === 'precios' ? '/precios' : '/studio/soporte'}
              className="mt-1.5 inline-block text-sm text-foreground underline underline-offset-4"
            >
              {aviso.salida === 'precios' ? copy.exits.pricing : copy.exits.support}
            </a>
          </div>
        ) : (
          <p
            className="text-meta mb-6 rounded-md border border-destructive/40 px-3 py-2 text-destructive"
            role="alert"
          >
            {aviso.mensaje}
          </p>
        ))}

      {frames.length === 0 ? (
        <div className="rounded-lg border border-border bg-card p-6">
          <p className="font-display text-xl tracking-tight">{copy.empty.title}</p>
          <p className="mt-3 max-w-[60ch] text-sm text-muted-foreground">{copy.empty.body}</p>
        </div>
      ) : (
        <ol className="group/vineta grid gap-5 md:grid-cols-2 xl:grid-cols-3">
          {frames.map((f, i) => (
            <Vineta
              key={f.id}
              frame={f}
              index={i}
              total={frames.length}
              projectId={projectId}
              version={version}
              dibujando={dibujando}
              label={label}
              onDibujar={dibujar}
              onEditar={editar}
              onBorrar={remove}
              onMover={mover}
              copy={copy.frame}
              locale={locale}
              lightLine={lightOf(f)}
            />
          ))}
        </ol>
      )}

      {frames.some((f) => f.has_sketch) && (
        <p className="text-meta-xs mt-5 text-muted-foreground">{copy.sketchNotice}</p>
      )}

      {/* ────────────────────────────────────── create and edit ── */}
      <form onSubmit={guardar} className="mt-10 rounded-lg border border-border bg-card p-5 md:p-6">
        <p className="text-meta text-muted-foreground">
          {editando
            ? `${copy.form.editingBefore} ${frames.find((f) => f.id === editando)?.position ?? ''}`
            : copy.form.newFrame}
        </p>

        <div className="mt-5 space-y-5">
          <div>
            <label htmlFor="sb-desc">{copy.form.descriptionLabel}</label>
            <textarea
              id="sb-desc"
              rows={2}
              required
              maxLength={2000}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              placeholder={copy.form.descriptionPlaceholder}
            />
          </div>

          <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-4">
            {/* Field, vocabulary and the KEY its label answers to. The wording
                moved to the catalogue and the structure stayed here, the same
                split `AccountMenu.tsx` made with its addresses: the two first
                columns are identifiers the API and the DOM read, the third is
                the only thing that changes with the language. */}
            {(
              [
                ['shot_source', 'shot_sources', 'shotSource'],
                ['shot_type', 'shot_types', 'shotType'],
                ['camera_move', 'camera_moves', 'cameraMove'],
                ['time_of_day', 'times_of_day', 'timeOfDay'],
              ] as const
            ).map(([campo, vocabulario, rotulo]) => (
              <div key={campo}>
                <label htmlFor={`sb-${campo}`}>{copy.form.fields[rotulo]}</label>
                <Select
                  value={form[campo] || NO_VALUE}
                  onValueChange={(v) => setForm({ ...form, [campo]: v === NO_VALUE ? '' : v })}
                >
                  <SelectTrigger id={`sb-${campo}`} className="w-full">
                    <SelectValue placeholder="—" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NO_VALUE}>—</SelectItem>
                    {Object.entries(vocab[vocabulario] ?? {}).map(([v, l]) => (
                      <SelectItem key={v} value={v}>
                        {l}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            ))}
            {/* Only the drone flies. Asking a height for a shoulder shot is
                asking for a fact that does not exist, and whatever got written
                would end up in the prompt talking nonsense. */}
            {vuela && (
              <div>
                <label htmlFor="sb-alt">{copy.form.altitudeLabel}</label>
                <input
                  id="sb-alt"
                  type="text"
                  inputMode="numeric"
                  value={form.altitude_m}
                  onChange={(e) => setForm({ ...form, altitude_m: e.target.value })}
                  placeholder="80"
                />
              </div>
            )}
          </div>

          <div className="grid gap-5 md:grid-cols-2">
            <div>
              <label htmlFor="sb-shoot">{copy.form.shootLabel}</label>
              <Select
                value={form.shoot_id || NO_VALUE}
                onValueChange={(v) => setForm({ ...form, shoot_id: v === NO_VALUE ? '' : v })}
              >
                <SelectTrigger id="sb-shoot" className="w-full">
                  <SelectValue placeholder={copy.form.shootNone} />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={NO_VALUE}>{copy.form.shootNone}</SelectItem>
                  {shoots.map((s) => (
                    <SelectItem key={s.id} value={s.id}>
                      {s.title}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {/* The shoot is not bureaucracy: the location passed to the model
                  comes from it, which is why the sketch looks like the place. */}
              <p className="text-meta-xs mt-2 text-muted-foreground">{copy.form.shootHint}</p>
            </div>
            <div>
              <label htmlFor="sb-gear">{copy.form.equipmentLabel}</label>
              <Select
                value={form.equipment_id || NO_VALUE}
                onValueChange={(v) => setForm({ ...form, equipment_id: v === NO_VALUE ? '' : v })}
              >
                <SelectTrigger id="sb-gear" className="w-full">
                  <SelectValue placeholder={copy.form.equipmentNone} />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={NO_VALUE}>{copy.form.equipmentNone}</SelectItem>
                  {equipo.map((e) => (
                    <SelectItem key={e.id} value={e.id}>
                      {e.title}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {/* The only thing about the kit that shows in the drawing is the
                  lens: an action camera curves the lines, an FPV flies tilted. */}
              <p className="text-meta-xs mt-2 text-muted-foreground">{copy.form.equipmentHint}</p>
            </div>
            {/* The third field of a two-column row takes the whole row (ADR-058):
                alone in the first column it left a hole beside it. */}
            <div className="md:col-span-2">
              <label htmlFor="sb-notes">{copy.form.notesLabel}</label>
              <input
                id="sb-notes"
                value={form.notes}
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
                placeholder={copy.form.notesPlaceholder}
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-3">
            <button type="submit" className="btn-primary" disabled={guardando}>
              {guardando ? copy.form.saving : editando ? copy.form.saveChanges : copy.form.addFrame}
            </button>
            {editando && (
              <button
                type="button"
                className="btn-line"
                onClick={() => {
                  setEditando(null);
                  setForm({ ...EMPTY });
                }}
              >
                {copy.form.cancel}
              </button>
            )}
          </div>
        </div>
      </form>
    </div>
  );
}
