// 12/26 (user: after [집 PC로 보내기] the job lists stayed empty for ~2 min): captures sent from the web import
// are listed as "집 PC로 보내는 중" until 집 PC has uploaded their photos (a job with params.group.room = tag exists).
// Kept in this browser only (localStorage); a capture with no job after a day is dropped.
import { supabase } from '../api/client';

const KEY = 'rp.cameraPending';
const MAX_AGE_MS = 864e5;

export interface SentCapture { tag: string; label: string; at: number }

function read(): SentCapture[] {
  try { return (JSON.parse(localStorage.getItem(KEY) || '[]') as SentCapture[]).filter((c) => Date.now() - c.at < MAX_AGE_MS); } catch { return []; }
}
function write(list: SentCapture[]): void { localStorage.setItem(KEY, JSON.stringify(list)); }

export function addSentCapture(c: SentCapture): void {
  write([...read().filter((x) => x.tag !== c.tag), c]);
}

/** Captures still waiting for 집 PC (those that got their room_layout job are dropped here). */
export async function pendingCaptures(): Promise<SentCapture[]> {
  const list = read();
  if (!list.length) return list;
  const since = new Date(Math.min(...list.map((c) => c.at)) - 60_000).toISOString();
  const { data, error } = await supabase().from('jobs').select('params').eq('type', 'room_layout').gte('created_at', since).limit(200);
  if (error) return list;
  const arrived = new Set((data ?? []).map((j) => ((j.params as { group?: { room?: string } } | null)?.group?.room) ?? ''));
  const left = list.filter((c) => !arrived.has(c.tag));
  if (left.length !== list.length) write(left);
  return left;
}

export const SENT_STATUS = '집 PC가 받아서 사진 속 사람을 지우는 중 (1~3분, 집 PC가 켜져 있어야 해요)';
