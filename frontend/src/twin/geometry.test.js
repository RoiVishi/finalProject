import assert from 'node:assert/strict';
import { test } from 'node:test';
import { partitionXs, widthAt, zoneCenterX, zoneSide, zoneWidth } from './geometry.js';
import { schematicSpec } from './schematicSpec.js';

/** TWIN-3 step 2a: any number of zones per floor; two zones behave exactly as before. */

const demo = { baseWidth: 8.6, floorHeight: 1.7, depth: 3.8, widthFactor: () => 1 }; // no zonesPerFloor: two wings
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

test('two wings: the same centres, widths and sides as the two-wing code', () => {
  const w = widthAt(demo, 0);
  close(zoneCenterX(demo, 0, 0), -w / 4); // old: (zi === 0 ? -1 : 1) * w / 4
  close(zoneCenterX(demo, 0, 1), w / 4);
  close(zoneWidth(demo, 0), w / 2);
  assert.equal(zoneSide(demo, 0), -1);
  assert.equal(zoneSide(demo, 1), 1);
  assert.deepEqual(partitionXs(demo, 0), [0]);
});

test('Z zones tile the floor exactly, left to right, without overlap', () => {
  for (const z of [1, 3, 5, 20]) {
    const spec = { ...demo, zonesPerFloor: z };
    const w = widthAt(spec, 0);
    const zw = zoneWidth(spec, 0);
    close(zw * z, w);
    close(zoneCenterX(spec, 0, 0) - zw / 2, -w / 2);
    close(zoneCenterX(spec, 0, z - 1) + zw / 2, w / 2);
    for (let i = 1; i < z; i++) close(zoneCenterX(spec, 0, i) - zoneCenterX(spec, 0, i - 1), zw);
    assert.equal(partitionXs(spec, 0).length, z - 1);
  }
});

test('sides: left half -1, right half 1, an odd middle zone counts as right', () => {
  const spec = { ...demo, zonesPerFloor: 3 };
  assert.deepEqual([0, 1, 2].map((i) => zoneSide(spec, i)), [-1, 1, 1]);
});

test('terraced floors keep the zones inside the narrower floor', () => {
  const spec = { ...demo, zonesPerFloor: 4, widthFactor: (f) => (f === 0 ? 1 : 0.5) };
  close(zoneCenterX(spec, 1, 3) + zoneWidth(spec, 1) / 2, widthAt(spec, 1) / 2);
});

test('schematic spec from a project layout', () => {
  const spec = schematicSpec({ id: 'p1', name: 'פרויקט', layout: { floors: 7, zonesPerFloor: 3 } });
  assert.equal(spec.floors, 7);
  assert.equal(spec.zonesPerFloor, 3);
  close(zoneWidth(spec, 6), 4.3);
  assert.equal(spec.model, false);
});

test('no layout, or an invalid one, gives no spec rather than a broken building', () => {
  assert.equal(schematicSpec(null), null);
  assert.equal(schematicSpec({ id: 'p', layout: null }), null);
  assert.equal(schematicSpec({ id: 'p', layout: { floors: 0, zonesPerFloor: 2 } }), null);
});
