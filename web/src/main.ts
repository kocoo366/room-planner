import * as THREE from 'three';
import { createJob, waitForJob } from './api/client';
import { mountRoomCapture } from './capture/room';
import { mountFurnitureRegister } from './furniture/register';
import { mountJobsPanel } from './shared/jobs-panel';
import { h } from './shared/dom';
import { mountRoomEditor } from './room/editor';
import { mountSensorCheck } from './shared/sensor-check';
import { mountLayoutEditor } from './editor/layout';

const info = document.getElementById('info')!;
info.textContent = `v${__APP_VERSION__} · three r${THREE.REVISION}`;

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
// T09: layout editor in the 3D tab; ping + sensor tools move into its side panel
const tools = h('details', { class: 'tools' }, h('summary', {}, '도구 (연결 테스트 · 센서 확인)'), document.querySelector('.view-bar')!);
const layoutEditor = mountLayoutEditor(document.getElementById('view')!, tools);
const roomEditor = mountRoomEditor(document.getElementById('roomedit')!);

const tabs = Array.from(document.querySelectorAll<HTMLButtonElement>('#tabs button'));
function show(tab: string) {
  tabs.forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  document.querySelectorAll<HTMLElement>('.page').forEach((p) => p.classList.toggle('on', p.id === `page-${tab}`));
  if (tab === 'roomedit') roomEditor.refresh();
  else if (tab === 'view') layoutEditor.refresh();
  else if (tab !== 'view') refreshJobs();
  location.hash = tab;
}
tabs.forEach((b) => (b.onclick = () => show(b.dataset.tab!)));
show(location.hash.slice(1) || 'room');
