// Sensor check (for the guided-capture idea, CLAUDE.md section 11): what can THIS browser on THIS device read?
//  accelerometer -> tilt up/down + sideways (gravity)
//  gyroscope     -> turning left/right (rotation rate)  [devicemotion.rotationRate, Gyroscope API]
//  compass       -> absolute heading                     [deviceorientationabsolute, AbsoluteOrientationSensor]
import { h } from './dom';

type Verdict = '있음' | '없음' | '확인 중';

interface SensorCtor {
  new (o?: { frequency?: number }): EventTarget & { start(): void; stop(): void };
}

export function mountSensorCheck(host: HTMLElement): void {
  const out = h('div', { class: 'sensor-out' });
  const btn = h('button', { type: 'button', class: 'btn' }, '센서 확인');
  host.append(btn, out);

  btn.onclick = async () => {
    btn.disabled = true;
    const r = { accel: '확인 중' as Verdict, gyro: '확인 중' as Verdict, compass: '확인 중' as Verdict };
    let tilt = '';
    let heading = '';
    let alphaMin = Infinity;
    let alphaMax = -Infinity;
    const notes: string[] = [];

    // iOS-style permission (Android Chrome: not needed)
    const DOE = DeviceOrientationEvent as unknown as { requestPermission?: () => Promise<string> };
    if (typeof DOE.requestPermission === 'function') {
      try { await DOE.requestPermission(); } catch { /* ignore */ }
    }

    const onMotion = (e: DeviceMotionEvent) => {
      const g = e.accelerationIncludingGravity;
      if (g && g.x !== null) r.accel = '있음';
      const rr = e.rotationRate;
      if (rr && (rr.alpha !== null || rr.beta !== null || rr.gamma !== null)) r.gyro = '있음';
    };
    const onOrient = (e: DeviceOrientationEvent) => {
      if (e.beta !== null) tilt = `앞뒤 ${e.beta.toFixed(0)}°, 좌우 ${e.gamma?.toFixed(0)}°`;
      if (e.alpha !== null) {
        heading = `${e.alpha.toFixed(0)}°`;
        alphaMin = Math.min(alphaMin, e.alpha);
        alphaMax = Math.max(alphaMax, e.alpha);
      }
    };
    const onAbs = (e: DeviceOrientationEvent) => {
      if (e.alpha !== null) r.compass = '있음';
    };
    window.addEventListener('devicemotion', onMotion);
    window.addEventListener('deviceorientation', onOrient);
    window.addEventListener('deviceorientationabsolute', onAbs as EventListener);

    // Generic Sensor API (Chrome): a second opinion; error name tells "no such sensor" vs "blocked"
    const started: { stop(): void }[] = [];
    for (const [name, key] of [['Gyroscope', 'gyro'], ['AbsoluteOrientationSensor', 'compass']] as const) {
      const C = (window as unknown as Record<string, SensorCtor | undefined>)[name];
      if (!C) { notes.push(`${name} API 없음`); continue; }
      try {
        const s = new C({ frequency: 10 });
        s.addEventListener('reading', () => (r[key] = '있음'));
        s.addEventListener('error', (ev) => notes.push(`${name}: ${(ev as unknown as { error?: Error }).error?.name ?? '오류'}`));
        s.start();
        started.push(s);
      } catch (e) {
        notes.push(`${name}: ${(e as Error).name}`);
      }
    }

    const t0 = Date.now();
    const SECONDS = 10;
    const show = () => {
      const left = Math.max(0, SECONDS - Math.round((Date.now() - t0) / 1000));
      const turned = Number.isFinite(alphaMin) ? `${(alphaMax - alphaMin).toFixed(0)}°` : '-';
      out.replaceChildren(
        h('p', {}, left > 0 ? `${left}초: 태블릿을 제자리에서 좌우로 천천히 돌려 보세요.` : '결과'),
        h('ul', {},
          h('li', {}, `가속도 센서 (기울기): ${r.accel}${tilt ? ` (${tilt})` : ''}`),
          h('li', {}, `자이로 센서 (좌우 회전): ${r.gyro}`),
          h('li', {}, `나침반 (절대 방향): ${r.compass}`),
          h('li', {}, `방향 값: ${heading || '없음'} / 돌린 범위 ${turned}`),
        ),
        notes.length ? h('p', { class: 'hint' }, notes.join(' · ')) : '',
      );
    };
    const timer = setInterval(show, 300);
    await new Promise((res) => setTimeout(res, SECONDS * 1000));
    clearInterval(timer);
    for (const k of ['accel', 'gyro', 'compass'] as const) if (r[k] === '확인 중') r[k] = '없음';
    show();
    window.removeEventListener('devicemotion', onMotion);
    window.removeEventListener('deviceorientation', onOrient);
    window.removeEventListener('deviceorientationabsolute', onAbs as EventListener);
    started.forEach((s) => s.stop());
    btn.disabled = false;
  };
}
