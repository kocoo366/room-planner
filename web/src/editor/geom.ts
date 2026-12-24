// Layout checks (M5): furniture footprints in plan (x, z), collisions with walls/furniture, aisle gaps.
// Pure functions, no DOM/Three. Furniture GLB: bottom-center at origin, w = x, d = z, rotation about y only.
export type P = [number, number];

export const AISLE_MIN = 0.9; // m (M5: warn below this)
export const TOUCH = 0.05; // gaps below this count as "placed against" (no aisle warning)

/** Footprint corners for an item at (x, z) rotated by deg about +y (Three: x' = x cos + z sin, z' = -x sin + z cos). */
export function footprint(w: number, d: number, x: number, z: number, deg: number): P[] {
  const a = (deg * Math.PI) / 180;
  const c = Math.cos(a);
  const s = Math.sin(a);
  return ([[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]] as P[]).map(([lx, lz]) => [x + lx * c + lz * s, z - lx * s + lz * c]);
}

export function pointInPolygon(p: P, poly: P[]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, zi] = poly[i];
    const [xj, zj] = poly[j];
    if (zi > p[1] !== zj > p[1] && p[0] < ((xj - xi) * (p[1] - zi)) / (zj - zi) + xi) inside = !inside;
  }
  return inside;
}

function cross(o: P, a: P, b: P): number {
  return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
}

export function segmentsCross(a: P, b: P, c: P, d: P): boolean {
  return cross(a, b, c) * cross(a, b, d) < 0 && cross(c, d, a) * cross(c, d, b) < 0;
}

function pointSegDist(p: P, a: P, b: P): number {
  const dx = b[0] - a[0];
  const dz = b[1] - a[1];
  const L2 = dx * dx + dz * dz;
  const t = L2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dz) / L2)) : 0;
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dz));
}

export function segDist(a: P, b: P, c: P, d: P): number {
  if (segmentsCross(a, b, c, d)) return 0;
  return Math.min(pointSegDist(a, c, d), pointSegDist(b, c, d), pointSegDist(c, a, b), pointSegDist(d, a, b));
}

const edges = (p: P[]): [P, P][] => p.map((v, i) => [v, p[(i + 1) % p.length]]);

/** Convex polygons overlap (separating axis test); touching edges do not count. */
export function convexOverlap(A: P[], B: P[], eps = 1e-3): boolean {
  for (const poly of [A, B]) {
    for (const [a, b] of edges(poly)) {
      const nx = -(b[1] - a[1]);
      const nz = b[0] - a[0];
      const L = Math.hypot(nx, nz) || 1;
      const proj = (q: P[]) => q.map((v) => (v[0] * nx + v[1] * nz) / L);
      const pa = proj(A);
      const pb = proj(B);
      if (Math.max(...pa) <= Math.min(...pb) + eps || Math.max(...pb) <= Math.min(...pa) + eps) return false;
    }
  }
  return true;
}

export function polyDist(A: P[], B: P[]): number {
  let m = Infinity;
  for (const [a, b] of edges(A)) for (const [c, d] of edges(B)) m = Math.min(m, segDist(a, b, c, d));
  return m;
}

function shrink(fp: P[], m: number): P[] {
  const cx = fp.reduce((t, p) => t + p[0], 0) / fp.length;
  const cz = fp.reduce((t, p) => t + p[1], 0) / fp.length;
  return fp.map(([x, z]) => {
    const L = Math.hypot(x - cx, z - cz) || 1;
    return [x - ((x - cx) / L) * m, z - ((z - cz) / L) * m];
  });
}

export interface CheckItem {
  key: string;
  fp: P[];
  aisle: boolean; // false for chairs (they sit close to desks on purpose)
  /** 'chair' / 'under' (table, desk): a chair tucked under a table or desk is not an overlap (12/25 test:
   *  a meeting table with 8 chairs gave 8 red warnings) */
  tuck?: 'chair' | 'under';
}
export interface Warning {
  kind: 'outside' | 'overlap' | 'aisle';
  a: string;
  b?: string; // other item key, or undefined = wall
  gap?: number;
}

/** All problems of a layout. Room polygon in the same plan coords. */
export function checkLayout(room: P[], items: CheckItem[]): Warning[] {
  const out: Warning[] = [];
  const walls = edges(room);
  for (const it of items) {
    const core = shrink(it.fp, 0.01); // flush against a wall is fine (float noise)
    const inside = core.every((p) => pointInPolygon(p, room)) && !walls.some(([a, b]) => edges(core).some(([c, d]) => segmentsCross(a, b, c, d)));
    if (!inside) {
      out.push({ kind: 'outside', a: it.key });
      continue;
    }
    if (it.aisle) {
      const gap = Math.min(...walls.map(([a, b]) => Math.min(...edges(it.fp).map(([c, d]) => segDist(a, b, c, d)))));
      if (gap > TOUCH && gap < AISLE_MIN) out.push({ kind: 'aisle', a: it.key, gap });
    }
  }
  for (let i = 0; i < items.length; i++) {
    for (let j = i + 1; j < items.length; j++) {
      const A = items[i];
      const B = items[j];
      const tucked = (A.tuck === 'chair' && B.tuck === 'under') || (A.tuck === 'under' && B.tuck === 'chair');
      if (!tucked && convexOverlap(A.fp, B.fp)) {
        out.push({ kind: 'overlap', a: A.key, b: B.key });
        continue;
      }
      if (!A.aisle || !B.aisle) continue;
      const gap = polyDist(A.fp, B.fp);
      if (gap > TOUCH && gap < AISLE_MIN) out.push({ kind: 'aisle', a: A.key, b: B.key, gap });
    }
  }
  return out;
}
