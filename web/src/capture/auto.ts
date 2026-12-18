// Guided auto-capture (CLAUDE.md section 11 idea, user 12/17): live camera + accelerometer tilt guidance +
// turn tracking from the preview (T20 has no gyro/compass) -> shoots a real photo whenever the view has
// turned ~half a frame and the tablet is still and tilted right. Two rows: up ~+20 deg, down ~-20 deg.
// Per-shot meta (pitch, roll from gravity; yaw from tracking) goes to the worker's stitcher.
import { h } from '../shared/dom';
import { shrinkPhoto, type Shrunk } from '../shared/image';

export interface ShotMeta {
  pitch: number | null; // deg, + = camera looks up (accelerometer)
  roll: number | null; // deg, + = tablet turned clockwise as seen by the user
  yaw: number; // deg, cumulative turn from the row's first shot (preview tracking, rough)
  source: 'photo' | 'frame';
}
export type MetaShot = Shrunk & { meta: ShotMeta };

const ROWS = [
  { key: 'up' as const, title: '① 위쪽 한 바퀴', target: 20 },
  { key: 'down' as const, title: '② 아래쪽 한 바퀴', target: -20 },
];
const TILT_TOL = 7; // deg around the target
const ROLL_TOL = 6;
const MAX_GAP_DEG = 32; // 12/18 room1c: down-row gaps of 40-50 deg left no overlap (photos could not be matched)
const STEP_DEG = 22; // ~half of the T20 horizontal view (~44 deg portrait) -> half overlap
const HFOV_DEG = 44;
const TRACK_W = 96; // preview tracking width (px)
const MAX_SHIFT = 14; // px per tracking frame
const STILL_PX = 0.35; // per-frame shift below this = still
const FAST_PX = 10; // ~50 deg/s: only warn when tracking is about to break (MAX_SHIFT 14)
const CLOSE_MIN_DEG = 250; // after this, look for the first shot's view again (loop closure)

function columnProfile(g: Float32Array, w: number, h: number): Float32Array {
  const p = new Float32Array(w);
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x;
      p[x] += Math.abs(g[i + 1] - g[i - 1]) + 0.5 * Math.abs(g[i + w] - g[i - w]);
    }
  }
  return p;
}

/** Shift s (sub-pixel) such that cur[x] ~ prev[x + s]; s > 0 = scene moved left = user turned right. */
function profileShift(prev: Float32Array, cur: Float32Array): { s: number; score: number } {
  const n = prev.length;
  const scores: number[] = [];
  for (let s = -MAX_SHIFT; s <= MAX_SHIFT; s++) {
    let sa = 0, sb = 0, saa = 0, sbb = 0, sab = 0, m = 0;
    for (let x = 2; x < n - 2; x++) {
      const xp = x + s;
      if (xp < 2 || xp >= n - 2) continue;
      const a = cur[x], b = prev[xp];
      sa += a; sb += b; saa += a * a; sbb += b * b; sab += a * b; m++;
    }
    const cov = sab - (sa * sb) / m;
    const va = saa - (sa * sa) / m;
    const vb = sbb - (sb * sb) / m;
    scores.push(m > n / 2 ? cov / Math.sqrt(va * vb + 1e-6) : -1);
  }
  let k = 0;
  for (let i = 1; i < scores.length; i++) if (scores[i] > scores[k]) k = i;
  let s = k - MAX_SHIFT;
  if (k > 0 && k < scores.length - 1) {
    const [a, b, c] = [scores[k - 1], scores[k], scores[k + 1]];
    const den = a - 2 * b + c;
    if (den < 0) s += (0.5 * (a - c)) / den;
  }
  return { s, score: scores[k] };
}

export function openAutoCapture(onDone: (rows: { up: MetaShot[]; down: MetaShot[] }) => void): void {
  const shots: { up: MetaShot[]; down: MetaShot[] } = { up: [], down: [] };
  let rowIdx = 0;
  let stream: MediaStream | null = null;
  let imageCapture: { takePhoto: () => Promise<Blob> } | null = null;
  let closed = false;

  // ---------- overlay ----------
  const video = h('video', { autoplay: true, playsinline: true, muted: true, class: 'ac-video' });
  const msg = h('div', { class: 'ac-msg' }, '카메라 준비 중…');
  const sub = h('div', { class: 'ac-sub' });
  const tiltBar = h('div', { class: 'ac-tilt' }, h('div', { class: 'ac-target' }), h('div', { class: 'ac-dot' }));
  const ring = h('div', { class: 'ac-progress' });
  const strip = h('div', { class: 'ac-strip' });
  const shootBtn = h('button', { type: 'button', class: 'btn' }, '지금 찍기');
  const nextBtn = h('button', { type: 'button', class: 'btn' }, '이 줄 끝내기');
  const cancelBtn = h('button', { type: 'button', class: 'btn ghost' }, '취소');
  const flash = h('div', { class: 'ac-flash' });
  const overlay = h('div', { class: 'ac' }, video, flash, h('div', { class: 'ac-top' }, msg, sub, ring), tiltBar, h('div', { class: 'ac-bottom' }, strip, h('div', { class: 'actions' }, shootBtn, nextBtn, cancelBtn)));
  document.body.append(overlay);

  // ---------- sensors (accelerometer only on T20) ----------
  let gx = 0, gy = 0, gz = 0, haveG = false;
  let jitter = 0; // smoothed |change| of raw acceleration: hand shake / movement
  const onMotion = (e: DeviceMotionEvent) => {
    const a = e.accelerationIncludingGravity;
    if (!a || a.x === null || a.y === null || a.z === null) return;
    if (haveG) jitter += (Math.hypot(a.x - gx, a.y - gy, a.z - gz) - jitter) * 0.2;
    const k = haveG ? 0.2 : 1; // low-pass
    gx += (a.x - gx) * k; gy += (a.y - gy) * k; gz += (a.z - gz) * k;
    haveG = true;
  };
  window.addEventListener('devicemotion', onMotion);
  function tilt(): { pitch: number; roll: number } | null {
    if (!haveG) return null;
    const n = Math.hypot(gx, gy, gz) || 1;
    // gravity reaction ("up") in device coords; back camera looks along -z
    return { pitch: (Math.asin(Math.max(-1, Math.min(1, -gz / n))) * 180) / Math.PI, roll: (Math.atan2(-gx, gy) * 180) / Math.PI };
  }

  // ---------- tracking ----------
  const tc = document.createElement('canvas');
  const tctx = tc.getContext('2d', { willReadFrequently: true })!;
  let prevProfile: Float32Array | null = null;
  let firstProfile: Float32Array | null = null; // view of the row's first shot
  let loopClosed = false;
  let rowYaw = 0; // deg turned since row start
  let lastShotYaw = 0;
  let lastShift = 99;
  let stillFrames = 0;
  let lost = 0;
  let busy = false;
  let lastTrack = 0;

  function track() {
    if (!video.videoWidth) return;
    const th = Math.round((TRACK_W * video.videoHeight) / video.videoWidth);
    if (tc.width !== TRACK_W || tc.height !== th) {
      tc.width = TRACK_W;
      tc.height = th;
    }
    tctx.drawImage(video, 0, 0, TRACK_W, th);
    const d = tctx.getImageData(0, 0, TRACK_W, th).data;
    const g = new Float32Array(TRACK_W * th);
    for (let i = 0; i < g.length; i++) g[i] = 0.299 * d[i * 4] + 0.587 * d[i * 4 + 1] + 0.114 * d[i * 4 + 2];
    const prof = columnProfile(g, TRACK_W, th);
    if (prevProfile) {
      const { s, score } = profileShift(prevProfile, prof);
      if (score > 0.5) {
        rowYaw += (s * HFOV_DEG) / TRACK_W;
        lastShift = Math.abs(s);
        lost = 0;
      } else {
        lost++;
        lastShift = 99;
      }
    }
    prevProfile = prof;
    // preview tracking under-counts (blank walls, slow drift): detect the full turn by seeing the first view again
    if (firstProfile && rowYaw >= CLOSE_MIN_DEG && !loopClosed) {
      const m = profileShift(firstProfile, prof);
      if (m.score > 0.85 && Math.abs(m.s) < 6) loopClosed = true;
    }
    // still = preview not moving; if the preview can't be tracked (blank wall), trust the accelerometer
    const still = lastShift < STILL_PX || (lastShift === 99 && haveG && jitter < 0.15);
    stillFrames = still ? stillFrames + 1 : 0;
  }

  // ---------- capture ----------
  async function grab(): Promise<{ blob: Blob; source: 'photo' | 'frame' }> {
    if (imageCapture) {
      try {
        const blob = await Promise.race([
          imageCapture.takePhoto(),
          new Promise<never>((_, rej) => setTimeout(() => rej(new Error('timeout')), 4000)),
        ]);
        return { blob, source: 'photo' };
      } catch {
        imageCapture = null; // fall back to preview frames for the rest of the session
      }
    }
    const c = document.createElement('canvas');
    c.width = video.videoWidth;
    c.height = video.videoHeight;
    c.getContext('2d')!.drawImage(video, 0, 0);
    const blob = await new Promise<Blob>((res, rej) => c.toBlob((b) => (b ? res(b) : rej(new Error('frame'))), 'image/jpeg', 0.92));
    return { blob, source: 'frame' };
  }

  async function shoot() {
    if (busy || closed) return;
    busy = true;
    const t = tilt();
    const yaw = rowYaw;
    flash.classList.add('on');
    setTimeout(() => flash.classList.remove('on'), 120);
    try {
      let { blob, source } = await grab();
      let s = await shrinkPhoto(new File([blob], `auto_${Date.now()}.jpg`, { type: 'image/jpeg' }));
      if (source === 'photo' && (s.width > s.height) !== (video.videoWidth > video.videoHeight)) {
        // takePhoto came back sideways (no EXIF rotation) -> use preview frames from now on
        imageCapture = null;
        ({ blob, source } = await grab());
        s = await shrinkPhoto(new File([blob], `auto_${Date.now()}.jpg`, { type: 'image/jpeg' }));
      }
      const row = shots[ROWS[rowIdx].key];
      const first = !row.length;
      if (first) {
        rowYaw -= yaw; // yaw counts from the first shot (turning before it doesn't count)
        firstProfile = prevProfile;
      }
      row.push({ ...s, meta: { pitch: t ? +t.pitch.toFixed(2) : null, roll: t ? +t.roll.toFixed(2) : null, yaw: first ? 0 : +yaw.toFixed(1), source } });
      lastShotYaw = first ? 0 : yaw;
      strip.append(h('img', { src: s.thumb }));
      strip.scrollLeft = strip.scrollWidth;
    } catch (e) {
      sub.textContent = `촬영 실패: ${(e as Error).message}`;
    } finally {
      prevProfile = null; // takePhoto may stall the preview: restart tracking from the next frame
      stillFrames = 0;
      busy = false;
    }
  }

  function nextRow() {
    if (rowIdx === 0) {
      rowIdx = 1;
      rowYaw = 0;
      lastShotYaw = 0;
      prevProfile = null;
      firstProfile = null;
      loopClosed = false;
      strip.replaceChildren();
    } else finish(true);
  }

  // ---------- guidance loop ----------
  function loop(now: number) {
    if (closed) return;
    requestAnimationFrame(loop);
    if (now - lastTrack < 90 || busy) return; // ~10 Hz tracking on the weak tablet
    lastTrack = now;
    track();
    const row = ROWS[rowIdx];
    const n = shots[row.key].length;
    const t = tilt();
    const portrait = window.innerHeight >= window.innerWidth;
    // tilt marker: 1 deg = 3 px from the target line
    const err = t ? t.pitch - row.target : 0;
    (tiltBar.lastElementChild as HTMLElement).style.transform = `translateY(${Math.max(-120, Math.min(120, -err * 3))}px) rotate(${t ? -t.roll : 0}deg)`;
    const tiltOk = !t || Math.abs(err) <= TILT_TOL;
    const rollOk = !t || Math.abs(t.roll) <= ROLL_TOL;
    const turned = rowYaw - lastShotYaw;
    ring.textContent = `${row.title} · ${n}장 · ${Math.max(0, Math.round(rowYaw))}° / 360°`;
    sub.textContent = t ? `기울기 ${t.pitch.toFixed(0)}° (목표 ${row.target > 0 ? '+' : ''}${row.target}°)` : '기울기 센서 없음: 눈대중으로 맞춰 주세요';
    let text: string;
    let ready = false;
    if (!portrait) text = '태블릿을 세로로 들어 주세요';
    else if (n > 0 && turned > MAX_GAP_DEG && !loopClosed && rowYaw < 360) text = '◀ 너무 많이 돌았어요. 왼쪽으로 조금 돌아오세요';
    else if (!tiltOk) text = err < 0 ? '▲ 조금 더 위로 기울이세요' : '▼ 조금 더 아래로 기울이세요';
    else if (!rollOk) text = '태블릿을 좌우 수평으로 맞추세요';
    else if (n === 0) {
      text = '좋아요. 잠깐 멈추세요 (첫 장)';
      ready = true;
    } else if (rowYaw >= 360 + STEP_DEG / 2 || loopClosed) {
      text = rowIdx === 0 ? '한 바퀴 완료! 아래쪽 줄로 넘어갑니다' : '두 바퀴 완료!';
      nextRow();
      return;
    } else if (lost > 15) text = '화면 움직임을 못 읽고 있어요. 천천히 돌다가 [지금 찍기]를 눌러도 돼요';
    else if (lastShift > FAST_PX && lastShift < 99) text = '너무 빨라요. 천천히 도세요';
    else if (turned < 0) text = '반대 방향이에요. 오른쪽(시계 방향)으로 도세요';
    else if (turned < STEP_DEG) text = rowYaw > 300 ? '거의 다 왔어요. 처음 자리까지 돌았으면 [이 줄 끝내기]' : `→ 오른쪽으로 도세요 (${Math.round(STEP_DEG - turned)}°)`;
    else {
      text = '멈추세요';
      ready = true;
    }
    msg.textContent = text;
    overlay.classList.toggle('ok', ready);
    if (ready && stillFrames >= 3) void shoot();
  }

  // ---------- start / stop ----------
  function stop() {
    closed = true;
    window.removeEventListener('devicemotion', onMotion);
    stream?.getTracks().forEach((t) => t.stop());
    overlay.remove();
  }
  function finish(ok: boolean) {
    stop();
    if (ok) onDone(shots);
  }
  shootBtn.onclick = () => void shoot();
  nextBtn.onclick = () => nextRow();
  cancelBtn.onclick = () => finish(shots.up.length + shots.down.length > 0);

  (async () => {
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
      });
      video.srcObject = stream;
      await video.play();
      const IC = (window as unknown as { ImageCapture?: new (t: MediaStreamTrack) => { takePhoto: () => Promise<Blob> } }).ImageCapture;
      if (IC) imageCapture = new IC(stream.getVideoTracks()[0]);
      requestAnimationFrame(loop);
    } catch (e) {
      msg.textContent = `카메라를 열 수 없어요: ${(e as Error).message}`;
    }
  })();
}
