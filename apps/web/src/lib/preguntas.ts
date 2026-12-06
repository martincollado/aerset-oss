// SPDX-License-Identifier: AGPL-3.0-or-later
import { api } from '@/lib/api';

/**
 * The two one-click questions (issue #177), on the studio's side.
 *
 * The policy lives in `packages/shared-domain/src/aerset_domain/preguntas.py`
 * and the frontier in migration 0084. Here is the copy that gets painted and
 * the two calls, and **this file is the ONLY copy of the copy in the whole
 * web**: an Astro template cannot import from Python, so the strings have to be
 * written out, and what keeps them from drifting apart is
 * `packages/shared-domain/tests/test_one_click_questions.py`, which reads this
 * file and crosses it against the domain AND against the migration's `CHECK`s.
 *
 * The VALUES matter more than the texts: they are what the database accepts, so
 * a slip here is a button we paint and the API rejects with a 422. It is the
 * same discipline as `WaitlistSurveyForm.astro` and `test_plan_limits_web.py`.
 *
 * ## What is NOT here
 *
 * Any decision about when to ask. `GET /v1/preguntas` answers that, because it
 * depends on the database —fourteen days of real use of the studio— and a
 * second copy of that condition in the browser is exactly how you end up
 * asking twice.
 */

/** The keys that travel over the API and are stored in the `question` column. */
export const FUNDADORES = 'founders_declined';
export const SEAN_ELLIS = 'sean_ellis';

export type QuestionKey = typeof FUNDADORES | typeof SEAN_ELLIS;

export interface Question {
  clave: QuestionKey;
  /** The wording, exactly as issue #177 writes it. */
  enunciado: string;
  /** Stored value → text that is read. The order is the issue's. */
  opciones: Array<[string, string]>;
  /** What the free-text field asks for, which is always optional. */
  comentario: string;
  /**
   * The meta label above the box, and the note under it.
   *
   * They came in here from `/studio/ajustes` when the studio was translated
   * (issue #226), and the move is the decision: **a question's FRAME belongs
   * with the question**. What this block is is a research instrument —its
   * wording, its options and their stored values are crossed against migration
   * 0084 in both directions by `test_one_click_questions.py`— and an instrument
   * is not interface copy: translating the question changes what is being
   * measured, and the panel counts these answers next to the Van Westendorp
   * ones. So the whole block stays in Spanish, and it stays in ONE file rather
   * than half here and half in a message catalogue that would translate it.
   */
  rotulo: string;
  nota: string;
}

export const QUESTIONS: Record<QuestionKey, Question> = {
  [FUNDADORES]: {
    clave: FUNDADORES,
    enunciado: '¿Qué te frenó?',
    opciones: [
      ['caro', 'Es caro para lo que lo usaría'],
      ['desconfianza', 'No me fío todavía / muy nuevo'],
      ['falta_funcion', 'Me falta una función que necesito'],
      ['pensandolo', 'Lo estoy pensando'],
    ],
    comentario: 'Si te falta una función, ¿cuál? (opcional)',
    rotulo: 'Una pregunta, y no volvemos a preguntar',
    nota: 'Nos ayuda más saber por qué no que insistir. El descuento se sigue aplicando solo al contratar, mientras queden plazas.',
  },
  [SEAN_ELLIS]: {
    clave: SEAN_ELLIS,
    enunciado: '¿Cómo te sentirías si no pudieras seguir usando Aerset?',
    opciones: [
      ['muy', 'Muy decepcionado'],
      ['algo', 'Algo decepcionado'],
      ['no_mucho', 'No mucho'],
    ],
    comentario: '¿Por qué? (opcional)',
    rotulo: 'Llevas un par de semanas usándolo',
    nota: 'Una sola pregunta y no volvemos a preguntar. Lo que contestes decide en qué trabajamos.',
  },
};

/** What `GET /v1/preguntas` answers: what to ask today, and nothing else. */
export interface PendingQuestions {
  fundadores: boolean;
  sean_ellis: boolean;
}

/**
 * Is any of them due for whoever is looking?
 *
 * **It never throws**, and that is the decision: this is called from screens
 * that exist for something else —the studio settings and the home panel— so an
 * API failure has to cost a question that does not get asked, never a screen
 * that does not get painted. With no answer nothing is painted.
 */
export async function pendingQuestions(token: string): Promise<PendingQuestions> {
  return api
    .get<PendingQuestions>('/v1/preguntas', token)
    .catch(() => ({ fundadores: false, sean_ellis: false }));
}

/**
 * Answer, or close without answering (`respuesta = null`), which is also recorded.
 *
 * Returns `false` when there already was an answer: the first one stands. The
 * screen does not have to do anything different with that —in both cases it
 * stops asking— but it is what keeps a double submit from reading as a failure.
 */
export async function contestar(
  token: string,
  clave: string,
  respuesta: string | null,
  comentario: string | null,
): Promise<boolean> {
  const { registrada } = await api.post<{ registrada: boolean }>(
    `/v1/preguntas/${clave}`,
    { answer: respuesta, comment: comentario },
    token,
  );
  return registrada;
}
