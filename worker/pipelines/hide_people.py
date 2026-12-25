"""People out of a 360 photo (12/25 user: the photographer stood in the meeting-room shot and should not appear).

Grounding DINO tiny (Apache-2.0, same model as openings.py, weights at run time) looks for "a person" on overlapping
square tiles of the equirect photo (seam included: the tiles wrap around), boxes are grown a little and filled from
the surrounding wall/floor (OpenCV inpaint at reduced size, then pasted back). The fill is a smooth smear, not a
reconstruction: good enough on plain walls, visible on detailed backgrounds. Used by scripts/import_360.py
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
FILL_W = 1600        # inpaint on a copy this wide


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


def hide_people(img):
    """-> (img without people, boxes)."""
    boxes = find_people(img)
    if not boxes:
        return img, []
    return fill(img, mask_from(boxes, *img.shape[:2])), boxes


if __name__ == '__main__':
    src, dst = sys.argv[1], sys.argv[2]
    im = cv2.imdecode(np.fromfile(src, np.uint8), cv2.IMREAD_COLOR)
    out, b = hide_people(im)
    print(f'{len(b)} person box(es):', [tuple(round(v) if i else round(v, 2) for i, v in enumerate(x)) for x in b])
    cv2.imencode('.jpg', out, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tofile(dst)
