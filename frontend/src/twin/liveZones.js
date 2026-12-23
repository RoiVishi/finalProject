/**
 * TWIN-3 (KAN-45) — the Digital Twin's zones from live project data.
 *
 * Input: the F×Z zone list of GET /projects/:id/zones and the rows of
 * GET /tasks?projectId= (already scoped by AUTH-2 on the server). Output: one
 * Twin zone per layout zone, with its status, its risk and its activities.
 * Pure functions, so every rule here runs under `node --test`; the 2D Twin and
 * the AR view both render what this module returns, so there is one data path.
 *
 * Rules agreed by Roi and Shira on 16.12.2026:
 *  - Status of a zone: "הושלם" when every activity in it is completed,
 *    "בתהליך" when at least one has started (in progress or completed),
 *    "טרם החל" when none has started, "אין משימות" when it has no activity.
 *  - Risk of a zone: the highest band among its activities that are not
 *    completed, as this viewer may see it (riskOf in tasks/taskView.js, so a
 *    subcontractor sees no risk of another trade's activity here either).
 *
 * Numbering: the backend counts floors and zones from 1 ("floor-3/zone-2");
 * the Twin geometry counts from 0. `floor` and `zoneIndex` below are 0-based.
 */
import { WORK_MARKS } from '../ar/riskBands.js';
import { isRuleView, riskOf } from '../tasks/taskView.js';

export const ZONE_STATUS_HE = {
  done: 'הושלם',
  active: 'בתהליך',
  notStarted: 'טרם החל',
  empty: 'אין משימות',
};

const BAND_ORDER = ['low', 'medium', 'high'];
const STARTED = new Set(['in_progress', 'completed']);
const ROOM_TYPES = ['living', 'bedroom', 'dining', 'office'];

/** Status of a zone from the lifecycle of its activities. */
export function zoneStatus(activities) {
  if (activities.length === 0) return ZONE_STATUS_HE.empty;
  if (activities.every((t) => t.status === 'completed')) return ZONE_STATUS_HE.done;
  if (activities.some((t) => STARTED.has(t.status))) return ZONE_STATUS_HE.active;
  return ZONE_STATUS_HE.notStarted;
}

/**
 * Risk of a zone, for this viewer:
 *  - 'empty'  no activity in the zone
 *  - 'done'   every activity is completed
 *  - 'low' | 'medium' | 'high'  the highest current band among open activities
 *  - otherwise the state of the open activities, most informative first:
 *    'stale' (a band exists but is being recalculated), 'unknown' (the service
 *    abstained), 'hidden' (all open activities belong to someone else and the
 *    viewer is a subcontractor), 'none' (no prediction yet)
 * While the server ranks by the rule (PRED-23): 'top' | 'next', the strongest
 * mark among the open activities; 'hidden' as above; otherwise 'unmarked'.
 */
export function zoneRisk(activities, viewer) {
  if (activities.length === 0) return 'empty';
  const open = activities.filter((t) => t.status !== 'completed');
  if (open.length === 0) return 'done';

  const states = open.map((t) => riskOf(t, viewer));
  if (isRuleView(open)) {
    return WORK_MARKS.find((m) => states.includes(m)) ?? (states.every((s) => s === 'hidden') ? 'hidden' : 'unmarked');
  }
  const bands = states.filter((s) => BAND_ORDER.includes(s));
  if (bands.length > 0) {
    return bands.reduce((a, b) => (BAND_ORDER.indexOf(b) > BAND_ORDER.indexOf(a) ? b : a));
  }
  for (const s of ['stale', 'unknown']) if (states.includes(s)) return s;
  if (states.every((s) => s === 'hidden')) return 'hidden';
  return 'none';
}

/** One activity as the zone panel shows it. */
function activityView(task, viewer, nameOf) {
  const risk = riskOf(task, viewer);
  return {
    id: task.id,
    name: task.name,
    status: task.status,
    blocked: Boolean(task.blocked),
    blockers: task.blockers ?? null,
    // What it waits for, by name; the AR card has no room for the full sentence of blockerText().
    blockedBy: Array.isArray(task.blockers) ? task.blockers.map((b) => nameOf.get(b.id) ?? b.label) : [],
    risk,
    // PRED-23: the reason for a mark. Never of an activity this viewer may not see ranked (AUTH-2).
    workRank: risk === 'hidden' ? null : task.workRank ?? null,
    assignee: task.assignee ?? null,
  };
}

/**
 * The Twin zones of a project. `zones` is the backend list (1-based floor and
 * zone); `tasks` the rows of the project; `viewer` { userId, role } or null.
 * The order of `zones` is kept, so a layout always yields the same sequence.
 */
export function liveZones(zones, tasks, viewer) {
  const byZone = new Map();
  const nameOf = new Map((tasks ?? []).map((t) => [t.id, t.name]));
  for (const t of tasks ?? []) {
    if (!t.zone) continue;
    if (!byZone.has(t.zone)) byZone.set(t.zone, []);
    byZone.get(t.zone).push(t);
  }

  return (zones ?? []).map((z) => {
    const rows = byZone.get(z.id) ?? [];
    const status = zoneStatus(rows);
    const floor = z.floor - 1;
    const zoneIndex = z.zone - 1;
    return {
      id: z.id,
      floor,
      zoneIndex,
      label: z.label,
      floorLabel: z.floorLabel,
      zoneLabel: z.zoneLabel,
      status,
      risk: zoneRisk(rows, viewer),
      activities: rows.map((t) => activityView(t, viewer, nameOf)),
      blockedCount: rows.filter((t) => t.blocked).length,
      // Furniture and panoramas only: a zone with no work started shows a
      // construction shell, the others a furnished room.
      roomType:
        status === ZONE_STATUS_HE.notStarted || status === ZONE_STATUS_HE.empty
          ? 'construction'
          : ROOM_TYPES[(floor + zoneIndex * 2) % ROOM_TYPES.length],
    };
  });
}

/** Activities whose zone is empty or not in the layout — the Twin cannot place them. */
export function unplacedTasks(zones, tasks) {
  const ids = new Set((zones ?? []).map((z) => z.id));
  return (tasks ?? []).filter((t) => !t.zone || !ids.has(t.zone));
}
