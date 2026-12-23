"""Paint furniture out of tripod 360 photos (empty-room test, 12/24).

  python scripts/defurnish_pano.py <pano.jpg> [<pano.jpg> ...] --out <folder>

Writes <stem>_empty.jpg (full resolution), <stem>_mask.png and <stem>_compare.jpg (before above, after below).
Photos stay local. Runs on CUDA if present, else CPU (slow).
"""
import argparse
import os
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'worker'))
from pipelines.recon import defurnish as df  # noqa: E402


def _read(p):
    return cv2.cvtColor(cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)


def _write(p, rgb, q=92):
    ok, buf = cv2.imencode(os.path.splitext(p)[1], cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR) if rgb.ndim == 3 else rgb,
                           [cv2.IMWRITE_JPEG_QUALITY, q])
    buf.tofile(p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('panos', nargs='+')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()
    seg, lama = df.Segmenter(), df.Inpainter()
    print(f'models ready on {seg.device} in {time.time() - t0:.0f} s')
    for p in a.panos:
        t = time.time()
        stem = os.path.splitext(os.path.basename(p))[0]
        pano = _read(p)
        empty, mask = df.defurnish(pano, seg, lama)
        _write(os.path.join(a.out, f'{stem}_empty.jpg'), empty)
        _write(os.path.join(a.out, f'{stem}_mask.png'), (mask * 255).astype(np.uint8))
        w = 2048
        cmp_ = np.concatenate([cv2.resize(pano, (w, w // 2), interpolation=cv2.INTER_AREA),
                               cv2.resize(empty, (w, w // 2), interpolation=cv2.INTER_AREA)], 0)
        _write(os.path.join(a.out, f'{stem}_compare.jpg'), cmp_, 88)
        print(f'{stem}: {time.time() - t:.0f} s')


if __name__ == '__main__':
    main()
