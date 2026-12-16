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
  default: function TwinStandIn({ spec, zones, selected, onSelect }) {
    return (
      <div>
        <output data-testid="spec">{`${spec.floors}x${spec.zonesPerFloor}`}</output>
        {zones.map((z) => (
          <button key={z.id} data-testid={`zone-${z.id}`} data-status={z.status} data-risk={z.risk} onClick={() => onSelect(z)}>
            {z.label}
          </button>
        ))}
        <output data-testid="selected">{selected?.id ?? 'none'}</output>
      </div>
    );
  },
}));
vi.mock('../ar/ARView.jsx', () => ({ default: () => null }));
vi.mock('../ar/arSupport.js', async (importOriginal) => ({
  ...(await importOriginal()),
  useArSupport: () => ({ status: 'unsupported', supported: false, reason: 'no-webxr' }),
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

afterEach(cleanup);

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
