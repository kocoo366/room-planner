// Upgrade stage 3 UI: merge several 360 spots into one room. Auto alignment first; the user can drag a spot
// and turn it by 90 degrees (manual merge = safety net when auto alignment fails). Saves a new room.
import { h } from '../shared/dom';
import { createRoom, type RoomRow } from '../api/rooms';
import { createJob, outputUrl, waitForJob } from '../api/client';
import { spotPhoto, type SpotPhoto } from './spot-photo';
import { autoAlign, autoShift, mergeSpots, placed, rectOf, reconKnown, reconPath, spotOutline, type KnownPose, type PoseSource, type Spot } from './merge';
import type { Vec2 } from './model';

const SVG = 'http://www.w3.org/2000/svg';
const COLORS = ['#0a84ff', '#30d158', '#ff9f0a', '#bf5af2', '#ff453a', '#64d2ff'];
const svgEl = (tag: string, attrs: Record<string, string | number> = {}) => {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  return e;
};

/** Spots shot together. 12/22: start from the room that is open (same capture group, else rooms made within
 * 15 min of it, whatever their name: uploads from the web are named "방 ..."); without one, the newest
 * import_360 group ("지점k/N"). */
function defaultGroup(rows: RoomRow[], currentId?: string): Set<string> {
  const cur = currentId ? rows.find((r) => r.id === currentId) : undefined;
  if (cur) {
    const g = (cur.room.capture_group as { room?: string } | undefined)?.room;
    const t = new Date(cur.created_at).getTime();
    const near = rows.filter((r) => g
      ? (r.room.capture_group as { room?: string } | undefined)?.room === g
      : Math.abs(new Date(r.created_at).getTime() - t) < 15 * 60e3);
    if (near.length) return new Set(near.map((r) => r.id));
  }
  const spots = rows.filter((r) => r.room.texture?.panorama_path && /지점\d+\/\d+/.test(r.name ?? '') && !(r.room as { merged_from?: unknown }).merged_from);
  if (!spots.length) return new Set();
  const t0 = new Date(spots[0].created_at).getTime();
  return new Set(spots.filter((r) => Math.abs(new Date(r.created_at).getTime() - t0) < 15 * 60e3).map((r) => r.id));
}

export function openMerge(rows: RoomRow[], onSaved: (row: RoomRow) => void, currentId?: string): void {
  const cands = rows.filter((r) => r.room.texture?.panorama_path && !(r.room as { merged_from?: unknown }).merged_from);
  const chosen = defaultGroup(cands, currentId);
  let spots: Spot[] = [];
  let sel = 1;
  let single = false; // true: move/turn only the chosen photo; false: its whole rectangle

  const overlay = h('div', { class: 'mg' });
  const status = h('div', { class: 'status' });
  const svg = svgEl('svg', { class: 'mg-plan' }) as SVGSVGElement;
  const list = h('div', { class: 'mg-list' });
  const autoBtn = h('button', { type: 'button', class: 'btn' }, '자동 맞춤');
  const saveBtn = h('button', { type: 'button', class: 'btn primary' }, '합쳐서 새 방 저장');
  const closeBtn = h('button', { type: 'button', class: 'btn ghost' }, '닫기');
  overlay.append(
    h('div', { class: 'mg-top' }, h('h2', {}, '지점 합치기'), h('div', { class: 'actions' }, autoBtn, saveBtn, closeBtn)),
    h('p', { class: 'hint' }, '사각형마다 사진을 펼쳐 보여 줘요: 안쪽은 위에서 본 바닥, 바깥 띠는 벽을 눕혀 펼친 모습(창문·문 위치로 방향 확인). 목록에서 "사각형 (함께)"를 누르면 두 장이 함께, "r-1 한 장만"을 누르면 그 사진만 끌리고 돌아요. 회전은 그 카메라 자리를 중심으로 돌아요.'),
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
    sel = Math.min(Math.max(sel, 0), Math.max(spots.length - 1, 0));
    render();
  }

  const photos = new Map<string, SpotPhoto | null>();
  const rectKey = (i: number) => rectOf(spots[i]) ?? 100 + i; // spots without a rectangle = own group
  const groupColor = (i: number) => {
    const keys = [...new Set(spots.map((_, j) => rectKey(j)))];
    return COLORS[keys.indexOf(rectKey(i)) % COLORS.length];
  };
  const labelOf = (i: number) => {
    const r = rectOf(spots[i]);
    if (r === null) return `${i + 1}`;
    const n = spots.slice(0, i + 1).filter((s) => rectOf(s) === r).length;
    return `${r}-${n}`;
  };

  function renderList() {
    const groups = [...new Set(spots.map((_, i) => rectKey(i)))];
    const selKey = spots[sel] ? rectKey(sel) : null;
    const others = cands.filter((r) => !chosen.has(r.id));
    const pick = (r: RoomRow) => {
      const cb = h('input', { type: 'checkbox', checked: chosen.has(r.id) });
      cb.addEventListener('change', () => {
        if (cb.checked) chosen.add(r.id);
        else chosen.delete(r.id);
        rebuild();
      });
      return cb;
    };
    list.replaceChildren(
      h('h3', {}, '합칠 지점 (눌러서 고르기 · 체크를 끄면 합치기에서 빠져요)'),
      ...groups.map((key) => {
        const members = spots.map((_, i) => i).filter((i) => rectKey(i) === key);
        const first = members[0];
        // 12/22 bug: a spot without a rectangle (web uploads) had no checkbox -> could not be taken out
        const lone = members.length < 2 ? cands.find((c) => c.id === spots[first].id) : undefined;
        const head = h('div', { class: `mg-item${key === selKey && !single ? ' on' : ''}` },
          lone ? pick(lone) : '',
          h('span', { class: 'mg-dot', style: `background:${groupColor(first)}` }),
          h('span', { class: 'mg-name' }, `${key < 100 ? `사각형 ${key} (함께)` : `지점 ${first + 1} · ${(lone?.name ?? '').replace(/^360 /, '')}`}`),
          h('button', { type: 'button', class: 'btn small', onclick: (e: Event) => { e.stopPropagation(); turn(first, false); } }, '90° 회전'),
        );
        head.addEventListener('click', (e) => { if ((e.target as Element).tagName !== 'INPUT') { sel = first; single = false; render(); } });
        const rows = members.length < 2 ? [] : members.map((i) => {
          const r = cands.find((c) => c.id === spots[i].id)!;
          const row = h('div', { class: `mg-item mg-sub${single && i === sel ? ' on' : ''}` }, pick(r),
            h('span', { class: 'mg-name' }, `${labelOf(i)} 한 장만 · ${(r.name ?? '').replace(/ 사각형\d+$/, '').replace(/^360 /, '')}`),
            h('button', { type: 'button', class: 'btn small', onclick: (e: Event) => { e.stopPropagation(); turn(i, true); } }, '90°'));
          row.addEventListener('click', (e) => { if ((e.target as Element).tagName !== 'INPUT') { sel = i; single = true; render(); } });
          return row;
        });
        return h('div', { class: 'mg-group' }, head, ...rows);
      }),
      others.length ? h('details', { class: 'mg-more' }, h('summary', {}, `다른 360 지점 추가 (${others.length})`), ...others.map((r) => h('div', { class: 'mg-item mg-sub' }, pick(r), h('span', { class: 'mg-name' }, r.name ?? '방')))) : '',
    );
  }

  function render() {
    renderList();
    svg.replaceChildren();
    if (spots.length < 2) {
      status.textContent = '합칠 지점을 2개 이상 고르세요.';
      saveBtn.disabled = true;
      return;
    }
    // 12/27 (lounge): opened while 집 PC was still finding the spot positions in the video -> no video poses yet,
    // photo/wall fallback placed it all wrong, and a merge saved now would get the mesh. Wait for the video.
    const waiting = spots.some((s) => ['sent', 'processing'].includes((s.room as { video?: { status?: string } }).video?.status ?? ''));
    saveBtn.disabled = waiting;
    saveBtn.title = waiting ? '영상으로 위치를 계산하는 중이에요' : '';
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
    const x0 = Math.min(...all.map((p) => p[0])) - 2;
    const z0 = Math.min(...all.map((p) => p[1])) - 2;
    const w = Math.max(...all.map((p) => p[0])) - x0 + 2;
    const d = Math.max(...all.map((p) => p[1])) - z0 + 2;
    svg.setAttribute('viewBox', `${x0} ${z0} ${w} ${d}`);
    const sw = Math.max(w, d) / 250;
    const selKey = spots[sel] ? rectKey(sel) : null;
    // photos: one per rectangle (its first spot), the chosen rectangle on top and opaque
    const firsts = [...new Set(spots.map((_, i) => rectKey(i)))].map((key) => spots.findIndex((_, i) => rectKey(i) === key));
    const order = [...firsts.filter((i) => rectKey(i) !== selKey), single ? sel : firsts.find((i) => rectKey(i) === selKey)!].filter((i) => i !== undefined && i >= 0);
    for (const i of order) {
      const s = spots[i];
      if (!photos.has(s.id)) {
        photos.set(s.id, null);
        const path = s.room.texture?.panorama_path;
        if (path) void spotPhoto(s.id, s.room, spotOutline(s.room), outputUrl(path)).then((ph) => { photos.set(s.id, ph); render(); });
        continue;
      }
      const ph = photos.get(s.id);
      if (!ph) continue;
      const k = ((s.k % 4) + 4) % 4;
      const [cs, sn] = [[1, 0], [0, 1], [-1, 0], [0, -1]][k];
      svg.append(svgEl('image', { href: ph.url, x: ph.x0, y: ph.z0, width: ph.w, height: ph.h, preserveAspectRatio: 'none',
        transform: `matrix(${cs} ${sn} ${-sn} ${cs} ${s.dx} ${s.dz})`, opacity: (single ? i === sel : rectKey(i) === selKey) ? 0.95 : 0.3, 'pointer-events': 'none' }));
    }
    // walked video path (when the spots come from a 360 video SfM): the merged room should cover it
    const walk = spots[0] && spots[0].k === 0 && !spots[0].dx && !spots[0].dz ? reconPath(spots) : null;
    if (walk) svg.append(svgEl('polyline', { points: walk.map((q) => q.join(',')).join(' '), fill: 'none', stroke: '#ffd60a', 'stroke-width': sw * 0.8, 'stroke-dasharray': `${sw * 2} ${sw * 2}`, opacity: 0.8, 'pointer-events': 'none' }));
    P.forEach((p, i) => {
      const c = groupColor(i);
      const on = single ? i === sel : rectKey(i) === selKey;
      svg.append(svgEl('polygon', { points: p.poly.map((q) => q.join(',')).join(' '), fill: c, 'fill-opacity': on ? 0.08 : 0.04, stroke: c, 'stroke-width': sw * (on ? 2.5 : 1.2), 'data-i': i }));
    });
    P.forEach((p, i) => {
      const c = groupColor(i);
      svg.append(svgEl('circle', { cx: p.cam[0], cy: p.cam[2], r: sw * 5, fill: c, stroke: '#000', 'stroke-width': sw }));
      const t = svgEl('text', { x: p.cam[0], y: p.cam[2] - sw * 8, fill: '#fff', stroke: '#000', 'stroke-width': sw * 0.6, 'paint-order': 'stroke', 'font-size': sw * 13, 'text-anchor': 'middle' });
      t.textContent = labelOf(i);
      svg.append(t);
    });
    if (merged.length) svg.append(svgEl('polygon', { points: merged.map((q) => q.join(',')).join(' '), fill: 'none', stroke: '#fff', 'stroke-width': sw, 'stroke-dasharray': `${sw * 6} ${sw * 4}`, 'pointer-events': 'none' }));
    const xs = merged.map((q) => q[0]);
    const zs = merged.map((q) => q[1]);
    status.textContent = waiting
      ? "집 PC가 영상으로 지점 위치를 계산하는 중이에요. 방 카드에 '지점 합치기를 저장하면 메시를 붙여요'가 보이면 다시 열어 주세요."
      : (merged.length ? `합친 모양: 꼭짓점 ${merged.length}개, 전체 ${(Math.max(...xs) - Math.min(...xs)).toFixed(2)} × ${(Math.max(...zs) - Math.min(...zs)).toFixed(2)} m (흰 점선)` : '') + (photoNote ? ` · ${photoNote}` : '');
  }

  /** Spots moved together with spot i: the photos of the same rectangle (import_360 --per-rect). */
  const groupOf = (i: number) => {
    const r = rectOf(spots[i]);
    return r === null ? [i] : spots.map((s, j) => (rectOf(s) === r ? j : -1)).filter((j) => j >= 0);
  };

  /** What a drag/turn moves: the chosen photo alone, or every photo of its rectangle. */
  const moving = () => (single ? [sel] : groupOf(sel));

  function turn(i: number, one = single) {
    edits++;
    sel = i;
    single = one;
    for (const j of moving()) spots[j] = { ...spots[j], source: 'manual' };
    // 90 deg around the chosen photo's camera: it stays in place, nothing jumps
    const c = placed(spots[i]).cam;
    for (const j of moving()) {
      const s = spots[j];
      const rx = s.dx - c[0];
      const rz = s.dz - c[2];
      s.k = (s.k + 1) % 4;
      s.dx = -rz + c[0];
      s.dz = rx + c[2];
    }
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
    // 1st choice (12/23): poses from the 360 video SfM, stored in the spot rooms -> no worker job needed
    const video = reconKnown(base);
    const path = reconPath(base); // walked video path: spots without a video pose must cover it
    const nv = video.slice(1).filter(Boolean).length;
    const mark = (known: (KnownPose | null)[], kind: (i: number) => PoseSource) => {
      spots = autoAlign(base, known, path).map((s) => {
        const i = base.findIndex((b) => b.id === s.id);
        return { ...s, source: i === 0 ? 'reference' : kind(i) };
      });
    };
    if (nv === base.length - 1) {
      mark(video, () => 'video');
      photoNote = `영상으로 맞춘 지점 ${nv}/${nv}개`;
      autoBtn.disabled = false;
      render();
      return;
    }
    spots = autoAlign(base, video, path);
    photoNote = nv ? `영상으로 맞춘 지점 ${nv}개 · 나머지 사진 비교 중… (방 워커)` : '사진 비교 중… (방 워커)';
    render();
    try {
      const job = await createJob('room_layout', { mode: 'spot_align', room_ids: base.map((s) => s.id) });
      const done = await waitForJob(job.id, () => {}, 2000, 90_000);
      if (done.status !== 'done') throw new Error(done.error ?? done.status);
      const poses = ((done.result as { poses?: (KnownPose & { room_id: string; ok: boolean })[] })?.poses ?? []);
      const photo = base.map((s) => {
        const p = poses.find((q) => q.room_id === s.id);
        return p && p.ok ? { k: p.k, dx: p.dx, dz: p.dz } : null;
      });
      const known = base.map((_, i) => video[i] ?? photo[i]);
      const n = known.slice(1).filter(Boolean).length;
      if (my !== runId) return; // a newer run (other spots chosen) is under way
      if (edits !== edits0) {
        photoNote = '손으로 옮긴 위치를 유지했어요 (사진 맞춤 결과는 적용 안 함)';
        return;
      }
      if (!n) {
        photoNote = '사진으로 확실히 맞춘 지점 없음 · 벽 모양으로 맞춤 (확인 필요)';
        spots = spots.map((s, i) => ({ ...s, source: i === 0 ? 'reference' : video[i] ? 'video' : 'walls' }));
        return; // keep the wall placement already shown: no second jump
      }
      mark(known, (i) => (video[i] ? 'video' : photo[i] ? 'photo' : 'walls'));
      const np = n - nv;
      photoNote = `${nv ? `영상으로 맞춘 지점 ${nv}개 · ` : ''}사진으로 맞춘 지점 ${np}개${n < base.length - 1 ? ' · 나머지는 벽 모양으로 맞춤 (확인 필요)' : ''}`;
    } catch (e) {
      // keep the video / path placement already shown, but record how each spot was placed (12/23: a saved
      // merge had no pose_source because this path never set it)
      if (edits === edits0 && my === runId) spots = spots.map((s, i) => ({ ...s, source: i === 0 ? 'reference' : video[i] ? 'video' : 'walls' }));
      photoNote = `${nv ? `영상으로 맞춘 지점 ${nv}개 · ` : ''}사진 비교 실패 → 나머지는 벽 모양${path ? '·걸은 경로' : ''}로 맞춤 (방 워커가 켜져 있는지 확인)`;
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
    if (hit) sel = +hit;
    if (!spots[sel]) return;
    const [x, z] = toPlan(e);
    drag = { x, z, dx: spots[sel].dx, dz: spots[sel].dz, start: spots.map((s) => [s.dx, s.dz]) };
    edits++;
    svg.setPointerCapture(e.pointerId);
    render();
  });
  svg.addEventListener('pointermove', (e) => {
    if (!drag) return;
    for (const j of moving()) if (spots[j].source !== 'manual') spots[j] = { ...spots[j], source: 'manual' };
    const [x, z] = toPlan(e);
    const mx = Math.round((x - drag.x) / 0.05) * 0.05;
    const mz = Math.round((z - drag.z) / 0.05) * 0.05;
    for (const j of moving()) {
      spots[j].dx = drag.start[j][0] + mx;
      spots[j].dz = drag.start[j][1] + mz;
    }
    render();
  });
  const end = () => {
    if (!drag) return;
    drag = null;
    const s = spots[sel];
    const mv = moving();
    if (mv.length === spots.length) return render();
    const snapped = autoShift(spots.filter((_, j) => !mv.includes(j)), s);
    const ox = snapped.dx - s.dx;
    const oz = snapped.dz - s.dz;
    if (Math.hypot(ox, oz) < 0.3) for (const j of mv) Object.assign(spots[j], { dx: spots[j].dx + ox, dz: spots[j].dz + oz });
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
