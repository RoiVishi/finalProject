import React, { useMemo, useState } from 'react';
import { RISK_TITLE_HE } from '../ar/riskBands.js';
import { he } from '../i18n/he.js';
import { Alert } from '../pages/AuthLayout.jsx';
import { formatDate } from '../pages/AppShell.jsx';
import ExplanationPanel from './ExplanationPanel.jsx';
import RulePanel from './RulePanel.jsx';
import TaskForm from './TaskForm.jsx';
import { deleteBlocked } from './taskForm.js';
import { RiskChip, StatusChip } from './TaskList.jsx';
import {
  STATUS_LABELS_HE, TRADE_LABELS_HE, blockerText, canManageTasks, isRuleRow, neighbours, nextStatuses,
  lastBandOf, predecessorCandidates, riskOf, zoneLabeler,
} from './taskView.js';

const t = he.tasks;

/**
 * One activity: facts, the named blocking answer (TASK-4), both directions of
 * the dependency graph (TASK-3) and the lifecycle moves (TASK-2). Everything is
 * read from the list rows; a change calls the API and asks the page to reload,
 * so the blocking verdicts of the neighbours refresh too.
 *
 * The "why" section (PRED-3, NFR-USE-1) explains the activity's risk in words;
 * while the rule is shown (PRED-23) it says how much work depends on the activity.
 *
 * Controls follow the AUTH-2 matrix (MANAGE_TASKS) only to avoid offering what
 * the server will refuse — the server is the one that enforces it.
 */
export default function TaskDetail({ task, tasks, zones, members, viewer, api, onChanged, onClose }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [pick, setPick] = useState('');
  const [editing, setEditing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const zoneLabel = useMemo(() => zoneLabeler(zones), [zones]);
  const { predecessors, dependants } = useMemo(() => neighbours(task, tasks), [task, tasks]);
  const candidates = useMemo(() => predecessorCandidates(task, tasks), [task, tasks]);
  const manage = canManageTasks(viewer?.role);
  const risk = riskOf(task, viewer);
  const rule = isRuleRow(task);
  const moves = manage ? nextStatuses(task.status) : [];

  async function run(action, after) {
    setBusy(true);
    setError(null);
    try {
      await action();
      setPick('');
      onChanged();
      after?.();
    } catch (e) {
      setError(e?.messages ?? [he.errors.generic]);
    } finally {
      setBusy(false);
    }
  }

  const noDelete = deleteBlocked(task, dependants);

  if (editing) {
    return (
      <TaskForm
        task={task}
        zones={zones}
        members={members}
        api={api}
        onSaved={() => { setEditing(false); onChanged(); }}
        onCancel={() => setEditing(false)}
      />
    );
  }

  return (
    <aside className="card td" aria-labelledby="td-title">
      <div className="td-head">
        <h2 id="td-title" className="td-title">{task.name}</h2>
        <button type="button" className="td-close" onClick={onClose} aria-label={t.close}>✕</button>
      </div>
      <div className="td-chips">
        <StatusChip task={task} />
        {/* PRED-23: an activity the rule gives no mark has nothing to title; "completed" is in the status chip. */}
        {!(rule && ['unmarked', 'done'].includes(risk)) && (
          <span className="td-risk">
            <span className="td-risk-title">{rule ? t.rule.column : RISK_TITLE_HE}</span>
            <RiskChip risk={risk} lastBand={lastBandOf(task)} rule={rule} />
          </span>
        )}
      </div>

      <dl className="project-facts td-facts">
        <dt>{t.zone}</dt><dd>{zoneLabel(task.zone)}</dd>
        <dt>{t.trade}</dt><dd>{TRADE_LABELS_HE[task.trade] ?? '—'}</dd>
        <dt>{t.assignee}</dt><dd>{task.assignee?.fullName ?? t.noAssignee}</dd>
        <dt>{t.dates}</dt><dd>{formatDate(task.plannedStart)} – {formatDate(task.plannedEnd)}</dd>
        {(task.actualStart || task.actualEnd) && (
          <><dt>{t.actual}</dt><dd>{formatDate(task.actualStart)} – {task.actualEnd ? formatDate(task.actualEnd) : '…'}</dd></>
        )}
        {task.description && <><dt>{he.project.description}</dt><dd className="pre">{task.description}</dd></>}
      </dl>

      {task.status !== 'completed' && (
        task.blocked
          ? <div className="td-blocked" role="status">{blockerText(task, tasks, zoneLabel)}</div>
          : <div className="td-free">{t.canStart}</div>
      )}

      {rule ? <RulePanel task={task} viewer={viewer} /> : <ExplanationPanel task={task} viewer={viewer} api={api} />}

      <Alert messages={error} />

      {moves.length > 0 && (
        <div className="td-section">
          <div className="eyebrow">{t.statusActions}</div>
          <div className="td-actions">
            {moves.map((s) => (
              <button
                key={s}
                type="button"
                className={s === 'planned' ? 'back-btn' : 'cta'}
                // TASK-4: "ready" is refused while anything blocks; the reason is shown above.
                disabled={busy || (s === 'ready' && task.blocked)}
                title={s === 'ready' && task.blocked ? t.readyBlocked : undefined}
                onClick={() => run(() => api.changeStatus(task.id, s))}
              >
                {t.moveTo[s] ?? STATUS_LABELS_HE[s]}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="td-section">
        <div className="eyebrow">{t.predecessors}</div>
        {predecessors.length === 0 && <p className="card-caption">{t.noPredecessors}</p>}
        <ul className="td-links">
          {predecessors.map((p) => (
            <li key={p.id}>
              <span className={p.status === 'completed' ? 'td-done' : ''}>
                {p.status === 'completed' ? '✓ ' : ''}{p.name}
              </span>
              <span className="td-link-meta">{zoneLabel(p.zone)} · {STATUS_LABELS_HE[p.status] ?? p.status}</span>
              {manage && (
                <button
                  type="button"
                  className="td-remove"
                  disabled={busy}
                  aria-label={t.removeDependency(p.name)}
                  title={t.removeDependency(p.name)}
                  onClick={() => run(() => api.removeDependency(task.id, p.id))}
                >✕</button>
              )}
            </li>
          ))}
        </ul>
        {manage && candidates.length > 0 && (
          <form
            className="td-add"
            onSubmit={(e) => { e.preventDefault(); if (pick) run(() => api.addDependency(task.id, pick)); }}
          >
            <label className="sr-only" htmlFor="td-pick">{t.addPredecessor}</label>
            <select id="td-pick" value={pick} onChange={(e) => setPick(e.target.value)}>
              <option value="">{t.choosePredecessor}</option>
              {candidates.map((c) => <option key={c.id} value={c.id}>{c.name} · {zoneLabel(c.zone)}</option>)}
            </select>
            <button type="submit" className="back-btn" disabled={busy || !pick}>{busy ? t.saving : t.add}</button>
          </form>
        )}
      </div>

      <div className="td-section">
        <div className="eyebrow">{t.dependants}</div>
        {dependants.length === 0 && <p className="card-caption">{t.noDependants}</p>}
        <ul className="td-links">
          {dependants.map((d) => (
            <li key={d.id}>
              <span>{d.name}</span>
              <span className="td-link-meta">{zoneLabel(d.zone)} · {STATUS_LABELS_HE[d.status] ?? d.status}</span>
            </li>
          ))}
        </ul>
      </div>

      {manage && (
        <div className="td-section td-manage">
          {confirming ? (
            <div role="group" aria-label={t.form.remove}>
              <p className="td-confirm">{t.form.confirm}</p>
              <div className="td-actions">
                <button
                  type="button"
                  className="back-btn danger"
                  disabled={busy}
                  onClick={() => run(async () => {
                    // Refused by the server: close the question, the reason is shown above.
                    try { await api.remove(task.id); } finally { setConfirming(false); }
                  }, onClose)}
                >
                  {t.form.confirmYes}
                </button>
                <button type="button" className="back-btn" disabled={busy} onClick={() => setConfirming(false)}>{t.form.cancel}</button>
              </div>
            </div>
          ) : (
            <div className="td-actions">
              <button type="button" className="back-btn" disabled={busy} onClick={() => setEditing(true)}>{t.form.edit}</button>
              <button
                type="button"
                className="back-btn danger"
                disabled={busy || Boolean(noDelete)}
                aria-describedby={noDelete ? 'td-no-delete' : undefined}
                onClick={() => setConfirming(true)}
              >
                {t.form.remove}
              </button>
            </div>
          )}
          {noDelete && <p id="td-no-delete" className="card-caption">{noDelete}</p>}
        </div>
      )}
    </aside>
  );
}
