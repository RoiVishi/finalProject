/**
 * Where the zone card hangs (AR-5: legible as the user moves around the model).
 *
 * The first version fixed the card to one side of the building, by the wing of
 * the zone. It turned to face the user, but seen from the back that side is the
 * other hand, so the card opened INTO the building and the floors covered its
 * text (headset test, 30.12.26, FS-31).
 *
 * Now the place is worked out from where the user stands, every frame: just
 * outside the outline of the building as seen from there, on the side where the
 * zone is. Pure function, tested from all around the building.
 */
import * as THREE from 'three';

/** Space between the outline of the building and the card, in metres. */
export const CARD_GAP_M = 0.06;

/**
 * place   what the scene knows once the building stands:
 *         center   the building's vertical axis, at the height of the zone (world)
 *         xAxis    unit vector along the floors, left to right in the Twin (world)
 *         zAxis    unit vector out of the front (world)
 *         halfW, halfD   half the width and depth of the building, in metres
 *         offset   metres from the axis to the middle of the zone, along xAxis
 * eye     where the user looks from (world)
 * before  the side of the last frame (-1 | 1), or null for a newly selected zone
 *
 * Returns { position, side }: the inner edge of the card, and the direction it
 * grows in as the user sees it (-1 left, 1 right).
 */
export function placeCard(place, eye, before = null) {
  const { center, xAxis, zAxis, halfW, halfD, offset } = place;
  const forward = new THREE.Vector3(center.x - eye.x, 0, center.z - eye.z);
  const distance = forward.length();
  if (distance < 1e-3) forward.set(0, 0, -1);
  else forward.divideScalar(distance);
  const right = new THREE.Vector3(-forward.z, 0, forward.x);

  // The zone's own side, as seen from here. Looking along the floors the two
  // wings are one behind the other: keep the side, or the card would jump back
  // and forth with every small movement of the head.
  const seen = offset * xAxis.dot(right);
  const margin = Math.abs(offset) * 0.2;
  const side = before !== null && before * seen > -margin ? before : seen < 0 ? -1 : 1;

  // The outline: the corner that reaches furthest to that side. A near corner
  // looks further out than a far one, so compare angles, not metres.
  const reach = halfW * Math.abs(xAxis.dot(right)) + halfD * Math.abs(zAxis.dot(right));
  let slope = 0;
  for (const sx of [-1, 1]) {
    for (const sz of [-1, 1]) {
      const corner = xAxis.clone().multiplyScalar(sx * halfW).addScaledVector(zAxis, sz * halfD);
      const depth = Math.max(0.1, distance + corner.dot(forward));
      slope = Math.max(slope, (side * corner.dot(right)) / depth);
    }
  }
  // Standing inside the footprint there is no outline; do not throw the card away.
  const out = Math.min(slope * distance, 3 * reach) + CARD_GAP_M;
  return { position: new THREE.Vector3(center.x, center.y, center.z).addScaledVector(right, side * out), side };
}
