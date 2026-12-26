// 12/26 direct send (user: no Syncthing setup): camera files go from this browser straight to 집 PC over a WebRTC
// data channel (encrypted, PC to PC, nothing stored in the cloud). Signalling uses the jobs table: a room_layout job
// with params.mode 'transfer' carries our offer, 집 PC (worker/transfer.py) writes its answer into the job result.
// Protocol and file checks: worker/transfer.py.
import { createJob, getJob } from '../api/client';

const STUN = 'stun:stun.l.google.com:19302';
const ANSWER_WAIT_MS = 30_000;
const OPEN_WAIT_MS = 20_000;
const REPLY_WAIT_MS = 60_000;
const HIGH_WATER = 8 * 2 ** 20;
const LOW_WATER = 2 * 2 ** 20;

export interface SendItem { tag: string; name: string; size: number; open: () => Promise<Blob> }
export interface Progress { name: string; index: number; count: number; sent: number; total: number }
/** How the offer reaches 집 PC; tests swap in a local one. */
export interface Signal {
  offer(desc: RTCSessionDescriptionInit, info: { tags: string[]; bytes: number }): Promise<string>;
  /** the answer once 집 PC wrote it, null while waiting; throws if the job failed */
  answer(id: string): Promise<RTCSessionDescriptionInit | null>;
}
/** noworker: nobody answered; connect: answered but no connection (network); transfer: broke on the way */
export class P2PError extends Error {
  constructor(public stage: 'noworker' | 'connect' | 'transfer', message: string) { super(message); }
}

export const jobSignal: Signal = {
  async offer(desc, info) {
    const job = await createJob('room_layout', { mode: 'transfer', name: '파일 받기', offer: { type: desc.type, sdp: desc.sdp }, ...info });
    return job.id;
  },
  async answer(id) {
    const job = await getJob(id);
    if (job.status === 'error') throw new Error(job.error || '받는 쪽 오류');
    const a = (job.result as { answer?: RTCSessionDescriptionInit } | null)?.answer;
    return a ?? null;
  },
};

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function gathered(pc: RTCPeerConnection, maxMs = 5000): Promise<void> {
  if (pc.iceGatheringState === 'complete') return Promise.resolve();
  return new Promise((ok) => {
    const done = () => { if (pc.iceGatheringState === 'complete') { pc.removeEventListener('icegatheringstatechange', done); ok(); } };
    pc.addEventListener('icegatheringstatechange', done);
    setTimeout(ok, maxMs); // enough candidates by then (a slow STUN must not block)
  });
}

export async function sendP2P(items: SendItem[], onProgress: (p: Progress) => void, signal: Signal = jobSignal): Promise<void> {
  const pc = new RTCPeerConnection({ iceServers: [{ urls: STUN }] });
  const dc = pc.createDataChannel('files', { ordered: true });
  dc.binaryType = 'arraybuffer';
  dc.bufferedAmountLowThreshold = LOW_WATER;
  const inbox: Record<string, unknown>[] = [];
  let wake: (() => void) | null = null;
  let closed = false;
  dc.onmessage = (e) => { inbox.push(JSON.parse(String(e.data))); wake?.(); };
  dc.onclose = () => { closed = true; wake?.(); };

  async function reply(want: string): Promise<Record<string, unknown>> {
    const until = Date.now() + REPLY_WAIT_MS;
    for (;;) {
      const m = inbox.shift();
      if (m) {
        if (m.t === 'err') throw new P2PError('transfer', `받는 쪽: ${m.msg}`);
        if (m.t === want) return m;
        continue;
      }
      if (closed) throw new P2PError('transfer', '연결이 끊겼어요');
      if (Date.now() > until) throw new P2PError('transfer', '받는 쪽 응답이 없어요');
      await new Promise<void>((r) => { wake = r; setTimeout(r, 1000); });
      wake = null;
    }
  }
  async function drain() {
    while (dc.bufferedAmount > HIGH_WATER) {
      if (closed) throw new P2PError('transfer', '연결이 끊겼어요');
      await new Promise<void>((r) => { dc.addEventListener('bufferedamountlow', () => r(), { once: true }); setTimeout(r, 1000); });
    }
  }

  try {
    await pc.setLocalDescription(await pc.createOffer());
    await gathered(pc);
    const total = items.reduce((s, i) => s + i.size, 0);
    const id = await signal.offer(pc.localDescription!.toJSON(), { tags: [...new Set(items.map((i) => i.tag))], bytes: total });
    let answer: RTCSessionDescriptionInit | null = null;
    for (const until = Date.now() + ANSWER_WAIT_MS; !answer && Date.now() < until;) {
      await sleep(1000);
      try {
        answer = await signal.answer(id);
      } catch (e) {
        throw new P2PError('connect', (e as Error).message);
      }
    }
    if (!answer) throw new P2PError('noworker', '받는 쪽이 응답하지 않았어요');
    await pc.setRemoteDescription(answer);
    if (dc.readyState !== 'open') {
      await new Promise<void>((ok, bad) => {
        const t = setTimeout(() => bad(new P2PError('connect', '직접 연결이 되지 않았어요')), OPEN_WAIT_MS);
        dc.addEventListener('open', () => { clearTimeout(t); ok(); }, { once: true });
      });
    }
    // aiortc takes up to 64 KB per message; Chrome knows the agreed limit once connected
    const chunk = Math.min(64 * 1024, pc.sctp?.maxMessageSize || 16 * 1024);

    dc.send(JSON.stringify({ t: 'list', files: items.map((i) => ({ tag: i.tag, name: i.name, size: i.size })), bytes: total }));
    const have = new Set(((await reply('have')).files as [string, string][]).map(([t, n]) => `${t}/${n}`));
    let sent = items.filter((i) => have.has(`${i.tag}/${i.name}`)).reduce((s, i) => s + i.size, 0);
    for (const [k, it] of items.entries()) {
      if (have.has(`${it.tag}/${it.name}`)) continue;
      const blob = await it.open();
      if (blob.size !== it.size) throw new P2PError('transfer', `${it.name}: 파일 크기가 바뀌었어요`);
      dc.send(JSON.stringify({ t: 'file', tag: it.tag, name: it.name, size: it.size }));
      let shown = 0;
      for (let pos = 0; pos < blob.size;) {
        const buf = await blob.slice(pos, pos + 16 * chunk).arrayBuffer(); // read ~1 MB at a time
        for (let o = 0; o < buf.byteLength; o += chunk) {
          await drain();
          dc.send(buf.slice(o, Math.min(o + chunk, buf.byteLength)));
        }
        pos += buf.byteLength;
        sent += buf.byteLength;
        if (sent - shown > 4 * 2 ** 20 || pos >= blob.size) { shown = sent; onProgress({ name: it.name, index: k, count: items.length, sent: Math.max(0, sent - dc.bufferedAmount), total }); }
      }
      dc.send(JSON.stringify({ t: 'eof' }));
      await reply('ok');
      onProgress({ name: it.name, index: k, count: items.length, sent, total });
    }
    dc.send(JSON.stringify({ t: 'done' }));
    await reply('bye');
  } finally {
    dc.close();
    pc.close();
  }
}
