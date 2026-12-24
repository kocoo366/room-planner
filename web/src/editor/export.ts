// Export (12/22 user): room only / furniture only / room + layout as GLB (glTF binary: metres, Y-up), all in the
// browser (no server). GLB opens in Blender, Windows 3D Viewer, web viewers; other programs import it.
import * as THREE from 'three';
import { GLTFExporter } from 'three/examples/jsm/exporters/GLTFExporter.js';

export function safeName(s: string): string {
  return (s.trim() || 'room').replace(/[\\/:*?"<>|]+/g, '_').slice(0, 60);
}

export function downloadBlob(blob: Blob, filename: string): void {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

/** Download a stored file (furniture model.glb) under a readable name. */
export async function downloadUrl(url: string, filename: string): Promise<void> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`내려받기 실패 (${res.status})`);
  downloadBlob(await res.blob(), filename);
}

/** Lines (edges, outlines, opening frames) and helper meshes are dropped: other programs expect surfaces. */
function cleanCopy(src: THREE.Object3D): THREE.Object3D {
  const copy = src.clone(true);
  const drop: THREE.Object3D[] = [];
  copy.traverse((o) => {
    if ((o as THREE.Line).isLine || (o as THREE.Sprite).isSprite || o.name === 'hit' || o.name === 'placeholder' || o.name === 'shadow') drop.push(o);
  });
  drop.forEach((o) => o.removeFromParent());
  // 12/25 user: furniture GLBs carry WebP textures (EXT_texture_webp, required) and Windows 3D Viewer refuses
  // the file -> the copy's textures are written as PNG (materials/textures cloned, the scene keeps its own)
  const done = new Map<THREE.Material, THREE.Material>();
  copy.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    const conv = (mat: THREE.Material) => {
      if (done.has(mat)) return done.get(mat)!;
      const c = mat.clone();
      for (const [k, v] of Object.entries(c)) {
        if (v && (v as THREE.Texture).isTexture) {
          const t = (v as THREE.Texture).clone();
          t.userData = { ...t.userData, mimeType: 'image/png' };
          (c as unknown as Record<string, unknown>)[k] = t;
        }
      }
      done.set(mat, c);
      return c;
    };
    m.material = Array.isArray(m.material) ? m.material.map(conv) : conv(m.material);
  });
  return copy;
}

/** One stored model (furniture model.glb) as a GLB that opens everywhere: textures re-written as PNG. */
export async function downloadModelPng(url: string, filename: string, stretchLegs = true): Promise<void> {
  const { GLTFLoader } = await import('three/examples/jsm/loaders/GLTFLoader.js');
  const g = await new GLTFLoader().loadAsync(url);
  const { groundModel } = await import('../furniture/ground');
  groundModel(g.scene, stretchLegs); // same legs-on-the-floor fix as in the layout view
  await exportGLB([g.scene], filename);
}

export async function exportGLB(parts: THREE.Object3D[], filename: string): Promise<void> {
  const root = new THREE.Scene();
  root.name = filename.replace(/\.glb$/, '');
  for (const p of parts) root.add(cleanCopy(p));
  const data = await new GLTFExporter().parseAsync(root, { binary: true, onlyVisible: true });
  downloadBlob(new Blob([data as ArrayBuffer], { type: 'model/gltf-binary' }), filename);
}
