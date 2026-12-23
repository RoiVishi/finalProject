/**
 * TASK-2 (KAN-140): what the activity form sends. Pure functions, so every rule
 * here runs under `node --test`. The server validates again and has the last word.
 */
import { he } from '../i18n/he.js';

const e = he.tasks.form.errors;
const day = (iso) => (iso ? String(iso).slice(0, 10) : '');

/** The form's fields for a new activity, or for the one being edited. */
export const formOf = (task) => ({
  name: task?.name ?? '',
  zone: task?.zone ?? '',
  trade: task?.trade ?? '',
  plannedStart: day(task?.plannedStart),
  plannedEnd: day(task?.plannedEnd),
  assigneeId: task?.assignee?.id ?? '',
  description: task?.description ?? '',
});

/** Field -> message; empty when the form can be sent. */
export function formErrors(f) {
  const errors = {};
  if (f.name.trim().length < 2) errors.name = e.name;
  if (!f.zone) errors.zone = e.zone;
  if (!f.trade) errors.trade = e.trade;
  if (f.plannedStart && f.plannedEnd && f.plannedEnd < f.plannedStart) errors.plannedEnd = e.order;
  return errors;
}

/** Calendar days of the plan, first and last included; null while a date is missing. */
export function planDays(start, end) {
  if (!start || !end) return null;
  return Math.round((Date.parse(end) - Date.parse(start)) / 86_400_000) + 1;
}

/** Body of POST /tasks: only what was filled in. */
export function createBody(projectId, f) {
  const days = planDays(f.plannedStart, f.plannedEnd);
  return {
    projectId,
    name: f.name.trim(),
    zone: f.zone,
    trade: f.trade,
    ...(f.plannedStart && { plannedStart: f.plannedStart }),
    ...(f.plannedEnd && { plannedEnd: f.plannedEnd }),
    ...(days && { estimatedDurationDays: days }),
    ...(f.assigneeId && { assigneeId: f.assigneeId }),
    ...(f.description.trim() && { description: f.description.trim() }),
  };
}

/**
 * Body of PATCH /tasks/:id: only the fields that changed, so an edit of the name
 * never touches the plan. A cleared date or assignee is sent as null; a cleared
 * description as '' (the server trims it). {} when nothing changed.
 */
export function updateBody(task, f) {
  const before = formOf(task);
  const body = {};
  for (const key of ['name', 'description']) {
    if (f[key].trim() !== before[key].trim()) body[key] = f[key].trim();
  }
  for (const key of ['zone', 'trade']) if (f[key] !== before[key]) body[key] = f[key];
  for (const key of ['plannedStart', 'plannedEnd', 'assigneeId']) {
    if (f[key] !== before[key]) body[key] = f[key] || null;
  }
  if ('plannedStart' in body || 'plannedEnd' in body) {
    body.estimatedDurationDays = planDays(f.plannedStart, f.plannedEnd);
  }
  return body;
}

/** Why the activity cannot be deleted, or null. Mirrors TasksService.remove(). */
export function deleteBlocked(task, dependants) {
  if (task.status === 'in_progress' || task.status === 'completed') return he.tasks.form.deleteStarted;
  if (dependants.length > 0) return he.tasks.form.deleteDependants;
  return null;
}
