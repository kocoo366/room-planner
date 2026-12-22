// Pick a furniture item in a 360 photo (12/22 user: tripod + 360 camera, no tape, no phone).
// 1. look around (drag, wheel/pinch zoom)  2. draw a box around the item  3. size appears (tripod height)
// 4. "이 가구로" -> a square photo aimed at the box (input for 3D) + the measured size.
import * as THREE from 'three';
import { h } from '../shared/dom';
import { measureBox, type Measured, type V3 } from './measure';

export interface PanoPick { photo: File; dims: Measured; tripod: number; view: { dir: [number, number, number]; fov_deg: number; size: number } }

const TRIPOD_KEY = 'rp.tripod_m';

async function loadEquirect(file: File): Promise<THREE.Texture> {
  // 360 originals are 7680 x 3840: larger than many GPUs' texture limit -> 4096 x 2048
  const bmp = await createImageBitmap(file);
  if (Math.abs(bmp.width / bmp.height - 2) > 0.05) throw new Error('360 사진(가로:세로 = 2:1)이 아니에요. 카메라에서 이어붙인 JPG를 고르세요.');
  const c = document.createElement('canvas');
  c.width = Math.min(4096, bmp.width);
  c.height = c.width / 2;
  c.getContext('2d')!.drawImage(bmp, 0, 0, c.width, c.height);
  const tex = new THREE.CanvasTexture(c);
  tex.mapping = THREE.EquirectangularReflectionMapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function openPanoPicker(file: File, depthRatio: () => number): Promise<PanoPick | null> {
  return new Promise((resolve) => {
    const box = h('div', { class: 'pp-box', style: 'display:none' });
    const stage = h('div', { class: 'pp-stage' }, box);
    const info = h('div', { class: 'pp-info' }, '사진을 불러오는 중…');
    const tripodIn = h('input', { type: 'number', min: '0.5', max: '2.5', step: '0.01', value: localStorage.getItem(TRIPOD_KEY) ?? '1.40', style: 'width:76px' });
    const drawBtn = h('button', { type: 'button', class: 'btn' }, '네모 다시 그리기');
    const okBtn = h('button', { type: 'button', class: 'btn primary', disabled: true }, '이 가구로');
    const cancelBtn = h('button', { type: 'button', class: 'btn ghost' }, '취소');
    const overlay = h('div', { class: 'pp-overlay', role: 'dialog', 'aria-label': '360 사진에서 가구 고르기' },
      h('div', { class: 'pp-head' },
        h('b', {}, '360 사진에서 가구 고르기'),
        h('span', { class: 'hint' }, '① 끌어서 돌리고 (휠/두 손가락 = 확대) ② 가구를 꼭 맞게 네모로 감싸기 — 네모 아래 변 = 가구가 바닥에 닿는 곳')),
      stage,
      h('div', { class: 'pp-bar' }, info, h('span', { class: 'grow' }),
        h('label', {}, '삼각대 높이 ', tripodIn, ' m'), drawBtn, cancelBtn, okBtn));
    document.body.append(overlay);

    const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    stage.prepend(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(70, 1, 0.1, 100);
    let yaw = 0, pitch = -0.25; // start looking slightly down: furniture stands on the floor
    const render = () => {
      camera.rotation.set(pitch, yaw, 0, 'YXZ');
      renderer.render(scene, camera);
    };
    const resize = () => {
      const r = stage.getBoundingClientRect();
      renderer.setSize(r.width, r.height, false);
      camera.aspect = r.width / Math.max(1, r.height);
      camera.updateProjectionMatrix();
      render();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(stage);

    let tex: THREE.Texture | null = null;
    loadEquirect(file).then((t) => {
      tex = t;
      scene.background = t;
      info.textContent = '가구가 보이게 돌린 뒤, 가구를 네모로 감싸세요.';
      resize();
    }).catch((e) => (info.textContent = (e as Error).message));

    // ---------- interaction: drag = look around until a box is being drawn ----------
    let mode: 'look' | 'draw' = 'look';
    let rect: { x0: number; y0: number; x1: number; y1: number } | null = null; // css px in stage
    let drag: { x: number; y: number; id: number } | null = null;
    const el = renderer.domElement;
    const pts = new Map<number, { x: number; y: number }>();
    let pinch0 = 0, fov0 = 70;
    el.addEventListener('pointerdown', (e) => {
      try { el.setPointerCapture(e.pointerId); } catch { /* synthetic / already released */ }
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size === 2) {
        const [a, b] = [...pts.values()];
        pinch0 = Math.hypot(a.x - b.x, a.y - b.y);
        fov0 = camera.fov;
        drag = null;
        return;
      }
      const r = stage.getBoundingClientRect();
      drag = { x: e.clientX, y: e.clientY, id: e.pointerId };
      if (mode === 'draw') {
        rect = { x0: e.clientX - r.left, y0: e.clientY - r.top, x1: e.clientX - r.left, y1: e.clientY - r.top };
        showBox();
      }
    });
    el.addEventListener('pointermove', (e) => {
      if (!pts.has(e.pointerId)) return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size === 2) {
        const [a, b] = [...pts.values()];
        zoom(fov0 * (pinch0 / Math.max(10, Math.hypot(a.x - b.x, a.y - b.y))));
        return;
      }
      if (!drag || e.pointerId !== drag.id) return;
      if (mode === 'look') {
        const k = (camera.fov * Math.PI / 180) / stage.clientHeight;
        yaw += (e.clientX - drag.x) * k;
        pitch = Math.max(-1.45, Math.min(1.45, pitch + (e.clientY - drag.y) * k));
        drag.x = e.clientX;
        drag.y = e.clientY;
        render();
      } else if (rect) {
        const r = stage.getBoundingClientRect();
        rect.x1 = e.clientX - r.left;
        rect.y1 = e.clientY - r.top;
        showBox();
      }
    });
    const up = (e: PointerEvent) => {
      pts.delete(e.pointerId);
      if (drag && e.pointerId === drag.id) {
        drag = null;
        if (mode === 'draw' && rect && Math.abs(rect.x1 - rect.x0) > 12 && Math.abs(rect.y1 - rect.y0) > 12) measure();
      }
    };
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
    function zoom(f: number) {
      camera.fov = Math.max(20, Math.min(95, f));
      camera.updateProjectionMatrix();
      rect = null;
      showBox();
      render();
    }
    el.addEventListener('wheel', (e) => {
      e.preventDefault();
      zoom(camera.fov * (e.deltaY > 0 ? 1.08 : 1 / 1.08));
    }, { passive: false });

    // first tap on "그리기" switches the drag meaning; the button toggles back to looking around
    function setMode(m: 'look' | 'draw') {
      mode = m;
      drawBtn.textContent = m === 'draw' ? '다시 돌려 보기' : '네모 그리기';
      stage.classList.toggle('drawing', m === 'draw');
      if (m === 'look') { rect = null; showBox(); okBtn.disabled = true; }
      info.textContent = m === 'draw' ? '가구의 왼쪽 위에서 오른쪽 아래까지 끌어서 꼭 맞게 감싸세요.' : '가구가 보이게 돌린 뒤 [네모 그리기].';
    }
    setMode('look');
    drawBtn.onclick = () => setMode(mode === 'look' ? 'draw' : 'look');

    function showBox() {
      if (!rect) { box.style.display = 'none'; return; }
      const x = Math.min(rect.x0, rect.x1), y = Math.min(rect.y0, rect.y1);
      Object.assign(box.style, { display: '', left: `${x}px`, top: `${y}px`, width: `${Math.abs(rect.x1 - rect.x0)}px`, height: `${Math.abs(rect.y1 - rect.y0)}px` });
    }

    function ray(px: number, py: number): V3 {
      const v = new THREE.Vector3((px / stage.clientWidth) * 2 - 1, -(py / stage.clientHeight) * 2 + 1, 0.5).unproject(camera).normalize();
      return [v.x, v.y, v.z];
    }
    let result: Measured | null = null;
    function measure() {
      if (!rect) return;
      const x0 = Math.min(rect.x0, rect.x1), x1 = Math.max(rect.x0, rect.x1);
      const y0 = Math.min(rect.y0, rect.y1), y1 = Math.max(rect.y0, rect.y1);
      const H = Number(tripodIn.value);
      result = measureBox({ bl: ray(x0, y1), br: ray(x1, y1), bc: ray((x0 + x1) / 2, y1), tc: ray((x0 + x1) / 2, y0) }, H, depthRatio());
      if (!result) {
        info.textContent = '네모 아래 변이 바닥에 닿아야 해요 (가구가 바닥에 닿는 곳까지 감싸세요).';
        okBtn.disabled = true;
        return;
      }
      const cm = (v: number) => Math.round(v * 100);
      info.replaceChildren(h('b', {}, `대략 가로 ${cm(result.w)} · 높이 ${cm(result.h)} cm`), ` · 깊이 ${cm(result.d)} (추정) · 거리 ${result.dist.toFixed(1)} m · 3D 만들 때 가구 윤곽으로 다시 재요 (전선 등 제외)`,
        result.dist > 3 ? h('span', { class: 'warn-text' }, ' — 3 m보다 멀어요: 가까이(1.5~2 m)서 찍으면 더 정확해요') : '');
      okBtn.disabled = false;
    }
    tripodIn.oninput = () => { localStorage.setItem(TRIPOD_KEY, tripodIn.value); if (rect) measure(); };

    function close(v: PanoPick | null) {
      ro.disconnect();
      renderer.dispose();
      tex?.dispose();
      overlay.remove();
      resolve(v);
    }
    cancelBtn.onclick = () => close(null);
    okBtn.onclick = () => {
      if (!rect || !result) return;
      // square photo aimed at the box centre, box filling ~80 %: what TRELLIS gets (like a normal photo)
      const x0 = Math.min(rect.x0, rect.x1), x1 = Math.max(rect.x0, rect.x1);
      const y0 = Math.min(rect.y0, rect.y1), y1 = Math.max(rect.y0, rect.y1);
      const c = new THREE.Vector3(...ray((x0 + x1) / 2, (y0 + y1) / 2));
      const span = Math.max(
        new THREE.Vector3(...ray(x0, (y0 + y1) / 2)).angleTo(new THREE.Vector3(...ray(x1, (y0 + y1) / 2))),
        new THREE.Vector3(...ray((x0 + x1) / 2, y0)).angleTo(new THREE.Vector3(...ray((x0 + x1) / 2, y1))),
      );
      const cam = new THREE.PerspectiveCamera(Math.min(100, (span / 0.8) * 180 / Math.PI), 1, 0.1, 100);
      cam.lookAt(c); // camera at the origin, up = y: stays level like the photo
      const r = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
      r.setSize(1024, 1024, false);
      r.render(scene, cam);
      r.domElement.toBlob((b) => {
        r.dispose();
        if (!b) return close(null);
        localStorage.setItem(TRIPOD_KEY, tripodIn.value);
        close({
          photo: new File([b], 'pano-crop.jpg', { type: 'image/jpeg' }), dims: result!, tripod: Number(tripodIn.value),
          // crop camera, so the worker can measure again from the item's own outline (rough box, cables)
          view: { dir: [c.x, c.y, c.z], fov_deg: cam.fov, size: 1024 },
        });
      }, 'image/jpeg', 0.92);
    };
  });
}
