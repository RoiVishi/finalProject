import assert from 'node:assert/strict';
import { test } from 'node:test';
import * as THREE from 'three';
import { pickedFrom } from './arPick.js';

/** A small scene: a zone in front, the switch above it and the exit above both. */
function scene() {
  const root = new THREE.Group();
  const add = (y, userData, parent = root) => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(1, 0.8, 0.1), new THREE.MeshBasicMaterial());
    mesh.position.y = y;
    mesh.userData = userData;
    parent.add(mesh);
    return mesh;
  };
  add(0, { zoneId: 'floor-1/zone-1', zone: { label: 'קומה 1' } });
  add(1, { viewSwitch: true });
  add(2, {}); // the legend card itself: nothing to press
  add(3, { exitAr: true });
  root.updateMatrixWorld(true);
  return root;
}

const press = (y) => {
  const ray = new THREE.Raycaster(new THREE.Vector3(0, y, 3), new THREE.Vector3(0, 0, -1));
  return pickedFrom(ray.intersectObjects([scene()], true));
};

test('each control answers for itself, and only the exit leaves AR', () => {
  assert.deepEqual(press(0), { zone: { label: 'קומה 1' } });
  assert.deepEqual(press(1), { viewSwitch: true });
  assert.deepEqual(press(3), { exit: true });
});

test('the legend card and the empty air do nothing', () => {
  assert.deepEqual(press(2), { zone: null });
  assert.deepEqual(press(9), { zone: null });
});

test('a part inside a control counts as the control', () => {
  const button = new THREE.Group();
  button.userData = { exitAr: true };
  const label = new THREE.Object3D();
  button.add(label);
  assert.deepEqual(pickedFrom([{ object: label }]), { exit: true });
});
