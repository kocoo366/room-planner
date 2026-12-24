// Ground a generated furniture model on the floor (12/25 user: "a desk or chair leg never floats").
// TRELLIS legs come out uneven and the model is normalised to its lowest point, so (a) one stray low bit puts every
// real leg in the air (old meeting table: 1 bit at 0, five legs at 5.5 cm) and (b) some legs end short (meeting
// table_01: four feet at 0, two at 9 cm). In the lowest band of the model the feet are found as clusters on a 2 cm
// grid; the floor = the lowest foot that carries real weight (tiny bits ignored and flattened onto the floor), and
// every foot above it is stretched down to the floor, its lower part only (the top of the band stays put).
import * as THREE from 'three';

const BAND = 0.15; // lowest 15 % of the height
const CELL = 0.02; // m
const MIN_SHARE = 0.03; // a foot cluster below 3 % of the band's vertices does not set the floor
const MAX_GAP = 0.15; // stretch feet up to 15 cm short (more = probably not a leg)

export interface GroundReport { feet: number[]; floorShift: number; stretched: number }

/** Changes the model's geometry in place (call on a fresh copy); returns what it did. Y up, any units.
 * stretchLegs false (category 'other': air purifier, TV ...): only stray low bits are flattened, nothing stretched. */
export function groundModel(root: THREE.Object3D, stretchLegs = true): GroundReport {
  root.updateMatrixWorld(true);
  const meshes: THREE.Mesh[] = [];
  root.traverse((o) => { if ((o as THREE.Mesh).isMesh && (o as THREE.Mesh).geometry.getAttribute('position')) meshes.push(o as THREE.Mesh); });
  if (!meshes.length) return { feet: [], floorShift: 0, stretched: 0 };
  // all vertices in root space
  const inv = new THREE.Matrix4().copy(root.matrixWorld).invert();
  const parts = meshes.map((m) => {
    const pos = m.geometry.getAttribute('position') as THREE.BufferAttribute;
    const toRoot = new THREE.Matrix4().multiplyMatrices(inv, m.matrixWorld);
    const P = new Float32Array(pos.count * 3);
    const v = new THREE.Vector3();
    for (let i = 0; i < pos.count; i++) { v.fromBufferAttribute(pos, i).applyMatrix4(toRoot); P[i * 3] = v.x; P[i * 3 + 1] = v.y; P[i * 3 + 2] = v.z; }
    return { m, pos, toRoot, P };
  });
  let y0 = Infinity, y1 = -Infinity, x0 = Infinity, z0 = Infinity;
  for (const { P } of parts) for (let i = 0; i < P.length; i += 3) {
    y0 = Math.min(y0, P[i + 1]); y1 = Math.max(y1, P[i + 1]); x0 = Math.min(x0, P[i]); z0 = Math.min(z0, P[i + 2]);
  }
  const h = y1 - y0;
  if (!(h > 0)) return { feet: [], floorShift: 0, stretched: 0 };
  const top = y0 + BAND * h;
  // cells of the band -> connected clusters (8-neighbour)
  const key = (ix: number, iz: number) => ix * 100000 + iz;
  const cellMin = new Map<number, number>();
  const cellCount = new Map<number, number>();
  for (const { P } of parts) for (let i = 0; i < P.length; i += 3) {
    if (P[i + 1] > top) continue;
    const k = key(Math.floor((P[i] - x0) / CELL), Math.floor((P[i + 2] - z0) / CELL));
    cellMin.set(k, Math.min(cellMin.get(k) ?? Infinity, P[i + 1]));
    cellCount.set(k, (cellCount.get(k) ?? 0) + 1);
  }
  const cluster = new Map<number, number>();
  const feet: { cells: number[]; min: number; n: number }[] = [];
  for (const k0 of cellMin.keys()) {
    if (cluster.has(k0)) continue;
    const id = feet.length;
    const f = { cells: [] as number[], min: Infinity, n: 0 };
    const stack = [k0];
    cluster.set(k0, id);
    while (stack.length) {
      const k = stack.pop()!;
      f.cells.push(k);
      f.min = Math.min(f.min, cellMin.get(k)!);
      f.n += cellCount.get(k)!;
      const ix = Math.floor(k / 100000), iz = k % 100000;
      for (let dx = -1; dx <= 1; dx++) for (let dz = -1; dz <= 1; dz++) {
        const kk = key(ix + dx, iz + dz);
        if (cellMin.has(kk) && !cluster.has(kk)) { cluster.set(kk, id); stack.push(kk); }
      }
    }
    feet.push(f);
  }
  const total = feet.reduce((s, f) => s + f.n, 0);
  const real = feet.filter((f) => f.n >= MIN_SHARE * total);
  if (!real.length) return { feet: [], floorShift: 0, stretched: 0 };
  const floor = Math.min(...real.map((f) => f.min));
  // per cluster: how far its foot must come down (0 for tiny bits below the floor: they are flattened instead)
  const gapOf = feet.map((f) => (stretchLegs && f.n >= MIN_SHARE * total && f.min - floor <= MAX_GAP * Math.max(1, h) && f.min > floor ? f.min - floor : 0));
  // the floor goes back to the model's old bottom (y0) in the geometry itself (a node offset would be scaled
  // wrongly when the layout stretches the model to its box)
  const shift = y0 - floor;
  let stretched = 0;
  for (const { pos, toRoot, P } of parts) {
    const back = new THREE.Matrix4().copy(toRoot).invert();
    const v = new THREE.Vector3();
    let changed = false;
    for (let i = 0; i < pos.count; i++) {
      let y = P[i * 3 + 1];
      if (y <= top) {
        const c = cluster.get(key(Math.floor((P[i * 3] - x0) / CELL), Math.floor((P[i * 3 + 2] - z0) / CELL)));
        const g = c === undefined ? 0 : gapOf[c];
        const ny = g > 0 ? y - g * Math.min(1, Math.max(0, (top - y) / Math.max(top - feet[c!].min, 1e-6))) : y;
        y = Math.max(ny, floor); // nothing below the floor
      }
      y += shift;
      if (y !== P[i * 3 + 1]) {
        v.set(P[i * 3], y, P[i * 3 + 2]).applyMatrix4(back);
        pos.setXYZ(i, v.x, v.y, v.z);
        changed = true;
      }
    }
    if (changed) { pos.needsUpdate = true; stretched++; }
  }
  for (const { m } of parts) { m.geometry.computeBoundingBox(); m.geometry.computeBoundingSphere(); }
  return { feet: real.map((f) => +(f.min - floor).toFixed(3)), floorShift: +shift.toFixed(3), stretched };
}
