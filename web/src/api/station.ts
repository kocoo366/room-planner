// Laptop busy flag (supabase/004_station.sql). While on, the laptop workers take no new jobs; they wait in the queue.
import { supabase } from './client';

export interface Station {
  id: string;
  paused: boolean;
  reason: string | null;
  until: string | null;
  set_by: string | null;
  updated_at: string;
}

/** null = table missing (SQL not run) or unreadable -> the UI hides the badge. */
export async function getStation(id = 'laptop'): Promise<Station | null> {
  const { data, error } = await supabase().from('station').select('*').eq('id', id).maybeSingle();
  if (error) return null;
  return (data as Station) ?? null;
}

/** Busy only while `until` is in the future (the pause runs out by itself). */
export function isBusy(s: Station | null): boolean {
  return !!s && s.paused && (!s.until || new Date(s.until).getTime() > Date.now());
}

export async function setBusy(minutes: number, reason: string, id = 'laptop'): Promise<void> {
  const until = new Date(Date.now() + minutes * 60_000).toISOString();
  const { error } = await supabase().from('station').update({ paused: true, reason, until, set_by: 'web' }).eq('id', id);
  if (error) throw new Error(`집 PC 상태를 바꾸지 못했습니다: ${error.message}`);
}

export async function clearBusy(id = 'laptop'): Promise<void> {
  const { error } = await supabase().from('station').update({ paused: false, until: null, set_by: null }).eq('id', id);
  if (error) throw new Error(`집 PC 상태를 바꾸지 못했습니다: ${error.message}`);
}
