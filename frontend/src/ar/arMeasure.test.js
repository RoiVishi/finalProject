import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createMeter, resultLines } from './arMeasure.js';

/** Feeds frames at a fixed rate; returns the time of the last one. */
const run = (m, from, fps, seconds) => {
  let now = from;
  for (let i = 1; i <= fps * seconds; i += 1) {
    now = from + (i * 1000) / fps;
    m.frame(now);
  }
  return now;
};

test('counts only after the building is placed, and times from the press', () => {
  const m = createMeter(1000);
  m.mark('shown', 2500);
  run(m, 2500, 10, 2);        // slow frames while looking for the floor
  m.mark('surface', 4000);
  m.mark('surface', 9000);    // only the first one counts
  m.mark('placed', 5000);
  m.frame(5000);
  run(m, 5000, 50, 4);
  const r = m.result();
  assert.equal(r.shownS, 1.5);
  assert.equal(r.surfaceS, 3);
  assert.equal(r.seconds, 4);
  assert.equal(Math.round(r.average), 50);
  assert.ok(r.worst >= 49 && r.worst <= 50, String(r.worst));
});

test('a slow second shows, although the average hides it', () => {
  const m = createMeter(0);
  m.mark('placed', 0);
  m.frame(0);
  let t = run(m, 0, 72, 5);
  t = run(m, t, 20, 1);
  run(m, t, 72, 5);
  const r = m.result();
  assert.ok(r.average > 60);
  assert.ok(r.worst <= 21, String(r.worst));
  assert.equal(resultLines(r, { floors: 20 }).find((l) => l.label.includes('האיטית')).ok, false);
});

test('a stall is a second without frames, not a gap that is skipped', () => {
  const m = createMeter(0);
  m.mark('placed', 0);
  m.frame(0);
  const t = run(m, 0, 60, 2);
  run(m, t + 3000, 60, 2);
  assert.equal(m.result().worst, 0);
  assert.ok(m.result().longestMs >= 3000);
});

test('a session that ended before placing says "not measured", never zero or a pass', () => {
  const lines = resultLines(createMeter(0).result(), { floors: 5 });
  assert.ok(lines.filter((l) => l.value === 'לא נמדד').length >= 5);
  assert.ok(lines.every((l) => l.ok === null));
});

test('an image that was sent fails the line, and none passes it (FS-47)', () => {
  const line = (media) => resultLines({ ...createMeter(0).result(), traffic: { requests: 2, bytes: 900, media } }, { floors: 5 })
    .find((l) => l.label.includes('תמונות או קבצים'));
  assert.deepEqual([line(0).value, line(0).ok], ['0', true]);
  assert.deepEqual([line(1).value, line(1).ok], ['1', false]);
});
