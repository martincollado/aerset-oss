// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { Alert, Text, View } from 'react-native';
import { canDelete, type DeletionPreview, previewLines } from '@/account/model';
import { refusalText } from '@/api/client';
import { useSession } from '@/session/SessionProvider';
import { roleLabel } from '@/settings/role';
import { endUpdates, forgetWalk } from '@/spots/recorder/session';
import { useTheme } from '@/theme/useTheme';
import {
  Divider,
  Loading,
  Notice,
  PageHeader,
  Row,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * CUENTA — what is YOURS and not your studio's, and the one door with no way back.
 *
 * Mirrors `apps/web/src/pages/studio/cuenta.astro`. Its seven sections come out
 * as five here, and the two that are missing are not screen size:
 *
 * - **«Cómo entras»** lists the sign-in providers, which `auth.api.listUserAccounts`
 *   answers in Node. There is no route for it and there is nothing this app could
 *   do with the answer — you cannot add or remove a provider from a phone.
 * - **«Dónde está cada cosa»** is three cards pointing at three studio screens. On
 *   a phone the same job is done by the studio's own index, one tab away, and a
 *   grid of links to a browser is the «CTA a una puerta cerrada» this system keeps
 *   refusing to draw.
 *
 * ## Two rows that WRITE, since contract 1.9.0
 *
 * The language and the notice mail used to print a grey sentence saying they were
 * changed in the studio: they are Better Auth's columns and Node was their only
 * writer, so the API served no route to read them, let alone to set them. `GET
 * /v1/me` now answers `name`, `preferred_language` and `notices_by_email`, and
 * `PATCH /v1/me/preferences` writes the last two. Both placeholders are gone.
 *
 * **Nothing is ever sent as an empty body.** Each row sends the one field it
 * changed; `{}` is a 422 with key `preferences.nothing_to_change`, on purpose,
 * because answering 200 to it would say something had been done. The refusal's
 * own sentence is what gets painted — the API writes it in the reader's language
 * and a second wording here would be this screen becoming a second authority on
 * what happened.
 *
 * **The screen reads back what the route answers and never assumes.** A PATCH
 * returns the pair as it now stands (`MePreferencesOut`), so the row is repainted
 * from the answer rather than from what was asked for: an optimistic flip that
 * disagreed with the column would be a switch lying about somebody's inbox.
 *
 * **Since wave 81 the account's language is also the APP's**, and the row that
 * used to say «la app lee el idioma del teléfono» said something that was true
 * and stopped being: the switch moved the mails and the API's refusals and left
 * the screens in front of the person exactly as they were. `SessionProvider` now
 * derives the app's locale from `Me`, so the two rows here are the same fact seen
 * twice — the effective language, and whether anybody ever chose it. The phone's
 * own language is the FALLBACK, and the notice says so instead of a row claiming
 * to be a second authority.
 *
 * **This screen no longer fetches `GET /v1/me`**: the session does, once, because
 * the app's language is derived from it and a value a screen loads cannot decide
 * the language of the screens before it. What this screen keeps is asking for it
 * again on focus — the same single loader — and folding the PATCH's answer back
 * in through `applyPreferences`, which is what makes the screens change in the
 * act.
 *
 * **Push is a LINK and not a second switch.** It already has its row in Ajustes,
 * built on `src/notices/push-state.ts`, which folds three facts from the OS and
 * two from the API. Two switches for one preference is how somebody ends up
 * turning a channel on in one screen and reading that it is off in the other.
 *
 * ## The danger zone goes LAST, and it asks with the numbers in front
 *
 * `DESIGN.md`: «la zona de peligro dice a dónde vas a ir a parar, y va la
 * última». So the preview is read BEFORE anything is asked —how many studios go,
 * how many documents, and that the spots STAY— and the confirmation only opens
 * once that answer has arrived: the studio's island had to add that back in wave
 * 66 (review #168, point 31), because a preview that failed left the button alive
 * on a screen that had just said it did not know what it was going to destroy.
 *
 * **The two buttons of the confirmation weigh the same.** Neither carries
 * `style: 'cancel'` nor `style: 'destructive'` — iOS renders the first in bold
 * and the second in red, and either turns the pair into a default plus an
 * exception. It is the AEPD rule this app already follows for «desenlazar»: the
 * dialogue exists to obtain a DECISION and not a yes.
 */
export default function AccountScreen() {
  const {
    account: me,
    accountFailure,
    applyPreferences,
    client,
    copy,
    locale,
    reloadAccount,
    state,
    unlink,
  } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  /** The API's own sentence when there is one, and this screen's words when not. */
  const error = accountFailure === null ? null : refusalText(accountFailure, copy.account.failed);

  /** Which preference row is in flight, so only its own button goes busy. */
  const [saving, setSaving] = useState<'language' | 'notices' | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  /** `null` until «Borrar mi cuenta» is pressed: nothing is counted unasked. */
  const [preview, setPreview] = useState<DeletionPreview | null>(null);
  const [asking, setAsking] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  // Asked again on focus, through the session's own loader: coming back to this
  // screen after changing something elsewhere has to show the row as it now is,
  // and a second `client.GET('/v1/me')` here would be a second reader of the one
  // route that decides what language the app speaks.
  useFocusEffect(
    useCallback(() => {
      void reloadAccount();
    }, [reloadAccount]),
  );

  /**
   * ONE of the two switches, written and read back.
   *
   * The body carries exactly the field that changed — never both, never `{}`,
   * which is the 422 this route answers on purpose. What comes back is the pair
   * as it now stands, and `me` is repainted from THAT: a row flipped optimistically
   * and then contradicted by the column is a switch lying about somebody's inbox.
   */
  async function savePreferences(
    row: 'language' | 'notices',
    body: { preferred_language?: 'es' | 'en'; notices_by_email?: boolean },
  ) {
    setSaving(row);
    setSaveError(null);
    try {
      const { data, error: refused } = await client.PATCH('/v1/me/preferences', { body });
      if (refused || !data) {
        // The API's own sentence, in the reader's language — including the one
        // for an empty body, which this screen never sends but which is the
        // refusal that names the rule.
        setSaveError(refusalText(refused, copy.account.preferencesFailed));
        return;
      }
      // Into the SESSION and not into a local state: the answer carries the
      // language the column now holds, and that is what every screen of the app
      // is written in from this render on. A local copy would have repainted this
      // one row and left the rest of the app in the old language — which is the
      // bug wave 81 exists to close, in miniature.
      applyPreferences(data);
    } catch {
      setSaveError(copy.account.preferencesFailed);
    } finally {
      setSaving(null);
    }
  }

  /**
   * Open the danger zone: ask what it takes, and show it.
   *
   * The read happens on OPENING and not on entering the screen. Counting what
   * somebody's deletion would destroy every time they come to look at their own
   * email address is a query nobody asked for, and it is the one query on this
   * screen that runs a function across every studio a person belongs to.
   */
  async function openDangerZone() {
    setAsking(true);
    setPreviewError(null);
    setDeleteError(null);
    try {
      const { data, error: refused } = await client.GET('/v1/account/deletion-preview');
      if (refused || !data) {
        setPreviewError(refusalText(refused, copy.account.previewFailed));
        return;
      }
      setPreview(data);
    } catch {
      setPreviewError(copy.account.previewFailed);
    }
  }

  function confirmDeletion() {
    Alert.alert(copy.account.confirmTitle, copy.account.confirmBody, [
      // Identical weight, and each names its own act instead of «Cancelar».
      { text: copy.account.confirmKeep, style: 'default' },
      { text: copy.account.confirm, style: 'default', onPress: () => void runDeletion() },
    ]);
  }

  /**
   * The deletion, and the unlink that has to follow it.
   *
   * `unlink()` is called whatever the credential answers: its owner has just
   * stopped existing, so the token is dead and every later call is a 401. Wiping
   * the phone here rather than waiting for the client's own 401 handler is what
   * stops the app spending one render showing a studio that is gone.
   */
  async function runDeletion() {
    setBusy(true);
    setDeleteError(null);
    try {
      const { error: refused, response } = await client.DELETE('/v1/account');
      if (refused || response.status >= 400) {
        // The API's own sentence wins: `AccountConflict` writes it out of the
        // refusal catalogue, in the reader's language, and a second wording here
        // would be this screen becoming a second authority on what happened.
        setDeleteError(refusalText(refused, copy.account.deleteFailed));
        setBusy(false);
        return;
      }
    } catch {
      setDeleteError(copy.account.deleteFailed);
      setBusy(false);
      return;
    }
    // A route recording half done on this phone belonged to a person who no longer
    // exists: no account can ever resume or upload it, so it goes with them.
    await endUpdates().catch(() => undefined);
    await forgetWalk().catch(() => undefined);
    await unlink();
    router.replace('/link');
  }

  if (me === null && !error) return <Loading label={copy.common.loading} />;

  const linked = state.status === 'linked' ? state : null;
  const role = roleLabel(me?.role ?? linked?.role ?? null, copy.roles);
  const words = copy.account;

  return (
    <Screen header={<StudioHeader studio={linked?.studio ?? null} />}>
      <PageHeader n="01" kicker={words.kicker} title={words.title} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
        {words.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void reloadAccount()}
        />
      ) : null}

      {me ? (
        <>
          <SectionHeader n="02" label={words.identityLabel} />
          {/* The person's own name, off `GET /v1/me` since contract 1.9.0. Prose,
              like a studio's name and a role. An ADDRESS is mono, because it is
              transcribed into a support thread and into the studio's own
              invitation form and there a 0 cannot be taken for an O. */}
          <Row label={words.nameLabel} value={me.name} mono={false} />
          <Row label={words.emailLabel} value={me.email} />
          <Row label={words.roleLabel} value={role.text} mono={role.code} />
          <Row label={words.studioLabel} value={linked?.studio ?? '—'} mono={false} />

          <View style={{ height: space.xl }} />

          <SectionHeader n="03" label={words.languageLabel} />
          {/* TWO rows about one fact, and since wave 81 the fact is the same for
              both surfaces: the app's screens, the notices and the mails all
              follow the account.

              The first row is the language in FORCE — `locale` off the session,
              which is the account's preference or the handset's while nobody has
              chosen — and the second says whether anybody chose it. «Sin elegir»
              and never the resolved value: printing «Español» there would tell
              somebody they had picked a language they were never asked about,
              which is the very reason the column of 0096 is nullable. */}
          <Row
            label={words.languageRow}
            value={words.languageNames[locale]}
            mono={false}
            stacked={false}
          />
          <Row
            label={words.languageAccountRow}
            value={
              me.language_chosen
                ? words.languageNames[me.preferred_language]
                : words.languageNotChosen
            }
            mono={false}
            stacked={false}
          />
          {/* With two languages the switch IS the other one, named. It is named
              against the language in FORCE and not against the stored preference:
              on a phone in English whose account nobody ever asked, the stored
              value resolves to `es`, so a switch reading off the column would
              have offered «Cambiar a English» to somebody already reading
              English. What it promises is what pressing it does.

              `row` and not `default`: an action belonging to a row, not the thing
              this screen exists for. */}
          <StudioButton
            label={`${words.languageSwitchTo}${words.languageNames[locale === 'es' ? 'en' : 'es']}`}
            variant="row"
            busy={saving === 'language'}
            disabled={saving !== null}
            onPress={() =>
              void savePreferences('language', {
                preferred_language: locale === 'es' ? 'en' : 'es',
              })
            }
            style={{ alignSelf: 'flex-start' }}
          />
          <Notice title={words.languageFollowsAccount} />

          <View style={{ height: space.xl }} />

          <SectionHeader n="04" label={words.noticesLabel} />
          {/* A value at last: the column is on the wire, so the row says which way
              it is set instead of saying where it is set. */}
          <Row
            label={words.noticesRow}
            value={me.notices_by_email ? words.noticesOn : words.noticesOff}
            mono={false}
            stacked={false}
          />
          <StudioButton
            label={me.notices_by_email ? words.noticesDisable : words.noticesEnable}
            variant="row"
            busy={saving === 'notices'}
            disabled={saving !== null}
            onPress={() =>
              void savePreferences('notices', { notices_by_email: !me.notices_by_email })
            }
            style={{ alignSelf: 'flex-start' }}
          />
          {saveError ? <Notice tone="bad" kicker={copy.common.problem} title={saveError} /> : null}
          <Notice
            title={words.pushRow}
            description={words.pushGoTo}
            actionLabel={copy.settings.title}
            actionGlyph="go"
            onAction={() => router.push('/settings')}
          />

          <View style={{ height: space.xl }} />
          <Divider />

          {/* `05` and LAST. `DESIGN.md`: the danger zone says where you end up,
              and it goes at the end. */}
          <SectionHeader n="05" label={words.leavingLabel} />
          <Text style={[type.heading, { color: colors.foreground }]}>{words.leavingTitle}</Text>
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
            {words.leavingLead}
          </Text>

          {previewError ? (
            <View style={{ marginTop: space.md }}>
              <Notice
                tone="warn"
                kicker={copy.common.problem}
                title={previewError}
                actionLabel={words.retry}
                onAction={() => void openDangerZone()}
              />
            </View>
          ) : null}

          {preview ? (
            <View style={{ marginTop: space.md }}>
              {previewLines(preview, words).map((line) => (
                <Row key={line.key} label={line.label} value={line.value} stacked={false} />
              ))}
              {preview.has_subscription ? (
                <Notice tone="warn" title={words.previewSubscription} />
              ) : null}
              {preview.spots_kept > 0 ? <Notice title={words.previewSpotsNote} /> : null}
              {preview.blocked_by ? (
                <Notice tone="bad" kicker={copy.common.problem} title={words.blocked} />
              ) : null}
              {deleteError ? (
                <Notice tone="bad" kicker={copy.common.problem} title={deleteError} />
              ) : null}
            </View>
          ) : null}

          <View
            style={{
              flexDirection: 'row',
              flexWrap: 'wrap',
              gap: space.sm,
              marginTop: space.md,
            }}
          >
            {asking ? (
              <>
                <StudioButton
                  label={busy ? words.deleting : words.confirm}
                  variant="danger"
                  busy={busy}
                  // The button stays inert until the preview has ARRIVED and says
                  // this deletion is possible. Confirming blind is the one thing
                  // this block may not allow.
                  disabled={!canDelete(preview)}
                  onPress={confirmDeletion}
                />
                {/* The second half of a confirm pair: rule (c) leaves that at the quiet
                level, so the destructive half is the only thing framed. */}
                <StudioButton
                  label={words.cancel}
                  variant="quiet"
                  onPress={() => {
                    setAsking(false);
                    setPreview(null);
                    setPreviewError(null);
                    setDeleteError(null);
                  }}
                />
              </>
            ) : (
              <StudioButton
                label={words.open}
                variant="danger"
                onPress={() => void openDangerZone()}
              />
            )}
          </View>
          {asking && preview === null && previewError === null ? (
            <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
              {words.previewLoading}
            </Text>
          ) : null}
        </>
      ) : null}
    </Screen>
  );
}
