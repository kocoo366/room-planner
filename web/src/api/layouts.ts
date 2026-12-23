// furniture (read) + layouts (read/insert/update) tables, CLAUDE.md section 3.
import { supabase } from './client';

export type Category = 'desk' | 'table' | 'chair' | 'storage' | 'sofa' | 'partition' | 'other';
export interface FurnitureRow {
  id: string;
  name: string | null;
  category: Category;
  dims_m: { w: number; d: number; h: number; deleted?: boolean; generated?: { w: number; d: number; h: number } };
  glb_path: string | null;
  thumb_path: string | null;
  created_at: string;
}
export interface LayoutItem {
  furniture_id: string;
  position: [number, number, number];
  rotation_y_deg: number;
}
export interface Scene {
  version: 1;
  room_id: string;
  items: LayoutItem[];
}
export interface LayoutRow {
  id: string;
  room_id: string;
  name: string | null;
  scene: Scene;
  created_at: string;
  updated_at: string;
}

export async function listFurniture(): Promise<FurnitureRow[]> {
  const { data, error } = await supabase().from('furniture').select('*').not('glb_path', 'is', null).order('created_at', { ascending: false });
  if (error) throw new Error(`가구 목록 조회 실패: ${error.message}`);
  return (data as FurnitureRow[]).filter((f) => !f.dims_m?.deleted);
}

/** Delete = hide (anon may not delete rows): flag in dims_m, the furniture is no longer listed. */
export async function deleteFurniture(f: FurnitureRow): Promise<void> {
  const { error } = await supabase().from('furniture').update({ dims_m: { ...f.dims_m, deleted: true } }).eq('id', f.id);
  if (error) throw new Error(`가구 삭제 실패: ${error.message}`);
}

export async function listLayouts(roomId: string): Promise<LayoutRow[]> {
  const { data, error } = await supabase().from('layouts').select('*').eq('room_id', roomId).order('updated_at', { ascending: false });
  if (error) throw new Error(`배치 목록 조회 실패: ${error.message}`);
  return data as LayoutRow[];
}

export async function saveLayout(id: string | null, roomId: string, name: string, scene: Scene): Promise<LayoutRow> {
  const q = id
    ? supabase().from('layouts').update({ name, scene }).eq('id', id)
    : supabase().from('layouts').insert({ room_id: roomId, name, scene });
  const { data, error } = await q.select().single();
  if (error) throw new Error(`배치 저장 실패: ${error.message}`);
  return data as LayoutRow;
}

/** All saved layouts (home "배치한 방"). */
export async function listAllLayouts(limit = 200): Promise<LayoutRow[]> {
  const { data, error } = await supabase().from('layouts').select('*').order('updated_at', { ascending: false }).limit(limit);
  if (error) throw new Error(`배치 목록 조회 실패: ${error.message}`);
  return data as LayoutRow[];
}

/**
 * Edit a furniture's name / size (12/23 user). No new model: the GLB stays, the editor stretches it per axis
 * to dims_m (its box). The first edit keeps the generated size in dims_m.generated.
 */
export async function updateFurniture(f: FurnitureRow, patch: { name?: string; dims?: { w: number; d: number; h: number } }): Promise<FurnitureRow> {
  const row: Record<string, unknown> = {};
  if (patch.name !== undefined) row.name = patch.name;
  if (patch.dims) {
    const gen = f.dims_m.generated ?? { w: f.dims_m.w, d: f.dims_m.d, h: f.dims_m.h };
    row.dims_m = { ...f.dims_m, ...patch.dims, generated: gen };
  }
  const { data, error } = await supabase().from('furniture').update(row).eq('id', f.id).select().single();
  if (error) throw new Error(`가구 저장 실패: ${error.message}`);
  return data as FurnitureRow;
}
