import { TaskStatus } from './task.entity';

/**
 * PRED-23 (KAN-139): "activities that the most work depends on".
 *
 * The rule, as measured in the experiments (data-pipeline/src/e3_metrics.py:
 * platform_order, cut_sizes):
 *   1. more direct successors first;
 *   2. a tie goes to the earlier planned start;
 *   3. the first 10% are marked 'top', the next 10% 'next'.
 *
 * Three things are the platform's own (Roi and Shira, 23.12.2026):
 *   - a tie on both goes to the activity's name, then its zone, then its id. The
 *     experiments used the activity's number in the plan; the platform's id is
 *     random, so on its own it would move the mark whenever a project is re-created;
 *   - an activity with no planned start comes after the dated ones in a tie;
 *   - an activity that nothing depends on is never marked, even inside the first 20%:
 *     "the most work depends on it" would be untrue. Its place is not given to another.
 *
 * This describes the structure of the plan. It is not a risk and not schedule
 * criticality: an activity with many successors may still have float.
 *
 * Pure, and computed on every read: nothing is stored, so nothing goes stale, and
 * it does not need the AI service.
 */
export type WorkMark = 'top' | 'next';

export interface WorkRank {
  /** Activities that wait directly for this one. */
  successors: number;
  /** 1-based place in the ranking, out of `of`. */
  rank: number;
  of: number;
  mark: WorkMark | null;
  /**
   * What decided the mark when the number of successors alone did not:
   * activities with the same number carry a different mark. 'start' = the planned
   * start separated them; 'name' = the start was equal too. null = no tie involved.
   */
  tieBrokenBy: 'start' | 'name' | null;
}

export interface RankableTask {
  id: string;
  name: string;
  zone?: string | null;
  status: TaskStatus;
  plannedStart?: string | null;
  predecessors?: { id: string }[];
}

/**
 * Which activities enter the ranking. 'all' is the whole plan, as measured. 'open'
 * leaves out completed activities; it was not measured in mid-project and waits for
 * the advisor's answer (question of 23.12.2026). Changing it is a decision for the
 * experiment log, not a setting.
 */
export type RankingPopulation = 'all' | 'open';
export const RANKING_POPULATION: RankingPopulation = 'all';

const TOP_SHARE = 0.1;
const MARKED_SHARE = 0.2;

/** Python's round(): a half goes to the even neighbour. Math.round gives 3 for 2.5, Python gives 2. */
export function roundHalfToEven(x: number): number {
  const floor = Math.floor(x);
  const rest = x - floor;
  if (rest !== 0.5) return Math.round(x);
  return floor % 2 === 0 ? floor : floor + 1;
}

/** How many of `n` activities are 'top', and how many are marked at all (e3_metrics.cut_sizes). */
export function cutSizes(n: number): { top: number; marked: number } {
  if (n <= 0) return { top: 0, marked: 0 };
  const top = Math.max(1, roundHalfToEven(TOP_SHARE * n));
  return { top, marked: Math.max(top, roundHalfToEven(MARKED_SHARE * n)) };
}

const day = (iso?: string | null) => (iso ? String(iso).slice(0, 10) : null);
const compare = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

/** Dated before undated, then the earlier date. */
function compareStart(a: string | null, b: string | null): number {
  if (a === b) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  return compare(a, b);
}

/**
 * The ranking of one project, by activity id. `tasks` is the WHOLE project: the
 * successors are always counted over the full plan, whatever the population.
 */
export function rankByDependentWork(
  tasks: RankableTask[],
  population: RankingPopulation = RANKING_POPULATION,
): Map<string, WorkRank> {
  const successors = new Map<string, number>();
  for (const t of tasks) {
    for (const id of new Set((t.predecessors ?? []).map((p) => p.id))) {
      successors.set(id, (successors.get(id) ?? 0) + 1);
    }
  }

  const rows = tasks
    .filter((t) => population === 'all' || t.status !== TaskStatus.COMPLETED)
    .map((t) => ({
      id: t.id,
      n: successors.get(t.id) ?? 0,
      start: day(t.plannedStart),
      name: (t.name ?? '').trim(),
      zone: t.zone ?? '',
    }))
    .sort((a, b) =>
      (b.n - a.n)
      || compareStart(a.start, b.start)
      || compare(a.name, b.name)
      || compare(a.zone, b.zone)
      || compare(a.id, b.id));

  const { top, marked } = cutSizes(rows.length);
  const markAt = (i: number): WorkMark | null => {
    if (rows[i].n === 0) return null;
    return i < top ? 'top' : i < marked ? 'next' : null;
  };

  // The marks found among the activities that share a number, and a number + start.
  const marksOf = (key: (r: (typeof rows)[number]) => string) => {
    const seen = new Map<string, Set<WorkMark | null>>();
    rows.forEach((r, i) => {
      const k = key(r);
      if (!seen.has(k)) seen.set(k, new Set());
      seen.get(k)!.add(markAt(i));
    });
    return (r: (typeof rows)[number]) => seen.get(key(r))!.size > 1;
  };
  const numberIsSplit = marksOf((r) => String(r.n));
  const startIsSplit = marksOf((r) => `${r.n}|${r.start}`);

  return new Map(rows.map((r, i) => [r.id, {
    successors: r.n,
    rank: i + 1,
    of: rows.length,
    mark: markAt(i),
    tieBrokenBy: startIsSplit(r) ? 'name' : numberIsSplit(r) ? 'start' : null,
  }]));
}
