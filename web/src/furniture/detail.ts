// Furniture detail + edit (12/23 user): name and size only. Changing the size does not make a new model:
// the layout editor stretches the same GLB per axis to the new box (dims_m).
import { outputUrl } from '../api/client';
import { updateFurniture, type FurnitureRow } from '../api/layouts';
import { downloadModelPng, safeName } from '../editor/export';
import { CATEGORIES } from '../shared/furniture-defaults';
import { h, sheet } from '../shared/dom';

const catLabel = (c: string) => CATEGORIES.find((x) => x.id === c)?.label ?? c;
const cm = (m: number) => Math.round(m * 100);

export function openFurnitureDetail(f: FurnitureRow, onSaved: (row: FurnitureRow) => void): void {
  const name = h('input', { type: 'text', value: f.name ?? '', placeholder: catLabel(f.category), 'aria-label': '가구 이름' });
  const num = (v: number, label: string) => h('input', { type: 'number', min: 5, max: 500, step: 1, value: cm(v), 'aria-label': label });
  const w = num(f.dims_m.w, '가로'), d = num(f.dims_m.d, '깊이'), ht = num(f.dims_m.h, '높이');
  const status = h('div', { class: 'status' });
  const save = h('button', { type: 'button', class: 'btn primary' }, '저장');
  const gen = f.dims_m.generated;
  const reset = gen
    ? h('button', { type: 'button', class: 'btn ghost', onclick: () => { w.value = String(cm(gen.w)); d.value = String(cm(gen.d)); ht.value = String(cm(gen.h)); } },
      `처음 크기로 (${cm(gen.w)}×${cm(gen.d)}×${cm(gen.h)})`)
    : '';
  const dl = h('button', { type: 'button', class: 'btn' }, '3D 파일 내려받기 (GLB)');
  dl.onclick = () => { if (f.glb_path) downloadModelPng(outputUrl(f.glb_path), `${safeName(f.name || catLabel(f.category))}.glb`, f.category !== 'other').catch((e) => (status.textContent = e.message)); };

  const close = sheet(f.name || catLabel(f.category), h('div', { class: 'fd' },
    f.thumb_path ? h('img', { class: 'fd-img', src: outputUrl(f.thumb_path), alt: '' }) : h('div', { class: 'fd-img' }),
    h('div', { class: 'fd-body' },
      h('dl', { class: 'facts' },
        h('dt', {}, '종류'), h('dd', {}, catLabel(f.category)),
        h('dt', {}, '만든 날'), h('dd', {}, new Date(f.created_at).toLocaleString('ko-KR', { year: 'numeric', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }))),
      h('label', { class: 'fd-label' }, '이름'), name,
      h('label', { class: 'fd-label' }, '크기 (cm)'),
      h('div', { class: 'fd-dims' },
        h('span', {}, '가로', w), h('span', {}, '깊이', d), h('span', {}, '높이', ht)),
      h('p', { class: 'hint' }, '크기를 바꾸면 3D 모델을 새로 만들지 않고, 같은 모델을 새 크기 상자에 맞게 늘리거나 줄여요.'),
      h('div', { class: 'actions' }, save, reset),
      h('div', { class: 'actions' }, dl),
      status)));

  save.onclick = async () => {
    const vals = [w, d, ht].map((i) => Number(i.value) / 100);
    if (vals.some((v) => !(v >= 0.05 && v <= 5))) { status.textContent = '크기는 5~500 cm로 넣어 주세요.'; return; }
    const [W, D, H] = vals;
    const same = cm(W) === cm(f.dims_m.w) && cm(D) === cm(f.dims_m.d) && cm(H) === cm(f.dims_m.h);
    save.disabled = true;
    try {
      const row = await updateFurniture(f, { name: name.value.trim(), dims: same ? undefined : { w: W, d: D, h: H } });
      onSaved(row);
      close();
    } catch (e) {
      status.textContent = (e as Error).message;
      save.disabled = false;
    }
  };
}
