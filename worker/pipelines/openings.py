"""openings: find doors and windows automatically (12/22 user: HorizonNet gives walls only; adding doors by hand
is hard because the plan does not show which wall is which).

1. Every wall is unrolled from the 360 photo into a straight-on metric image (the room geometry is known:
   wall ends, ceiling height, camera position) -> pixel (u, v) = (metres along the wall, metres above the floor).
2. A zero-shot detector (Grounding DINO tiny, Apache-2.0, weights downloaded at run time) looks for
   "door" and "window" on that image.
3. Boxes are already in metres: offset / width / sill / height on that wall. Plausibility filters per type,
   overlaps merged. Results are suggestions: openings[] items carry "auto": true + score, the user checks them
   in the room editor. User-made openings are never touched.

Merged rooms (texture.panoramas[]): each wall uses the nearest camera on its interior side (same rule as the web
shell), so a wall is read from the photo that sees it best.

Job: room_layout with params {"mode": "openings", "room_id": ...} (jobs.type allows only 3 types) -> updates the
room row, result {"openings": [...], "walls": [...]}. Also run on new rooms by room_layout when available.
"""
import math
import os
import time

import cv2
import numpy as np

MODEL_ID = os.environ.get('OPENINGS_MODEL', 'IDEA-Research/grounding-dino-tiny')
PX_PER_M = 120  # unrolled wall image resolution
MAX_W_PX = 3000
TILE_ASPECT = 3.0  # long walls are cut into tiles of 3x the wall height (the detector squashes wide images:
# 14 m wall -> 248 px high, windows missed); 4 m tiles found more but also many false doors on plain panels
TILE_OVERLAP = 0.25
BOX_T = 0.30  # detector score thresholds
TEXT_T = 0.25
_model = None


def _load():
    global _model
    if _model is None:
        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
        dev = 'cuda' if torch.cuda.is_available() else 'cpu'
        proc = AutoProcessor.from_pretrained(MODEL_ID)
        model = AutoModelForZeroShotObjectDetection.from_pretrained(MODEL_ID).to(dev).eval()
        _model = (proc, model, dev)
    return _model


def available():
    try:
        import transformers  # noqa: F401
        return True
    except ImportError:
        return False


# ---------- geometry ----------
def _signed_area(p):
    return sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p))) / 2


def views_of(room):
    """[(path, cam[3], fwd[2])] for a single or merged room."""
    t = room.get('texture') or {}
    pans = t.get('panoramas') or room.get('panoramas')
    if pans:
        return [(p['path'], p['camera_position'], p.get('pano_forward') or [0, -1]) for p in pans]
    if t.get('panorama_path'):
        return [(t['panorama_path'], t['camera_position'], t.get('pano_forward') or [0, -1])]
    return []


def wall_camera(views, a, b, inward):
    """Index of the nearest camera on the interior side of wall a->b (web shell.ts wallCamera)."""
    mx, mz = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    nx, nz = -(b[1] - a[1]) * inward, (b[0] - a[0]) * inward
    best, bd = 0, math.inf
    for i, (_, cam, _) in enumerate(views):
        dx, dz = cam[0] - mx, cam[2] - mz
        d = math.hypot(dx, dz) + (1000 if dx * nx + dz * nz <= 0 else 0)
        if d < bd:
            best, bd = i, d
    return best


def unroll_wall(pano, cam, fwd, a, b, height):
    """Straight-on image of wall a->b (seen from inside): column = metres from a, row 0 = ceiling."""
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    ppm = min(PX_PER_M, MAX_W_PX / max(L, 1e-3))
    W, H = max(8, int(L * ppm)), max(8, int(height * ppm))
    s = (np.arange(W) + 0.5) / ppm  # metres along the wall
    y = height - (np.arange(H) + 0.5) / ppm  # metres above the floor (row 0 = top)
    S, Y = np.meshgrid(s, y)
    ux, uz = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    X = a[0] + ux * S - cam[0]
    Z = a[1] + uz * S - cam[2]
    Yc = Y - cam[1]
    yaw = math.atan2(fwd[0], -fwd[1])
    lon = np.arctan2(X, -Z) - yaw
    lat = np.arctan2(Yc, np.hypot(X, Z))
    ph, pw = pano.shape[:2]
    mx = (((lon / (2 * np.pi) + 0.5) % 1.0) * pw).astype(np.float32)
    my = ((0.5 - lat / np.pi) * ph).astype(np.float32)
    img = cv2.remap(pano, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
    return img, ppm


# ---------- detection ----------
def detect(img_bgr):
    """[(label, score, x0, y0, x1, y1)] in pixels."""
    import torch
    from PIL import Image
    proc, model, dev = _load()
    im = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB))
    # distractors are asked for too: a whiteboard / TV / cabinet box that coincides with a "window" / "door"
    # box wins (12/22 meeting room 2: whiteboard read as window, TV close-up as window)
    inputs = proc(images=im, text='a door. a window. a whiteboard. a television. a cabinet.', return_tensors='pt').to(dev)
    with torch.no_grad():
        out = model(**inputs)
    res = proc.post_process_grounded_object_detection(
        out, inputs.input_ids, threshold=BOX_T, text_threshold=TEXT_T, target_sizes=[im.size[::-1]])[0]
    labels = res.get('text_labels') or res.get('labels')
    dets, other = [], []
    for lab, sc, box in zip(labels, res['scores'].tolist(), res['boxes'].tolist()):
        lab = str(lab)
        kind = 'door' if 'door' in lab else 'window' if 'window' in lab else None
        (dets if kind else other).append((kind or lab, float(sc), *box))

    def iou(a, b):
        ix = max(0, min(a[4], b[4]) - max(a[2], b[2]))
        iy = max(0, min(a[5], b[5]) - max(a[3], b[3]))
        inter = ix * iy
        u = (a[4] - a[2]) * (a[5] - a[3]) + (b[4] - b[2]) * (b[5] - b[3]) - inter
        return inter / u if u > 0 else 0
    keep = [d for d in dets if not any(iou(d, o) > 0.6 and o[1] >= d[1] - 0.05 for o in other)]
    return keep, other


def detect_tiled(img, ppm):
    W = img.shape[1]
    tw = int(TILE_ASPECT * img.shape[0])
    step = int(tw * (1 - TILE_OVERLAP))
    if W <= tw * 1.15:
        return detect(img)
    # whole wall too (squashed, but it sees a long window band as one) + tiles; duplicates merged later
    dets, other = detect(img)
    x = 0
    while True:
        x = min(x, W - tw)
        d, o = detect(img[:, x:x + tw])
        dets += [(k, sc, x0 + x, y0, x1 + x, y1) for k, sc, x0, y0, x1, y1 in d]
        other += [(k, sc, x0 + x, y0, x1 + x, y1) for k, sc, x0, y0, x1, y1 in o]
        if x + tw >= W:
            break
        x += step
    return dets, other


def join_windows(ops):
    """One window cut by tile borders (or a band of panes) -> one box: same wall, overlapping or touching
    (<= 0.15 m) horizontally and mostly the same height band."""
    ws = sorted([o for o in ops if o['type'] == 'window'], key=lambda o: (o['wall_index'], o['offset']))
    out = []
    for o in ws:
        p = out[-1] if out else None
        if p and p['wall_index'] == o['wall_index'] and o['offset'] <= p['offset'] + p['width'] + 0.15:
            lo, hi = max(p['sill'], o['sill']), min(p['sill'] + p['height'], o['sill'] + o['height'])
            if hi - lo > 0.5 * min(p['height'], o['height']):
                right = max(p['offset'] + p['width'], o['offset'] + o['width'])
                top = max(p['sill'] + p['height'], o['sill'] + o['height'])
                p['sill'] = round(min(p['sill'], o['sill']), 2)
                p['width'] = round(right - p['offset'], 2)
                p['height'] = round(top - p['sill'], 2)
                p['score'] = max(p['score'], o['score'])
                continue
        out.append(dict(o))
    return [o for o in ops if o['type'] != 'window'] + out


def to_opening(kind, score, box, ppm, L, H, wall_index):
    x0, y0, x1, y1 = box
    off, right = max(0.0, x0 / ppm), min(L, x1 / ppm)
    top, bottom = H - y0 / ppm, H - y1 / ppm  # metres above floor
    width, sill, height = right - off, max(0.0, bottom), min(H, top) - max(0.0, bottom)
    if kind == 'door':
        # judged by the TOP edge (1.8-3.0 m): the bottom is often hidden by tables/chairs in front (12/22 lounge:
        # far doors came out with the bottom at 0.4 m). A "door" floating higher up is a cabinet / window.
        door_top = min(top, H)
        if sill > 0.55 or not (0.5 <= width <= 2.6) or not (1.8 <= door_top <= min(H, 3.0) + 0.05):
            return None
        sill = 0.0
        height = round(min(door_top, H - 0.01), 2)
    else:
        if width < 0.35 or height < 0.35 or (sill < 0.05 and height > 0.85 * H):
            return None  # too small, or floor-to-ceiling (glass door / glass wall / something close) -> skip
    return {'type': kind, 'wall_index': wall_index, 'offset': round(off, 2), 'width': round(width, 2),
            'height': round(height, 2), 'sill': round(sill, 2), 'auto': True, 'score': round(score, 2)}


def _overlap(a, b):
    if a['wall_index'] != b['wall_index']:
        return 0.0
    ix = min(a['offset'] + a['width'], b['offset'] + b['width']) - max(a['offset'], b['offset'])
    iy = min(a['sill'] + a['height'], b['sill'] + b['height']) - max(a['sill'], b['sill'])
    if ix <= 0 or iy <= 0:
        return 0.0
    return ix * iy / min(a['width'] * a['height'], b['width'] * b['height'])


def find_openings(room, panos, log=print, debug_dir=None):
    """panos: {path: bgr image}. Returns (openings, per-wall report)."""
    poly = room['floor_polygon']
    H = float(room['ceiling_height'])
    views = views_of(room)
    if not views:
        return [], []
    inward = 1 if _signed_area(poly) > 0 else -1
    found, rep = [], []
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L < 0.5:
            continue
        vi = wall_camera(views, a, b, inward)
        path, cam, fwd = views[vi]
        img, ppm = unroll_wall(panos[path], cam, fwd, a, b, H)
        t0 = time.time()
        dets, other = detect_tiled(img, ppm)
        kept = [o for o in (to_opening(d[0], d[1], d[2:], ppm, L, H, i) for d in dets) if o]
        if os.environ.get('OPENINGS_DEBUG'):
            for d in dets:
                x0, y0, x1, y1 = d[2:]
                log(f'    wall {i} {d[0]} {d[1]:.2f} off {x0 / ppm:.2f} w {(x1 - x0) / ppm:.2f} bottom {H - y1 / ppm:.2f} top {H - y0 / ppm:.2f}')
        rep.append({'wall_index': i, 'length': round(L, 2), 'camera': vi, 'raw': len(dets), 'kept': len(kept),
                    'seconds': round(time.time() - t0, 1)})
        if debug_dir:
            dbg = img.copy()
            for k, s, x0, y0, x1, y1 in other:
                cv2.rectangle(dbg, (int(x0), int(y0)), (int(x1), int(y1)), (128, 128, 128), 1)
                cv2.putText(dbg, f'{k[:10]} {s:.2f}', (int(x0) + 3, int(y1) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (90, 90, 90), 1)
            for k, s, x0, y0, x1, y1 in dets:
                cv2.rectangle(dbg, (int(x0), int(y0)), (int(x1), int(y1)), (0, 165, 255) if k == 'door' else (255, 200, 0), 2)
                cv2.putText(dbg, f'{k} {s:.2f}', (int(x0) + 3, int(y0) + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            os.makedirs(debug_dir, exist_ok=True)
            cv2.imencode('.jpg', dbg)[1].tofile(os.path.join(debug_dir, f'wall{i}.jpg'))
        found += kept
    # same opening found twice (or door + window on one glass door): keep one. Windows: the larger box first, so
    # a whole window wins over its single panes; doors: the higher score.
    found.sort(key=lambda o: -(o['width'] * o['height'] if o['type'] == 'window' else 100 + o['score']))
    out = []
    for o in found:
        if all(_overlap(o, p) < 0.5 for p in out):
            out.append(o)
    out = join_windows(out)
    # a "door" inside a window that starts above the floor = one pane of the window
    wins = [o for o in out if o['type'] == 'window' and o['sill'] > 0.3]
    out = [o for o in out if o['type'] == 'window' or all(_overlap(o, w) < 0.6 for w in wins)]
    log(f'  openings: {len(out)} ({sum(o["type"] == "door" for o in out)} doors) from {len(rep)} walls')
    return out, rep


def merge_into(room, auto):
    """Replace earlier auto openings, keep the user's, drop auto ones that overlap a user opening."""
    user = [o for o in room.get('openings') or [] if not o.get('auto')]
    room['openings'] = user + [o for o in auto if all(_overlap(o, u) < 0.3 for u in user)]
    return room


def _download(sb, path):
    key = path[len('outputs/'):] if path.startswith('outputs/') else path
    return cv2.imdecode(np.frombuffer(sb.storage.from_('outputs').download(key), np.uint8), cv2.IMREAD_COLOR)


def handle(sb, job):
    rid = (job.get('params') or {}).get('room_id')
    if not rid:
        raise ValueError('openings needs room_id')
    row = sb.table('rooms').select('id,room').eq('id', rid).execute().data[0]
    room = row['room']
    panos = {p: _download(sb, p) for p, _, _ in views_of(room)}
    if not panos:
        raise ValueError('room has no 360 photo')
    auto, rep = find_openings(room, panos)
    room = merge_into(room, auto)
    room['openings_auto'] = {'model': MODEL_ID, 'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'walls': rep}
    sb.table('rooms').update({'room': room}).eq('id', rid).execute()
    return {'version': 1, 'room_id': rid, 'openings': auto, 'walls': rep}
