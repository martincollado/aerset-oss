// SPDX-License-Identifier: AGPL-3.0-or-later
import { useId, useState } from 'react';
import type { DeleteAccountMessages } from '@/lib/i18n/messages';

/**
 * The danger zone: leaving altogether.
 *
 * ## An island and not a PRG form, for once
 *
 * The rest of the studio posts forms to their own page. That does not work
 * here: when it finishes there is nowhere to go back to —the session that would
 * render that page has just stopped existing— so the call is made from the
 * browser and it ends by taking the person out.
 *
 * ## What is shown before asking
 *
 * A confirmation that only says «esto es irreversible» does not inform. What
 * makes somebody decide is the detail, so the preview is asked for on opening:
 * how many documents go, whether a subscription is about to be cancelled, and
 * —above all— that the spots STAY. That last one is not a technicality: somebody
 * who believes deleting themselves withdraws their contributions from the map is
 * taking a decision other than the one that will happen.
 *
 * And typing the address, not a «¿seguro?». A confirm button gets pressed out
 * of inertia; typing your own address forces you to look at what you are doing.
 */

interface Previa {
  organizations: number;
  documents: number;
  spots_kept: number;
  has_subscription: boolean;
  blocked_by: string | null;
}

interface Props {
  email: string;
  /** In development the session is synthetic: there is no real account to delete. */
  disabled?: boolean;
  /**
   * The words in the account's language (issue #226).
   *
   * Handed down by `/studio/cuenta` as a slice, and the type is imported rather
   * than the catalogue: an island that imports the catalogue drags `es.ts` and
   * `en.ts` — marketing page copy included — into the client bundle, and
   * property lookups do not tree-shake.
   */
  copy: DeleteAccountMessages;
}

export default function BorrarCuenta({ email, disabled = false, copy }: Props) {
  const campo = useId();
  const [abierto, setAbierto] = useState(false);
  const [previa, setPrevia] = useState<Previa | null>(null);
  const [escrito, setEscrito] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [borrando, setBorrando] = useState(false);

  async function abrir() {
    setAbierto(true);
    setError(null);
    try {
      const r = await fetch('/api/cuenta/previa');
      if (!r.ok) throw new Error();
      setPrevia(await r.json());
    } catch {
      // The preview FAILED, so there is nothing to carry on with. The sentence
      // says so and tells the reader to try again (reopening re-asks), and
      // `puede` below refuses the button until an answer arrives: this deletion
      // is irreversible and takes an organisation with it, so «confirmar a
      // ciegas» is the one outcome this dialog may not allow (review #168,
      // point 31).
      setError(copy.previewFailed);
    }
  }

  async function borrar() {
    setBorrando(true);
    setError(null);
    try {
      const r = await fetch('/api/cuenta', { method: 'DELETE' });
      if (!r.ok) {
        const cuerpo = await r.json().catch(() => null);
        // `detail` is the API's own sentence and is printed as it arrives: a
        // screen that re-words a server answer is a second authority on what
        // happened. It stays Spanish until the Python catalogue exists.
        setError(cuerpo?.detail ?? copy.deleteFailed);
        setBorrando(false);
        return;
      }
      // Out, and to a page that exists with no session.
      window.location.href = '/?adios=1';
    } catch {
      setError(copy.deleteFailed);
      setBorrando(false);
    }
  }

  /**
   * When the destructive button may work at all.
   *
   * `previa !== null` is the half that was missing (wave 66, review #168 point
   * 31). With `previa` null —the preview could not be calculated— the old
   * `!previa?.blocked_by` read `undefined`, i.e. FALSE-y, i.e. «not blocked»,
   * so the button came alive on a screen that had just said it did not know
   * what was going to be deleted. It also silently dropped the `blocked_by`
   * brake, the one that stops the sole owner of a shared organisation orphaning
   * it. The API re-checks that brake, so nothing was destroyed that should not
   * have been — but the reader was being asked to confirm blind.
   */
  const puede =
    escrito.trim().toLowerCase() === email.toLowerCase() && previa !== null && !previa.blocked_by;

  return (
    <div className="rounded-lg border border-destructive/40 p-5 md:p-6">
      <p className="font-display text-xl tracking-tight">{copy.title}</p>
      <p className="mt-2 max-w-[70ch] text-sm text-muted-foreground">{copy.lead}</p>

      {!abierto ? (
        <button
          type="button"
          onClick={abrir}
          disabled={disabled}
          className="btn-danger mt-5 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {copy.open}
        </button>
      ) : (
        <div className="mt-5 space-y-5">
          {previa && (
            <>
              <ul className="space-y-1.5 text-sm text-muted-foreground">
                <li>
                  {copy.documentsBefore}
                  <span className="text-foreground">{previa.documents}</span>
                  {copy.documentsAfter}
                </li>
                {previa.has_subscription && (
                  <li className="text-foreground">{copy.subscriptionCancelled}</li>
                )}
                {previa.spots_kept > 0 && (
                  <li>
                    {copy.spotsBefore}
                    <span className="text-foreground">{previa.spots_kept}</span>
                    {copy.spotsMiddle}
                    <span className="text-foreground">{copy.spotsStay}</span>
                    {copy.spotsAfter}
                  </li>
                )}
              </ul>

              {previa.blocked_by && (
                <p
                  className="text-meta rounded-md border border-destructive/40 px-3 py-2 text-destructive"
                  role="alert"
                >
                  {copy.blocked}
                </p>
              )}
            </>
          )}

          {previa && !previa.blocked_by && (
            <div>
              <label htmlFor={campo}>
                {copy.confirmBefore}
                <span className="text-foreground">{email}</span>
                {copy.confirmAfter}
              </label>
              <input
                id={campo}
                value={escrito}
                onChange={(e) => setEscrito(e.target.value)}
                autoComplete="off"
                spellCheck={false}
                placeholder={email}
              />
            </div>
          )}

          {error && (
            <p
              className="text-meta rounded-md border border-destructive/40 px-3 py-2 text-destructive"
              role="alert"
            >
              {error}
            </p>
          )}

          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              onClick={borrar}
              disabled={!puede || borrando}
              className="btn-danger disabled:cursor-not-allowed disabled:opacity-50"
            >
              {borrando ? copy.deleting : copy.confirm}
            </button>
            <button type="button" onClick={() => setAbierto(false)} className="btn-line">
              {copy.cancel}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
