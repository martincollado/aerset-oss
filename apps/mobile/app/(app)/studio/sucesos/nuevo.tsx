// SPDX-License-Identifier: AGPL-3.0-or-later
import * as ImagePicker from 'expo-image-picker';
import * as Location from 'expo-location';
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Image, Text, TextInput, View } from 'react-native';
import { refusalText } from '@/api/client';
import { type Flight, rememberedFlights, rememberFlights } from '@/flights/cache';
import { formatDate } from '@/format';
import { attachPhotos, type PhotoToAttach } from '@/occurrences/attachments';
import {
  draftIsComplete,
  emptyDraft,
  formatInstant,
  type ReportDraft,
  reportBody,
  type Term,
  termLabel,
  type Vocabulary,
} from '@/occurrences/model';
import { asAttachable } from '@/occurrences/photos';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Kicker,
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
 * ESCRIBIR UN PARTE, from where it happened.
 *
 * Mirrors `apps/web/src/pages/studio/incidencias/nuevo.astro` field for field, and
 * adds the two things a computer cannot contribute: the POSITION, read off the
 * phone's GPS, and PHOTOGRAPHS taken on the spot. Everything else is the web's
 * form with its own words — the vocabularies come from the API, so the section and
 * the class this screen offers are exactly the ones the route accepts.
 *
 * ## The chooser is a list of CARDS and not a dropdown
 *
 * There is no `<select>` on this platform and a picker is a native module. Eight
 * sections and seven classes read fine as rows with the chosen one marked, and
 * that shape has a property a dropdown does not: what is selected is on screen
 * while the narrative is being written, which is where somebody notices they
 * picked the wrong heading.
 *
 * ## The order of the send is the report FIRST and the pictures after
 *
 * `POST /v1/occurrences/{id}/attachments` needs the report's id, so the two cannot
 * travel together. That is what makes a failed photograph cheap: the narrative is
 * saved and the screen says a picture did not make it — it does not lose the
 * report because a JPEG was too big. See `src/occurrences/attachments.ts` for the
 * three measured traps of that multipart call.
 *
 * ## The FRONTIER is said above the button and not after it
 *
 * The sentence naming who reads which half of a report is the whole design of this
 * table (article 16(2), migration 0109). It has to be readable BEFORE somebody
 * types names into the private narrative, so it sits between the last field and
 * the submit — the same place the web's own form puts it.
 */
export default function NewOccurrenceScreen() {
  const { client, copy, locale, state } = useSession();
  const { colors, space, type, radius, border, touch } = useTheme();
  const router = useRouter();
  const words = copy.occurrences;

  const [vocabulary, setVocabulary] = useState<Vocabulary | null>(null);
  const [vocabularyFailed, setVocabularyFailed] = useState(false);
  const [draft, setDraft] = useState<ReportDraft>(() => emptyDraft(new Date()));
  const [photos, setPhotos] = useState<PhotoToAttach[]>([]);
  const [saving, setSaving] = useState(false);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // The logbook the chooser offers: the page the logbook screen last read, and a
  // read of its own when that memory is cold — which is what a deep link straight
  // to this form leaves behind. Cold and unreachable is not a failure of the form:
  // a report with no flight linked is a normal report.
  const [flights, setFlights] = useState<Flight[]>(() => rememberedFlights());

  const loadFlights = useCallback(async () => {
    if (rememberedFlights().length > 0) return;
    try {
      const answer = await client.GET('/v1/flights');
      if (answer.data) {
        rememberFlights(answer.data);
        setFlights(answer.data);
      }
    } catch {
      // No line. The chooser says so and the rest of the form works.
    }
  }, [client]);

  const loadVocabulary = useCallback(async () => {
    setVocabularyFailed(false);
    try {
      const answer = await client.GET('/v1/occurrences/vocabulary');
      if (answer.error || !answer.data) {
        setVocabularyFailed(true);
        return;
      }
      setVocabulary(answer.data);
    } catch {
      // A transport failure REJECTS out of `openapi-fetch`; with no line there is
      // no list to choose a section from, and the section is the one field the API
      // demands out of a vocabulary. So the form says so instead of offering a
      // chooser that cannot be filled.
      setVocabularyFailed(true);
    }
  }, [client]);

  // On MOUNT and not on focus: this screen is pushed once to write one report, and
  // re-reading the lists while somebody is typing would replace the chosen section
  // under their finger if the vocabulary ever grew mid-edit.
  useEffect(() => {
    void loadVocabulary();
    void loadFlights();
  }, [loadVocabulary, loadFlights]);

  const set = <K extends keyof ReportDraft>(key: K, value: ReportDraft[K]) =>
    setDraft((current) => ({ ...current, [key]: value }));

  const readPosition = async () => {
    setReading(true);
    setError(null);
    try {
      const permission = await Location.requestForegroundPermissionsAsync();
      if (!permission.granted) {
        setError(words.positionDenied);
        return;
      }
      const here = await Location.getCurrentPositionAsync({});
      setDraft((current) => ({
        ...current,
        lat: here.coords.latitude,
        lon: here.coords.longitude,
      }));
    } catch {
      setError(words.positionFailed);
    } finally {
      setReading(false);
    }
  };

  const addPhotos = async (from: 'camera' | 'library') => {
    setError(null);
    try {
      const permission =
        from === 'camera'
          ? await ImagePicker.requestCameraPermissionsAsync()
          : await ImagePicker.requestMediaLibraryPermissionsAsync();
      if (!permission.granted) {
        setError(words.photoDenied);
        return;
      }
      const picked =
        from === 'camera'
          ? await ImagePicker.launchCameraAsync({ quality: 0.7 })
          : await ImagePicker.launchImageLibraryAsync({
              mediaTypes: ['images'],
              allowsMultipleSelection: true,
              quality: 0.7,
            });
      if (picked.canceled) return;
      // Converted BEFORE they are shown, so what the card previews is what gets
      // sent — an iPhone's library gives HEIC and the route does not take it.
      // See `src/occurrences/photos.ts` for the measurement.
      const ready = await Promise.all(
        picked.assets.map((asset, index) =>
          asAttachable(asset.uri, photos.length + index, asset.mimeType, asset.fileName),
        ),
      );
      setPhotos((current) => [...current, ...ready]);
    } catch {
      // A simulator with no camera throws here rather than answering «denied»,
      // which is a different sentence: the library still works.
      setError(from === 'camera' ? words.photoNoCamera : words.photoDenied);
    }
  };

  const submit = async () => {
    if (!draftIsComplete(draft)) {
      setError(words.missingFields);
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const answer = await client.POST('/v1/occurrences', { body: reportBody(draft) });
      if (answer.error || !answer.data) {
        // The API answers RFC 7807 with the sentence already in the reader's
        // language, so it is SHOWN rather than re-worded — a screen that rewrites
        // a server sentence is a second authority on what happened.
        setError(refusalText(answer.error, words.saveFailed));
        return;
      }
      const created = answer.data;
      if (photos.length > 0) {
        const outcome = await attachPhotos(client, created.id, photos);
        if (outcome.failed > 0) {
          // The report IS written. Going back to the list would hide that a
          // picture did not make it, so the screen stays and says so.
          setNotice(words.attachmentsFailed);
          return;
        }
      }
      // Back to the list, which re-reads on focus — so the new report arrives on
      // top by the API's own order and not by anything spliced in here.
      router.back();
    } catch {
      setError(copy.common.networkDown);
    } finally {
      setSaving(false);
    }
  };

  if (!vocabulary && !vocabularyFailed) return <Loading label={copy.common.loading} />;

  const inputStyle = {
    borderWidth: border.regular,
    borderColor: colors.input,
    borderRadius: radius.button,
    color: colors.foreground,
    backgroundColor: colors.card,
    minHeight: touch,
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
  };

  return (
    <Screen header={<StudioHeader studio={state.status === 'linked' ? state.studio : null} />}>
      <PageHeader n="01" kicker={words.formKicker} title={words.formTitle} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
        {words.formLead}
      </Text>

      {vocabularyFailed ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={words.vocabularyUnavailable}
          actionLabel={words.retry}
          onAction={() => void loadVocabulary()}
        />
      ) : null}
      {error ? <Notice tone="bad" kicker={copy.common.problem} title={error} /> : null}
      {notice ? <Notice tone="warn" kicker={copy.common.problem} title={notice} /> : null}

      {/* ── 02 · When and where ─────────────────────────────────────────────── */}
      <SectionHeader n="02" label={words.whenLabel} />
      <Card style={{ marginBottom: space.lg }}>
        <Row
          label={words.whenLabel}
          value={formatInstant(draft.occurredAt, locale)}
          divider={false}
        />
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {words.whenNote}
        </Text>
      </Card>

      <View style={{ marginBottom: space.lg }}>
        <Kicker label={words.placeLabel} />
        <TextInput
          value={draft.place}
          onChangeText={(value) => set('place', value)}
          // The label is the `Kicker` above, which a screen reader does not
          // associate with the field: on this platform there is no `<label for>`,
          // so every field carries its own name.
          accessibilityLabel={words.placeLabel}
          placeholder={words.placePlaceholder}
          placeholderTextColor={colors.mutedForeground}
          style={[type.body, inputStyle, { marginTop: space.sm }]}
        />
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {words.placeHint}
        </Text>
      </View>

      <View style={{ marginBottom: space.lg }}>
        <Kicker label={words.subjectLabel} />
        <TextInput
          value={draft.title}
          onChangeText={(value) => set('title', value)}
          accessibilityLabel={words.subjectLabel}
          placeholderTextColor={colors.mutedForeground}
          style={[type.body, inputStyle, { marginTop: space.sm }]}
        />
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {words.subjectHint}
        </Text>
      </View>

      {/* ── 03 · The authority's own lists ──────────────────────────────────── */}
      <SectionHeader n="03" label={words.sectionLabel} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
        {words.sectionHint}
      </Text>
      <Chooser
        terms={vocabulary?.section}
        chosen={draft.section}
        onChoose={(value) => set('section', value)}
      />

      <View style={{ marginTop: space.lg }}>
        <SectionHeader n="04" label={words.classLabel} />
        <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
          {words.classHint}
        </Text>
        <Chooser
          terms={vocabulary?.occurrence_class}
          chosen={draft.occurrenceClass}
          onChoose={(value) => set('occurrenceClass', value)}
        />
      </View>

      {/* ── 05 · The two narratives ─────────────────────────────────────────── */}
      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="05" label={words.privateLabel} />
        <TextInput
          value={draft.narrativePrivate}
          onChangeText={(value) => set('narrativePrivate', value)}
          accessibilityLabel={words.privateLabel}
          multiline
          placeholderTextColor={colors.mutedForeground}
          style={[type.body, inputStyle, { minHeight: 120, textAlignVertical: 'top' }]}
        />
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {words.privateHint}
        </Text>
      </View>

      <View style={{ marginTop: space.lg }}>
        <Kicker label={words.publicLabel} />
        <TextInput
          value={draft.narrativePublic}
          onChangeText={(value) => set('narrativePublic', value)}
          accessibilityLabel={words.publicLabel}
          multiline
          placeholderTextColor={colors.mutedForeground}
          style={[
            type.body,
            inputStyle,
            { minHeight: 100, textAlignVertical: 'top', marginTop: space.sm },
          ]}
        />
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {words.publicHint}
        </Text>
      </View>

      {/* ── 06 · The flight, if there was one ───────────────────────────────── */}
      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="06" label={words.flightLabel} />
        <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
          {words.flightHint}
        </Text>
        {flights.length === 0 ? (
          <Text style={[type.caption, { color: colors.mutedForeground }]}>
            {words.flightUnavailable}
          </Text>
        ) : (
          <>
            <ChoiceRow
              label={words.flightNone}
              chosen={draft.flightId === null}
              onPress={() => set('flightId', null)}
            />
            {flights.map((flight) => (
              <ChoiceRow
                key={flight.id}
                label={`${formatDate(flight.flown_on, locale)}${
                  flight.place ? ` · ${flight.place}` : ''
                }`}
                chosen={draft.flightId === flight.id}
                onPress={() => set('flightId', flight.id)}
              />
            ))}
          </>
        )}
      </View>

      {/* ── 07 · The position ───────────────────────────────────────────────── */}
      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="07" label={words.positionLabel} />
        {draft.lat !== null && draft.lon !== null ? (
          <>
            <Card>
              {/* Coordinates in mono, which is what the brand reserves it for:
                  «coordinates, frequencies — anything an operator might
                  transcribe». Five decimals is about a metre; more would claim a
                  precision a phone's GPS does not have. */}
              <Row
                label={words.positionLabel}
                value={`${draft.lat.toFixed(5)}, ${draft.lon.toFixed(5)}`}
                divider={false}
              />
            </Card>
            <StudioButton
              label={words.positionClear}
              variant="quiet"
              onPress={() => setDraft((current) => ({ ...current, lat: null, lon: null }))}
              style={{ alignSelf: 'flex-start', marginTop: space.sm }}
            />
          </>
        ) : (
          <StudioButton
            label={reading ? words.positionReading : words.positionAction}
            variant="outline"
            busy={reading}
            onPress={() => void readPosition()}
          />
        )}
      </View>

      {/* ── 08 · The photographs, SEEN before they are sent ─────────────────── */}
      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="08" label={words.photosLabel} />
        <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
          {words.photosHint}
        </Text>
        <View style={{ flexDirection: 'row', gap: space.sm, flexWrap: 'wrap' }}>
          <StudioButton
            label={words.photoCamera}
            variant="outline"
            onPress={() => void addPhotos('camera')}
          />
          <StudioButton
            label={words.photoLibrary}
            variant="outline"
            onPress={() => void addPhotos('library')}
          />
        </View>
        {photos.length > 0 ? (
          <View style={{ marginTop: space.md }}>
            <Kicker
              label={`${photos.length} ${photos.length === 1 ? words.photoOne : words.photoMany}`}
            />
            {photos.map((photo, index) => (
              <Card key={photo.uri} style={{ marginTop: space.sm }}>
                <View style={{ flexDirection: 'row', gap: space.md, alignItems: 'center' }}>
                  {/* `DESIGN.md`: a file is SEEN before it is sent. A name alone
                      would let somebody attach the wrong picture and never know. */}
                  <Image
                    source={{ uri: photo.uri }}
                    style={{ width: 64, height: 64, borderRadius: radius.md }}
                    accessibilityIgnoresInvertColors
                  />
                  <View style={{ flexShrink: 1 }}>
                    <Text style={[type.monoSmall, { color: colors.foreground }]}>{photo.name}</Text>
                    <StudioButton
                      label={words.photoRemove}
                      variant="rowDanger"
                      onPress={() =>
                        setPhotos((current) => current.filter((_, at) => at !== index))
                      }
                      style={{ alignSelf: 'flex-start', marginTop: space.xs }}
                    />
                  </View>
                </View>
              </Card>
            ))}
          </View>
        ) : null}
      </View>

      {/* Who reads which half — before the button, never after it. */}
      <View style={{ marginTop: space.xl }}>
        <Notice tone="neutral" title={words.restrictedNote} />
        <StudioButton
          label={saving ? words.submitting : words.submit}
          busy={saving}
          disabled={vocabularyFailed}
          onPress={() => void submit()}
        />
        <StudioButton
          label={words.cancel}
          variant="quiet"
          onPress={() => router.back()}
          style={{ alignSelf: 'flex-start', marginTop: space.sm }}
        />
      </View>
    </Screen>
  );
}

/**
 * A vocabulary as a list of rows, with the chosen one marked.
 *
 * `terms` is nullable because the vocabulary can fail to arrive, and then nothing
 * is painted rather than an empty box: the notice at the top of the screen is what
 * explains it, and a chooser with no options reads as a broken control.
 */
function Chooser({
  terms,
  chosen,
  onChoose,
}: {
  terms: Term[] | undefined;
  chosen: string;
  onChoose: (value: string) => void;
}) {
  if (!terms || terms.length === 0) return null;
  return (
    <View>
      {terms.map((term) => (
        <ChoiceRow
          key={term.value}
          label={termLabel(terms, term.value) ?? term.value}
          chosen={chosen === term.value}
          onPress={() => onChoose(term.value)}
        />
      ))}
    </View>
  );
}

/**
 * One option. The chosen one is marked by INK and WEIGHT and never by colour
 * alone, which is the rule `TabBar` already carries for the active tab: a colour
 * that is the only signal is a signal a fifth of the readers do not get.
 */
function ChoiceRow({
  label,
  chosen,
  onPress,
}: {
  label: string;
  chosen: boolean;
  onPress: () => void;
}) {
  const { colors, font, space, type } = useTheme();
  return (
    <Card
      onPress={onPress}
      accessibilityLabel={label}
      style={{ marginBottom: space.xs, paddingVertical: space.md }}
    >
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
        <Text style={[type.mono, { color: chosen ? colors.foreground : colors.mutedForeground }]}>
          {chosen ? '×' : '·'}
        </Text>
        <Text
          style={[
            type.body,
            // WEIGHT and ink, never colour alone — `TabBar`'s rule for the active
            // tab. On this platform a weight IS a family (`fonts.ts`), so the
            // emphasis is `FONT.monoStrong` and not a `fontWeight` iOS ignores.
            chosen ? { fontFamily: font.monoStrong } : null,
            { color: chosen ? colors.foreground : colors.mutedForeground, flexShrink: 1 },
          ]}
        >
          {label}
        </Text>
      </View>
    </Card>
  );
}
