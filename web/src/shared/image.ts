// Client-side photo shrink before upload: saves Supabase storage/egress (free tier) and T20 bandwidth.

export interface Shrunk {
  blob: Blob; // JPEG, long side <= maxSide
  thumb: string; // small data URL for the UI (never decode 8 MP images into the DOM on the T20)
  width: number;
  height: number;
  takenAt: number; // file lastModified, used to order gallery picks
  name: string;
}

function toBlob(canvas: HTMLCanvasElement, quality: number): Promise<Blob> {
  return new Promise((res, rej) =>
    canvas.toBlob((b) => (b ? res(b) : rej(new Error('JPEG 변환 실패'))), 'image/jpeg', quality),
  );
}

export async function shrinkPhoto(file: File, maxSide = 1600, quality = 0.85, thumbSide = 160): Promise<Shrunk> {
  // EXIF rotation applied, so portrait shots stay portrait
  const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' });
  try {
    const s = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
    const w = Math.round(bmp.width * s);
    const h = Math.round(bmp.height * s);
    const c = document.createElement('canvas');
    c.width = w;
    c.height = h;
    c.getContext('2d')!.drawImage(bmp, 0, 0, w, h);
    const blob = await toBlob(c, quality);

    const ts = thumbSide / Math.max(w, h);
    const t = document.createElement('canvas');
    t.width = Math.round(w * ts);
    t.height = Math.round(h * ts);
    t.getContext('2d')!.drawImage(c, 0, 0, t.width, t.height);
    const thumb = t.toDataURL('image/jpeg', 0.7);
    c.width = c.height = 0; // free canvas memory early (weak tablet)
    return { blob, thumb, width: w, height: h, takenAt: file.lastModified, name: file.name };
  } finally {
    bmp.close();
  }
}

/** Shrink files one at a time (memory), reporting progress. */
export async function shrinkAll(files: File[], onProgress: (done: number, total: number) => void = () => {}): Promise<Shrunk[]> {
  const out: Shrunk[] = [];
  for (let i = 0; i < files.length; i++) {
    out.push(await shrinkPhoto(files[i]));
    onProgress(i + 1, files.length);
  }
  return out;
}
