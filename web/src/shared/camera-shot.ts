// One photo from a live camera (laptop webcam / USB camera). Phones and tablets keep their own camera app
// (input capture), which is better there; laptops ignore `capture` and would only open a file picker.
import { h } from './dom';

/** Opens a full-screen camera view; resolves with a JPEG file, or null if cancelled / no camera. */
export function takeCameraShot(): Promise<File | null> {
  return new Promise((resolve) => {
    const video = h('video', { autoplay: '', playsinline: '', class: 'shot-video' }) as HTMLVideoElement;
    video.muted = true;
    const msg = h('div', { class: 'shot-msg' }, '카메라를 켜는 중…');
    const shoot = h('button', { type: 'button', class: 'btn primary shot-btn', disabled: '' }, '찍기');
    const cancel = h('button', { type: 'button', class: 'btn' }, '취소');
    const overlay = h('div', { class: 'shot-overlay' }, video, msg, h('div', { class: 'actions shot-actions' }, cancel, shoot));
    document.body.append(overlay);
    let stream: MediaStream | null = null;
    const close = (f: File | null) => {
      stream?.getTracks().forEach((t) => t.stop());
      overlay.remove();
      resolve(f);
    };
    cancel.onclick = () => close(null);
    shoot.onclick = () => {
      const c = document.createElement('canvas');
      c.width = video.videoWidth;
      c.height = video.videoHeight;
      c.getContext('2d')!.drawImage(video, 0, 0);
      c.toBlob((b) => close(b ? new File([b], `camera_${Date.now()}.jpg`, { type: 'image/jpeg' }) : null), 'image/jpeg', 0.92);
    };
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false })
      .then((s) => {
        stream = s;
        video.srcObject = s;
        // enable the shutter only once frames arrive (else the shot is black)
        video.addEventListener('playing', () => {
          msg.textContent = '가구 전체가 화면에 들어오게 맞추고 [찍기]를 누르세요.';
          shoot.removeAttribute('disabled');
        }, { once: true });
        void video.play().catch(() => {});
      })
      .catch((e) => {
        msg.textContent = `카메라를 열 수 없어요 (${(e as Error).name}). 권한을 허용하거나 [사진 파일 선택]을 쓰세요.`;
      });
  });
}

/** Touch devices (phone / tablet) use the system camera via <input capture>. */
export const useSystemCamera = () => matchMedia('(pointer: coarse)').matches || !navigator.mediaDevices?.getUserMedia;
