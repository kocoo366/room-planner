// Top bar badge "집 PC": free (green) / busy with a long job (orange, reason + minutes left) / a worker is off (grey).
// Tap -> menu: the workers (room / furniture: on/off, job in progress; tap one = health check right away), then
// mark busy for 30 min .. 4 h, or free it now. Polls every 15 s; other parts listen to the 'station' window event
// (jobs panel note). Each part hides itself when its table is missing (supabase/004, 006 not run).
import { clearBusy, getStation, isBusy, setBusy, type Station } from '../api/station';
import { healthCheck, isAlive, listWorkers, type CheckResult, type WorkerRow } from '../api/workers';
import { h } from './dom';

let current: Station | null = null;
export const stationBusy = () => isBusy(current);

function minutesLeft(s: Station): number | null {
  return s.until ? Math.max(1, Math.round((new Date(s.until).getTime() - Date.now()) / 60_000)) : null;
}

const KIND: Record<string, string> = { room: '방 작업자', furniture: '가구 작업자', other: '작업자' };
const JOB: Record<string, string> = { room_layout: '방 만들기', furniture3d: '가구 3D', ping: '연결 테스트' };
const PLACE: Record<string, string> = { laptop: '집 PC', colab: 'Colab', pc: 'PC' };

function ago(ts: string | null): string {
  if (!ts) return '기록 없음';
  const s = Math.max(0, Math.round((Date.now() - new Date(ts).getTime()) / 1000));
  if (s < 90) return `${s}초 전`;
  if (s < 5400) return `${Math.round(s / 60)}분 전`;
  if (s < 172800) return `${Math.round(s / 3600)}시간 전`;
  return `${Math.round(s / 86400)}일 전`;
}
const mmss = (sec: number) => `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;

function workerLine(w: WorkerRow): string {
  if (!isAlive(w)) return `꺼짐 · 마지막 신호 ${ago(w.last_seen)}`;
  if (w.job_type && w.job_started) {
    const sec = Math.max(0, Math.round((Date.now() - new Date(w.job_started).getTime()) / 1000));
    return `켜짐 · ${JOB[w.job_type] ?? w.job_type} 처리 중 ${mmss(sec)}`;
  }
  return '켜짐 · 쉬는 중';
}

function checkLines(r: CheckResult): HTMLElement[] {
  const part = (name: string, ok: boolean | undefined, text: string) =>
    h('li', { class: ok === false ? 'bad' : '' }, h('b', {}, name), ' ', text);
  const out: HTMLElement[] = [];
  if (r.db) out.push(part('DB', r.db.ok, r.db.ok ? `${r.db.ms} ms` : String(r.db.error)));
  if (r.storage) out.push(part('저장소', r.storage.ok, r.storage.ok ? `${r.storage.ms} ms` : String(r.storage.error)));
  if (r.gpu) out.push(part('GPU', r.gpu.ok && !!r.gpu.gpu, r.gpu.gpu ? `${r.gpu.gpu} · 여유 ${r.gpu.free_gb}/${r.gpu.total_gb} GB` : r.gpu.ok ? '없음(CPU)' : String(r.gpu.error)));
  if (r.disk) out.push(part('디스크', r.disk.ok && (r.disk.free_gb ?? 99) > 5, r.disk.ok ? `여유 ${r.disk.free_gb} GB` : String(r.disk.error)));
  if (r.loop) out.push(part('작업 반복', r.loop.ok, r.loop.job ? `${JOB[r.loop.job] ?? r.loop.job} ${mmss(r.loop.job_seconds ?? 0)}째` : r.loop.paused ? `대기(긴 작업 표시: ${r.loop.paused})` : r.loop.ok ? '정상' : `${r.loop.seconds_since_pass}초째 멈춤`));
  out.push(h('li', {}, h('b', {}, '코드'), ` ${r.version ?? '?'} · 켠 지 ${r.uptime_min ?? '?'}분`));
  return out;
}

export function mountStationBadge(root: HTMLDetailsElement) {
  const dot = h('span', { class: 'st-dot' });
  const who = h('span', { class: 'st-who' }, '집 PC');
  const state = h('span', { class: 'st-state' });
  const label = h('span', { class: 'st-label' }, who, state);
  const summary = h('summary', { class: 'st-pill', title: '집 PC 작업 상태' }, dot, label);
  const list = h('div', { class: 'menu-list station-list' });
  root.replaceChildren(summary, list);
  root.hidden = true;
  let timer: number | undefined;
  let workers: WorkerRow[] | null = null;
  const checks = new Map<string, { busy: boolean; row?: WorkerRow | null; error?: string }>();

  function workerSection(): HTMLElement[] {
    if (workers === null) return [];
    const home = workers.filter((w) => w.station === 'laptop' || isAlive(w));
    const rows = home.map((w) => {
      const c = checks.get(w.id);
      const alive = isAlive(w);
      const btn = h('button', { type: 'button', class: `wk ${alive ? 'on' : 'off'}`, disabled: c?.busy ?? false,
        onclick: async (e: Event) => {
          e.stopPropagation();
          checks.set(w.id, { busy: true });
          render();
          try {
            checks.set(w.id, { busy: false, row: await healthCheck(w.id) });
          } catch (err) {
            checks.set(w.id, { busy: false, error: (err as Error).message });
          }
          await refresh();
        } },
        h('span', { class: 'wk-head' }, h('span', { class: 'wk-dot' }), `${KIND[w.kind] ?? w.kind}`,
          h('small', {}, ` · ${PLACE[w.station ?? ''] ?? w.station ?? ''}`)),
        h('small', {}, c?.busy ? '상태 확인 중…' : `${workerLine(w)} · 눌러서 상태 확인`));
      const res = !c || c.busy ? null
        : c.error ? h('p', { class: 'wk-res bad' }, c.error)
          : c.row === null ? h('p', { class: 'wk-res bad' }, '응답 없음(12초). 작업자 창이 꺼졌거나 멈췄을 수 있어요. 바탕화면 [작업자 켜기]로 다시 켜세요.')
            : c.row?.check_result ? h('div', { class: `wk-res ${c.row.check_result.ok ? '' : 'bad'}` },
              h('p', {}, c.row.check_result.ok ? '정상' : '문제 있음', h('small', {}, ` · ${ago(c.row.check_answered_at)} 확인`)),
              h('ul', {}, ...checkLines(c.row.check_result))) : null;
      return [btn, res].filter(Boolean) as HTMLElement[];
    });
    return [h('p', { class: 'st-sec' }, '작업자'), ...(rows.length ? rows.flat() : [h('p', { class: 'hint' }, '아직 신호를 보낸 작업자가 없어요. 집 PC에서 [작업자 켜기]를 누르세요.')])];
  }

  function render() {
    const busy = isBusy(current);
    const home = (workers ?? []).filter((w) => w.station === 'laptop');
    const off = home.filter((w) => !isAlive(w));
    root.classList.toggle('busy', busy);
    root.classList.toggle('off', !busy && off.length > 0);
    const left = current && busy ? minutesLeft(current) : null;
    state.textContent = busy ? ` 작업 중${left ? ` · ${left}분` : ''}` : off.length ? ` ${off.map((w) => KIND[w.kind] ?? w.kind).join('·')} 꺼짐` : '';
    summary.title = busy ? `긴 작업 중: ${current?.reason ?? ''}` : off.length ? '꺼진 작업자가 있어요' : '집 PC: 새 작업을 받을 수 있어요';
    const flag: HTMLElement[] = [];
    if (current) {
      const status = busy
        ? h('p', { class: 'st-status' }, h('b', {}, '긴 작업 중'), ` · ${current?.reason || '작업'}`,
            left ? h('small', {}, ` 약 ${left}분 뒤 자동 해제`) : null,
            h('small', {}, current?.set_by === 'script' ? ' (집 PC 명령이 켬)' : ' (화면에서 켬)'))
        : h('p', { class: 'st-status' }, h('b', {}, '사용 가능'), ' · 방·가구 작업을 바로 처리해요');
      const act = (fn: () => Promise<void>) => async () => {
        list.querySelectorAll('button').forEach((b) => ((b as HTMLButtonElement).disabled = true));
        try { await fn(); await refresh(); } catch (e) { alert((e as Error).message); }
      };
      const actions = busy
        ? [h('button', { type: 'button', onclick: act(() => clearBusy()) }, '지금 해제', h('small', {}, '대기 중인 작업을 바로 처리해요'))]
        : [30, 60, 120, 240].map((m) =>
            h('button', { type: 'button', onclick: act(() => setBusy(m, '화면에서 표시한 긴 작업')) },
              `긴 작업 중으로 표시 · ${m < 60 ? `${m}분` : `${m / 60}시간`}`));
      flag.push(h('p', { class: 'st-sec' }, '긴 작업 표시'), status, ...actions,
        h('p', { class: 'hint' },
          '켜 두면 집 PC가 새 방·가구 작업을 가져가지 않고 대기열에 둬요. 처리 중인 작업은 끝까지 하고, 시간이 지나면 저절로 풀려요. 영상 재구성·방 메시·3DGS처럼 GPU를 오래 쓰는 작업 전에 켜세요.'));
    }
    list.replaceChildren(...workerSection(), ...flag);
  }

  async function refresh() {
    [current, workers] = await Promise.all([getStation(), listWorkers()]);
    root.hidden = current === null && workers === null;
    render();
    window.dispatchEvent(new CustomEvent('station', { detail: current }));
    clearTimeout(timer);
    timer = window.setTimeout(refresh, 15_000);
  }

  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
  document.addEventListener('click', (e) => { if (root.open && !root.contains(e.target as Node)) root.open = false; });
  refresh();
  return { refresh };
}
