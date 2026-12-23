import assert from 'node:assert/strict';
import { readdirSync, readFileSync, existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import {
  WORK_COLORS, WORK_LABELS_HE, WORK_MARKS, WORK_TITLE_HE, RISK_BANDS, RISK_COLORS, RISK_LABELS_HE, RISK_TITLE_HE, bandFor, colorFor, hasBand, riskLabelFor,
} from './riskBands.js';

// PRED-12: one source of truth. The served model ships its bands in meta.json; the client copy
// must equal the NEWEST registry version's bands, or the Twin/AR/cards would colour differently
// from the risk_level the backend stores.
const REGISTRY = join(dirname(fileURLToPath(import.meta.url)), '../../../ai-service/model/registry');

function newestMeta() {
  if (!existsSync(REGISTRY)) return null;
  const versions = readdirSync(REGISTRY).filter((d) => /^v\d+$/.test(d)).sort((a, b) => +a.slice(1) - +b.slice(1));
  for (const v of versions.reverse()) {
    const p = join(REGISTRY, v, 'meta.json');
    if (existsSync(p)) return JSON.parse(readFileSync(p, 'utf8'));
  }
  return null;
}

test('client bands equal the served model bands (newest registry meta.json)', (t) => {
  const meta = newestMeta();
  if (!meta || !meta.risk_bands) return t.skip('no registry with bands in this checkout');
  assert.equal(RISK_BANDS.medium, meta.risk_bands.t1);
  assert.equal(RISK_BANDS.high, meta.risk_bands.t2);
});

test('the title names what the risk is about (v6: duration overrun)', () => {
  const meta = newestMeta();
  if (meta && meta.target === 'grew') assert.equal(RISK_TITLE_HE, 'סיכון חריגה במשך');
});

test('bandFor: boundaries are inclusive from below; abstention stays unknown', () => {
  assert.equal(bandFor(RISK_BANDS.medium - 1e-9), 'low');
  assert.equal(bandFor(RISK_BANDS.medium), 'medium');
  assert.equal(bandFor(RISK_BANDS.high), 'high');
  assert.equal(bandFor(null), 'unknown');
  assert.equal(bandFor(Number.NaN), 'unknown');
});

test('TWIN-3: live zone states are neutral in colour and named in Hebrew', () => {
  for (const b of ['low', 'medium', 'high']) {
    assert.equal(hasBand(b), true);
    assert.equal(colorFor(b), RISK_COLORS[b]);
  }
  for (const s of ['done', 'unknown', 'none', 'stale', 'hidden', 'empty', undefined]) assert.equal(hasBand(s), false);
  for (const s of ['none', 'stale', 'hidden', 'empty']) {
    assert.equal(colorFor(s), RISK_COLORS.unknown);
    assert.ok(riskLabelFor(s).length > 0, s);
  }
  assert.equal(colorFor('done'), RISK_COLORS.done);
  assert.equal(riskLabelFor('medium'), RISK_LABELS_HE.medium);
});

test('PRED-23: the rule has its own names and colours, and none of them speaks of risk', () => {
  for (const text of [WORK_TITLE_HE, ...Object.values(WORK_LABELS_HE)]) {
    assert.doesNotMatch(text, /סיכון|גבוה|בינוני|נמוך|קריטי/);
  }
  const riskColours = [RISK_COLORS.low, RISK_COLORS.medium, RISK_COLORS.high];
  for (const m of [...WORK_MARKS, 'unmarked']) {
    assert.equal(colorFor(m), WORK_COLORS[m]);
    assert.equal(riskLabelFor(m), WORK_LABELS_HE[m]);
    assert.equal(hasBand(m), false, 'a mark is not a risk band');
    assert.ok(!riskColours.includes(WORK_COLORS[m]));
  }
  // "no mark", "completed" and "no data" must not look the same in the Twin
  assert.equal(new Set([WORK_COLORS.unmarked, RISK_COLORS.done, RISK_COLORS.unknown]).size, 3);
});
