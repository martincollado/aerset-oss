// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen } from '@testing-library/react-native';
import { Text, useWindowDimensions } from 'react-native';
import { columnsFor, Grid, paneSplit } from './Grid';
import type { Layout, Orientation, WidthClass } from './layout';

/**
 * DIVIDING THE WIDTH, over the devices this app runs on.
 *
 * The hook is mocked at its OWN module and read through `react-native`'s barrel,
 * the pairing `layout.test.ts` writes down. The numbers below are devices and
 * never round figures: 820 is the iPad Air in portrait, 1180 the same one on its
 * side, 402 a phone and 852 that phone lying down.
 *
 * What this file is FOR, beyond «it renders»: that a compact window comes out of
 * `Grid` with NOTHING added to its tree, and that the two-pane arithmetic
 * subtracts the rail — which is the one number `useLayout()` does not publish and
 * the one a screen would forget.
 */
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;

function layoutOf(width: number, height: number): Layout {
  const widthClass: WidthClass = width >= 768 ? 'regular' : 'compact';
  const orientation: Orientation = width > height ? 'landscape' : 'portrait';
  return { widthClass, orientation, width, height, isRegular: widthClass === 'regular' };
}

/** The gutters and the gap the two screens that split really pass. */
const GUTTER = 16;
const GAP = 24;

type Node = { type: string; props: { style?: Record<string, unknown> }; children: Node[] | null };

/** Every rendered host node whose style says it is a row: i.e. a grid row. */
function rows(): Node[] {
  const tree = screen.toJSON() as unknown;
  const found: Node[] = [];
  const walk = (node: unknown) => {
    if (!node || typeof node !== 'object') return;
    if (Array.isArray(node)) {
      for (const child of node) walk(child);
      return;
    }
    const typed = node as Node;
    const style = typed.props?.style as { flexDirection?: string } | undefined;
    if (style?.flexDirection === 'row') found.push(typed);
    for (const child of typed.children ?? []) walk(child);
  };
  walk(tree);
  return found;
}

function paint(width: number, height: number, cards: number, max?: number) {
  dimensions.mockReturnValue({ width, height, scale: 2, fontScale: 1 });
  return render(
    <Grid {...(max === undefined ? {} : { max })}>
      {Array.from({ length: cards }, (_card, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: a fixture card has no identity but its rank
        <Text key={`card-${index}`}>{`card ${index + 1}`}</Text>
      ))}
    </Grid>,
  );
}

describe('how many columns', () => {
  it.each([
    ['iPhone 16 Pro, portrait', 1, 402, 874],
    ['iPhone SE on its side, still compact', 1, 667, 375],
    ['iPad Air, portrait', 2, 820, 1180],
    ['iPad mini, portrait', 2, 768, 1024],
    ['iPad Air, landscape', 3, 1180, 820],
    ['iPad Pro 12.9", landscape', 3, 1366, 1024],
  ])('reads %s as %d columns', (_device, columns, width, height) => {
    expect(columnsFor(layoutOf(width, height))).toBe(columns);
  });

  it('lets `max` make the grid narrower and never wider', () => {
    const landscape = layoutOf(1180, 820);
    expect(columnsFor(landscape, 2)).toBe(2);
    // A screen that asked for four would be overruling the measure with a
    // preference, so the cap can only bite downwards.
    expect(columnsFor(landscape, 4)).toBe(3);
    expect(columnsFor(layoutOf(402, 874), 3)).toBe(1);
  });

  it('never answers zero, whatever a caller passes', () => {
    expect(columnsFor(layoutOf(1180, 820), 0)).toBe(1);
    expect(columnsFor(layoutOf(1180, 820), -1)).toBe(1);
  });
});

describe('whether two panes fit', () => {
  it('splits an iPad in LANDSCAPE', () => {
    expect(paneSplit(layoutOf(1180, 820), GUTTER, GAP)).toMatchObject({ split: true, first: 396 });
  });

  it('does NOT split an iPad in portrait, which is the measurement and not the class', () => {
    // 820 minus the rail and the gutters is 556, and two panes need 396 + 24 +
    // 360. The width class says «regular» and the room says no.
    expect(paneSplit(layoutOf(820, 1180), GUTTER, GAP).split).toBe(false);
    expect(paneSplit(layoutOf(1024, 1366), GUTTER, GAP).split).toBe(false);
  });

  it('does NOT split a phone on its side, which is regular by width', () => {
    expect(paneSplit(layoutOf(852, 393), GUTTER, GAP).split).toBe(false);
  });

  it('never splits a compact window, whatever the arithmetic says', () => {
    // A 767 pt window has more room than a 768 pt one has after its rail, so
    // without the class this would come out split.
    expect(paneSplit(layoutOf(767, 1024), GUTTER, GAP).split).toBe(false);
  });

  it('subtracts the RAIL, which is what the hook does not publish', () => {
    // The same number with and without a rail is the whole trap: 1180 − 232 −
    // 32 = 916 fits two panes of 360; 1180 with nothing taken off would fit
    // panes this arithmetic must never promise.
    const wide = paneSplit(layoutOf(1180, 820), GUTTER, GAP, 360);
    expect(wide).toEqual({ split: true, first: 360, gap: GAP });
    // 232 pt narrower is the same screen with the rail already gone.
    expect(paneSplit(layoutOf(948, 820), GUTTER, GAP, 360).split).toBe(false);
  });

  it('reports a first pane of ZERO when there is only one column', () => {
    // `first` is a width to draw with, so a screen that read it without asking
    // `split` first would lay out a 396 pt column that is not there.
    expect(paneSplit(layoutOf(402, 874), GUTTER, GAP).first).toBe(0);
  });
});

describe('the grid itself', () => {
  it('adds NOTHING to the tree on a compact window', async () => {
    await paint(402, 874, 5);
    // Not «one column»: no wrapper at all. A component that is always in the
    // tree and only sometimes does something is one that changed every phone
    // screen to serve a tablet.
    // The library's own root is a synthetic node with an empty `type`, so what
    // the grid rendered is its children — five `Text` nodes and not one `View`.
    const root = screen.toJSON() as unknown as Node;
    expect(root.type).toBe('');
    expect(root.children).toHaveLength(5);
    expect((root.children ?? []).every((node) => node.type === 'Text')).toBe(true);
    expect(rows()).toHaveLength(0);
  });

  it('lays five cards out in two rows of three on a regular landscape window', async () => {
    await paint(1180, 820, 5);
    const painted = rows();
    expect(painted).toHaveLength(2);
    // A short last row is padded, because a lone card stretched across the whole
    // width in a grid reads as a different kind of thing.
    expect(painted[0]?.children).toHaveLength(3);
    expect(painted[1]?.children).toHaveLength(3);
    for (let card = 1; card <= 5; card += 1) {
      expect(screen.getByText(`card ${card}`)).toBeTruthy();
    }
  });

  it('lays them out in twos on a regular PORTRAIT window', async () => {
    await paint(820, 1180, 5);
    expect(rows()).toHaveLength(3);
  });

  it('honours `max`, so cards that stop being readable narrow keep their width', async () => {
    await paint(1180, 820, 4, 2);
    expect(rows()).toHaveLength(2);
  });

  it('gives every cell the same share of the row', async () => {
    await paint(1180, 820, 3);
    // `flex: 1` and not a percentage: three cards share what is left after two
    // gaps, with nothing having to guess what a gap costs.
    for (const cell of rows()[0]?.children ?? []) {
      expect(cell.props.style).toMatchObject({ flex: 1 });
    }
  });
});
