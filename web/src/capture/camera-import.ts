// 12/26 web import (user: nobody uses a service that needs a typed command): the browser does what
// scripts/import_360.py did. The user picks the camera folder (DCIM) -> photos/videos grouped into rooms by capture
// time -> originals + the walk-through video copied into the Syncthing folder "360 영상" (C:\dev\rp-video) with
// manifest.json last -> 집 PC's video worker fills people + shadows out on its GPU, uploads the filled photos with
// their room_layout jobs and makes the room mesh (worker/video_worker.py, manifest format = send_video()).
// Nothing goes to the cloud from here: originals stay on the camera and travel PC to PC only.
// 12/26 (user: no Syncthing setup for users): [선택 완료] sends the files straight to 집 PC over WebRTC (p2p-send.ts,
// worker/transfer.py writes them into the same folder); the Syncthing folder copy stays as [폴더로 보내기].
// Needs the File System Access API (Chrome / Edge on a PC).
import { isAlive, listWorkers } from '../api/workers';
import { h } from '../shared/dom';
import { addSentCapture } from '../shared/sent-captures';
import { P2PError, sendP2P, type SendItem } from './p2p-send';

const GROUP_GAP_MIN = 10; // same as import_360.GROUP_GAP_MIN
const SENT_KEY = 'rp.cameraSent';
const TRIPOD_KEY = 'rp.tripodHeight';

// Minimal File System Access typings (not in every TS DOM lib).
interface FsHandle { kind: 'file' | 'directory'; name: string }
interface FsFile extends FsHandle { kind: 'file'; getFile(): Promise<File>; createWritable(): Promise<WritableStream<Uint8Array>> }
interface FsDir extends FsHandle {
  kind: 'directory';
  values(): AsyncIterable<FsFile | FsDir>;
  getDirectoryHandle(name: string, o?: { create?: boolean }): Promise<FsDir>;
  getFileHandle(name: string, o?: { create?: boolean }): Promise<FsFile>;
  queryPermission(o: { mode: 'read' | 'readwrite' }): Promise<PermissionState>;
  requestPermission(o: { mode: 'read' | 'readwrite' }): Promise<PermissionState>;
}
type Picker = (o: { id?: string; mode?: 'read' | 'readwrite' }) => Promise<FsDir>;
const picker = (): Picker | undefined => (window as unknown as { showDirectoryPicker?: Picker }).showDirectoryPicker;

interface Item { name: string; file: FsFile; time: Date; size: number; video: boolean; twin?: FsFile }
interface Group { tag: string; time: Date; photos: Item[]; videos: Item[]; sent: boolean; pick: HTMLInputElement }

// ---- small helpers ----
function pad(n: number): string { return String(n).padStart(2, '0'); }
function tagOf(d: Date): string { return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}`; }
function localIso(d: Date): string { return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; }
function mb(b: number): string { return `${(b / 2 ** 20).toFixed(0)} MB`; }

/** Insta360 names carry the time (IMG_YYYYMMDD_HHMMSS_..., VID_...); else the file date. */
function shotTime(name: string, f: File): Date {
  const m = /(20\d{2})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})/.exec(name);
  return m ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]) : new Date(f.lastModified);
}

/** JPEG width/height from the SOF marker, reading only the segment headers (camera JPGs are ~13 MB). */
async function jpegSize(f: File): Promise<[number, number] | null> {
  const read = async (pos: number, n: number) => new Uint8Array(await f.slice(pos, pos + n).arrayBuffer());
  let pos = 2;
  for (let i = 0; i < 2000 && pos < f.size; i++) { // Insta360 JPGs carry ~5 MB of APP2 preview segments (78 on the X4 Air) before SOF
    const b = await read(pos, 9);
    if (b.length < 4 || b[0] !== 0xff) return null;
    const mk = b[1];
    const len = (b[2] << 8) | b[3];
    if (mk >= 0xc0 && mk <= 0xcf && mk !== 0xc4 && mk !== 0xc8 && mk !== 0xcc) return [(b[7] << 8) | b[8], (b[5] << 8) | b[6]];
    pos += 2 + len;
  }
  return null;
}

async function walk(dir: FsDir, out: FsFile[], depth = 0): Promise<void> {
  if (depth > 4) return;
  for await (const e of dir.values()) {
    if (e.kind === 'directory') {
      if (!e.name.startsWith('.')) await walk(e, out, depth + 1);
    } else out.push(e);
  }
}

// IndexedDB keeps the Syncthing folder handle between visits (handles cannot go to localStorage).
function idb<T>(fn: (s: IDBObjectStore) => IDBRequest<T>, mode: IDBTransactionMode = 'readonly'): Promise<T> {
  return new Promise((ok, bad) => {
    const r = indexedDB.open('rp-import', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('h');
    r.onerror = () => bad(r.error);
    r.onsuccess = () => {
      try {
        const q = fn(r.result.transaction('h', mode).objectStore('h'));
        q.onsuccess = () => ok(q.result);
        q.onerror = () => bad(q.error);
      } catch (e) {
        bad(e); // e.g. a handle that cannot be stored
      }
    };
  });
}
const loadSync = () => idb<FsDir | undefined>((s) => s.get('sync') as IDBRequest<FsDir | undefined>).catch(() => undefined);
const saveSync = (d: FsDir) => idb((s) => s.put(d, 'sync'), 'readwrite');

function sentMap(): Record<string, string> {
  try { return JSON.parse(localStorage.getItem(SENT_KEY) || '{}'); } catch { return {}; }
}

async function hasEntry(dir: FsDir, name: string): Promise<boolean> {
  for await (const e of dir.values()) if (e.name === name) return true;
  return false;
}

/** createWritable() writes a *.crswap file first: keep Syncthing from sending those half-written copies. */
async function ignoreSwapFiles(dir: FsDir): Promise<void> {
  let text = '';
  if (await hasEntry(dir, '.stignore')) text = await (await (await dir.getFileHandle('.stignore')).getFile()).text();
  if (text.includes('crswap')) return;
  const w = await (await dir.getFileHandle('.stignore', { create: true })).createWritable();
  const blob = new Blob([text + (text && !text.endsWith('\n') ? '\n' : '') + '(?d)*.crswap\n']);
  await blob.stream().pipeTo(w);
}

// ---- the section ----
export function mountCameraImport(onSent: () => void): HTMLElement {
  const status = h('div', { class: 'status' });
  const list = h('div', { class: 'import-groups' });
  const tripod = h('input', { type: 'number', step: '0.01', min: '0.5', max: '2.5', value: localStorage.getItem(TRIPOD_KEY) || '1.4', style: 'width:6em' });
  const perRect = h('select', {},
    h('option', { value: '0' }, '보통 방 (사진 1장, 또는 여러 곳에서 몇 장)'),
    h('option', { value: '2' }, 'ㄱ·ㄷ자 방: 사각형 구역마다 2장씩 차례로'));
  const sendBtn = h('button', { type: 'button', class: 'btn primary', style: 'display:none' }, '선택 완료');
  const folderBtn = h('button', { type: 'button', class: 'btn', style: 'display:none' }, '폴더로 보내기 (Syncthing)');
  let groups: Group[] = [];
  let busy = false;

  if (!picker()) {
    return h('div', { class: 'hint' }, '카메라에서 가져오기는 PC의 Chrome 또는 Edge에서 돼요. 이 브라우저에서는 아래 "360 사진 파일을 직접 올리기"를 쓰세요.');
  }

  function say(text: string, kind: '' | 'ok' | 'warn' | 'err' = '') {
    status.textContent = text;
    status.className = 'status' + (kind ? ' ' + kind : '');
  }

  function render() {
    const rows = groups.map((g) => {
      const vid = g.videos[0];
      const what = [g.photos.length ? `사진 ${g.photos.length}장` : '', vid ? `영상 ${mb(vid.size)}` : ''].filter(Boolean).join(' + ');
      const when = `${g.time.getMonth() + 1}/${g.time.getDate()} ${pad(g.time.getHours())}:${pad(g.time.getMinutes())}`;
      let note = '';
      if (!g.photos.length) note = '영상만 있어요: 같은 방 삼각대 사진이 10분 안에 함께 찍혀야 방을 만들 수 있어요.';
      else if (g.sent) note = '이미 보냈어요 (다시 보내려면 체크).';
      return h('label', { class: 'import-group' + (g.photos.length ? '' : ' off') }, g.pick, h('b', {}, when), ' ', what, note ? h('div', { class: 'hint' }, note) : null);
    });
    list.replaceChildren(...rows);
    const n = groups.filter((g) => g.pick.checked).length;
    sendBtn.style.display = groups.length ? '' : 'none';
    sendBtn.textContent = n ? `선택 완료 (방 ${n}개)` : '보낼 방을 고르세요';
    (sendBtn as HTMLButtonElement).disabled = !n;
  }

  async function scanCamera() {
    if (busy) return;
    let dir: FsDir;
    try {
      dir = await picker()!({ id: 'rp-camera', mode: 'read' });
    } catch {
      return; // picker closed
    }
    busy = true;
    try {
      say('카메라 파일을 읽는 중…');
      const files: FsFile[] = [];
      await walk(dir, files);
      const byName = new Map(files.map((f) => [f.name, f]));
      const items: Item[] = [];
      let insp = 0;
      let notPano = 0;
      for (const fh of files) {
        const low = fh.name.toLowerCase();
        if (low.endsWith('.insp')) { insp++; continue; }
        const isJpg = low.endsWith('.jpg') || low.endsWith('.jpeg');
        const isVid = low.endsWith('.insv') && !fh.name.includes('_10_'); // the _10_ twin travels with its _00_ file
        if (!isJpg && !isVid) continue;
        const f = await fh.getFile();
        if (isJpg) {
          const s = await jpegSize(f);
          if (!s || Math.abs(s[0] / s[1] - 2) > 0.05) { notPano++; continue; }
        }
        const twinName = fh.name.replace('_00_', '_10_');
        const twin = isVid && twinName !== fh.name ? byName.get(twinName) : undefined;
        let size = f.size;
        if (twin) size += (await twin.getFile()).size;
        items.push({ name: fh.name, file: fh, time: shotTime(fh.name, f), size, video: isVid, twin });
      }
      items.sort((a, b) => a.time.getTime() - b.time.getTime());
      const sent = sentMap();
      groups = [];
      let last: Date | null = null;
      for (const it of items) {
        if (!last || it.time.getTime() - last.getTime() > GROUP_GAP_MIN * 60_000) {
          groups.push({ tag: tagOf(it.time), time: it.time, photos: [], videos: [], sent: false, pick: h('input', { type: 'checkbox' }) });
        }
        const g = groups[groups.length - 1];
        (it.video ? g.videos : g.photos).push(it);
        last = it.time;
      }
      groups.reverse(); // newest first
      // only the newest unsent capture is ticked: older ones may have gone another way before (import_360, another
      // browser) and would make the same rooms again
      const newest = groups.find((g) => g.photos.length);
      for (const g of groups) {
        g.sent = [...g.photos, ...g.videos].every((i) => sent[i.name]);
        g.pick.checked = g === newest && !g.sent;
        g.pick.disabled = !g.photos.length;
        g.pick.addEventListener('change', render);
      }
      render();
      if (!groups.length) {
        say(insp ? `.insp 파일만 있어요 (${insp}개): 카메라 설정에서 "카메라 내 스티칭"을 켜고 다시 찍어 주세요.` : '360 사진이 없어요. 카메라의 DCIM 폴더를 골랐는지 확인해 주세요.', 'warn');
      } else {
        const extra = [notPano ? `360 사진이 아닌 JPG ${notPano}개는 뺐어요` : '', insp ? `.insp ${insp}개는 뺐어요 (스티칭 꺼짐)` : ''].filter(Boolean).join(', ');
        say(`촬영 묶음 ${groups.length}개를 찾았어요 (10분 넘게 쉬면 다른 방). 가장 최근 묶음만 골라 두었어요: 다른 방도 보내려면 체크하고 [선택 완료]를 누르세요.${extra ? ' ' + extra + '.' : ''}`);
      }
    } catch (e) {
      say(`카메라 폴더를 읽지 못했어요: ${(e as Error).message}`, 'err');
    } finally {
      busy = false;
    }
  }

  /** The Syncthing folder, asked once (then remembered); permission renewed on this click if the browser dropped it. */
  async function syncFolder(): Promise<FsDir | null> {
    let d = await loadSync();
    if (d) {
      let p = await d.queryPermission({ mode: 'readwrite' });
      if (p !== 'granted') p = await d.requestPermission({ mode: 'readwrite' });
      if (p === 'granted') return d;
    }
    say('처음 한 번: 집 PC로 보내는 폴더(C:\\dev\\rp-video, Syncthing "360 영상")를 고르세요. (시제품이라 필요한 단계예요)');
    try {
      d = await picker()!({ id: 'rp-video', mode: 'readwrite' });
    } catch {
      say('폴더를 고르지 않아서 보내지 않았어요.', 'warn');
      return null;
    }
    if (!(await hasEntry(d, '.stfolder'))) {
      say(`"${d.name}"은 Syncthing 폴더가 아니에요. C:\\dev\\rp-video 를 골라 주세요 (안에 .stfolder가 있는 폴더).`, 'err');
      return null;
    }
    await saveSync(d).catch(() => undefined); // remembered for next time; not fatal
    return d;
  }

  /** Files of one capture + its manifest (format = import_360.send_video, worker/video_worker.py). */
  async function plan(g: Group, th: number, per: number) {
    const vid = g.videos[0];
    const copy: { fh: FsFile; name: string; size: number }[] = [];
    const add = async (fh: FsFile) => copy.push({ fh, name: fh.name, size: (await fh.getFile()).size });
    if (vid) {
      await add(vid.file);
      if (vid.twin) await add(vid.twin);
    }
    for (const p of g.photos) await add(p.file);
    const sizes = Object.fromEntries(copy.map((c) => [c.name, c.size]));
    const n = g.photos.length;
    const upload = g.photos.map((p, i) => {
      const k = i + 1;
      let name = `360 ${pad(p.time.getMonth() + 1)}-${pad(p.time.getDate())} ${pad(p.time.getHours())}:${pad(p.time.getMinutes())} 지점${k}/${n}`;
      const group: Record<string, number | string> = { room: g.tag, spot: k, spots: n };
      if (per) {
        const r = Math.floor((k - 1) / per) + 1;
        name += ` 사각형${r}`;
        Object.assign(group, { rect: r, per_rect: per });
      }
      return { name: p.name, params: { capture: 'pano', camera_height_m: th, tripod_height_m: th, room_shape: 'auto', name, source: 'web_import', group, ...(vid ? { video: { tag: g.tag } } : {}) } };
    });
    const manifest = new Blob([JSON.stringify({
      version: 1, tag: g.tag, video: vid ? [vid.name] : [], spots: g.photos.map((p) => p.name), jobs: [], sizes,
      tripod_height_m: th, made: localIso(new Date()), hide_people: true, upload,
    }, null, 1)], { type: 'application/json' });
    return { g, copy, manifest };
  }

  /** how: 'direct' = straight to 집 PC (p2p-send.ts); 'folder' = into the Syncthing folder (fallback). */
  async function send(how: 'direct' | 'folder' = 'direct') {
    if (busy) return;
    const chosen = groups.filter((g) => g.pick.checked && g.photos.length);
    if (!chosen.length) return;
    const th = parseFloat(tripod.value);
    if (!(th > 0.5 && th < 2.5)) { say('카메라 높이를 m로 넣어 주세요 (예: 1.4).', 'warn'); return; }
    let sync: FsDir | null = null;
    if (how === 'folder') {
      sync = await syncFolder(); // first in the click: the browser may ask for permission
      if (!sync) return;
    }
    busy = true;
    (sendBtn as HTMLButtonElement).disabled = true;
    folderBtn.style.display = 'none';
    localStorage.setItem(TRIPOD_KEY, String(th));
    try {
      const per = +perRect.value;
      const plans = [];
      for (const g of chosen) plans.push(await plan(g, th, per));
      if (!sync) {
        say('집 PC에 연결하는 중…');
        const items: SendItem[] = plans.flatMap((p) => [
          ...p.copy.map((c) => ({ tag: p.g.tag, name: c.name, size: c.size, open: () => c.fh.getFile() })),
          { tag: p.g.tag, name: 'manifest.json', size: p.manifest.size, open: async () => p.manifest }, // last: the worker starts on it
        ]);
        await sendP2P(items, (pr) => say(`보내는 중 ${mb(pr.sent)} / ${mb(pr.total)} (파일 ${pr.index + 1}/${pr.count}). 다 보낼 때까지 이 창을 닫지 마세요.`));
      } else {
        await ignoreSwapFiles(sync);
        for (const [gi, p] of plans.entries()) {
          const dir = await sync.getDirectoryHandle(p.g.tag, { create: true });
          for (const [k, c] of p.copy.entries()) {
            const f = await c.fh.getFile();
            let done = 0;
            let shown = 0;
            const count = new TransformStream<Uint8Array, Uint8Array>({
              transform(chunk, ctl) {
                done += chunk.byteLength;
                if (done - shown > 8 * 2 ** 20) { shown = done; say(`방 ${gi + 1}/${plans.length}: ${c.name} 복사 중 ${mb(done)} / ${mb(f.size)} (파일 ${k + 1}/${p.copy.length})`); }
                ctl.enqueue(chunk);
              },
            });
            say(`방 ${gi + 1}/${plans.length}: ${c.name} 복사 중 (파일 ${k + 1}/${p.copy.length})`);
            await f.stream().pipeThrough(count).pipeTo(await (await dir.getFileHandle(c.name, { create: true })).createWritable());
          }
          await p.manifest.stream().pipeTo(await (await dir.getFileHandle('manifest.json', { create: true })).createWritable());
        }
      }
      const sent = sentMap();
      for (const { g } of plans) {
        addSentCapture({ tag: g.tag, label: `360 ${pad(g.time.getMonth() + 1)}-${pad(g.time.getDate())} ${pad(g.time.getHours())}:${pad(g.time.getMinutes())} (사진 ${g.photos.length}장${g.videos.length ? ' + 영상' : ''})`, at: Date.now() });
        for (const i of [...g.photos, ...g.videos]) sent[i.name] = g.tag;
        g.sent = true;
        g.pick.checked = false;
      }
      localStorage.setItem(SENT_KEY, JSON.stringify(sent));
      render();
      window.dispatchEvent(new Event('rp-jobs')); // job lists show "집 PC로 보냄" at once
      const workers = await listWorkers().catch(() => null);
      const on = !!workers?.some((w) => w.kind === 'room' && isAlive(w));
      const hasVid = chosen.some((g) => g.videos.length);
      say(`보냈어요 (방 ${chosen.length}개). 사진 속 사람과 그림자를 지운 뒤 [내 공간]에 방 카드가 나타나요.`
        + (hasVid ? ' 영상은 이어서 3D 메시로 만들어져요 (카드에 "3D 메시 만드는 중").' : '')
        + (sync && !on ? ' 지금 집 PC 작업자가 꺼져 있어요: 집 PC를 켜고 바탕화면 [작업자 켜기]를 누르면 이어서 처리돼요.' : ''), sync && !on ? 'warn' : 'ok');
      onSent();
    } catch (e) {
      if (e instanceof P2PError) {
        folderBtn.style.display = '';
        say(e.stage === 'noworker'
          ? '집 PC가 응답하지 않아 보내지 못했어요. 집 PC를 켜고 바탕화면 [작업자 켜기]를 누른 뒤 다시 [선택 완료]를 누르세요.'
          : e.stage === 'connect'
            ? `집 PC와 직접 연결하지 못했어요 (${e.message}). 회사 방화벽처럼 네트워크가 막는 경우예요. 다시 눌러 보거나, Syncthing을 쓰면 [폴더로 보내기]로 보낼 수 있어요.`
            : `보내는 중에 멈췄어요: ${e.message}. 다시 [선택 완료]를 누르면 받은 파일은 건너뛰고 이어서 보내요.`, 'err');
      } else {
        say(`보내는 중에 멈췄어요: ${(e as Error).message}. 다시 누르면 처음부터 다시 보내요.`, 'err');
      }
    } finally {
      busy = false;
      render();
    }
  }

  sendBtn.addEventListener('click', () => void send('direct'));
  folderBtn.addEventListener('click', () => void send('folder'));
  return h('div', { class: 'camera-import' },
    h('div', { class: 'actions' }, h('button', { type: 'button', class: 'btn primary', onclick: () => void scanCamera() }, '📂 카메라에서 가져오기')),
    h('div', { class: 'hint' }, '카메라를 USB로 꽂고 "파일 전송"을 고른 뒤 누르세요. 창이 열리면 카메라 드라이브의 DCIM 폴더를 고릅니다.'),
    list,
    h('div', { class: 'import-opts' },
      h('label', { class: 'field' }, '카메라 높이 (m) ', tripod),
      h('label', { class: 'field' }, '찍은 방식 ', perRect)),
    h('div', { class: 'actions' }, sendBtn, folderBtn),
    h('div', { class: 'hint proto' }, '시제품 안내: 지금은 따로 서버를 두지 않고, 이 브라우저에서 처리용 집 PC로 직접 보내요 (암호화된 PC 간 연결, 영상은 클라우드에 올리지 않음). 그래서 보내는 동안 이 창을 열어 두고, 집 PC가 켜져 있어야 해요.'),
    status);
}
