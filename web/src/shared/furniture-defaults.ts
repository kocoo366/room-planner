// Furniture categories (contract enum) + default dims in meters.
// TEMP: medians from the 6-space 048 sample (CLAUDE.md section 5). T10 replaces with data/derived/furniture_dims.json.
export type Category = 'desk' | 'table' | 'chair' | 'storage' | 'sofa' | 'partition' | 'other';
export interface Dims {
  w: number;
  d: number;
  h: number;
}

export const CATEGORIES: { id: Category; label: string; dims: Dims }[] = [
  { id: 'desk', label: '책상', dims: { w: 1.43, d: 0.78, h: 0.72 } },
  { id: 'table', label: '테이블', dims: { w: 1.8, d: 0.58, h: 0.75 } },
  { id: 'chair', label: '의자', dims: { w: 0.65, d: 0.61, h: 0.8 } },
  { id: 'storage', label: '수납장', dims: { w: 0.7, d: 0.45, h: 1.31 } },
  { id: 'sofa', label: '소파', dims: { w: 1.59, d: 0.52, h: 0.47 } },
  { id: 'partition', label: '파티션', dims: { w: 1.3, d: 0.06, h: 1.21 } },
  { id: 'other', label: '기타', dims: { w: 1.0, d: 0.5, h: 1.0 } },
];

export function defaultDims(c: Category): Dims {
  return { ...CATEGORIES.find((x) => x.id === c)!.dims };
}
