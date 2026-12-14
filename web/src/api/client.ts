// Supabase job queue client (CLAUDE.md section 3): ① create job ④ poll until done/error.
import { createClient, type SupabaseClient } from '@supabase/supabase-js';

export type JobType = 'ping' | 'furniture3d' | 'room_layout';
export type JobStatus = 'pending' | 'running' | 'done' | 'error';
export interface Job {
  id: string;
  type: JobType;
  status: JobStatus;
  input_paths: string[] | null;
  params: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

const url = import.meta.env.VITE_SUPABASE_URL;
const key = import.meta.env.VITE_SUPABASE_ANON_KEY;

let client: SupabaseClient | null = null;
export function supabase(): SupabaseClient {
  if (!url || !key) throw new Error('Supabase 설정이 없습니다 (VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY)');
  client ??= createClient(url, key, { auth: { persistSession: false } });
  return client;
}

export async function createJob(type: JobType, params: Record<string, unknown> = {}, inputPaths: string[] = []): Promise<Job> {
  const { data, error } = await supabase()
    .from('jobs')
    .insert({ type, params, input_paths: inputPaths.length ? inputPaths : null })
    .select()
    .single();
  if (error) throw new Error(`작업 등록 실패: ${error.message}`);
  return data as Job;
}

export async function getJob(id: string): Promise<Job> {
  const { data, error } = await supabase().from('jobs').select('*').eq('id', id).single();
  if (error) throw new Error(`작업 조회 실패: ${error.message}`);
  return data as Job;
}

/** Poll every `intervalMs` until done/error. `onUpdate` sees every status change. */
export async function waitForJob(
  id: string,
  onUpdate: (job: Job) => void = () => {},
  intervalMs = 3000,
  timeoutMs = 30 * 60 * 1000,
): Promise<Job> {
  const start = Date.now();
  let last: JobStatus | null = null;
  for (;;) {
    const job = await getJob(id);
    if (job.status !== last) {
      last = job.status;
      onUpdate(job);
    }
    if (job.status === 'done' || job.status === 'error') return job;
    if (Date.now() - start > timeoutMs) throw new Error('시간 초과: Colab 작업자가 실행 중인지 확인하세요');
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}

/** Public URL for a path in the outputs bucket ("outputs/<job>/x.glb" or "<job>/x.glb"). */
export function outputUrl(path: string): string {
  const p = path.replace(/^outputs\//, '');
  return supabase().storage.from('outputs').getPublicUrl(p).data.publicUrl;
}
