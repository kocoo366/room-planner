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

export function mountRoomCapture(root: HTMLElement, onJob: (job: Job) => void, onDrawNew?: () => void): void {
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
  const panoShape = h('select', {},
    h('option', { value: 'auto' }, '자동 (기둥·꺾인 벽도 찾음, 권장)'),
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
      const params: Record<string, unknown> = { capture: mode, camera_height_m: camH, room_shape: mode === 'pano' ? panoShape.value : shapeSelect.value };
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
      status.textContent = `올렸어요 ✓ 방을 만드는 중이에요 (1~2분). 완성되면 [내 공간]에 나타나요.`;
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
  const panoUpload = h(
    'details',
    {},
    h('summary', {}, '360 사진 파일을 직접 올리기'),
    h('div', { class: 'hint' }, '카메라 내 스티칭을 켠 360° 사진(.jpg, 가로:세로 = 2:1)만 됩니다. .insp 파일은 안 돼요.'),
    h('label', { class: 'field' }, '방 모양 ', panoShape),
    h('label', { class: 'field' }, '카메라 높이 (m, 바닥에서 렌즈 중심까지) ', tripodInput),
    h(
      'div',
      { class: 'actions' },
      fileButton('🖼 360 사진 선택', {}, async (f) => {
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
      h('button', { type: 'button', class: 'btn primary', onclick: () => submit('pano') }, '올리고 방 만들기'),
    ),
  );
  root.replaceChildren(
    h('h2', {}, '새 방 만들기'),
    h('p', { class: 'hint big' }, '방법을 하나 고르세요. 360 카메라가 가장 정확하고 빨라요.'),
    h('section', { class: 'method rec' },
      h('div', { class: 'method-head' }, h('span', { class: 'method-ico' }, '◎'), h('b', {}, '360 카메라로 찍기'), h('span', { class: 'tag ok' }, '추천')),
      h('ol', { class: 'steps-v' },
        h('li', {}, h('b', {}, '찍기 '), '삼각대에 카메라를 세우고(렌즈 높이 약 1.4 m) 방 가운데에서 1장. ㄱ·ㄷ자 방은 사각형 구역마다 마주 보는 모서리에서 2장씩.'),
        h('li', {}, h('b', {}, '영상 찍기 (선택) '), '사진을 찍은 뒤 10분 안에, 카메라를 손에 들고 360 영상을 찍어요. 벽을 따라 한 바퀴를 천천히 돌고, 방 가운데를 한 번 지나가면 충분해요 (작은 방은 1분 안팎, 사람이 안 나오게). 같은 곳을 여러 번 돌거나 한자리에 오래 서 있어도 결과는 좋아지지 않고 처리만 길어져요. 영상이 있으면 방을 걸어 다니는 3D 메시와 [기존 가구 보이기]가 생겨요.'),
        h('li', {}, h('b', {}, '연결 '), '카메라를 PC에 USB로 꽂고 카메라 화면에서 "파일 전송"을 고릅니다.'),
        h('li', {}, h('b', {}, '기다리기 '), 'PC의 가져오기 프로그램이 사진을 올리고 방을 만들어요 (한 장에 약 20초). 완성되면 [내 공간]에 카드로 나타나요. 영상은 처리 PC로 넘어가 3D 메시가 만들어지고, 카드에 "3D 메시 만드는 중"이 보여요 (수십 분).')),
      h('div', { class: 'hint' }, '가져오기 프로그램: 카메라를 꽂는 PC에서 ', h('code', {}, '.venv\\Scripts\\python.exe scripts\\import_360.py'), ' 실행 (worker/README.md)'),
      panoUpload),
    h('section', { class: 'method' },
      h('div', { class: 'method-head' }, h('span', { class: 'method-ico' }, '✎'), h('b', {}, '직접 그리기')),
      h('div', { class: 'hint' }, '4 × 3 m 방에서 시작해 벽을 눌러 실제 길이를 넣어요. 사진이 없을 때 쓰세요.'),
      h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn', onclick: () => onDrawNew?.() }, '빈 방에서 시작'))),
    h('details', { class: 'method' },
      h('summary', {}, h('span', { class: 'method-ico' }, '▢'), ' 태블릿·휴대폰으로 찍기 (보조, 정확도 낮음)'),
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
    ),
    status,
  );
}
