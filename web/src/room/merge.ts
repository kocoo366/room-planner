// Upgrade stage 3: merge several 360 spots (one room.json each, metric thanks to the tripod height) into one room.
// Each spot layout is axis-aligned (Manhattan alignment in the worker), so the relative pose is a 90-degree
// rotation k plus a 2D shift. Rotation guess: camera headings (pano_forward); shift: vote over coinciding walls,
// refined by least squares. Result: union polygon (5 cm grid) with nearby walls averaged, plus every spot's
// pano + camera in texture.panoramas[] (contract addition, section 9 12/21). Pure functions, no DOM.
import { clone, round, signedArea, squareUp, type RoomJson, type Vec2 } from './model';

export interface Spot {
  id: string;
  name: string;
  room: RoomJson;
  k: number; // quarter turns applied (CCW in the plan's angle convention)
  dx: number;
  dz: number;
  /** how the pose was found (12/23): video = 360 video SfM, photo = floor/ceiling match, walls = wall voting */
  source?: PoseSource;
}
export type PoseSource = 'reference' | 'video' | 'photo' | 'walls' | 'manual';

export interface PanoRef {
  path: string;
  camera_position: [number, number, number];
  pano_forward: Vec2;
  /** which captured rectangle the photo belongs to (import_360 --per-rect), null if unknown */
  rect?: number | null;
  pose_source?: PoseSource;
}

/** Plan angle of a direction (x, z): atan2(x, -z), the worker's lon convention. */
const angleOf = (v: Vec2) => (Math.atan2(v[0], -v[1]) * 180) / Math.PI;

/** +90 deg in that convention: (x, z) -> (-z, x). */
export function rot(p: Vec2, k: number): Vec2 {
  let [x, z] = p;
  for (let i = 0; i < ((k % 4) + 4) % 4; i++) [x, z] = [-z, x];
  return [x, z];
}

export function placed(s: Spot): { poly: Vec2[]; cam: [number, number, number]; fwd: Vec2 } {
  const t = (p: Vec2): Vec2 => {
    const [x, z] = rot(p, s.k);
    return [x + s.dx, z + s.dz];
  };
  const c = s.room.texture?.camera_position ?? [0, 1.5, 0];
  const [cx, cz] = t([c[0], c[2]]);
  return { poly: squared(s.room).map(t), cam: [cx, c[1], cz], fwd: rot(s.room.texture?.pano_forward ?? [0, -1], s.k) };
}

const axisAligned = (a: Vec2, b: Vec2, tol = 0.12) => {
  const dx = Math.abs(b[0] - a[0]);
  const dz = Math.abs(b[1] - a[1]);
  return Math.min(dx, dz) <= tol * Math.max(Math.hypot(dx, dz), 1e-6);
};

/** Same as worker room_layout.fix_corner_order: corners nearly in line with the camera can come out swapped
 * (two slanted walls = sawtooth). Swap a neighbour pair when that makes the walls around it axis-aligned. */
export function fixCornerOrder(poly: Vec2[]): Vec2[] {
  const p = poly.map((q) => [...q] as Vec2);
  const n = p.length;
  if (n < 6) return p;
  for (let pass = 0; pass < n; pass++) {
    let changed = false;
    for (let i = 0; i < n; i++) {
      const [a, b, c, d] = [-1, 0, 1, 2].map((k) => p[(i + k + n) % n]);
      const before = axisAligned(a, b) && axisAligned(b, c) && axisAligned(c, d);
      if (!before && axisAligned(a, c) && axisAligned(c, b) && axisAligned(b, d)) {
        p[i] = c;
        p[(i + 1) % n] = b;
        changed = true;
      }
    }
    if (!changed) break;
  }
  return p;
}

const squaredCache = new WeakMap<RoomJson, Vec2[]>();
/** Outline of a spot as drawn/merged (corner order fixed, walls squared), in the spot's own frame. */
export const spotOutline = (room: RoomJson): Vec2[] => squared(room);
/** Spot outline with every wall made horizontal/vertical (general layouts can have slanted pieces), in the
 * spot's own frame (squareUp may shift the polygon, so it is shifted back to keep the camera in place). */
function squared(room: RoomJson): Vec2[] {
  let p = squaredCache.get(room);
  if (!p) {
    const r = clone(room);
    const x0 = Math.min(...room.floor_polygon.map((q) => q[0]));
    const z0 = Math.min(...room.floor_polygon.map((q) => q[1]));
    r.floor_polygon = fixCornerOrder(r.floor_polygon);
    squareUp(r); // normalizes to min 0
    p = r.floor_polygon.map(([x, z]) => [x + x0, z + z0] as Vec2);
    squaredCache.set(room, p);
  }
  return p;
}

/** Quarter turns that bring spot b's camera heading closest to spot a's (camera kept facing the same way). */
export function guessTurns(a: RoomJson, b: RoomJson): number {
  const fa = angleOf(a.texture?.pano_forward ?? [0, -1]);
  const fb = angleOf(b.texture?.pano_forward ?? [0, -1]);
  return ((Math.round((fa - fb) / 90) % 4) + 4) % 4;
}

interface Wall {
  vertical: boolean; // constant x
  c: number; // the constant coordinate
  lo: number;
  hi: number;
  n: number; // interior side: +1 / -1 along the other axis
}

function walls(poly: Vec2[]): Wall[] {
  const ccw = signedArea(poly) > 0;
  const out: Wall[] = [];
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i];
    const b = poly[(i + 1) % poly.length];
    const dx = b[0] - a[0];
    const dz = b[1] - a[1];
    if (Math.hypot(dx, dz) < 0.2) continue;
    // interior = left of the edge for positive area: left normal (-dz, dx)
    const nx = (ccw ? -dz : dz) / Math.hypot(dx, dz);
    const nz = (ccw ? dx : -dx) / Math.hypot(dx, dz);
    if (Math.abs(dx) < Math.abs(dz)) out.push({ vertical: true, c: (a[0] + b[0]) / 2, lo: Math.min(a[1], b[1]), hi: Math.max(a[1], b[1]), n: Math.sign(nx) });
    else out.push({ vertical: false, c: (a[1] + b[1]) / 2, lo: Math.min(a[0], b[0]), hi: Math.max(a[0], b[0]), n: Math.sign(nz) });
  }
  return out;
}

const overlap = (a0: number, a1: number, b0: number, b1: number) => Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));

/** Total length of walls of B (shifted) lying on walls of A with the same interior side. */
function matchScore(A: Wall[], B: Wall[], dx: number, dz: number, tol: number): { score: number; ex: number[]; ez: number[] } {
  let score = 0;
  const ex: number[] = [];
  const ez: number[] = [];
  for (const b of B) {
    let best = 0;
    let diff = 0;
    for (const a of A) {
      if (a.vertical !== b.vertical || a.n !== b.n) continue;
      const bc = b.c + (b.vertical ? dx : dz);
      if (Math.abs(bc - a.c) > tol) continue;
      const sh = b.vertical ? dz : dx;
      const ov = overlap(a.lo, a.hi, b.lo + sh, b.hi + sh);
      if (ov > best) {
        best = ov;
        diff = a.c - bc;
      }
    }
    if (best > 0) {
      score += best;
      (b.vertical ? ex : ez).push(diff);
    }
  }
  return { score, ex, ez };
}

/** Length of walls lying inside the other polygon's open floor (more than 0.2 m from its boundary on both sides):
 * a spot saw empty floor there, so another spot's wall cannot be there. */
function intrusion(W: Wall[], polys: Vec2[][], dx: number, dz: number): number {
  let len = 0;
  const step = 0.2;
  for (const w of W) {
    for (let t = w.lo + step / 2; t < w.hi; t += step) {
      const x = (w.vertical ? w.c : t) + dx;
      const z = (w.vertical ? t : w.c) + dz;
      const off = 0.2;
      const a: Vec2 = w.vertical ? [x - off, z] : [x, z - off];
      const b: Vec2 = w.vertical ? [x + off, z] : [x, z + off];
      if (polys.some((p) => pointInPoly(a[0], a[1], p) && pointInPoly(b[0], b[1], p))) len += step;
    }
  }
  return len;
}

const PATH_STEP = 0.3; // = worker recon align PATH_STEP
const PATH_W = 1.0; // one metre of covered walked path counts like one metre of matching wall

/** Shift for spot b (rotation already set) that lays its walls onto the walls of the spots in `fixed`. */
export function autoShift(fixed: Spot[], b: Spot, path: Vec2[] | null = null): { dx: number; dz: number; score: number } {
  const A = fixed.flatMap((s) => walls(placed(s).poly));
  const B = walls(placed({ ...b, dx: 0, dz: 0 }).poly);
  const fixedPolys = fixed.map((s) => placed(s).poly);
  const bPoly = placed({ ...b, dx: 0, dz: 0 }).poly;
  // walked video path not yet inside any placed spot: B should cover it (12/23, lounge main room)
  const open = (path ?? []).filter(([x, z]) => !fixedPolys.some((p) => pointInPoly(x, z, p)));
  const cand = (vertical: boolean) => {
    const out = new Set<number>();
    for (const a of A) for (const w of B) if (a.vertical === vertical && w.vertical === vertical && a.n === w.n) out.add(round(a.c - w.c, 2));
    if (open.length) {
      // also: B's box centred on the uncovered path, and its walls on that path's extent
      const k = vertical ? 0 : 1;
      const lo = Math.min(...open.map((p) => p[k])), hi = Math.max(...open.map((p) => p[k]));
      const blo = Math.min(...bPoly.map((p) => p[k])), bhi = Math.max(...bPoly.map((p) => p[k]));
      [(lo + hi) / 2 - (blo + bhi) / 2, lo - blo - 0.3, hi - bhi + 0.3].forEach((v) => out.add(round(v, 2)));
    }
    return [...out];
  };
  const cx = cand(true);
  const cz = cand(false);
  let best = { dx: b.dx, dz: b.dz, score: -Infinity };
  for (const dx of cx.length ? cx : [0])
    for (const dz of cz.length ? cz : [0]) {
      const { score: m } = matchScore(A, B, dx, dz, 0.3);
      const bShift = bPoly.map(([x, z]) => [x + dx, z + dz] as Vec2);
      // metres of uncovered walked path that this placement covers (path points are ~0.3 m apart)
      const cov = open.length ? open.filter(([x, z]) => pointInPoly(x, z, bShift)).length * PATH_STEP : 0;
      if (m <= 0 && cov <= 0) continue;
      // walls of B crossing floor the fixed spots saw as open, and vice versa
      const pen = intrusion(B, fixedPolys, dx, dz) + intrusion(A, [bShift], 0, 0);
      const score = m - 1.0 * pen + PATH_W * cov;
      if (score > best.score + 1e-6) best = { dx, dz, score };
    }
  if (best.score === -Infinity) best = { dx: b.dx, dz: b.dz, score: 0 };
  // least-squares refinement: average the residuals of the matched walls
  const { ex, ez } = matchScore(A, B, best.dx, best.dz, 0.35);
  const mean = (v: number[]) => (v.length ? v.reduce((p, q) => p + q, 0) / v.length : 0);
  return { dx: round(best.dx + mean(ex), 3), dz: round(best.dz + mean(ez), 3), score: round(best.score, 2) };
}

/** Rotation guess + shift for every spot relative to the first one. */
/** Intersection over union of two polygons, rasterised on a 10 cm grid. */
export function overlapRatio(a: Vec2[], b: Vec2[], cell = 0.1): number {
  const all = [...a, ...b];
  const x0 = Math.min(...all.map((p) => p[0]));
  const z0 = Math.min(...all.map((p) => p[1]));
  const x1 = Math.max(...all.map((p) => p[0]));
  const z1 = Math.max(...all.map((p) => p[1]));
  let inter = 0;
  let uni = 0;
  for (let x = x0 + cell / 2; x < x1; x += cell)
    for (let z = z0 + cell / 2; z < z1; z += cell) {
      const ia = pointInPoly(x, z, a);
      const ib = pointInPoly(x, z, b);
      if (ia && ib) inter++;
      if (ia || ib) uni++;
    }
  return uni ? inter / uni : 0;
}

/** Rectangle number of a spot shot rectangle by rectangle (worker copies import_360 group to capture_group). */
export function rectOf(s: Spot): number | null {
  const g = (s.room as { capture_group?: { rect?: number } }).capture_group;
  if (g?.rect) return g.rect;
  const m = /사각형(\d+)/.exec(s.name);
  return m ? +m[1] : null;
}

/** Pose of a spot found from the photos (worker spot_align: floor/ceiling correlation). */
export type KnownPose = { k: number; dx: number; dz: number };

/**
 * Spot poses from the 360 video SfM (scripts/recon_360_video.py --publish writes room.recon_pose into each spot
 * room: k / dx / dz relative to ref_room_id, same convention as KnownPose). Re-expressed relative to spots[0]
 * (which the merge keeps fixed); null where a spot has none or belongs to another reconstruction.
 */
export type RoomCheck = { n: number; size: Vec2; cam: Vec2; fwd: Vec2 };
export type ReconPose = KnownPose & { ref_room_id: string; source: 'video_sfm'; tag?: string; turn_residual_deg?: number; path?: Vec2[]; room_check?: RoomCheck };

/**
 * A recon_pose is only valid for the room as it was when it was published (12/24: worker align.room_check). If the
 * outline, camera position or heading changed since (room edited, re-read with another shape), the pose is ignored
 * and the merge falls back to the photo match / walls. Poses published before 12/24 carry no check and are kept.
 */
export function reconPoseValid(room: RoomJson, p: ReconPose): boolean {
  const c = p.room_check;
  if (!c) return true;
  const P = room.floor_polygon;
  const xs = P.map((q) => q[0]);
  const zs = P.map((q) => q[1]);
  const cam = room.texture?.camera_position ?? [0, 0, 0];
  const fwd = room.texture?.pano_forward ?? [0, -1];
  const near = (a: number, b: number, tol: number) => Math.abs(a - b) <= tol;
  return P.length === c.n
    && near(Math.max(...xs) - Math.min(...xs), c.size[0], 0.02) && near(Math.max(...zs) - Math.min(...zs), c.size[1], 0.02)
    && near(cam[0], c.cam[0], 0.02) && near(cam[2], c.cam[1], 0.02)
    && near(fwd[0], c.fwd[0], 0.01) && near(fwd[1], c.fwd[1], 0.01);
}
const reconPoseOf = (s: Spot): ReconPose | null => {
  const p = (s.room as RoomJson & { recon_pose?: ReconPose }).recon_pose ?? null;
  return p && reconPoseValid(s.room, p) ? p : null;
};

/** The walked video path (stored with the reference spot's pose) in spots[0]'s frame, or null. */
export function reconPath(spots: Spot[]): Vec2[] | null {
  const rp = reconPoseOf;
  const p0 = rp(spots[0]);
  if (!p0) return null;
  const holder = spots.find((s) => rp(s)?.path && rp(s)!.ref_room_id === p0.ref_room_id);
  const path = holder ? rp(holder)!.path! : null;
  if (!path?.length) return null;
  return path.map(([x, z]) => rot([x - p0.dx, z - p0.dz], 4 - (p0.k % 4)));
}
export function reconKnown(spots: Spot[]): (KnownPose | null)[] {
  const rp = reconPoseOf;
  const ref = rp(spots[0])?.ref_room_id;
  if (!ref) return spots.map(() => null);
  const p0 = rp(spots[0])!; // spots[0] in the ref frame (identity when it is the reference)
  return spots.map((s, i) => {
    const p = rp(s);
    if (i === 0 || !p || p.ref_room_id !== ref) return null;
    // ref frame -> spots[0] frame: q = rot(x - d0, -k0)
    const [dx, dz] = rot([p.dx - p0.dx, p.dz - p0.dz], 4 - (p0.k % 4));
    return { k: (((p.k - p0.k) % 4) + 4) % 4, dx: round(dx), dz: round(dz) };
  });
}

/** Spot 1 fixed; spots with a photo-based pose keep it, the others get heading turns + wall voting. */
export function autoAlign(spots: Spot[], known: (KnownPose | null)[] = [], path: Vec2[] | null = null): Spot[] {
  const out: Spot[] = [{ ...spots[0], k: 0, dx: 0, dz: 0 }];
  const rest = spots.slice(1).map((s, i) => ({ s, p: known[i + 1] ?? null }));
  for (const { s, p } of rest) if (p) out.push({ ...s, ...p });
  // camera headings are not reliable (the camera can be set down any way) -> try all four quarter turns,
  // keep the best wall match; the heading guess only breaks ties. Spots that match best go first.
  const todo = rest.filter((r) => !r.p).map((r) => r.s);
  while (todo.length) {
    let best: { i: number; k: number; dx: number; dz: number; score: number } | null = null;
    // shot rectangle by rectangle (import_360 --per-rect): a spot whose partner in the same rectangle is
    // placed is matched against that partner only (same 4 walls) and goes first
    const partners = (s: Spot) => out.filter((o) => rectOf(o) !== null && rectOf(o) === rectOf(s));
    const ready = todo.filter((s) => partners(s).length);
    const pool = ready.length ? ready : todo;
    pool.forEach((s) => {
      const i = todo.indexOf(s);
      const ps = partners(s);
      const ref = ps.length ? ps : out;
      const g = guessTurns(spots[0].room, s.room);
      for (let k = 0; k < 4; k++) {
        const r = autoShift(ref, { ...s, k }, ps.length ? null : path);
        // same rectangle: both photos saw the same box -> pick the turn whose outlines overlap most
        // (wall voting alone mixes up turns when the two photos measured somewhat different sizes)
        const score = ps.length
          ? overlapRatio(placed({ ...s, k, dx: r.dx, dz: r.dz }).poly, placed(ps[0]).poly) * 100 + r.score * 0.01
          : r.score + (k === g ? 0.01 : 0);
        if (!best || score > best.score) best = { i, k, dx: r.dx, dz: r.dz, score };
      }
    });
    const b = best!;
    const [s] = todo.splice(b.i, 1);
    out.push({ ...s, k: b.k, dx: b.dx, dz: b.dz });
  }
  const order = new Map(spots.map((s, i) => [s.id, i]));
  return out.sort((a, b) => order.get(a.id)! - order.get(b.id)!);
}

export function pointInPoly(x: number, z: number, poly: Vec2[]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, zi] = poly[i];
    const [xj, zj] = poly[j];
    if (zi > z !== zj > z && x < ((xj - xi) * (z - zi)) / (zj - zi) + xi) inside = !inside;
  }
  return inside;
}

/** Average wall coordinates that different spots measured for the same wall (within tol, same interior side). */
export function averageWalls(polys: Vec2[][], cams: Vec2[] = [], tol = 0.35): Vec2[][] {
  // depth error grows ~ distance^2 (far walls sit near the horizon) -> the nearer spot's measurement counts more
  const ws = polys.map(walls);
  const groups: { vertical: boolean; n: number; cs: number[]; w: number[] }[] = [];
  const mean = (g: { cs: number[]; w: number[] }) => g.cs.reduce((a, c, i) => a + c * g.w[i], 0) / g.w.reduce((a, b) => a + b, 0);
  ws.forEach((W, si) => {
    for (const w of W) {
      const cam = cams[si];
      const d = cam ? Math.abs(w.c - (w.vertical ? cam[0] : cam[1])) : 1;
      const wt = 1 / Math.max(d, 1) ** 2;
      const g = groups.find((q) => q.vertical === w.vertical && q.n === w.n && Math.abs(mean(q) - w.c) < tol);
      if (g) {
        g.cs.push(w.c);
        g.w.push(wt);
      } else groups.push({ vertical: w.vertical, n: w.n, cs: [w.c], w: [wt] });
    }
  });
  const snap = (v: number, vertical: boolean) => {
    let best: number | null = null;
    let bd = tol;
    for (const g of groups) {
      if (g.vertical !== vertical || g.cs.length < 2) continue;
      const m = mean(g);
      if (Math.abs(m - v) < bd) {
        bd = Math.abs(m - v);
        best = m;
      }
    }
    return best ?? v;
  };
  return polys.map((p) => p.map(([x, z]) => [snap(x, true), snap(z, false)] as Vec2));
}

/** Where the segment a->b leaves polygon poly (inside -> outside): distance from a and the edge index. */
function exits(a: Vec2, b: Vec2, poly: Vec2[]): { t: number; edge: number }[] {
  const out: { t: number; edge: number }[] = [];
  const dx = b[0] - a[0];
  const dz = b[1] - a[1];
  const L = Math.hypot(dx, dz);
  if (L < 1e-9) return out;
  for (let i = 0; i < poly.length; i++) {
    const p = poly[i];
    const q = poly[(i + 1) % poly.length];
    const ex = q[0] - p[0];
    const ez = q[1] - p[1];
    const den = dx * ez - dz * ex;
    if (Math.abs(den) < 1e-12) continue;
    const t = ((p[0] - a[0]) * ez - (p[1] - a[1]) * ex) / den;
    const u = ((p[0] - a[0]) * dz - (p[1] - a[1]) * dx) / den;
    if (t <= 0 || t >= 1 || u < 0 || u > 1) continue;
    const e = 0.01 / L;
    const before = pointInPoly(a[0] + dx * (t - e), a[1] + dz * (t - e), poly);
    const after = pointInPoly(a[0] + dx * (t + e), a[1] + dz * (t + e), poly);
    if (before && !after) out.push({ t: t * L, edge: i });
  }
  return out;
}

/** Keep the part of poly on the side of the axis line (x = v or z = v) where point keep lies. */
function clipAxis(poly: Vec2[], axis: 0 | 1, v: number, keep: Vec2): Vec2[] {
  const sgn = keep[axis] >= v ? 1 : -1;
  const inside = (p: Vec2) => sgn * (p[axis] - v) >= -1e-9;
  const out: Vec2[] = [];
  for (let i = 0; i < poly.length; i++) {
    const p = poly[i];
    const q = poly[(i + 1) % poly.length];
    if (inside(p)) out.push(p);
    if (inside(p) !== inside(q)) {
      const t = (v - p[axis]) / (q[axis] - p[axis]);
      out.push([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]);
    }
  }
  return out;
}

const BEYOND = 0.3; // m: how far behind another spot's wall a wall must be to count as "seen through"

/**
 * A photo that looks out of its own rectangle through another one (an arm's open end into the lounge) reads
 * its wall at the far side of that room. When the sight line to one of its walls leaves another spot's room
 * through a wall that spot measured from closer, cut the polygon at that wall (axis-aligned, so the outline
 * stays square). Photos of the same rectangle are left to wall averaging.
 */
export function trimSeenThrough(polys: Vec2[][], cams: Vec2[], groups?: (number | null)[]): Vec2[][] {
  return polys.map((poly, a) => {
    let out = poly;
    const ca = cams[a];
    for (let i = 0; i < poly.length; i++) {
      const p = poly[i];
      const q = poly[(i + 1) % poly.length];
      const m: Vec2 = [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2];
      const dA = Math.hypot(m[0] - ca[0], m[1] - ca[1]);
      for (let b = 0; b < polys.length; b++) {
        if (b === a || (groups && groups[a] != null && groups[a] === groups[b])) continue;
        for (const { t, edge } of exits(ca, m, polys[b])) {
          if (dA - t < BEYOND) continue;
          const e: Vec2 = [ca[0] + ((m[0] - ca[0]) * t) / dA, ca[1] + ((m[1] - ca[1]) * t) / dA];
          if (Math.hypot(e[0] - cams[b][0], e[1] - cams[b][1]) >= dA) continue;
          const w0 = polys[b][edge];
          const w1 = polys[b][(edge + 1) % polys[b].length];
          const axis: 0 | 1 = Math.abs(w1[0] - w0[0]) < Math.abs(w1[1] - w0[1]) ? 0 : 1;
          out = clipAxis(out, axis, (w0[axis] + w1[axis]) / 2, ca);
        }
      }
    }
    return out.length >= 3 ? out : poly;
  });
}

/**
 * Union of rectilinear polygons on a grid -> outer boundary (largest loop), collinear points removed.
 * With cams (12/24): a cell is floor only if the spots that have an opinion about it vote so, each weighted
 * 1/distance^2 like averageWalls. A spot has an opinion where its outline spans the cell (inside its bounding
 * box). CEO office: the far spot (a plain box, the column too far to see) filled the column that the two near
 * spots both saw; plain union let the farthest, least reliable outline win.
 */
export function unionPolygon(polys: Vec2[][], cell = 0.05, cams: Vec2[] = []): Vec2[] {
  const xs = polys.flat().map((p) => p[0]);
  const zs = polys.flat().map((p) => p[1]);
  const x0 = Math.min(...xs) - cell;
  const z0 = Math.min(...zs) - cell;
  const nx = Math.ceil((Math.max(...xs) - x0) / cell) + 2;
  const nz = Math.ceil((Math.max(...zs) - z0) / cell) + 2;
  const g = new Uint8Array(nx * nz);
  const vote = cams.length === polys.length;
  const box = polys.map((p) => [Math.min(...p.map((q) => q[0])), Math.max(...p.map((q) => q[0])), Math.min(...p.map((q) => q[1])), Math.max(...p.map((q) => q[1]))]);
  for (let j = 0; j < nz; j++)
    for (let i = 0; i < nx; i++) {
      const x = x0 + (i + 0.5) * cell;
      const z = z0 + (j + 0.5) * cell;
      const ins = polys.map((p) => pointInPoly(x, z, p));
      if (!ins.some(Boolean)) continue;
      if (!vote) {
        g[j * nx + i] = 1;
        continue;
      }
      let s = 0;
      polys.forEach((_, k) => {
        const [bx0, bx1, bz0, bz1] = box[k];
        if (!ins[k] && (x < bx0 || x > bx1 || z < bz0 || z > bz1)) return;
        const w = 1 / Math.max(Math.hypot(x - cams[k][0], z - cams[k][1]), 1) ** 2;
        s += ins[k] ? w : -w;
      });
      if (s > 0) g[j * nx + i] = 1;
    }
  const at = (i: number, j: number) => (i >= 0 && j >= 0 && i < nx && j < nz ? g[j * nx + i] : 0);
  // directed boundary edges with the inside on the left (in grid coords i -> x, j -> z), keyed by start corner
  const next = new Map<string, [number, number][]>();
  const add = (a: [number, number], b: [number, number]) => {
    const k = `${a[0]},${a[1]}`;
    const l = next.get(k) ?? [];
    l.push(b);
    next.set(k, l);
  };
  for (let j = 0; j <= nz; j++)
    for (let i = 0; i <= nx; i++) {
      if (at(i, j) && !at(i, j - 1)) add([i + 1, j], [i, j]); // top edge of an inside cell
      if (at(i, j) && !at(i, j + 1)) add([i, j + 1], [i + 1, j + 1]); // bottom
      if (at(i, j) && !at(i - 1, j)) add([i, j], [i, j + 1]); // left
      if (at(i, j) && !at(i + 1, j)) add([i + 1, j + 1], [i + 1, j]); // right
    }
  const loops: [number, number][][] = [];
  while (next.size) {
    const startKey = next.keys().next().value as string;
    const start = startKey.split(',').map(Number) as [number, number];
    const loop: [number, number][] = [start];
    let cur = start;
    for (let guard = 0; guard < 1e6; guard++) {
      const k = `${cur[0]},${cur[1]}`;
      const l = next.get(k);
      if (!l || !l.length) break;
      const nb = l.pop()!;
      if (!l.length) next.delete(k);
      if (nb[0] === start[0] && nb[1] === start[1]) break;
      loop.push(nb);
      cur = nb;
    }
    loops.push(loop);
  }
  const area = (l: [number, number][]) => Math.abs(signedArea(l.map(([i, j]) => [i, j] as Vec2)));
  const outer = loops.sort((a, b) => area(b) - area(a))[0] ?? [];
  const pts = outer.map(([i, j]) => [round(x0 + i * cell, 3), round(z0 + j * cell, 3)] as Vec2);
  // drop collinear points
  const out: Vec2[] = [];
  for (let i = 0; i < pts.length; i++) {
    const a = pts[(i + pts.length - 1) % pts.length];
    const b = pts[i];
    const c = pts[(i + 1) % pts.length];
    const cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
    if (Math.abs(cross) > 1e-9) out.push(b);
  }
  if (signedArea(out) < 0) out.reverse();
  return out;
}

/** Merge aligned spots into one room. The first spot stays the representative pano (texture.panorama_path). */
export function mergeSpots(spots: Spot[]): RoomJson {
  const P = spots.map(placed);
  const cams = P.map((p) => [p.cam[0], p.cam[2]] as Vec2);
  const polys = averageWalls(P.map((p) => p.poly), cams);
  let poly = unionPolygon(trimSeenThrough(polys, cams, spots.map(rectOf)), 0.05, cams);
  const mx = Math.min(...poly.map((p) => p[0]));
  const mz = Math.min(...poly.map((p) => p[1]));
  poly = poly.map(([x, z]) => [round(x - mx), round(z - mz)]);
  const panoramas: PanoRef[] = spots.map((s, i) => ({
    path: s.room.texture?.panorama_path ?? '',
    camera_position: [round(P[i].cam[0] - mx), P[i].cam[1], round(P[i].cam[2] - mz)],
    pano_forward: [round(P[i].fwd[0], 4), round(P[i].fwd[1], 4)],
    rect: rectOf(s),
    ...(s.source ? { pose_source: s.source } : {}),
  }));
  const base = spots[0].room;
  const H = spots.reduce((a, s) => a + s.room.ceiling_height, 0) / spots.length;
  return {
    version: 1, unit: 'm', up: 'y',
    floor_polygon: poly,
    ceiling_height: round(H),
    openings: [],
    scale: base.scale,
    texture: { panorama_path: panoramas[0].path, camera_position: panoramas[0].camera_position, pano_forward: panoramas[0].pano_forward, panoramas } as RoomJson['texture'],
    user_corrected: false,
    merged_from: spots.map((s) => ({ room_id: s.id, k: s.k, dx: s.dx, dz: s.dz, ...(s.source ? { pose_source: s.source } : {}) })),
  };
}
