import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ZONE_STATUS_HE, liveZones, unplacedTasks, zoneRisk, zoneStatus } from './liveZones.js';

/**
 * TWIN-3: the Twin's zones come from GET /projects/:id/zones and GET /tasks,
 * never from constants. Rules agreed 16.12.2026 (see liveZones.js).
 */

// A 2-floor × 2-zone layout, as backend/src/projects/layout.ts expandZones() returns it.
const ZONES = [
  { id: 'floor-1/zone-1', floor: 1, zone: 1, floorLabel: 'קומה 1', zoneLabel: 'אגף 1', label: 'קומה 1 · אגף 1' },
  { id: 'floor-1/zone-2', floor: 1, zone: 2, floorLabel: 'קומה 1', zoneLabel: 'אגף 2', label: 'קומה 1 · אגף 2' },
  { id: 'floor-2/zone-1', floor: 2, zone: 1, floorLabel: 'קומה 2', zoneLabel: 'אגף 1', label: 'קומה 2 · אגף 1' },
  { id: 'floor-2/zone-2', floor: 2, zone: 2, floorLabel: 'קומה 2', zoneLabel: 'אגף 2', label: 'קומה 2 · אגף 2' },
];

const MANAGER = { userId: 'u-pm', role: 'project_manager' };
const SUB = { userId: 'u-sub', role: 'subcontractor' };

let n = 0;
const task = (over) => ({
  id: `t${++n}`,
  name: `משימה ${n}`,
  status: 'planned',
  blocked: false,
  predictionFreshness: 'current',
  riskLevel: 'low',
  assignee: { id: 'u-other' },
  ...over,
});

test('every layout zone becomes exactly one Twin zone, in order, 0-based', () => {
  const out = liveZones(ZONES, [], MANAGER);
  assert.equal(out.length, 4);
  assert.deepEqual(out.map((z) => [z.id, z.floor, z.zoneIndex]), [
    ['floor-1/zone-1', 0, 0],
    ['floor-1/zone-2', 0, 1],
    ['floor-2/zone-1', 1, 0],
    ['floor-2/zone-2', 1, 1],
  ]);
  assert.equal(out[3].label, 'קומה 2 · אגף 2');
});

test('status: completed only when every activity is completed', () => {
  assert.equal(zoneStatus([]), ZONE_STATUS_HE.empty);
  assert.equal(zoneStatus([task({ status: 'completed' }), task({ status: 'completed' })]), ZONE_STATUS_HE.done);
  assert.equal(zoneStatus([task({ status: 'completed' }), task({ status: 'planned' })]), ZONE_STATUS_HE.active);
  assert.equal(zoneStatus([task({ status: 'in_progress' })]), ZONE_STATUS_HE.active);
  assert.equal(zoneStatus([task({ status: 'ready' }), task({ status: 'planned' })]), ZONE_STATUS_HE.notStarted);
});

test('risk: the highest band among the open activities', () => {
  const rows = [
    task({ riskLevel: 'low' }),
    task({ riskLevel: 'high', status: 'completed' }), // completed: ignored
    task({ riskLevel: 'medium' }),
  ];
  assert.equal(zoneRisk(rows, MANAGER), 'medium');
  assert.equal(zoneRisk([...rows, task({ riskLevel: 'high' })], MANAGER), 'high');
});

test('risk: empty, done, and the states without a current band', () => {
  assert.equal(zoneRisk([], MANAGER), 'empty');
  assert.equal(zoneRisk([task({ status: 'completed' })], MANAGER), 'done');
  assert.equal(zoneRisk([task({ predictionFreshness: 'none', riskLevel: null })], MANAGER), 'none');
  assert.equal(zoneRisk([task({ predictionFreshness: 'abstained' })], MANAGER), 'unknown');
  assert.equal(
    zoneRisk([task({ predictionFreshness: 'abstained' }), task({ predictionFreshness: 'stale' })], MANAGER),
    'stale',
  );
});

test('a current band wins over stale or missing predictions in the same zone', () => {
  const rows = [task({ predictionFreshness: 'stale', riskLevel: 'high' }), task({ riskLevel: 'low' })];
  assert.equal(zoneRisk(rows, MANAGER), 'low');
});

test('AUTH-2: a subcontractor sees no risk of activities that are not theirs', () => {
  const rows = [task({ riskLevel: 'high', assignee: { id: 'u-other' } })];
  assert.equal(zoneRisk(rows, SUB), 'hidden');
  assert.equal(zoneRisk([...rows, task({ riskLevel: 'low', assignee: { id: 'u-sub' } })], SUB), 'low');
  assert.equal(zoneRisk(rows, MANAGER), 'high');
});

test('activities are grouped by Task.zone, with blockers counted', () => {
  const rows = [
    task({ zone: 'floor-1/zone-2', status: 'in_progress', riskLevel: 'medium' }),
    task({ zone: 'floor-1/zone-2', blocked: true, blockers: 'שלד לא הושלם' }),
    task({ zone: 'floor-2/zone-1', status: 'completed' }),
  ];
  const out = liveZones(ZONES, rows, MANAGER);
  const z = out.find((x) => x.id === 'floor-1/zone-2');
  assert.equal(z.activities.length, 2);
  assert.equal(z.blockedCount, 1);
  assert.equal(z.status, ZONE_STATUS_HE.active);
  assert.equal(z.risk, 'medium');
  assert.equal(z.activities[1].blockers, 'שלד לא הושלם');

  const built = out.find((x) => x.id === 'floor-2/zone-1');
  assert.equal(built.status, ZONE_STATUS_HE.done);
  assert.equal(built.risk, 'done');

  const empty = out.find((x) => x.id === 'floor-1/zone-1');
  assert.equal(empty.status, ZONE_STATUS_HE.empty);
  assert.equal(empty.roomType, 'construction');
});

test('AR-3: one completed floor of two gives one built floor and one planned floor', () => {
  const rows = [
    task({ zone: 'floor-1/zone-1', status: 'completed' }),
    task({ zone: 'floor-1/zone-2', status: 'completed' }),
    task({ zone: 'floor-2/zone-1', status: 'planned' }),
    task({ zone: 'floor-2/zone-2', status: 'planned' }),
  ];
  const out = liveZones(ZONES, rows, MANAGER);
  assert.deepEqual(out.map((z) => z.status === ZONE_STATUS_HE.done), [true, true, false, false]);
});

test('activities without a zone, or with a zone outside the layout, are reported, not dropped silently', () => {
  const rows = [task({ zone: null }), task({ zone: 'floor-9/zone-1' }), task({ zone: 'floor-1/zone-1' })];
  assert.equal(unplacedTasks(ZONES, rows).length, 2);
  const out = liveZones(ZONES, rows, MANAGER);
  assert.equal(out.reduce((s, z) => s + z.activities.length, 0), 1);
});

test('no input yields no zones, never a crash', () => {
  assert.deepEqual(liveZones(null, null, null), []);
  assert.deepEqual(unplacedTasks(undefined, undefined), []);
});

test('PRED-23: with the rule, a zone takes the strongest mark among its open activities', () => {
  const r = (mark, over = {}) => task({
    rankingSource: 'rule', riskLevel: 'high', workRank: { successors: 1, rank: 1, of: 9, mark, tieBrokenBy: null }, ...over,
  });
  assert.equal(zoneRisk([r(null), r('next'), r('top')], MANAGER), 'top');
  assert.equal(zoneRisk([r('top', { status: 'completed' }), r('next')], MANAGER), 'next'); // completed: ignored
  assert.equal(zoneRisk([r('top', { status: 'completed' }), r(null)], MANAGER), 'unmarked');
  assert.equal(zoneRisk([r('top', { status: 'completed' })], MANAGER), 'done');
  // AUTH-2: another trade's mark never reaches a subcontractor through the zone's colour
  assert.equal(zoneRisk([r('top')], SUB), 'hidden');
  assert.equal(zoneRisk([r('top'), r(null, { assignee: { id: 'u-sub' } })], SUB), 'unmarked');
});
