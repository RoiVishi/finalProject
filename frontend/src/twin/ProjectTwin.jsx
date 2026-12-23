/**
 * TWIN-3 step 2b — the Digital Twin of a real project, shown as a tab of the
 * project page. Everything it draws comes from the data the page has already
 * loaded: the project's layout (GET /projects/:id), its zones
 * (GET /projects/:id/zones) and its activities (GET /tasks, scoped by AUTH-2).
 *
 *   building  twin/schematicSpec.js  F floors × Z zones from the layout
 *   zones     twin/liveZones.js      status, risk and activities per zone
 *   AR        the same zones, so the AR view shows the same data (AR-3, AR-5)
 *
 * The 360° room view and the "realistic" model stay in the demo (/twin): they
 * have no data behind them for a real project.
 */
import React, { Suspense, useMemo, useState } from 'react';
import DigitalTwin from '../DigitalTwin.jsx';
import { arEntryFor, useArSupport } from '../ar/arSupport.js';
import { RISK_TITLE_HE, WORK_TITLE_HE, colorFor, riskLabelFor } from '../ar/riskBands.js';
import { he } from '../i18n/he.js';
import { RiskChip, StatusChip } from '../tasks/TaskList.jsx';
import { blockerText, isRuleView, lastBandOf, zoneLabeler } from '../tasks/taskView.js';
import { ZONE_STATUS_HE, liveZones, unplacedTasks } from './liveZones.js';
import { schematicSpec } from './schematicSpec.js';
import TwinLegend from './TwinLegend.jsx';
import './twin.css';

const ARView = React.lazy(() => import('../ar/ARView.jsx'));
const t = he.twin;

const statusChipClass = (s) =>
  s === ZONE_STATUS_HE.done ? 'ok' : s === ZONE_STATUS_HE.active ? 'progress' : 'muted';

/** The panel of the selected zone: its status, its risk (or the rule's mark) and its activities. */
export function ZonePanel({ zone, tasks, zones, onOpenTask }) {
  const byId = useMemo(() => new Map((tasks ?? []).map((x) => [x.id, x])), [tasks]);
  const zoneLabel = useMemo(() => zoneLabeler(zones), [zones]);
  const rule = isRuleView(tasks);
  if (!zone) return <p className="card-caption">{t.hint}</p>;

  return (
    <div className="pt-panel" data-testid="zone-panel">
      <div>
        <div className="eyebrow">{t.selected}</div>
        <h3 className="pt-zone-title">{zone.label}</h3>
      </div>
      <div className="pt-chips">
        <span className={`chip ${statusChipClass(zone.status)}`}>{zone.status}</span>
        {/* "done" and "empty" already read in the status chip; a second chip would repeat it.
            "unmarked" (PRED-23) has nothing to say. */}
        {!['done', 'empty', 'unmarked'].includes(zone.risk) && (
          <span className="risk-chip" style={{ '--risk': colorFor(zone.risk) }} title={rule ? WORK_TITLE_HE : RISK_TITLE_HE}>
            <span className="risk-dot" aria-hidden="true" />
            {rule && zone.risk === 'hidden' ? he.tasks.rule.hidden : riskLabelFor(zone.risk)}
          </span>
        )}
        {zone.blockedCount > 0 && <span className="chip warn">{t.blocked(zone.blockedCount)}</span>}
      </div>

      <div className="td-section">
        <div className="eyebrow">{t.activities}</div>
        {zone.activities.length === 0 && <p className="card-caption">{t.noActivities}</p>}
        <ul className="pt-list">
          {zone.activities.map((a) => {
            const task = byId.get(a.id) ?? a;
            const blocker = task.blocked && task.status !== 'completed' ? blockerText(task, tasks, zoneLabel) : '';
            return (
              <li key={a.id}>
                <button
                  type="button"
                  className={`pt-row${blocker ? ' blocked' : ''}`}
                  onClick={() => onOpenTask?.(a.id)}
                  aria-label={t.openTask(a.name)}
                >
                  <span className="pt-row-main">
                    <span className="tl-name">{a.name}</span>
                    {blocker && <span className="tl-blocker">{blocker}</span>}
                  </span>
                  <span className="tl-side">
                    <StatusChip task={task} />
                    <RiskChip risk={a.risk} lastBand={lastBandOf(task)} rule={rule} />
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

export default function ProjectTwin({ project, zones, tasks, viewer, onOpenTask, measure = false }) {
  const spec = useMemo(() => schematicSpec(project), [project]);
  const live = useMemo(() => liveZones(zones, tasks, viewer), [zones, tasks, viewer]);
  const unplaced = useMemo(() => unplacedTasks(zones, tasks).length, [zones, tasks]);
  const [selectedId, setSelectedId] = useState(null);
  const [inAr, setInAr] = useState(false);
  // PRED-23: with the rule, the viewer switches between the rule and the status
  // colouring. While the model is shown, the Twin stays as it was.
  const rule = isRuleView(tasks);
  const [byStatus, setByStatus] = useState(false);
  const view = !rule ? 'risk' : byStatus ? 'status' : 'rule';
  const arEntry = arEntryFor(useArSupport());

  // The selected zone is looked up again in every render, so a reload of the
  // activities updates the panel instead of showing the zone as it was.
  const selected = live.find((z) => z.id === selectedId) ?? null;
  const onSelect = (z) => setSelectedId(z?.id ?? null);

  if (!spec) return <div className="card"><p className="card-caption">{t.noLayout}</p></div>;

  return (
    <div className="pt-layout">
      <div className="pt-viewport" data-testid="project-twin">
        <DigitalTwin spec={spec} zones={live} view={view} selected={selected} onSelect={onSelect} />
        {inAr && (
          <Suspense fallback={null}>
            <ARView
              spec={spec}
              zones={live}
              view={view}
              onView={rule ? (v) => setByStatus(v === 'status') : undefined}
              selected={selected}
              onSelect={onSelect}
              onExit={() => setInAr(false)}
              measure={measure}
            />
          </Suspense>
        )}
        {!inAr && (
          <div className="glass-chips">
            {arEntry.kind === 'button' && (
              <button type="button" className="glass-chip" onClick={() => setInAr(true)}>👓 {t.ar}</button>
            )}
            {arEntry.kind === 'note' && (
              <span className="glass-chip" role="note" title={arEntry.detail} style={{ cursor: 'default', opacity: 0.75 }}>
                👓 {arEntry.label}
              </span>
            )}
          </div>
        )}
        {rule && !inAr && (
          <>
            <div className="pt-views" role="group" aria-label={t.views}>
              <button type="button" className={`glass-chip${byStatus ? '' : ' active'}`} aria-pressed={!byStatus} onClick={() => setByStatus(false)}>
                {t.viewRule}
              </button>
              <button type="button" className={`glass-chip${byStatus ? ' active' : ''}`} aria-pressed={byStatus} onClick={() => setByStatus(true)}>
                {t.viewStatus}
              </button>
            </div>
            <TwinLegend view={view} zones={live} />
          </>
        )}
      </div>
      <aside className="card pt-side">
        {rule && <p className="card-caption pt-note" role="note">{he.tasks.rule.notice}</p>}
        <ZonePanel zone={selected} tasks={tasks} zones={zones} onOpenTask={onOpenTask} />
        {unplaced > 0 && <p className="card-caption pt-unplaced">{t.unplaced(unplaced)}</p>}
      </aside>
    </div>
  );
}
