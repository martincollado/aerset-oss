// SPDX-License-Identifier: AGPL-3.0-or-later
import Constants from 'expo-constants';
import * as Linking from 'expo-linking';
import { type Href, useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { Alert, Platform, View } from 'react-native';
import { guardRow, guardRowState } from '@/auth/guard';
import { hostKey } from '@/auth/storage';
import { disablePush, enablePush, forgetThisPhone, readPushFacts } from '@/notices/push';
import { type PushState, pushRow, pushState } from '@/notices/push-state';
import { useSession } from '@/session/SessionProvider';
import { roleLabel } from '@/settings/role';
import {
  type BuildFacts,
  buildNumberOf,
  serverFlavour,
  serverName,
  versionOf,
} from '@/settings/server';
import { endUpdates, storedWalk } from '@/spots/recorder/session';
import { useTheme } from '@/theme/useTheme';
import { Notice, PageHeader, Row, Screen, SectionHeader, StudioButton, StudioHeader } from '@/ui';

/**
 * The studio, the server, this build — and «desenlazar».
 *
 * The register is `/studio/cuenta`: what belongs to the PERSON and to the device
 * in front of them, in rows, with the one irreversible action under its own
 * section and behind a confirmation. What is NOT here is anything of the
 * organisation's — the plan, the portfolio, the members — which lives in Ajustes
 * on the web and is not a decision anybody takes in a field.
 *
 * ## Three things this screen is the only place to read
 *
 * - **The full studio name.** The crumb at the top truncates it (that is
 *   `StudioHeader`'s written decision, and the web's), so the only place the
 *   whole of «Cierzo Films — Producción Aérea del Cantábrico» is legible is this
 *   row, where it is prose and wraps.
 * - **Which credential this phone holds.** Its id, never its token — the
 *   plaintext exists in exactly one response, the one that mints it, and this
 *   app keeps it only to present it. With no id the phone cannot revoke itself
 *   (`deep-link.ts`), and that is said HERE rather than only in the warning
 *   after somebody has already unlinked.
 * - **Which build is installed**, which is the first question of any report
 *   about a phone.
 */
export default function SettingsScreen() {
  const { state, copy, baseUrl, client, unlink, canGuard, setGuard } = useSession();
  const { space } = useTheme();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [guardBusy, setGuardBusy] = useState(false);
  const [warning, setWarning] = useState<string | null>(null);
  /** `null` while the OS and the API have not both answered yet. */
  const [push, setPush] = useState<PushState | null>(null);
  /** A route recording half done on this phone: unlinking keeps it, and says so. */
  const [walkPending, setWalkPending] = useState(false);
  const [pushBusy, setPushBusy] = useState(false);

  /**
   * The state of «Avisos en este teléfono»: three facts from the OS and two from
   * the API, folded by `pushState` (issue #263).
   *
   * Re-read on FOCUS, like every screen of this app, and for a reason of its own
   * here: somebody who goes to the phone's own settings to allow notifications
   * comes back to this screen, and a row that still said «el teléfono no los
   * permite» would be the app contradicting the OS.
   */
  const readPush = useCallback(async () => {
    try {
      const { data } = await client.GET('/v1/devices/push-token');
      const facts = await readPushFacts(data?.registered ?? false, data?.notices_by_push ?? true);
      setPush(pushState(facts));
    } catch {
      // No line, or a credential that is not a device's. The row then reports what
      // the OS says and «not registered», which is true: nothing is listening.
      const facts = await readPushFacts(false, true);
      setPush(pushState(facts));
    }
  }, [client]);

  useFocusEffect(
    useCallback(() => {
      void readPush();
      void storedWalk()
        .then((walk) => setWalkPending(walk !== null))
        .catch(() => setWalkPending(false));
    }, [readPush]),
  );

  async function togglePush(on: boolean) {
    setPushBusy(true);
    // `ask: true`: this is a button somebody pressed, which is the only place in
    // the app that may open the OS's dialogue.
    if (on) await enablePush(client, { ask: true });
    else await disablePush(client);
    await readPush();
    setPushBusy(false);
  }

  const linked = state.status === 'linked' ? state : null;
  const role = roleLabel(linked?.role ?? null, copy.roles);

  /**
   * The row «Pedir Face ID al abrir» (carril A5 of the access dossier).
   *
   * The state is folded by a PURE module, exactly as the push row is, so what
   * each of the four cases says lives where a test can reach it without a native
   * module. The row is not drawn at all on the web — there is no keychain there
   * to put a biometric in front of — and it IS drawn, disabled and with the
   * reason, on a handset that cannot authenticate: «is my credential behind Face
   * ID?» deserves an answer, and «no, and here is why» is one.
   */
  const guardState = guardRowState({
    web: Platform.OS === 'web',
    can: canGuard,
    guard: linked?.guard ?? null,
  });
  const guard = guardRow(guardState, Platform.OS, copy.guard);

  async function toggleGuard(on: boolean) {
    setGuardBusy(true);
    // Rewriting the keychain entry is the ONLY way to flip
    // `requireAuthentication`, and it is done from the token already in memory,
    // so nobody is asked for a face twice in one session.
    await setGuard(on);
    setGuardBusy(false);
  }

  /**
   * WHICH BUILD is installed, read field by field from `expo-constants` and
   * folded by a PURE module (`src/settings/server.ts`), like the push row and
   * the guard row above.
   *
   * **The native numbers come FIRST since wave 87, and that is a correction.**
   * This screen used to read only `Constants.expoConfig.ios.buildNumber` — the
   * MANIFEST's — with the reasoning that `nativeBuildVersion` is Expo Go's own
   * build number and therefore a true figure about the wrong application. That
   * is right about `expo-application`'s field and wrong about this one:
   * `Constants.platform.ios.buildNumber` is `null` inside Expo Go (read from
   * that module's types) and «will never change for a given native binary»
   * everywhere else, which is exactly the question a report about a phone opens
   * with. And the refusal cost something real: `app.json` sets no build number
   * on purpose (`cli.appVersionSource: "remote"` plus `autoIncrement` keep it on
   * EAS), so the row printed an em dash on every TestFlight build ever shipped.
   */
  const buildFacts: BuildFacts = {
    version: Constants.expoConfig?.version,
    nativeIosBuild: Constants.platform?.ios?.buildNumber,
    nativeAndroidBuild: Constants.platform?.android?.versionCode,
    manifestIosBuild: Constants.expoConfig?.ios?.buildNumber,
    manifestAndroidBuild: Constants.expoConfig?.android?.versionCode,
  };
  const version = versionOf(buildFacts) ?? '—';
  const build = buildNumberOf(buildFacts) ?? '—';
  /**
   * WHICH SERVER this build talks to, NAMED (wave 87). Derived from the
   * session's own `baseUrl`, like the credential's host two rows below, so the
   * three rows cannot contradict each other — and never from a second read of
   * the environment.
   */
  const server = serverName(serverFlavour(baseUrl), copy.settings);

  function confirmUnlink() {
    Alert.alert(
      copy.settings.confirmTitle,
      // Unlinking does NOT discard a route recording (it is kept, stamped with the
      // account that started it, and only that account can resume it): somebody
      // who unlinks to link the SAME account again must not lose forty minutes of
      // walking. What it must do is say so, because the other reading — «unlink
      // wipes the phone» — is what the person expects of the sentence above.
      walkPending
        ? `${copy.settings.confirmBody}\n\n${copy.settings.confirmWalk}`
        : copy.settings.confirmBody,
      [
        // Two buttons of IDENTICAL weight — `DESIGN.md`'s AEPD rule: this exists
        // to obtain a DECISION and not a yes. Neither carries `style: 'cancel'`
        // nor `style: 'destructive'`, because iOS renders the first in bold and
        // the second in red, and either of those turns the pair into a default
        // plus an exception. Each names its own action instead of «Cancelar».
        { text: copy.settings.confirmKeep, style: 'default' },
        { text: copy.settings.confirmUnlink, style: 'default', onPress: runUnlink },
      ],
    );
  }

  function runUnlink() {
    setBusy(true);
    // The handset stops being rung BEFORE the credential goes. The cascade of
    // migration 0118 does not cover this, and that is not an oversight: unlinking
    // REVOKES the credential and revoking deliberately keeps the row, so what
    // protects a revoked phone on the server is the JOIN inside
    // `app_platform_push_tokens()`. This is the fast path and it is best-effort —
    // a phone with no line still has to be able to unlink.
    //
    // The RADIO stops too, and the recording does not: a walk left recording keeps
    // a foreground service filing fixes, and after the unlink there is no account
    // for them to belong to. The half-done walk itself stays on the phone.
    void endUpdates()
      .catch(() => undefined)
      .then(() => forgetThisPhone(client))
      .catch(() => undefined)
      .then(() => unlink())
      .then((outcome) => {
        setBusy(false);
        // The phone is wiped either way. What changes is whether the studio's
        // list still holds a live credential, and that is said out loud rather
        // than left as a silent half-success.
        if (outcome.revoked) router.replace('/link');
        else setWarning(copy.settings.unlinkLocalOnly);
      });
  }

  return (
    <Screen header={<StudioHeader studio={linked?.studio ?? null} />}>
      <PageHeader n="01" kicker={copy.settings.kicker} title={copy.settings.title} />

      {/* A studio's name is PROSE and reads worse in the monospace; the role is
          a word too. The address, the version and the credential's id are things
          an operator transcribes into a ticket, which is what `DESIGN.md`
          reserves the mono for. */}
      <Row label={copy.settings.studio} value={linked?.studio ?? '—'} mono={false} />
      <Row label={copy.settings.role} value={role.text} mono={role.code} />
      <Row label={copy.settings.server} value={baseUrl} />
      {/* The NAME of that address (wave 87). Both distributions of this app
          arrive through TestFlight — `eas.json` points `testflight` at staging
          and `production` at production — so «which of the two is installed»
          is a question somebody really asks, and until now the only answer on
          screen was a hostname they had to remember the mapping for. It is
          prose and not mono: it is a word, not a figure to transcribe. */}
      <Row label={copy.settings.serverKind} value={server} mono={false} stacked={false} />
      <Row label={copy.settings.version} value={version} stacked={false} />
      <Row label={copy.settings.build} value={build} stacked={false} />
      <Row label={copy.settings.credential} value={linked?.tokenId ?? '—'} />
      {linked && !linked.tokenId ? (
        <Notice tone="warn" title={copy.settings.credentialNone} />
      ) : null}
      {/* WHOSE this credential is (wave 76a). The `Servidor` row above already
          prints the whole address; this one prints the HOST, which is the key
          the keychain actually files the credential under, and the line below it
          says the two builds do not tread on each other. Without them, somebody
          who installs the other TestFlight build reads a fresh link screen as
          «it forgot me again» — which is exactly what it used to be, and is now
          the app pointing somewhere else and saying so.

          The host is derived from the session's own `baseUrl` and not from a
          second read of the environment, so the two rows CANNOT disagree, which
          is the only way a screen that prints one fact twice stays honest. */}
      {linked ? (
        <>
          <Row label={copy.settings.credentialHost} value={hostKey(baseUrl)} />
          <Notice title={copy.settings.credentialHostExplained} />
        </>
      ) : null}

      <View style={{ height: space.xl }} />

      {/* `02` · Whether this handset rings (issue #263). It sits ABOVE the
          section that closes the door, because it is the only reversible thing on
          this screen and the danger block has to stay last. */}
      <SectionHeader n="02" label={copy.notices.title} />
      {(() => {
        // `null` is «not asked yet», which lasts one frame and must not be painted
        // as «apagados»: a row that says a channel is off before it has looked is
        // a row somebody acts on.
        if (push === null) return <Row label={copy.notices.pushRow} value="…" mono={false} />;
        const row = pushRow(push, copy.notices);
        return (
          <>
            <Row label={copy.notices.pushRow} value={row.value} mono={false} />
            {row.explain ? <Notice title={row.explain} /> : null}
            {row.action ? (
              <StudioButton
                label={pushBusy ? copy.notices.pushBusy : row.action}
                // `row` and not `default`: this is an action belonging to a row,
                // and it is not the thing this screen exists for.
                variant="row"
                busy={pushBusy}
                // `denied` is the one state whose fix is not in this app, and the
                // row says so: the button leaves for the OS. Everything else is
                // the switch. Read from the row and never re-derived here, or the
                // state machine would be written twice.
                onPress={() =>
                  row.opensSettings ? void Linking.openSettings() : void togglePush(!row.on)
                }
                style={{ alignSelf: 'flex-start' }}
              />
            ) : null}
          </>
        );
      })()}

      {/* The lock in front of the credential, inside the same section: a phone
          that rings and a phone that asks for a face are two properties of THIS
          handset, and they are the only two reversible things on this screen.
          Nothing is drawn while the state is `elsewhere` — see `guardRowState`. */}
      {guardState === 'elsewhere' ? null : (
        <>
          <View style={{ height: space.md }} />
          <Row label={guard.label} value={guard.value} mono={false} />
          {guard.explain ? <Notice title={guard.explain} /> : null}
          {guard.action ? (
            <StudioButton
              label={guardBusy ? copy.guard.busy : guard.action}
              // `row` and not `default`: it belongs to a row, and it is not the
              // thing this screen exists for.
              variant="row"
              busy={guardBusy}
              onPress={() => void toggleGuard(!guard.on)}
              style={{ alignSelf: 'flex-start' }}
            />
          ) : null}
        </>
      )}

      <View style={{ height: space.xl }} />

      {/* `03` · The four screens that belong to the PERSON and to what the studio
          pays for, reached from here because the web reaches them from an account
          menu this app does not have. Cuenta and Bolsa also have their row in the
          studio's index (`src/studio/sections.ts`); Plan and Soporte have no other
          door at all, which is why this block is the one that cannot be left out.
          It sits ABOVE the danger zone, which stays last.

          Wave 69m FRAMED them. They used to be quiet — four grey words stacked
          under a kicker, indistinguishable from the sentences on the rest of this
          screen, which is precisely the defect the owner named. Every one of them
          goes to another screen of this app, so rule (b) makes them framed
          secondaries with «→». They are `outline` and not `row` because they are
          not rows of a list: there is no list here, there are four doors.

          The `as Href` is the cast `app/(app)/studio/index.tsx` already explains:
          `expo-router`'s typed hrefs come out of `.expo/types/router.d.ts`, which
          is GENERATED by Metro and git-ignored, so it does not exist on a fresh
          clone or in CI and describes whichever screens happen to be on disk. */}
      <SectionHeader n="03" label={copy.account.linksLabel} />
      <StudioButton
        label={copy.account.title}
        variant="outline"
        glyph="go"
        onPress={() => router.push('/studio/cuenta' as Href)}
        style={{ alignSelf: 'flex-start' }}
      />
      <StudioButton
        label={copy.plan.title}
        variant="outline"
        glyph="go"
        onPress={() => router.push('/studio/plan' as Href)}
        style={{ alignSelf: 'flex-start' }}
      />
      <StudioButton
        label={copy.jobs.title}
        variant="outline"
        glyph="go"
        onPress={() => router.push('/studio/bolsa' as Href)}
        style={{ alignSelf: 'flex-start' }}
      />
      <StudioButton
        label={copy.support.title}
        variant="outline"
        glyph="go"
        onPress={() => router.push('/studio/soporte' as Href)}
        style={{ alignSelf: 'flex-start' }}
      />
      {/* «Usuarios bloqueados» (App Review guideline 1.2, wave 76b). A fifth
          door in the same block and one that is NOT of the studio: it is the
          only way back from a block, and `community_blocks` hangs off a person
          and not off a tenant (migration 0121), so nobody else in the studio can
          read it. Its address has no `(app)` in it because the screen is on the
          ROOT stack — a file under `(app)/` would become a sixth tab, which is
          the reason `app/notices.tsx` lives where it does. Hence no `as Href`
          either: `/blocked` is a static route expo-router's generated types know
          about, unlike the `/studio/…` ones above. */}
      <StudioButton
        label={copy.settings.blocked}
        variant="outline"
        glyph="go"
        onPress={() => router.push('/blocked')}
        style={{ alignSelf: 'flex-start' }}
      />

      <View style={{ height: space.xl }} />

      <SectionHeader n="04" label={copy.settings.phone} />
      {warning ? <Notice tone="warn" kicker={copy.common.problem} title={warning} /> : null}
      {/* Grey and no fill: nothing here is broken and nothing stops anybody
          flying — it is a door that closes. The weight is carried by the
          confirmation, exactly as the studio's danger zone does it. */}
      <Notice title={copy.settings.unlinkExplained} />
      <StudioButton
        label={busy ? copy.settings.unlinking : copy.settings.unlink}
        variant="rowDanger"
        busy={busy}
        onPress={confirmUnlink}
        style={{ alignSelf: 'flex-start' }}
      />
    </Screen>
  );
}
