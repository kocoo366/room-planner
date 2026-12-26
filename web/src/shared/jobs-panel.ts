// Recent jobs list with status; polls every 3 s while any job is pending/running.
import { supabase, type Job } from '../api/client';
import { h } from './dom';
import { pendingCaptures, SENT_STATUS } from './sent-captures';
import { stationBusy } from './station-badge';

const TYPE_LABEL: Record<string, string> = { ping: '연결 테스트', furniture3d: '가구 3D', room_layout: '방 만들기' };
const STATUS_LABEL: Record<string, string> = { pending: '⏳ 대기 중', running: '⚙ 처리 중', done: '✓ 완료', error: '✕ 오류' };

export function mountJobsPanel(root: HTMLElement) {
  const list = h('ul', { class: 'jobs' });
  const note = h('p', { class: 'hint warn-text', hidden: true }, '집 PC가 긴 작업 중이라, 대기 중인 방·가구 작업은 그 작업이 끝난 뒤 처리돼요.');
  let anyPending = false;
  const showNote = () => { note.hidden = !(anyPending && stationBusy()); };
  window.addEventListener('station', showNote);
  window.addEventListener('rp-jobs', () => void refresh());
  let timer: number | undefined;

  async function refresh() {
    const { data, error } = await supabase()
      .from('jobs')
      .select('id,type,status,params,error,created_at')
      .neq('type', 'ping')
      .order('created_at', { ascending: false })
      .limit(8);
    if (error) {
      list.replaceChildren(h('li', {}, `작업 목록을 불러오지 못했습니다: ${error.message}`));
      return;
    }
    const jobs = ((data ?? []) as Job[]).filter((j) => (j.params as { mode?: string })?.mode !== 'transfer'); // file transfers are not work items
    const sent = await pendingCaptures();
    list.replaceChildren(
      ...sent.map((c) => h('li', { class: 'job pending' }, h('span', {}, `${new Date(c.at).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' })} 집 PC로 보냄 · ${c.label}`), h('span', {}, SENT_STATUS))),
      ...(jobs.length ? jobs : []).map((j) => {
        const name = (j.params?.name as string) || '';
        const t = new Date(j.created_at).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' });
        return h(
          'li',
          { class: `job ${j.status}` },
          h('span', {}, `${t} ${TYPE_LABEL[j.type] ?? j.type}${name ? ` · ${name}` : ''}`),
          h('span', { title: j.error ?? '' }, STATUS_LABEL[j.status] ?? j.status),
        );
      }),
    );
    if (!jobs.length && !sent.length) list.replaceChildren(h('li', {}, '아직 작업이 없습니다'));
    anyPending = jobs.some((j) => j.status === 'pending');
    showNote();
    clearTimeout(timer);
    if (sent.length || jobs.some((j) => j.status === 'pending' || j.status === 'running')) timer = window.setTimeout(refresh, 3000);
  }

  root.replaceChildren(h('h3', {}, '최근 작업'), note, list);
  refresh();
  return { refresh };
}
