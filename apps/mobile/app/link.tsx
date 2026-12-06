// SPDX-License-Identifier: AGPL-3.0-or-later
import { CameraView, useCameraPermissions } from 'expo-camera';
import Constants from 'expo-constants';
import * as Linking from 'expo-linking';
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Platform, StyleSheet, Text, TextInput, View } from 'react-native';
import { attestationSupport } from '@/auth/attest';
import { type DeviceLink, parseDeviceLink } from '@/auth/deep-link';
import { webCredentialShouldWarn } from '@/auth/storage';
import { useSession } from '@/session/SessionProvider';
import { type BuildFacts, buildLine, serverLine } from '@/settings/server';
import { useTheme } from '@/theme/useTheme';
import { Divider, Notice, PageHeader, Screen, SectionHeader, StudioButton } from '@/ui';

/**
 * The credential a link carries, which is the thing that must not be spent
 * twice. The KEY and not the address: the studio prints `aerset://link?code=…`
 * and Expo Go hands the same act over as `exp://…/--/link?code=…`, and two
 * spellings of one code are one act.
 */
function linkKey(device: DeviceLink): string {
  return device.kind === 'code' ? `code:${device.code}` : `legacy:${device.token}`;
}

/**
 * THE LINKS THE OPERATING SYSTEM HAS ALREADY HANDED THIS PROCESS.
 *
 * **A module constant and not a `useRef`, and that is the whole fix of carril
 * 80e.** What was here before was a ref, so it lived and died with ONE mount of
 * this screen — and the address does not:
 *
 * `Linking.useURL()` reads `Linking.getInitialURL()` on every mount, and on iOS
 * that call answers `bridge.launchOptions[UIApplicationLaunchOptionsURLKey]`
 * (`RCTLinkingManager.mm`, read in `react-native` 0.86.3 rather than assumed).
 * **That value is never cleared**: for the whole life of the process, every new
 * mount of this screen is handed the link the app was cold-started with, again.
 * A ref cannot see that, because a ref is exactly what a new mount does not
 * share.
 *
 * ## What it cost, measured on the iPhone 17 Pro Max simulator on 2026-09-12
 *
 * - **Two or three `POST /v1/link/challenge` and two `POST /v1/link/exchange`
 *   from ONE `xcrun simctl openurl`** (carril 80a's finding): the fork
 *   (`app/index.tsx`) resolves `anonymous` and redirects to `/link` while the
 *   deep link is already mounting it, the second mount is handed the same code,
 *   and the two exchanges race. Both won — `12:49:41.906` and `12:49:41.916`,
 *   two `200`s for a code that is single-use — so the phone ended up holding one
 *   family and the studio holding two, and the next rotation died with
 *   `refresh_refused reason=reused`: carril B3 revoking the family because two
 *   rotations of one secret are what a COPIED credential looks like.
 * - **And it fires with nobody touching anything**: link, then «Desenlazar este
 *   móvil», and this screen comes back — a new mount, the same launch URL, a
 *   `POST /v1/link/challenge` and a `POST /v1/link/exchange` with the spent code
 *   at `13:23:22`, both `401`, and a red «Ese enlace ya no vale» on a screen the
 *   person had just arrived at.
 *
 * So the memory has to have the same scope as the thing it is guarding against,
 * which is the PROCESS. It is keyed by the credential (`linkKey`) and not by the
 * URL for the reason that function gives.
 *
 * **It does not apply to a link typed or scanned by hand.** An address the OS
 * hands over arrives on its own and may arrive again by itself; a paste and a
 * scan are somebody pressing something, and a screen that silently ignores a
 * press is worse than the round trip it saves. Those are held by `acting` below,
 * which is enough: a link the studio refuses is refused again with the same
 * sentence, and a link that worked has already left this screen.
 */
const delivered = new Set<string>();

/**
 * ONE act at a time, whatever fired it.
 *
 * The module-level heir of the `useRef` wave 76 put in front of the camera
 * (`8862bb0`): the viewfinder fires `onBarcodeScanned` on every frame the code
 * is in view and `busy` is React state, so between the frame that scans and the
 * render that flips the flag every callback would run `link()` again — measured
 * on a real iPhone on 2026-09-11 as Face ID asking in a loop. It is a module
 * variable for the same reason the set above is: **two MOUNTS of this screen are
 * two refs and one API**, and the exchange that must not happen twice is the
 * API's.
 *
 * On the OS path it is the BELT and not the buckle, and that was measured rather
 * than assumed: with this back as a `useRef`, the two cases below stay green,
 * because `delivered` already refuses the second mount before this is read. What
 * it holds on its own is the viewfinder — and a press racing a delivery, which is
 * the one shape neither of those two guards covers.
 */
let acting = false;

/**
 * «Enlazar la app» — the only way in.
 *
 * The credential is minted on the web, at `/studio/ajustes → Enlazar la app del
 * móvil`, which prints it as a `aerset://link?token=…&id=…` and as a QR of that
 * same string. Here it arrives either through the camera or pasted; both end in
 * `parseDeviceLink`, so there is one reader and not two.
 *
 * ## Pasting comes FIRST, and that is not a preference
 *
 * The studio's own copy leads with the code, because on a computer the QR is
 * right there. On this side the two halves are not equally available: a simulator
 * has no camera, `expo start --web` has no camera, and a phone whose owner said
 * no to the permission has no camera either — while the link printed under the QR
 * always works. So the paste field is a section of its own with its own action,
 * and the camera is the second half, folded away until somebody asks for it.
 *
 * ## Why this screen carries NO numeral
 *
 * `DESIGN.md`, the rule of issue #204: a screen may carry no numeral, and then no
 * section of it carries one either — an index that starts halfway is not an index.
 * This screen is one piece with two ways in, not a column of blocks.
 */
export default function LinkScreen() {
  const { copy, link, baseUrl } = useSession();
  const { colors, radius, space, type, font, touch, border } = useTheme();
  const router = useRouter();

  const [permission, requestPermission] = useCameraPermissions();
  const [scanning, setScanning] = useState(false);
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // «No connection» is not a bad credential and it does not get told like one:
  // `SessionProvider` already draws that line (a 401 against a `status` of
  // `null`), and it dies here in a notice that says what to check.
  const [offline, setOffline] = useState(false);

  // The link tapped on the phone itself. `useURL()` gives both the address the
  // app was COLD-started with and the ones that arrive while it is open, so the
  // studio's «abrir en el móvil» works in the two cases without a second reader
  // — and the cold-start half is handed over again at every mount, which is what
  // `delivered` above is for.
  const incoming = Linking.useURL();

  const acceptOnce = useCallback(
    async (device: DeviceLink) => {
      setBusy(true);
      setError(null);
      setOffline(false);
      const outcome = await link(device);
      setBusy(false);
      setScanning(false);
      if (outcome.ok) {
        router.replace('/(app)/flights');
        return;
      }
      // The provider answers with the sentence and not with a code, so the two
      // cases are told apart by comparing against the catalogue's own string —
      // which is the one it returns. Said out loud here because a comparison
      // against copy is the kind of thing that rots quietly: it holds because
      // there is ONE catalogue and the provider reads it from the same place.
      setOffline(outcome.detail === copy.common.networkDown);
      setError(outcome.detail);
    },
    [copy, link, router],
  );

  /**
   * One credential, one act.
   *
   * `by` is the door it came through and it decides ONE thing: whether the
   * process's memory of the links the OS has already delivered applies. It does
   * not apply to a press, and the module header says why.
   */
  const acceptDevice = useCallback(
    async (device: DeviceLink, by: 'hand' | 'os') => {
      const key = linkKey(device);
      // **The second delivery does nothing at all** — no request, no notice, no
      // second navigation. It is not a mistake anybody made and there is nothing
      // to tell them: the first delivery either linked this phone and left, or
      // said on this very screen why it could not.
      if (by === 'os' && delivered.has(key)) return;
      if (acting) return;
      if (by === 'os') delivered.add(key);
      acting = true;
      try {
        await acceptOnce(device);
      } finally {
        acting = false;
      }
    },
    [acceptOnce],
  );

  /** The two doors a person uses: the paste field and the viewfinder. */
  const accept = useCallback(
    async (url: string) => {
      const device = parseDeviceLink(url.trim());
      if (!device) {
        setOffline(false);
        setError(copy.link.invalidLink);
        setScanning(false);
        return;
      }
      await acceptDevice(device, 'hand');
    },
    [acceptDevice, copy],
  );

  useEffect(() => {
    // An address that is NOT ours dies here in silence and never as «ese enlace
    // no es de Aerset»: `useURL()` hands over everything the OS opened this
    // process with, and in development that is routinely the dev client's own
    // `aerset://expo-development-client/?url=…`. A refusal belongs to somebody
    // who pasted something, which is the branch above.
    const device = incoming ? parseDeviceLink(incoming) : null;
    if (!device) return;
    void acceptDevice(device, 'os');
  }, [incoming, acceptDevice]);

  // Read once per render and not inside the markup: it depends on the platform
  // and on `__DEV__`, neither of which changes while this screen is mounted.
  const webNotice = webCredentialShouldWarn() ? copy.link.webCredentialNotice : null;
  // Carril C1. Same rule and same reason: whether this build can attest is a
  // property of the binary and of the device, so it is read once and never
  // awaited — a screen that had to ask before it could draw would flash the
  // wrong state first. It is a STATE and not an error, so it never blocks the
  // two ways in below.
  const cannotAttest = attestationSupport() !== 'available';
  /**
   * WHICH SERVER this build links against, and WHICH BUILD it is (wave 87).
   *
   * It is on THIS screen and not only in Ajustes because a link code is minted
   * by one server and is unknown to the other, and both distributions of this
   * app arrive through TestFlight: `eas.json` points the `testflight` profile at
   * staging and the `production` profile at production. So somebody holding a
   * phone in front of a laptop has to know which studio's QR to scan, and until
   * now the only thing that told them was the failure — «ese enlace ya no
   * vale», which reads as a broken code rather than as the wrong studio.
   *
   * Read once per render, like `cannotAttest` above and for the same reason:
   * neither the address nor the binary changes while this screen is mounted.
   */
  const buildFacts: BuildFacts = {
    version: Constants.expoConfig?.version,
    nativeIosBuild: Constants.platform?.ios?.buildNumber,
    nativeAndroidBuild: Constants.platform?.android?.versionCode,
    manifestIosBuild: Constants.expoConfig?.ios?.buildNumber,
    manifestAndroidBuild: Constants.expoConfig?.android?.versionCode,
  };
  const build = buildLine(buildFacts, copy.settings);
  const server = `${copy.link.server} · ${serverLine(baseUrl, copy.settings)}${
    build ? ` · ${build}` : ''
  }`;

  async function startScanning() {
    const granted = permission?.granted ? permission : await requestPermission();
    if (!granted?.granted) {
      setOffline(false);
      setError(copy.link.cameraDenied);
      return;
    }
    setError(null);
    setScanning(true);
  }

  return (
    <Screen edges={['top', 'bottom']}>
      <PageHeader kicker={copy.link.kicker} title={copy.link.title} />
      <Text style={[type.body, { color: colors.foreground, marginBottom: space.md }]}>
        {copy.link.intro}
      </Text>
      <Text
        style={[
          type.caption,
          { color: colors.mutedForeground, marginBottom: space.sm, fontFamily: font.mono },
        ]}
      >
        {copy.link.where}
      </Text>

      {/* Which server this build links against. Mono, like the address above
          it, because the host and the build number are figures somebody
          transcribes into a report; the sentence under it is prose. */}
      <Text style={[type.caption, { color: colors.foreground, fontFamily: font.mono }]}>
        {server}
      </Text>
      {/* PROSE, not `metaXs`: that style is mono uppercase, and a three-line
          sentence in caps is what `DESIGN.md` reserves the meta style against —
          seen on the simulator before it shipped. */}
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.xl }]}>
        {copy.link.serverNote}
      </Text>

      {/* A web build that does not remember the credential SAYS SO, before
          somebody links and finds out by reloading (carril A4 of the access
          dossier). `null` on every phone build and in development, so the
          screen renders nothing rather than a reassuring notice about a case
          that does not apply. `warn` and not `bad`: `destructive` in this system
          means «this stops you flying», and this does not — it means link on a
          phone if you want to stay linked. */}
      {webNotice ? <Notice tone="warn" title={webNotice} /> : null}

      {/* The device cannot prove it is our app (carril C1). `info` and never
          `warn`: nothing here is going wrong and nothing is at risk — a
          simulator, the web build, Expo Go and every Android handset live in
          this branch, which is most of the ways this app is ever run. Whether
          the studio ACCEPTS an unattested phone is the server's decision
          (`APP_ATTEST_REQUIRED`), so the copy says the phone will try and the
          studio will answer, rather than predicting a policy it cannot read. */}
      {cannotAttest ? (
        <Notice
          tone="info"
          kicker={copy.link.attestFallbackKicker}
          title={copy.link.attestFallbackBody}
        />
      ) : null}

      {error ? (
        offline ? (
          // `warn` and not `bad`: `destructive` in this system means «this stops
          // you flying», and having no line does not — it means try again. The
          // detail is what stops somebody going to check a credential that is
          // perfectly fine.
          <Notice
            tone="warn"
            kicker={copy.link.offlineKicker}
            title={error}
            description={copy.link.offlineBody}
          />
        ) : (
          <Notice tone="bad" kicker={copy.common.problem} title={error} />
        )
      ) : null}

      <SectionHeader label={copy.link.pasteAction} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.sm }]}>
        {copy.link.pasteHint}
      </Text>
      <TextInput
        value={typed}
        onChangeText={setTyped}
        placeholder={copy.link.pastePlaceholder}
        placeholderTextColor={colors.mutedForeground}
        autoCapitalize="none"
        autoCorrect={false}
        autoComplete="off"
        keyboardType="url"
        // The credential is a `aex_…` inside a URL: monospaced, because that is
        // what the brand reserves the mono for — «anything an operator might
        // transcribe» — and `TOUCH` tall, because 44 pt is the floor of this
        // platform and not a media query.
        style={{
          borderWidth: border.regular,
          borderColor: colors.input,
          borderRadius: radius.button,
          color: colors.foreground,
          backgroundColor: colors.card,
          minHeight: touch,
          paddingHorizontal: space.md,
          paddingVertical: space.sm,
          marginBottom: space.md,
          fontFamily: font.mono,
          fontSize: 13,
        }}
      />
      <StudioButton
        label={copy.link.submit}
        variant="default"
        onPress={() => void accept(typed)}
        disabled={!typed.trim()}
        busy={busy}
      />

      <Divider />

      <SectionHeader label={copy.link.scanSection} />
      {scanning ? (
        <>
          <View
            style={[
              styles.viewfinder,
              {
                borderRadius: radius.lg,
                borderColor: colors.border,
                borderWidth: border.regular,
                marginBottom: space.md,
              },
            ]}
          >
            <CameraView
              style={StyleSheet.absoluteFill}
              barcodeScannerSettings={{ barcodeTypes: ['qr'] }}
              onBarcodeScanned={({ data }) => {
                if (!busy) void accept(data);
              }}
            />
          </View>
          {/* A camera with no way back is a trap: on a simulator it is a black
              rectangle over the field that does work. */}
          <StudioButton
            label={copy.link.scanClose}
            variant="outline"
            onPress={() => setScanning(false)}
          />
        </>
      ) : (
        <>
          <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.sm }]}>
            {copy.link.scanHint}
          </Text>
          {/* The camera is not offered where there is none. On `expo start --web`
              —the way this app is exercised on a machine with no Xcode— pasting
              is the whole flow, and a button that opens a black rectangle would
              be worse than no button. */}
          {Platform.OS === 'web' ? null : (
            <StudioButton
              label={copy.link.scanAction}
              variant="outline"
              onPress={() => void startScanning()}
            />
          )}
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  viewfinder: { height: 260, overflow: 'hidden' },
});
