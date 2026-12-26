// T09 layout editor (M5): place furniture GLBs in a room, drag on the floor, rotate about y, collision +
// aisle (<0.9 m) warnings, save layouts.scene. Render on demand (weak tablet GPU).
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { h, pager } from '../shared/dom';
import { createViewer } from '../shared/viewer';
import { outputUrl } from '../api/client';
import { getRoom, listRooms, saveRoom, type RoomRow } from '../api/rooms';
import { confirmModal } from '../shared/modal';
import { listFurniture, listLayouts, saveLayout, type FurnitureRow, type LayoutRow, type Scene } from '../api/layouts';
import { wallEnds, wallLength } from '../room/model';
import { downloadModelPng, exportGLB, safeName } from './export';
import { buildShell, disposeGroup, loadPanoViews, onePerRect, panoRefs, roomCenter, setShellFade, type PanoView } from '../room/shell';
import { CATEGORIES } from '../shared/furniture-defaults';
import { groundModel } from '../furniture/ground';
import { meshHint } from '../shared/video';
import { AISLE_MIN, checkLayout, footprint, pointInPolygon, type Warning } from './geom';

const GRID = 0.05;
const COLORS = { normal: 0x8e8e93, selected: 0x0a84ff, aisle: 0xffd60a, bad: 0xff453a };

interface Placed {
  key: string;
  f: FurnitureRow;
  x: number;
  z: number;
  deg: number;
  group: THREE.Group; // position/rotation; holds model + hit box
  outline: THREE.LineLoop;
}

const catLabel = (c: string) => CATEGORIES.find((x) => x.id === c)?.label ?? c;
const snap = (v: number) => Math.round(v / GRID) * GRID;
const normDeg = (d: number) => ((Math.round(d) % 360) + 360) % 360;

export interface LayoutHooks {
  onAddFurniture?: () => void;
  /** step 3: finished view of this layout / back to editing (12/23 user) */
  onDone?: (roomId: string, layoutId: string) => void;
  onEdit?: (roomId: string, layoutId: string | null) => void;
}

export function mountLayoutEditor(root: HTMLElement, toolsSlot?: HTMLElement, hooks: LayoutHooks = {}): { refresh: () => void; open: (id: string, layoutId?: string, viewOnly?: boolean) => void; isDirty: () => boolean; hasSaved: () => boolean; discard: () => void } {
  let rooms: RoomRow[] = [];
  let furniture: FurnitureRow[] = [];
  let layouts: LayoutRow[] = [];
  let room: RoomRow | null = null;
  let layout: LayoutRow | null = null;
  let placed: Placed[] = [];
  let selected: Placed | null = null;
  let warnings: Warning[] = [];
  let dirty = false;
  let seq = 0;

  // ---------- DOM ----------
  const roomPick = h('select', { style: 'display:none' }); // room choice lives on the home screen now
  const layoutPick = h('select', { 'aria-label': '배치안' });
  const nameInput = h('input', { type: 'text', placeholder: '배치 이름', style: 'width:120px' });
  const saveBtn = h('button', { type: 'button', class: 'btn primary' }, '저장');
  const topBtn = h('button', { type: 'button', class: 'btn' }, '위에서 보기');
  let panoViews: PanoView[] | null = null;
  // 12/22 user: the photo looks right from inside but smeared from outside (one photo projected on a box) ->
  // outside starts plain; the inside view always shows the photo
  let panoOn = false;
  const panoBtn = h('button', { type: 'button', class: 'btn', style: 'display:none' }, '바깥에도 사진 입히기');
  const insideBtn = h('button', { type: 'button', class: 'btn', style: 'display:none' }, '방 안에서 보기');
  // 12/24 room mesh (room.mesh, recon --upload-mesh): walking uses the mesh, the existing furniture can be hidden
  const oldBtn = h('button', { type: 'button', class: 'btn', style: 'display:none' }, '기존 가구 보이기');
  // 12/24 3DGS option (room.splat, scripts/splat_upload.py): photo-like view of the room as shot, in walk mode
  const gsBtn = h('button', { type: 'button', class: 'btn', style: 'display:none' }, '3DGS로 보기');
  const status = h('div', { class: 'status' });
  const exportMenu = h('details', { class: 'menu' }, h('summary', { class: 'btn' }, '내보내기'),
    h('div', { class: 'menu-list' },
      h('button', { type: 'button', 'data-x': 'room' }, '방만', h('small', {}, '바닥·벽·문 (GLB)')),
      h('button', { type: 'button', 'data-x': 'furn' }, '가구만', h('small', {}, '놓인 가구, 배치 그대로 (GLB)')),
      h('button', { type: 'button', 'data-x': 'all' }, '방 + 가구 배치', h('small', {}, '전체 한 파일 (GLB)')),
      h('p', { class: 'hint' }, '가구 하나만: 오른쪽 목록의 [내려받기]. GLB는 블렌더, Windows 3D 뷰어 등에서 열려요.')));
  const view = h('div', { class: 'layout3d' });
  const selBox = h('div', { class: 'height-box sel-box' }); // fixed height (12/26 user: the panel must not jump)
  const warnBox = h('div', { class: 'warn-box' });
  // 12/26 user: while placing, show what is in the room (grouped, tap = select) in a fixed-height box
  const placedBox = h('div', { class: 'placed-box edit-only' });
  const placedHead = h('h3', { class: 'edit-only' }, '방에 놓은 가구');
  const catalog = h('div', { class: 'catalog' });
  const catPager = h('div', {});
  let catPage = 0;
  const CAT_PAGE = 6;
  const addBtn = h('button', { type: 'button', class: 'btn small', onclick: () => hooks.onAddFurniture?.() }, '+ 새 가구');
  const facts = h('div', { class: 'room-facts' });
  // step 3 (finished view): what is in the room, no editing tools
  let viewing = false;
  const doneTitle = h('h2', { class: 'view-only done-title' });
  const doneList = h('ul', { class: 'done-list view-only' });
  const doneBtn = h('button', { type: 'button', class: 'btn primary next edit-only' }, '완성 보기 →');
  const editBtn = h('button', { type: 'button', class: 'btn view-only' }, '← 가구 배치 고치기');
  const panel = h('div', { class: 'room-panel' }, doneTitle, facts,
    h('h3', { class: 'view-only' }, '놓인 가구'), doneList, placedHead, placedBox, warnBox,
    h('div', { class: 'panel-head edit-only' }, h('h3', {}, '내 가구'), addBtn),
    h('p', { class: 'hint edit-only' }, '누르면 방 가운데에 놓여요. 끌어서 옮기고, 고른 가구는 위에서 돌리거나 방에서 치울 수 있어요. 가구 이름·크기 고치기와 삭제는 첫 화면 [내 가구]에서.'),
    h('div', { class: 'edit-only' }, catalog, catPager), toolsSlot ?? '');
  selBox.classList.add('edit-only');
  nameInput.classList.add('edit-only');
  saveBtn.classList.add('edit-only');
  root.classList.add('room-root');
  root.append(
    h('div', { class: 'actions toolbar' }, roomPick, h('span', { class: 'lbl' }, '배치안'), layoutPick, nameInput, saveBtn, editBtn, h('span', { class: 'grow' }), topBtn, panoBtn, insideBtn, oldBtn, gsBtn, exportMenu, doneBtn),
    status,
    h('div', { class: 'room-edit layout-edit' }, view, h('div', { class: 'side' }, selBox, panel)),
  );

  // ---------- Three ----------
  const { renderer, scene, camera } = createViewer(view);
  const render = () => renderer.render(scene, camera);
  new ResizeObserver(() => requestAnimationFrame(render)).observe(view);
  const sun = new THREE.DirectionalLight(0xffffff, 1.2);
  sun.position.set(3, 6, 4);
  scene.add(sun);
  const itemsRoot = new THREE.Group();
  scene.add(itemsRoot);
  const labels = new THREE.Group(); // wall lengths on the floor (outside view only)
  scene.add(labels);
  let shell: THREE.Group | null = null;

  const raycaster = new THREE.Raycaster();
  const floorPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  const ndc = new THREE.Vector2();
  function ray(e: PointerEvent) {
    const r = renderer.domElement.getBoundingClientRect();
    ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    raycaster.setFromCamera(ndc, camera);
  }
  function floorPoint(e: PointerEvent): THREE.Vector3 | null {
    ray(e);
    return raycaster.ray.intersectPlane(floorPlane, new THREE.Vector3());
  }

  // our pointerdown must run BEFORE OrbitControls' (registered first) so a furniture drag disables orbiting
  let drag: { p: Placed; dx: number; dz: number; id: number } | null = null;
  let down: { x: number; y: number; hit: boolean } | null = null;
  renderer.domElement.addEventListener('pointerdown', (e) => {
    if (drag) return; // second finger during a drag: ignore
    if (viewing) { down = { x: e.clientX, y: e.clientY, hit: false }; return; } // view only: orbit / walk taps
    ray(e);
    const hits = raycaster.intersectObjects(placed.map((p) => p.group.getObjectByName('hit')!), false);
    const p = hits.length ? placed.find((q) => q.group.getObjectByName('hit') === hits[0].object) ?? null : null;
    down = { x: e.clientX, y: e.clientY, hit: !!p };
    if (!p) return;
    const fp = floorPoint(e);
    select(p);
    controls.enabled = false;
    drag = { p, dx: fp ? p.x - fp.x : 0, dz: fp ? p.z - fp.z : 0, id: e.pointerId };
    renderer.domElement.setPointerCapture(e.pointerId);
  });
  renderer.domElement.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const fp = floorPoint(e);
    if (!fp) return;
    const p = drag.p;
    p.x = snap(fp.x + drag.dx);
    p.z = snap(fp.z + drag.dz);
    p.group.position.set(p.x, 0, p.z);
    dirty = true;
    recheck();
  });
  const up = (e: PointerEvent) => {
    if (drag && e.pointerId === drag.id) {
      placeShadows([drag.p]);
      drag = null;
      controls.enabled = true;
      renderSide();
    } else if (down && !down.hit && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 8) {
      if (inside) walkTo(floorPoint(e)); // walk mode: tap the floor to go there
      else if (selected) select(null); // plain tap on empty space
    }
    down = null;
  };
  renderer.domElement.addEventListener('pointerup', up);
  renderer.domElement.addEventListener('pointercancel', up);

  const controls = new OrbitControls(camera, renderer.domElement);
  if (import.meta.env.DEV) (window as unknown as { __view: unknown }).__view = { camera, controls, scene, render: () => renderer.render(scene, camera), state: () => ({ placed: placed.length, selected: !!selected, dirty, inside, gsOn, mesh: !!meshGroup, loop: gsOn, room: room?.id ?? null, layout: layout?.id ?? null, warnings: warnings.length, sceneObjects: scene.children.length }) }; // dev-only probes
  controls.maxPolarAngle = Math.PI / 2 - 0.05; // stay above the floor
  controls.addEventListener('change', render);

  // inside view: stand at the capture point and look around (the pano looks undistorted from there)
  let inside = false;
  function setInside(on: boolean) {
    inside = on;
    insideBtn.textContent = on ? '밖에서 보기' : '방 안에서 보기';
    camera.fov = on ? 75 : 50;
    camera.updateProjectionMatrix();
    controls.maxPolarAngle = on ? Math.PI - 0.05 : Math.PI / 2 - 0.05;
    controls.enableZoom = !on;
    controls.enablePan = !on;
    labels.visible = !on;
    if (!on && gsOn) setGs(false);
    queueMicrotask(() => { placeShadows(); render(); });
    markers.visible = on && !meshGroup && !gsOn;
    if (meshGroup) meshGroup.visible = on && !gsOn;
    // 12/25 user: always shown inside, greyed out with the reason when this room has no mesh / 3DGS (tap = why)
    oldBtn.style.display = on && !gsOn ? '' : 'none';
    gsBtn.style.display = on ? '' : 'none';
    setOff(oldBtn, !meshGroup);
    gsLabel();
    if (on && gsOn) status.textContent = '3DGS 보기: 찍은 그대로의 방이에요 (원래 가구도 함께 보여요). 바닥 누르기나 W·A·S·D로 걷고 E·Q로 위아래. 영상 찍은 높이에서 가장 선명해요.';
    else if (on) status.textContent = meshGroup
      ? '바닥을 누르거나 W·A·S·D(방향키)로 걸어요. E·Q로 위아래, Shift는 빠르게. [기존 가구 보이기]로 원래 있던 가구를 켜고 끌 수 있어요.'
      : '바닥을 누르거나 W·A·S·D(방향키)로 걸어요. E·Q로 위아래. 파란 동그라미 = 사진 찍은 자리 (사진이 가장 정확한 곳).';
    else if (status.textContent?.startsWith('바닥을 누르')) status.textContent = '';
  }

  // ---------- room mesh (12/24): structure_* = empty room with photo textures, contents = existing furniture ----------
  let meshGroup: THREE.Group | null = null;
  let meshFor: string | null = null;
  let showOld = false;
  const meshPath = (r: RoomRow | null) => ((r?.room as { mesh?: { path?: string } } | undefined)?.mesh?.path) ?? null;
  function disposeMesh() {
    if (!meshGroup) return;
    scene.remove(meshGroup);
    disposeGroup(meshGroup);
    meshGroup = null;
    meshFor = null;
  }
  async function loadMesh(r: RoomRow): Promise<void> {
    const path = meshPath(r);
    if (!path || meshFor === r.id) return;
    // same path every time the mesh is made again: the made stamp in the URL keeps a browser from showing its old copy
    const made = (r.room as { mesh?: { made?: string } }).mesh?.made;
    const g = (await new GLTFLoader().loadAsync(outputUrl(path) + (made ? `?v=${encodeURIComponent(made)}` : ''))).scene;
    if (room !== r) { disposeGroup(g); return; }
    // photo textures / vertex colours as they are: unlit (no shading on top of the photographed light)
    g.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh) return;
      const old = m.material as THREE.MeshStandardMaterial;
      m.material = new THREE.MeshBasicMaterial({ map: old.map ?? null, vertexColors: !!m.geometry.getAttribute('color'), side: THREE.DoubleSide });
      old.dispose();
      if (o.name.startsWith('contents')) o.visible = showOld;
    });
    disposeMesh();
    meshGroup = g;
    meshFor = r.id;
    g.visible = inside;
    scene.add(g);
    insideBtn.style.display = '';
    if (inside) setInside(true);
    rebuildShell();
  }
  // ---------- 3DGS (Spark, loaded only when asked: the library and the file are big) ----------
  type SplatInfo = { path: string; mb?: number; splats?: number; matrix: number[][]; view_height_m?: number | null };
  const splatInfo = (r: RoomRow | null) => ((r?.room as { splat?: SplatInfo } | undefined)?.splat) ?? null;
  let gsOn = false;
  let bgSaved: THREE.Color | THREE.Texture | null = null;
  let gsObj: THREE.Object3D | null = null;
  let gsSpark: THREE.Object3D | null = null;
  let gsFor: string | null = null;
  function disposeGs() {
    if (gsOn) setGs(false);
    for (const o of [gsObj, gsSpark]) if (o) { scene.remove(o); (o as unknown as { dispose?: () => void }).dispose?.(); }
    gsObj = gsSpark = null;
    gsFor = null;
  }
  // dev server only: ?splat=/file.ply (web/public) loads a PLY straight into Spark with room.splat's matrix,
  // to tell SOG compression apart from the viewer (12/24 'looks foggy')
  const devPly = import.meta.env.DEV ? new URLSearchParams(location.search).get('splat') : null;
  async function loadGs(r: RoomRow): Promise<boolean> {
    const info = splatInfo(r);
    if (!info) return false;
    if (gsFor === r.id && gsObj) return true;
    status.textContent = `3DGS 불러오는 중… (${info.mb ?? '?'} MB${info.splats ? `, 점 ${Math.round(info.splats / 1000)}천 개` : ''})`;
    const { SparkRenderer, SplatMesh } = await import('@sparkjsdev/spark');
    if (!gsSpark) { gsSpark = new SparkRenderer({ renderer }); scene.add(gsSpark); }
    // unbundled SOG (meta.json + webp, scripts/splat_upload.py: the outputs bucket refuses zips). Spark opens
    // only the bundled form -> fetch the files and zip them here (stored, no compression), then hand over bytes.
    let mesh: InstanceType<typeof SplatMesh>;
    if (devPly) {
      mesh = new SplatMesh({ url: devPly });
      status.textContent = `시험: ${devPly} 를 그대로 불러오는 중…`;
    } else if (info.path.endsWith('.json')) {
      const { zipSync } = await import('fflate');
      const base = outputUrl(info.path).replace(/meta\.json$/, '');
      const metaBytes = new Uint8Array(await (await fetch(outputUrl(info.path))).arrayBuffer());
      const meta = JSON.parse(new TextDecoder().decode(metaBytes)) as Record<string, { files?: string[] }>;
      const names = [...new Set(Object.values(meta).flatMap((v) => (v && typeof v === 'object' && Array.isArray(v.files) ? v.files : [])))];
      const files: Record<string, [Uint8Array, { level: 0 }]> = { 'meta.json': [metaBytes, { level: 0 }] };
      await Promise.all(names.map(async (n) => {
        const r = await fetch(base + n);
        if (!r.ok) throw new Error(`${n}: ${r.status}`);
        files[n] = [new Uint8Array(await r.arrayBuffer()), { level: 0 }];
      }));
      mesh = new SplatMesh({ fileBytes: zipSync(files), fileType: 'pcsogszip' as never, fileName: 'room.sog' });
    } else if (info.path.endsWith('.spz')) {
      mesh = new SplatMesh({ url: outputUrl(info.path) }); // Spark's own format (12/24: SOG came out blurred/warped)
    } else {
      mesh = new SplatMesh({ url: outputUrl(info.path), fileType: 'pcsogszip' as never });
    }
    await mesh.initialized;
    if (room !== r) { mesh.dispose(); return false; }
    // splats stay in SfM units: the matrix from splat_crop.py puts them in the room plan (room.mesh frame)
    const m = new THREE.Matrix4();
    const M = info.matrix;
    m.set(M[0][0], M[0][1], M[0][2], M[0][3], M[1][0], M[1][1], M[1][2], M[1][3], M[2][0], M[2][1], M[2][2], M[2][3], 0, 0, 0, 1);
    // as position / rotation / scale, not a raw matrix: Spark sizes each splat from the object's scale (12/24:
    // with the raw matrix the 0.47 SfM->metre scale was missing there -> every splat ~2x too big, very foggy)
    m.decompose(mesh.position, mesh.quaternion, mesh.scale);
    mesh.updateMatrixWorld(true);
    if (gsObj) { scene.remove(gsObj); (gsObj as unknown as { dispose?: () => void }).dispose?.(); }
    gsObj = mesh;
    gsFor = r.id;
    scene.add(mesh);
    return true;
  }
  let walkY: number | null = null;
  function setGs(on: boolean) {
    gsOn = on;
    // 3DGS is sharp only near the video path (12/24: CEO video held at ~2.2 m, foggy at 1.4 m) -> walk at
    // the video height while splats show, back to the spot height after
    const vh = splatInfo(room)?.view_height_m;
    if (inside && vh) {
      const look = controls.target.clone().sub(camera.position);
      if (on) { walkY ??= camera.position.y; camera.position.y = vh; }
      else if (walkY !== null) { camera.position.y = walkY; walkY = null; }
      controls.target.copy(camera.position).add(look);
      controls.update();
    }
    gsBtn.textContent = on ? '메시로 보기' : '3DGS로 보기';
    if (!on) gsLabel(); // no 3DGS yet: '3DGS 만들기' or its progress
    // out of the scene, not just invisible: Spark kept drawing a hidden SplatMesh (12/25 test: [메시로 보기] still
    // showed the splats)
    // the SparkRenderer too: it keeps drawing its last accumulated splats until its next update
    for (const o of [gsObj, gsSpark]) if (o) { o.visible = on; if (on) scene.add(o); else scene.remove(o); }
    // splats are fine detail: full device resolution while they show (the viewer caps it at 1.5 for weak tablets)
    renderer.setPixelRatio(on ? Math.min(window.devicePixelRatio, 2) : Math.min(window.devicePixelRatio, 1.5));
    renderer.setSize(view.clientWidth, view.clientHeight, false);
    // the floor grid would show through the splats; holes (cut or never seen) show the background -> light grey
    scene.traverse((o) => { if (o instanceof THREE.GridHelper) o.visible = !on; });
    if (on) { bgSaved ??= scene.background; scene.background = new THREE.Color(0xd9dde2); }
    else if (bgSaved) { scene.background = bgSaved; bgSaved = null; }
    // splats are sorted every frame: run a loop while they are shown, back to on-demand rendering after
    // (skipped while the page is hidden: home screen etc.)
    renderer.setAnimationLoop(on ? () => { if (root.offsetParent !== null) render(); } : null);
    if (inside) { setInside(true); rebuildShell(); }
    render();
  }
  function setOff(b: HTMLButtonElement, off: boolean) {
    b.classList.toggle('off', off);
    b.setAttribute('aria-disabled', String(off));
  }
  // ---------- 12/26 (user): [3DGS 만들기] for rooms whose mesh came from the video flow ----------
  // room.splat_request {status requested|processing|done|error, stage, error} is set here and run by 집 PC's
  // video worker (scripts/splat_make.py); this page polls the room until room.splat appears.
  type SplatReq = { status: string; stage?: string; error?: string };
  const splatReq = (r: RoomRow | null) => ((r?.room as { splat_request?: SplatReq } | undefined)?.splat_request) ?? null;
  const canMakeSplat = (r: RoomRow | null) => !!(r?.room as { mesh?: { tag?: string } } | undefined)?.mesh?.tag?.startsWith('v_');
  const splatBusy = (r: RoomRow | null) => ['requested', 'processing'].includes(splatReq(r)?.status ?? '');
  let splatTimer = 0;
  function gsLabel() {
    if (gsOn) return;
    const has = !!splatInfo(room);
    const busy = splatBusy(room);
    gsBtn.textContent = has ? '3DGS로 보기' : busy ? `3DGS ${splatReq(room)?.status === 'requested' ? '요청됨' : '만드는 중'}…` : canMakeSplat(room) ? '3DGS 만들기' : '3DGS로 보기';
    setOff(gsBtn, !has && (busy || !canMakeSplat(room)));
  }
  function pollSplat() {
    clearTimeout(splatTimer);
    if (!room || !splatBusy(room)) return;
    const id = room.id;
    splatTimer = window.setTimeout(async () => {
      const fresh = await getRoom(id).catch(() => null);
      if (!fresh || room?.id !== id) return;
      room = { ...room, room: fresh.room };
      const req = splatReq(room);
      if (splatInfo(room)) status.textContent = '3DGS가 완성됐어요. [3DGS로 보기]를 눌러 보세요.';
      else if (req?.status === 'error') status.textContent = `3DGS 만들기 실패: ${req.error ?? '이유 모름'}. [3DGS 만들기]로 다시 시도할 수 있어요.`;
      else if (inside) status.textContent = `집 PC에서 3DGS를 만드는 중이에요: ${req?.stage ?? '대기'} (모두 약 15분).`;
      gsLabel();
      pollSplat();
    }, 10_000);
  }
  async function requestSplat() {
    if (!room) return;
    const ok = await confirmModal({
      title: '이 방의 3DGS를 만들까요?',
      body: '집 PC가 약 15분 동안 사진 같은 3D 보기(3DGS)를 만들어요. 그동안 다른 방·가구 작업은 기다려요. 방 하나에 약 30 MB를 써요 (무료 저장 공간 1 GB). 이 화면을 닫아도 집 PC에서 계속 만들어요.',
      ok: '만들기',
    });
    if (!ok || !room) return;
    try {
      const fresh = (await getRoom(room.id)) ?? room;
      const next = { ...fresh.room, splat_request: { status: 'requested', at: new Date().toISOString() } } as RoomRow['room'];
      const saved = await saveRoom(room.id, next);
      room = { ...room, room: saved.room };
      status.textContent = '3DGS를 요청했어요. 집 PC 영상 작업자가 곧 시작해요 (모두 약 15분).';
      gsLabel();
      pollSplat();
    } catch (e) {
      status.textContent = (e as Error).message;
    }
  }

  gsBtn.onclick = async () => {
    if (!room) return;
    if (!splatInfo(room)) {
      if (splatBusy(room)) { status.textContent = `집 PC에서 3DGS를 만드는 중이에요: ${splatReq(room)?.stage ?? '대기'} (모두 약 15분).`; return; }
      if (canMakeSplat(room)) { await requestSplat(); return; }
    }
    if (gsBtn.classList.contains('off')) { status.textContent = meshHint(room.room, 'gs'); return; }
    if (gsOn) return setGs(false);
    gsBtn.disabled = true;
    try {
      if (await loadGs(room)) setGs(true);
    } catch (e) {
      status.textContent = `3DGS를 불러오지 못했어요: ${(e as Error)?.message ?? String(e)}`;
      console.error('3DGS', e);
    } finally {
      gsBtn.disabled = false;
    }
  };

  oldBtn.onclick = () => {
    if (oldBtn.classList.contains('off')) {
      status.textContent = room && meshPath(room) ? '3D 메시를 불러오는 중이에요…' : meshHint(room?.room, 'mesh');
      return;
    }
    showOld = !showOld;
    oldBtn.textContent = showOld ? '기존 가구 숨기기' : '기존 가구 보이기';
    meshGroup?.traverse((o) => { if (o.name.startsWith('contents')) o.visible = showOld; });
    render();
  };

  // ---------- walk mode (12/22 user, option A: tap the floor to move, like 3D tours) ----------
  // The photo is only right at its capture point: away from it the walls fade to plain colour; the nearest
  // spot's photo is used. Spot markers on the floor jump back to an exact capture point.
  const markers = new THREE.Group();
  markers.visible = false;
  scene.add(markers);
  function spotList(): { cam: [number, number, number]; fwd: [number, number] }[] {
    if (!room) return [];
    const spots = panoRefs(room.room);
    return spots.length ? spots : [{ cam: room.room.texture?.camera_position ?? [0, 1.5, 0], fwd: room.room.texture?.pano_forward ?? [0, -1] }];
  }
  function buildMarkers() {
    markers.children.forEach((o) => { (o as THREE.Mesh).geometry.dispose(); ((o as THREE.Mesh).material as THREE.Material).dispose(); });
    markers.clear();
    for (const s of spotList()) {
      const ring = new THREE.Mesh(new THREE.RingGeometry(0.16, 0.22, 40), new THREE.MeshBasicMaterial({ color: 0x0a84ff, side: THREE.DoubleSide, transparent: true, opacity: 0.9, depthWrite: false }));
      ring.rotation.x = -Math.PI / 2;
      ring.position.set(s.cam[0], 0.01, s.cam[2]);
      markers.add(ring);
    }
  }
  let walkAnim = 0;
  function walkFade() {
    if (!shell || !inside || meshGroup) return;
    const spots = spotList();
    const d = spots[spotIdx] ? Math.hypot(camera.position.x - spots[spotIdx].cam[0], camera.position.z - spots[spotIdx].cam[2]) : 0;
    const t = Math.min(1, Math.max(0, (d - 0.3) / 1.2)); // full photo within 0.3 m, plain from 1.5 m
    setShellFade(shell, t * t * (3 - 2 * t) * 0.85);
  }
  function walkTo(p: THREE.Vector3 | null) {
    if (!p || !room) return;
    const spots = spotList();
    // near a marker: snap onto the capture point (photo exact again)
    const near = spots.findIndex((s) => Math.hypot(s.cam[0] - p.x, s.cam[2] - p.z) < 0.4);
    if (near >= 0) { p.x = spots[near].cam[0]; p.z = spots[near].cam[2]; }
    const poly = room.room.floor_polygon;
    if (!pointInPolygon([p.x, p.z], poly)) {
      // tapped the floor behind a wall (the ray ignores walls): walk up to the wall instead, 0.6 m short
      const c = camera.position;
      let lo = 0, hi = 1;
      for (let i = 0; i < 20; i++) { const m = (lo + hi) / 2; if (pointInPolygon([c.x + (p.x - c.x) * m, c.z + (p.z - c.z) * m], poly)) lo = m; else hi = m; }
      const len = Math.hypot(p.x - c.x, p.z - c.z) * lo;
      const k = len > 0.6 ? (len - 0.6) / len * lo : 0;
      if (k <= 0) return;
      p.set(c.x + (p.x - c.x) * k, 0, c.z + (p.z - c.z) * k);
    }
    const from = camera.position.clone();
    const to = new THREE.Vector3(p.x, from.y, p.z);
    const look = controls.target.clone().sub(from);
    const t0 = performance.now(), dur = Math.min(900, 250 + from.distanceTo(to) * 250);
    // nearest spot's photo for the place we walk to
    let ni = 0, nd = Infinity;
    spots.forEach((s, i) => { const d = Math.hypot(s.cam[0] - p.x, s.cam[2] - p.z); if (d < nd) { nd = d; ni = i; } });
    if (ni !== spotIdx) { spotIdx = ni; if (!meshGroup) rebuildShell(); }
    cancelAnimationFrame(walkAnim);
    const step = () => {
      const k = Math.min(1, (performance.now() - t0) / dur);
      const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      camera.position.lerpVectors(from, to, e);
      controls.target.copy(camera.position).add(look);
      controls.update();
      walkFade();
      render();
      if (k < 1) walkAnim = requestAnimationFrame(step);
    };
    step();
  }
  // with several spots (merged room) the button walks through them: outside -> spot 1 -> ... -> spot N -> outside
  let spotIdx = -1;
  insideBtn.onclick = () => {
    if (!room) return;
    const spots = panoRefs(room.room);
    const views = spots.length ? spots : [{ cam: room.room.texture?.camera_position ?? [0, 1.5, 0], fwd: room.room.texture?.pano_forward ?? [0, -1] }];
    spotIdx = inside ? spotIdx + 1 : 0;
    if (spotIdx >= views.length) {
      spotIdx = -1;
      return frameRoom();
    }
    const { cam: c, fwd: f } = views[spotIdx];
    setInside(true);
    insideBtn.textContent = spotIdx < views.length - 1 ? `다음 지점 (${spotIdx + 1}/${views.length})` : views.length > 1 ? `밖에서 보기 (${spotIdx + 1}/${views.length})` : '밖에서 보기';
    camera.position.set(c[0], c[1], c[2]);
    // face the room centre (spots are often shot from corners: the camera's forward may face a wall)
    const rc = roomCenter(room.room);
    let lx = rc.cx - c[0], lz = rc.cz - c[2];
    const ll = Math.hypot(lx, lz);
    if (ll < 0.3) { lx = f[0]; lz = f[1]; } else { lx /= ll; lz /= ll; }
    controls.target.set(c[0] + lx * 0.05, c[1], c[2] + lz * 0.05);
    controls.update();
    rebuildShell();
  };

  function frameRoom(top = false) {
    if (!room) return;
    if (inside) {
      setInside(false);
      spotIdx = -1;
      rebuildShell(); // outside view: plain unless the user asked for the photo
    }
    const { cx, cz, size } = roomCenter(room.room);
    controls.target.set(cx, 0, cz);
    if (top) camera.position.set(cx, size * 1.9, cz + 0.01);
    else camera.position.set(cx + size * 0.2, size * 1.25, cz + size * 1.15);
    controls.update();
    render();
  }
  topBtn.onclick = () => frameRoom(true);

  // ---------- keyboard walk (12/25 user): WASD / arrows move along the view, E Q / PageUp PageDown up and down,
  // Shift faster. Only in the inside view, not while typing; stays inside the room and between floor and ceiling.
  const keys = new Set<string>();
  const KEYMAP: Record<string, string> = {
    KeyW: 'f', ArrowUp: 'f', KeyS: 'b', ArrowDown: 'b', KeyA: 'l', ArrowLeft: 'l', KeyD: 'r', ArrowRight: 'r',
    KeyE: 'u', PageUp: 'u', KeyQ: 'd', PageDown: 'd',
  };
  let keyAnim = 0, keyLast = 0, fast = false;
  const typing = (t: EventTarget | null) => t instanceof HTMLElement && (t.isContentEditable || /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName));
  function keyStep(now: number) {
    const dt = Math.min(0.05, (now - keyLast) / 1000);
    keyLast = now;
    if (!inside || !room || !keys.size) { keyAnim = 0; return; }
    const v = fast ? 2.4 : 1.2; // m/s
    const fwd = controls.target.clone().sub(camera.position);
    fwd.y = 0;
    if (fwd.lengthSq() < 1e-8) fwd.set(0, 0, -1);
    fwd.normalize();
    const right = new THREE.Vector3(-fwd.z, 0, fwd.x);
    const mv = new THREE.Vector3();
    if (keys.has('f')) mv.add(fwd);
    if (keys.has('b')) mv.sub(fwd);
    if (keys.has('r')) mv.add(right);
    if (keys.has('l')) mv.sub(right);
    if (mv.lengthSq() > 0) mv.normalize().multiplyScalar(v * dt);
    mv.y = ((keys.has('u') ? 1 : 0) - (keys.has('d') ? 1 : 0)) * v * 0.6 * dt;
    const p = camera.position.clone().add(mv);
    const poly = room.room.floor_polygon;
    // stay 0.25 m off the walls (12/25 test: walking into a corner ended on the wall line); slide along walls by
    // keeping the axis that stays clear
    const clear = (x: number, z: number) => {
      if (!pointInPolygon([x, z], poly)) return false;
      for (let i = 0; i < poly.length; i++) {
        const [ax, az] = poly[i], [bx, bz] = poly[(i + 1) % poly.length];
        const dx = bx - ax, dz = bz - az;
        const t = Math.min(1, Math.max(0, ((x - ax) * dx + (z - az) * dz) / Math.max(dx * dx + dz * dz, 1e-12)));
        if (Math.hypot(x - ax - t * dx, z - az - t * dz) < 0.25) return false;
      }
      return true;
    };
    const was = clear(camera.position.x, camera.position.z);
    if (was && !clear(p.x, p.z)) {
      if (clear(p.x, camera.position.z)) p.z = camera.position.z;
      else if (clear(camera.position.x, p.z)) p.x = camera.position.x;
      else { p.x = camera.position.x; p.z = camera.position.z; }
    } else if (!was && !pointInPolygon([p.x, p.z], poly)) { p.x = camera.position.x; p.z = camera.position.z; }
    p.y = Math.min(Math.max(p.y, 0.3), room.room.ceiling_height - 0.1);
    const d = p.clone().sub(camera.position);
    camera.position.add(d);
    controls.target.add(d);
    controls.update();
    walkFade();
    render();
    keyAnim = requestAnimationFrame(keyStep);
  }
  window.addEventListener('keydown', (e) => {
    const k = KEYMAP[e.code];
    if (!k || !inside || typing(e.target) || !root.isConnected || root.offsetParent === null) return;
    e.preventDefault(); // arrows / PageUp would scroll the page
    fast = e.shiftKey;
    cancelAnimationFrame(walkAnim);
    keys.add(k);
    if (!keyAnim) { keyLast = performance.now(); keyAnim = requestAnimationFrame(keyStep); }
  });
  window.addEventListener('keyup', (e) => {
    const k = KEYMAP[e.code];
    fast = e.shiftKey;
    if (k) keys.delete(k);
  });
  window.addEventListener('blur', () => keys.clear());

  // ---------- furniture models ----------
  const loader = new GLTFLoader();
  const cache = new Map<string, Promise<THREE.Group | null>>();
  function model(f: FurnitureRow): Promise<THREE.Group | null> {
    if (!f.glb_path) return Promise.resolve(null);
    if (!cache.has(f.id)) {
      cache.set(f.id, loader.loadAsync(outputUrl(f.glb_path)).then((g) => {
        // TRELLIS.2 GLBs come with metallic ~0.9 (texture) -> without an environment map they render almost
        // black/flat. Office furniture is mostly fabric/plastic/wood: treat as non-metal.
        g.scene.traverse((o) => {
          const mat = (o as THREE.Mesh).material as THREE.MeshStandardMaterial | undefined;
          if (mat && 'metalness' in mat) {
            mat.metalness = 0;
            mat.metalnessMap = null;
            mat.needsUpdate = true;
          }
        });
        groundModel(g.scene, f.category !== 'other'); // legs on the floor (12/25: uneven generated legs / a stray low bit)
        // remember the GLB's own size: dims_m may be edited later (12/23) -> stretched per axis to the new box
        const sz = new THREE.Box3().setFromObject(g.scene).getSize(new THREE.Vector3());
        g.scene.userData.size = sz;
        return g.scene;
      }).catch(() => null));
    }
    return cache.get(f.id)!;
  }

  // contact shadow (12/25 user: furniture looked afloat in the 3DGS view; floor checked at -0.5 cm, so the cause is
  // the missing shadow): one soft dark rectangle under each item, slightly larger than its footprint
  let shadowTex: THREE.Texture | null = null;
  function shadowTexture(): THREE.Texture {
    if (shadowTex) return shadowTex;
    const c = document.createElement('canvas');
    c.width = c.height = 128;
    const g = c.getContext('2d')!;
    g.filter = 'blur(10px)';
    g.fillStyle = 'rgba(0,0,0,1)';
    g.fillRect(26, 26, 76, 76);
    shadowTex = new THREE.CanvasTexture(c);
    return shadowTex;
  }
  function contactShadow(w: number, d: number): THREE.Mesh {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w * 1.35, d * 1.35),
      new THREE.MeshBasicMaterial({ map: shadowTexture(), transparent: true, opacity: 0.65, depthWrite: false, color: 0x000000,
        // the room mesh floor sits a few cm above y 0 in places: lift a bit and win the depth test against it
        polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4 }));
    m.rotation.x = -Math.PI / 2;
    m.position.y = 0.02;
    m.renderOrder = 5; // after the splats, so it darkens them
    m.name = 'shadow';
    return m;
  }

  // in the room mesh the floor is a few cm above y 0 in places and hides the shadow: put each shadow on the mesh
  // floor under its item (ray down onto the structure nodes), back to y 0.02 elsewhere
  const downRay = new THREE.Raycaster();
  function placeShadows(list: Placed[] = placed) {
    const onMesh = inside && !!meshGroup && !gsOn;
    const floorParts: THREE.Object3D[] = [];
    if (onMesh) meshGroup!.traverse((o) => { if ((o as THREE.Mesh).isMesh && !o.name.startsWith('contents') && !o.parent?.name.startsWith('contents')) floorParts.push(o); });
    for (const p of list) {
      const sh = p.group.getObjectByName('shadow');
      if (!sh) continue;
      let y = 0.02;
      if (onMesh) {
        // the mesh floor is uneven (sd ~0.14 m): sample a 3 x 3 grid over the shadow and lie above the highest point
        const { w, d } = p.f.dims_m;
        const a = (p.deg * Math.PI) / 180, ca = Math.cos(a), sa = Math.sin(a);
        let top = -Infinity;
        for (const u of [-0.6, 0, 0.6]) for (const v of [-0.6, 0, 0.6]) {
          const lx = u * w, lz = v * d;
          downRay.set(new THREE.Vector3(p.x + lx * ca + lz * sa, 0.6, p.z - lx * sa + lz * ca), new THREE.Vector3(0, -1, 0));
          downRay.far = 1.0;
          const hit = downRay.intersectObjects(floorParts, false)[0];
          if (hit) top = Math.max(top, hit.point.y);
        }
        if (top > -Infinity) y = Math.min(0.25, Math.max(-0.1, top)) + 0.03;
      }
      sh.position.y = y;
    }
  }

  function addPlaced(f: FurnitureRow, x: number, z: number, deg: number): Placed {
    const { w, d, h: ht } = f.dims_m;
    const group = new THREE.Group();
    group.position.set(x, 0, z);
    group.rotation.y = (deg * Math.PI) / 180;
    // placeholder box until the GLB arrives (also the tap target)
    const ph = new THREE.Mesh(new THREE.BoxGeometry(w, ht, d), new THREE.MeshStandardMaterial({ color: 0x8899aa, transparent: true, opacity: 0.5 }));
    ph.position.y = ht / 2;
    ph.name = 'placeholder';
    group.add(ph);
    const hit = new THREE.Mesh(new THREE.BoxGeometry(w, ht, d), new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }));
    hit.position.y = ht / 2;
    hit.name = 'hit';
    group.add(hit);
    group.add(contactShadow(w, d));
    if (inside && meshGroup) queueMicrotask(() => placeShadows([p]));
    const outline = new THREE.LineLoop(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: COLORS.normal }));
    itemsRoot.add(group, outline);
    const p: Placed = { key: `i${++seq}`, f, x, z, deg, group, outline };
    placed.push(p);
    model(f).then((m) => {
      if (!m || !placed.includes(p)) return;
      group.remove(ph);
      disposeGroup(ph);
      const c = m.clone(true);
      const sz = m.userData.size as THREE.Vector3 | undefined;
      if (sz && sz.x > 0 && sz.y > 0 && sz.z > 0) c.scale.set(w / sz.x, ht / sz.y, d / sz.z);
      group.add(c);
      render();
    });
    return p;
  }

  function removePlaced(p: Placed) {
    itemsRoot.remove(p.group, p.outline);
    p.outline.geometry.dispose();
    const sh = p.group.getObjectByName('shadow') as THREE.Mesh | undefined;
    if (sh) { sh.geometry.dispose(); (sh.material as THREE.Material).dispose(); } // texture is shared
    placed = placed.filter((q) => q !== p);
    if (selected === p) selected = null;
  }

  // ---------- checks ----------
  function recheck() {
    if (!room) return;
    warnings = checkLayout(room.room.floor_polygon, placed.map((p) => ({ key: p.key, fp: footprint(p.f.dims_m.w, p.f.dims_m.d, p.x, p.z, p.deg), aisle: p.f.category !== 'chair',
      tuck: p.f.category === 'chair' ? 'chair' as const : p.f.category === 'table' || p.f.category === 'desk' ? 'under' as const : undefined })));
    for (const p of placed) {
      const fp = footprint(p.f.dims_m.w, p.f.dims_m.d, p.x, p.z, p.deg);
      p.outline.geometry.setFromPoints(fp.map(([x, z]) => new THREE.Vector3(x, 0.01, z)));
      const mine = warnings.filter((w) => w.a === p.key || w.b === p.key);
      const color = mine.some((w) => w.kind !== 'aisle') ? COLORS.bad : mine.length ? COLORS.aisle : p === selected ? COLORS.selected : COLORS.normal;
      (p.outline.material as THREE.LineBasicMaterial).color.setHex(p === selected && color === COLORS.normal ? COLORS.selected : color);
      p.outline.visible = !viewing;
    }
    renderWarnings();
    renderPlaced();
    saveBtn.disabled = !room || !dirty;
    render();
  }

  function label(key?: string): string {
    if (!key) return '벽';
    const p = placed.find((q) => q.key === key);
    if (!p) return '?';
    const same = placed.filter((q) => q.f.id === p.f.id);
    const nm = p.f.name || catLabel(p.f.category);
    return same.length > 1 ? `${nm} ${same.indexOf(p) + 1}` : nm;
  }

  // 12/26 user: the warning list kept growing with every overlap and pushed the panel down -> one summary line
  // (always there) + the details folded in a box of fixed height; tapping a line selects that furniture
  let warnOpen = false;
  function renderWarnings() {
    warnBox.replaceChildren();
    if (!placed.length) { warnBox.append(h('p', { class: 'warn-sum hint' }, '가구를 놓으면 겹침·통로를 바로 확인해요.')); return; }
    if (!warnings.length) {
      warnBox.append(h('p', { class: 'warn-sum ok-line' }, '✓ 겹침 없음, 통로 모두 0.9m 이상'));
      return;
    }
    const n = { overlap: 0, outside: 0, aisle: 0 };
    for (const w of warnings) n[w.kind as keyof typeof n]++;
    const parts = [n.overlap ? `겹침 ${n.overlap}곳` : '', n.outside ? `방 밖 ${n.outside}개` : '', n.aisle ? `통로 좁음 ${n.aisle}곳` : ''].filter(Boolean);
    const list = h('ul', { class: 'warn-list' }, ...warnings.map((w) => {
      const t = w.kind === 'outside' ? `${label(w.a)}: 방 밖으로 나감`
        : w.kind === 'overlap' ? `${label(w.a)} ↔ ${label(w.b)}: 겹침`
        : `${label(w.a)} ↔ ${label(w.b)}: 통로 ${w.gap!.toFixed(2)}m (${AISLE_MIN}m 이상 권장)`;
      const li = h('li', { class: w.kind === 'aisle' ? 'warn' : 'bad' }, t);
      const p = placed.find((q) => q.key === w.a);
      if (p && !viewing) { li.classList.add('tap'); li.addEventListener('click', () => select(p)); }
      return li;
    }));
    const det = h('details', { class: 'warn-fold' }, h('summary', {}, `${n.overlap || n.outside ? '⚠' : '△'} ${parts.join(' · ')}`), h('div', { class: 'warn-scroll' }, list));
    det.open = warnOpen && !viewing;
    det.addEventListener('toggle', () => { if (!viewing) warnOpen = det.open; });
    warnBox.append(det);
  }

  function renderPlaced() {
    if (!placed.length) { placedBox.replaceChildren(h('p', { class: 'hint' }, '아직 없어요. 아래 [내 가구]에서 눌러 놓으세요.')); placedHead.textContent = '방에 놓은 가구'; return; }
    placedHead.textContent = `방에 놓은 가구 ${placed.length}개`;
    const groups = new Map<string, Placed[]>();
    for (const p of placed) { const g = groups.get(p.f.id); if (g) g.push(p); else groups.set(p.f.id, [p]); }
    placedBox.replaceChildren(...[...groups.values()].map((ps) => {
      const f = ps[0].f;
      const bad = ps.some((p) => warnings.some((w) => (w.a === p.key || w.b === p.key) && w.kind !== 'aisle'));
      const on = !!selected && ps.includes(selected);
      return h('button', {
        type: 'button', class: `placed-row${on ? ' on' : ''}`, title: '누르면 선택 (여러 개면 차례로)',
        onclick: () => { const i = selected ? ps.indexOf(selected) : -1; select(ps[(i + 1) % ps.length]); },
      },
      f.thumb_path ? h('img', { src: outputUrl(f.thumb_path), alt: '' }) : h('span', { class: 'ph' }),
      h('span', { class: 'grow' }, f.name || catLabel(f.category)),
      bad ? h('span', { class: 'dot bad', title: '겹침 또는 방 밖' }) : '',
      h('b', {}, `${ps.length}개`));
    }));
  }

  // ---------- selection panel ----------
  function select(p: Placed | null) {
    selected = p;
    renderSide();
    recheck();
  }
  function rotate(by: number) {
    if (!selected) return;
    selected.deg = normDeg(selected.deg + by);
    selected.group.rotation.y = (selected.deg * Math.PI) / 180;
    dirty = true;
    renderSide();
    recheck();
  }
  function renderSide() {
    selBox.replaceChildren();
    if (!selected) {
      selBox.append(h('span', { class: 'hint' }, '가구를 누르면 선택돼요. 누른 채 끌면 옮겨지고, 빈 곳을 끌면 시점이 돌아요.'));
      return;
    }
    const p = selected;
    const { w, d, h: ht } = p.f.dims_m;
    const name = `${label(p.key)} · ${Math.round(w * 100)}×${Math.round(d * 100)}×${Math.round(ht * 100)}cm · ${p.deg}°`;
    selBox.append(
      h('div', { class: 'sel-head' },
        h('b', { class: 'sel-name', title: name }, name),
        h('button', { type: 'button', class: 'btn small ghost', title: '이 방의 배치에서만 치워요 (가구는 [내 가구]에 남아요)', onclick: () => { removePlaced(p); dirty = true; renderSide(); recheck(); } }, '방에서 치우기')),
      h('div', { class: 'sel-rot' },
        h('button', { type: 'button', class: 'btn small', onclick: () => rotate(-90) }, '↺ 90°'),
        h('button', { type: 'button', class: 'btn small', onclick: () => rotate(-15) }, '↺ 15°'),
        h('button', { type: 'button', class: 'btn small', onclick: () => rotate(15) }, '↻ 15°'),
        h('button', { type: 'button', class: 'btn small', onclick: () => rotate(90) }, '↻ 90°')),
    );
  }

  function renderCatalog() {
    catalog.replaceChildren();
    catPager.replaceChildren();
    if (!furniture.length) {
      catalog.append(h('div', { class: 'empty' }, h('p', {}, '아직 만든 가구가 없어요.'), h('p', { class: 'hint' }, '가구 사진 1장으로 3D 가구를 만들 수 있어요.'), h('button', { type: 'button', class: 'btn primary', onclick: () => hooks.onAddFurniture?.() }, '+ 가구 추가')));
      return;
    }
    catPage = Math.min(catPage, Math.max(0, Math.ceil(furniture.length / CAT_PAGE) - 1));
    catPager.replaceChildren(pager(furniture.length, catPage, CAT_PAGE, (p) => { catPage = p; renderCatalog(); }));
    for (const f of furniture.slice(catPage * CAT_PAGE, (catPage + 1) * CAT_PAGE)) {
      const { w, d, h: ht } = f.dims_m;
      const dl = h('button', { type: 'button', class: 'cat-dl', title: '이 가구의 3D 파일 내려받기 (GLB)' }, h('span', { 'aria-hidden': 'true' }, '⤓'), h('small', {}, '내려받기'));
      dl.onclick = (ev: Event) => {
        ev.stopPropagation();
        if (!f.glb_path) return;
        downloadModelPng(outputUrl(f.glb_path), `${safeName(f.name || catLabel(f.category))}.glb`, f.category !== 'other').catch((e) => (status.textContent = e.message));
      };
      catalog.append(h('div', { class: 'cat-row' }, h('button', {
        type: 'button', class: 'cat-item',
        onclick: () => {
          if (!room) return;
          const { cx, cz } = roomCenter(room.room);
          select(addPlaced(f, snap(cx), snap(cz), 0));
          dirty = true;
          recheck();
        },
      },
      f.thumb_path ? h('img', { src: outputUrl(f.thumb_path), alt: '' }) : '',
      h('span', {}, f.name || catLabel(f.category), h('br', {}), h('small', {}, `${catLabel(f.category)} ${Math.round(w * 100)}×${Math.round(d * 100)}×${Math.round(ht * 100)}`))), dl));
    }
  }

  // ---------- export ----------
  exportMenu.addEventListener('click', async (e) => {
    const kind = (e.target as HTMLElement).closest('button')?.dataset.x;
    if (!kind || !room) return;
    exportMenu.open = false;
    const base = safeName(room.name ?? '방');
    try {
      status.textContent = '파일 만드는 중…';
      const parts: THREE.Object3D[] = [];
      if (kind !== 'furn') {
        const plain = buildShell(room.room, { wallOpacity: 1 }); // photo projection is a live shader: not exportable
        parts.push(plain);
      }
      if (kind !== 'room') {
        if (!placed.length) { status.textContent = '놓인 가구가 없어요. 가구를 먼저 놓으세요.'; return; }
        await Promise.all(placed.map((p) => model(p.f))); // models swapped in before we copy
        parts.push(itemsRoot);
      }
      const suffix = kind === 'room' ? '방' : kind === 'furn' ? '가구' : '방+가구';
      await exportGLB(parts, `${base}_${suffix}.glb`);
      status.textContent = `내보냈어요: ${base}_${suffix}.glb (단위 m, 위쪽 Y)`;
      if (kind !== 'furn') disposeGroup(parts[0]);
    } catch (err) {
      status.textContent = `내보내기 실패: ${(err as Error).message}`;
    }
  });

  // ---------- load / save ----------
  function clearItems() {
    for (const p of [...placed]) removePlaced(p);
    selected = null;
  }

  function loadLayout(row: LayoutRow | null) {
    clearItems();
    layout = row;
    nameInput.value = row?.name ?? `배치 ${layouts.length + 1}`;
    let missing = 0;
    for (const it of row?.scene.items ?? []) {
      const f = furniture.find((x) => x.id === it.furniture_id);
      if (!f) { missing++; continue; }
      addPlaced(f, it.position[0], it.position[2], it.rotation_y_deg);
    }
    dirty = false;
    status.textContent = missing ? `가구 ${missing}개를 찾을 수 없어 뺐어요.` : '';
    renderSide();
    recheck();
    renderDone();
  }

  function rebuildShell() {
    if (shell) {
      scene.remove(shell);
      disposeGroup(shell);
    }
    // merged room (several photos): the spots' positions are only roughly right. Inside view = that spot's
    // photo only (undistorted from its capture point); outside = one photo per captured rectangle.
    const multi = (panoViews?.length ?? 0) > 1;
    const views = !panoViews || (!panoOn && !inside) ? null : !multi ? panoViews : inside && spotIdx >= 0 ? [panoViews[spotIdx]] : onePerRect(panoViews);
    // walking with a room mesh: the mesh is the room (no photo box, no fade)
    shell = room && !(inside && (meshGroup || gsOn)) ? buildShell(room.room, { wallOpacity: 0.25, panos: views }) : null;
    if (shell) scene.add(shell);
    if (inside) walkFade();
    render();
  }
  panoBtn.onclick = () => {
    panoOn = !panoOn;
    panoBtn.textContent = panoOn ? '바깥 사진 끄기' : '바깥에도 사진 입히기';
    status.textContent = panoOn ? '바깥에서 보면 가구·물건이 바닥과 벽에 번져 보여요. 사진은 [방 안에서 보기]에서 정확해요.' : '';
    rebuildShell();
  };

  function textSprite(text: string, size: number): THREE.Sprite {
    const c = document.createElement('canvas');
    c.width = 256; c.height = 64;
    const g = c.getContext('2d')!;
    g.fillStyle = 'rgba(0,0,0,0.6)';
    g.beginPath(); g.roundRect(8, 6, 240, 52, 26); g.fill();
    g.fillStyle = '#fff'; g.font = '600 34px system-ui, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText(text, 128, 33);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, transparent: true, sizeAttenuation: false }));
    sp.scale.set(size, size / 4, 1); // screen-relative (no attenuation): same size at any zoom
    sp.renderOrder = 10;
    return sp;
  }

  /** Size, ceiling, doors/windows in the panel + every wall length on the floor (12/22 user: no dimensions here). */
  function showFacts(r: RoomRow | null) {
    labels.children.forEach((o) => { const m = (o as THREE.Sprite).material; m.map?.dispose(); m.dispose(); });
    labels.clear();
    facts.replaceChildren();
    if (!r) return;
    const rm = r.room;
    const xs = rm.floor_polygon.map((p) => p[0]), zs = rm.floor_polygon.map((p) => p[1]);
    let a = 0;
    rm.floor_polygon.forEach((p, i) => { const q = rm.floor_polygon[(i + 1) % rm.floor_polygon.length]; a += p[0] * q[1] - q[0] * p[1]; });
    const doors = rm.openings.filter((o) => o.type === 'door').length, wins = rm.openings.length - doors;
    facts.append(
      h('b', {}, `${(Math.max(...xs) - Math.min(...xs)).toFixed(2)} × ${(Math.max(...zs) - Math.min(...zs)).toFixed(2)} m`),
      ` · ${(Math.abs(a) / 2).toFixed(1)}㎡ · 천장 ${rm.ceiling_height.toFixed(2)} m`, h('br', {}),
      rm.openings.length ? `문 ${doors} · 창문 ${wins} (주황 = 문, 하늘색 = 창문)` : '문·창문 없음 — [1 모양 확인]에서 벽을 눌러 추가하면 여기 표시돼요',
    );
    const { cx, cz, size } = roomCenter(rm);
    const sz = 0.14;
    const off = Math.min(0.5, size * 0.06);
    rm.floor_polygon.forEach((_, i) => {
      const L = wallLength(rm, i);
      if (L < 0.3) return;
      const [p, q] = wallEnds(rm, i);
      const mx = (p[0] + q[0]) / 2, mz = (p[1] + q[1]) / 2;
      // pull the label slightly toward the room centre so it sits inside, next to its wall
      const dx = cx - mx, dz = cz - mz, dl = Math.hypot(dx, dz) || 1;
      const sp = textSprite(`${L.toFixed(2)} m`, sz);
      sp.position.set(mx + (dx / dl) * off, 0.05, mz + (dz / dl) * off);
      labels.add(sp);
    });
  }

  async function loadRoom(r: RoomRow | null) {
    room = r;
    pollSplat(); // a 3DGS request still running for this room: keep its label up to date
    if (shell) {
      scene.remove(shell);
      disposeGroup(shell);
      shell = null;
    }
    clearItems();
    if (meshFor !== r?.id) disposeMesh();
    if (gsFor !== r?.id) disposeGs();
    if (!r) {
      showFacts(null);
      status.textContent = '방을 찾지 못했어요. [내 공간]에서 방을 고르세요.';
      render();
      return;
    }
    showFacts(r);
    buildMarkers();
    panoViews = null;
    panoBtn.style.display = 'none';
    insideBtn.style.display = 'none';
    rebuildShell();
    frameRoom();
    if (splatInfo(r)) insideBtn.style.display = '';
    if (meshPath(r)) loadMesh(r).catch(() => { status.textContent = '방 메시를 불러오지 못했어요. 사진으로 보여 줘요.'; });
    loadPanoViews(r.room, outputUrl)?.then((v) => {
      if (room !== r) return;
      panoViews = v;
      panoBtn.style.display = '';
      insideBtn.style.display = '';
      rebuildShell();
    }).catch(() => {});
    layouts = await listLayouts(r.id);
    layoutPick.replaceChildren(h('option', { value: '' }, '+ 새 배치'), ...layouts.map((l) => h('option', { value: l.id }, l.name ?? '배치')));
    const first = layouts.find((l) => l.id === wantLayout) ?? layouts[0] ?? null;
    wantLayout = null;
    layoutPick.value = first?.id ?? '';
    loadLayout(first);
  }

  roomPick.onchange = () => loadRoom(rooms.find((r) => r.id === roomPick.value) ?? null).catch((e) => (status.textContent = e.message));
  layoutPick.onchange = () => loadLayout(layouts.find((l) => l.id === layoutPick.value) ?? null);
  nameInput.oninput = () => {
    dirty = true;
    saveBtn.disabled = !room;
  };

  saveBtn.onclick = () => { doSave(); };
  doneBtn.onclick = async () => {
    if (!room) return;
    if (!placed.length && !layout) { status.textContent = '가구를 하나 이상 놓고 [저장]한 뒤 완성 보기로 가요.'; return; }
    // 12/26 user: no automatic save; unsaved changes are confirmed in a modal by the page's leave guard (main.ts)
    hooks.onDone?.(room.id, layout?.id ?? '');
  };
  editBtn.onclick = () => { if (room) hooks.onEdit?.(room.id, layout?.id ?? null); };
  async function doSave(): Promise<boolean> {
    if (!room) return false;
    saveBtn.disabled = true;
    const scene_: Scene = {
      version: 1,
      room_id: room.id,
      items: placed.map((p) => ({ furniture_id: p.f.id, position: [+p.x.toFixed(3), 0, +p.z.toFixed(3)], rotation_y_deg: p.deg })),
    };
    try {
      const row = await saveLayout(layout?.id ?? null, room.id, nameInput.value.trim() || '배치', scene_);
      if (!layout) {
        layouts.unshift(row);
        layoutPick.append(h('option', { value: row.id }, row.name ?? '배치'));
      } else {
        layouts = layouts.map((l) => (l.id === row.id ? row : l));
        const opt = Array.from(layoutPick.options).find((o) => o.value === row.id);
        if (opt) opt.textContent = row.name ?? '배치';
      }
      layout = row;
      layoutPick.value = row.id;
      dirty = false;
      status.textContent = warnings.length ? `저장했습니다 (경고 ${warnings.length}개 있음)` : '저장했습니다 ✓';
      renderDone();
      return true;
    } catch (e) {
      status.textContent = (e as Error).message;
      saveBtn.disabled = false;
      return false;
    }
  }

  /** Step 3 panel: layout name + placed furniture grouped by model. */
  function renderDone() {
    doneTitle.textContent = layout?.name ?? nameInput.value ?? '배치';
    const counts = new Map<string, { f: FurnitureRow; n: number }>();
    for (const p of placed) { const c = counts.get(p.f.id); if (c) c.n++; else counts.set(p.f.id, { f: p.f, n: 1 }); }
    doneList.replaceChildren(...(counts.size ? [...counts.values()].map(({ f, n }) => h('li', {},
      f.thumb_path ? h('img', { src: outputUrl(f.thumb_path), alt: '' }) : h('span', { class: 'ph' }),
      h('span', { class: 'grow' }, f.name || catLabel(f.category), h('br', {}), h('small', {}, `${Math.round(f.dims_m.w * 100)}×${Math.round(f.dims_m.d * 100)}×${Math.round(f.dims_m.h * 100)} cm`)),
      h('b', {}, `${n}개`))) : [h('li', { class: 'hint' }, '놓인 가구가 없어요.')]));
  }
  function setViewing(on: boolean) {
    viewing = on;
    root.classList.toggle('viewing', on);
    if (on) select(null);
    renderDone();
    recheck(); // warnings folded or not, footprint outlines hidden in the finished view
  }

  let want: string | null = null;
  let wantLayout: string | null = null;
  async function refresh() {
    if (dirty && (!want || want === room?.id)) { // keep unsaved work when coming back to the same room
      want = null;
      // 12/25 test: the finished view (or another saved layout of this room picked on home) showed the unsaved
      // edits as if final -> say so; the edits stay until saved or the page is left
      const other = wantLayout && wantLayout !== layout?.id;
      wantLayout = null;
      if (viewing || other) status.textContent = `저장하지 않은 변경이 있는 배치를 보여 주고 있어요${other ? ' (고른 배치 대신)' : ''}. [← 가구 배치 고치기]에서 [저장]하세요.`;
      try {
        furniture = await listFurniture();
        renderCatalog();
        // furniture deleted on the home screen meanwhile: its placed copies go too
        const gone = placed.filter((q) => !furniture.some((f) => f.id === q.f.id));
        if (gone.length) {
          gone.forEach(removePlaced);
          status.textContent = `[내 가구]에서 지운 가구 ${gone.length}개를 방에서도 치웠어요. [저장]하면 배치안에 반영돼요.`;
          renderSide();
          recheck();
        }
      } catch { /* keep the old list */ }
      return;
    }
    try {
      [rooms, furniture] = await Promise.all([listRooms(), listFurniture()]);
      renderCatalog();
      const keep = want ?? room?.id;
      want = null;
      roomPick.replaceChildren(...rooms.map((r) => h('option', { value: r.id }, r.name ?? '방')));
      const pick = rooms.find((r) => r.id === keep) ?? rooms[0] ?? null;
      if (pick) roomPick.value = pick.id;
      await loadRoom(pick);
    } catch (e) {
      status.textContent = (e as Error).message;
    }
  }

  renderSide();
  return {
    refresh,
    /** Unsaved changes in the place step (step 3 is view-only and never dirty by itself). */
    isDirty: () => dirty && !viewing,
    hasSaved: () => !!layout,
    /** Drop unsaved changes: the next open loads the saved layout again. */
    discard: () => { dirty = false; },
    open: (id: string, layoutId?: string, viewOnly = false) => {
      setViewing(viewOnly);
      // layoutId: a saved layout picked on the home screen (unsaved work in this room is kept instead)
      want = id;
      wantLayout = layoutId ?? null;
      refresh();
    },
  };
}
