// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useState } from 'react';
import { View } from 'react-native';
import { refusalText } from '@/api/client';
import { publicReplayUrl } from '@/replay/url';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { Notice, StudioButton } from '@/ui';
import { ensureShare } from './api';
import { type ShareSheet, systemShareSheet } from './sheet';

/**
 * «COMPARTIR», on a flight's sheet: one framed action and everything behind it.
 *
 * It is a component and not three `useState`s inside `flights/[id].tsx` for one
 * reason worth naming: the sheet is a screen five other lanes read, and a
 * feature that needs a busy flag, a refusal line and a system dialog has no
 * business spreading those three across somebody else's file. What that screen
 * gains is two lines.
 *
 * ## Reuse, and why the button does not always mint
 *
 * `ensureShare` reads the flight's links first and re-offers the one this phone
 * can still open. Pressing «Compartir» twice must not leave two live links
 * behind — the API allows five per flight, and a screen that minted on every tap
 * would make that ceiling look like the bug it is not.
 *
 * ## The refusal is the API's own sentence
 *
 * `flight_share.no_telemetry`, `flight_share.too_many` and
 * `flight_share.pilot_not_visible` all come back as RFC 7807 with the line
 * already written in the reader's language. Showing ours over theirs would turn
 * «ya tienes cinco enlaces vivos de este vuelo» into «no hemos podido».
 */
export function ShareAction({
  flightId,
  /** The system sheet. A parameter so a test can watch what was offered. */
  sheet = systemShareSheet,
}: {
  flightId: string;
  sheet?: ShareSheet;
}) {
  const { client, copy, queueStorage } = useSession();
  const { space } = useTheme();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const offer = useCallback(async () => {
    setBusy(true);
    setError(null);
    const made = await ensureShare({ client, storage: queueStorage, flightId });
    setBusy(false);
    if (!made.ok) {
      setError(
        made.offline ? copy.common.networkDown : refusalText(made.detail, copy.share.failed),
      );
      return;
    }
    const url = publicReplayUrl({ token: made.value.token, url: made.value.share.url });
    if (!url) {
      // A link exists and this build cannot say where it opens. Saying so is the
      // only honest end: handing somebody `/p/vuelo/…` with no host is worse.
      setError(copy.replay.noBase);
      return;
    }
    await sheet({ url, message: copy.share.message, title: copy.share.dialogTitle });
  }, [client, copy, flightId, queueStorage, sheet]);

  return (
    <View>
      {/* Framed and with «↓» since wave 69m: what happens next is a system share
        sheet handing a link over, which is not navigation and is not a «no»
        answer either — the two things the quiet level is left for. */}
      <StudioButton
        label={busy ? copy.share.preparing : copy.share.action}
        variant="outline"
        glyph="down"
        busy={busy}
        onPress={() => void offer()}
      />
      {error ? (
        <View style={{ marginTop: space.sm }}>
          <Notice tone="bad" kicker={copy.common.problem} title={error} />
        </View>
      ) : null}
    </View>
  );
}
