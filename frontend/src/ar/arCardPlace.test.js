import assert from 'node:assert/strict';
import { test } from 'node:test';
import * as THREE from 'three';
import { placeCard } from './arCardPlace.js';

/** A 20-floor, two-wing project as it stands on the floor: 1 m tall, turned by `yaw`. */
function building({ yaw = 0.7, offset = 0.063, halfW = 0.126, halfD = 0.059 } = {}) {
  const turn = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), yaw);
  return {
    center: new THREE.Vector3(1.2, 0.5, -2),
    xAxis: new THREE.Vector3(1, 0, 0).applyQuaternion(turn),
    zAxis: new THREE.Vector3(0, 0, 1).applyQuaternion(turn),
    halfW, halfD, offset,
  };
}

/** The user at `deg` degrees around the building (0 = its front), `r` metres away. */
function eyeAt(b, deg, r, height = 1.6) {
  const a = (deg * Math.PI) / 180;
  return new THREE.Vector3(b.center.x, height, b.center.z)
    .addScaledVector(b.zAxis, r * Math.cos(a))
    .addScaledVector(b.xAxis, r * Math.sin(a));
}

/** Angle to the right of the line from the user to the middle of the building. */
function bearing(b, eye, p) {
  const f = new THREE.Vector3(b.center.x - eye.x, 0, b.center.z - eye.z).normalize();
  const right = new THREE.Vector3(-f.z, 0, f.x);
  const d = new THREE.Vector3(p.x - eye.x, 0, p.z - eye.z);
  return Math.atan2(d.dot(right), d.dot(f));
}

const cornersOf = (b) => [-1, 1].flatMap((sx) => [-1, 1].map((sz) =>
  b.center.clone().addScaledVector(b.xAxis, sx * b.halfW).addScaledVector(b.zAxis, sz * b.halfD)));

test('from every side the card starts outside the building and grows away from it', () => {
  for (const offset of [-0.063, 0.063]) {
    for (const size of [1, 4]) { // as placed, and at the largest the thumbstick allows
      const b = building({ offset: offset * size, halfW: 0.126 * size, halfD: 0.059 * size });
      let side = null;
      for (let deg = 0; deg <= 720; deg += 3) {
        for (const r of [0.7 * size, 1.2 * size, 3 * size]) {
          const eye = eyeAt(b, deg, r);
          const card = placeCard(b, eye, side);
          side = card.side;
          const edge = side * bearing(b, eye, card.position);
          for (const c of cornersOf(b)) {
            assert.ok(edge > side * bearing(b, eye, c), `covers the building at ${deg} deg, ${r} m`);
          }
        }
      }
    }
  }
});

test('from the front the card is on the side of its wing; from the back on the other hand (FS-31)', () => {
  const right = building({ offset: 0.063 });
  const left = building({ offset: -0.063 });
  assert.equal(placeCard(right, eyeAt(right, 0, 1.5)).side, 1);
  assert.equal(placeCard(left, eyeAt(left, 0, 1.5)).side, -1);
  assert.equal(placeCard(right, eyeAt(right, 180, 1.5)).side, -1);
  assert.equal(placeCard(left, eyeAt(left, 180, 1.5)).side, 1);
});

test('walking around, the card follows; one full walk changes side twice, not more', () => {
  const b = building();
  let side = placeCard(b, eyeAt(b, 0, 1.5)).side;
  let changes = 0;
  for (let deg = 1; deg <= 360; deg += 1) {
    const next = placeCard(b, eyeAt(b, deg, 1.5), side).side;
    if (next !== side) changes += 1;
    side = next;
  }
  assert.equal(changes, 2);
});

test('looking along the floors, small head movements do not make the card jump', () => {
  const b = building();
  let side = placeCard(b, eyeAt(b, 85, 1.5)).side;
  const first = side;
  for (const deg of [89, 91, 88, 92, 90, 95, 87]) {
    side = placeCard(b, eyeAt(b, deg, 1.5), side).side;
    assert.equal(side, first);
  }
});

test('one zone per floor has no wing: the card stays on one side all the way', () => {
  const b = building({ offset: 0 });
  let side = null;
  for (let deg = 0; deg <= 360; deg += 5) {
    side = placeCard(b, eyeAt(b, deg, 1.5), side).side;
    assert.equal(side, 1);
  }
});

test('the card keeps the height of its zone, and stays near even from inside the building', () => {
  const b = building();
  for (const eye of [eyeAt(b, 30, 1.5), eyeAt(b, 30, 0.05), eyeAt(b, 0, 0)]) {
    const { position } = placeCard(b, eye);
    assert.equal(position.y, b.center.y);
    assert.ok(position.distanceTo(b.center) < 0.7, `${position.distanceTo(b.center)}`);
  }
});
