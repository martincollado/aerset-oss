// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import {
  attachmentsOf,
  type CrewMember,
  documentOf,
  type FlightOperator,
  firstWarning,
  insuranceValidity,
  type PaperChip,
  paperChips,
  withExpiredPapers,
  withoutCompetency,
} from '@/crew/model';
import { formatDate } from '@/format';
import type { Validity } from '@/papers/model';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  type ChipTone,
  Divider,
  EmptyState,
  Kicker,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Row,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * TRIPULACIÓN — the register of who one films with, read in the field.
 *
 * This is `/studio/tripulacion` with the half that WRITES taken out. That screen
 * adds a person, corrects a ficha and removes one; none of the three belongs on a
 * phone, and the reason is not screen size: a name and a document number come out
 * PRINTED on the flight manual, so they get typed with the paper in front of you —
 * and deletion is braked by whatever hangs off the person, which is a decision
 * taken with those counts on the table. The phone READS.
 *
 * ## The ficha folds open IN PLACE, and there is no `[id]` route
 *
 * `GET /v1/crew` returns the WHOLE `CrewMemberOut` — every field the studio's own
 * `[id]` sheet paints is already in the list's answer. So a second screen would be
 * a navigation that fetches nothing, and on this phone it would cost the two things
 * a `[id]` route always costs: a second read on a cold cache (the logbook's own
 * lesson — there is no `GET /v1/flights/{id}`, so its sheet re-reads the list) and a
 * typed-href dependency on `.expo/types/router.d.ts`, which is generated and
 * git-ignored. Pressing a card expands it; pressing again closes it.
 *
 * ## What the roster does NOT claim
 *
 * No role chip and no currency state — `src/crew/model.ts` says why for both, and
 * neither is on the wire. What a card does wear is the competency certificate,
 * which is the field that decides whether somebody can be declared as a pilot, and
 * the insurance's validity in the paperwork screen's own chips.
 *
 * ## The paperwork chips are COUNTS and a DATE (wave 70)
 *
 * `CrewMemberOut` carries `documents_expired`, `documents_unverified` and
 * `next_document_expiry_on` since contract 1.9.0, and the card paints exactly
 * those three: «2 papeles caducados», «siguiente caducidad: 3 mar 2027». It never
 * composes a sentence ABOUT the person out of them — #223 and `DESIGN.md`'s «el
 * producto ACONSEJA»: whoever reads a count decides what it means for the shoot
 * they are about to fly, and a row that says how many papers expired does not
 * carry the decision about who may take off.
 *
 * ## Three ways to be wrong, and each says something else
 *
 * Same shape as the logbook and the paperwork screen, deliberately. And
 * `Promise.allSettled`: the operators' list failing cannot take down the register of
 * people, which is what one comes here to see — the correction `/studio/tripulacion`
 * already made for the same pair.
 */
export default function CrewScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();

  const [people, setPeople] = useState<CrewMember[] | null>(null);
  const [operators, setOperators] = useState<FlightOperator[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    const [crew, flightOperators] = await Promise.allSettled([
      client.GET('/v1/crew'),
      client.GET('/v1/flight-operators'),
    ]);

    if (crew.status === 'rejected') {
      // `setPeople` is deliberately untouched: a register already on screen stays
      // readable when the aerial drops.
      setOffline(true);
      return;
    }
    if (crew.value.error || !crew.value.data) {
      setOffline(false);
      setError(copy.crew.failed);
      return;
    }
    setOffline(false);
    setError(null);
    setPeople(crew.value.data);

    if (flightOperators.status === 'fulfilled' && flightOperators.value.data) {
      setOperators(flightOperators.value.data);
    } else {
      // `null` is «we could not read them» and `[]` is «you fly under your own
      // registration». Two facts, two sentences.
      setOperators(null);
    }
  }, [client, copy]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (people === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const rows = people ?? [];
  // ONE clock per render: reading `new Date()` inside each card would let a card
  // land on the far side of midnight from the one above it.
  const today = new Date();
  const missing = withoutCompetency(rows);
  const expiredPapers = withExpiredPapers(rows);
  const countLine = `${rows.length} ${
    rows.length === 1 ? copy.crew.countOne : copy.crew.countMany
  }`;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={copy.crew.offlineBanner} visible={offline && rows.length > 0} />
        </>
      }
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          tintColor={colors.mutedForeground}
          onRefresh={() => {
            setRefreshing(true);
            void load().finally(() => setRefreshing(false));
          }}
        />
      }
    >
      <PageHeader n="01" kicker={copy.crew.kicker} title={copy.crew.title} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
        {copy.crew.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.crew.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={copy.crew.offlineBanner}
          actionLabel={copy.crew.retry}
          onAction={() => void load()}
        />
      ) : null}

      {rows.length === 0 ? (
        error || offline ? null : (
          // No way out: nothing on this phone can add a ficha.
          <EmptyState title={copy.crew.empty} description={copy.crew.emptyBody} />
        )
      ) : (
        <>
          <View style={{ marginBottom: space.md }}>
            <Kicker label={`${countLine} · ${copy.crew.noCap}`} />
          </View>
          {rows.map((person) => (
            <PersonCard key={person.id} person={person} today={today} />
          ))}
          {/* A COUNT with a sentence and never a chip on a row: the form does not
              ask for a certificate for an observer, so an observer without one is
              not a gap. */}
          {missing > 0 ? (
            <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
              {missing === 1
                ? copy.crew.withoutCompetencyOne
                : `${missing}${copy.crew.withoutCompetencyMany}`}
              {copy.crew.withoutCompetencyTail}
            </Text>
          ) : null}
          {/* The same shape for the paperwork: a COUNT and where to read it, never
              a list of who may not fly. */}
          {expiredPapers > 0 ? (
            <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
              {expiredPapers === 1
                ? copy.crew.withExpiredPapersOne
                : `${expiredPapers} ${copy.crew.withExpiredPapersMany}`}
              {copy.crew.withExpiredPapersTail}
            </Text>
          ) : null}
        </>
      )}

      <View style={{ marginTop: space.xl }}>
        <SectionHeader n="02" label={copy.crew.operatorsLabel} />
        <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.md }]}>
          {copy.crew.operatorsLead}
        </Text>
        {operators === null ? (
          // Read and failed. A sentence and not an empty state: there is no gap to
          // describe, we did not get an answer.
          <Notice tone="warn" kicker={copy.common.problem} title={copy.crew.operatorsFailed} />
        ) : operators.length === 0 ? (
          <EmptyState title={copy.crew.operatorsEmpty} />
        ) : (
          operators.map((operator) => <OperatorCard key={operator.id} operator={operator} />)
        )}
      </View>

      <View style={{ marginTop: space.xl }}>
        <Notice tone="neutral" kicker={copy.crew.detailKicker} title={copy.crew.readOnly} />
      </View>
    </Screen>
  );
}

/**
 * One person, and their ficha one press away.
 *
 * Top level and not nested inside the screen: a component declared inside another is
 * a NEW type on every render, so React unmounts the whole list each time the
 * register is re-read — an open ficha and a scroll position thrown away on every
 * focus. Same reason `PaperCard` lives beside its screen.
 */
function PersonCard({ person, today }: { person: CrewMember; today: Date }) {
  const { copy, locale } = useSession();
  const { colors, space, type, touch } = useTheme();
  const [open, setOpen] = useState(false);
  const words = copy.crew;

  const document = documentOf(person);
  const validity = insuranceValidity(person, today);
  const attachments = attachmentsOf(person);
  const warning = firstWarning(person.warnings);
  const papers = paperChips(person);
  const value = (raw: string | null | undefined) => raw?.trim() || words.fieldMissing;

  /**
   * One paperwork chip's words. A COUNT and a noun, or the prefixed date — and
   * nothing that reads as a judgement about the person holding the paper.
   */
  function paperChipLabel(chip: PaperChip): string {
    if (chip.key === 'next') {
      return `${words.chipNextExpiry}${formatDate(person.next_document_expiry_on ?? '', locale)}`;
    }
    const one = chip.key === 'expired' ? words.chipPapersExpiredOne : words.chipPapersUnverifiedOne;
    const many =
      chip.key === 'expired' ? words.chipPapersExpiredMany : words.chipPapersUnverifiedMany;
    return chip.count === 1 ? one : `${chip.count} ${many}`;
  }

  // The studio's own column reads «Rodajes | 3 · 2 doc.», so the LABEL names the
  // figure and the figure is bare. Written the other way round it came out «1
  // rodajes», which is this app inventing a plural the web never writes.
  const hanging = [String(attachments.shoots)];
  if (attachments.documents > 0) {
    hanging.push(`${attachments.documents} ${words.docsShort}`);
  }
  if (attachments.repairs > 0) hanging.push(`${attachments.repairs} ${words.repairsShort}`);

  return (
    <Card
      onPress={() => setOpen((was) => !was)}
      accessibilityLabel={person.display_name}
      style={{ marginBottom: space.sm, minHeight: touch }}
    >
      <View
        style={{
          flexDirection: 'row',
          justifyContent: 'space-between',
          alignItems: 'flex-start',
          gap: space.sm,
        }}
      >
        <View style={{ flexShrink: 1 }}>
          <Text style={[type.heading, { color: colors.foreground }]}>{person.display_name}</Text>
          {/* Mono: it is what somebody transcribes into the Ministry's form, and
              there a 0 cannot be taken for an O. */}
          <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
            {document ?? words.documentMissing}
          </Text>
        </View>
        {person.user_id ? <Chip label={words.withAccount} tone="info" /> : null}
      </View>

      {/* The insurance's own chip and the paperwork's, one row, wrapped. A ficha
          with clean papers wears nothing here rather than three chips saying
          «0». */}
      {validity || papers.length > 0 ? (
        <View
          style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.sm, marginTop: space.sm }}
        >
          {validity ? <InsuranceChip validity={validity} /> : null}
          {papers.map((chip) => (
            <Chip key={chip.key} label={paperChipLabel(chip)} tone={paperChipTone(chip)} />
          ))}
        </View>
      ) : null}

      {/* The LABEL first and the value under it, which is what `Row` does and what a
          column heading means: read the other way round, a value with its heading
          underneath makes the heading look like a second value. */}
      <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.md }]}>
        {words.competencyLabel}
      </Text>
      <Text style={[type.body, { color: colors.foreground, marginTop: space.xs }]}>
        {person.competency_cert ?? words.competencyMissing}
      </Text>

      <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.md }]}>
        {words.shootsLabel}
      </Text>
      <Text style={[type.monoSmall, { color: colors.foreground, marginTop: space.xs }]}>
        {hanging.join(' · ')}
      </Text>

      {/* Composed by `identity.py` and painted as it arrives. It is never a refusal:
          a check digit says something does not add up, not WHAT does not add up. */}
      {warning ? (
        <Text style={[type.caption, { color: colors.destructive, marginTop: space.sm }]}>
          {warning}
        </Text>
      ) : null}

      {open ? <PersonSheet person={person} value={value} /> : null}

      <StudioButton
        label={open ? words.closeRecord : words.openRecord}
        variant="row"
        glyph={open ? undefined : 'go'}
        onPress={() => setOpen((was) => !was)}
        style={{ alignSelf: 'flex-start', marginTop: space.sm }}
      />
    </Card>
  );
}

/** The ficha's remaining fields, as rows. Every one of them arrived with the list. */
function PersonSheet({
  person,
  value,
}: {
  person: CrewMember;
  value: (raw: string | null | undefined) => string;
}) {
  const { copy, locale } = useSession();
  const { space } = useTheme();
  const words = copy.crew;

  return (
    <View style={{ marginTop: space.sm }}>
      <Divider />
      <Row label={words.trainingLabel} value={value(person.training_accreditation)} mono={false} />
      <Row label={words.phoneLabel} value={value(person.phone)} />
      <Row label={words.emailLabel} value={value(person.email)} mono={false} />
      <Row label={words.provinceLabel} value={value(person.province)} mono={false} />
      <Row label={words.policyLabel} value={value(person.insurance_policy)} />
      <Row label={words.insurerLabel} value={value(person.insurer)} mono={false} />
      <Row
        label={words.insuranceUntilLabel}
        value={
          person.insurance_valid_until
            ? formatDate(person.insurance_valid_until, locale)
            : words.fieldMissing
        }
      />
      <Row
        label={words.notesLabel}
        value={value(person.notes)}
        mono={false}
        divider={Boolean(person.notes)}
      />
    </View>
  );
}

/**
 * The TONE of a paperwork chip, and no new meaning is invented.
 *
 * `DESIGN.md`: `destructive` means «esto está mal» and `ok` is operational state.
 * An expired paper IS wrong, so it is `bad`. A document nobody has checked yet is
 * not a fault of the person holding it, so it stays `neutral` — and so does the
 * date, because a date is not a state: what turns one into «caduca pronto» is
 * `src/papers/model.ts`, on the phone's own calendar, and that is the paperwork
 * screen's job and not this register's.
 */
function paperChipTone(chip: PaperChip): ChipTone {
  return chip.key === 'expired' ? 'bad' : 'neutral';
}

/**
 * The insurance's chip, in the thresholds of `src/papers/model.ts`.
 *
 * Reused and not re-derived: ninety days is what «caduca pronto» means in this
 * product, and a policy that is `warn` on the paperwork screen cannot be `ok` here.
 */
function InsuranceChip({ validity }: { validity: Validity }) {
  const { copy } = useSession();
  const words = copy.crew;

  if (validity.state === 'unknown') return <Chip label={words.chipInsuranceNone} />;
  if (validity.state === 'valid') return <Chip label={words.chipInsuranceValid} tone="ok" />;
  if (validity.state === 'expired') return <Chip label={words.chipInsuranceExpired} tone="bad" />;

  const days = validity.days ?? 0;
  const label =
    days === 0
      ? words.chipInsuranceSoonToday
      : `${words.chipInsuranceSoonBefore}${days}${
          days === 1 ? words.chipInsuranceSoonDay : words.chipInsuranceSoonDays
        }`;
  return <Chip label={label} tone="warn" />;
}

/**
 * One flight operator: the registration a flight can go out under.
 *
 * Its own resource and not a field of the studio, because it answers the other half
 * of «who answers for this flight» — see the header of `routes/crew.py`. The number
 * is mono for the same reason a document is: it goes on the filing and on the shoot's
 * flight manual.
 */
function OperatorCard({ operator }: { operator: FlightOperator }) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.crew;

  const document = operator.doc_number
    ? `${operator.doc_type ?? ''} ${operator.doc_number}`.trim()
    : null;
  const warning = firstWarning(operator.warnings);

  return (
    <Card style={{ marginBottom: space.sm }}>
      <Text style={[type.heading, { color: colors.foreground }]}>{operator.legal_name}</Text>
      <Divider />
      <Row
        label={words.operatorRegistration}
        value={operator.registration_number ?? words.operatorRegistrationMissing}
      />
      <Row label={words.operatorDocument} value={document ?? words.fieldMissing} divider={false} />
      {warning ? (
        <Text style={[type.caption, { color: colors.destructive, marginTop: space.sm }]}>
          {warning}
        </Text>
      ) : null}
    </Card>
  );
}
