import React, { useMemo } from 'react';
import {
  RISK_COLORS, RISK_LABELS_HE, RISK_TITLE_HE, WORK_COLORS, WORK_LABELS_HE, WORK_MARKS, WORK_TITLE_HE,
} from '../ar/riskBands.js';
import { he } from '../i18n/he.js';
import { formatDate } from '../pages/AppShell.jsx';
import {
  BLOCKED_LABEL_HE, RISK_STATE_HE, RULE_SORT_LABELS_HE, SORT_LABELS_HE, STATUS_LABELS_HE, TRADE_LABELS_HE,
  assigneeOptions, blockerText, floorOptions, isDefaultView, isRuleView, lastBandOf, riskOf, summarize, viewTasks, zoneLabeler,
} from './taskView.js';
import './tasks.css';

const t = he.tasks;

/**
 * Band chip — the band name only, never a number (NFR-USE-1, v6 display rule).
 * While the rule is shown (PRED-23) it carries the rule's mark; an activity with
 * no mark, or already completed, has no chip.
 */
export function RiskChip({ risk, lastBand, rule = false }) {
  if (risk === 'unmarked' || (rule && risk === 'done')) return null; // "completed" is in the status chip
  if (WORK_MARKS.includes(risk)) {
    return (
      <span className={`risk-chip ${risk}`} style={{ '--risk': WORK_COLORS[risk] }} title={WORK_TITLE_HE}>
        <span className="risk-dot" aria-hidden="true" />
        {WORK_LABELS_HE[risk]}
      </span>
    );
  }
  if (risk === 'hidden') {
    return <span className="risk-chip hidden" title={rule ? t.rule.hidden : t.hiddenRisk}>{RISK_STATE_HE.hidden}</span>;
  }
  if (risk === 'stale') {
    // KAN-26: the plan changed after this number was computed — last known only, never shown as current.
    return (
      <span className="risk-chip stale" style={{ '--risk': RISK_COLORS[lastBand] ?? RISK_COLORS.unknown }} title={t.staleRisk}>
        <span className="risk-dot" aria-hidden="true" />
        {lastBand ? `${RISK_LABELS_HE[lastBand]} · ${RISK_STATE_HE.stale}` : RISK_STATE_HE.stale}
      </span>
    );
  }
  const label = RISK_LABELS_HE[risk] ?? RISK_STATE_HE[risk] ?? RISK_STATE_HE.none;
  const color = RISK_COLORS[risk] ?? RISK_COLORS.unknown;
  return (
    <span className={`risk-chip ${risk}`} style={{ '--risk': color }} title={RISK_TITLE_HE}>
      <span className="risk-dot" aria-hidden="true" />
      {label}
    </span>
  );
}

export function StatusChip({ task }) {
  if (task.blocked && task.status !== 'completed') return <span className="chip warn">{BLOCKED_LABEL_HE}</span>;
  const kind = task.status === 'completed' ? 'ok' : task.status === 'in_progress' ? 'progress' : 'muted';
  return <span className={`chip ${kind}`}>{STATUS_LABELS_HE[task.status] ?? task.status}</span>;
}

function Select({ id, label, value, onChange, children }) {
  return (
    <label className="tl-filter" htmlFor={id}>
      <span>{label}</span>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>{children}</select>
    </label>
  );
}

/**
 * TASK-8: the project's activities with filters and sorting. Controlled — the
 * page owns filters/sort (so the default view can depend on the role) and the
 * selection (the detail panel sits beside the list).
 */
export default function TaskList({
  tasks, zones, members, viewer, filters, sort, onFilters, onSort, selectedId, onSelect,
}) {
  const shown = useMemo(() => viewTasks(tasks, filters, sort, viewer), [tasks, filters, sort, viewer]);
  const counts = summarize(tasks, shown);
  const zoneLabel = useMemo(() => zoneLabeler(zones), [zones]);
  const floors = useMemo(() => floorOptions(zones, tasks), [zones, tasks]);
  const people = useMemo(() => assigneeOptions(members), [members]);
  const set = (key) => (value) => onFilters({ ...filters, [key]: value });
  const mine = filters.assignee === 'me';
  const isSub = viewer?.role === 'subcontractor';
  const rule = isRuleView(tasks);
  const sortLabels = rule ? RULE_SORT_LABELS_HE : SORT_LABELS_HE;

  return (
    <section className="card tl" aria-labelledby="tl-title">
      <div className="tl-head">
        <h2 id="tl-title" className="tl-title">{mine ? t.myTitle : t.title}</h2>
        <div className="tl-count" data-testid="tl-count">
          {t.count(counts.shown, counts.total)}
          {counts.blocked > 0 && <span className="tl-count-blocked"> · {t.blockedCount(counts.blocked)}</span>}
        </div>
      </div>

      {rule && (
        <div className="rule-note" role="note">
          <strong>{WORK_TITLE_HE}</strong>
          <span>{t.rule.notice}</span>
        </div>
      )}

      {tasks.length > 0 && (
        <div className="tl-filters" role="group" aria-label={t.filters}>
          <Select id="f-status" label={t.status} value={filters.status} onChange={set('status')}>
            <option value="">{t.any}</option>
            {Object.entries(STATUS_LABELS_HE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            <option value="blocked">{BLOCKED_LABEL_HE}</option>
          </Select>
          <Select id="f-trade" label={t.trade} value={filters.trade} onChange={set('trade')}>
            <option value="">{t.any}</option>
            {Object.entries(TRADE_LABELS_HE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>
          <Select id="f-floor" label={t.floor} value={filters.floor} onChange={set('floor')}>
            <option value="">{t.any}</option>
            {floors.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
          </Select>
          <Select id="f-assignee" label={t.assignee} value={filters.assignee} onChange={set('assignee')}>
            <option value="">{t.any}</option>
            <option value="me">{t.me}</option>
            <option value="none">{t.unassigned}</option>
            {people.filter((p) => p.value !== viewer?.userId).map((p) => (
              <option key={p.value} value={p.value}>{p.label}</option>
            ))}
          </Select>
          <Select id="f-risk" label={rule ? t.rule.column : t.risk} value={filters.risk} onChange={set('risk')}>
            <option value="">{t.any}</option>
            {rule && Object.entries(WORK_LABELS_HE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            {!rule && ['high', 'medium', 'low', 'unknown'].map((k) => <option key={k} value={k}>{RISK_LABELS_HE[k]}</option>)}
            {!rule && <option value="stale">{RISK_STATE_HE.stale}</option>}
            {!rule && <option value="none">{RISK_STATE_HE.none}</option>}
          </Select>
          <Select id="f-sort" label={t.sort} value={sort} onChange={onSort}>
            {Object.entries(sortLabels).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>
          {!isDefaultView(viewer?.role, filters, sort) && (
            <button type="button" className="tl-reset" onClick={() => onFilters(null)}>{t.reset}</button>
          )}
        </div>
      )}

      {tasks.length === 0 && <p className="card-caption">{t.empty}</p>}
      {tasks.length > 0 && shown.length === 0 && <p className="card-caption">{t.noMatch}</p>}

      {shown.length > 0 && (
        <ul className="tl-rows">
          {shown.map((task) => {
            const risk = riskOf(task, viewer);
            const active = task.id === selectedId;
            return (
              <li key={task.id}>
                <button
                  type="button"
                  className={`tl-row${active ? ' active' : ''}${task.blocked && task.status !== 'completed' ? ' blocked' : ''}`}
                  aria-pressed={active}
                  onClick={() => onSelect(active ? null : task.id)}
                >
                  <span className="tl-main">
                    <span className="tl-name">{task.name}</span>
                    <span className="tl-meta">
                      {zoneLabel(task.zone)}
                      {task.trade && <> · {TRADE_LABELS_HE[task.trade] ?? task.trade}</>}
                      {' · '}{task.assignee?.fullName ?? t.noAssignee}
                      {' · '}{formatDate(task.plannedStart)} – {formatDate(task.plannedEnd)}
                    </span>
                    {task.blocked && task.status !== 'completed' && (
                      <span className="tl-blocker">{blockerText(task, tasks, zoneLabel)}</span>
                    )}
                  </span>
                  <span className="tl-side">
                    <StatusChip task={task} />
                    <RiskChip risk={risk} lastBand={lastBandOf(task)} rule={rule} />
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {isSub && !mine && <p className="card-caption">{rule ? t.rule.hidden : t.hiddenRisk}</p>}
    </section>
  );
}
