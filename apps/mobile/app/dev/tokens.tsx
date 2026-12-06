// SPDX-License-Identifier: AGPL-3.0-or-later
import { getLocales } from 'expo-localization';
import { Redirect } from 'expo-router';
import { CloudOff, Radar, ShieldCheck, TriangleAlert } from 'lucide-react-native';
import { useState } from 'react';
import { Text, useColorScheme, View } from 'react-native';
import { formatDate, formatDuration, formatMetres } from '@/format';
import { copyFor, DEFAULT_LOCALE, isLocale, type Locale } from '@/i18n';
import type { DevMessages, Messages } from '@/i18n/messages';
import { FONT, type Palette, RADIUS, SPACE, TOKEN_SOURCE, TOUCH, TYPE } from '@/theme/tokens';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Checkbox,
  Chip,
  type ChipSize,
  type ChipTone,
  Divider,
  EmptyState,
  Field,
  Icon,
  type IconTone,
  Kicker,
  LoadingLine,
  Notice,
  type NoticeTone,
  OfflineBanner,
  PageHeader,
  Row,
  Screen,
  SectionHeader,
  Stack,
  StudioButton,
  type StudioButtonVariant,
  StudioHeader,
} from '@/ui';

/**
 * `/dev/tokens` — the phone's test bench, and the mirror of
 * `apps/web/src/pages/dev/tokens.astro`.
 *
 * ## What it is for
 *
 * One screen where every piece of the kit is on top of the others, so «the app
 * wears the studio's identity» stops being a claim in a document and becomes
 * something anybody can check by looking: the three faces at their roles, the
 * nineteen colour tokens as swatches with the CSS variable they came from, the
 * spacing and radius ramps, the six levels of the action hierarchy, the five
 * tones of a notice, and then REAL content — a flight of the logbook and two
 * lines of a field checklist, drawn with the app's own catalogue.
 *
 * It is also the cheapest place to catch the two failures that this wave paid
 * for: a face that did not load (the specimen lines come out in San Francisco)
 * and a colour that has drifted from `global.css` (the hexadecimal is printed
 * next to its swatch, so it can be read against the web's page side by side).
 *
 * ## Development only, and the gate is the first statement
 *
 * The web's page answers 404 under `import.meta.env.PROD` for a reason it writes
 * down: an internal tokens page served to the public is a free X-ray of the
 * design system. A phone has no 404 to return, so the equivalent is to paint
 * NOTHING and send whoever got here back to the app's fork. `__DEV__` is the
 * platform's own flag — Metro replaces it with `false` in a release bundle — so
 * the bench cannot be reached in a store build even by typing its address.
 *
 * The gate lives in a component of its own, before a single hook, which is what
 * lets the production branch be rendered and asserted on its own
 * (`src/dev/tokens.test.tsx`).
 *
 * ## No new components
 *
 * Everything below is composed out of `@/ui`. A bench that had to invent a
 * primitive to show the primitives would be measuring itself — and since wave
 * 68's second pass that is checked rather than promised: `src/dev/tokens.test.tsx`
 * reads `src/ui/index.ts` and fails when a piece the kit exports is not on this
 * screen. A primitive nobody can look at is a primitive that drifts.
 *
 * ## The two pieces of the kit that are NOT here, and it is not an oversight
 *
 * `Loading` and `TabBar` cannot be composed into anything: the first hard-codes
 * its own `SafeAreaView` with both edges and `flex: 1`, so inside a box it asks
 * the device for insets it has no room for; the second takes the navigator's own
 * props. Both are whole-screen chrome and both are visible in the captures of
 * `docs/MOBILE.md` — `Loading` on a cold start and `TabBar` at the foot of every
 * tab. Saying so here is the honest version of a bench that claims to show
 * everything.
 */
export default function DevTokensScreen() {
  if (!__DEV__) return <Redirect href="/" />;
  return <Bench />;
}

/**
 * The sample studio. The crumb is painted with ONE studio on a phone, which is
 * the difference from the web worth seeing here.
 */
const SAMPLE_STUDIO = 'Agencia AGL';

/**
 * A flight of the logbook. Data, not copy — a date, a count of minutes, a drone
 * and a city, none of which has a translation. What goes around it comes from
 * `copy.flights`, so this card carries the product's words and not the bench's.
 */
const SAMPLE_FLIGHT = {
  flownOn: '2026-08-27',
  durationMin: 95,
  aircraft: 'DJI Mavic 4 Pro',
  place: 'Santander',
  maxAltitudeM: 118,
  maxDistanceM: 1240,
  trackPoints: 5842,
} as const;

/**
 * The six variants, in the order of the hierarchy they are: the one action the
 * screen exists for, the supporting one, the two that belong to a row, the one
 * that presides a dangerous section, and the shortcut that is only text.
 *
 * `busy` and `disabled` are STATES of the first one and not a seventh variant,
 * and they are here because they are the two a phone needs and the web does not:
 * a tap with no feedback reads as a tap that did not register.
 */
const BUTTON_VARIANTS: readonly StudioButtonVariant[] = [
  'default',
  'outline',
  'row',
  'rowDanger',
  'danger',
  'quiet',
];

/** The five semantic roles of `DESIGN.md`, worst first. */
const NOTICE_TONES: readonly NoticeTone[] = ['bad', 'warn', 'info', 'ok', 'neutral'];

/** The same five, as state on a chip. `neutral` is the one most chips should be. */
const CHIP_TONES: readonly ChipTone[] = ['neutral', 'ok', 'warn', 'info', 'bad'];

/** The two cuts of a chip. `sm` is the default and is what the app wears today. */
const CHIP_SIZES: readonly ChipSize[] = ['sm', 'md'];

/**
 * The seven inks a glyph can wear, each drawn with a glyph that MEANS it — the
 * bench's own rule about not using filler applied to the icon row: a tick in
 * `bad` and a warning triangle in `ok` would teach the wrong pairing to whoever
 * copies from here.
 */
const ICON_TONES: readonly IconTone[] = ['default', 'muted', 'ok', 'warn', 'info', 'bad'];
const GLYPHS: Record<IconTone, typeof Radar> = {
  default: Radar,
  muted: CloudOff,
  ok: ShieldCheck,
  warn: TriangleAlert,
  info: Radar,
  bad: TriangleAlert,
  // Drawn on a filled surface and therefore invisible on this ground: the
  // ticked `Checkbox` two blocks above is where `inverse` is on screen.
  inverse: ShieldCheck,
};

/**
 * Every role of `TYPE`, written out rather than walked, because the ORDER is the
 * reading order of the scale and `Object.keys` does not carry it.
 *
 * Its blind spot is closed by the test: a role added to `tokens.ts` and not here
 * turns the suite red instead of being quietly absent from the one screen whose
 * job is to show every role.
 */
export const TYPE_ROLES: readonly (keyof typeof TYPE)[] = [
  'display',
  'heading',
  'body',
  'caption',
  'meta',
  'metaXs',
  'mono',
  'monoSmall',
  'button',
];

/** The lines of a checklist, one sent and one still to tick. */
function checklistRows(copy: Messages) {
  return [
    { label: copy.dev.checklistDone, section: copy.dev.checklistDoneSection, done: true },
    { label: copy.dev.checklistPending, section: copy.dev.checklistPendingSection, done: false },
  ];
}

function Bench() {
  const { colors, radius, space, type, font, border } = useTheme();
  const [name, setName] = useState('');
  const [coordinates, setCoordinates] = useState('');
  const [ticked, setTicked] = useState(false);
  const scheme = useColorScheme() === 'dark' ? 'dark' : 'light';
  const tag = getLocales()[0]?.languageCode;
  const locale: Locale = isLocale(tag) ? tag : DEFAULT_LOCALE;
  const copy = copyFor(locale);
  const dev = copy.dev;

  const note = { ...type.caption, color: colors.mutedForeground, marginBottom: space.md };
  const swatchNames = Object.keys(TOKEN_SOURCE) as (keyof Palette)[];

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={SAMPLE_STUDIO} />
          <OfflineBanner label={copy.field.offlineBanner} />
        </>
      }
    >
      <PageHeader n="01" kicker={dev.kicker} title={dev.title} />
      <Text style={[type.body, { color: colors.foreground, marginBottom: space.md }]}>
        {dev.intro}
      </Text>
      <Text style={note}>{dev.onlyDev}</Text>

      <Divider />

      <SectionHeader n="02" label={dev.typography} />
      <Text style={note}>{dev.typographyNote}</Text>
      {TYPE_ROLES.map((role) => {
        const style = TYPE[role];
        // A mono role gets the figures and every other one gets the prose: the
        // monospace exists in this system for what an operator transcribes, so
        // showing it with a sentence would be showing it doing somebody else's
        // job.
        const isMono = style.fontFamily === FONT.mono;
        return (
          <View key={role} style={{ marginBottom: space.md }}>
            <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
              {`TYPE.${role} · ${style.fontFamily} ${style.fontSize}/${style.lineHeight}`}
            </Text>
            <Text style={[style, { color: colors.foreground }]}>
              {isMono ? dev.specimenData : dev.specimen}
            </Text>
          </View>
        );
      })}
      <View style={{ marginBottom: space.md }}>
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
          {`FONT.monoStrong · ${font.monoStrong}`}
        </Text>
        <Text style={[type.mono, { color: colors.foreground, fontFamily: font.monoStrong }]}>
          {dev.specimenData}
        </Text>
      </View>
      {/* The fifth cut. It is the one to check by LOOKING: a `**bold**` run of an
          article used to be painted by shifting the ink from grey to foreground,
          which works while the paragraph around it is grey and vanishes when it
          is not. Beside the regular line above, this one has to read heavier. */}
      <View style={{ marginBottom: space.md }}>
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
          {`FONT.textStrong · ${font.textStrong}`}
        </Text>
        <Text style={[type.body, { color: colors.foreground, fontFamily: font.textStrong }]}>
          {dev.specimen}
        </Text>
      </View>

      <Divider />

      <SectionHeader n="03" label={dev.colours} />
      <Text style={note}>{dev.coloursNote}</Text>
      <Text style={[type.metaXs, { color: colors.mutedForeground, marginBottom: space.sm }]}>
        {`scheme · ${scheme}`}
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.sm }}>
        {swatchNames.map((name) => (
          <View
            key={name}
            style={{
              width: '47%',
              flexDirection: 'row',
              alignItems: 'center',
              gap: space.sm,
            }}
          >
            <View
              style={{
                width: 28,
                height: 28,
                borderRadius: radius.sm,
                borderWidth: border.regular,
                borderColor: colors.border,
                backgroundColor: colors[name],
              }}
            />
            <View style={{ flexShrink: 1 }}>
              <Text numberOfLines={1} style={[type.metaXs, { color: colors.foreground }]}>
                {TOKEN_SOURCE[name]}
              </Text>
              <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{colors[name]}</Text>
            </View>
          </View>
        ))}
      </View>

      <Divider />

      <SectionHeader n="04" label={dev.rhythm} />
      <Text style={note}>{dev.rhythmNote}</Text>
      {Object.entries(SPACE).map(([name, value]) => (
        <View
          key={name}
          style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm, marginBottom: 3 }}
        >
          <Text style={[type.metaXs, { color: colors.mutedForeground, width: 64 }]}>
            {`SPACE.${name} · ${value}`}
          </Text>
          <View style={{ width: value, height: 8, backgroundColor: colors.foreground }} />
        </View>
      ))}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.md, marginTop: space.md }}>
        {Object.entries(RADIUS).map(([name, value]) => (
          <View key={name} style={{ alignItems: 'center', gap: space.xs }}>
            <View
              style={{
                width: 44,
                height: 44,
                borderRadius: value,
                borderWidth: border.regular,
                borderColor: colors.border,
                backgroundColor: colors.muted,
              }}
            />
            <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
              {`RADIUS.${name} · ${value}`}
            </Text>
          </View>
        ))}
      </View>
      <View style={{ marginTop: space.md }}>
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{`TOUCH · ${TOUCH}`}</Text>
        <View
          style={{
            height: TOUCH,
            borderWidth: border.regular,
            borderColor: colors.border,
            borderRadius: radius.button,
            marginTop: space.xs,
          }}
        />
      </View>

      <Divider />

      <SectionHeader n="05" label={dev.buttons} />
      <Text style={note}>{dev.buttonsNote}</Text>
      <View style={{ gap: space.sm, alignItems: 'flex-start' }}>
        {BUTTON_VARIANTS.map((variant) => (
          <StudioButton
            key={variant}
            variant={variant}
            label={labelFor(variant, dev)}
            onPress={() => undefined}
          />
        ))}
        <StudioButton label={dev.variantBusy} busy onPress={() => undefined} />
        <StudioButton label={dev.variantDisabled} disabled onPress={() => undefined} />
      </View>

      {/* The THREE LEVELS with the same words on all three. Six variants in a
          column say what exists; three samples of one sentence say what the
          reader's eye actually does with them, which is the argument wave 69m
          had to settle — `DESIGN.md`, «Jerarquía de acciones». */}
      <View style={{ marginTop: space.xl, gap: space.md }}>
        <Text style={[type.meta, { color: colors.mutedForeground }]}>{dev.levels}</Text>
        <Text style={note}>{dev.levelsNote}</Text>
        {(
          [
            ['default', dev.levelPrimaryNote],
            ['outline', dev.levelOutlineNote],
            ['quiet', dev.levelQuietNote],
          ] as const
        ).map(([variant, caption]) => (
          <View key={variant} style={{ gap: space.xs, alignItems: 'flex-start' }}>
            <StudioButton
              variant={variant}
              label={dev.levelSame}
              {...(variant === 'quiet' ? {} : { glyph: 'go' as const })}
              onPress={() => undefined}
            />
            <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{caption}</Text>
          </View>
        ))}
      </View>

      {/* The four glyphs, each on the level it is normally worn. */}
      <View style={{ marginTop: space.xl, gap: space.sm, alignItems: 'flex-start' }}>
        <Text style={[type.meta, { color: colors.mutedForeground }]}>{dev.glyphs}</Text>
        <Text style={note}>{dev.glyphsNote}</Text>
        <StudioButton variant="row" glyph="go" label={dev.glyphGo} onPress={() => undefined} />
        <StudioButton variant="row" glyph="out" label={dev.glyphOut} onPress={() => undefined} />
        <StudioButton variant="row" glyph="down" label={dev.glyphDown} onPress={() => undefined} />
        <StudioButton
          variant="quiet"
          glyph="back"
          label={dev.glyphBack}
          onPress={() => undefined}
        />
      </View>

      <Divider />

      <SectionHeader n="06" label={dev.notices} />
      <Text style={note}>{dev.noticesNote}</Text>
      {NOTICE_TONES.map((tone) => (
        <Notice
          key={tone}
          tone={tone}
          kicker={kickerFor(tone, dev)}
          title={titleFor(tone, dev)}
          {...(tone === 'bad'
            ? {
                description: dev.noticeBadWhy,
                actionLabel: dev.noticeAction,
                onAction: () => undefined,
              }
            : {})}
        />
      ))}
      <Text style={note}>{dev.stackNote}</Text>
      <Stack>
        <Notice tone="info" kicker={dev.toneInfo} title={dev.noticeInfo} />
        <Notice tone="warn" kicker={dev.toneWarn} title={dev.noticeWarn} />
      </Stack>

      <Divider />

      <SectionHeader n="07" label={dev.chips} />
      <Text style={note}>{dev.chipsNote}</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.sm }}>
        {CHIP_TONES.map((tone) => (
          <Chip key={tone} tone={tone} label={tone} />
        ))}
      </View>
      <Text style={[note, { marginTop: space.md }]}>{dev.chipsSizeNote}</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.sm }}>
        {CHIP_SIZES.map((size) => (
          <Chip
            key={size}
            size={size}
            tone="info"
            label={size}
            accessibilityHint={dev.chipsSizeNote}
          />
        ))}
      </View>

      <Divider />

      <SectionHeader n="08" label={dev.fields} />
      <Text style={note}>{dev.fieldsNote}</Text>
      <View style={{ gap: space.lg }}>
        <Field
          label={dev.fieldLabel}
          hint={dev.fieldHint}
          placeholder={dev.fieldPlaceholder}
          value={name}
          onChangeText={setName}
        />
        <Field
          label={dev.fieldMonoLabel}
          mono
          placeholder={dev.fieldMonoPlaceholder}
          keyboardType="numbers-and-punctuation"
          autoCapitalize="none"
          autoCorrect={false}
          value={coordinates}
          onChangeText={setCoordinates}
        />
        {/* The refused state, with its message as a SIBLING and never as a
            placeholder: a placeholder disappears the moment somebody starts
            fixing what it was complaining about. */}
        <Field
          label={dev.fieldErrorLabel}
          mono
          error={dev.fieldErrorText}
          keyboardType="number-pad"
          value="9oo"
          onChangeText={() => undefined}
        />
      </View>

      <View style={{ marginTop: space.lg, gap: space.md }}>
        {/* Two shapes: the box as a state indicator inside a row that is itself
            the target — what the checklists do — and the box as the target, with
            `hitSlop` giving the thumb its 44 pt while the drawing keeps 24. */}
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.md }}>
          <Checkbox checked />
          <Checkbox checked={false} />
          <Checkbox
            checked={ticked}
            accessibilityLabel={dev.checklistPending}
            onPress={() => setTicked((was) => !was)}
          />
          <Text style={[type.caption, { color: colors.mutedForeground, flexShrink: 1 }]}>
            {dev.checklistPending}
          </Text>
        </View>

        <View>
          <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{dev.icons}</Text>
          <Text style={note}>{dev.iconsNote}</Text>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.md }}>
            {ICON_TONES.map((tone) => (
              <Icon key={tone} icon={GLYPHS[tone]} size={20} tone={tone} />
            ))}
          </View>
        </View>

        {/* The block-level wait. `Loading` is the whole display and cannot be
            composed into anything, which is why it is not on this bench. */}
        <LoadingLine label={dev.loadingLine} />
      </View>

      <Divider />

      <SectionHeader
        n="09"
        label={dev.content}
        actionLabel={dev.sectionShortcut}
        onAction={() => undefined}
      />
      <Text style={note}>{dev.contentNote}</Text>
      <Card onPress={() => undefined} accessibilityLabel={copy.flights.detailTitle}>
        <View
          style={{
            flexDirection: 'row',
            justifyContent: 'space-between',
            alignItems: 'baseline',
          }}
        >
          <Text style={[type.heading, { color: colors.foreground }]}>
            {formatDate(SAMPLE_FLIGHT.flownOn, locale)}
          </Text>
          <Text style={[type.heading, { color: colors.foreground, fontFamily: font.mono }]}>
            {formatDuration(SAMPLE_FLIGHT.durationMin, copy.common.minutesShort)}
          </Text>
        </View>
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {SAMPLE_FLIGHT.aircraft}
        </Text>
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{SAMPLE_FLIGHT.place}</Text>
      </Card>

      <View style={{ marginTop: space.md }}>
        <Row
          label={copy.flights.maxAltitude}
          value={formatMetres(SAMPLE_FLIGHT.maxAltitudeM, locale, copy.common.metresShort)}
          stacked={false}
        />
        <Row
          label={copy.flights.maxDistance}
          value={formatMetres(SAMPLE_FLIGHT.maxDistanceM, locale, copy.common.metresShort)}
          stacked={false}
        />
        <Row
          label={copy.flights.trackPoints}
          value={String(SAMPLE_FLIGHT.trackPoints)}
          stacked={false}
          trailing={<Chip label={dev.toneOk} tone="ok" />}
        />
        {/* `null` is «no consta»: the dash is drawn by the kit and in the muted
            ink, because an absence painted in `foreground` reads as a value. */}
        <Row label={copy.fly.accuracy} value={null} stacked={false} />
        <Row label={copy.flights.place} value={SAMPLE_FLIGHT.place} mono={false} last />
      </View>

      <View style={{ marginTop: space.md }}>
        {checklistRows(copy).map((item) => (
          <View
            key={item.label}
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              gap: space.md,
              borderWidth: border.hairline,
              borderColor: colors.border,
              borderRadius: radius.md,
              backgroundColor: colors.card,
              padding: space.md,
              marginBottom: space.sm,
            }}
          >
            {/* The kit's box, which is the same twelve lines the field
                checklist and a shoot's used to draw by hand. The bench drew a
                thirteenth version of it — 22 pt and a 2 pt border against their
                24 and 1 — which is exactly the drift the extraction removes. */}
            <Checkbox checked={item.done} />
            <View style={{ flex: 1 }}>
              <Text style={[type.body, { color: colors.foreground }]}>{item.label}</Text>
              <Text style={[type.caption, { color: colors.mutedForeground }]}>{item.section}</Text>
            </View>
            <Chip
              label={item.done ? copy.field.done : copy.field.pending}
              tone={item.done ? 'ok' : 'neutral'}
            />
          </View>
        ))}
      </View>

      <View style={{ marginTop: space.md }}>
        <EmptyState
          title={copy.flights.empty}
          description={dev.emptyNote}
          actionLabel={dev.sectionShortcut}
          onAction={() => undefined}
        />
      </View>

      <Divider />

      <SectionHeader n="10" label={dev.chrome} />
      <Text style={note}>{dev.chromeNote}</Text>
      <Kicker label={copy.flights.kicker} />
    </Screen>
  );
}

/** The action each variant would carry on a real screen, never «Botón 1». */
function labelFor(variant: StudioButtonVariant, dev: DevMessages): string {
  switch (variant) {
    case 'default':
      return dev.variantDefault;
    case 'outline':
      return dev.variantOutline;
    case 'row':
      return dev.variantRow;
    case 'rowDanger':
      return dev.variantRowDanger;
    case 'danger':
      return dev.variantDanger;
    case 'quiet':
      return dev.variantQuiet;
  }
}

/** The severity label of each tone: it is the kicker and never the sentence. */
function kickerFor(tone: NoticeTone, dev: DevMessages): string {
  switch (tone) {
    case 'bad':
      return dev.toneBad;
    case 'warn':
      return dev.toneWarn;
    case 'info':
      return dev.toneInfo;
    case 'ok':
      return dev.toneOk;
    case 'neutral':
      return dev.toneNeutral;
  }
}

/** What each tone is saying, in plain Spanish and out of a real screen's world. */
function titleFor(tone: NoticeTone, dev: DevMessages): string {
  switch (tone) {
    case 'bad':
      return dev.noticeBad;
    case 'warn':
      return dev.noticeWarn;
    case 'info':
      return dev.noticeInfo;
    case 'ok':
      return dev.noticeOk;
    case 'neutral':
      return dev.noticeNeutral;
  }
}
