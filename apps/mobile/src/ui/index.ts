// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The kit. One import for every screen, and the ONLY place a screen may take a
 * piece of chrome from.
 *
 * Each file next to this one says in its header which piece of `apps/web` it
 * mirrors and what differs on a phone, so a change to the studio's kit has a
 * named counterpart here instead of two identities drifting apart the way the
 * colours did before `tokens.test.ts` existed.
 */
export { Card } from './Card';
export { Checkbox } from './Checkbox';
export { Chip, type ChipSize, type ChipTone } from './Chip';
export { Divider } from './Divider';
export { EmptyState } from './EmptyState';
export { Field, type FieldProps } from './Field';
export {
  type FormFactor,
  type FormFactorInfo,
  formFactorOf,
  TABLET_MIN_SHORT_SIDE,
  useFormFactor,
} from './form-factor';
export { columnsFor, Grid, type GridProps, type PaneSplit, paneSplit } from './Grid';
export { Icon, type IconTone } from './Icon';
export { Kicker } from './Kicker';
export { LoadingLine } from './LoadingLine';
export {
  CONTENT_MAX_WIDTH,
  type Layout,
  type Orientation,
  RAIL_WIDTH,
  REGULAR_MIN_WIDTH,
  useLayout,
  type WidthClass,
} from './layout';
export { NavRail } from './NavRail';
export { Notice, type NoticeTone } from './Notice';
export { OfflineBanner } from './OfflineBanner';
export { PageHeader } from './PageHeader';
export { Row } from './Row';
export { Loading, Screen } from './Screen';
export { SectionHeader } from './SectionHeader';
export { MASTER_WIDTH, SplitPane } from './SplitPane';
export { Stack, useSpacedByParent } from './Stack';
export { type ActionGlyph, StudioButton, type StudioButtonVariant } from './StudioButton';
export { StudioHeader } from './StudioHeader';
export { TAB_ICONS, TABS, TabBar, type TabBarProps, type TabDefinition } from './TabBar';
