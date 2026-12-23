import assert from 'node:assert/strict';
import { test } from 'node:test';
import { LEGEND, RISK_COLORS, WORK_COLORS } from '../ar/riskBands.js';
import { ZONE_STATUS_HE } from './liveZones.js';
import { legendFor, zoneCaption, zoneColor } from './zoneView.js';

const z = (risk, status = ZONE_STATUS_HE.active) => ({ risk, status });
const RULE_STATES = ['top', 'next', 'unmarked', 'done', 'empty', 'hidden'];

test('the model view keeps the colours and captions it had', () => {
  for (const r of ['low', 'medium', 'high', 'done']) assert.equal(zoneColor(z(r)), RISK_COLORS[r]);
  assert.equal(zoneColor(z('none')), RISK_COLORS.unknown);
  assert.equal(zoneCaption(z('high')), 'סיכון חריגה במשך: גבוה');
  assert.equal(zoneCaption(z('done')), '');
  assert.deepEqual(legendFor('risk').rows.map((r) => r.key), LEGEND.map((r) => r.key));
});

test('PRED-23: every state of the rule view has its own colour, none of them a risk colour', () => {
  const colours = RULE_STATES.map((s) => zoneColor(z(s), 'rule'));
  assert.equal(new Set(colours).size, RULE_STATES.length);
  assert.equal(zoneColor(z('top'), 'rule'), WORK_COLORS.top);
  const status = Object.values(ZONE_STATUS_HE).map((s) => zoneColor(z('top', s), 'status'));
  assert.equal(new Set(status).size, 4);
  for (const c of [...colours, ...status]) {
    assert.ok(![RISK_COLORS.low, RISK_COLORS.medium, RISK_COLORS.high].includes(c));
  }
});

test('the legend explains exactly the colours on screen, without words of risk', () => {
  const zones = [z('top'), z('empty', ZONE_STATUS_HE.empty)];
  assert.deepEqual(legendFor('rule', zones).rows.map((r) => r.key), ['top', 'next', 'unmarked', 'done', 'empty']);
  assert.deepEqual(legendFor('rule', [z('hidden')]).rows.map((r) => r.key), ['top', 'next', 'unmarked', 'done', 'hidden']);
  assert.deepEqual(legendFor('status', zones).rows.map((r) => r.label), ['הושלם', 'בתהליך', 'טרם החל', 'אין משימות']);
  assert.equal(legendFor('status', [z('top')]).rows.length, 3);
  for (const zone of zones) {
    for (const view of ['rule', 'status']) {
      const { title, rows } = legendFor(view, zones);
      assert.ok(rows.some((r) => r.color === zoneColor(zone, view)));
      assert.ok(rows.every((r) => r.label));
      assert.doesNotMatch([title, zoneCaption(zone, view), ...rows.map((r) => r.label)].join(' '), /סיכון|גבוה|בינוני|נמוך/);
    }
  }
  assert.equal(zoneCaption(z('next'), 'rule'), 'יש פעילות ב-10% הבאות');
  assert.equal(zoneCaption(z('unmarked'), 'rule'), '');
  assert.equal(zoneCaption(z('top', 'הושלם'), 'status'), 'הושלם');
});
