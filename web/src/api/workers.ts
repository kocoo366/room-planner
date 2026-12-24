// Worker status + health check (supabase/006_worker_status.sql). Workers write a heartbeat every 30 s; the web can
// only set check_requested_at, and the worker answers in check_result within ~3 s (also while a job runs).
import { supabase } from './client';

export interface CheckPart { ok: boolean; ms?: number; error?: string; [k: string]: unknown }
export interface CheckResult {
  ok: boolean;
  at: string;
  db?: CheckPart;
  storage?: CheckPart;
  gpu?: CheckPart & { gpu?: string | null; free_gb?: number; total_gb?: number };
  disk?: CheckPart & { free_gb?: number };
  loop?: { ok: boolean; seconds_since_pass: number; job: string | null; job_seconds: number | null; paused: string | null };
  version?: string | null;
  uptime_min?: number;
}
export interface WorkerRow {
  id: string;
  station: string | null;
  kind: 'room' | 'furniture' | 'other';
  handlers: string[] | null;
  host: string | null;
  version: string | null;
  started_at: string | null;
  last_seen: string | null;
  job_id: string | null;
  job_type: string | null;
  job_started: string | null;
  check_requested_at: string | null;
  check_answered_at: string | null;
  check_result: CheckResult | null;
}

export const ALIVE_MS = 90_000; // heartbeat every 30 s: three missed beats = off

/** null = table missing (006 not run) or unreadable -> the menu hides the section. */
export async function listWorkers(): Promise<WorkerRow[] | null> {
  const { data, error } = await supabase().from('worker_status').select('*').order('id');
  if (error) return null;
  return data as WorkerRow[];
}

export function isAlive(w: WorkerRow, now = Date.now()): boolean {
  return !!w.last_seen && now - new Date(w.last_seen).getTime() < ALIVE_MS;
}

/** Ask the worker for a health check and wait for its answer (null = no answer within timeoutMs). Compares the
 * answer stamp with the one before the request, not with this browser's clock (the PCs' clocks may differ). */
export async function healthCheck(id: string, timeoutMs = 12_000): Promise<WorkerRow | null> {
  const { data: before } = await supabase().from('worker_status').select('check_answered_at').eq('id', id).maybeSingle();
  const prev = (before as { check_answered_at: string | null } | null)?.check_answered_at ?? null;
  const { error } = await supabase().from('worker_status').update({ check_requested_at: new Date().toISOString() }).eq('id', id);
  if (error) throw new Error(`상태 확인을 요청하지 못했습니다: ${error.message}`);
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    await new Promise((r) => setTimeout(r, 1000));
    const { data } = await supabase().from('worker_status').select('*').eq('id', id).maybeSingle();
    const w = data as WorkerRow | null;
    if (w?.check_answered_at && w.check_answered_at !== prev) return w;
  }
  return null;
}
