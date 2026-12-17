// Furniture categories (contract enum) + default dims in meters.
// Defaults = medians of AI Hub 048 office scans (scripts/aihub_048_stats.py -> data/derived/furniture_dims.json, T10).
import dims048 from '../../../data/derived/furniture_dims.json';

export type Category = 'desk' | 'table' | 'chair' | 'storage' | 'sofa' | 'partition' | 'other';
export interface Dims {
  w: number;
  d: number;
  h: number;
}

const prior = dims048.categories as Partial<Record<Category, Dims & { n: number }>>;
const LABELS: [Category, string][] = [
  ['desk', '책상'], ['table', '테이블'], ['chair', '의자'], ['storage', '수납장'], ['sofa', '소파'], ['partition', '파티션'], ['other', '기타'],
];
const FALLBACK: Dims = { w: 1.0, d: 0.5, h: 1.0 }; // 'other': no 048 class

export const CATEGORIES: { id: Category; label: string; dims: Dims; n: number }[] = LABELS.map(([id, label]) => {
  const p = prior[id];
  return { id, label, dims: p ? { w: p.w, d: p.d, h: p.h } : { ...FALLBACK }, n: p?.n ?? 0 };
});

export function defaultDims(c: Category): Dims {
  return { ...CATEGORIES.find((x) => x.id === c)!.dims };
}
