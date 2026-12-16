/**
 * TWIN-3 step 2a — the geometry of a schematic building with any number of
 * zones per floor. Pure functions, shared by the 2D Twin (DigitalTwin.jsx,
 * which re-exports them) and the AR view (ar/ARModel.jsx, ar/ARScene.jsx).
 *
 * Until now the Twin drew exactly two wings per floor (east and west), each
 * half the floor's width. A project's layout can have 1 to 20 zones per floor
 * (backend/src/projects/layout.ts), so the width of a zone and its position
 * now come from spec.zonesPerFloor. With two zones every function below
 * returns exactly what the two-wing code returned, so the demo buildings do
 * not move.
 */

/** Zones per floor of a spec; the demo specs predate the field and have two wings. */
export const zonesPerFloorOf = (spec) => spec.zonesPerFloor ?? 2;

export const floorY = (spec, f) => f * spec.floorHeight;
export const widthAt = (spec, f) => spec.baseWidth * spec.widthFactor(f);

/** Width of one zone on floor f: the floor's width shared equally. */
export const zoneWidth = (spec, f) => widthAt(spec, f) / zonesPerFloorOf(spec);

/** x of the centre of zone zi (0-based, left to right) on floor f. */
export const zoneCenterX = (spec, f, zi) => -widthAt(spec, f) / 2 + zoneWidth(spec, f) * (zi + 0.5);

/** Which half of the building a zone is in: -1 left, 1 right (the middle zone of an odd count counts as right). */
export const zoneSide = (spec, zi) => (zi < Math.floor(zonesPerFloorOf(spec) / 2) ? -1 : 1);

/** x of the partitions between the zones of floor f (Z - 1 of them). */
export function partitionXs(spec, f) {
  const z = zonesPerFloorOf(spec);
  return Array.from({ length: z - 1 }, (_, k) => -widthAt(spec, f) / 2 + zoneWidth(spec, f) * (k + 1));
}
