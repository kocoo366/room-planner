// T05 furniture registration: 1 photo + name + category + dims (blank = 048 default) -> furniture3d job.
import { createJob, type Job } from '../api/client';
import { newFolderId, uploadInputs } from '../api/upload';
import { fileButton, h } from '../shared/dom';
import { CATEGORIES, defaultDims, type Category, type Dims } from '../shared/furniture-defaults';
import { shrinkPhoto, type Shrunk } from '../shared/image';
import { openPanoPicker } from './pano-pick';

export function mountFurnitureRegister(root: HTMLElement, onJob: (job: Job) => void): void {
  const status = h('div', { class: 'status' });
  let photo: Shrunk | null = null;
  let busy = false;
  const preview = h('div', { class: 'thumbs big' });

  const nameInput = h('input', { type: 'text', maxlength: '40', placeholder: '예: 회의 테이블' });
  const catSelect = h('select', {}, ...CATEGORIES.map((c) => h('option', { value: c.id }, c.label)));
  const dimInputs = {
    w: h('input', { type: 'number', min: '1', max: '500', step: '1', inputmode: 'numeric' }),
    d: h('input', { type: 'number', min: '1', max: '500', step: '1', inputmode: 'numeric' }),
    h: h('input', { type: 'number', min: '1', max: '500', step: '1', inputmode: 'numeric' }),
  };

  const defaultNote = h('div', { class: 'hint' });
  function showDefaults() {
    const d = defaultDims(catSelect.value as Category);
    for (const k of ['w', 'd', 'h'] as const) dimInputs[k].placeholder = `기본 ${Math.round(d[k] * 100)}`;
    const n = CATEGORIES.find((c) => c.id === catSelect.value)?.n ?? 0;
    defaultNote.textContent = n
      ? `비워 두면 기본값을 써요. 기본값 = 실제 사무실 3D 스캔(AI Hub 048) ${n}개의 중간값. 줄자로 재서 넣으면 더 정확해요.`
      : '이 종류는 스캔 자료가 없어 임시 기본값을 써요. 가능하면 직접 재서 넣어 주세요.';
  }
  catSelect.addEventListener('change', () => {
    // 12/23 bug: the 360 pick guessed depth with the category chosen at pick time (default desk) ->
    // a chair got desk's depth ratio. Re-guess it on change unless the user typed their own depth.
    if (tripodCm && dimInputs.d.value === String(tripodCm.d)) {
      const def = defaultDims(catSelect.value as Category);
      tripodCm.d = Math.round(tripodCm.w * def.d / def.w);
      dimInputs.d.value = String(tripodCm.d);
    }
    const note = defaultNote.textContent;
    showDefaults();
    if (tripodCm) defaultNote.textContent = note; // keep the 360 explanation
  });
  showDefaults();

  async function setPhoto(files: File[]) {
    if (busy) return;
    busy = true;
    try {
      photo = await shrinkPhoto(files[0]);
      if (files[0].name !== 'pano-crop.jpg') tripodCm = null; // a normal photo replaces the 360 pick
      preview.replaceChildren(h('img', { src: photo.thumb }));
      status.textContent = '';
    } catch (e) {
      status.textContent = `사진을 읽지 못했습니다: ${(e as Error).message}`;
    } finally {
      busy = false;
    }
  }

  // 12/22: 360 photo on a tripod -> pick the item, size from the tripod height (no tape)
  let tripodCm: Record<'w' | 'd' | 'h', number> | null = null;
  let tripodH = 0;
  let tripodView: unknown = null;
  const panoInput = h('input', { type: 'file', accept: 'image/jpeg,image/*', style: 'display:none' });
  panoInput.addEventListener('change', async () => {
    const f = panoInput.files?.[0];
    panoInput.value = '';
    if (!f) return;
    const ratio = () => { const d = defaultDims(catSelect.value as Category); return d.d / d.w; };
    const pick = await openPanoPicker(f, ratio);
    if (!pick) return;
    await setPhoto([pick.photo]);
    tripodCm = { w: Math.round(pick.dims.w * 100), d: Math.round(pick.dims.d * 100), h: Math.round(pick.dims.h * 100) };
    tripodH = pick.tripod;
    tripodView = pick.view;
    for (const k of ['w', 'd', 'h'] as const) dimInputs[k].value = String(tripodCm[k]);
    defaultNote.textContent = `360 사진에서 잰 대략의 크기예요 (삼각대 ${pick.tripod.toFixed(2)} m 기준). 그대로 두면 3D 만들 때 가구 윤곽으로 다시 재서 맞춰요 (전선 등 제외, 깊이는 종류별 비율로 추정). 직접 고치면 고친 값을 써요.`;
    status.textContent = '';
  });
  const panoBtn = h('button', { type: 'button', class: 'btn', onclick: () => panoInput.click() }, '🌐 360 사진에서 고르기');

  async function submit() {
    if (busy) return;
    if (!photo) {
      status.textContent = '가구 사진을 먼저 찍거나 선택하세요';
      return;
    }
    const category = catSelect.value as Category;
    const def = defaultDims(category);
    const dims: Dims = { ...def };
    let userCount = 0;
    for (const k of ['w', 'd', 'h'] as const) {
      const v = dimInputs[k].value.trim();
      if (!v) continue;
      const cm = Number(v);
      if (!(cm >= 1 && cm <= 500)) {
        status.textContent = '치수는 1~500cm 사이로 입력하세요';
        return;
      }
      dims[k] = Math.round(cm) / 100;
      userCount++;
    }
    const label = CATEGORIES.find((c) => c.id === category)!.label;
    busy = true;
    try {
      const folder = newFolderId();
      const paths = await uploadInputs([{ path: `${folder}/photo.jpg`, blob: photo.blob }], () => (status.textContent = '업로드 중...'));
      const job = await createJob(
        'furniture3d',
        {
          name: nameInput.value.trim() || label,
          category,
          dims_m: dims,
          // any default used -> prior; untouched 360 measurement -> tripod_360
          dims_source: tripodCm && (['w', 'd', 'h'] as const).every((k) => Number(dimInputs[k].value) === tripodCm![k])
            ? 'tripod_360' : userCount === 3 ? 'user' : 'prior_048',
          ...(tripodCm ? { tripod_height_m: tripodH, pano_view: tripodView, depth_ratio: defaultDims(category).d / defaultDims(category).w } : {}),
        },
        paths,
      );
      status.textContent = `올렸어요 ✓ 3D로 만드는 중이에요 (${dims.w}×${dims.d}×${dims.h} m, 3~4분).`;
      onJob(job);
      photo = null;
      preview.replaceChildren();
      nameInput.value = '';
      for (const k of ['w', 'd', 'h'] as const) dimInputs[k].value = '';
      tripodCm = null;
      showDefaults();
    } catch (e) {
      status.textContent = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  root.replaceChildren(
    h('h2', {}, '가구 추가'),
    h('p', { class: 'hint big' }, '사진 1장과 크기를 넣으면 3D 가구를 만들어요. Colab 작업자에서 3~4분 걸리고, 다 되면 [가구 놓기] 목록과 [내 공간]에 나타나요.'),
    h('section', { class: 'row step-card' },
      h('div', { class: 'row-head' }, h('span', { class: 'num' }, '1'), '사진'),
      h('ul', { class: 'guide' },
        h('li', {}, '가구 전체가 정면(조금 비스듬히도 좋아요)에서 보이게 1장. 배경이 단순할수록 좋아요.'),
        h('li', {}, '사람 얼굴이나 문서가 찍히지 않게 해 주세요.')),
      h('div', { class: 'actions' }, fileButton('📷 카메라로 찍기', { capture: true }, setPhoto), fileButton('🖼 파일에서 선택', {}, setPhoto), panoBtn, panoInput),
      h('p', { class: 'hint' }, '줄자 없이 크기까지: 삼각대(360 카메라)를 가구 앞 1.5~2 m에 두고 방 찍을 때처럼 한 장 → [360 사진에서 고르기]에서 가구를 네모로 감싸면 크기가 나와요.'),
      preview),
    h('section', { class: 'row step-card' },
      h('div', { class: 'row-head' }, h('span', { class: 'num' }, '2'), '이름과 종류'),
      h('label', { class: 'field' }, '이름 ', nameInput),
      h('label', { class: 'field' }, '종류 ', catSelect)),
    h('section', { class: 'row step-card' },
      h('div', { class: 'row-head' }, h('span', { class: 'num' }, '3'), '크기 (cm)'),
      h('div', { class: 'field' },
        h('label', {}, '가로 ', dimInputs.w),
        h('label', {}, '깊이 ', dimInputs.d),
        h('label', {}, '높이 ', dimInputs.h)),
      defaultNote),
    h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn primary big', onclick: submit }, '3D 가구 만들기')),
    status,
  );
}
