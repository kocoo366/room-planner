// T05 room capture: two rows of rotate-in-place photos (protocol from T03) or one 360 panorama
// -> shrink -> upload to inputs/<folder>/{up,down}/NN.jpg -> room_layout job.
import { createJob, type Job } from '../api/client';
import { newFolderId, uploadInputs } from '../api/upload';
import { fileButton, h } from '../shared/dom';
import { shrinkAll, shrinkPhoto, type Shrunk } from '../shared/image';
import { openAutoCapture, type ShotMeta } from './auto';

const MIN_PER_ROW = 8;

interface Row {
  key: 'up' | 'down';
  title: string;
  hint: string;
  shots: (Shrunk & { meta?: ShotMeta })[];
  list: HTMLElement;
  count: HTMLElement;
}

export function mountRoomCapture(root: HTMLElement, onJob: (job: Job) => void): void {
  const status = h('div', { class: 'status' });
  let busy = false;

  const rows: Row[] = [
    { key: 'up', title: '① 위쪽 한 바퀴', hint: '태블릿을 약 20° 위로 기울여 (30° 넘지 않게), 천장과 벽이 만나는 선이 보이게', shots: [], list: h('div', { class: 'thumbs' }), count: h('span', { class: 'count' }) },
    { key: 'down', title: '② 아래쪽 한 바퀴', hint: '같은 자리·같은 높이에서 약 20° 아래로 기울여 (30° 넘지 않게), 바닥과 벽이 만나는 선이 보이게. 위·아래 사진이 눈높이 부분에서 겹쳐야 이어 붙일 수 있어요', shots: [], list: h('div', { class: 'thumbs' }), count: h('span', { class: 'count' }) },
  ];

  function renderRow(r: Row) {
    r.count.textContent = `${r.shots.length}장${r.shots.length < MIN_PER_ROW ? ` (최소 ${MIN_PER_ROW}장)` : ' ✓'}`;
    r.list.replaceChildren(
      ...r.shots.map((s, i) =>
        h('img', {
          src: s.thumb,
          title: '눌러서 삭제',
          onclick: () => {
            if (busy) return;
            r.shots.splice(i, 1);
            renderRow(r);
          },
        }),
      ),
    );
  }

  async function addShots(r: Row, files: File[], sortByTime: boolean) {
    if (busy) return;
    busy = true;
    try {
      const shots = await shrinkAll(files, (d, t) => (status.textContent = `사진 줄이는 중 ${d}/${t}`));
      // gallery multi-select order is not guaranteed -> order by capture time. Camera file names carry it
      // (IMG_20261214_160600.jpg); lastModified from the Android picker is unreliable (T07: scrambled row).
      if (sortByTime) {
        const stamped = shots.every((s) => /\d{8}_\d{6}/.test(s.name));
        shots.sort((a, b) =>
          stamped
            ? a.name.localeCompare(b.name, undefined, { numeric: true })
            : a.takenAt - b.takenAt || a.name.localeCompare(b.name, undefined, { numeric: true }),
        );
      }
      r.shots.push(...shots);
      status.textContent = '';
    } catch (e) {
      status.textContent = `사진을 읽지 못했습니다: ${(e as Error).message}`;
    } finally {
      busy = false;
      renderRow(r);
    }
  }

  const shapeSelect = h('select', {},
    h('option', { value: 'rect' }, '직사각형 (벽 4개)'),
    h('option', { value: 'free' }, '그 외 (ㄱ자·ㄷ자 등)'));
  const heightInput = h('input', { type: 'number', step: '0.05', min: '0.8', max: '2.0', value: '1.5', inputmode: 'decimal' });
  const panoShots: Shrunk[] = [];
  const tripodInput = h('input', { type: 'number', step: 0.01, min: 0.5, max: 2.5, value: localStorage.getItem('tripodH') ?? '1.4' });
  tripodInput.addEventListener('change', () => localStorage.setItem('tripodH', tripodInput.value));
  const panoInfo = h('span', { class: 'count' });

  async function submit(mode: 'frames' | 'pano') {
    if (busy) return;
    const camH = Number(mode === 'pano' ? tripodInput.value : heightInput.value);
    if (!(camH >= 0.5 && camH <= 2.5)) {
      status.textContent = mode === 'pano' ? '카메라 높이를 0.5~2.5m 사이로 입력하세요' : '태블릿 높이를 0.5~2.5m 사이로 입력하세요';
      return;
    }
    const folder = newFolderId();
    let items: { path: string; blob: Blob }[];
    if (mode === 'frames') {
      const short = rows.find((r) => r.shots.length < MIN_PER_ROW);
      if (short) {
        status.textContent = `${short.title}: 최소 ${MIN_PER_ROW}장이 필요합니다`;
        return;
      }
      items = rows.flatMap((r) => r.shots.map((s, i) => ({ path: `${folder}/${r.key}/${String(i).padStart(2, '0')}.jpg`, blob: s.blob })));
    } else {
      if (!panoShots.length) {
        status.textContent = '파노라마 사진을 선택하세요';
        return;
      }
      items = [{ path: `${folder}/pano.jpg`, blob: panoShots[0].blob }];
    }
    busy = true;
    try {
      const paths = await uploadInputs(items, (d, t) => (status.textContent = `업로드 중 ${d}/${t}`));
      const params: Record<string, unknown> = { capture: mode, camera_height_m: camH, room_shape: shapeSelect.value };
      if (mode === 'pano') params.tripod_height_m = camH; // measured tripod height (360 camera)
      if (mode === 'frames') {
        params.rows = { up: rows[0].shots.length, down: rows[1].shots.length };
        // guided capture: per-shot tilt (accelerometer) + rough yaw (preview tracking) for the stitcher
        if (rows.every((r) => r.shots.every((s) => s.meta))) {
          params.guided = true;
          params.shots = { up: rows[0].shots.map((s) => s.meta), down: rows[1].shots.map((s) => s.meta) };
        }
      }
      const job = await createJob('room_layout', params, paths);
      status.textContent = `작업 등록 완료 ✓ (사진 ${paths.length}장)`;
      onJob(job);
      rows.forEach((r) => (r.shots = []));
      rows.forEach(renderRow);
      panoShots.length = 0;
      panoInfo.textContent = '';
    } catch (e) {
      status.textContent = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  rows.forEach(renderRow);
  const autoBtn = h('button', {
    type: 'button', class: 'btn primary big',
    onclick: () => {
      if (busy) return;
      openAutoCapture((res) => {
        rows[0].shots = res.up;
        rows[1].shots = res.down;
        rows.forEach(renderRow);
        status.textContent = `자동 촬영 완료: 위 ${res.up.length}장, 아래 ${res.down.length}장. 태블릿 높이를 확인하고 업로드하세요.`;
      });
    },
  }, '📷 자동 촬영 시작 (추천)');
  root.replaceChildren(
    h('h2', {}, '방 촬영'),
    h('section', { class: 'row' },
      h('div', { class: 'hint' }, '방 가운데쯤에 서서 태블릿을 세로로 가슴 높이에 드세요. 화면 안내대로 위로 한 바퀴, 아래로 한 바퀴 천천히 돌면 자동으로 찍힙니다.'),
      h('div', { class: 'actions' }, autoBtn)),
    h('h3', {}, '직접 찍기 / 갤러리에서 고르기'),
    h(
      'ul',
      { class: 'guide' },
      h('li', {}, '방에서 벽과 최대한 떨어진 곳에 서세요 (가구 옆도 괜찮아요).'),
      h('li', {}, '태블릿을 세로로, 가슴 높이에 들고, 확대 없이(1x) 찍습니다.'),
      h('li', {}, '태블릿이 그 자리에 머물도록 발을 옮기며 시계 방향으로 돌고, 앞 사진과 절반쯤 겹치게 찍습니다 (한 바퀴 약 12~15장).'),
    ),
    ...rows.map((r) =>
      h(
        'section',
        { class: 'row' },
        h('div', { class: 'row-head' }, h('b', {}, r.title), ' ', r.count),
        h('div', { class: 'hint' }, r.hint),
        h(
          'div',
          { class: 'actions' },
          fileButton('📷 카메라로 찍기', { capture: true }, (f) => addShots(r, f, false)),
          fileButton('🖼 갤러리에서 선택', { multiple: true }, (f) => addShots(r, f, true)),
          h('button', { type: 'button', class: 'btn ghost', onclick: () => { if (!busy) { r.shots = []; renderRow(r); } } }, '전체 지우기'),
        ),
        r.list,
      ),
    ),
    h('label', { class: 'field' }, '방 모양 ', shapeSelect),
    h('label', { class: 'field' }, '태블릿 높이 (m, 바닥에서 렌즈까지) ', heightInput),
    h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn primary', onclick: () => submit('frames') }, '업로드하고 방 만들기')),
    h(
      'details',
      {},
      h('summary', {}, '360° 카메라 사진 1장으로 올리기'),
      h('div', { class: 'hint' }, '카메라 내 스티칭을 켠 360° 사진(.jpg, 가로:세로 = 2:1)만 됩니다. .insp 파일은 안 돼요.'),
      h('label', { class: 'field' }, '카메라 높이 (m, 바닥에서 렌즈 중심까지) ', tripodInput),
      h(
        'div',
        { class: 'actions' },
        fileButton('🖼 파노라마 선택', {}, async (f) => {
          if (busy) return;
          busy = true;
          try {
            panoShots.splice(0, panoShots.length, await shrinkPhoto(f[0], 4096, 0.9)); // keep detail for the textured room
            const p = panoShots[0];
            const ratio = p.width / p.height;
            panoInfo.textContent = `${p.width}×${p.height}${Math.abs(ratio - 2) > 0.1 ? ' ⚠ 2:1이 아님' : ' ✓'}`;
          } finally {
            busy = false;
          }
        }),
        panoInfo,
        h('button', { type: 'button', class: 'btn', onclick: () => submit('pano') }, '파노라마로 올리기'),
      ),
    ),
    status,
  );
}
