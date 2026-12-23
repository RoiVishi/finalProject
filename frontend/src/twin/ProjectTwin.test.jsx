/**
 * TWIN-3 step 2b: the project's Twin tab draws the zones of the project's
 * layout with the status, risk and activities of its real tasks.
 *
 * WebGL cannot run in a simulated browser, so the 3D Twin and the AR view are
 * replaced by stand-ins that expose only what ProjectTwin hands them: the zones
 * and the onSelect callback. Everything else (liveZones, the panel, the chips)
 * is the real code.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../DigitalTwin.jsx', () => ({
  default: function TwinStandIn({ spec, zones, view, selected, onSelect }) {
    return (
      <div>
        <output data-testid="spec">{`${spec.floors}x${spec.zonesPerFloor}`}</output>
        {zones.map((z) => (
          <button key={z.id} data-testid={`zone-${z.id}`} data-status={z.status} data-risk={z.risk} onClick={() => onSelect(z)}>
            {z.label}
          </button>
        ))}
        <output data-testid="view">{view}</output>
        <output data-testid="selected">{selected?.id ?? 'none'}</output>
      </div>
    );
  },
}));
vi.mock('../ar/ARView.jsx', () => ({
  default: ({ view, onView }) => (
    <div>
      <output data-testid="ar-view">{view}</output>
      {onView && <button onClick={() => onView('status')}>ar-switch</button>}
    </div>
  ),
}));
const support = vi.hoisted(() => ({ current: null }));
vi.mock('../ar/arSupport.js', async (importOriginal) => ({
  ...(await importOriginal()),
  useArSupport: () => support.current ?? { status: 'unsupported', supported: false, reason: 'no-webxr' },
}));

const { default: ProjectTwin } = await import('./ProjectTwin.jsx');

const project = { id: 'p1', name: 'בניין בדיקה', layout: { floors: 2, zonesPerFloor: 3 } };
const zones = [];
for (let f = 1; f <= 2; f++) {
  for (let z = 1; z <= 3; z++) {
    zones.push({ id: `floor-${f}/zone-${z}`, floor: f, zone: z, floorLabel: `קומה ${f}`, zoneLabel: `אגף ${z}`, label: `קומה ${f} · אגף ${z}` });
  }
}
const base = { status: 'planned', blocked: false, predictionFreshness: 'current', riskLevel: 'low', assignee: { id: 'u-other' }, predecessors: [] };
const tasks = [
  { ...base, id: 't1', name: 'יציקת תקרה', zone: 'floor-1/zone-2', status: 'in_progress', riskLevel: 'high' },
  { ...base, id: 't2', name: 'חשמל', zone: 'floor-1/zone-2', blocked: true, blockers: [{ kind: 'predecessor', id: 't1', label: 'יציקת תקרה' }] },
  { ...base, id: 't3', name: 'שלד קומה 2', zone: 'floor-2/zone-1', status: 'completed' },
  { ...base, id: 't4', name: 'בלי אזור', zone: null },
];
const MANAGER = { userId: 'u-pm', role: 'project_manager' };

afterEach(() => { cleanup(); support.current = null; });

describe('TWIN-3: the Twin tab of a project', () => {
  it('draws exactly F×Z zones from the layout, with statuses from the tasks', () => {
    render(<ProjectTwin project={project} zones={zones} tasks={tasks} viewer={MANAGER} />);
    expect(screen.getByTestId('spec').textContent).toBe('2x3');
    expect(screen.getAllByTestId(/^zone-/)).toHaveLength(6);
    expect(screen.getByTestId('zone-floor-1/zone-2').dataset.status).toBe('בתהליך');
    expect(screen.getByTestId('zone-floor-1/zone-2').dataset.risk).toBe('high');
    expect(screen.getByTestId('zone-floor-2/zone-1').dataset.status).toBe('הושלם');
    expect(screen.getByTestId('zone-floor-1/zone-1').dataset.status).toBe('אין משימות');
  });

  it('the panel of a selected zone lists its activities, blockers named, and opens one', () => {
    const onOpenTask = vi.fn();
    render(<ProjectTwin project={project} zones={zones} tasks={tasks} viewer={MANAGER} onOpenTask={onOpenTask} />);
    fireEvent.click(screen.getByTestId('zone-floor-1/zone-2'));
    const panel = screen.getByTestId('zone-panel');
    expect(within(panel).getByText('קומה 1 · אגף 2')).toBeTruthy();
    expect(within(panel).getByText('יציקת תקרה')).toBeTruthy();
    expect(within(panel).getByText(/חסום על ידי: יציקת תקרה \(קומה 1 · אגף 2\)/)).toBeTruthy();
    fireEvent.click(within(panel).getByRole('button', { name: 'פתיחת הפעילות "חשמל"' }));
    expect(onOpenTask).toHaveBeenCalledWith('t2');
  });

  it('a subcontractor sees no risk of activities that are not theirs (AUTH-2)', () => {
    render(<ProjectTwin project={project} zones={zones} tasks={tasks} viewer={{ userId: 'u-sub', role: 'subcontractor' }} />);
    expect(screen.getByTestId('zone-floor-1/zone-2').dataset.risk).toBe('hidden');
  });

  it('activities outside the layout are counted, not lost', () => {
    render(<ProjectTwin project={project} zones={zones} tasks={tasks} viewer={MANAGER} />);
    expect(screen.getByText(/פעילות אחת לא משויכת לאזור/)).toBeTruthy();
  });

  it('a project without a layout gets a message, not a broken building', () => {
    render(<ProjectTwin project={{ id: 'p2', layout: null }} zones={[]} tasks={[]} viewer={MANAGER} />);
    expect(screen.getByText(/אין פריסת קומות/)).toBeTruthy();
    expect(screen.queryByTestId('project-twin')).toBeNull();
  });
});

describe('PRED-23: the Twin while the server ranks by the rule', () => {
  const marks = { t1: 'top' };
  const ruled = tasks.map((x) => ({
    ...x, rankingSource: 'rule', workRank: { successors: 1, rank: 1, of: 4, mark: marks[x.id] ?? null, tieBrokenBy: null },
  }));
  const view = () => screen.getByTestId('view').textContent;

  it('colours by the rule, switches to status and back, and keeps the selected zone', () => {
    render(<ProjectTwin project={project} zones={zones} tasks={ruled} viewer={MANAGER} />);
    expect(view()).toBe('rule');
    expect(screen.getByTestId('zone-floor-1/zone-2').dataset.risk).toBe('top');
    expect(screen.getByRole('group', { name: 'פעילויות שהכי הרבה עבודה תלויה בהן' })).toBeTruthy();
    fireEvent.click(screen.getByTestId('zone-floor-1/zone-2'));
    fireEvent.click(screen.getByRole('button', { name: 'סטטוס' }));
    expect(view()).toBe('status');
    expect(within(screen.getByRole('group', { name: 'סטטוס' })).getByText('בתהליך')).toBeTruthy();
    expect(screen.getByTestId('selected').textContent).toBe('floor-1/zone-2');
    fireEvent.click(screen.getByRole('button', { name: 'עבודה תלויה' }));
    expect(view()).toBe('rule');
  });

  it('says why there is no prediction, and uses no word of risk', () => {
    render(<ProjectTwin project={project} zones={zones} tasks={ruled} viewer={MANAGER} />);
    expect(document.body.textContent).toContain('מודל החיזוי בשלב מוקדם');
    fireEvent.click(screen.getByTestId('zone-floor-1/zone-2'));
    const panel = screen.getByTestId('zone-panel');
    expect(within(panel).getAllByText('ב-10% הראשונות')).toHaveLength(2);   // the zone and its activity
    const hover = [...document.querySelectorAll('[title],[aria-label]')].map((e) => `${e.title} ${e.getAttribute('aria-label') ?? ''}`);
    expect([document.body.textContent, ...hover].join(' ')).not.toMatch(/סיכון|גבוה|בינוני|נמוך/);
  });

  it('a completed activity has its status chip only', () => {
    render(<ProjectTwin project={project} zones={zones} tasks={ruled} viewer={MANAGER} />);
    fireEvent.click(screen.getByTestId('zone-floor-2/zone-1'));
    expect(within(screen.getByTestId('zone-panel')).getByText('שלד קומה 2')).toBeTruthy();
    expect(document.querySelector('.risk-chip')).toBeNull();
  });

  it('a subcontractor is told the ranking is for their own activities', () => {
    render(<ProjectTwin project={project} zones={zones} tasks={ruled} viewer={{ userId: 'u-sub', role: 'subcontractor' }} />);
    fireEvent.click(screen.getByTestId('zone-floor-1/zone-2'));
    expect(within(screen.getByTestId('zone-panel')).getByText('הדירוג מוצג רק למשימות שלך')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/סיכון|גבוה|בינוני|נמוך/);
  });

  it('AR opens in the same view, and a switch inside AR is kept in the Twin', async () => {
    support.current = { status: 'supported', supported: true };
    render(<ProjectTwin project={project} zones={zones} tasks={ruled} viewer={MANAGER} />);
    fireEvent.click(screen.getByRole('button', { name: /צפייה ב-AR/ }));
    expect((await screen.findByTestId('ar-view')).textContent).toBe('rule');
    fireEvent.click(screen.getByText('ar-switch'));
    expect(screen.getByTestId('ar-view').textContent).toBe('status');
    expect(view()).toBe('status');
  });

  it('while the model is shown AR has no switch either', async () => {
    support.current = { status: 'supported', supported: true };
    render(<ProjectTwin project={project} zones={zones} tasks={tasks} viewer={MANAGER} />);
    fireEvent.click(screen.getByRole('button', { name: /צפייה ב-AR/ }));
    expect((await screen.findByTestId('ar-view')).textContent).toBe('risk');
    expect(screen.queryByText('ar-switch')).toBeNull();
  });

  it('while the model is shown the Twin has no switch and stays on the bands', () => {
    render(<ProjectTwin project={project} zones={zones} tasks={tasks} viewer={MANAGER} />);
    expect(view()).toBe('risk');
    expect(screen.queryByRole('button', { name: 'סטטוס' })).toBeNull();
  });
});
