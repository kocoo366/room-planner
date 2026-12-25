"""People out of a 360 photo (12/25 user: the photographer stood in the meeting-room shot and should not appear).

Grounding DINO tiny (Apache-2.0, same model as openings.py, weights at run time) looks for "a person" on overlapping
square tiles of the equirect photo (seam included: the tiles wrap around), boxes are grown a little, the person's own
shadow on the wall beside them is added (shadow_mask), and all of it is filled by LaMa (recon/defurnish Inpainter;
OpenCV inpaint if LaMa cannot load). Used by scripts/import_360.py
--hide-people before anything is uploaded or sent; the camera original is untouched.

  python worker/pipelines/hide_people.py <in.jpg> <out.jpg>      (prints the boxes)
"""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipelines import openings  # noqa: E402  (shares the loaded detector)

PERSON_T = 0.30
GROW = 0.08          # box grown by this share of its size on each side (hair, shoes, shadow edge)
DETECT_H = 960       # detection on a copy this tall
FILL_W = 1600        # inpaint on a copy this wide (OpenCV fallback)
SHADOW_W = 2048      # shadow search on a copy this wide
SHADOW_R = (0.60, 0.94)  # a cast shadow is this much darker than the wall around it (darker = an object, not shadow)


def find_people(img):
    """-> list of (score, x0, y0, x1, y1) in pixels of img (x may run past the right edge: wraps)."""
    import torch
    from PIL import Image
    proc, model, dev = openings._load()
    H, W = img.shape[:2]
    s = DETECT_H / H
    small = cv2.resize(img, (round(W * s), DETECT_H), interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    wrap = np.concatenate([small, small[:, : h]], axis=1)  # tiles may cross the seam
    step = h // 2
    boxes = []
    for x0 in range(0, w, step):
        tile = wrap[:, x0: x0 + h]
        im = Image.fromarray(cv2.cvtColor(tile, cv2.COLOR_BGR2RGB))
        inputs = proc(images=im, text='a person.', return_tensors='pt').to(dev)
        with torch.no_grad():
            out = model(**inputs)
        res = proc.post_process_grounded_object_detection(out, inputs.input_ids, threshold=PERSON_T,
                                                          text_threshold=0.25, target_sizes=[im.size[::-1]])[0]
        for sc, b in zip(res['scores'].tolist(), res['boxes'].tolist()):
            if (b[2] - b[0]) > 0.9 * h:  # a whole-tile box is not a person
                continue
            boxes.append((float(sc), (b[0] + x0) / s, b[1] / s, (b[2] + x0) / s, b[3] / s))
    return boxes


def mask_from(boxes, H, W):
    m = np.zeros((H, W), np.uint8)
    for _, x0, y0, x1, y1 in boxes:
        gx, gy = (x1 - x0) * GROW, (y1 - y0) * GROW
        xa, xb = int(x0 - gx), int(x1 + gx)
        ya, yb = max(0, int(y0 - gy)), min(H, int(y1 + gy))
        cols = np.arange(xa, xb) % W  # wrap around the seam
        m[ya:yb, cols] = 255
    return m


def shadow_mask(img, boxes):
    """The person's own shadow on the wall beside them (12/25 meeting room: a person-shaped grey shape stayed on the
    wall after the person was filled). Brightness vs the wall around it (grey closing, wide horizontal kernel = the
    wall with narrow dark shapes removed); soft shadows are 0.60-0.94 of it and smooth. Kept: connected pieces in a
    band beside a person box (1.5 box widths, same height range down to the floor), at least 40 % of the person's
    height, mostly inside the band. -> uint8 mask at img size."""
    H0, W0 = img.shape[:2]
    W, H = SHADOW_W, SHADOW_W // 2
    s = W / W0
    sm = cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA)
    L = cv2.cvtColor(sm, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32)
    pad = W // 8
    Lw = np.concatenate([L[:, -pad:], L, L[:, :pad]], 1)
    B = cv2.morphologyEx(Lw, cv2.MORPH_CLOSE, np.ones((1, int(W * 0.08) | 1), np.uint8))[:, pad:-pad]
    B = cv2.GaussianBlur(B, (0, 0), 3)
    r = L / np.maximum(B, 1)
    gx, gy = cv2.Sobel(L, cv2.CV_32F, 1, 0), cv2.Sobel(L, cv2.CV_32F, 0, 1)
    smooth = cv2.blur(np.hypot(gx, gy), (7, 7)) < 40
    cand = ((r > SHADOW_R[0]) & (r < SHADOW_R[1]) & smooth).astype(np.uint8)
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    out = np.zeros((H, W), np.uint8)
    for _, x0, y0, x1, y1 in boxes:
        x0, y0, x1, y1 = x0 * s, y0 * s, x1 * s, y1 * s
        bw, bh = x1 - x0, y1 - y0
        band = np.zeros((H, W), np.uint8)
        ya, yb = int(y0), min(H, int(y1 + 0.1 * bh))
        cols = np.r_[np.arange(int(x0 - 1.5 * bw), int(x0)), np.arange(int(x1), int(x1 + 1.5 * bw))] % W
        band[ya:yb, cols] = 1
        pm = np.zeros((H, W), np.uint8)
        pm[max(0, int(y0)):min(H, int(y1)), np.arange(int(x0), int(x1)) % W] = 1
        n, cc, st, _ = cv2.connectedComponentsWithStats(cand & (1 - pm), connectivity=8)
        for k in range(1, n):
            comp = cc == k
            inside = (comp & (band > 0)).sum()
            if inside < 0.7 * st[k, cv2.CC_STAT_AREA]:
                continue
            ys = np.where(comp.any(1))[0]
            if ys[-1] - ys[0] < 0.4 * bh:
                continue
            out[comp] = 255
    if not out.any():
        return np.zeros((H0, W0), np.uint8)
    # the soft edge (penumbra) is only a little darker: grow into it step by step, never across texture
    weak = ((r < 0.985) & smooth).astype(np.uint8)
    for _ in range(int(W * 0.012)):
        out = cv2.dilate(out, np.ones((3, 3), np.uint8)) & (weak * 255)
    out = cv2.dilate(out, np.ones((15, 15), np.uint8))
    return cv2.resize(out, (W0, H0), interpolation=cv2.INTER_NEAREST)


def fill_lama(img, mask):
    """LaMa (recon/defurnish Inpainter, big-lama) at SHADOW_W width, pasted back inside the mask with a soft edge.
    Wraps the seam itself. Raises if LaMa cannot be loaded (fill() is the fallback)."""
    from pipelines.recon import defurnish as df
    H0, W0 = img.shape[:2]
    W, H = df.WORK_W, df.WORK_W // 2
    rgb = cv2.cvtColor(cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
    m = cv2.resize(mask, (W, H), interpolation=cv2.INTER_NEAREST) > 0
    filled = cv2.cvtColor(df.Inpainter()(rgb, m), cv2.COLOR_RGB2BGR)
    soft = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 2)
    soft = cv2.resize(soft, (W0, H0), interpolation=cv2.INTER_LINEAR)[..., None]
    up = cv2.resize(filled, (W0, H0), interpolation=cv2.INTER_CUBIC)
    return np.clip(img * (1 - soft) + up * soft, 0, 255).astype(np.uint8)


def fill(img, mask):
    """Inpaint at reduced size (big holes), paste back only inside the mask with a soft edge. The photo is rolled
    so the seam is not at a hole (inpaint does not wrap)."""
    H, W = img.shape[:2]
    free = np.where(~mask.any(0))[0]
    shift = -int(free[len(free) // 2]) if len(free) else 0  # a mask-free column becomes the seam
    im = np.roll(img, shift, axis=1)
    mk = np.roll(mask, shift, axis=1)
    s = FILL_W / W
    sm = cv2.resize(im, (FILL_W, round(H * s)), interpolation=cv2.INTER_AREA)
    smk = cv2.resize(mk, (FILL_W, round(H * s)), interpolation=cv2.INTER_NEAREST)
    smk = cv2.dilate(smk, np.ones((5, 5), np.uint8))
    filled = cv2.inpaint(sm, smk, 9, cv2.INPAINT_TELEA)
    big = cv2.resize(filled, (W, H), interpolation=cv2.INTER_CUBIC)
    soft = cv2.GaussianBlur(mk, (0, 0), 6).astype(np.float32)[..., None] / 255
    out = (im * (1 - soft) + big * soft).astype(np.uint8)
    return np.roll(out, -shift, axis=1)


def hide_people(img, return_mask=False):
    """-> (img without people, boxes) or, return_mask=True, (img, boxes, uint8 mask of what was filled)."""
    boxes = find_people(img)
    if not boxes:
        return (img, [], np.zeros(img.shape[:2], np.uint8)) if return_mask else (img, [])
    mask = mask_from(boxes, *img.shape[:2]) | shadow_mask(img, boxes)
    try:
        out = fill_lama(img, mask)
    except Exception as e:  # LaMa weights missing / no torch jit: smooth OpenCV fill
        print(f'LaMa fill unavailable ({e}); OpenCV fill', flush=True)
        out = fill(img, mask)
    return (out, boxes, mask) if return_mask else (out, boxes)


if __name__ == '__main__':
    src, dst = sys.argv[1], sys.argv[2]
    im = cv2.imdecode(np.fromfile(src, np.uint8), cv2.IMREAD_COLOR)
    out, b = hide_people(im)
    print(f'{len(b)} person box(es):', [tuple(round(v) if i else round(v, 2) for i, v in enumerate(x)) for x in b])
    cv2.imencode('.jpg', out, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tofile(dst)
