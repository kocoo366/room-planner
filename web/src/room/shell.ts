// room.json -> Three.js shell (floor + walls with door/window holes). Reused by the layout editor (T09).
import * as THREE from 'three';
import { signedArea, wallEnds, wallLength, type RoomJson } from './model';

export interface PanoView {
  tex: THREE.Texture;
  cam: [number, number, number];
  fwd: [number, number];
  rect?: number | null;
}

export interface ShellOptions {
  wallOpacity?: number;
  selectedWall?: number | null;
  /** S1: equirect pano (room.texture.panorama_path) projected from the capture point onto floor/walls/ceiling */
  pano?: THREE.Texture | null;
  /** Stage 3: several spots (texture.panoramas[]); each surface point takes the nearest camera that faces it */
  panos?: PanoView[] | null;
}

// ---------- S1 texture shell ----------
// Pano u -> lon = (u - 0.5) * 2pi; room direction of lon L = (sin(L + a), -cos(L + a)) with
// pano_forward = (sin a, -cos a) (worker room_layout.build_room). Lat from the horizon, v_tex = 0.5 + lat / pi.
// Surfaces seen from outside the room (viewer on the far side of the interior normal) are dropped,
// so the orbit view looks into the room like a dollhouse.
const MAX_PANOS = 8; // 12/21: was 4 -> 6-photo U room lost photos 5-6 (WebGL2 guarantees 16 texture units)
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
${Array.from({ length: MAX_PANOS }, (_, i) => `uniform sampler2D pano${i};`).join('\n')}
uniform vec3 cams[${MAX_PANOS}];
uniform float yaws[${MAX_PANOS}];
uniform int count;
uniform int forced; // >= 0: one camera for the whole surface (walls: no seam across the wall)
uniform float inward; // +1 / -1: sign that turns the geometry normal into the interior normal
uniform vec3 fallback;
uniform float tint;
uniform float fade; // walk mode: 0 = photo, 1 = plain colour (the photo is only right near its capture point)
uniform vec2 wallSize; // (length, height) for walls; (0, 0) for floor / ceiling
varying vec3 vWorld;
varying vec3 vNormalW;
varying vec2 vLocal;
const float PI = 3.141592653589793;
vec2 panoUv(vec3 cam, float yaw, out float lat) {
  vec3 d = vWorld - cam;
  float lon = atan(d.x, -d.z) - yaw;
  lat = atan(d.y, length(d.xz));
  return vec2(fract(lon / (2.0 * PI) + 0.5), 0.5 + lat / PI);
}
void main() {
  vec3 n = vNormalW * inward;
  if (dot(n, cameraPosition - vWorld) < 0.0) discard;
  // nearest camera on the interior side of this surface (falls back to the nearest one)
  int best = 0;
  float bd = 1e9;
  for (int i = 0; i < ${MAX_PANOS}; i++) {
    if (i >= count || forced >= 0) break;
    float dist = distance(cams[i], vWorld);
    if (dot(n, cams[i] - vWorld) <= 0.0) dist += 1000.0;
    if (dist < bd) { bd = dist; best = i; }
  }
  if (forced >= 0) best = forced;
  float lat;
  vec2 uv = panoUv(cams[best], yaws[best], lat);
  vec3 c;
  ${Array.from({ length: MAX_PANOS }, (_, i) => (i < MAX_PANOS - 1 ? `if (best == ${i}) c = texture2D(pano${i}, uv).rgb;\n  else ` : `c = texture2D(pano${i}, uv).rgb;`)).join('')}
  // not covered by the photos = black, but only near the poles: black things (TV screen, chair legs) stay
  if (abs(lat) > 0.6 && max(c.r, max(c.g, c.b)) < 0.02) c = fallback;
  if (wallSize.x > 0.0) {
    // corners and the floor/ceiling seams: soft darkening toward the edge + a thin bright line on it
    float e = min(min(vLocal.x, wallSize.x - vLocal.x), min(vLocal.y, wallSize.y - vLocal.y));
    c *= mix(0.62, 1.0, smoothstep(0.0, 0.35, e));
    float px = fwidth(e) * 1.5;
    c = mix(c, vec3(1.0), (1.0 - smoothstep(px, 2.0 * px, e)) * 0.7);
  }
  c = mix(c, fallback, fade);
  gl_FragColor = vec4(mix(c, vec3(0.3, 0.55, 1.0), tint), 1.0);
  #include <colorspace_fragment>
}`;

function panoMaterial(views: PanoView[], inward: number, fallback: number, tint = 0, wallSize: [number, number] = [0, 0], forced = -1): THREE.ShaderMaterial {
  const v = views.slice(0, MAX_PANOS);
  const tex = (i: number) => (v[i] ?? v[0]).tex;
  const cams = Array.from({ length: MAX_PANOS }, (_, i) => new THREE.Vector3(...((v[i] ?? v[0]).cam as [number, number, number])));
  const yaws = Array.from({ length: MAX_PANOS }, (_, i) => Math.atan2((v[i] ?? v[0]).fwd[0], -(v[i] ?? v[0]).fwd[1]));
  return new THREE.ShaderMaterial({
    uniforms: {
      ...Object.fromEntries(Array.from({ length: MAX_PANOS }, (_, i) => [`pano${i}`, { value: tex(i) }])),
      cams: { value: cams },
      yaws: { value: yaws },
      count: { value: v.length },
      forced: { value: forced },
      inward: { value: inward },
      fallback: { value: new THREE.Color(fallback) },
      tint: { value: tint },
      fade: { value: 0 },
      wallSize: { value: new THREE.Vector2(wallSize[0], wallSize[1]) },
    },
    vertexShader: panoVert,
    fragmentShader: panoFrag,
    side: THREE.DoubleSide,
  });
}

/** Pano entries of a room: texture.panoramas[] (merged spots) or the single texture.panorama_path. */
export function panoRefs(room: RoomJson): { path: string; cam: [number, number, number]; fwd: [number, number]; rect?: number | null }[] {
  const t = room.texture as (RoomJson['texture'] & { panoramas?: { path: string; camera_position: [number, number, number]; pano_forward?: [number, number]; rect?: number | null }[] }) | undefined;
  if (!t) return [];
  if (t.panoramas?.length) return t.panoramas.filter((p) => p.path).map((p) => ({ path: p.path, cam: p.camera_position, fwd: p.pano_forward ?? [0, -1], rect: p.rect ?? null }));
  return t.panorama_path ? [{ path: t.panorama_path, cam: t.camera_position, fwd: t.pano_forward ?? [0, -1] }] : [];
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

/** Load every pano of a room (url mapper from the caller, e.g. api outputUrl); null if it has none. */
export function loadPanoViews(room: RoomJson, url: (path: string) => string): Promise<PanoView[]> | null {
  const refs = panoRefs(room);
  if (!refs.length) return null;
  return Promise.all(refs.map((r) => loadPano(url(r.path))!.then((tex) => ({ tex, cam: r.cam, fwd: r.fwd, rect: r.rect ?? null }))));
}

/**
 * Outside view of a merged room: one photo per captured rectangle. Two photos of the same rectangle are
 * placed only roughly, so both painting the same floor doubles the carpet / table. Photos without a
 * rectangle are all kept.
 */
export function onePerRect(views: PanoView[]): PanoView[] {
  const seen = new Set<number>();
  return views.filter((v) => {
    if (v.rect == null) return true;
    if (seen.has(v.rect)) return false;
    seen.add(v.rect);
    return true;
  });
}

/** One camera per wall: the nearest to the wall's middle on its interior side, so a wall is never split
 * between two photos (seams cut furniture in half). -1 with a single pano. */
function wallCamera(views: PanoView[], a: [number, number], b: [number, number], inward: number): number {
  if (views.length < 2) return -1;
  const mx = (a[0] + b[0]) / 2;
  const mz = (a[1] + b[1]) / 2;
  const nx = -(b[1] - a[1]) * inward;
  const nz = (b[0] - a[0]) * inward;
  let best = 0;
  let bd = Infinity;
  views.slice(0, MAX_PANOS).forEach((v, i) => {
    const dx = v.cam[0] - mx;
    const dz = v.cam[2] - mz;
    const d = Math.hypot(dx, dz) + (dx * nx + dz * nz <= 0 ? 1000 : 0);
    if (d < bd) {
      bd = d;
      best = i;
    }
  });
  return best;
}

function isConvex(p: [number, number][]): boolean {
  let sign = 0;
  for (let i = 0; i < p.length; i++) {
    const a = p[i], b = p[(i + 1) % p.length], c = p[(i + 2) % p.length];
    const cr = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
    if (Math.abs(cr) < 1e-9) continue;
    if (sign && Math.sign(cr) !== sign) return false;
    sign = Math.sign(cr);
  }
  return true;
}

function centralCamera(views: PanoView[], room: RoomJson): number {
  const { cx, cz } = roomCenter(room);
  let best = 0;
  let bd = Infinity;
  views.slice(0, MAX_PANOS).forEach((v, i) => {
    const d = Math.hypot(v.cam[0] - cx, v.cam[2] - cz);
    if (d < bd) {
      bd = d;
      best = i;
    }
  });
  return best;
}

const OPENING_COLOR = { door: 0xffb84f, window: 0x6fd3ff };

export function buildShell(room: RoomJson, opts: ShellOptions = {}): THREE.Group {
  const g = new THREE.Group();
  g.name = 'room-shell';
  const H = room.ceiling_height;

  // floor: Shape in (x, -z), rotated onto y = 0
  const shape = new THREE.Shape(room.floor_polygon.map(([x, z]) => new THREE.Vector2(x, -z)));
  let views: PanoView[] = opts.panos?.length ? opts.panos : [];
  if (!views.length && opts.pano) {
    const t = room.texture;
    views = [{ tex: opts.pano, cam: t?.camera_position ?? [0, 1.5, 0], fwd: t?.pano_forward ?? [0, -1] }];
  }
  const pano = views.length > 0;
  // wall geometry normal = left of the wall direction; interior is on the left for positive area
  const wallIn = signedArea(room.floor_polygon) > 0 ? 1 : -1;
  // convex room (every spot sees the whole floor): one photo for floor and ceiling = no seam through the
  // table; non-convex (L/U): nearest camera per point, since one spot cannot see the wings
  const flatCam = views.length > 1 && isConvex(room.floor_polygon) ? centralCamera(views, room) : -1;
  const floor = new THREE.Mesh(
    new THREE.ShapeGeometry(shape),
    pano ? panoMaterial(views, 1, 0xb9b1a3, 0, [0, 0], flatCam) : new THREE.MeshStandardMaterial({ color: 0xb9b1a3, side: THREE.DoubleSide }),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.name = 'floor';
  g.add(floor);
  if (pano) {
    const ceil = new THREE.Mesh(new THREE.ShapeGeometry(shape), panoMaterial(views, -1, 0xf2f2f0, 0, [0, 0], flatCam));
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
        ? panoMaterial(views, wallIn, 0xe8e6e1, sel ? 0.35 : 0, [L, H], wallCamera(views, a, b, wallIn))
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
      // filled, so a door/window is visible at a glance (12/22 user), from both sides
      const fill = new THREE.Mesh(
        new THREE.PlaneGeometry(o.width, o.height),
        new THREE.MeshBasicMaterial({ color: OPENING_COLOR[o.type], transparent: true, opacity: 0.35, side: THREE.DoubleSide, depthWrite: false }),
      );
      fill.position.set(o.offset + o.width / 2, o.sill + o.height / 2, 0);
      wg.add(fill);
    }
    wg.name = `wall-${i}`;
    g.add(wg);
  });
  return g;
}

/** Walk mode: blend every photo surface toward its plain colour (0 = photo, 1 = plain). */
export function setShellFade(g: THREE.Object3D, f: number): void {
  g.traverse((o) => {
    const m = (o as THREE.Mesh).material as THREE.ShaderMaterial | undefined;
    if (m && (m as THREE.ShaderMaterial).isShaderMaterial && m.uniforms.fade) m.uniforms.fade.value = f;
  });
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
