// room.json -> Three.js shell (floor + walls with door/window holes). Reused by the layout editor (T09).
import * as THREE from 'three';
import { wallEnds, wallLength, type RoomJson } from './model';

export interface ShellOptions {
  wallOpacity?: number;
  selectedWall?: number | null;
}

const OPENING_COLOR = { door: 0xffb84f, window: 0x6fd3ff };

export function buildShell(room: RoomJson, opts: ShellOptions = {}): THREE.Group {
  const g = new THREE.Group();
  g.name = 'room-shell';
  const H = room.ceiling_height;

  // floor: Shape in (x, -z), rotated onto y = 0
  const shape = new THREE.Shape(room.floor_polygon.map(([x, z]) => new THREE.Vector2(x, -z)));
  const floor = new THREE.Mesh(
    new THREE.ShapeGeometry(shape),
    new THREE.MeshStandardMaterial({ color: 0xb9b1a3, side: THREE.DoubleSide }),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.name = 'floor';
  g.add(floor);

  const opacity = opts.wallOpacity ?? 0.55;
  room.floor_polygon.forEach((_, i) => {
    const [a, b] = wallEnds(room, i);
    const L = wallLength(room, i);
    if (L < 1e-3) return;
    const s = new THREE.Shape([new THREE.Vector2(0, 0), new THREE.Vector2(L, 0), new THREE.Vector2(L, H), new THREE.Vector2(0, H)]);
    const ops = room.openings.filter((o) => o.wall_index === i);
    for (const o of ops) {
      const x0 = Math.max(0.01, o.offset);
      const x1 = Math.min(L - 0.01, o.offset + o.width);
      const y0 = Math.max(0.001, o.sill); // hole must stay inside the outline
      const y1 = Math.min(H - 0.01, o.sill + o.height);
      if (x1 > x0 && y1 > y0) s.holes.push(new THREE.Path([new THREE.Vector2(x0, y0), new THREE.Vector2(x1, y0), new THREE.Vector2(x1, y1), new THREE.Vector2(x0, y1)]));
    }
    const sel = opts.selectedWall === i;
    const wall = new THREE.Mesh(
      new THREE.ShapeGeometry(s),
      new THREE.MeshStandardMaterial({ color: sel ? 0x4f8cff : 0xe8e6e1, side: THREE.DoubleSide, transparent: opacity < 1, opacity, depthWrite: opacity >= 1 }),
    );
    const wg = new THREE.Group();
    wg.position.set(a[0], 0, a[1]);
    wg.rotation.y = Math.atan2(-(b[1] - a[1]), b[0] - a[0]); // local +x along the wall
    wg.add(wall);
    wg.add(new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.ShapeGeometry(s)), new THREE.LineBasicMaterial({ color: 0x555555 })));
    for (const o of ops) {
      const frame = new THREE.LineLoop(
        new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3(o.offset, o.sill, 0.005), new THREE.Vector3(o.offset + o.width, o.sill, 0.005),
          new THREE.Vector3(o.offset + o.width, o.sill + o.height, 0.005), new THREE.Vector3(o.offset, o.sill + o.height, 0.005),
        ]),
        new THREE.LineBasicMaterial({ color: OPENING_COLOR[o.type] }),
      );
      wg.add(frame);
    }
    wg.name = `wall-${i}`;
    g.add(wg);
  });
  return g;
}

/** Bounding info for framing the camera. */
export function roomCenter(room: RoomJson): { cx: number; cz: number; size: number } {
  const xs = room.floor_polygon.map((p) => p[0]);
  const zs = room.floor_polygon.map((p) => p[1]);
  const [x0, x1, z0, z1] = [Math.min(...xs), Math.max(...xs), Math.min(...zs), Math.max(...zs)];
  return { cx: (x0 + x1) / 2, cz: (z0 + z1) / 2, size: Math.max(x1 - x0, z1 - z0, room.ceiling_height) };
}

export function disposeGroup(g: THREE.Object3D): void {
  g.traverse((o) => {
    const m = o as THREE.Mesh;
    m.geometry?.dispose();
    const mat = m.material as THREE.Material | THREE.Material[] | undefined;
    if (Array.isArray(mat)) mat.forEach((x) => x.dispose());
    else mat?.dispose();
  });
}
