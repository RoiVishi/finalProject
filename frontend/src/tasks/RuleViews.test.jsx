/**
 * PRED-23 (KAN-139) on the real screens: while the server ranks by the rule, the
 * activity list, the detail panel and the home card show the rule, and no word of
 * risk reaches the user.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const auth = vi.hoisted(() => ({ current: null }));
vi.mock('../auth/AuthContext.jsx', () => ({ useAuth: () => auth.current }));

import HomePage from '../pages/HomePage.jsx';
import ProjectPage from '../pages/ProjectPage.jsx';

const ME = 'u-me';
const RISK_WORDS = /סיכון|גבוה|בינוני|נמוך/;
const row = (id, rank, over = {}) => ({
  id, name: `פעילות ${id}`, status: 'planned', trade: 'electrical', zone: 'floor-1/zone-1',
  plannedStart: `2026-11-1${rank}`, plannedEnd: '2026-11-20', assignee: { id: ME, fullName: 'אבי' },
  blocked: false, blockers: [], summary: '', predecessors: [], rankingSource: 'rule',
  workRank: { successors: 0, rank, of: 5, mark: null, tieBrokenBy: null }, ...over,
});
const ROWS = [
  row('x', 5),
  row('n', 3, { workRank: { successors: 1, rank: 3, of: 5, mark: 'next', tieBrokenBy: 'start' } }),
  row('t', 2, { workRank: { successors: 3, rank: 2, of: 5, mark: 'top', tieBrokenBy: null },
    assignee: { id: 'u-t', fullName: 'תמר' } }),
  row('u', 4, { workRank: { successors: 1, rank: 4, of: 5, mark: null, tieBrokenBy: 'name' } }),
  row('d', 1, { status: 'completed', workRank: { successors: 4, rank: 1, of: 5, mark: 'top', tieBrokenBy: null } }),
];

function open(role, rows = ROWS) {
  const gets = [];
  const client = {
    get: vi.fn(async (p) => {
      gets.push(p);
      if (p === '/projects/p1') return { id: 'p1', name: 'מגדל הדר', layout: { floors: 1, zonesPerFloor: 1 } };
      if (p === '/projects/p1/zones') return [{ id: 'floor-1/zone-1', floor: 1, zone: 1, floorLabel: 'קומה 1', label: 'קומה 1 · אגף א' }];
      if (p === '/projects/p1/members') return [{ role, status: 'active', user: { id: ME, fullName: 'אבי' } }];
      if (p === '/tasks?projectId=p1') {
        // what the server sends: no workRank on someone else's activity for a subcontractor (AUTH-2)
        return rows.map((r) => {
          if (role !== 'subcontractor' || r.assignee?.id === ME) return r;
          const { workRank, ...rest } = r; // eslint-disable-line no-unused-vars
          return rest;
        });
      }
      throw new Error(`unexpected GET ${p}`);
    }),
    post: vi.fn(), del: vi.fn(), patch: vi.fn(),
  };
  auth.current = { client, user: { userId: ME, email: 'me@x.io' }, logout: () => {} };
  render(<ProjectPage id="p1" />);
  return gets;
}
const names = () => [...document.querySelectorAll('.tl-name')].map((n) => n.textContent.replace('פעילות ', ''));
/** Everything the user can read or hover, option texts included. */
const allText = () => [document.body.textContent,
  ...[...document.querySelectorAll('[title],[aria-label]')].map((e) => `${e.title} ${e.getAttribute('aria-label') ?? ''}`)].join(' ');

afterEach(() => { cleanup(); auth.current = null; });

describe('the activity list ranked by the rule', () => {
  it('names the ranking, says why there is no prediction, and shows the marks', async () => {
    open('project_manager');
    const note = await screen.findByRole('note');
    expect(note.textContent).toContain('פעילויות שהכי הרבה עבודה תלויה בהן');
    expect(note.textContent).toContain('מודל החיזוי בשלב מוקדם');
    const chips = [...document.querySelectorAll('.risk-chip')].map((c) => c.textContent);
    expect(chips).toEqual(['ב-10% הראשונות', 'ב-10% הבאות']);   // by date: t, then n; no chip on the rest
    expect(allText()).not.toMatch(RISK_WORDS);
  });

  it('sorts and filters by the rule', async () => {
    open('owner');
    await screen.findByRole('note');
    fireEvent.change(screen.getByLabelText('מיון'), { target: { value: 'risk' } });
    expect(names()).toEqual(['t', 'n', 'u', 'x', 'd']);
    expect(screen.getByLabelText('מיון').selectedOptions[0].textContent).toBe('לפי עבודה תלויה');
    const filter = screen.getByLabelText('עבודה תלויה');
    expect([...filter.options].map((o) => o.textContent)).toEqual(['הכול', 'ב-10% הראשונות', 'ב-10% הבאות', 'בלי סימון']);
    fireEvent.change(filter, { target: { value: 'top' } });
    expect(names()).toEqual(['t']);
  });
});

describe('the detail panel', () => {
  const panel = async (id) => {
    await screen.findByRole('note');
    fireEvent.click(screen.getByText(`פעילות ${id}`));
    return screen.getByRole('complementary');
  };

  it('gives the rule as the reason, without asking the server for an explanation', async () => {
    const gets = open('engineer');
    const p = await panel('t');
    expect(within(p).getByText('3 פעילויות תלויות בה ישירות.')).toBeTruthy();
    expect(within(p).getByText('ב-10% הראשונות')).toBeTruthy();
    expect(within(p).queryByText(/והסדר ביניהן/)).toBeNull();
    expect(gets.some((g) => g.includes('explanation'))).toBe(false);
    expect(allText()).not.toMatch(RISK_WORDS);
  });

  it('says when the tie-break decided, and by what', async () => {
    open('engineer');
    let p = await panel('n');
    expect(within(p).getByText('פעילות אחת תלויה בה ישירות.')).toBeTruthy();
    expect(within(p).getByText(/נקבע לפי מועד ההתחלה המתוכנן\./)).toBeTruthy();
    p = await panel('u');                                         // lost its mark to the tie
    expect(within(p).getByText(/ואז לפי שם הפעילות/)).toBeTruthy();
    expect(p.querySelector('.td-risk')).toBeNull();
  });

  it('nothing depends on it: says so; completed: no ranking section', async () => {
    open('engineer');
    let p = await panel('x');
    expect(within(p).getByText('אין פעילויות שתלויות בה ישירות.')).toBeTruthy();
    p = await panel('d');
    expect(p.querySelector('.why')).toBeNull();
    expect(p.querySelector('.td-risk')).toBeNull();
  });

  it('a subcontractor is told that the ranking is for their own activities only', async () => {
    open('subcontractor');
    await screen.findByRole('note');
    fireEvent.change(screen.getByLabelText('אחראי/ת'), { target: { value: '' } });
    const p = await panel('t');
    expect(within(p).getByText('הדירוג מוצג רק למשימות שלך')).toBeTruthy();
    expect(p.textContent).not.toContain('תלויות בה ישירות.');
    expect(allText()).not.toMatch(RISK_WORDS);
  });
});

describe('the home card', () => {
  it('has no risk line when the server sends no index', async () => {
    auth.current = {
      client: { get: vi.fn(async (p) => (p === '/projects'
        ? [{ id: 'p1', name: 'מגדל הדר', myRole: 'owner', blockedCount: 2, layout: { floors: 4, zonesPerFloor: 2 } }] : [])) },
      user: { userId: ME, email: 'me@x.io', profession: 'main_contractor' }, logout: () => {},
    };
    render(<HomePage />);
    expect(await screen.findByText('מגדל הדר')).toBeTruthy();
    expect(document.querySelector('.card-risk')).toBeNull();
    expect(screen.getByText('פעילויות חסומות')).toBeTruthy();
    expect(allText()).not.toMatch(RISK_WORDS);
  });
});
