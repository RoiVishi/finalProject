import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { TaskStatus } from './task.entity';
import { cutSizes, RankableTask, rankByDependentWork } from './work-ranking';

/**
 * PRED-23: the backend ranks the shared example exactly as the experiment code
 * does. work_ranking_example.json is written by
 * data-pipeline/src/work_ranking_example.py, whose own test fails when the file
 * no longer matches the Python. So a change of the rule on either side fails here
 * or there.
 */
interface ExamplePlan {
  name: string;
  activities: { id: string; name: string; zone: string; planned_start: string | null; predecessors: string[] }[];
  expected: { top10: number; top20: number; order: { id: string; rank: number; successors: number; mark: string }[] };
}
const example: { cut_sizes: { n_from: number; n_to: number; top10: number[]; top20: number[] }; plans: ExamplePlan[] } =
  JSON.parse(readFileSync(join(__dirname, '../../../work_ranking_example.json'), 'utf8'));

const MARKS = { top10: 'top', next10: 'next', none: null };

describe('the shared example of the ranking', () => {
  it('is there, with plans to compare', () => {
    expect(example.plans.length).toBeGreaterThan(0);
  });

  it('gives the same cut sizes for every number of activities in the table', () => {
    const { n_from: from, n_to: to, top10, top20 } = example.cut_sizes;
    const mine = Array.from({ length: to - from + 1 }, (_, i) => cutSizes(from + i));
    expect(mine.map((c) => c.top)).toEqual(top10);
    expect(mine.map((c) => c.marked)).toEqual(top20);
  });

  it.each(example.plans.map((p) => [p.name, p] as const))('ranks and marks "%s" the same', (_name, plan) => {
    const rows: RankableTask[] = plan.activities.map((a) => ({
      id: a.id, name: a.name, zone: a.zone, status: TaskStatus.PLANNED, plannedStart: a.planned_start,
      predecessors: a.predecessors.map((id) => ({ id })),
    }));
    // The example ranks the list it is given, so every activity here counts as part of it.
    const ranked = [...rankByDependentWork(rows, 'all')]
      .map(([id, w]) => ({ id, rank: w.rank, successors: w.successors, mark: w.mark }))
      .sort((a, b) => a.rank - b.rank);
    expect(ranked).toEqual(plan.expected.order.map((e) => ({
      id: e.id, rank: e.rank, successors: e.successors, mark: MARKS[e.mark as keyof typeof MARKS],
    })));
  });
});
