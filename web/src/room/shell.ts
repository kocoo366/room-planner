// room.json -> Three.js shell (floor + walls with door/window holes). Reused by the layout editor (T09).
import * as THREE from 'three';
import { wallEnds, wallLength, type RoomJson } from './model';

export interface ShellOptions {
  wallOpacity?: number;
  selectedWall?: number | null;
  /** S1: equirect pano (room.texture.panorama_path) projected from the capture point onto floor/walls/ceiling */
  pano?: THREE.Texture | null;
}

// ---------- S1 texture shell ----------
// Pano u -> lon = (u - 0.5) * 2pi; room direction of lon L = (sin(L + a), -cos(L + a)) with
// pano_forward = (sin a, -cos a) (worker room_layout.build_room). Lat from the horizon, v_tex = 0.5 + lat / pi.
// Surfaces seen from outside the room (viewer and capture point on opposite sides) are dropped,
// so the orbit view looks into the room like a dollhouse.
const panoVert = `
varying vec3 vWorld;
varying vec3 vNormalW;
varying vec2 vLocal;
void main() {
  vLocal = position.xy; // wall shapes: x along the wall, y = height (m)
  vec4 w = modelMatrix * vec4(position, 1.0);
  vWorld = w.xyz;
  vNormalW = normalize(mat3(modelMatrix) * normal);
  gl_Position = projectionMatrix * viewMatrix * w;
}`;
const panoFrag = `
uniform sampler2D pano;
uniform vec3 camPos;
uniform float yaw0;
uniform vec3 fallback;
uniform float tint;
uniform vec2 wallSize; // (length, height) for walls; (0, 0) for floor / ceiling
varying vec3 vWorld;
varying vec3 vNormalW;
varying vec2 vLocal;
const float PI = 3.141592653589793;
void main() {
  float sv = dot(vNormalW, cameraPosition - vWorld);
  float sc = dot(vNormalW, camPos - vWorld);
  if (sv * sc < 0.0) discard;
  vec3 d = vWorld - camPos;
  float lon = atan(d.x, -d.z) - yaw0;
  float lat = atan(d.y, length(d.xz));
  vec2 uv = vec2(fract(lon / (2.0 * PI) + 0.5), 0.5 + lat / PI);
  vec3 c = texture2D(pano, uv).rgb;
  // not covered by the photos = black, but only near the poles: black things (TV screen, chair legs) stay
  if (abs(lat) > 0.6 && max(c.r, max(c.g, c.b)) < 0.02) c = fallback;
  if (wallSize.x > 0.0) {
    // corners and the floor/ceiling seams: soft darkening toward the edge + a thin bright line on it
    float e = min(min(vLocal.x, wallSize.x - vLocal.x), min(vLocal.y, wallSize.y - vLocal.y));
    c *= mix(0.62, 1.0, smoothstep(0.0, 0.35, e));
    float px = fwidth(e) * 1.5;
    c = mix(c, vec3(1.0), (1.0 - smoothstep(px, 2.0 * px, e)) * 0.7);
  }
  gl_FragColor = vec4(mix(c, vec3(0.3, 0.55, 1.0), tint), 1.0);
  #include <colorspace_fragment>
}`;

function panoMaterial(room: RoomJson, tex: THREE.Texture, fallback: number, tint = 0, wallSize: [number, number] = [0, 0]): THREE.ShaderMaterial {
  const cam = room.texture?.camera_position ?? [0, 1.5, 0];
  const f = room.texture?.pano_forward ?? [0, -1];
  return new THREE.ShaderMaterial({
    uniforms: {
      pano: { value: tex },
      camPos: { value: new THREE.Vector3(cam[0], cam[1], cam[2]) },
      yaw0: { value: Math.atan2(f[0], -f[1]) },
      fallback: { value: new THREE.Color(fallback) },
      tint: { value: tint },
      wallSize: { value: new THREE.Vector2(wallSize[0], wallSize[1]) },
    },
    vertexShader: panoVert,
    fragmentShader: panoFrag,
    side: THREE.DoubleSide,
  });
}

const panoCache = new Map<string, Promise<THREE.Texture>>();
/** Load (once) the room's pano as a texture; null if the room has none. */
export function loadPano(url: string | null): Promise<THREE.Texture> | null {
  if (!url) return null;
  let p = panoCache.get(url);
  if (!p) {
    p = new THREE.TextureLoader().setCrossOrigin('anonymous').loadAsync(url).then((t) => {
      t.colorSpace = THREE.SRGBColorSpace;
      t.wrapS = THREE.RepeatWrapping;
      t.minFilter = THREE.LinearFilter; // no mipmaps: avoids a seam at the u = 0/1 wrap
      t.generateMipmaps = false;
      return t;
    });
    p.catch(() => panoCache.delete(url));
    panoCache.set(url, p);
  }
  return p;
}

const OPENING_COLOR = { door: 0xffb84f, window: 0x6fd3ff };

export function buildShell(room: RoomJson, opts: ShellOptions = {}): THREE.Group {
  const g = new THREE.Group();
  g.name = 'room-shell';
  const H = room.ceiling_height;

  // floor: Shape in (x, -z), rotated onto y = 0
  const shape = new THREE.Shape(room.floor_polygon.map(([x, z]) => new THREE.Vector2(x, -z)));
  const pano = opts.pano ?? null;
  const floor = new THREE.Mesh(
    new THREE.ShapeGeometry(shape),
    pano ? panoMaterial(room, pano, 0xb9b1a3) : new THREE.MeshStandardMaterial({ color: 0xb9b1a3, side: THREE.DoubleSide }),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.name = 'floor';
  g.add(floor);
  if (pano) {
    const ceil = new THREE.Mesh(new THREE.ShapeGeometry(shape), panoMaterial(room, pano, 0xf2f2f0));
    ceil.rotation.x = -Math.PI / 2;
    ceil.position.y = H;
    ceil.name = 'ceiling';
    g.add(ceil);
  }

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
      pano
        ? panoMaterial(room, pano, 0xe8e6e1, sel ? 0.35 : 0, [L, H])
        : new THREE.MeshStandardMaterial({ color: sel ? 0x0a84ff : 0xe8e6e1, side: THREE.DoubleSide, transparent: opacity < 1, opacity, depthWrite: opacity >= 1 }),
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
