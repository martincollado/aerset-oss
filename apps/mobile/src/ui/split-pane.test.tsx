// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen } from '@testing-library/react-native';
import { Text } from 'react-native';
import { CONTENT_MAX_WIDTH } from './layout';
import { MASTER_WIDTH, SplitPane } from './SplitPane';

/**
 * `SplitPane`, on its own.
 *
 * ## No `SafeAreaProvider`, no window mock, and both absences are the point
 *
 * This piece reads no insets and asks no hook how wide the window is — it is a
 * row, a fixed column and a flexible one. So it renders bare, and the fact that
 * it CAN is the mechanical half of «it is dumb»: a component that needed either
 * of those would be one that had an opinion about the device, which is the
 * screen's opinion and not the layout's.
 *
 * The styles are asserted through the rendered tree rather than by a snapshot,
 * for the reason `ui.test.tsx` writes down: a snapshot of a layout records the
 * layout it happens to have today and goes green on every change that keeps the
 * shape, which is the drift these suites exist to catch.
 */

/** The flattened style of a rendered node, whatever form it was written in. */
function styleOf(node: { props: { style?: unknown } }): Record<string, unknown> {
  const flatten = (value: unknown): Record<string, unknown> => {
    if (Array.isArray(value)) return Object.assign({}, ...value.map(flatten));
    return (value ?? {}) as Record<string, unknown>;
  };
  return flatten(node.props.style);
}

/**
 * Every host `View` of the rendered tree, outermost first.
 *
 * The ROOT is included explicitly, and that is not defensive: this component's
 * outermost node IS the row, and `queryAll` walks descendants only — so without
 * this line the one style that makes the whole thing two columns is the one
 * style the suite cannot see.
 */
function views(): { props: { style?: unknown } }[] {
  const root = screen.root as unknown as {
    type: unknown;
    props: { style?: unknown };
    queryAll: (predicate: (node: { type: unknown }) => boolean) => { props: { style?: unknown } }[];
  };
  const found = root.queryAll((node) => node.type === 'View');
  return root.type === 'View' ? [root, ...found] : found;
}

describe('the two panes', () => {
  it('draws the list at a FIXED width and the detail flexible', async () => {
    await render(
      <SplitPane
        master={<Text>el libro</Text>}
        detail={<Text>un vuelo</Text>}
        emptyTitle="elige uno"
      />,
    );

    expect(screen.getByText('el libro')).toBeTruthy();
    expect(screen.getByText('un vuelo')).toBeTruthy();
    // With something chosen, the placeholder is not drawn at all.
    expect(screen.queryByText('elige uno')).toBeNull();

    const styles = views().map(styleOf);
    expect(styles).toContainEqual(expect.objectContaining({ width: MASTER_WIDTH }));
    // The row itself: the whole reason two children sit side by side.
    expect(styles).toContainEqual(expect.objectContaining({ flex: 1, flexDirection: 'row' }));
  });

  it('takes a master width when a caller has measured its own list', async () => {
    await render(<SplitPane master={<Text>el libro</Text>} masterWidth={280} emptyTitle="x" />);
    expect(views().map(styleOf)).toContainEqual(expect.objectContaining({ width: 280 }));
  });

  it('caps the DETAIL at the reading measure and never the list', async () => {
    await render(
      <SplitPane master={<Text>el libro</Text>} detail={<Text>un vuelo</Text>} emptyTitle="x" />,
    );
    const styles = views().map(styleOf);
    const capped = styles.filter((style) => style.maxWidth === CONTENT_MAX_WIDTH);
    // Exactly one column carries the cap, and it is the one that is `flex: 1`
    // and centred — the master is capped by `width` and by nothing else.
    expect(capped).toHaveLength(1);
    expect(capped[0]).toMatchObject({ flex: 1, alignSelf: 'center' });
  });

  it('puts a hairline between the two, as a view and not as a border', async () => {
    await render(<SplitPane master={<Text>el libro</Text>} emptyTitle="x" />);
    const styles = views().map(styleOf);
    // A rule of its own: a border on the master would move with `masterWidth`
    // and would be painted over by a list that had a background.
    const rule = styles.filter(
      (style) => typeof style.width === 'number' && (style.width as number) < 2,
    );
    expect(rule).toHaveLength(1);
    expect(rule[0]).toHaveProperty('backgroundColor');
    expect(styles.every((style) => style.borderRightWidth === undefined)).toBe(true);
  });
});

describe('nothing chosen yet', () => {
  it('says what the pane is for, in the caller’s own words', async () => {
    await render(
      <SplitPane
        master={<Text>el libro</Text>}
        emptyTitle="Elige un vuelo de la lista"
        emptyDescription="A la izquierda está el libro entero."
      />,
    );
    expect(screen.getByText('Elige un vuelo de la lista')).toBeTruthy();
    expect(screen.getByText('A la izquierda está el libro entero.')).toBeTruthy();
    // The list is still there: the placeholder is HALF the screen, not the
    // screen. This is what tells a two-pane empty state from an empty screen.
    expect(screen.getByText('el libro')).toBeTruthy();
  });

  it('offers no action: the way out is the list beside it', async () => {
    await render(<SplitPane master={<Text>el libro</Text>} emptyTitle="Elige un vuelo" />);
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('centres the placeholder instead of pinning it to the top', async () => {
    await render(<SplitPane master={<Text>el libro</Text>} emptyTitle="Elige un vuelo" />);
    expect(views().map(styleOf)).toContainEqual(
      expect.objectContaining({ flex: 1, justifyContent: 'center' }),
    );
  });

  it('has no opinion about the window, and no navigation: it IMPORTS neither', () => {
    // The mechanical half of «dumb», and the one a rendered assertion cannot
    // make: a piece that read `useLayout` could not be reused by a screen that
    // had already decided, and would render two different trees from one call
    // site.
    //
    // The signal reads the IMPORTS and not the whole file, on purpose: the
    // header of that module has to be able to say the words «useLayout» and
    // «navigation» to explain what it deliberately does not do, and a guard that
    // forbade the prose would be a guard that punishes the explanation. What a
    // component can reach is what it imports; the blind spot is a `require` in
    // the body, which nothing in this app does.
    const source: string = require('node:fs').readFileSync(
      require('node:path').join(__dirname, 'SplitPane.tsx'),
      'utf8',
    );
    const imports = source
      .split('\n')
      .filter((line) => line.startsWith('import'))
      .join('\n');
    expect(imports).toMatch(/react-native/);
    expect(imports).not.toMatch(/useLayout|useWindowDimensions|Dimensions/);
    expect(imports).not.toMatch(/expo-router|useRouter|useNavigation/);
  });
});
