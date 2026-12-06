// SPDX-License-Identifier: AGPL-3.0-or-later
import * as Location from 'expo-location';
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import {
  formatPoint,
  hourKey,
  hourNow,
  type WeatherForecast,
  weatherSentence,
  weatherTone,
} from '@/fly/point';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { type Coordinate, panelNumeral } from '@/today/panel';
import { Card, Notice, Row, SectionHeader } from '@/ui';

/**
 * `03 · AQUÍ Y AHORA` — the weather verdict and the Kp over the point that is
 * going to be flown.
 *
 * ## Which point, and why it is not the phone's first
 *
 * The shoot's location comes first (`@/today/panel::shootPoint`). This block is
 * read at seven in the morning, in a kitchen, before driving: the weather over
 * the kitchen is not the weather over La Magdalena, and a panel that answered
 * about the kitchen would be confidently wrong in the one place somebody decides
 * whether to load the van. The phone's own fix is the FALLBACK — for a location
 * with no coordinates written down, and for a day with no shoot at all, when
 * «where I am standing» is the only point there is.
 *
 * ## The point ARRIVES, and this block stopped asking for it (wave 70)
 *
 * It used to take the shoot's `location_id` and read `GET /v1/locations/{id}` for
 * two numbers, because `ShootDetailOut` carried a name and an id and no
 * coordinate. Contract 1.9.0 puts `location_lat`/`location_lon` on the shoot
 * itself, in the LISTING as well as the detail, so the panel is handed the point
 * the screen above it already has: one read fewer on the app's home screen, and
 * one fewer thing that can fail between opening the app and reading the weather.
 * A `null` pair is the ORDINARY case — a location written down by name and never
 * pinned — and it falls through to the phone exactly as a location with no
 * coordinates used to.
 *
 * ## The permission is NOT asked for here
 *
 * `getForegroundPermissionsAsync` and never `request…`: this is the app's home
 * screen and the first thing it does cannot be a system dialog nobody has been
 * given a reason for — the trap `/fly` writes down («un diálogo que aparece antes
 * de que nadie haya leído nada es un diálogo que se deniega»). With no permission
 * the block says what it does not know and points at `/fly`, which is the screen
 * that explains why it wants the position and asks for it.
 *
 * ## Nothing here judges the weather
 *
 * The verdict is `WeatherForecast.window` — `flight_conditions.assess` over the
 * hour asked for — and the sentence, its tone and its ceiling travel VERBATIM
 * from `copy.fly`. Two rows and not five: the panel says whether to look closer,
 * and `/fly` is where closer is. The Kp keeps its own «sin dato», which is not a
 * zero — a zero is the calmest reading the scale has.
 */
type Source = 'shoot' | 'phone';

export function HereNow({
  at: fromShoot,
  revision,
  onTransport,
}: {
  /**
   * Where today's shoot falls, off its own row. `null` when there is no shoot,
   * and also when its location was never pinned — two facts that lead to the
   * same place here, which is the phone's own fix.
   */
  at: Coordinate | null;
  /** Bumped on focus and on pull. The read hangs off this and nothing else. */
  revision: number;
  onTransport: (failed: boolean) => void;
}) {
  const { client, copy } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [point, setPoint] = useState<Coordinate | null>(null);
  const [source, setSource] = useState<Source>('phone');
  const [weather, setWeather] = useState<WeatherForecast | null>(null);
  const [noPoint, setNoPoint] = useState(false);
  const [failed, setFailed] = useState(false);

  /**
   * The hour over the point. ONE read now that the point arrives with the shoot;
   * everything that can go wrong is caught, because this block failing must not
   * take the four beside it down.
   */
  const read = useCallback(async () => {
    let at: Coordinate | null = fromShoot;
    let from: Source = 'shoot';
    let transport = false;

    if (!at) {
      from = 'phone';
      try {
        const granted = await Location.getForegroundPermissionsAsync();
        if (granted.granted) {
          const fix = await Location.getCurrentPositionAsync({
            accuracy: Location.Accuracy.Balanced,
          });
          at = { lat: fix.coords.latitude, lon: fix.coords.longitude };
        }
      } catch {
        // No fix indoors is the ordinary case, not an error path.
      }
    }

    setSource(from);
    setPoint(at);
    setNoPoint(at === null);
    if (!at) {
      setWeather(null);
      setFailed(false);
      onTransport(transport);
      return;
    }

    const key = hourKey(new Date());
    try {
      const { data } = await client.GET('/v1/geo/weather', {
        params: {
          query: {
            lat: at.lat,
            lon: at.lon,
            date: key.date,
            // The hour's own window, so `window` is the assessment of the hour
            // somebody is standing in. Without the three the field comes back
            // `null` and this block would have to judge the numbers itself.
            start: key.hour,
            end: `${key.hour.slice(0, 2)}:59`,
          },
        },
      });
      setWeather(data ?? null);
      // «No lo hemos podido preguntar» and «la fuente contestó que no sabe» are
      // the same thing on screen: we do not know.
      setFailed(!data);
    } catch {
      transport = true;
      setWeather(null);
      setFailed(true);
    }
    onTransport(transport);
  }, [client, fromShoot, onTransport]);

  // `revision` is a TRIGGER and not an input: the effect does not read it, and
  // every bump of it — a focus, a pull — is what has to make this block fresh.
  // Removing it would leave the block frozen at whatever it read on mount, which
  // is precisely the failure `field.tsx` writes down about a phone not reloading.
  // biome-ignore lint/correctness/useExhaustiveDependencies: see just above.
  useEffect(() => {
    void read();
  }, [read, revision]);

  const window = weather?.window ?? null;
  const kp = weather?.planetary_kp ?? null;
  const now = hourNow(weather, hourKey(new Date()));

  return (
    <View style={{ marginBottom: space.xl }}>
      <SectionHeader
        n={panelNumeral('here')}
        label={copy.today.hereLabel}
        actionLabel={copy.today.openFly}
        // The point travels: `/fly` reads `?lat&lon` since wave 68 and names it
        // in its own `02` section. It matters most exactly where this block is
        // about the SHOOT's location and not about this phone — without it, the
        // shortcut opened a screen answering a different question in silence.
        onAction={() =>
          router.push(point ? `/(app)/fly?lat=${point.lat}&lon=${point.lon}` : '/(app)/fly')
        }
      />

      {noPoint ? (
        <Notice
          tone="neutral"
          kicker={copy.today.hereLabel}
          title={copy.today.hereNoPoint}
          description={copy.today.hereNoPointBody}
        />
      ) : failed ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={copy.today.hereFailed}
          description={copy.today.hereFailedBody}
          actionLabel={copy.today.retry}
          onAction={() => void read()}
        />
      ) : (
        <>
          {/* Where the answer is ABOUT, said before the answer. A verdict with no
              point attached is a verdict about nowhere. */}
          {point ? (
            <Text style={[type.metaXs, { color: colors.mutedForeground, marginBottom: space.md }]}>
              {source === 'shoot' ? copy.today.herePointShoot : copy.today.herePointPhone}
              {' · '}
              {formatPoint(point.lat, point.lon)}
            </Text>
          ) : null}

          {window ? (
            <Notice
              tone={weatherTone(window.worst)}
              kicker={copy.fly.weatherVerdictKicker}
              title={weatherSentence(window.worst, {
                stop: copy.fly.weatherStop,
                caution: copy.fly.weatherCaution,
                clear: copy.fly.weatherClear,
              })}
            />
          ) : null}

          <Card>
            <Row
              label={copy.fly.wind}
              value={
                now?.wind_ms === null || now?.wind_ms === undefined ? '—' : `${now.wind_ms} m/s`
              }
            />
            <Row
              label={copy.fly.kp.label}
              value={
                kp?.available && kp.kp !== null && kp.kp !== undefined
                  ? `Kp ${Number.isInteger(kp.kp) ? kp.kp : kp.kp.toFixed(2)}`
                  : copy.fly.kp.unavailableLabel
              }
              divider={false}
            />
          </Card>

          {/* The ceiling travels with the figures, verbatim. A panel that printed
              a verdict without it would be a go/no-go, which this product does
              not give. */}
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
            {copy.fly.weatherCeiling}
          </Text>
        </>
      )}
    </View>
  );
}
