// Home "내 공간" (12/21 UX pass): rooms as project cards (like 오늘의집 3D "내 프로젝트" / IKEA Kreativ "my rooms"),
// what is still being made, and my furniture. One obvious next action per card.
import { confirmModal } from './modal';
import { pendingCaptures, SENT_STATUS, type SentCapture } from './sent-captures';
import { supabase, outputUrl, type Job } from '../api/client';
import { deleteRoom, listRooms, type RoomRow } from '../api/rooms';
import { deleteFurniture, listAllLayouts, listFurniture, type FurnitureRow, type LayoutRow } from '../api/layouts';
import type { RoomJson } from '../room/model';
import { footprint } from '../editor/geom';
import { openFurnitureDetail } from '../furniture/detail';
import { h, pager } from './dom';
import { videoTag } from './video';

export interface HomeNav {
  openRoom: (id: string, step: 'shape' | 'place' | 'done', layoutId?: string) => void;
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
function planThumb(r: RoomJson, items: [number, number][][] = []): SVGSVGElement {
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
  for (const fp of items) {
    const q = document.createElementNS(NS, 'path');
    q.setAttribute('d', 'M' + fp.map((p) => `${p[0]} ${p[1]}`).join('L') + 'Z');
    q.setAttribute('class', 'fp');
    q.setAttribute('stroke-width', String(Math.max(w, d) * 0.012));
    svg.append(q);
  }
  return svg;
}

type Sort = 'new' | 'old' | 'name' | 'area';
const SORTS: [Sort, string][] = [['new', '최신순'], ['old', '오래된순'], ['name', '이름순'], ['area', '넓은순']];
// fewer per page on phones (12/23 user: phones would scroll forever)
const phone = () => window.matchMedia('(max-width: 600px)').matches;
const PAGE = { rooms: 8, layouts: 6, furn: 12 };
function pageSizes() {
  const p = phone();
  PAGE.rooms = p ? 4 : 8; PAGE.layouts = p ? 4 : 6; PAGE.furn = p ? 6 : 12;
}

function when(iso: string) {
  return new Date(iso).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function mountHome(root: HTMLElement, nav: HomeNav): { refresh: () => void } {
  const roomsGrid = h('div', { class: 'cards' });
  const roomsPager = h('div', {});
  const spotsBox = h('div', {});
  const layoutsGrid = h('div', { class: 'cards' });
  const layoutsPager = h('div', {});
  const furnPager = h('div', {});
  const page = { rooms: 0, layouts: 0, furn: 0 };
  let spotsOpen = false; // kept across re-renders (12/23 bug: the list folded itself on every poll)
  let sort = (localStorage.getItem('rp.sort') as Sort) || 'new';
  const sortPick = h('select', { 'aria-label': '정렬' }, ...SORTS.map(([v, l]) => h('option', { value: v }, l)));
  sortPick.value = sort;
  sortPick.onchange = () => { sort = sortPick.value as Sort; localStorage.setItem('rp.sort', sort); page.rooms = 0; render(); };
  let lastLayouts: LayoutRow[] = [];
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
    const names = [...picked].map((k) => {
      const id = k.slice(2);
      return k[0] === 'r' ? lastRooms.find((x) => x.id === id)?.name ?? '방' : lastFurn.find((x) => x.id === id)?.name ?? '가구';
    });
    const ok = await confirmModal({
      title: `${picked.size}개를 삭제할까요?`,
      body: `${names.slice(0, 5).join(', ')}${names.length > 5 ? ` 외 ${names.length - 5}개` : ''}. 목록에서 사라져요.`,
      ok: '삭제', danger: true,
    });
    if (!ok) return;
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
    making,
    selBar,
    // finished work first (12/23 user)
    h('div', { class: 'sec-head' }, h('h2', {}, '배치한 방')),
    layoutsGrid, layoutsPager,
    h('div', { class: 'sec-head' }, h('h2', {}, '내 공간'),
      h('div', { class: 'sec-btns' }, sortPick, selBtns[0], h('button', { type: 'button', class: 'btn primary', onclick: nav.newRoom }, '+ 새 방'))),
    roomsGrid, roomsPager,
    spotsBox,
    h('div', { class: 'sec-head' }, h('h2', {}, '내 가구'),
      h('div', { class: 'sec-btns' }, selBtns[1], h('button', { type: 'button', class: 'btn', onclick: nav.addFurniture }, '+ 가구 추가'))),
    furnGrid, furnPager,
    status,
  );

  function roomCard(r: RoomRow) {
    const s = roomSize(r.room);
    const merged = Array.isArray(r.room.merged_from);
    const hasMesh = !!(r.room as { mesh?: { path?: string } }).mesh?.path;
    const vt = videoTag(r.room, hasMesh);
    const badges = [
      merged ? h('span', { class: 'tag' }, '여러 지점 합침') : null,
      hasMesh ? h('span', { class: 'tag ok' }, '3D 메시') : null,
      vt ? h('span', { class: `tag ${vt.cls}`.trim() }, vt.text) : null,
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
        h('dl', { class: 'facts' },
          h('dt', {}, '크기'), h('dd', {}, `${s.w.toFixed(1)} × ${s.d.toFixed(1)} m`),
          h('dt', {}, '넓이'), h('dd', {}, `${s.area.toFixed(1)}㎡`),
          h('dt', {}, '천장'), h('dd', {}, `${r.room.ceiling_height.toFixed(2)} m`),
          h('dt', {}, '만든 날'), h('dd', {}, when(r.created_at))),
        h('div', { class: 'card-tags' }, ...badges),
        h('div', { class: 'card-actions' },
          h('button', { type: 'button', class: 'btn', onclick: () => nav.openRoom(r.id, 'shape') }, '모양 확인'),
          h('button', { type: 'button', class: 'btn primary', onclick: () => nav.openRoom(r.id, 'place') }, '가구 놓기 →'))));
  }

  function layoutCard(l: LayoutRow) {
    const r = lastRooms.find((x) => x.id === l.room_id);
    if (!r) return null;
    const fps = l.scene.items.map((it) => {
      const f = lastFurn.find((x) => x.id === it.furniture_id);
      return f ? footprint(f.dims_m.w, f.dims_m.d, it.position[0], it.position[2], it.rotation_y_deg) : null;
    }).filter((x): x is [number, number][] => !!x);
    const open = () => nav.openRoom(l.room_id, 'done', l.id);
    return h('article', { class: 'card' },
      h('button', { type: 'button', class: 'card-hit', 'aria-label': `${l.name ?? '배치'} 열기`, onclick: open }, planThumb(r.room, fps)),
      h('div', { class: 'card-body' },
        h('div', { class: 'card-title' }, l.name ?? '배치'),
        h('dl', { class: 'facts' },
          h('dt', {}, '방'), h('dd', {}, r.name ?? '이름 없는 방'),
          h('dt', {}, '가구'), h('dd', {}, `${l.scene.items.length}개`),
          h('dt', {}, '저장'), h('dd', {}, when(l.updated_at))),
        h('div', { class: 'card-actions' }, h('button', { type: 'button', class: 'btn', onclick: () => nav.openRoom(l.room_id, 'place', l.id) }, '고치기'),
          h('button', { type: 'button', class: 'btn primary', onclick: open }, '완성 보기 →'))));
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
    return h('button', { type: 'button', class: 'card furn', 'aria-label': `${f.name || CAT[f.category]} 자세히`, onclick: () => openFurnitureDetail(f, () => refresh()) },
      f.thumb_path ? h('img', { src: outputUrl(f.thumb_path), alt: '', loading: 'lazy' }) : h('div', { class: 'card-ph' }),
      h('div', { class: 'card-body' },
        h('div', { class: 'card-title' }, f.name || CAT[f.category]),
        h('div', { class: 'card-meta' }, `${CAT[f.category] ?? ''} · ${Math.round(w * 100)}×${Math.round(d * 100)}×${Math.round(ht * 100)} cm`)));
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      const [rooms, furn, lays, jobsRes, sent] = await Promise.all([
        listRooms(),
        listFurniture(),
        listAllLayouts(),
        supabase().from('jobs').select('id,type,status,params,error,created_at,updated_at').neq('type', 'ping')
          .in('status', ['pending', 'running', 'error']).order('created_at', { ascending: false }).limit(12),
        pendingCaptures(),
      ]);
      lastRooms = rooms;
      lastFurn = furn;
      lastLayouts = lays;
      render();
      jobsBox(jobsRes.data as Job[] | null, sent);
    } catch (e) {
      status.textContent = (e as Error).message;
    }
  }

  function render() {
    updateBar();
    pageSizes();
    const rooms = lastRooms, furn = lastFurn;
    // one capture of several spots = raw material for "지점 합치기": folded away so the list shows rooms
    const isSpot = (r: RoomRow) => ((r.room.capture_group as { spots?: number } | undefined)?.spots ?? 1) > 1;
    const spots = rooms.filter(isSpot);
    const main = rooms.filter((r) => !isSpot(r));
    const area = (r: RoomRow) => roomSize(r.room).area;
    main.sort((a, b) => sort === 'old' ? a.created_at.localeCompare(b.created_at)
      : sort === 'name' ? (a.name ?? '').localeCompare(b.name ?? '', 'ko')
      : sort === 'area' ? area(b) - area(a)
      : b.created_at.localeCompare(a.created_at));
    const slice = <T,>(xs: T[], k: keyof typeof PAGE) => {
      page[k] = Math.min(page[k], Math.max(0, Math.ceil(xs.length / PAGE[k]) - 1));
      return xs.slice(page[k] * PAGE[k], (page[k] + 1) * PAGE[k]);
    };
    const go = (k: keyof typeof PAGE) => (p: number) => { page[k] = p; render(); };
    roomsGrid.replaceChildren(...(main.length ? slice(main, 'rooms').map(roomCard)
      : [h('div', { class: 'empty' }, h('p', {}, '아직 방이 없어요.'), h('button', { type: 'button', class: 'btn primary', onclick: nav.newRoom }, '+ 새 방 만들기'))]));
    roomsPager.replaceChildren(pager(main.length, page.rooms, PAGE.rooms, go('rooms')));
    spotsBox.replaceChildren();
    if (spots.length) {
      const det = h('details', { class: 'spots', open: selecting || spotsOpen },
        h('summary', {}, `여러 지점에서 찍은 사진 ${spots.length}개 (합치기 전)`),
        h('p', { class: 'hint' }, '큰 방·ㄷ자 방은 지점마다 따로 만들어져요. 아무 지점의 [모양 확인] → [지점 합치기]로 한 방으로 합치세요.'),
        h('div', { class: 'cards' }, ...spots.map(roomCard)));
      det.addEventListener('toggle', () => { if (!selecting) spotsOpen = det.open; });
      spotsBox.append(det);
    }
    const lays = lastLayouts.filter((l) => main.some((r) => r.id === l.room_id) || spots.some((r) => r.id === l.room_id));
    layoutsGrid.replaceChildren(...(lays.length ? slice(lays, 'layouts').map(layoutCard).filter((x): x is HTMLElement => !!x)
      : [h('div', { class: 'empty' }, h('p', {}, '저장한 배치가 아직 없어요.'), h('p', { class: 'hint' }, '방의 [가구 놓기]에서 가구를 놓고 [저장]하면 여기 모여요.'))]));
    layoutsPager.replaceChildren(pager(lays.length, page.layouts, PAGE.layouts, go('layouts')));
    furnGrid.replaceChildren(...(furn.length ? slice(furn, 'furn').map(furnCard)
      : [h('div', { class: 'empty' }, h('p', {}, '아직 가구가 없어요.'), h('button', { type: 'button', class: 'btn primary', onclick: nav.addFurniture }, '+ 가구 추가'))]));
    furnPager.replaceChildren(pager(furn.length, page.furn, PAGE.furn, go('furn')));
  }

  function jobsBox(data: Job[] | null, sent: SentCapture[]) {
    {
      // in progress: hide helper jobs (spot alignment) and anything older than a day (stale test jobs)
      const day = Date.now() - 864e5;
      const jobs = (data ?? []).filter(
        (j) => !['spot_align', 'transfer'].includes((j.params as { mode?: string })?.mode ?? '') && Date.parse(j.created_at) > day,
      );
      making.replaceChildren(
        ...(jobs.length || sent.length
          ? [h('h3', {}, '만드는 중'),
            h('ul', { class: 'jobs' },
              ...sent.map((c) => h('li', { class: 'job pending' }, h('span', {}, `${when(new Date(c.at).toISOString())} 집 PC로 보냄 · ${c.label}`), h('span', {}, SENT_STATUS))),
              ...jobs.map((j) => {
              const what = j.type === 'room_layout' ? `방 · ${(j.params?.name as string) || '360 사진'}` : `가구 3D · ${(j.params?.name as string) || ''}`;
              const st = j.status === 'pending'
                ? (j.type === 'room_layout' ? '대기 중 — 집 PC 작업자가 켜져 있어야 해요' : '대기 중 — Colab 작업자가 켜져 있어야 해요')
                : j.status === 'running' ? '처리 중…' : '실패';
              return h('li', { class: `job ${j.status}` }, h('span', {}, `${when(j.created_at)} ${what}`), h('span', { title: j.error ?? '' }, st));
            }))]
          : []),
      );
      if ((sent.length || jobs.some((j) => j.status !== 'error')) && !selecting) timer = window.setTimeout(refresh, 4000);
    }
  }
  return { refresh: () => { if (selecting) setSelecting(false); refresh(); } };
}
