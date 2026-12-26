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

export async function listRooms(limit = 60): Promise<RoomRow[]> {
  const { data, error } = await supabase().from('rooms').select('*').order('created_at', { ascending: false }).limit(limit);
  if (error) throw new Error(`방 목록 조회 실패: ${error.message}`);
  return (data as RoomRow[]).filter((r) => !(r.room as RoomJson & { deleted?: boolean }).deleted);
}

/**
 * Delete = hide (anon may not delete rows, by design of the RLS in supabase/001_init.sql): the room is
 * marked deleted and no longer listed; its files stay in storage until a cleanup. Undo = clear the flag.
 */
export async function deleteRoom(row: RoomRow): Promise<void> {
  const room = { ...row.room, deleted: true, deleted_at: new Date().toISOString() };
  const { error } = await supabase().from('rooms').update({ room }).eq('id', row.id);
  if (error) throw new Error(`방 삭제 실패: ${error.message}`);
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

/** One room, fresh from the server (12/26: 3DGS request status). */
export async function getRoom(id: string): Promise<RoomRow | null> {
  const { data, error } = await supabase().from('rooms').select('*').eq('id', id).maybeSingle();
  if (error) throw new Error(`방을 불러오지 못했습니다: ${error.message}`);
  return (data as RoomRow) ?? null;
}
