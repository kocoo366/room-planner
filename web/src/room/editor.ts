// T08 room editor (M3): plan view (SVG) with draggable corners, wall lengths, doors/windows, ceiling height,
// one-wall-length scale fix (M2 low confidence), 3D preview, save to rooms. Also the manual fallback (new room).
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { h } from '../shared/dom';
import { createViewer } from '../shared/viewer';
import { deleteRoom, createRoom, listRooms, saveRoom, type RoomRow } from '../api/rooms';
import {
  addOpening, clone, defaultRoom, finalize, isSimple, moveVertex, nearlySquare, normalize, removeVertex, round, scaleRoom,
  squareUp,
  setWallLength, signedArea, splitWall, wallEnds, wallLength, type RoomJson, type Vec2,
} from './model';
import { buildShell, disposeGroup, loadPanoViews, onePerRect, roomCenter, type PanoView } from './shell';
import { createJob, outputUrl, waitForJob } from '../api/client';
import { openMerge } from './merge-ui';

const SVG = 'http://www.w3.org/2000/svg';
const GRID = 0.05; // drag snap (m)
const AXIS_SNAP = 0.12; // snap to a neighbour's x or z (keeps right angles)
const CONF_LABEL = { high: '높음', medium: '보통', low: '낮음' } as const;

type Sel = { kind: 'wall'; i: number } | { kind: 'vertex'; i: number } | null;

function svgEl<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number>): SVGElementTagNameMap[K] {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  return el;
}

function numInput(value: number, step: number, onChange: (v: number) => void, min = 0): HTMLInputElement {
  const inp = h('input', { type: 'number', step, min, value: round(value, 2) });
  inp.addEventListener('change', () => {
    const v = parseFloat(inp.value);
    if (Number.isFinite(v) && v >= min) onChange(v);
  });
  return inp;
}

export interface RoomEditorHooks {
  /** a room became current (opened, merged, drawn) -> router shows its id */
  onRoom?: (row: RoomRow) => void;
  onDeleted?: () => void;
  onNext?: (row: RoomRow) => void;
}

export function mountRoomEditor(root: HTMLElement, hooks: RoomEditorHooks = {}): { refresh: () => void; open: (id: string) => void; drawNew: () => void } {
  let rows: RoomRow[] = [];
  let current: RoomRow | null = null;
  let room: RoomJson | null = null;
  let sel: Sel = null;
  let dirty = false;
  const undo: string[] = [];

  // ---------- layout ----------
  const picker = h('select', { style: 'display:none' }); // room choice lives on the home screen now
  const nameInput = h('input', { type: 'text', placeholder: '방 이름', style: 'width:160px', 'aria-label': '방 이름' });
  const saveBtn = h('button', { type: 'button', class: 'btn primary' }, '저장');
  const delBtn = h('button', { type: 'button', class: 'btn ghost danger' }, '방 삭제');
  const undoBtn = h('button', { type: 'button', class: 'btn' }, '되돌리기');
  const squareBtn = h('button', { type: 'button', class: 'btn' }, '직각으로 정리');
  const newBtn = h('button', { type: 'button', class: 'btn ghost' }, '새 방 직접 그리기');
  const nextBtn = h('button', { type: 'button', class: 'btn primary next' }, '다음: 가구 놓기 →');
  nextBtn.onclick = () => { if (current) hooks.onNext?.(current); };
  const mergeBtn = h('button', { type: 'button', class: 'btn' }, '지점 합치기');
  const autoBtn = h('button', { type: 'button', class: 'btn', title: '360 사진에서 문과 창문을 찾아 제안해요 (집 PC 작업자 필요)' }, '문·창문 자동 찾기');
  const status = h('div', { class: 'status' });
  const banner = h('div', { class: 'banner' });
  const svg = svgEl('svg', { class: 'plan' });
  const plan = svgEl('g', {});
  svg.append(plan);
  const view3d = h('div', { class: 'room3d' });
  const panel = h('div', { class: 'room-panel' });
  const heightBox = h('div', { class: 'height-box' });
  const toggle3d = h('button', { type: 'button', class: 'btn ghost small' }, '3D 미리보기 닫기');
  // S1: room photo (pano) on walls/floor/ceiling
  let panoViews: PanoView[] | null = null;
  // 12/23: plain by default like the place step (one photo on a box smears furniture seen from outside)
  let panoOn = false;
  const panoBtn = h('button', { type: 'button', class: 'btn ghost small', style: 'display:none' }, '사진 입히기');
  panoBtn.onclick = () => {
    panoOn = !panoOn;
    panoBtn.textContent = panoOn ? '사진 끄기' : '사진 입히기';
    update3d();
  };
  const bigBtn = h('button', { type: 'button', class: 'btn ghost small' }, '크게 보기');
  const box3d = h('div', { class: 'box3d' }, h('div', { class: 'side-3d-bar' }, panoBtn, bigBtn, toggle3d), view3d);
  toggle3d.onclick = () => {
    const off = view3d.classList.toggle('off');
    toggle3d.textContent = off ? '3D 미리보기 열기' : '3D 미리보기 닫기';
    if (off) box3d.classList.remove('big');
    bigBtn.style.display = off ? 'none' : '';
    if (!off) requestAnimationFrame(render);
  };
  bigBtn.onclick = () => {
    const big = box3d.classList.toggle('big');
    bigBtn.textContent = big ? '작게 보기' : '크게 보기';
  };
  // wall menu longer than the panel: a fade at the bottom says there is more (12/23 user)
  const moreCheck = () => panel.classList.toggle('more', panel.scrollHeight - panel.scrollTop - panel.clientHeight > 4);
  panel.addEventListener('scroll', moreCheck, { passive: true });
  new ResizeObserver(moreCheck).observe(panel);
  // page itself never scrolls (touch areas would trap the swipe); only the side panel scrolls
  root.classList.add('room-root');
  root.append(
    h('div', { class: 'actions toolbar' }, picker, nameInput, saveBtn, undoBtn, squareBtn, mergeBtn, autoBtn, h('span', { class: 'grow' }), delBtn, nextBtn),
    status,
    banner,
    h('div', { class: 'room-edit' },
      h('div', { class: 'plan-box' }, svg),
      h('div', { class: 'side' }, heightBox, panel, box3d)),
  );

  // ---------- 3D preview (render on demand: weak tablet GPU) ----------
  const { renderer, scene, camera } = createViewer(view3d);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = false;
  const render = () => renderer.render(scene, camera);
  controls.addEventListener('change', render);
  new ResizeObserver(() => requestAnimationFrame(render)).observe(view3d);
  let shell: THREE.Group | null = null;
  function update3d(frame = false) {
    if (!room) return;
    if (shell) {
      scene.remove(shell);
      disposeGroup(shell);
    }
    shell = buildShell(room, { selectedWall: sel?.kind === 'wall' ? sel.i : null, panos: panoOn ? panoViews : null });
    scene.add(shell);
    if (frame) {
      const { cx, cz, size } = roomCenter(room);
      controls.target.set(cx, room.ceiling_height * 0.3, cz);
      camera.position.set(cx + size * 0.55, size * 0.75, cz + size * 0.8); // fill the small preview
      controls.update();
    }
    render();
  }

  // ---------- state helpers ----------
  function edit(fn: (r: RoomJson) => void, opts: { frame?: boolean } = {}) {
    if (!room) return;
    undo.push(JSON.stringify(room));
    if (undo.length > 50) undo.shift();
    fn(room);
    dirty = true;
    fitView();
    renderAll(opts.frame);
  }
  squareBtn.onclick = () => edit((r) => squareUp(r));
  undoBtn.onclick = () => {
    const prev = undo.pop();
    if (!prev) return;
    room = JSON.parse(prev);
    sel = null;
    dirty = true;
    fitView();
    renderAll();
  };

  // ---------- plan (SVG) ----------
  let vb = { x: 0, y: 0, w: 5, h: 5 };
  function fitView() {
    if (!room) return;
    const xs = room.floor_polygon.map((p) => p[0]);
    const zs = room.floor_polygon.map((p) => p[1]);
    // wall-length labels sit ~unit*1.6 outside the walls and scale with the room -> padding must scale too
    const pad = 0.9 + 0.09 * Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...zs) - Math.min(...zs));
    const x0 = Math.min(...xs) - pad;
    const z0 = Math.min(...zs) - pad;
    vb = { x: x0, y: z0, w: Math.max(...xs) + pad - x0, h: Math.max(...zs) + pad - z0 };
    svg.setAttribute('viewBox', `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
  }
  const unit = () => Math.max(vb.w, vb.h) / 40; // ~ size of UI marks in meters

  function renderPlan() {
    plan.replaceChildren();
    if (!room) return;
    const P = room.floor_polygon;
    const u = unit();
    const sign = signedArea(P) >= 0 ? 1 : -1;
    plan.append(svgEl('polygon', { points: P.map((p) => p.join(',')).join(' '), class: isSimple(P) ? 'floor' : 'floor bad' }));
    // walls: wide invisible hit line + visible line + length label
    P.forEach((_, i) => {
      const [a, b] = wallEnds(room!, i);
      const L = wallLength(room!, i);
      const on = sel?.kind === 'wall' && sel.i === i;
      const hit = svgEl('line', { x1: a[0], y1: a[1], x2: b[0], y2: b[1], class: 'wall-hit', 'stroke-width': u * 1.6 });
      hit.addEventListener('pointerdown', (e) => {
        e.stopPropagation();
        sel = { kind: 'wall', i };
        renderAll();
      });
      plan.append(svgEl('line', { x1: a[0], y1: a[1], x2: b[0], y2: b[1], class: on ? 'wall on' : 'wall', 'stroke-width': u * (on ? 0.5 : 0.3) }), hit);
      for (const o of room!.openings.filter((x) => x.wall_index === i)) {
        const t0 = o.offset / L;
        const t1 = (o.offset + o.width) / L;
        plan.append(svgEl('line', {
          x1: a[0] + (b[0] - a[0]) * t0, y1: a[1] + (b[1] - a[1]) * t0, x2: a[0] + (b[0] - a[0]) * t1, y2: a[1] + (b[1] - a[1]) * t1,
          class: `opening ${o.type}${(o as { auto?: boolean }).auto ? ' auto' : ''}`, 'stroke-width': u * 0.6,
        }));
      }
      const nx = (sign * (b[1] - a[1])) / (L || 1);
      const nz = (-sign * (b[0] - a[0])) / (L || 1);
      const t = svgEl('text', { x: (a[0] + b[0]) / 2 + nx * u * 1.6, y: (a[1] + b[1]) / 2 + nz * u * 1.6, 'font-size': u * 1.1, class: on ? 'len on' : 'len' });
      t.textContent = `${L.toFixed(2)}m`;
      t.addEventListener('pointerdown', (e) => {
        e.stopPropagation();
        sel = { kind: 'wall', i };
        renderAll();
      });
      plan.append(t);
    });
    // camera position (pano centre)
    const c = room.texture?.camera_position;
    if (c) plan.append(svgEl('circle', { cx: c[0], cy: c[2], r: u * 0.4, class: 'cam' }));
    // vertices
    P.forEach((p, k) => {
      const on = sel?.kind === 'vertex' && sel.i === k;
      const dot = svgEl('circle', { cx: p[0], cy: p[1], r: u * (on ? 0.8 : 0.6), class: on ? 'vtx on' : 'vtx' });
      const hit = svgEl('circle', { cx: p[0], cy: p[1], r: u * 1.6, class: 'vtx-hit' });
      hit.addEventListener('pointerdown', (e) => startDrag(e, k));
      plan.append(dot, hit);
    });
  }

  // drag a corner (pointer captured on the persistent <svg>)
  let drag: { k: number; before: string } | null = null;
  function toPlan(e: PointerEvent): Vec2 {
    const m = svg.getScreenCTM();
    if (!m) return [0, 0];
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    return [p.x, p.y];
  }
  function startDrag(e: PointerEvent, k: number) {
    e.stopPropagation();
    e.preventDefault();
    sel = { kind: 'vertex', i: k };
    drag = { k, before: JSON.stringify(room) };
    svg.setPointerCapture(e.pointerId);
    renderAll();
  }
  svg.addEventListener('pointermove', (e) => {
    if (!drag || !room) return;
    let [x, z] = toPlan(e);
    x = Math.round(x / GRID) * GRID;
    z = Math.round(z / GRID) * GRID;
    const P = room.floor_polygon;
    for (const nb of [P[(drag.k - 1 + P.length) % P.length], P[(drag.k + 1) % P.length]]) {
      if (Math.abs(x - nb[0]) < AXIS_SNAP) x = nb[0];
      if (Math.abs(z - nb[1]) < AXIS_SNAP) z = nb[1];
    }
    moveVertex(room, drag.k, [round(x), round(z)]);
    renderPlan();
  });
  const endDrag = () => {
    if (!drag || !room) return;
    if (drag.before !== JSON.stringify(room)) {
      undo.push(drag.before);
      dirty = true;
    }
    drag = null;
    normalize(room);
    fitView();
    renderAll();
  };
  svg.addEventListener('pointerup', endDrag);
  svg.addEventListener('pointercancel', endDrag);
  svg.addEventListener('pointerdown', () => {
    sel = null;
    renderAll();
  });

  // ---------- side panel ----------
  let lastSel = '';
  let lastPanelKey = '';
  function renderPanel() {
    // same selection re-rendered after an edit: keep the scroll position (12/23: the text jumped)
    const key = sel ? `${sel.kind}${sel.i}` : '';
    const keep = key === lastPanelKey ? panel.scrollTop : 0;
    lastPanelKey = key;
    requestAnimationFrame(() => { panel.scrollTop = keep; moreCheck(); });
    panel.replaceChildren();
    heightBox.replaceChildren();
    if (!room) return;
    heightBox.append(h('label', {}, '방 높이 (바닥→천장)'), numInput(room.ceiling_height, 0.01, (v) => edit((r) => (r.ceiling_height = v)), 1.8), ' m');
    if (!sel) {
      panel.append(h('p', { class: 'hint big' }, '평면에서 벽(선이나 길이 숫자)을 누르면 여기에 벽 길이·문·창문 메뉴가 나와요. 흰 점(꼭짓점)은 끌어서 옮깁니다.'));
      return;
    }
    if (sel.kind === 'vertex') {
      const k = sel.i;
      const N = room.floor_polygon.length;
      const [px, pz] = room.floor_polygon[k];
      const go = (j: number) => {
        sel = { kind: 'vertex', i: (j + N) % N };
        renderAll();
      };
      panel.append(
        h('h3', {}, `꼭짓점 ${k + 1} / ${N}`),
        h('div', { class: 'field' },
          h('label', {}, '가로 X (m)'), numInput(px, 0.05, (v) => edit((r) => moveVertex(r, k, [v, r.floor_polygon[k][1]])), -100), ' ',
          h('label', {}, '세로 Y (m)'), numInput(pz, 0.05, (v) => edit((r) => moveVertex(r, k, [r.floor_polygon[k][0], v])), -100)),
        h('p', { class: 'hint' }, '평면 왼쪽 위 모서리가 (0, 0)이에요. X는 오른쪽, Y는 아래쪽으로 커집니다.'),
        h('div', { class: 'actions' },
          h('button', { type: 'button', class: 'btn', onclick: () => go(k - 1) }, '◀ 이전 꼭짓점'),
          h('button', { type: 'button', class: 'btn', onclick: () => go(k + 1) }, '다음 꼭짓점 ▶'),
          h('button', { type: 'button', class: 'btn', onclick: () => edit((r) => removeVertex(r, k)), disabled: N <= 3 }, '꼭짓점 삭제')),
      );
      return;
    }
    const i = sel.i;
    const L = wallLength(room, i);
    let target = L;
    const lenInput = numInput(L, 0.01, (v) => (target = v), 0.3);
    lenInput.addEventListener('input', () => (target = parseFloat(lenInput.value) || L));
    panel.append(
      h('h3', {}, `벽 ${i + 1} (지금 ${L.toFixed(2)}m)`),
      h('div', { class: 'field' }, h('label', {}, '실제 길이 (m)'), lenInput),
      h('div', { class: 'actions' },
        h('button', {
          type: 'button', class: 'btn primary',
          onclick: () => edit((r) => {
            const f = target / L;
            scaleRoom(r, f);
            r.scale = { ...(r.scale ?? {}), user_wall: { wall_index: i, length_m: target, factor: round(f) } };
          }, { frame: true }),
        }, '방 전체 크기 맞추기'),
        h('button', { type: 'button', class: 'btn', onclick: () => edit((r) => {
          if (nearlySquare(r)) squareUp(r); // keep right angles exact while resizing
          setWallLength(r, i, target);
        }) }, '이 벽만 바꾸기'),
      ),
      h('p', { class: 'hint' }, '처음엔 줄자로 잰 벽 하나로 "방 전체 크기 맞추기"를 하고, 모양이 틀린 곳만 "이 벽만 바꾸기"나 꼭짓점 끌기로 고치세요.'),
      h('div', { class: 'actions' },
        h('button', { type: 'button', class: 'btn', onclick: () => edit((r) => addOpening(r, i, 'door')) }, '+ 문'),
        h('button', { type: 'button', class: 'btn', onclick: () => edit((r) => addOpening(r, i, 'window')) }, '+ 창문'),
        h('button', { type: 'button', class: 'btn ghost', onclick: () => edit((r) => splitWall(r, i)) }, '벽 나누기 (꼭짓점 추가)'),
      ),
    );
    room.openings.forEach((o, oi) => {
      if (o.wall_index !== i) return;
      const set = (k: 'offset' | 'width' | 'height' | 'sill') => (v: number) => edit((r) => (r.openings[oi][k] = v));
      panel.append(h('div', { class: 'row' },
        h('div', { class: 'row-head' }, (o.type === 'door' ? '문' : '창문') + ((o as { auto?: boolean }).auto ? ' (자동으로 찾음 — 맞는지 확인)' : ''),
          h('button', { type: 'button', class: 'btn ghost small', onclick: () => edit((r) => r.openings.splice(oi, 1)) }, '삭제')),
        h('div', { class: 'field' },
          h('label', {}, '벽 시작점에서 (m)'), numInput(o.offset, 0.05, set('offset')), ' ',
          h('label', {}, '폭'), numInput(o.width, 0.05, set('width'), 0.2)),
        h('div', { class: 'field' },
          h('label', {}, '높이'), numInput(o.height, 0.05, set('height'), 0.2), ' ',
          h('label', {}, '바닥에서'), numInput(o.sill, 0.05, set('sill'))),
      ));
    });
  }

  function keepScroll(top: number) {
    const key = JSON.stringify(sel);
    panel.scrollTop = key === lastSel ? top : 0; // new selection -> show its menu from the top
    lastSel = key;
  }

  function renderBanner() {
    const c = room?.scale?.confidence;
    banner.replaceChildren();
    banner.className = 'banner';
    if (!room) return;
    if (room.user_corrected || room.scale?.user_wall) {
      banner.textContent = '사용자가 고친 방입니다.';
      return;
    }
    if (!c) return;
    banner.classList.add(c);
    banner.textContent = c === 'low'
      ? '크기 신뢰도 낮음 → 줄자로 벽 하나를 재고, 평면에서 그 벽을 누른 뒤 오른쪽에 나오는 [방 전체 크기 맞추기]를 누르세요.'
      : `크기 신뢰도 ${CONF_LABEL[c]}. 필요하면 벽을 눌러 고칠 수 있어요.`;
  }

  function renderAll(frame = false) {
    renderPlan();
    const top = panel.scrollTop;
    renderPanel();
    keepScroll(top);
    renderBanner();
    update3d(frame);
    saveBtn.disabled = !current || !dirty;
    undoBtn.disabled = undo.length === 0;
  }

  // ---------- load / save ----------
  function load(row: RoomRow | null) {
    current = row;
    room = row ? clone(row.room) : null;
    if (room) room.openings ??= [];
    sel = null;
    dirty = false;
    undo.length = 0;
    nameInput.value = row?.name ?? '';
    panoViews = null;
    panoBtn.style.display = 'none';
    const pp = room ? loadPanoViews(room, outputUrl) : null;
    pp?.then((v) => {
      if (current !== row) return;
      // merged room: one photo per captured rectangle (two photos of one rectangle double the furniture)
      panoViews = onePerRect(v);
      panoBtn.style.display = '';
      update3d();
    }).catch(() => (status.textContent = '방 사진(파노라마)을 불러오지 못했어요.'));
    fitView();
    renderAll(true);
    status.textContent = row ? '' : '방을 찾지 못했어요. [내 공간]에서 방을 고르세요.';
  }

  let want: string | null = null;
  async function refresh() {
    try {
      rows = await listRooms();
      const keep = want ?? current?.id;
      want = null;
      picker.replaceChildren(...rows.map((r) => h('option', { value: r.id }, `${r.name ?? '방'} · ${new Date(r.created_at).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}`)));
      const pick = rows.find((r) => r.id === keep) ?? rows[0] ?? null;
      if (pick) picker.value = pick.id;
      if (!dirty || !current || current.id !== pick?.id) load(pick);
    } catch (e) {
      status.textContent = (e as Error).message;
    }
  }

  picker.onchange = () => {
    if (dirty && !confirmDiscard()) {
      picker.value = current?.id ?? '';
      return;
    }
    load(rows.find((r) => r.id === picker.value) ?? null);
  };
  nameInput.oninput = () => {
    dirty = true;
    saveBtn.disabled = !current;
  };
  // no browser confirm() dialogs: a second tap within 4 s confirms
  let discardArmed = 0;
  function confirmDiscard(): boolean {
    if (Date.now() - discardArmed < 4000) return true;
    discardArmed = Date.now();
    status.textContent = '저장하지 않은 변경이 있어요. 한 번 더 고르면 버리고 이동합니다.';
    return false;
  }

  saveBtn.onclick = async () => {
    if (!current || !room) return;
    if (!isSimple(room.floor_polygon)) {
      status.textContent = '벽이 서로 교차해요. 꼭짓점을 옮겨 고친 뒤 저장하세요.';
      return;
    }
    saveBtn.disabled = true;
    status.textContent = '저장 중…';
    try {
      const out = finalize(clone(room));
      current = await saveRoom(current.id, out, nameInput.value.trim() || undefined);
      rows = rows.map((r) => (r.id === current!.id ? current! : r));
      room = clone(current.room);
      dirty = false;
      status.textContent = '저장했습니다 ✓ 이제 [다음: 가구 놓기]로 가구를 놓아 보세요.';
      renderAll();
    } catch (e) {
      status.textContent = (e as Error).message;
      saveBtn.disabled = false;
    }
  };

  // delete: second tap within 4 s confirms (no browser dialogs)
  let delArmed = 0;
  delBtn.onclick = async () => {
    if (!current) return;
    if (Date.now() - delArmed > 4000) {
      delArmed = Date.now();
      status.textContent = `"${current.name ?? '방'}"을(를) 삭제할까요? 4초 안에 [방 삭제]를 한 번 더 누르세요.`;
      return;
    }
    delArmed = 0;
    try {
      await deleteRoom(current);
      const gone = current;
      rows = rows.filter((r) => r.id !== gone.id);
      dirty = false;
      picker.replaceChildren(...rows.map((r) => h('option', { value: r.id }, `${r.name ?? '방'} · ${new Date(r.created_at).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}`)));
      if (rows[0]) picker.value = rows[0].id;
      load(rows[0] ?? null);
      status.textContent = `"${gone.name ?? '방'}"을(를) 삭제했어요.`;
      hooks.onDeleted?.();
    } catch (e) {
      status.textContent = (e as Error).message;
    }
  };

  // 12/22: doors/windows suggested from the 360 photo (worker/pipelines/openings.py, local room worker)
  autoBtn.onclick = async () => {
    if (!current || !room) return;
    if (dirty) { status.textContent = '먼저 [저장]한 뒤 자동 찾기를 누르세요.'; return; }
    if (!room.texture?.panorama_path && !(room.texture as { panoramas?: unknown[] } | undefined)?.panoramas?.length) {
      status.textContent = '360 사진이 없는 방이에요. 벽을 눌러 [+ 문] / [+ 창문]으로 추가하세요.';
      return;
    }
    const id = current.id;
    autoBtn.disabled = true;
    try {
      const job = await createJob('room_layout', { mode: 'openings', room_id: id, name: `문·창문 찾기 · ${current.name ?? ''}` });
      const done = await waitForJob(job.id, (j) => {
        status.textContent = j.status === 'pending' ? '문·창문 찾기 대기 중… (집 PC 작업자가 켜져 있어야 해요)' : '사진에서 문·창문 찾는 중… (벽마다 몇 초, CPU면 1분 정도)';
      }, 3000, 10 * 60 * 1000);
      if (done.status === 'error') throw new Error(done.error ?? '실패');
      const ops = ((done.result as { openings?: { type: string }[] }).openings ?? []);
      rows = await listRooms();
      const row = rows.find((r) => r.id === id) ?? null;
      if (current?.id === id && !dirty) load(row);
      const nd = ops.filter((o) => o.type === 'door').length;
      status.textContent = ops.length
        ? `문 ${nd}개, 창문 ${ops.length - nd}개를 찾았어요 (점선). 틀린 것은 그 벽을 눌러 [삭제]하고, 맞으면 그대로 두세요.`
        : '문·창문을 찾지 못했어요. 벽을 눌러 직접 추가하세요.';
    } catch (e) {
      status.textContent = `자동 찾기 실패: ${(e as Error).message}`;
    }
    autoBtn.disabled = false;
  };

  mergeBtn.onclick = () => {
    if (dirty && !confirmDiscard()) return;
    openMerge(rows, (row) => {
      rows.unshift(row);
      picker.prepend(h('option', { value: row.id }, row.name ?? '방'));
      picker.value = row.id;
      load(row);
      hooks.onRoom?.(row);
      status.textContent = '지점을 합친 새 방을 저장했어요.';
    }, current?.id);
  };

  newBtn.onclick = async () => {
    newBtn.disabled = true;
    try {
      const row = await createRoom(defaultRoom(), `직접 그린 방 ${new Date().toLocaleDateString('ko-KR')}`);
      rows.unshift(row);
      picker.prepend(h('option', { value: row.id }, row.name ?? '방'));
      picker.value = row.id;
      load(row);
      hooks.onRoom?.(row);
      status.textContent = '4×3m 방을 만들었어요. 벽을 눌러 실제 길이로 고치세요.';
    } catch (e) {
      status.textContent = (e as Error).message;
    } finally {
      newBtn.disabled = false;
    }
  };

  return {
    refresh,
    open: (id: string) => { want = id; refresh(); },
    drawNew: () => newBtn.click(),
  };
}
