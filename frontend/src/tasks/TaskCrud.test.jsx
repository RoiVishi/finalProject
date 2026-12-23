/**
 * TASK-2 (KAN-140) on the real project page: a manager adds, edits and deletes an
 * activity and sees it without a page reload, in the list and in the Twin; roles
 * outside MANAGE_TASKS see none of the controls.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const auth = vi.hoisted(() => ({ current: null }));
vi.mock('../auth/AuthContext.jsx', () => ({ useAuth: () => auth.current }));
vi.mock('../twin/ProjectTwin.jsx', () => ({
  default: ({ tasks }) => <output data-testid="twin">{tasks.map((x) => `${x.name}@${x.zone}`).join('|')}</output>,
}));

import { ApiError } from '../api/client.js';
import ProjectPage from '../pages/ProjectPage.jsx';

const ME = 'u-me';
const row = (id, over = {}) => ({
  id, name: `פעילות ${id}`, status: 'planned', trade: 'electrical', zone: 'floor-1/zone-1', description: null,
  plannedStart: '2027-01-10', plannedEnd: '2027-01-20', assignee: { id: ME, fullName: 'אבי' },
  blocked: false, blockers: [], summary: '', predecessors: [], ...over,
});
const ZONES = [
  { id: 'floor-1/zone-1', floor: 1, zone: 1, floorLabel: 'קומה 1', label: 'קומה 1 · אגף א' },
  { id: 'floor-2/zone-1', floor: 2, zone: 1, floorLabel: 'קומה 2', label: 'קומה 2 · אגף א' },
];

/** A small server: it keeps the rows, so a reload shows what was really sent. */
function open(role, initial = [row('a'), row('b', { predecessors: [{ id: 'a' }] })], refuse = null) {
  let rows = initial;
  const people = { [ME]: 'אבי', 'u-t': 'תמר' };
  const sent = [];
  const guard = () => { if (refuse) throw new ApiError(409, [refuse]); };
  const client = {
    get: vi.fn(async (p) => {
      if (p === '/projects/p1') return { id: 'p1', name: 'מגדל הדר', layout: { floors: 2, zonesPerFloor: 1 } };
      if (p === '/projects/p1/zones') return ZONES;
      if (p === '/projects/p1/members') {
        return [{ role, status: 'active', user: { id: ME, fullName: 'אבי' } },
          { role: 'engineer', status: 'active', user: { id: 'u-t', fullName: 'תמר' } },
          { role: 'engineer', status: 'suspended', user: { id: 'u-old', fullName: 'עזב' } }];
      }
      if (p === '/tasks?projectId=p1') return rows;
      if (p.endsWith('/explanation')) return { status: 'abstained', contributions: [] };
      throw new Error(`unexpected GET ${p}`);
    }),
    post: vi.fn(async (p, b) => {
      sent.push(['POST', p, b]); guard();
      const { assigneeId, projectId, ...rest } = b; // eslint-disable-line no-unused-vars
      const made = row('new', { assignee: assigneeId ? { id: assigneeId, fullName: people[assigneeId] } : null, ...rest });
      rows = [...rows, made];
      return made;
    }),
    patch: vi.fn(async (p, b) => {
      sent.push(['PATCH', p, b]); guard();
      rows = rows.map((r) => (p === `/tasks/${r.id}` ? { ...r, ...b } : r));
      return rows.find((r) => p === `/tasks/${r.id}`);
    }),
    del: vi.fn(async (p) => { sent.push(['DELETE', p]); guard(); rows = rows.filter((r) => p !== `/tasks/${r.id}`); }),
  };
  auth.current = { client, user: { userId: ME, email: 'me@x.io' }, logout: () => {} };
  render(<ProjectPage id="p1" />);
  return sent;
}
const button = (name) => screen.getByRole('button', { name });
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const panel = () => within(screen.getByRole('complementary'));
const listNames = () => [...document.querySelectorAll('.tl-name')].map((n) => n.textContent);

afterEach(() => { cleanup(); auth.current = null; });

describe('adding an activity', () => {
  it('appears in the list, opened, and in the Twin, without a page reload', async () => {
    const sent = open('project_manager', []);          // a new project, with no activity yet
    fireEvent.click(await screen.findByRole('button', { name: '+ הוספת פעילות' }));
    type('שם הפעילות', 'טיח פנים');
    fireEvent.change(panel().getByLabelText('אזור'), { target: { value: 'floor-2/zone-1' } });
    fireEvent.change(panel().getByLabelText('תחום'), { target: { value: 'finishing' } });
    type('התחלה מתוכננת', '2027-02-01');
    type('סיום מתוכנן', '2027-02-10');
    fireEvent.change(panel().getByLabelText('אחראי/ת'), { target: { value: 'u-t' } });
    fireEvent.click(button('הוספה לפרויקט'));

    await waitFor(() => expect(listNames()).toEqual(['טיח פנים']));
    expect(sent).toEqual([['POST', '/tasks', {
      projectId: 'p1', name: 'טיח פנים', zone: 'floor-2/zone-1', trade: 'finishing',
      plannedStart: '2027-02-01', plannedEnd: '2027-02-10', estimatedDurationDays: 10, assigneeId: 'u-t',
    }]]);
    expect(panel().getByRole('heading', { name: 'טיח פנים' })).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: 'תאום דיגיטלי' }));
    expect((await screen.findByTestId('twin')).textContent).toBe('טיח פנים@floor-2/zone-1');
  });

  it('says what is missing and sends nothing; offers active members only', async () => {
    const sent = open('engineer');
    fireEvent.click(await screen.findByRole('button', { name: '+ הוספת פעילות' }));
    const people = [...panel().getByLabelText('אחראי/ת').options].map((o) => o.textContent);
    expect(people).toEqual(['לא שובץ', 'אבי', 'תמר']);
    type('התחלה מתוכננת', '2027-02-10');
    type('סיום מתוכנן', '2027-02-01');
    fireEvent.click(button('הוספה לפרויקט'));
    for (const text of ['צריך שם של 2 תווים לפחות', 'צריך לבחור אזור', 'צריך לבחור תחום', 'תאריך הסיום מוקדם מתאריך ההתחלה']) {
      expect(screen.getByText(text)).toBeTruthy();
    }
    expect(sent).toEqual([]);
  });

  it('a refusal shows the server\'s words and keeps what was typed', async () => {
    open('owner', undefined, 'ניתן לשבץ רק חבר פרויקט פעיל');
    fireEvent.click(await screen.findByRole('button', { name: '+ הוספת פעילות' }));
    type('שם הפעילות', 'טיח');
    fireEvent.change(panel().getByLabelText('אזור'), { target: { value: 'floor-1/zone-1' } });
    fireEvent.change(panel().getByLabelText('תחום'), { target: { value: 'other' } });
    fireEvent.click(button('הוספה לפרויקט'));
    expect((await screen.findByRole('alert')).textContent).toBe('ניתן לשבץ רק חבר פרויקט פעיל');
    expect(screen.getByLabelText('שם הפעילות').value).toBe('טיח');
    expect(button('הוספה לפרויקט').disabled).toBe(false);
  });
});

describe('editing and deleting', () => {
  it('an edit sends only what changed and refreshes the list', async () => {
    const sent = open('owner');
    fireEvent.click(await screen.findByText('פעילות a'));
    fireEvent.click(button('עריכה'));
    type('שם הפעילות', 'חשמל קומה 1');
    fireEvent.click(button('שמירה'));
    await waitFor(() => expect(listNames()).toContain('חשמל קומה 1'));
    expect(sent).toEqual([['PATCH', '/tasks/a', { name: 'חשמל קומה 1' }]]);
    expect(panel().getByRole('heading', { name: 'חשמל קומה 1' })).toBeTruthy();
  });

  it('delete asks first; "cancel" deletes nothing', async () => {
    const sent = open('owner');
    fireEvent.click(await screen.findByText('פעילות b'));
    fireEvent.click(button('מחיקה'));
    fireEvent.click(button('ביטול'));
    expect(sent).toEqual([]);
    fireEvent.click(button('מחיקה'));
    fireEvent.click(button('כן, למחוק'));
    await waitFor(() => expect(listNames()).toEqual(['פעילות a']));
    expect(sent).toEqual([['DELETE', '/tasks/b']]);
    expect(screen.queryByRole('complementary')).toBeNull();
  });

  it('delete is off, with the reason, while others wait for the activity or once it started', async () => {
    open('owner', [row('a'), row('b', { predecessors: [{ id: 'a' }] }), row('c', { status: 'in_progress' })]);
    fireEvent.click(await screen.findByText('פעילות a'));
    expect(button('מחיקה').disabled).toBe(true);
    expect(screen.getByText('אי אפשר למחוק כל עוד פעילויות אחרות ממתינות לה.')).toBeTruthy();
    fireEvent.click(document.querySelectorAll('.tl-row')[2]);
    expect(screen.getByText('אי אפשר למחוק פעילות שהביצוע שלה התחיל.')).toBeTruthy();
  });

  it('a delete the server refuses keeps the activity and shows why', async () => {
    open('owner', undefined, 'לא ניתן למחוק: משימות אחרות תלויות בה');
    fireEvent.click(await screen.findByText('פעילות b'));
    fireEvent.click(button('מחיקה'));
    fireEvent.click(button('כן, למחוק'));
    expect((await screen.findByRole('alert')).textContent).toBe('לא ניתן למחוק: משימות אחרות תלויות בה');
    expect(listNames()).toContain('פעילות b');
  });
});

describe('who sees the controls (AUTH-2, MANAGE_TASKS)', () => {
  it.each(['subcontractor', 'inspector'])('%s: no add, edit or delete', async (role) => {
    open(role);
    fireEvent.click(await screen.findByText('פעילות a'));
    for (const name of ['+ הוספת פעילות', 'עריכה', 'מחיקה']) expect(screen.queryByRole('button', { name })).toBeNull();
  });
});
