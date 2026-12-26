import * as THREE from 'three';
import { createJob, waitForJob } from './api/client';
import { mountRoomCapture } from './capture/room';
import { mountFurnitureRegister } from './furniture/register';
import { mountJobsPanel } from './shared/jobs-panel';
import { mountRoomEditor } from './room/editor';
import { mountSensorCheck } from './shared/sensor-check';
import { mountLayoutEditor } from './editor/layout';
import { mountHome } from './shared/home';
import { mountLanding } from './shared/landing';
import { listRooms } from './api/rooms';
import { mountStationBadge } from './shared/station-badge';
import { confirmModal } from './shared/modal';

const info = document.getElementById('info')!;
info.textContent = `v${__APP_VERSION__} · three r${THREE.REVISION}`;

// T04: web -> Supabase -> Colab worker -> web roundtrip
// 12/26 user: the [연결 테스트] button was removed from the tools menu (not needed); the code stays inert
const pingBtn = document.getElementById('ping') as HTMLButtonElement | null;
const pingStatus = document.getElementById('ping-status') ?? document.createElement('span');
const label: Record<string, string> = { pending: '대기 중', running: '처리 중', done: '완료', error: '오류' };
if (pingBtn) pingBtn.onclick = async () => {
  pingBtn.disabled = true;
  const t0 = performance.now();
  try {
    const job = await createJob('ping', { from: 'web', ua: navigator.userAgent.slice(0, 80) });
    const final = await waitForJob(job.id, (j) => (pingStatus.textContent = label[j.status]), 1000, 120_000);
    const sec = ((performance.now() - t0) / 1000).toFixed(1);
    pingStatus.textContent = final.status === 'done' ? `완료 ✓ (${sec}초)` : `오류: ${final.error}`;
  } catch (e) {
    pingStatus.textContent = `실패: ${(e as Error).message}`;
  } finally {
    pingBtn.disabled = false;
  }
};

// 12/21 UX pass: home (내 공간) -> new room / one room's workspace (1 모양 확인 -> 2 가구 놓기) / add furniture.
// Routes: (none) / #start landing, #home, #new, #furniture[/<roomId>], #room/<id>/shape, #room/<id>/place[/<layoutId>]
const panels = Array.from(document.querySelectorAll<HTMLElement>('.jobs-box')).map(mountJobsPanel);
const refreshJobs = () => panels.forEach((p) => p.refresh());
const go = (hash: string) => { if (location.hash !== hash) location.hash = hash; else route(); }; // hashchange -> leave guard (below)
let lastRoom: string | null = null;

const home = mountHome(document.getElementById('home')!, {
  openRoom: (id, step, layoutId) => go(`#room/${id}/${step}${layoutId ? `/${layoutId}` : ''}`),
  newRoom: () => go('#new'),
  addFurniture: () => go('#furniture'),
});
mountRoomCapture(document.getElementById('room')!, refreshJobs, () => roomEditor.drawNew());
mountFurnitureRegister(document.getElementById('furniture')!, refreshJobs);
mountSensorCheck(document.getElementById('sensor')!);
mountLanding(document.getElementById('start')!, { start: () => go('#home'), newRoom: () => go('#new') });
// tools (ping / sensor) = for any screen -> top bar menu (12/23 user), closes on an outside tap
const toolsMenu = document.getElementById('tools') as HTMLDetailsElement;
// laptop busy flag (12/23): long GPU jobs pause the laptop workers; jobs wait in the queue
mountStationBadge(document.getElementById('station') as HTMLDetailsElement);
document.addEventListener('click', (e) => { if (toolsMenu.open && !toolsMenu.contains(e.target as Node)) toolsMenu.open = false; });
const layoutEditor = mountLayoutEditor(document.getElementById('view')!, undefined, {
  onAddFurniture: () => go(`#furniture/${lastRoom ?? ''}`),
  onDone: (roomId, layoutId) => go(`#room/${roomId}/done/${layoutId}`),
  onEdit: (roomId, layoutId) => go(`#room/${roomId}/place${layoutId ? `/${layoutId}` : ''}`),
});
const roomEditor = mountRoomEditor(document.getElementById('roomedit')!, {
  onRoom: (row) => { lastRoom = row.id; history.replaceState(null, '', `#room/${row.id}/shape`); shownHash = location.hash; crumb.textContent = row.name ?? '방'; },
  onDeleted: () => go('#home'),
  onNext: (row) => go(`#room/${row.id}/place`),
});

const crumb = document.getElementById('crumb')!;
const back = document.getElementById('back') as HTMLButtonElement;
const steps = Array.from(document.querySelectorAll<HTMLButtonElement>('#steps button'));
document.getElementById('brand')!.onclick = () => go('#start');
let backTo = '#home';
back.onclick = () => go(backTo);
steps.forEach((b) => (b.onclick = () => lastRoom && go(`#room/${lastRoom}/${b.dataset.step}${b.dataset.step !== 'shape' && lastLayout ? `/${lastLayout}` : ''}`)));
let lastLayout: string | null = null;

async function roomName(id: string) {
  try {
    const rows = await listRooms();
    return rows.find((r) => r.id === id)?.name ?? '방';
  } catch {
    return '방';
  }
}

function route() {
  const [page, id, step, layoutId] = location.hash.slice(1).split('/');
  let show = 'home';
  backTo = '#home';
  crumb.textContent = '';
  document.body.classList.remove('in-room');
  if (page === 'room' && id && (step === 'shape' || step === 'place' || step === 'done')) {
    show = step === 'shape' ? 'shape' : 'place'; // step 3 = the place page in view-only mode
    if (lastRoom !== id) lastLayout = null;
    lastRoom = id;
    if (layoutId) lastLayout = layoutId;
    document.body.classList.add('in-room');
    steps.forEach((b) => b.classList.toggle('on', b.dataset.step === step));
    roomName(id).then((n) => { if (lastRoom === id) crumb.textContent = n; });
    if (step === 'shape') roomEditor.open(id);
    else layoutEditor.open(id, layoutId, step === 'done');
  } else if (page === 'new') {
    show = 'new';
    crumb.textContent = '새 방 만들기';
    refreshJobs();
  } else if (page === 'furniture') {
    show = 'furniture';
    crumb.textContent = '가구 추가';
    if (id) backTo = `#room/${id}/place`;
    refreshJobs();
  } else if (page === 'home') {
    home.refresh();
  } else {
    show = 'start';
  }
  document.body.classList.toggle('at-home', show === 'home' || show === 'start');
  document.body.classList.toggle('at-start', show === 'start');
  document.querySelectorAll<HTMLElement>('.page').forEach((p) => p.classList.toggle('on', p.id === `page-${show}`));
}
// old tab links (#room = capture, #roomedit, #view) -> new routes
const legacy: Record<string, string> = { '#room': '#new', '#roomedit': '#home', '#view': '#home' };
if (legacy[location.hash]) history.replaceState(null, '', legacy[location.hash]);
// 12/26 user: leaving the place step (to step 3, step 1, home, back) with an unsaved layout asks first in a modal;
// nothing is saved automatically. Same for unsaved room-shape edits. The hash is put back while the modal is open.
let shownHash = location.hash;
let guarding = false;
function pageOf(hash: string): 'place' | 'shape' | null {
  const [p, , st] = hash.slice(1).split('/');
  return p === 'room' ? (st === 'place' ? 'place' : st === 'shape' ? 'shape' : null) : null;
}
async function onHash() {
  if (guarding) return;
  const from = pageOf(shownHash);
  const to = location.hash;
  const dirtyPlace = from === 'place' && layoutEditor.isDirty();
  const dirtyShape = from === 'shape' && roomEditor.isDirty();
  if ((dirtyPlace || dirtyShape) && to !== shownHash) {
    guarding = true;
    history.replaceState(null, '', shownHash); // stay here while asking
    const goingDone = dirtyPlace && pageOf(to) === null && to.includes('/done');
    const ok = await confirmModal(dirtyPlace
      ? { title: '저장하지 않은 배치가 있어요', body: `${goingDone ? '완성 보기로 넘어가면' : '이 화면을 나가면'} 저장하지 않은 가구 배치가 사라져요.${layoutEditor.hasSaved() ? ' 마지막으로 저장한 배치가 남아요.' : ' 아직 저장한 배치가 없어요.'} 저장하려면 [취소]를 누르고 [저장]하세요.`, ok: '저장하지 않고 넘어가기', danger: true }
      : { title: '저장하지 않은 방 모양 변경이 있어요', body: '이 화면을 나가면 변경이 사라져요. 저장하려면 [취소]를 누르고 [저장]하세요.', ok: '저장하지 않고 넘어가기', danger: true });
    guarding = false;
    if (!ok) return;
    if (dirtyPlace) layoutEditor.discard(); else roomEditor.discard();
    history.replaceState(null, '', to);
  }
  shownHash = location.hash;
  route();
}
window.addEventListener('hashchange', () => void onHash());
// closing or reloading the tab with unsaved work: the browser's own prompt (pages cannot show a modal there)
window.addEventListener('beforeunload', (e) => {
  const p = pageOf(location.hash);
  if ((p === 'place' && layoutEditor.isDirty()) || (p === 'shape' && roomEditor.isDirty())) e.preventDefault();
});
route();
