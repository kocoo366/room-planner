// Home "내 공간" (12/21 UX pass): rooms as project cards (like 오늘의집 3D "내 프로젝트" / IKEA Kreativ "my rooms"),
// what is still being made, and my furniture. One obvious next action per card.
import { supabase, outputUrl, type Job } from '../api/client';
import { deleteRoom, listRooms, type RoomRow } from '../api/rooms';
import { deleteFurniture, listFurniture, type FurnitureRow } from '../api/layouts';
import type { RoomJson } from '../room/model';
import { h } from './dom';

export interface HomeNav {
  openRoom: (id: string, step: 'shape' | 'place') => void;
  newRoom: () => void;
  addFurniture: () => void;
}

const NS = 'http://www.w3.org/2000/svg';
const CAT: Record<string, string> = { desk: '책상', table: '테이블', chair: '의자', storage: '수납', sofa: '소파', partition: '파티션', other: '기타' };

function roomSize(r: RoomJson) {
  const xs = r.floor_polygon.map((p) => p[0]);
  const zs = r.floor_polygon.map((p) => p[1]);
  let a = 0;
  r.floor_polygon.forEach((p, i) => {
    const q = r.floor_polygon[(i + 1) % r.floor_polygon.length];
    a += p[0] * q[1] - q[0] * p[1];
  });
  return { w: Math.max(...xs) - Math.min(...xs), d: Math.max(...zs) - Math.min(...zs), area: Math.abs(a) / 2 };
}

/** Floor plan thumbnail (cheap: one SVG path, no WebGL per card). */
function planThumb(r: RoomJson): SVGSVGElement {
  const xs = r.floor_polygon.map((p) => p[0]);
  const zs = r.floor_polygon.map((p) => p[1]);
  const x0 = Math.min(...xs), z0 = Math.min(...zs);
  const w = Math.max(...xs) - x0 || 1, d = Math.max(...zs) - z0 || 1;
  const pad = Math.max(w, d) * 0.08;
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', `${x0 - pad} ${z0 - pad} ${w + 2 * pad} ${d + 2 * pad}`);
  svg.setAttribute('class', 'card-plan');
  const path = document.createElementNS(NS, 'path');
  path.setAttribute('d', 'M' + r.floor_polygon.map((p) => `${p[0]} ${p[1]}`).join('L') + 'Z');
  path.setAttribute('stroke-width', String(Math.max(w, d) * 0.025));
  svg.append(path);
  return svg;
}

function when(iso: string) {
  return new Date(iso).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function mountHome(root: HTMLElement, nav: HomeNav): { refresh: () => void } {
  const roomsGrid = h('div', { class: 'cards' });
  const spotsBox = h('div', {});
  const making = h('div', { class: 'making' });
  const furnGrid = h('div', { class: 'cards small' });
  const status = h('div', { class: 'status' });
  let timer: number | undefined;
  // select mode (12/22 user): tick several rooms/furniture, delete them together
  let selecting = false;
  const picked = new Set<string>(); // 'r:<id>' | 'f:<id>'
  let lastRooms: RoomRow[] = [];
  let lastFurn: FurnitureRow[] = [];
  const pickInfo = h('span', {}, '');
  const delBtn = h('button', { type: 'button', class: 'btn danger' }, '삭제');
  const selBar = h('div', { class: 'select-bar', style: 'display:none' }, pickInfo, h('span', { class: 'grow' }), delBtn,
    h('button', { type: 'button', class: 'btn', onclick: () => setSelecting(false) }, '취소'));
  const selBtns = [0, 1].map(() => h('button', { type: 'button', class: 'btn ghost', onclick: () => setSelecting(!selecting) }, '선택'));
  function setSelecting(on: boolean) {
    selecting = on;
    picked.clear();
    selBtns.forEach((b) => (b.textContent = on ? '선택 끝' : '선택'));
    render();
  }
  function togglePick(key: string) {
    if (picked.has(key)) picked.delete(key); else picked.add(key);
    render();
  }
  delBtn.onclick = async () => {
    if (!picked.size) return;
    // second tap within 4 s confirms (no browser dialogs), same as the furniture list
    if (!delBtn.dataset.armed || Date.now() - Number(delBtn.dataset.armed) > 4000) {
      delBtn.dataset.armed = String(Date.now());
      delBtn.textContent = `${picked.size}개 삭제 — 한 번 더 누르세요`;
      setTimeout(() => { delete delBtn.dataset.armed; updateBar(); }, 4000);
      return;
    }
    delete delBtn.dataset.armed;
    delBtn.disabled = true;
    try {
      for (const k of picked) {
        const id = k.slice(2);
        if (k[0] === 'r') { const r = lastRooms.find((x) => x.id === id); if (r) await deleteRoom(r); }
        else { const f = lastFurn.find((x) => x.id === id); if (f) await deleteFurniture(f); }
      }
      status.textContent = `${picked.size}개를 삭제했어요.`;
    } catch (e) {
      status.textContent = (e as Error).message;
    }
    delBtn.disabled = false;
    setSelecting(false);
    refresh();
  };
  function updateBar() {
    selBar.style.display = selecting ? '' : 'none';
    pickInfo.textContent = picked.size ? `${picked.size}개 선택됨` : '지울 방이나 가구를 누르세요';
    if (!delBtn.dataset.armed) delBtn.textContent = '삭제';
    delBtn.disabled = !picked.size;
  }

  root.replaceChildren(
    h('section', { class: 'hero' },
      h('h1', {}, '사진 한 장으로 방을 만들고, 가구를 놓아 보세요'),
      h('p', {}, '도면도 줄자도 필요 없어요. 360 카메라로 찍으면 방 모양과 크기를 자동으로 만들어요.'),
      h('ol', { class: 'steps' },
        h('li', {}, h('b', {}, '방 만들기'), h('span', {}, '360 카메라로 찍고 노트북에 연결')),
        h('li', {}, h('b', {}, '모양 확인'), h('span', {}, '벽 길이·높이를 확인하고 고치기')),
        h('li', {}, h('b', {}, '가구 놓기'), h('span', {}, '가구 사진 → 3D, 끌어서 배치')))),
    making,
    selBar,
    h('div', { class: 'sec-head' }, h('h2', {}, '내 공간'), h('div', { class: 'sec-btns' }, selBtns[0], h('button', { type: 'button', class: 'btn primary', onclick: nav.newRoom }, '+ 새 방 만들기'))),
    roomsGrid,
    spotsBox,
    h('div', { class: 'sec-head' }, h('h2', {}, '내 가구'), h('div', { class: 'sec-btns' }, selBtns[1], h('button', { type: 'button', class: 'btn', onclick: nav.addFurniture }, '+ 가구 추가'))),
    furnGrid,
    status,
  );

  function roomCard(r: RoomRow) {
    const s = roomSize(r.room);
    const merged = Array.isArray(r.room.merged_from);
    const badges = [
      merged ? h('span', { class: 'tag' }, '여러 지점 합침') : null,
      r.room.user_corrected ? h('span', { class: 'tag ok' }, '확인함') : r.room.scale?.confidence === 'low' ? h('span', { class: 'tag warn' }, '크기 확인 필요') : null,
    ];
    const key = `r:${r.id}`;
    if (selecting) {
      return h('button', { type: 'button', class: `card pick${picked.has(key) ? ' picked' : ''}`, 'aria-pressed': String(picked.has(key)), onclick: () => togglePick(key) },
        h('span', { class: 'tick' }, picked.has(key) ? '✓' : ''), planThumb(r.room),
        h('div', { class: 'card-body' }, h('div', { class: 'card-title' }, r.name ?? '이름 없는 방'),
          h('div', { class: 'card-meta' }, `${s.w.toFixed(1)} × ${s.d.toFixed(1)} m · ${when(r.created_at)}`)));
    }
    return h('article', { class: 'card' },
      h('button', { type: 'button', class: 'card-hit', 'aria-label': `${r.name ?? '방'} 모양 확인`, onclick: () => nav.openRoom(r.id, 'shape') }, planThumb(r.room)),
      h('div', { class: 'card-body' },
        h('div', { class: 'card-title' }, r.name ?? '이름 없는 방'),
        h('div', { class: 'card-meta' }, `${s.w.toFixed(1)} × ${s.d.toFixed(1)} m · ${s.area.toFixed(1)}㎡ · 천장 ${r.room.ceiling_height.toFixed(2)} m`),
        h('div', { class: 'card-meta' }, when(r.created_at), ...badges),
        h('div', { class: 'card-actions' },
          h('button', { type: 'button', class: 'btn small-btn', onclick: () => nav.openRoom(r.id, 'shape') }, '모양 확인'),
          h('button', { type: 'button', class: 'btn primary small-btn', onclick: () => nav.openRoom(r.id, 'place') }, '가구 놓기 →'))));
  }

  function furnCard(f: FurnitureRow) {
    const { w, d, h: ht } = f.dims_m;
    const key = `f:${f.id}`;
    if (selecting) {
      return h('button', { type: 'button', class: `card furn pick${picked.has(key) ? ' picked' : ''}`, 'aria-pressed': String(picked.has(key)), onclick: () => togglePick(key) },
        h('span', { class: 'tick' }, picked.has(key) ? '✓' : ''),
        f.thumb_path ? h('img', { src: outputUrl(f.thumb_path), alt: '', loading: 'lazy' }) : h('div', { class: 'card-ph' }),
        h('div', { class: 'card-body' }, h('div', { class: 'card-title' }, f.name || CAT[f.category])));
    }
    return h('article', { class: 'card furn' },
      f.thumb_path ? h('img', { src: outputUrl(f.thumb_path), alt: '', loading: 'lazy' }) : h('div', { class: 'card-ph' }),
      h('div', { class: 'card-body' },
        h('div', { class: 'card-title' }, f.name || CAT[f.category]),
        h('div', { class: 'card-meta' }, `${CAT[f.category] ?? ''} · ${Math.round(w * 100)}×${Math.round(d * 100)}×${Math.round(ht * 100)} cm`)));
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      const [rooms, furn, jobsRes] = await Promise.all([
        listRooms(),
        listFurniture(),
        supabase().from('jobs').select('id,type,status,params,error,created_at,updated_at').neq('type', 'ping')
          .in('status', ['pending', 'running', 'error']).order('created_at', { ascending: false }).limit(12),
      ]);
      lastRooms = rooms;
      lastFurn = furn;
      render();
      jobsBox(jobsRes.data as Job[] | null);
    } catch (e) {
      status.textContent = (e as Error).message;
    }
  }

  function render() {
    updateBar();
    const rooms = lastRooms, furn = lastFurn;
    {
      // one capture of several spots = raw material for "지점 합치기": folded away so the list shows rooms
      const isSpot = (r: RoomRow) => ((r.room.capture_group as { spots?: number } | undefined)?.spots ?? 1) > 1;
      const spots = rooms.filter(isSpot);
      roomsGrid.replaceChildren(
        ...rooms.filter((r) => !isSpot(r)).map(roomCard),
        selecting ? '' : h('button', { type: 'button', class: 'card add', onclick: nav.newRoom }, h('span', { class: 'plus' }, '+'), '새 방 만들기'),
      );
      spotsBox.replaceChildren(
        ...(spots.length
          ? [h('details', { class: 'spots', open: selecting },
            h('summary', {}, `여러 지점에서 찍은 사진 ${spots.length}개 (합치기 전)`),
            h('p', { class: 'hint' }, '큰 방·ㄷ자 방은 지점마다 따로 만들어져요. 아무 지점의 [모양 확인] → [지점 합치기]로 한 방으로 합치세요.'),
            h('div', { class: 'cards' }, ...spots.map(roomCard)))]
          : []),
      );
      furnGrid.replaceChildren(
        ...furn.map(furnCard),
        selecting ? '' : h('button', { type: 'button', class: 'card add', onclick: nav.addFurniture }, h('span', { class: 'plus' }, '+'), '가구 추가'),
      );
    }
  }

  function jobsBox(data: Job[] | null) {
    {
      // in progress: hide helper jobs (spot alignment) and anything older than a day (stale test jobs)
      const day = Date.now() - 864e5;
      const jobs = (data ?? []).filter(
        (j) => (j.params as { mode?: string })?.mode !== 'spot_align' && Date.parse(j.created_at) > day,
      );
      making.replaceChildren(
        ...(jobs.length
          ? [h('h3', {}, '만드는 중'),
            h('ul', { class: 'jobs' }, ...jobs.map((j) => {
              const what = j.type === 'room_layout' ? `방 · ${(j.params?.name as string) || '360 사진'}` : `가구 3D · ${(j.params?.name as string) || ''}`;
              const st = j.status === 'pending'
                ? (j.type === 'room_layout' ? '대기 중 — 노트북 작업자가 켜져 있어야 해요' : '대기 중 — Colab 작업자가 켜져 있어야 해요')
                : j.status === 'running' ? '처리 중…' : '실패';
              return h('li', { class: `job ${j.status}` }, h('span', {}, `${when(j.created_at)} ${what}`), h('span', { title: j.error ?? '' }, st));
            }))]
          : []),
      );
      if (jobs.some((j) => j.status !== 'error') && !selecting) timer = window.setTimeout(refresh, 4000);
    }
  }
  return { refresh: () => { if (selecting) setSelecting(false); refresh(); } };
}
