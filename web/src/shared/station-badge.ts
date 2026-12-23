// Top bar badge "노트북": free (green) / busy with a long job (orange, reason + minutes left).
// Tap -> small menu: mark busy for 30 min .. 4 h, or free it now. Polls every 15 s; other parts listen to
// the 'station' window event (jobs panel note). Hidden when the table is missing (supabase/004 not run).
import { clearBusy, getStation, isBusy, setBusy, type Station } from '../api/station';
import { h } from './dom';

let current: Station | null = null;
export const stationBusy = () => isBusy(current);

function minutesLeft(s: Station): number | null {
  return s.until ? Math.max(1, Math.round((new Date(s.until).getTime() - Date.now()) / 60_000)) : null;
}

export function mountStationBadge(root: HTMLDetailsElement) {
  const dot = h('span', { class: 'st-dot' });
  const who = h('span', { class: 'st-who' }, '노트북');
  const state = h('span', { class: 'st-state' });
  const label = h('span', { class: 'st-label' }, who, state);
  const summary = h('summary', { class: 'st-pill', title: '집 노트북 작업 상태' }, dot, label);
  const list = h('div', { class: 'menu-list station-list' });
  root.replaceChildren(summary, list);
  root.hidden = true;
  let timer: number | undefined;

  function render() {
    const busy = isBusy(current);
    root.classList.toggle('busy', busy);
    const left = current && busy ? minutesLeft(current) : null;
    state.textContent = busy ? ` 작업 중${left ? ` · ${left}분` : ''}` : '';
    summary.title = busy ? `긴 작업 중: ${current?.reason ?? ''}` : '노트북: 새 작업을 받을 수 있어요';
    const status = busy
      ? h('p', { class: 'st-status' }, h('b', {}, '긴 작업 중'), ` · ${current?.reason || '작업'}`,
          left ? h('small', {}, ` 약 ${left}분 뒤 자동 해제`) : null,
          h('small', {}, current?.set_by === 'script' ? ' (노트북 명령이 켬)' : ' (화면에서 켬)'))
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
    list.replaceChildren(
      status,
      ...actions,
      h('p', { class: 'hint' },
        '켜 두면 노트북이 새 방·가구 작업을 가져가지 않고 대기열에 둬요. 처리 중인 작업은 끝까지 하고, 시간이 지나면 저절로 풀려요. 영상 재구성·방 메시·3DGS처럼 GPU를 오래 쓰는 작업 전에 켜세요.'),
    );
  }

  async function refresh() {
    current = await getStation();
    root.hidden = current === null;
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
