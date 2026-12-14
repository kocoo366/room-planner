// Upload to the private `inputs` bucket (anon may insert only). Returns paths as "inputs/<path>".
import { supabase } from './client';

export function newFolderId(): string {
  // crypto.randomUUID needs a secure context (https / localhost); fall back for LAN dev over http
  if (globalThis.isSecureContext && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

export async function uploadInputs(
  items: { path: string; blob: Blob }[],
  onProgress: (done: number, total: number) => void = () => {},
  concurrency = 3,
): Promise<string[]> {
  const out: string[] = new Array(items.length);
  let next = 0;
  let done = 0;
  async function worker() {
    while (next < items.length) {
      const i = next++;
      const { path, blob } = items[i];
      const { error } = await supabase().storage.from('inputs').upload(path, blob, {
        contentType: blob.type || 'image/jpeg',
        upsert: false,
      });
      if (error) throw new Error(`업로드 실패 (${path}): ${error.message}`);
      out[i] = `inputs/${path}`;
      onProgress(++done, items.length);
    }
  }
  await Promise.all(Array.from({ length: Math.min(concurrency, items.length) }, worker));
  return out;
}
