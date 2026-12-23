import assert from 'node:assert/strict';
import { test } from 'node:test';
import { WORK_COLORS } from './riskBands.js';
import { liveZones } from '../twin/liveZones.js';
import { introFor, markedActivity, otherView, switchLabel, wrap, zoneCard } from './arCard.js';

/** AR-5 / PRED-23: what the card in the headset says, from the same live zones as the Twin. */
const RISK_WORDS = /סיכון|גבוה|בינוני|נמוך/;
const ZONES = [{ id: 'floor-1/zone-1', floor: 1, zone: 1, floorLabel: 'קומה 1', zoneLabel: 'אגף א', label: 'קומה 1 · אגף א' }];
const PM = { userId: 'u-pm', role: 'project_manager' };
const SUB = { userId: 'u-sub', role: 'subcontractor' };
const row = (id, over = {}) => ({
  id, name: `פעילות ${id}`, zone: 'floor-1/zone-1', status: 'planned', blocked: false, blockers: [], assignee: { id: 'u-x' },
  rankingSource: 'rule', workRank: { successors: 0, rank: 9, of: 9, mark: null, tieBrokenBy: null }, ...over,
});
const rank = (r, successors, mark, tieBrokenBy = null) => ({ workRank: { successors, rank: r, of: 9, mark, tieBrokenBy } });
const zoneOf = (rows, viewer = PM) => liveZones(ZONES, rows, viewer)[0];
const texts = (zone, view) => zoneCard(zone, view).filter((l) => l.text).map((l) => l.text);

const ROWS = [
  row('d', { status: 'completed', ...rank(1, 5, 'top') }),
  row('x'),
  row('n', rank(4, 2, 'next')),
  row('t2', rank(3, 3, 'top', 'start')),
  row('t1', { ...rank(2, 3, 'top'), blocked: true, blockers: [{ kind: 'predecessor', id: 'x', label: 'שם ישן' }, { kind: 'document', id: 'doc', label: 'היתר' }] }),
];

test('the card gives the mark, the activity behind it, its reason and what it waits for', () => {
  const zone = zoneOf(ROWS);
  assert.equal(markedActivity(zone).id, 't1');   // the first open one by rank, not the completed one
  const card = zoneCard(zone, 'rule');
  assert.deepEqual(card.find((l) => l.style === 'mark'), { text: 'ב-10% הראשונות', style: 'mark', color: WORK_COLORS.top });
  assert.deepEqual(texts(zone, 'rule'), [
    'קומה 1 · אגף א', 'בתהליך', 'ב-10% הראשונות', 'פעילות t1', '3 פעילויות תלויות בה ישירות.',
    'חסומה על ידי: פעילות x, היתר',
    '· פעילות t2', '· פעילות n', '· פעילות x', 'ועוד פעילות אחת',
  ]);
  assert.deepEqual(zoneCard(zone, 'status'), card, 'the switch changes the colours, not the card');
  assert.doesNotMatch(texts(zone, 'rule').join(' '), RISK_WORDS);
});

test('a tie is said; a zone without a mark says nothing about the ranking', () => {
  assert.ok(texts(zoneOf([ROWS[3]]), 'rule').some((x) => x.includes('נקבע לפי מועד ההתחלה המתוכנן')));
  assert.deepEqual(texts(zoneOf([ROWS[1]]), 'rule'), ['קומה 1 · אגף א', 'טרם החל', '· פעילות x']);
  assert.deepEqual(texts(zoneOf([]), 'rule'), ['קומה 1 · אגף א', 'אין משימות']);
});

test('AUTH-2: a subcontractor gets no reason for an activity of someone else', () => {
  const zone = zoneOf([ROWS[4]], SUB);
  assert.equal(zone.activities[0].workRank, null);
  const all = texts(zone, 'rule').join(' ');
  assert.ok(all.includes('הדירוג מוצג רק למשימות שלך'));
  assert.doesNotMatch(all, /10%|תלויות בה/);
});

test('the demo has status and tasks only; the model view keeps its band', () => {
  const demo = { label: 'קומה 2', status: 'בתהליך', risk: 'high', tasks: ['טיח', 'ריצוף'] };
  assert.deepEqual(texts(demo, 'status'), ['קומה 2', 'בתהליך', '· טיח', '· ריצוף']);
  const bar = zoneCard(demo, 'risk').find((l) => l.style === 'bar');
  assert.equal(bar.text, 'גבוה');
  assert.equal(bar.level, 3);
});

test('the switch says where it leads, and the opening sentence says what the colours are', () => {
  assert.equal(otherView('rule'), 'status');
  assert.equal(otherView('status'), 'rule');
  assert.equal(switchLabel('rule'), 'מעבר לסטטוס');
  assert.match(introFor('rule', true), /עבודה שתלויה.*הכפתור מתחת למקרא/);
  assert.doesNotMatch(introFor('rule', true) + introFor('status', false), RISK_WORDS);
  assert.doesNotMatch(introFor('status', false), /הכפתור/);
  assert.match(introFor('risk'), /סיכון החריגה במשך/);
});

test('wrap: whole words, at most the lines allowed, an ellipsis when cut', () => {
  const m = (s) => s.length;
  assert.deepEqual(wrap('אחת שתיים שלוש', 10, m), ['אחת שתיים', 'שלוש']);
  assert.deepEqual(wrap('אחת', 10, m), ['אחת']);
  const cut = wrap('אחת שתיים שלוש ארבע חמש שש', 10, m);
  assert.equal(cut.length, 2);
  assert.ok(cut[1].endsWith('…') && cut.every((l) => l.length <= 10));
  assert.ok(wrap('מילהארוכהמאודמאוד', 10, m)[0].length <= 10);
});
