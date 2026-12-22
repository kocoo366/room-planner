// Furniture size from a 360 photo taken on a tripod (12/22 user: no tape, the tripod height is known).
// Camera at height H above the floor, the photo is level (in-camera stitching). The user draws a box around the
// item in a perspective view; the box's bottom edge = where the item stands on the floor (front), so its rays
// hit the floor plane y = -H at known points -> metres. Pure functions (no DOM / Three).
export type V3 = [number, number, number]; // view direction, y up (length any)

function floorHit(d: V3, H: number): [number, number] | null {
  const len = Math.hypot(d[0], d[1], d[2]);
  const y = d[1] / len;
  if (y > -0.02) return null; // at or above the horizon: never reaches the floor
  const t = H / -y;
  return [(d[0] / len) * t, (d[2] / len) * t];
}

export interface BoxRays { bl: V3; br: V3; bc: V3; tc: V3 }
export interface Measured { w: number; d: number; h: number; dist: number; depthGuessed: boolean }

/**
 * w = distance between the floor points under the box's bottom corners; dist = horizontal distance to the
 * front bottom edge. Depth is not visible in one view -> width x the category's depth/width ratio (048).
 * Height: the top edge seen from ABOVE (ray below the horizon) is the far top edge (seat back, table top's back
 * edge) -> placed at dist + 0.85 depth; seen from below it is the front top edge -> at dist.
 */
export function measureBox(r: BoxRays, H: number, depthRatio: number): Measured | null {
  const pl = floorHit(r.bl, H), pr = floorHit(r.br, H), pc = floorHit(r.bc, H);
  if (!pl || !pr || !pc) return null;
  const w = Math.hypot(pl[0] - pr[0], pl[1] - pr[1]);
  const dist = Math.hypot(pc[0], pc[1]);
  const d = w * depthRatio;
  const len = Math.hypot(...r.tc);
  const elev = Math.asin(r.tc[1] / len);
  const at = elev < 0 ? dist + 0.85 * d : dist;
  const h = H + at * Math.tan(elev);
  if (!(w > 0.05 && h > 0.05)) return null;
  return { w, d, h, dist, depthGuessed: true };
}
