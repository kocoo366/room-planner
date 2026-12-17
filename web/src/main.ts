import * as THREE from 'three';
import { createViewer } from './shared/viewer';
import { createJob, waitForJob } from './api/client';
import { mountRoomCapture } from './capture/room';
import { mountFurnitureRegister } from './furniture/register';
import { mountJobsPanel } from './shared/jobs-panel';
import { mountRoomEditor } from './room/editor';
import { mountSensorCheck } from './shared/sensor-check';

const view = document.getElementById('view')!;
const info = document.getElementById('info')!;
const { renderer, scene, camera } = createViewer(view);

// T01 smoke test: 1 m cube sitting on the floor (bottom at y=0)
const cube = new THREE.Mesh(
  new THREE.BoxGeometry(1, 1, 1),
  new THREE.MeshStandardMaterial({ color: 0x4f8cff }),
);
cube.position.y = 0.5;
scene.add(cube);

info.textContent = `v${__APP_VERSION__} · three r${THREE.REVISION}`;

renderer.setAnimationLoop((t) => {
  cube.rotation.y = t / 1000;
  renderer.render(scene, camera);
});

// T04: web -> Supabase -> Colab worker -> web roundtrip
const pingBtn = document.getElementById('ping') as HTMLButtonElement;
const pingStatus = document.getElementById('ping-status')!;
const label: Record<string, string> = { pending: '대기 중 (Colab 작업자 대기)', running: '처리 중', done: '완료', error: '오류' };
pingBtn.onclick = async () => {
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

// T05: tabs (room capture / furniture / 3D view)
const panels = Array.from(document.querySelectorAll<HTMLElement>('.jobs-box')).map(mountJobsPanel);
const refreshJobs = () => panels.forEach((p) => p.refresh());
mountRoomCapture(document.getElementById('room')!, refreshJobs);
mountFurnitureRegister(document.getElementById('furniture')!, refreshJobs);
mountSensorCheck(document.getElementById('sensor')!);
const roomEditor = mountRoomEditor(document.getElementById('roomedit')!);

const tabs = Array.from(document.querySelectorAll<HTMLButtonElement>('#tabs button'));
function show(tab: string) {
  tabs.forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  document.querySelectorAll<HTMLElement>('.page').forEach((p) => p.classList.toggle('on', p.id === `page-${tab}`));
  if (tab === 'roomedit') roomEditor.refresh();
  else if (tab !== 'view') refreshJobs();
  location.hash = tab;
}
tabs.forEach((b) => (b.onclick = () => show(b.dataset.tab!)));
show(location.hash.slice(1) || 'room');
