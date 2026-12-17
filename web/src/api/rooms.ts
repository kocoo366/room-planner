// rooms table (CLAUDE.md section 3): list / load / save room.json. anon may select, insert, update (RLS).
import { supabase } from './client';
import type { RoomJson } from '../room/model';

export interface RoomRow {
  id: string;
  job_id: string | null;
  name: string | null;
  room: RoomJson;
  created_at: string;
  updated_at: string;
}

export async function listRooms(limit = 30): Promise<RoomRow[]> {
  const { data, error } = await supabase().from('rooms').select('*').order('created_at', { ascending: false }).limit(limit);
  if (error) throw new Error(`방 목록 조회 실패: ${error.message}`);
  return data as RoomRow[];
}

export async function saveRoom(id: string, room: RoomJson, name?: string): Promise<RoomRow> {
  const patch: Record<string, unknown> = { room };
  if (name !== undefined) patch.name = name;
  const { data, error } = await supabase().from('rooms').update(patch).eq('id', id).select().single();
  if (error) throw new Error(`방 저장 실패: ${error.message}`);
  return data as RoomRow;
}

export async function createRoom(room: RoomJson, name: string): Promise<RoomRow> {
  const { data, error } = await supabase().from('rooms').insert({ room, name }).select().single();
  if (error) throw new Error(`방 만들기 실패: ${error.message}`);
  return data as RoomRow;
}
