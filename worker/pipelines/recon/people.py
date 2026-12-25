"""People out of the video frames BEFORE the mesh (12/25 user: the photographer and their reflection in the glass wall
were painted on the meeting-room walls; "cut them before making the mesh").

Every extracted 360 frame is searched for "a person" (worker/pipelines/hide_people.find_people: Grounding DINO tiny,
wrapping tiles, also finds reflections in glass/TV); the boxes, grown a little, become a mask per cube face:
  <work>/people/f<k>/<frame>.png   (255 = person; only frames with someone in them get files)
recon/mesh.py drops those pixels from the depth (TSDF), recon/texture.py never paints from them. Masked pixels are
not filled: other frames see the same wall without the person. Cached: frames already searched are listed in
<work>/people/done.json. RECON_PEOPLE=0 turns it off.
"""
import json
import os

import cv2
import numpy as np

from . import cubemap

MASK_W = 1024  # ERP mask size before it is cut into faces


def mask_dir(work):
    return os.path.join(work, 'people')


def make(work, frame_paths, size, log=print):
    """frame_paths: {frame stem: ERP jpg}. Returns how many frames have people."""
    if os.environ.get('RECON_PEOPLE', '1') == '0':
        return 0
    from pipelines import hide_people
    out = mask_dir(work)
    os.makedirs(out, exist_ok=True)
    done_p = os.path.join(out, 'done.json')
    done = json.load(open(done_p, encoding='utf-8')) if os.path.exists(done_p) else {}
    todo = [s for s in sorted(frame_paths) if s not in done]
    for i, stem in enumerate(todo):
        img = cv2.imdecode(np.fromfile(frame_paths[stem], np.uint8), cv2.IMREAD_COLOR)
        H, W = img.shape[:2]
        boxes = hide_people.find_people(img)
        done[stem] = len(boxes)
        if boxes:
            m = hide_people.mask_from(boxes, H, W)
            m = cv2.resize(m, (MASK_W, MASK_W // 2), interpolation=cv2.INTER_NEAREST)
            m3 = cv2.merge([m, m, m])
            for k, f in enumerate(cubemap.faces(m3, size)):
                fm = (f[..., 0] > 127).astype(np.uint8) * 255
                if fm.any():
                    d = os.path.join(out, f'f{k}')
                    os.makedirs(d, exist_ok=True)
                    cv2.imencode('.png', fm)[1].tofile(os.path.join(d, stem + '.png'))  # non-ASCII paths ok
        if i % 25 == 24 or i == len(todo) - 1:
            json.dump(done, open(done_p, 'w', encoding='utf-8'))
            log(f'  people: {i + 1}/{len(todo)} frames searched')
    n = sum(1 for v in done.values() if v)
    log(f'people: {n} of {len(done)} frames have someone in them (masked out of the mesh and the textures)')
    return n


def searched(work):
    """Frame stems searched for people, or None (search off / never ran)."""
    p = os.path.join(mask_dir(work), 'done.json')
    if os.environ.get('RECON_PEOPLE', '1') == '0' or not os.path.exists(p):
        return None
    return set(json.load(open(p, encoding='utf-8')))


def load(work, face_name, shape=None):
    """face_name 'f<k>/<stem>.jpg' -> bool mask (True = person) or None."""
    p = os.path.join(mask_dir(work), face_name[:-4] + '.png')
    if not os.path.exists(p):
        return None
    m = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
    if m is None:
        return None
    if shape is not None and m.shape[:2] != tuple(shape[:2]):
        m = cv2.resize(m, (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST)
    return m > 127
