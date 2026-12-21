// Upgrade stage 3 UI: merge several 360 spots into one room. Auto alignment first; the user can drag a spot
// and turn it by 90 degrees (manual merge = safety net when auto alignment fails). Saves a new room.
import { h } from '../shared/dom';
import { createRoom, type RoomRow } from '../api/rooms';
import { createJob, waitForJob } from '../api/client';
import { autoAlign, autoShift, mergeSpots, placed, rectOf, type KnownPose, type Spot } from './merge';
import type { Vec2 } from './model';

const SVG = 'http://www.w3.org/2000/svg';
const COLORS = ['#0a84ff', '#30d158', '#ff9f0a', '#bf5af2', '#ff453a', '#64d2ff'];
const svgEl = (tag: string, attrs: Record<string, string | number> = {}) => {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  return e;
};

/** Spots shot together: 360 rooms ("지점k/N") within 15 min of the newest one, newest group first. */
function defaultGroup(rows: RoomRow[]): Set<string> {
  const spots = rows.filter((r) => r.room.texture?.panorama_path && /지점\d+\/\d+/.test(r.name ?? '') && !(r.room as { merged_from?: unknown }).merged_from);
  if (!spots.length) return new Set();
  const t0 = new Date(spots[0].created_at).getTime();
  return new Set(spots.filter((r) => Math.abs(new Date(r.created_at).getTime() - t0) < 15 * 60e3).map((r) => r.id));
}

export function openMerge(rows: RoomRow[], onSaved: (row: RoomRow) => void): void {
  const cands = rows.filter((r) => r.room.texture?.panorama_path && !(r.room as { merged_from?: unknown }).merged_from);
  const chosen = defaultGroup(cands);
  let spots: Spot[] = [];
  let sel = 1;

  const overlay = h('div', { class: 'mg' });
  const status = h('div', { class: 'status' });
  const svg = svgEl('svg', { class: 'mg-plan' }) as SVGSVGElement;
  const list = h('div', { class: 'mg-list' });
  const autoBtn = h('button', { type: 'button', class: 'btn' }, '자동 맞춤');
  const saveBtn = h('button', { type: 'button', class: 'btn primary' }, '합쳐서 새 방 저장');
  const closeBtn = h('button', { type: 'button', class: 'btn ghost' }, '닫기');
  overlay.append(
    h('div', { class: 'mg-top' }, h('h2', {}, '지점 합치기'), h('div', { class: 'actions' }, autoBtn, saveBtn, closeBtn)),
    h('p', { class: 'hint' }, '같은 방에서 찍은 360 지점들을 한 평면으로 합쳐요. 자동 맞춤이 틀리면 지점을 골라 끌어서 옮기거나 90° 돌리세요. 놓으면 가까운 벽에 붙어요.'),
    h('div', { class: 'mg-body' }, h('div', { class: 'mg-plan-box' }, svg), list),
    status,
  );
  document.body.append(overlay);
  closeBtn.onclick = () => overlay.remove();

  function rebuild() {
    const keep = new Map(spots.map((s) => [s.id, s]));
    spots = cands.filter((r) => chosen.has(r.id)).reverse() // oldest (spot 1) first
      .map((r) => keep.get(r.id) ?? { id: r.id, name: r.name ?? '지점', room: r.room, k: 0, dx: 0, dz: 0 });
    const fresh = spots.some((s) => !keep.has(s.id));
    if (spots.length && !spots.some((s, i) => i > 0 && (s.k || s.dx || s.dz))) spots = autoAlign(spots);
    if (fresh && spots.length > 1 && started) void autoFromPhotos();
    sel = Math.min(Math.max(sel, 1), Math.max(spots.length - 1, 0));
    render();
  }

  function render() {
    // list
    list.replaceChildren(
      h('h3', {}, '지점 (위에서부터 1, 2, …)'),
      ...cands.map((r) => {
        const i = spots.findIndex((s) => s.id === r.id);
        const cb = h('input', { type: 'checkbox', checked: chosen.has(r.id) });
        cb.addEventListener('change', () => {
          if (cb.checked) chosen.add(r.id);
          else chosen.delete(r.id);
          rebuild();
        });
        const row = h('div', { class: `mg-item${i === sel && i > 0 ? ' on' : ''}` },
          cb,
          h('span', { class: 'mg-dot', style: `background:${i >= 0 ? COLORS[i % COLORS.length] : 'transparent'}` }),
          h('span', { class: 'mg-name' }, `${i >= 0 ? `${i + 1}. ` : ''}${r.name ?? '방'}`),
          i > 0 ? h('button', { type: 'button', class: 'btn small', onclick: (e: Event) => { e.stopPropagation(); turn(i); } }, '90° 회전') : null,
        );
        if (i > 0) row.addEventListener('click', () => { sel = i; render(); });
        return row;
      }),
    );
    // plan
    svg.replaceChildren();
    if (spots.length < 2) {
      status.textContent = '합칠 지점을 2개 이상 고르세요.';
      saveBtn.disabled = true;
      return;
    }
    saveBtn.disabled = false;
    const P = spots.map(placed);
    let merged: Vec2[] = [];
    try {
      // mergeSpots moves the result to min 0; shift it back into spot 1's frame (where the outlines are drawn)
      const m = mergeSpots(spots);
      const c = m.texture!.camera_position!;
      const ox = P[0].cam[0] - c[0];
      const oz = P[0].cam[2] - c[2];
      merged = m.floor_polygon.map(([x, z]) => [x + ox, z + oz] as Vec2);
    } catch { /* preview only */ }
    const all = P.flatMap((p) => p.poly);
    const x0 = Math.min(...all.map((p) => p[0])) - 1;
    const z0 = Math.min(...all.map((p) => p[1])) - 1;
    const w = Math.max(...all.map((p) => p[0])) - x0 + 1;
    const d = Math.max(...all.map((p) => p[1])) - z0 + 1;
    svg.setAttribute('viewBox', `${x0} ${z0} ${w} ${d}`);
    const sw = Math.max(w, d) / 250;
    P.forEach((p, i) => {
      const c = COLORS[i % COLORS.length];
      const poly = svgEl('polygon', { points: p.poly.map((q) => q.join(',')).join(' '), fill: c, 'fill-opacity': i === sel ? 0.22 : 0.1, stroke: c, 'stroke-width': sw * (i === sel ? 2.5 : 1.5), 'data-i': i });
      svg.append(poly);
      svg.append(svgEl('circle', { cx: p.cam[0], cy: p.cam[2], r: sw * 5, fill: c }));
      const t = svgEl('text', { x: p.cam[0], y: p.cam[2] - sw * 8, fill: '#fff', 'font-size': sw * 14, 'text-anchor': 'middle' });
      t.textContent = String(i + 1);
      svg.append(t);
    });
    if (merged.length) svg.append(svgEl('polygon', { points: merged.map((q) => q.join(',')).join(' '), fill: 'none', stroke: '#fff', 'stroke-width': sw, 'stroke-dasharray': `${sw * 6} ${sw * 4}` }));
    const xs = merged.map((q) => q[0]);
    const zs = merged.map((q) => q[1]);
    status.textContent = (merged.length ? `합친 모양: 꼭짓점 ${merged.length}개, 전체 ${(Math.max(...xs) - Math.min(...xs)).toFixed(2)} × ${(Math.max(...zs) - Math.min(...zs)).toFixed(2)} m (흰 점선)` : '') + (photoNote ? ` · ${photoNote}` : '');
  }

  /** Spots moved together with spot i: the photos of the same rectangle (import_360 --per-rect). */
  const groupOf = (i: number) => {
    const r = rectOf(spots[i]);
    return r === null ? [i] : spots.map((s, j) => (rectOf(s) === r ? j : -1)).filter((j) => j >= 0);
  };

  function turn(i: number) {
    edits++;
    const grp = groupOf(i);
    if (grp.includes(0)) {
      // spot 1 stays the fixed reference: turn the selected spot alone
      const s = spots[i];
      s.k = (s.k + 1) % 4;
      Object.assign(s, autoShift(spots.filter((_, j) => j !== i), s));
    } else {
      // turn the whole rectangle by 90 deg around the selected spot's camera
      const c = placed(spots[i]).cam;
      for (const j of grp) {
        const s = spots[j];
        const rx = s.dx - c[0];
        const rz = s.dz - c[2];
        s.k = (s.k + 1) % 4;
        s.dx = -rz + c[0];
        s.dz = rx + c[2];
      }
    }
    sel = i;
    render();
  }

  // auto: ask the room worker to match the spots' floor/ceiling photos; confident spots take that pose,
  // the rest fall back to wall matching (works without the worker too)
  let photoNote = '';
  let started = false;
  let edits = 0; // bumped by every manual drag/turn: a late photo result must not overwrite them
  let runId = 0;
  async function autoFromPhotos() {
    if (spots.length < 2) return;
    autoBtn.disabled = true;
    const my = ++runId;
    const edits0 = edits;
    const base = spots.map((s) => ({ ...s, k: 0, dx: 0, dz: 0 }));
    spots = autoAlign(base);
    photoNote = '사진 비교 중… (방 워커)';
    render();
    try {
      const job = await createJob('room_layout', { mode: 'spot_align', room_ids: base.map((s) => s.id) });
      const done = await waitForJob(job.id, () => {}, 2000, 90_000);
      if (done.status !== 'done') throw new Error(done.error ?? done.status);
      const poses = ((done.result as { poses?: (KnownPose & { room_id: string; ok: boolean })[] })?.poses ?? []);
      const known = base.map((s) => {
        const p = poses.find((q) => q.room_id === s.id);
        return p && p.ok ? { k: p.k, dx: p.dx, dz: p.dz } : null;
      });
      const n = known.slice(1).filter(Boolean).length;
      if (my !== runId) return; // a newer run (other spots chosen) is under way
      if (edits !== edits0) {
        photoNote = '손으로 옮긴 위치를 유지했어요 (사진 맞춤 결과는 적용 안 함)';
        return;
      }
      if (!n) {
        photoNote = '사진으로 확실히 맞춘 지점 없음 · 벽 모양으로 맞춤 (확인 필요)';
        return; // keep the wall placement already shown: no second jump
      }
      spots = autoAlign(base, known);
      photoNote = `사진으로 맞춘 지점 ${n}/${base.length - 1}개${n < base.length - 1 ? ' · 나머지는 벽 모양으로 맞춤 (확인 필요)' : ''}`;
    } catch (e) {
      photoNote = `사진 비교 실패 → 벽 모양으로 맞춤 (방 워커가 켜져 있는지 확인)`;
      console.warn('spot_align', e);
    } finally {
      autoBtn.disabled = false;
      render();
    }
  }
  autoBtn.onclick = autoFromPhotos;

  // drag the selected spot; on release snap onto nearby walls of the other spots
  let drag: { x: number; z: number; dx: number; dz: number; start: number[][] } | null = null;
  const toPlan = (e: PointerEvent) => {
    const m = svg.getScreenCTM();
    if (!m) return [0, 0];
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    return [p.x, p.y];
  };
  svg.addEventListener('pointerdown', (e) => {
    const hit = (e.target as Element).getAttribute?.('data-i');
    if (hit && +hit > 0) sel = +hit;
    if (sel < 1 || !spots[sel]) return;
    const [x, z] = toPlan(e);
    drag = { x, z, dx: spots[sel].dx, dz: spots[sel].dz, start: spots.map((s) => [s.dx, s.dz]) };
    edits++;
    svg.setPointerCapture(e.pointerId);
    render();
  });
  svg.addEventListener('pointermove', (e) => {
    if (!drag) return;
    const [x, z] = toPlan(e);
    const mx = Math.round((x - drag.x) / 0.05) * 0.05;
    const mz = Math.round((z - drag.z) / 0.05) * 0.05;
    const grp = groupOf(sel).filter((j) => j !== 0 || sel === 0);
    for (const j of grp.includes(0) ? [sel] : grp) {
      spots[j].dx = drag.start[j][0] + mx;
      spots[j].dz = drag.start[j][1] + mz;
    }
    render();
  });
  const end = () => {
    if (!drag) return;
    drag = null;
    const s = spots[sel];
    const grp = groupOf(sel);
    const moving = grp.includes(0) ? [sel] : grp;
    const snapped = autoShift(spots.filter((_, j) => !moving.includes(j)), s);
    const ox = snapped.dx - s.dx;
    const oz = snapped.dz - s.dz;
    if (Math.hypot(ox, oz) < 0.3) for (const j of moving) Object.assign(spots[j], { dx: spots[j].dx + ox, dz: spots[j].dz + oz });
    render();
  };
  svg.addEventListener('pointerup', end);
  svg.addEventListener('pointercancel', end);

  saveBtn.onclick = async () => {
    saveBtn.disabled = true;
    try {
      const room = mergeSpots(spots);
      const when = new Date().toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
      const row = await createRoom(room, `합친 방 ${when} (${spots.length}지점)`);
      overlay.remove();
      onSaved(row);
    } catch (e) {
      status.textContent = (e as Error).message;
      saveBtn.disabled = false;
    }
  };

  rebuild();
  started = true;
  void autoFromPhotos();
}
