// room.json (CLAUDE.md section 3) types + pure edit operations. No DOM, no Three.
export type Vec2 = [number, number]; // plan coords (x, z), meters
export interface Opening {
  type: 'door' | 'window';
  wall_index: number; // wall i = vertex i -> i+1
  offset: number; // from wall start vertex along the wall (m)
  width: number;
  height: number;
  sill: number;
}
export interface RoomJson {
  version: 1;
  unit: 'm';
  up: 'y';
  floor_polygon: Vec2[];
  ceiling_height: number;
  openings: Opening[];
  scale?: {
    camera_height_m?: number;
    estimates?: Record<string, number>;
    final_factor?: number;
    confidence?: 'high' | 'medium' | 'low';
    user_wall?: { wall_index: number; length_m: number; factor: number };
  };
  texture?: { panorama_path: string | null; camera_position: [number, number, number]; pano_forward?: Vec2 };
  user_corrected: boolean;
  [k: string]: unknown;
}

export const round = (v: number, d = 3) => Math.round(v * 10 ** d) / 10 ** d;
const n = (r: RoomJson) => r.floor_polygon.length;
export const clone = (r: RoomJson): RoomJson => JSON.parse(JSON.stringify(r));

export function defaultRoom(w = 4, d = 3, h = 2.6): RoomJson {
  return {
    version: 1, unit: 'm', up: 'y',
    floor_polygon: [[0, 0], [w, 0], [w, d], [0, d]],
    ceiling_height: h, openings: [], user_corrected: true,
  };
}

export function wallEnds(r: RoomJson, i: number): [Vec2, Vec2] {
  return [r.floor_polygon[i], r.floor_polygon[(i + 1) % n(r)]];
}

export function wallLength(r: RoomJson, i: number): number {
  const [a, b] = wallEnds(r, i);
  return Math.hypot(b[0] - a[0], b[1] - a[1]);
}

/** Signed area in (x, z) as math axes; contract orientation = positive. */
export function signedArea(p: Vec2[]): number {
  let s = 0;
  for (let i = 0; i < p.length; i++) {
    const [x1, z1] = p[i];
    const [x2, z2] = p[(i + 1) % p.length];
    s += x1 * z2 - x2 * z1;
  }
  return s / 2;
}

/** Shift so min x = min z = 0 (camera position follows), round to mm. */
export function normalize(r: RoomJson): RoomJson {
  const xs = r.floor_polygon.map((p) => p[0]);
  const zs = r.floor_polygon.map((p) => p[1]);
  const mx = Math.min(...xs);
  const mz = Math.min(...zs);
  r.floor_polygon = r.floor_polygon.map(([x, z]) => [round(x - mx), round(z - mz)]);
  if (r.texture?.camera_position) {
    const c = r.texture.camera_position;
    r.texture.camera_position = [round(c[0] - mx), c[1], round(c[2] - mz)];
  }
  clampOpenings(r);
  return r;
}

export function clampOpenings(r: RoomJson): void {
  r.openings = r.openings
    .filter((o) => o.wall_index >= 0 && o.wall_index < n(r))
    .map((o) => {
      const L = wallLength(r, o.wall_index);
      const width = Math.min(o.width, L);
      return { ...o, width: round(width), offset: round(Math.min(Math.max(o.offset, 0), L - width)) };
    });
}

/** Uniform scale (M2 fallback: user measured one wall). Opening sizes are real measurements -> kept. */
export function scaleRoom(r: RoomJson, f: number): RoomJson {
  r.floor_polygon = r.floor_polygon.map(([x, z]) => [x * f, z * f]);
  r.ceiling_height = round(r.ceiling_height * f);
  if (r.texture?.camera_position) {
    const [x, y, z] = r.texture.camera_position;
    r.texture.camera_position = [x * f, round(y * f), z * f];
  }
  r.openings = r.openings.map((o) => ({ ...o, offset: o.offset * f }));
  return normalize(r);
}

/** Set one wall's length by moving its end vertex and the next one along the wall direction
 * (for a rectangle this moves the adjacent wall and keeps right angles). */
export function setWallLength(r: RoomJson, i: number, len: number): RoomJson {
  const [a, b] = wallEnds(r, i);
  const L = wallLength(r, i);
  if (L < 1e-6) return r;
  const d = (len - L) / L;
  const dx = (b[0] - a[0]) * d;
  const dz = (b[1] - a[1]) * d;
  for (const k of [(i + 1) % n(r), (i + 2) % n(r)]) {
    if (k === i) continue; // triangle edge case
    const p = r.floor_polygon[k];
    r.floor_polygon[k] = [p[0] + dx, p[1] + dz];
  }
  return normalize(r);
}

/**
 * Make every wall exactly horizontal or vertical (whichever it is closer to).
 * Consecutive walls of the same kind form a run; all vertices of a run get the run's mean z (horizontal)
 * or mean x (vertical). Each vertex lies on at most one run of each kind, so the two never conflict.
 */
export function squareUp(r: RoomJson): RoomJson {
  const N = n(r);
  const P = r.floor_polygon;
  const horiz = Array.from({ length: N }, (_, i) => {
    const [a, b] = wallEnds(r, i);
    return Math.abs(b[0] - a[0]) >= Math.abs(b[1] - a[1]);
  });
  if (horiz.every((v) => v) || horiz.every((v) => !v)) return r;
  let s = 0;
  while (horiz[s] === horiz[(s + N - 1) % N]) s++; // start at the beginning of a run
  const out: Vec2[] = P.map((p) => [p[0], p[1]]);
  for (let k = 0; k < N; ) {
    const i0 = (s + k) % N;
    const kind = horiz[i0];
    const verts = [i0];
    while (k < N && horiz[(s + k) % N] === kind) {
      verts.push((s + k + 1) % N);
      k++;
    }
    const axis = kind ? 1 : 0;
    const mean = verts.reduce((acc, v) => acc + P[v][axis], 0) / verts.length;
    for (const v of verts) out[v][axis] = round(mean);
  }
  r.floor_polygon = out;
  clampOpenings(r);
  return normalize(r);
}

/** True if every wall is within tol degrees of horizontal or vertical (then squareUp is safe). */
export function nearlySquare(r: RoomJson, tolDeg = 10): boolean {
  for (let i = 0; i < n(r); i++) {
    const [a, b] = wallEnds(r, i);
    const ang = (Math.atan2(Math.abs(b[1] - a[1]), Math.abs(b[0] - a[0])) * 180) / Math.PI;
    if (Math.min(ang, 90 - ang) > tolDeg) return false;
  }
  return true;
}

export function moveVertex(r: RoomJson, k: number, p: Vec2): RoomJson {
  r.floor_polygon[k] = p;
  clampOpenings(r);
  return r;
}

/** Insert a vertex in the middle of wall i (for L-shapes, recesses). */
export function splitWall(r: RoomJson, i: number): RoomJson {
  const [a, b] = wallEnds(r, i);
  const half = wallLength(r, i) / 2;
  r.floor_polygon.splice(i + 1, 0, [round((a[0] + b[0]) / 2), round((a[1] + b[1]) / 2)]);
  r.openings = r.openings.map((o) => {
    if (o.wall_index > i) return { ...o, wall_index: o.wall_index + 1 };
    if (o.wall_index === i && o.offset >= half) return { ...o, wall_index: i + 1, offset: o.offset - half };
    return o;
  });
  clampOpenings(r);
  return r;
}

/** Remove vertex k (min 3). Openings on the two merged walls are dropped. */
export function removeVertex(r: RoomJson, k: number): RoomJson {
  if (n(r) <= 3) return r;
  const prev = (k - 1 + n(r)) % n(r);
  r.floor_polygon.splice(k, 1);
  r.openings = r.openings
    .filter((o) => o.wall_index !== k && o.wall_index !== prev)
    .map((o) => (o.wall_index > k ? { ...o, wall_index: o.wall_index - 1 } : o));
  clampOpenings(r);
  return r;
}

export function addOpening(r: RoomJson, i: number, type: Opening['type']): RoomJson {
  const L = wallLength(r, i);
  const o: Opening = type === 'door'
    ? { type, wall_index: i, offset: 0, width: 0.9, height: 2.1, sill: 0 }
    : { type, wall_index: i, offset: 0, width: 1.2, height: 1.2, sill: 0.9 };
  o.width = Math.min(o.width, L);
  o.offset = round((L - o.width) / 2);
  o.height = Math.min(o.height, r.ceiling_height - o.sill);
  r.openings.push(o);
  return r;
}

/** Simple self-intersection check (non-adjacent edges). */
export function isSimple(p: Vec2[]): boolean {
  const cross = (a: Vec2, b: Vec2, c: Vec2) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  const m = p.length;
  for (let i = 0; i < m; i++) {
    for (let j = i + 1; j < m; j++) {
      if (j === i + 1 || (i === 0 && j === m - 1)) continue;
      const [a, b, c, d] = [p[i], p[(i + 1) % m], p[j], p[(j + 1) % m]];
      if (cross(a, b, c) * cross(a, b, d) < 0 && cross(c, d, a) * cross(c, d, b) < 0) return false;
    }
  }
  return true;
}

/** Ready to save: contract orientation, normalized, flagged as corrected. */
export function finalize(r: RoomJson): RoomJson {
  if (signedArea(r.floor_polygon) < 0) {
    // keep wall indices meaningful: reverse and remap openings (wall i -> wall n-2-i mod n, offset mirrored)
    const m = n(r);
    const lens = r.floor_polygon.map((_, i) => wallLength(r, i));
    r.floor_polygon.reverse();
    r.openings = r.openings.map((o) => {
      const wi = (2 * m - 2 - o.wall_index) % m;
      return { ...o, wall_index: wi, offset: lens[o.wall_index] - o.offset - o.width };
    });
  }
  r.user_corrected = true;
  return normalize(r);
}
