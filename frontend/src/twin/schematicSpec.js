/**
 * TWIN-3 step 2a — a schematic building for a real project.
 *
 * The demo buildings of projects.js were drawn from ArchDaily photos; a project
 * created in the platform has only its layout: F floors and Z zones per floor
 * (GET /projects/:id → layout). This builds the spec the Twin renders from
 * those two numbers. Proportions follow the demo building "Podun", whose two
 * wings are 4.3 m wide each on a 1.7 m storey in the Twin's units.
 */
export const ZONE_WIDTH = 4.3;
export const FLOOR_HEIGHT = 1.7;
export const DEPTH = 4;

export function schematicSpec(project) {
  const layout = project?.layout;
  if (!layout || !(layout.floors >= 1) || !(layout.zonesPerFloor >= 1)) return null;
  return {
    id: project.id,
    name: project.name,
    floors: layout.floors,
    zonesPerFloor: layout.zonesPerFloor,
    floorHeight: FLOOR_HEIGHT,
    baseWidth: ZONE_WIDTH * layout.zonesPerFloor,
    depth: DEPTH,
    style: 'concrete',
    windows: 'ribbon',
    facadeColor: '#d9d6cf',
    slabColor: '#e6e3dc',
    windowColor: '#37474f',
    balconies: 'none',
    widthFactor: () => 1,
    model: false,
  };
}
