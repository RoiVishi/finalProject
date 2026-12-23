import { TaskStatus } from './task.entity';
import { cutSizes, RankableTask, rankByDependentWork, roundHalfToEven } from './work-ranking';

/** PRED-23 — the rule of the experiments (e3_metrics.platform_order, cut_sizes) in the platform. */
const t = (id: string, start: string | null, preds: string[] = [], more: Partial<RankableTask> = {}): RankableTask => ({
  id, name: id, zone: 'floor-1/zone-1', status: TaskStatus.PLANNED, plannedStart: start,
  predecessors: preds.map((p) => ({ id: p })), ...more,
});
const order = (m: ReturnType<typeof rankByDependentWork>) =>
  [...m.entries()].sort((a, b) => a[1].rank - b[1].rank).map(([id]) => id);

describe('cutSizes — the same rounding as the experiments', () => {
  it('sends a half to the even neighbour, as Python does and Math.round does not', () => {
    expect([0.5, 1.5, 2.5, 3.5, 4.5, 2.4, 2.6].map(roundHalfToEven)).toEqual([0, 2, 2, 4, 4, 2, 3]);
  });

  // values printed by data-pipeline/src/e3_metrics.py cut_sizes(n)
  it.each([
    [1, 1, 1], [3, 1, 1], [5, 1, 1], [8, 1, 2], [13, 1, 3], [15, 2, 3], [24, 2, 5], [25, 2, 5],
    [35, 4, 7], [45, 4, 9], [65, 6, 13], [85, 8, 17], [100, 10, 20], [600, 60, 120],
  ])('n=%i: top %i, marked %i', (n, top, marked) => {
    expect(cutSizes(n)).toEqual({ top, marked });
  });

  it('marks nothing in an empty project', () => {
    expect(cutSizes(0)).toEqual({ top: 0, marked: 0 });
    expect(rankByDependentWork([]).size).toBe(0);
  });
});

describe('rankByDependentWork — the order', () => {
  it('puts more direct successors first, whatever the dates', () => {
    const m = rankByDependentWork([
      t('late-hub', '2026-06-01'), t('early', '2026-01-01'),
      t('x', '2026-07-01', ['late-hub']), t('y', '2026-07-02', ['late-hub', 'early']),
    ]);
    expect(order(m)).toEqual(['late-hub', 'early', 'x', 'y']);
    expect(m.get('late-hub')).toMatchObject({ successors: 2, rank: 1, of: 4 });
  });

  it('counts direct successors only, not the whole chain behind them', () => {
    const m = rankByDependentWork([t('a', '2026-01-01'), t('b', '2026-01-02', ['a']), t('c', '2026-01-03', ['b'])]);
    expect(m.get('a')!.successors).toBe(1);
  });

  it('breaks a tie by the earlier planned start, then name, then zone, then id', () => {
    const m = rankByDependentWork([
      t('4', '2026-01-02', [], { name: 'א' }),
      t('3', '2026-01-01', [], { name: 'ב', zone: 'floor-2/zone-1' }),
      t('2', '2026-01-01', [], { name: 'ב', zone: 'floor-1/zone-1' }),
      t('1', '2026-01-01', [], { name: 'ב', zone: 'floor-2/zone-1' }),
      t('0', '2026-01-01', [], { name: 'א' }),
    ]);
    expect(order(m)).toEqual(['0', '2', '1', '3', '4']);
  });

  it('puts an activity with no planned start after the dated ones of the same number', () => {
    const m = rankByDependentWork([
      t('undated', null, [], { name: 'א' }), t('dated', '2030-01-01', [], { name: 'ת' }),
      t('undated-hub', null), t('x', '2026-01-01', ['undated-hub']),
    ]);
    expect(order(m)).toEqual(['undated-hub', 'x', 'dated', 'undated']);
    // whichever of the two the sort happens to look at first
    const pair = [t('u', null), t('d', '2030-01-01')];
    expect(order(rankByDependentWork(pair))).toEqual(['d', 'u']);
    expect(order(rankByDependentWork([...pair].reverse()))).toEqual(['d', 'u']);
  });

  it('gives the same marks when the project is re-created with new random ids', () => {
    const project = (ids: string[]) => {
      const [a, b, c, d] = ids;
      return rankByDependentWork([
        t(a, '2026-01-01', [], { name: 'צנרת' }), t(b, '2026-01-01', [], { name: 'חשמל' }),
        t(c, '2026-02-01', [a], { name: 'גבס' }), t(d, '2026-02-01', [b], { name: 'מיזוג' }),
      ]);
    };
    const first = project(['f', 'a', 'x', 'y']);
    const second = project(['a', 'f', 'y', 'x']);
    expect(first.get('a')!.rank).toBe(1);      // חשמל, whatever its id
    expect(second.get('f')!.rank).toBe(1);
  });

  it('does not depend on the order in which the rows were loaded, and does not change them', () => {
    const rows = [t('a', '2026-01-01'), t('b', '2026-01-01', ['a']), t('c', '2026-01-02', ['a', 'b'])];
    const before = JSON.stringify(rows);
    expect(order(rankByDependentWork([...rows].reverse()))).toEqual(order(rankByDependentWork(rows)));
    expect(JSON.stringify(rows)).toBe(before);
  });
});

describe('rankByDependentWork — the marks', () => {
  // 20 activities: 2 top, 2 next. "hub" has 3 successors, the others none or one.
  const plan = () => {
    const rows = [t('hub', '2026-03-01'), t('a', '2026-01-01'), t('b', '2026-01-01'), t('c', '2026-01-05'), t('d', '2026-01-09')];
    for (let i = 0; i < 15; i += 1) {
      const preds = i < 3 ? ['hub'] : i < 7 ? [['a', 'b', 'c', 'd'][i - 3]] : [];
      rows.push(t(`z${String(i).padStart(2, '0')}`, '2026-05-01', preds));
    }
    return rows;
  };

  it('marks the first 10% "top", the next 10% "next" and the rest not at all', () => {
    const m = rankByDependentWork(plan());
    const marks = order(m).map((id) => m.get(id)!.mark);
    expect(marks.slice(0, 5)).toEqual(['top', 'top', 'next', 'next', null]);
    expect(marks.slice(4).every((x) => x === null)).toBe(true);
  });

  it('says when the tie-break decided the mark, and by what', () => {
    const m = rankByDependentWork(plan());
    expect(m.get('hub')!.tieBrokenBy).toBeNull();        // alone with its number
    expect(m.get('a')).toMatchObject({ mark: 'top', tieBrokenBy: 'name' });    // b: same number, same date
    expect(m.get('b')).toMatchObject({ mark: 'next', tieBrokenBy: 'name' });
    expect(m.get('c')).toMatchObject({ mark: 'next', tieBrokenBy: 'start' });
    expect(m.get('d')).toMatchObject({ mark: null, tieBrokenBy: 'start' });    // lost its mark to the tie
    expect(m.get('z00')!.tieBrokenBy).toBeNull();        // tied, but no mark depended on it
  });
});

describe('rankByDependentWork — an activity that nothing depends on (decision 11)', () => {
  it('is never marked, and its place is not given to another', () => {
    // 10 activities: 1 top, 1 next. Only "a" has a successor.
    const rows = [t('a', '2026-01-01'), t('b', '2026-01-02', ['a'])];
    for (let i = 0; i < 8; i += 1) rows.push(t(`z${i}`, '2026-02-01'));
    const m = rankByDependentWork(rows);
    expect(m.get('a')).toMatchObject({ mark: 'top', tieBrokenBy: null });
    expect(m.get('b')).toMatchObject({ successors: 0, rank: 2, mark: null, tieBrokenBy: null });
    expect([...m.values()].filter((x) => x.mark !== null)).toHaveLength(1);
  });

  it('leaves the end of a project with no mark at all', () => {
    const m = rankByDependentWork([t('paint', '2026-01-01'), t('clean', '2026-01-02')]);
    expect([...m.values()].map((x) => x.mark)).toEqual([null, null]);
  });
});

describe('rankByDependentWork — which activities are ranked (decision 2)', () => {
  const done = { status: TaskStatus.COMPLETED };
  const rows = [
    t('done-hub', '2026-01-01', [], done), t('done', '2026-01-02', ['done-hub'], done),
    t('open-1', '2026-02-01', ['done-hub', 'done']), t('open-2', '2026-03-01', ['open-1']),
  ];

  it('the whole plan by default, as measured', () => {
    expect(order(rankByDependentWork(rows))).toEqual(['done-hub', 'done', 'open-1', 'open-2']);
  });

  it('open activities only: completed ones leave the ranking, the counts stay', () => {
    const m = rankByDependentWork(rows, 'open');
    expect(order(m)).toEqual(['open-1', 'open-2']);
    expect(m.get('open-1')).toMatchObject({ successors: 1, rank: 1, of: 2 });
    expect(m.has('done-hub')).toBe(false);
  });

  it('on planning day the two are the same', () => {
    const fresh = rows.map((r) => ({ ...r, status: TaskStatus.PLANNED }));
    expect(rankByDependentWork(fresh, 'open')).toEqual(rankByDependentWork(fresh, 'all'));
  });
});
