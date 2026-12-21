// Merge screen helper: a spot's 360 photo laid out on its own plan, so the user can see which side is which
// (windows, doors, kitchen). Inside the outline = the floor seen from above; a band outside every wall = that
// wall folded outward (floor line at the wall, ceiling line at the band's outer edge), like an opened dollhouse.
// Same pano convention as shell.ts / the worker: lon = atan2(dx, -dz) - atan2(fwd.x, -fwd.z), row = (0.5 - lat/pi) H.
import type { RoomJson, Vec2 } from './model';
import { pointInPoly } from './merge';

export interface SpotPhoto {
  url: string; // data URL (PNG with transparency)
  x0: number;
  z0: number;
  w: number;
  h: number;
}

const BAND = 1.6; // m: wall height drawn as this band width outside the wall
const cache = new Map<string, Promise<SpotPhoto | null>>();

function loadPixels(url: string): Promise<ImageData> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => {
      const c = document.createElement('canvas');
      c.width = 1024;
      c.height = 512;
      const g = c.getContext('2d')!;
      g.drawImage(img, 0, 0, c.width, c.height);
      resolve(g.getImageData(0, 0, c.width, c.height));
    };
    img.onerror = () => reject(new Error('pano load failed'));
    img.src = url;
  });
}

/** Cached per room id. poly = the outline drawn in the merge screen (spot frame). */
export function spotPhoto(id: string, room: RoomJson, poly: Vec2[], panoUrl: string): Promise<SpotPhoto | null> {
  let p = cache.get(id);
  if (!p) {
    p = build(room, poly, panoUrl).catch((e) => {
      console.warn('spot photo', e);
      return null;
    });
    cache.set(id, p);
  }
  return p;
}

async function build(room: RoomJson, poly: Vec2[], panoUrl: string): Promise<SpotPhoto> {
  const src = await loadPixels(panoUrl);
  const cam = room.texture?.camera_position ?? [0, 1.5, 0];
  const fwd = room.texture?.pano_forward ?? [0, -1];
  const yaw0 = Math.atan2(fwd[0], -fwd[1]);
  const H = room.ceiling_height;
  const x0 = Math.min(...poly.map((q) => q[0])) - BAND;
  const z0 = Math.min(...poly.map((q) => q[1])) - BAND;
  const w = Math.max(...poly.map((q) => q[0])) + BAND - x0;
  const h = Math.max(...poly.map((q) => q[1])) + BAND - z0;
  const res = Math.max(w, h) / 420; // m per px
  const W = Math.ceil(w / res);
  const Hp = Math.ceil(h / res);
  const out = new ImageData(W, Hp);
  const n = poly.length;
  for (let j = 0; j < Hp; j++)
    for (let i = 0; i < W; i++) {
      const x = x0 + (i + 0.5) * res;
      const z = z0 + (j + 0.5) * res;
      let tx: number;
      let ty: number;
      let tz: number;
      if (pointInPoly(x, z, poly)) {
        [tx, ty, tz] = [x, 0, z];
      } else {
        // nearest wall; fold it outward
        let best = Infinity;
        let fx = 0;
        let fz = 0;
        for (let k = 0; k < n; k++) {
          const a = poly[k];
          const b = poly[(k + 1) % n];
          const ex = b[0] - a[0];
          const ez = b[1] - a[1];
          const L2 = ex * ex + ez * ez || 1e-9;
          const t = ((x - a[0]) * ex + (z - a[1]) * ez) / L2;
          if (t < 0 || t > 1) continue; // only straight out from a wall (corners stay empty)
          const px = a[0] + t * ex;
          const pz = a[1] + t * ez;
          const d = Math.hypot(x - px, z - pz);
          if (d < best) {
            best = d;
            fx = px;
            fz = pz;
          }
        }
        if (best > BAND) continue;
        [tx, ty, tz] = [fx, (best / BAND) * H, fz];
      }
      const dx = tx - cam[0];
      const dy = ty - cam[1];
      const dz = tz - cam[2];
      const lon = Math.atan2(dx, -dz) - yaw0;
      const lat = Math.atan2(dy, Math.hypot(dx, dz));
      const u = ((((lon / (2 * Math.PI) + 0.5) % 1) + 1) % 1) * src.width;
      const v = (0.5 - lat / Math.PI) * src.height;
      const si = (Math.min(src.height - 1, Math.max(0, Math.floor(v))) * src.width + Math.min(src.width - 1, Math.floor(u))) * 4;
      const oi = (j * W + i) * 4;
      out.data[oi] = src.data[si];
      out.data[oi + 1] = src.data[si + 1];
      out.data[oi + 2] = src.data[si + 2];
      out.data[oi + 3] = 255;
    }
  const c = document.createElement('canvas');
  c.width = W;
  c.height = Hp;
  c.getContext('2d')!.putImageData(out, 0, 0);
  return { url: c.toDataURL('image/png'), x0, z0, w: W * res, h: Hp * res };
}
