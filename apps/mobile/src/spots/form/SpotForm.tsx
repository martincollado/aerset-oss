// SPDX-License-Identifier: AGPL-3.0-or-later
import * as Location from 'expo-location';
import { type ReactElement, type ReactNode, useCallback, useEffect, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { refusalText } from '@/api/client';
import { parsePoint } from '@/fly/point';
import { MapPicker } from '@/map';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  CONTENT_MAX_WIDTH,
  Field,
  Kicker,
  Loading,
  MASTER_WIDTH,
  Notice,
  PageHeader,
  Row,
  SectionHeader,
  StudioButton,
  useLayout,
} from '@/ui';
import {
  draftFromSpot,
  emptyDraft,
  isRetryable,
  type Point,
  refusalCode,
  type SpotDetail,
  type SpotDraft,
  type SpotProblem,
  spotBody,
  toggleTerm,
  type Vocabulary,
  type VocabularyField,
  validate,
} from './model';

/**
 * PUBLICAR UN SPOT, Y CORREGIRLO — one component for the two screens.
 *
 * Mirrors `apps/web/src/pages/studio/spots/nuevo.astro` and
 * `[slug]/editar.astro` field for field, in the same order and with the same
 * numerals, because whoever corrects something looks for it where they wrote
 * it. It is one component for the same reason those two pages share one block
 * of copy: they are the same form, and two of them would be two places for the
 * access scale to drift.
 *
 * **Until wave 71 this was the ONE thing the phone handed to a browser**, and
 * `src/spots/links.ts` argued it: «eleven fields, seven controlled vocabularies
 * and a pin dragged over a photograph is not the same gesture on a phone». Two
 * of those three stopped being true on their own — `MapPicker` drops the pin
 * with a crosshair (wave 68m) and the vocabularies arrive translated — and the
 * third was never an argument about the phone, it was about this app carrying an
 * API credential and not a web session, so that browser could land on the
 * studio's login. The same hole `spotPanel` closed for reading, closed for
 * writing.
 *
 * ## The FRAME is the screen's, not this component's
 *
 * `SpotSheet`'s shape, and for the same reason: the crumb, the safe area and the
 * offline band belong to whatever mounts this — a pushed screen on a phone.
 * What this component owns is the form and the one write it makes.
 *
 * ## What an EDIT must never do
 *
 * `PUT /v1/spots/{id}` REPLACES the row, so the draft is seeded from the sheet
 * and every field of `SpotIn` travels on every save. `model.ts::draftFromSpot`
 * carries the argument and `model.test.ts` crosses the body against the
 * generated contract, which is what keeps it true when the contract grows.
 *
 * ## Nothing typed is lost by a failed save
 *
 * The draft is state and the refusal is a `Notice` above it. A screen that went
 * back to the list on a 422 would throw away eleven fields to report one.
 */
export type SpotFormFrame = (props: { offline: boolean; children: ReactNode }) => ReactElement;

/** The five groups the web paints under their own numerals, in its order. */
const GROUPS: {
  field: VocabularyField;
  n: string;
  group: 'droneTypes' | 'environment' | 'obstacles' | 'cautions' | 'bestTime';
}[] = [
  { field: 'drone_types', n: '05', group: 'droneTypes' },
  { field: 'environment', n: '06', group: 'environment' },
  { field: 'obstacles', n: '07', group: 'obstacles' },
  { field: 'cautions', n: '08', group: 'cautions' },
  { field: 'best_time', n: '09', group: 'bestTime' },
];

/** The problems a `Field` shows for itself. See `banner` below. */
const FIELD_PROBLEMS = new Set<SpotProblem>([
  'nameTooShort',
  'nameTooLong',
  'minutesUnreadable',
  'minutesOutOfRange',
]);

export function SpotForm({
  slug,
  initialPoint = null,
  onSaved,
  onCancel,
  frame,
}: {
  /** The spot to correct. Absent is the CREATE screen. */
  slug?: string;
  /** The pin this form arrived with — the phone's fix, or a suggestion's point. */
  initialPoint?: Point | null;
  /** Where to go once the row is written, by the slug the API answered with. */
  onSaved: (slug: string) => void;
  onCancel: () => void;
  frame: SpotFormFrame;
}) {
  const { client, copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const { isRegular } = useLayout();
  const words = copy.spotForm;
  const editing = Boolean(slug);

  const [draft, setDraft] = useState<SpotDraft>(() => emptyDraft(initialPoint));
  /**
   * Whether the address carried a point, frozen at mount.
   *
   * A screen composes `initialPoint` from its query parameters, so it is a new
   * object on every render: as an effect dependency it would ask the phone for
   * a fix on every keystroke. What the effect needs is the ANSWER, and the
   * answer cannot change while this form is mounted.
   */
  const [arrivedWithPoint] = useState(() => initialPoint !== null);
  const [spot, setSpot] = useState<SpotDetail | null>(null);
  const [vocabulary, setVocabulary] = useState<Vocabulary | null>(null);
  const [vocabularyFailed, setVocabularyFailed] = useState(false);
  const [loading, setLoading] = useState(editing);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [manual, setManual] = useState('');
  const [manualBad, setManualBad] = useState(false);
  const [locating, setLocating] = useState(false);
  const [locationNote, setLocationNote] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** The refusal's stable key, when it carried one. See `isRetryable`. */
  const [code, setCode] = useState<string | null>(null);
  /** Nothing is accused before the first press: a form that goes red while
   *  somebody is still typing the name is a form that shouts at correct work. */
  const [attempted, setAttempted] = useState(false);
  /** The last thing that touched the wire found no line. The band is the
   *  screen's, so it travels to the frame; the draft never moves. */
  const [offline, setOffline] = useState(false);

  const problems = validate(draft);
  const shown = attempted ? problems : [];
  const has = (problem: SpotProblem) => shown.includes(problem);

  const loadSpot = useCallback(async () => {
    if (!slug) return;
    setLoading(true);
    setLoadError(null);
    try {
      const answer = await client.GET('/v1/spots/{slug}', { params: { path: { slug } } });
      if (answer.error || !answer.data) {
        setLoadError(refusalText(answer.error, words.loadFailed));
        return;
      }
      // «Not yours» and «not there» read the same on purpose, which is the web's
      // own decision: another person's spot sheet does exist, the screen to
      // correct it does not.
      if (!answer.data.mine) {
        setLoadError(words.notFound);
        return;
      }
      setSpot(answer.data);
      setDraft(draftFromSpot(answer.data));
      setOffline(false);
    } catch {
      setLoadError(copy.common.networkDown);
      setOffline(true);
    } finally {
      setLoading(false);
    }
  }, [client, slug, words.loadFailed, words.notFound, copy.common.networkDown]);

  const loadVocabulary = useCallback(async () => {
    setVocabularyFailed(false);
    try {
      // The locale of the PAGE and never `Accept-Language`, which is what
      // `routes/spots.py` asks for: the keys are the stored values, so the
      // language only changes what is painted.
      const answer = await client.GET('/v1/public/spots/vocabulary', {
        params: { query: { locale } },
      });
      if (answer.error || !answer.data) {
        setVocabularyFailed(true);
        return;
      }
      setVocabulary(answer.data);
    } catch {
      setVocabularyFailed(true);
    }
  }, [client, locale]);

  // On MOUNT and not on focus: this screen is pushed once to write one row, and
  // re-reading while somebody is typing would replace the draft under a finger.
  useEffect(() => {
    void loadSpot();
    void loadVocabulary();
  }, [loadSpot, loadVocabulary]);

  /**
   * The pin the CREATE screen opens with, from where the phone is.
   *
   * Only when nothing arrived in the address — a suggestion's coordinate wins,
   * because a link is read ONCE and must not be replaced by wherever the phone
   * happens to be, which is the rule `/fly` already writes down. And only on
   * creating: an edit opens on the pin the spot already has.
   *
   * A refusal or a failed fix is SILENT here. The permission dialog is the same
   * one `MapPicker`'s «usar dónde estoy» raises, and somebody who says no to it
   * has said no to it — a red line at the top of a form they have not started
   * filling in is an error message about nothing.
   */
  useEffect(() => {
    if (editing || arrivedWithPoint) return;
    let alive = true;
    void (async () => {
      try {
        const permission = await Location.requestForegroundPermissionsAsync();
        if (!permission.granted || !alive) return;
        const fix = await Location.getCurrentPositionAsync({
          accuracy: Location.Accuracy.Balanced,
        });
        if (!alive) return;
        setDraft((current) =>
          current.point === null
            ? { ...current, point: { lat: fix.coords.latitude, lon: fix.coords.longitude } }
            : current,
        );
      } catch {
        // Said out loud in development and nowhere else, the rule
        // `SessionProvider.identify` already writes down.
        if (__DEV__) console.warn('spot form: no fix on open');
      }
    })();
    return () => {
      alive = false;
    };
  }, [editing, arrivedWithPoint]);

  /**
   * The take-off point from the phone's own fix.
   *
   * The SPOT's pin is `MapPicker`'s job — it has the crosshair, the map and its
   * own «usar dónde estoy» — and this is the second point, which the picker
   * draws and never edits. Standing on the clearing you take off from is the
   * case this exists for; anything else is the map or the manual field.
   */
  const locateTakeoff = useCallback(async () => {
    setLocating(true);
    setLocationNote(null);
    try {
      const permission = await Location.requestForegroundPermissionsAsync();
      if (!permission.granted) {
        setLocationNote(copy.map.permissionDenied);
        return;
      }
      const fix = await Location.getCurrentPositionAsync({
        accuracy: Location.Accuracy.Balanced,
      });
      const point = { lat: fix.coords.latitude, lon: fix.coords.longitude };
      setDraft((current) => ({ ...current, takeoff: point }));
    } catch {
      // A phone can hold the permission and still fail to fix a position under
      // a cliff, which is exactly where somebody marks a spot.
      setLocationNote(copy.map.locationFailed);
    } finally {
      setLocating(false);
    }
  }, [copy.map.permissionDenied, copy.map.locationFailed]);

  const applyManual = () => {
    const point = parsePoint(manual);
    if (point === null) {
      setManualBad(true);
      return;
    }
    setManualBad(false);
    setDraft((current) => ({ ...current, point }));
  };

  const submit = async () => {
    setAttempted(true);
    if (validate(draft).length > 0) return;
    setSaving(true);
    setError(null);
    setCode(null);
    try {
      const body = spotBody(draft);
      const answer = spot
        ? await client.PUT('/v1/spots/{spot_id}', {
            params: { path: { spot_id: spot.id } },
            body,
          })
        : await client.POST('/v1/spots', { body });
      if (answer.error || !answer.data) {
        // The API answers RFC 7807 with the sentence already in the reader's
        // language, so it is SHOWN rather than re-worded.
        setError(refusalText(answer.error, words.saveFailed));
        setCode(refusalCode(answer.error));
        return;
      }
      setOffline(false);
      onSaved(answer.data.slug);
    } catch {
      setError(copy.common.networkDown);
      setCode(null);
      setOffline(true);
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <Loading label={copy.common.loading} />;

  /**
   * A spot that cannot be corrected gets NO form, only the sentence.
   *
   * The web answers this address with a 404, and the reason is the same on both
   * sides: painting eleven fields over a row this credential cannot write is
   * offering work that the API will refuse at the end of it. The retry is there
   * because the other way in here is a read that failed, and that one IS
   * retryable.
   */
  if (loadError) {
    return frame({
      offline,
      children: (
        <>
          <PageHeader n="01" kicker={words.editKicker} title={words.editTitle} />
          <Notice
            tone="bad"
            kicker={copy.common.problem}
            title={loadError}
            actionLabel={words.retry}
            onAction={() => void loadSpot()}
          />
        </>
      ),
    });
  }

  /**
   * The problems that have NO field of their own.
   *
   * The name and the two figures are accused BESIDE the box that fixes them —
   * `Field` draws the ring and publishes `aria-invalid`, which is the whole
   * reason it has an `error` prop — so repeating them in a banner would say the
   * same thing twice and push the form down the screen. What is left is what a
   * field cannot carry: the pin, which lives on a map, and a rung out of range,
   * which the five buttons cannot produce and only a bad draft can.
   */
  const banner = shown.filter((problem) => !FIELD_PROBLEMS.has(problem));

  const problemNotice =
    banner.length > 0 ? (
      <Notice
        tone="bad"
        kicker={copy.common.problem}
        title={words.problems[banner[0] as SpotProblem]}
        {...(banner.length > 1
          ? {
              description: banner
                .slice(1)
                .map((problem) => words.problems[problem])
                .join(' · '),
            }
          : {})}
      />
    ) : null;

  /** ── 02 · where it is ────────────────────────────────────────────────── */
  const whereColumn = (
    <View>
      <SectionHeader n="02" label={words.whereLabel} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
        {words.whereHint}
      </Text>

      <MapPicker
        value={draft.point}
        onChange={(point) => setDraft((current) => ({ ...current, point }))}
        takeoff={draft.takeoff}
        copy={copy.map}
      />

      <Field
        label={words.manualLabel}
        hint={words.manualHint}
        error={manualBad ? words.manualInvalid : null}
        value={manual}
        onChangeText={(value) => {
          setManual(value);
          setManualBad(false);
        }}
        placeholder={words.manualPlaceholder}
        // A coordinate is a CODE somebody transcribes, so it is written in the
        // mono register — `src/fly/point.ts` already says why.
        mono
        inputMode="text"
        autoCapitalize="none"
        autoCorrect={false}
        style={{ marginTop: space.lg }}
      />
      <StudioButton
        label={words.manualSubmit}
        variant="outline"
        onPress={applyManual}
        style={{ alignSelf: 'flex-start', marginTop: space.sm }}
      />

      {/* The take-off point. Drawn on the map above in `--info`, never edited
          with the crosshair: the crosshair writes the SPOT, and one gesture
          that wrote two different points depending on a mode is a gesture
          nobody can undo confidently. */}
      <View style={{ marginTop: space.xl }}>
        <Kicker label={words.takeoffLabel} />
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {words.takeoffHint}
        </Text>
        {draft.takeoff ? (
          <>
            <Row
              label={words.takeoffLabel}
              value={`${draft.takeoff.lat.toFixed(5)}, ${draft.takeoff.lon.toFixed(5)}`}
              divider={false}
            />
            <StudioButton
              label={words.takeoffClear}
              variant="quiet"
              onPress={() => setDraft((current) => ({ ...current, takeoff: null }))}
              style={{ alignSelf: 'flex-start', marginTop: space.sm }}
            />
          </>
        ) : (
          <StudioButton
            label={words.takeoffUseHere}
            variant="outline"
            busy={locating}
            onPress={() => void locateTakeoff()}
            style={{ alignSelf: 'flex-start', marginTop: space.md }}
          />
        )}
        {locationNote ? (
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
            {locationNote}
          </Text>
        ) : null}
      </View>

      <Terms
        field="takeoff_flags"
        label={words.groups.takeoffFlags}
        vocabulary={vocabulary}
        chosen={draft.terms.takeoff_flags}
        onToggle={(value) => setDraft((current) => toggleTerm(current, 'takeoff_flags', value))}
      />
    </View>
  );

  /** ── 03 to 09 · everything that is not the map ───────────────────────── */
  const fieldsColumn = (
    <View>
      <SectionHeader n="03" label={words.whatLabel} />
      <View style={{ gap: space.lg }}>
        <Field
          label={words.name}
          value={draft.name}
          onChangeText={(value) => setDraft((current) => ({ ...current, name: value }))}
          error={
            has('nameTooShort')
              ? words.problems.nameTooShort
              : has('nameTooLong')
                ? words.problems.nameTooLong
                : null
          }
        />
        <Field
          label={words.description}
          hint={words.optional}
          value={draft.description}
          onChangeText={(value) => setDraft((current) => ({ ...current, description: value }))}
          placeholder={words.descriptionPlaceholder}
          multiline
          style={{ marginTop: 0 }}
        />
        <Field
          label={words.takeoffNotes}
          hint={words.optional}
          value={draft.takeoffNotes}
          onChangeText={(value) => setDraft((current) => ({ ...current, takeoffNotes: value }))}
        />
        <Field
          label={words.notes}
          hint={words.optional}
          value={draft.notes}
          onChangeText={(value) => setDraft((current) => ({ ...current, notes: value }))}
        />
        <Field
          label={words.video}
          hint={words.videoHint}
          value={draft.video}
          onChangeText={(value) => setDraft((current) => ({ ...current, video: value }))}
          autoCapitalize="none"
          autoCorrect={false}
          inputMode="url"
        />
      </View>

      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="04" label={words.accessLabel} />
        <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
          {words.accessNoteBefore}
          <Text style={{ color: colors.foreground }}>{words.accessPoints}</Text>
          {words.accessNoteAfter}
        </Text>

        <Terms
          field="access_modes"
          label={words.groups.accessModes}
          vocabulary={vocabulary}
          chosen={draft.terms.access_modes}
          onToggle={(value) => setDraft((current) => toggleTerm(current, 'access_modes', value))}
        />

        <View style={{ gap: space.lg, marginTop: space.lg }}>
          <Field
            label={words.walkMinutes}
            hint={words.walkMinutesHint}
            value={draft.accessMinutes}
            onChangeText={(value) => setDraft((current) => ({ ...current, accessMinutes: value }))}
            // `decimal` and not `numeric`: the Spanish number pad puts the comma
            // on the decimal keyboard, and `readNumber` accepts it. A keyboard
            // that offers a separator the parser refuses is the #178 trap.
            inputMode="decimal"
            mono
            error={
              has('minutesUnreadable')
                ? words.problems.minutesUnreadable
                : has('minutesOutOfRange')
                  ? words.problems.minutesOutOfRange
                  : null
            }
          />
          <Field
            label={words.accessNotes}
            hint={words.optional}
            value={draft.accessNotes}
            onChangeText={(value) => setDraft((current) => ({ ...current, accessNotes: value }))}
          />
        </View>

        <View style={{ marginTop: space.lg }}>
          <Kicker label={words.difficultyLabel} />
          {words.scale.map((rung, index) => (
            <Rung
              key={rung.label}
              n={index + 1}
              label={rung.label}
              description={rung.description}
              chosen={draft.accessDifficulty === index + 1}
              onPress={() =>
                setDraft((current) => ({
                  ...current,
                  accessDifficulty: current.accessDifficulty === index + 1 ? null : index + 1,
                }))
              }
            />
          ))}
          {draft.accessDifficulty !== null ? (
            <StudioButton
              label={words.difficultyClear}
              variant="quiet"
              onPress={() => setDraft((current) => ({ ...current, accessDifficulty: null }))}
              style={{ alignSelf: 'flex-start', marginTop: space.sm }}
            />
          ) : null}
        </View>
      </View>

      {GROUPS.map((group) => (
        <View key={group.field} style={{ marginTop: space.xl }}>
          <SectionHeader n={group.n} label={words.groups[group.group]} />
          {group.group === 'obstacles' ? (
            <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
              {words.groups.obstaclesHelp}
            </Text>
          ) : null}
          <Terms
            field={group.field}
            vocabulary={vocabulary}
            chosen={draft.terms[group.field]}
            onToggle={(value) => setDraft((current) => toggleTerm(current, group.field, value))}
          />
        </View>
      ))}
    </View>
  );

  return frame({
    offline,
    children: (
      <>
        <PageHeader
          n="01"
          kicker={editing ? words.editKicker : words.newKicker}
          title={editing ? words.editTitle : words.newTitle}
        />
        <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
          {editing ? words.editLead : words.newLead}
        </Text>

        {vocabularyFailed ? (
          <Notice
            tone="warn"
            kicker={copy.common.problem}
            title={words.vocabularyUnavailable}
            actionLabel={words.retry}
            onAction={() => void loadVocabulary()}
          />
        ) : null}
        {problemNotice}
        {error ? (
          <Notice
            tone="bad"
            kicker={copy.common.problem}
            title={error}
            // A refusal about the BODY is never retryable: sending it again
            // produces the same sentence. See `model.ts::isRetryable`.
            {...(isRetryable(code)
              ? { actionLabel: words.retry, onAction: () => void submit() }
              : {})}
          />
        ) : null}

        {isRegular ? (
          <View style={{ flexDirection: 'row', gap: space.xl }}>
            {/* Two columns and NOT `SplitPane`: that piece is a master-detail
                with a placeholder for «nothing chosen yet», and a form has no
                such state — its two halves are always both on screen. What is
                borrowed is its two numbers, so the map column is as wide as
                every list of this app and the reading cap is the same. */}
            <View style={{ width: MASTER_WIDTH }}>{whereColumn}</View>
            <View style={{ flex: 1, maxWidth: CONTENT_MAX_WIDTH }}>{fieldsColumn}</View>
          </View>
        ) : (
          <>
            {whereColumn}
            <View style={{ marginTop: space.xl }}>{fieldsColumn}</View>
          </>
        )}

        <View style={{ marginTop: space.xxl }}>
          {editing ? null : (
            <Notice
              tone="neutral"
              title={`${words.unverifiedBefore}${words.unverifiedWord}${words.unverifiedAfter}`}
            />
          )}
          <StudioButton
            label={
              saving
                ? editing
                  ? words.saving
                  : words.publishing
                : editing
                  ? words.save
                  : words.publish
            }
            busy={saving}
            onPress={() => void submit()}
          />
          {/* Cancelling sends nothing, so it wears the level rule (c) reserves. */}
          <StudioButton
            label={words.cancel}
            variant="quiet"
            onPress={onCancel}
            style={{ alignSelf: 'flex-start', marginTop: space.sm }}
          />
        </View>
      </>
    ),
  });
}

/**
 * ONE controlled list, as chips.
 *
 * Chips and not rows because these lists are long — `environment` has
 * thirty-one terms — and a column of thirty-one cards is a screen nobody reads
 * to the end. What survives from `ChoiceRow` is the rule that matters: the
 * chosen one is marked by INK and WEIGHT and by a glyph, never by colour alone.
 *
 * A vocabulary that did not arrive paints NOTHING rather than an empty box: the
 * notice at the top of the screen is what explains it, and an empty chooser
 * reads as a broken control.
 */
function Terms({
  field,
  label,
  vocabulary,
  chosen,
  onToggle,
}: {
  field: VocabularyField;
  label?: string;
  vocabulary: Vocabulary | null;
  chosen: string[];
  onToggle: (value: string) => void;
}) {
  const { space } = useTheme();
  const terms = vocabulary?.[field];
  if (!terms || Object.keys(terms).length === 0) return null;
  return (
    <View style={{ marginTop: space.md }}>
      {label ? <Kicker label={label} /> : null}
      <View
        style={{
          flexDirection: 'row',
          flexWrap: 'wrap',
          gap: space.sm,
          marginTop: label ? space.sm : 0,
        }}
      >
        {Object.entries(terms).map(([value, term]) => (
          <TermChip
            key={value}
            label={term}
            chosen={chosen.includes(value)}
            onPress={() => onToggle(value)}
          />
        ))}
      </View>
    </View>
  );
}

function TermChip({
  label,
  chosen,
  onPress,
}: {
  label: string;
  chosen: boolean;
  onPress: () => void;
}) {
  const { colors, font, radius, space, type, border, touch } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: chosen }}
      accessibilityLabel={label}
      onPress={onPress}
      hitSlop={6}
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        gap: space.xs,
        minHeight: touch - 8,
        paddingHorizontal: space.md,
        paddingVertical: space.sm,
        borderRadius: radius.full,
        borderWidth: chosen ? border.regular : border.hairline,
        borderColor: chosen ? colors.foreground : colors.border,
      }}
    >
      {/* The glyph is the signal a colour cannot be: `TabBar`'s rule for the
          active tab, and the same pair `ChoiceRow` uses. */}
      <Text style={[type.metaXs, { color: chosen ? colors.foreground : colors.mutedForeground }]}>
        {chosen ? '×' : '·'}
      </Text>
      <Text
        style={[
          type.caption,
          { color: chosen ? colors.foreground : colors.mutedForeground },
          chosen ? { fontFamily: font.textStrong } : null,
        ]}
      >
        {label}
      </Text>
    </Pressable>
  );
}

/** One rung of the access scale: the number, the word and the sentence that calibrates it. */
function Rung({
  n,
  label,
  description,
  chosen,
  onPress,
}: {
  n: number;
  label: string;
  description: string;
  chosen: boolean;
  onPress: () => void;
}) {
  const { colors, font, space, type, radius, border } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: chosen }}
      accessibilityLabel={`${n} · ${label}`}
      accessibilityHint={description}
      onPress={onPress}
      style={{
        borderWidth: border.hairline,
        borderColor: chosen ? colors.foreground : colors.border,
        borderRadius: radius.md,
        padding: space.md,
        marginTop: space.sm,
        backgroundColor: colors.card,
      }}
    >
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
        <Text style={[type.mono, { color: chosen ? colors.foreground : colors.mutedForeground }]}>
          {chosen ? '×' : '·'}
        </Text>
        <Text
          style={[
            type.body,
            chosen ? { fontFamily: font.textStrong } : null,
            { color: chosen ? colors.foreground : colors.mutedForeground, flexShrink: 1 },
          ]}
        >
          {n} · {label}
        </Text>
      </View>
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {description}
      </Text>
    </Pressable>
  );
}
