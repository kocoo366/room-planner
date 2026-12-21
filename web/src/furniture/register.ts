// T05 furniture registration: 1 photo + name + category + dims (blank = 048 default) -> furniture3d job.
import { createJob, type Job } from '../api/client';
import { newFolderId, uploadInputs } from '../api/upload';
import { fileButton, h } from '../shared/dom';
import { CATEGORIES, defaultDims, type Category, type Dims } from '../shared/furniture-defaults';
import { shrinkPhoto, type Shrunk } from '../shared/image';
import { takeCameraShot, useSystemCamera } from '../shared/camera-shot';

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
      ? `기본값 = 실제 사무실 3D 스캔(AI Hub 048) ${n}개의 중간값. 줄자로 재서 넣으면 더 정확해요.`
      : '이 종류는 스캔 자료가 없어 임시 기본값을 써요. 가능하면 직접 재서 넣어 주세요.';
  }
  catSelect.addEventListener('change', showDefaults);
  showDefaults();

  async function setPhoto(files: File[]) {
    if (busy) return;
    busy = true;
    try {
      photo = await shrinkPhoto(files[0]);
      preview.replaceChildren(h('img', { src: photo.thumb }));
      status.textContent = '';
    } catch (e) {
      status.textContent = `사진을 읽지 못했습니다: ${(e as Error).message}`;
    } finally {
      busy = false;
    }
  }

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
          dims_source: userCount === 3 ? 'user' : 'prior_048', // any default used -> prior
        },
        paths,
      );
      status.textContent = `작업 등록 완료 ✓ (${dims.w}×${dims.d}×${dims.h}m)`;
      onJob(job);
      photo = null;
      preview.replaceChildren();
      nameInput.value = '';
      for (const k of ['w', 'd', 'h'] as const) dimInputs[k].value = '';
    } catch (e) {
      status.textContent = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  root.replaceChildren(
    h('h2', {}, '가구 등록'),
    h('ul', { class: 'guide' }, h('li', {}, '가구 전체가 정면에서 보이게 1장 찍으세요. 배경이 단순할수록 좋습니다.'), h('li', {}, '사람 얼굴이나 문서가 찍히지 않게 해 주세요.')),
    h('div', { class: 'actions' },
      useSystemCamera()
        ? fileButton('📷 카메라로 찍기', { capture: true }, setPhoto)
        : h('button', { type: 'button', class: 'btn', onclick: async () => { const f = await takeCameraShot(); if (f) setPhoto([f]); } }, '📷 카메라로 찍기'),
      fileButton(useSystemCamera() ? '🖼 갤러리에서 선택' : '🖼 사진 파일 선택', {}, setPhoto)),
    preview,
    h('label', { class: 'field' }, '이름 ', nameInput),
    h('label', { class: 'field' }, '종류 ', catSelect),
    h(
      'div',
      { class: 'field' },
      '치수 (cm, 비우면 기본값) ',
      h('label', {}, '가로 ', dimInputs.w),
      h('label', {}, '깊이 ', dimInputs.d),
      h('label', {}, '높이 ', dimInputs.h),
      defaultNote,
    ),
    h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn primary', onclick: submit }, '업로드하고 3D 만들기')),
    status,
  );
}
