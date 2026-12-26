"""room_layout: room photos (2 rows, rotate in place) or a 2:1 pano -> room.json (M1 + M2).

Contract (CLAUDE.md section 3):
  params {"capture":"frames|pano","camera_height_m":1.5, "rows":{"up":n,"down":n}}
  input_paths inputs/<id>/{up,down}/NN.jpg | inputs/<id>/pano.jpg
  result = room.json {"version":1,"unit":"m","up":"y","floor_polygon","ceiling_height","openings",
                      "scale":{...},"texture":{"panorama_path","camera_position"},"user_corrected":false}
          + room_id, layout_path, debug
Geometry: meters, Y-up, right-handed. Plan coords (x, z) with the camera at the pano centre:
  lon = (u - 0.5) * 2pi; plan direction (sin lon, -cos lon) -> pano centre column (first shot) looks to -z.
  floor_polygon: corners in capture order (clockwise turn = increasing lon), positive shoelace area in
  (x, z) like the contract example; wall i = vertex i -> i+1; wall 0 = the wall the first shot faced.
  Translated so min x = min z = 0; texture.camera_position is the pano centre in room coords.

    from pipelines import room_layout
    room_layout.setup()                       # clones HorizonNet + downloads ckpt (~330 MB) once
    loop.register('room_layout', room_layout.handle)
"""
import json
import math
import os
import time

import cv2
import numpy as np

from pipelines import horizon, scale, stitch

PANO_W = 2048
MAX_PANO_BYTES = 1024 * 1024
OPENINGS = os.environ.get('OPENINGS', '1') != '0'  # 12/22 door/window suggestions (Grounding DINO tiny, Apache-2.0)
DEPTH_CHECK = os.environ.get('DEPTH_CHECK') == '1'  # optional MoGe-2 wall correction (worker/.env)
MIN_PER_ROW = 6
# Q2 eval period (until T12): keep room photos (~8 MB/room) so the pipeline can be re-run locally on them
KEEP_INPUTS = True
TRIPOD_SIGMA = 0.02  # log-sigma of a tape-measured tripod height (~3 cm at 1.4 m)


def setup(repo_dir=None, ckpt_path=None):
    horizon.setup(repo_dir, ckpt_path)


def _axis(a, b, tol=0.12):
    dx, dz = abs(b[0] - a[0]), abs(b[1] - a[1])
    return min(dx, dz) <= tol * max(math.hypot(dx, dz), 1e-6)


def fix_corner_order(pts):
    """Corners almost in line with the camera (a wall seen edge-on) can come out of HorizonNet in swapped
    order -> two slanted walls forming a sawtooth. Swap such a neighbour pair when that makes every wall
    around it axis-aligned (12/21 lounge spot 2)."""
    pts = list(pts)
    n = len(pts)
    if n < 6:
        return pts
    for _ in range(n):
        changed = False
        for i in range(n):
            a, b, c, d = (pts[(i + k) % n] for k in (-1, 0, 1, 2))
            before = _axis(a, b) and _axis(b, c) and _axis(c, d)
            if not before and _axis(a, c) and _axis(c, b) and _axis(b, d):
                pts[i % n], pts[(i + 1) % n] = c, b
                changed = True
        if not changed:
            break
    return pts


def _ray_depths(poly, dirs):
    """Distance from the origin along each unit direction to the first polygon wall (inf if none)."""
    P = np.asarray(poly, float)
    A, B = P, np.roll(P, -1, axis=0)
    E = B - A  # (m, 2)
    dx, dz = dirs[:, 0:1], dirs[:, 1:2]  # (k, 1)
    den = dx * E[None, :, 1] - dz * E[None, :, 0]  # cross(d, e)
    with np.errstate(divide='ignore', invalid='ignore'):
        t = (A[None, :, 0] * E[None, :, 1] - A[None, :, 1] * E[None, :, 0]) / den  # along the ray
        u = (A[None, :, 0] * dz - A[None, :, 1] * dx) / den  # along the edge
    ok = (np.abs(den) > 1e-9) & (t > 1e-6) & (u >= -1e-6) & (u <= 1 + 1e-6)
    return np.where(ok, t, np.inf).min(axis=1)


def _fit_error(poly, bdirs, bdist):
    t = _ray_depths(poly, bdirs)
    return float(np.mean(np.minimum(np.abs(np.log(np.maximum(t, 1e-3) / bdist)), 0.5)))


def prune_false_corners(pts, bdirs, bdist, gain=0.004):
    """HorizonNet's general layout can add corners that are not in its own ceiling boundary (12/21 lounge
    spot 2: a 2.3 m notch in a flat wall). Remove runs of 1-3 corners, closing the gap with one right-angle
    corner (or none if the neighbours line up), whenever the polygon then follows the boundary better."""
    from shapely.geometry import Point, Polygon
    pts = [tuple(p) for p in pts]
    err = _fit_error(pts, bdirs, bdist)
    while len(pts) > 4:
        best = None
        n = len(pts)
        for i in range(n):
            for L in (1, 2, 3):
                if n - L < 3:
                    continue
                a, b = pts[(i - 1) % n], pts[(i + L) % n]
                keep = [pts[(i + L + j) % n] for j in range(n - L)]  # starts at b, ends at a
                opts = [keep] if _axis(a, b) else [keep + [(a[0], b[1])], keep + [(b[0], a[1])]]
                for q in opts:
                    if len(q) < 4:
                        continue
                    poly = Polygon(q)
                    if not poly.is_valid or not poly.contains(Point(0, 0)):
                        continue
                    if not all(_axis(q[k], q[(k + 1) % len(q)]) for k in range(len(q))):
                        continue
                    e = _fit_error(q, bdirs, bdist)
                    if e < err - gain and (best is None or e < best[0]):
                        best = (e, q)
        if best is None:
            break
        err, pts = best
    return pts


def build_room(cor_id, z0, z1, camera_height_m, align=0.0, camera_sigma=None, ceil_lat=None, prune=True):
    """HorizonNet corners -> room dict (without texture path). Uses ceiling corners (HorizonNet derives
    the layout shape from the ceiling boundary; floor only fixes z1). align (rad): plan rotation that makes
    the walls axis-aligned (from horizon.infer); the pano's centre direction follows (texture.pano_forward)."""
    floor_cam = -z1  # camera-to-floor in HorizonNet units
    ceil_units = (z0 - z1) / floor_cam
    corners = sorted(((u - 0.5) * 2 * math.pi, (0.5 - v) * math.pi) for u, v in cor_id[0::2])  # (lon, lat)
    lons = [c[0] for c in corners]
    # The camera stands inside the room, so consecutive corners are < 180 deg apart. If not, the cuboid fit
    # moved the corners far from the detected wall-wall peaks (distorted pano) -> don't trust the scale.
    consistent = bool(np.diff(lons + [lons[0] + 2 * math.pi]).max() < math.pi)
    sc = scale.estimate(camera_height_m, ceil_units, force_low=not consistent, sigma_camera=camera_sigma)
    m = sc.pop('meters_per_unit')
    pts = []
    for lon, lat in corners:
        d = z0 / math.tan(max(lat, 1e-3)) / floor_cam * m
        pts.append((d * math.sin(lon), -d * math.cos(lon)))
    ca, sa = math.cos(align), math.sin(align)  # u += align rotates plan points CCW in (x, z) math axes
    pts = [(x * ca - z * sa, x * sa + z * ca) for x, z in pts]
    pts = fix_corner_order(pts)
    fit = None
    if ceil_lat is not None:
        W = len(ceil_lat)
        blon = (np.arange(W) + 0.5) / W * 2 * np.pi - np.pi
        bd = z0 / np.tan(np.maximum(ceil_lat, 0.02)) / floor_cam * m
        dirs = np.stack([np.sin(blon), -np.cos(blon)], 1) @ np.array([[ca, sa], [-sa, ca]])
        ok = (ceil_lat > 0.02) & (bd < 30)
        if prune and len(pts) > 4:
            pts = prune_false_corners(pts, dirs[ok], bd[ok])
        fit = _fit_error(pts, dirs[ok], bd[ok])  # how well the outline follows the detected ceiling line
    # wall 0 = wall crossing lon 0 (first shot): start at the last corner with lon <= 0
    neg = [i for i, l in enumerate(lons) if l <= 0]
    i0 = neg[-1] if neg else len(pts) - 1
    pts = pts[i0:] + pts[:i0]
    xs, zs = [p[0] for p in pts], [p[1] for p in pts]
    mx, mz = min(xs), min(zs)
    poly = [[round(x - mx, 3), round(z - mz, 3)] for x, z in pts]
    walls = [round(math.dist(poly[i], poly[(i + 1) % len(poly)]), 3) for i in range(len(poly))]
    return {
        "version": 1,
        "unit": "m",
        "up": "y",
        "floor_polygon": poly,
        "ceiling_height": round(ceil_units * m, 3),
        "openings": [],  # HorizonNet finds no doors/windows -> added in the room editor (M3)
        "scale": sc,
        "texture": {"panorama_path": None, "camera_position": [round(-mx, 3), round(m, 3), round(-mz, 3)],
                    "pano_forward": [round(sa, 4), round(-ca, 4)]},
        "user_corrected": False,
        "wall_lengths": walls,
        "layout_consistent": consistent,
        **({"layout_fit": round(fit, 4)} if fit is not None else {}),
    }


def draw_layout(pano, cor_id):
    """Debug overlay (1024x512): wall-wall lines + ceiling/floor corner points."""
    im = cv2.resize(pano, (1024, 512), interpolation=cv2.INTER_AREA)
    for k in range(0, len(cor_id), 2):
        (u, vc), (_, vf) = cor_id[k], cor_id[k + 1]
        x = int(u * 1024)
        cv2.line(im, (x, int(vc * 512)), (x, int(vf * 512)), (0, 255, 0), 2)
        cv2.circle(im, (x, int(vc * 512)), 5, (0, 0, 255), -1)
        cv2.circle(im, (x, int(vf * 512)), 5, (255, 0, 0), -1)
    return im


def encode_jpg(im, max_bytes=MAX_PANO_BYTES):
    for q in (88, 80, 70, 60, 50):
        buf = cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()
        if len(buf) <= max_bytes:
            return buf
    return buf


def make_pano(images_up, images_down=None, pano=None, log=print, meta=None):
    """Either stitch rows or take a given pano; returns (pano BGR 2:1 at PANO_W, info).
    meta: guided-capture per-shot {pitch, roll, yaw} lists {"up": [...], "down": [...]} (params.shots)."""
    if pano is not None:
        return cv2.resize(pano, (PANO_W, PANO_W // 2), interpolation=cv2.INTER_AREA), {"source": "pano"}
    p, info = stitch.stitch_rows(images_up, images_down or [], width=PANO_W, log=log, meta=meta)
    info["source"] = "frames"
    return p, info


AUTO_MIN_WALL = 0.25  # shape 'auto': shorter steps are boundary noise (meeting room 005: an 18 cm step)
AUTO_GAIN = 0.01  # shape 'auto': the free outline must follow the ceiling line this much better than the box


def process(pano, camera_height_m, stitch_info=None, shape='rect', camera_sigma=None):
    """shape 'rect' -> 4-corner cuboid fit; 'free' (L/U-shaped rooms) -> general layout (cuboid fallback);
    'auto' (12/24, 360 photos) -> both, the free one only if it follows the detected ceiling line clearly better
    (CEO office: 'rect' read the column face as a wall, 8.98 x 1.23 m, and the merge needed a hand-made column)."""
    if shape == 'auto':
        rect = process(pano, camera_height_m, stitch_info, 'rect', camera_sigma)
        free = process(pano, camera_height_m, stitch_info, 'free', camera_sigma)
        fr, ff = rect[0].get('layout_fit', 1.0), free[0].get('layout_fit', 1.0)
        ok = free[2]['layout'] == 'general' and len(free[0]['floor_polygon']) > 4 and min(free[0]['wall_lengths']) >= AUTO_MIN_WALL
        pick = free if ok and ff < fr - AUTO_GAIN else rect
        pick[2]['shape_auto'] = {'chosen': 'free' if pick is free else 'rect', 'fit_rect': fr, 'fit_free': ff}
        return pick
    cor_id, z0, z1, kind, align, ceil_lat = horizon.infer(pano, force_cuboid=shape != 'free', return_boundary=True)
    room = build_room(cor_id, z0, z1, camera_height_m, align, camera_sigma, ceil_lat, prune=kind == 'general')
    if stitch_info and stitch_info.get('down_aligned') is False:  # up/down rows not joined -> scale unreliable
        room['scale']['confidence'] = 'low'
        room['capture_warning'] = 'rows_not_overlapping'

    return room, cor_id, {"layout": kind, "z0": z0, "z1": round(z1, 3), "corners": len(cor_id) // 2, "align_deg": round(math.degrees(align), 1)}


def _key(path):
    if not path.startswith('inputs/'):
        raise ValueError(f'input path must start with inputs/: {path}')
    return path[len('inputs/'):]


def _download(sb, key):
    buf = np.frombuffer(sb.storage.from_('inputs').download(key), np.uint8)
    im = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    if im is None:
        raise ValueError(f'not an image: {key}')
    return im


def export_inputs(sb, job_id, dest='/content/drive/MyDrive/room-planner/captures'):
    """Eval helper (Colab): zip a room job's kept photos + params to Drive -> download -> captures/<name>/
    Layout matches scripts/eval_room.py (up/NN.jpg, down/NN.jpg, params.json)."""
    import os, zipfile
    job = sb.table('jobs').select('*').eq('id', job_id).single().execute().data
    os.makedirs(dest, exist_ok=True)
    path = os.path.join(dest, f'{job_id[:8]}.zip')
    with zipfile.ZipFile(path, 'w') as z:
        for p in job.get('input_paths') or []:
            k = _key(p)
            row = 'up' if '/up/' in k else 'down' if '/down/' in k else ''
            z.writestr(f'{row}/{os.path.basename(k)}' if row else os.path.basename(k),
                       sb.storage.from_('inputs').download(k))
        z.writestr('params.json', json.dumps(job.get('params') or {}, ensure_ascii=False, indent=1))
    print('saved', path, f'{os.path.getsize(path) / 2**20:.1f} MB')
    if not os.path.ismount('/content/drive'):  # Drive not mounted (e.g. FURNITURE = False) -> browser download
        try:
            from google.colab import files
            files.download(path)
        except Exception as e:
            print('download failed:', e)
    return path


def handle(sb, job):
    if (job.get('params') or {}).get('mode') == 'spot_align':  # stage 3; jobs.type check allows only 3 types
        from pipelines import spot_align
        return spot_align.handle(sb, job)
    if (job.get('params') or {}).get('mode') == 'openings':  # 12/22: doors/windows from the 360 photo
        from pipelines import openings
        return openings.handle(sb, job)
    t0 = time.time()
    jid = job['id']
    params = job.get('params') or {}
    cam_h = float(params.get('camera_height_m') or 1.5)
    cam_sigma = None
    if params.get('tripod_height_m'):  # 360 camera on a tripod: measured height -> trust it (12/21)
        cam_h = float(params['tripod_height_m'])
        cam_sigma = TRIPOD_SIGMA
    if not 0.5 <= cam_h <= 2.5:
        raise ValueError(f'camera_height_m out of range: {cam_h}')
    keys = [_key(p) for p in (job.get('input_paths') or [])]
    capture = params.get('capture', 'frames')
    if capture == 'pano':
        if len(keys) != 1:
            raise ValueError('capture=pano needs exactly 1 input')
        original = _download(sb, keys[0])
        pano, sinfo = make_pano(None, pano=original)
    elif capture == 'frames':
        up = sorted(k for k in keys if '/up/' in k)
        down = sorted(k for k in keys if '/down/' in k)
        if len(up) < MIN_PER_ROW:
            raise ValueError(f'need >= {MIN_PER_ROW} up-row photos, got {len(up)}')
        pano, sinfo = make_pano([_download(sb, k) for k in up], [_download(sb, k) for k in down],
                               meta=params.get('shots') if params.get('guided') else None)
    else:
        raise ValueError(f'unknown capture: {capture}')

    room, cor_id, hinfo = process(pano, cam_h, sinfo, params.get('room_shape', 'rect'), cam_sigma)
    if DEPTH_CHECK and capture == 'pano' and params.get('tripod_height_m'):
        # 12/21: MoGe-2 moves walls that HorizonNet put on built-ins (bench / counter) to the real wall.
        # Weights CC BY-NC-SA (non-commercial). Off unless DEPTH_CHECK=1 (needs a GPU to be quick: ~3 min on CPU).
        try:
            from pipelines import depth_check
            pts = depth_check.measure(cv2.resize(original, (4096, 2048), interpolation=cv2.INTER_AREA), room)
            new, rep = depth_check.correct(room, pts)
            if any(r['shift_m'] for r in rep):
                # 12/27: suggestion only, never applied. Its moves are >= MIN_MOVE 0.6 m, and wall moves > 0.5 m are
                # never automatic (user rule 12/23); the CEO office re-run showed why: it pushed walls 0.6-1.7 m
                # outward through the column (a self-crossing outline) and past the end wall, so the merge broke.
                room['depth_check'] = {'model': depth_check.MODEL_ID, 'applied': False, 'suggested_polygon': new, 'walls': rep}
        except Exception as e:  # never lose the HorizonNet result because of the optional check
            print(f'  depth check skipped: {e}')
    out = sb.storage.from_('outputs')
    pano_key = f'{jid}/pano.jpg'
    out.upload(pano_key, encode_jpg(pano), {'content-type': 'image/jpeg', 'upsert': 'true'})
    layout_key = f'{jid}/layout.jpg'
    out.upload(layout_key, encode_jpg(draw_layout(pano, cor_id), 300 * 1024), {'content-type': 'image/jpeg', 'upsert': 'true'})
    room['texture']['panorama_path'] = f'outputs/{pano_key}'
    if OPENINGS and capture == 'pano':  # doors/windows suggested right away (optional: needs transformers)
        try:
            from pipelines import openings
            if openings.available():
                auto, rep_ = openings.find_openings(room, {room['texture']['panorama_path']: pano})
                openings.merge_into(room, auto)
                room['openings_auto'] = {'model': openings.MODEL_ID, 'walls': rep_}
        except Exception as e:  # never lose the room because of the optional step
            print(f'  openings skipped: {e}')
    if params.get('group'):  # import_360: which room / spot this photo belongs to (stage 3 merge)
        room['capture_group'] = params['group']
    if isinstance(params.get('video'), dict):  # 12/25 import_360: a walk-through video of this capture went to 집 PC
        room['video'] = {'tag': params['video'].get('tag'), 'status': 'sent', 'stage': '집 PC로 영상 보내는 중',
                         'updated': time.strftime('%Y-%m-%dT%H:%M:%S')}
    out.upload(f'{jid}/room.json', json.dumps(room).encode(), {'content-type': 'application/json', 'upsert': 'true'})
    name = params.get('name') or f"방 {time.strftime('%m-%d %H:%M')}"
    row = sb.table('rooms').insert({'job_id': jid, 'name': name, 'room': room}).execute().data[0]
    if not KEEP_INPUTS:
        sb.storage.from_('inputs').remove(keys)  # free-tier storage: processed photos are deleted
    print(f"  room {room['wall_lengths']} ceil {room['ceiling_height']} conf {room['scale']['confidence']}", flush=True)
    return {**room, 'room_id': row['id'], 'layout_path': f'outputs/{layout_key}',
            'debug': {'stitch': sinfo, 'horizon': hinfo, 'seconds': round(time.time() - t0, 1)}}
