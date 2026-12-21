"""spot_align: relative pose of 360 spots from the photos themselves (no capture rules for the user).

Each spot's pano is re-projected to a top-down metric image of the FLOOR (camera height known: tripod) and of
the CEILING (height from that spot's layout), centred on the camera, in the spot's own plan frame (room.json
axes). Two spots then see the same floor/ceiling up to a quarter turn (layouts are Manhattan-aligned) + a 2D shift.
For each quarter turn, masked normalised cross-correlation of the high-passed plane images over all shifts (FFT)
-> best turn + shift. Only pairs whose best turn clearly beats the second (margin) are trusted; featureless
pairs (plain corridors) are left to the manual merge. (12/21: SIFT point matches were tried first: too few on
repetitive ceiling lights / furniture-covered floors.)

job params {"room_ids": [...]} (first = reference) -> result {"poses": [{"room_id", "k", "dx", "dz", "ok"}],
"pairs": [...]}. k/dx/dz follow web/src/room/merge.ts (rot +90: (x, z) -> (-z, x)).
"""
import json
import math
import urllib.request

import cv2
import numpy as np

RES = 0.025  # m per px of the top-down images
RADIUS = 8.0  # m around the camera


def plane_image(pano, cam, fwd, height):
    """Top-down image of a horizontal plane `height` m above (>0) / below (<0) the camera.
    Pixel (u, v) <-> plan (x, z) = cam + ((u, v) - c) * RES (same axis directions as the plan)."""
    n = int(2 * RADIUS / RES)
    c = n / 2
    u, v = np.meshgrid(np.arange(n) + 0.5 - c, np.arange(n) + 0.5 - c)
    dx, dz = u * RES, v * RES
    r = np.hypot(dx, dz)
    yaw0 = math.atan2(fwd[0], -fwd[1])
    lon = np.arctan2(dx, -dz) - yaw0
    lat = np.arctan2(height, np.maximum(r, 1e-3))
    H, W = pano.shape[:2]
    mx = (((lon / (2 * np.pi) + 0.5) % 1.0) * W).astype(np.float32)
    my = ((0.5 - lat / np.pi) * H).astype(np.float32)
    img = cv2.remap(pano, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
    # keep the useful ring: very close = camera/tripod, far = grazing angle (smeared)
    keep = (r > 0.6) & (np.abs(lat) > math.radians(12))
    img[~keep] = 0
    return img, keep


DS = 2  # correlation at 5 cm px
MIN_MARGIN = 1.25  # best rotation score / second best: below this the photos do not decide
MIN_SCORE = 0.45  # 12/21 tests: right pairs 0.52 / 0.66, wrong ones <= 0.47 with margin <= 1.2


def planes(pano, room):
    """High-passed floor + ceiling top-down images (5 cm px) with their valid masks."""
    t = room['texture']
    cam = t['camera_position']
    fwd = t.get('pano_forward') or [0, -1]
    out = []
    for h in (-cam[1], room['ceiling_height'] - cam[1]):  # floor, ceiling
        img, keep = plane_image(pano, cam, fwd, h)
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        g = cv2.resize(g, None, fx=1 / DS, fy=1 / DS, interpolation=cv2.INTER_AREA)
        k = cv2.resize(keep.astype(np.uint8), None, fx=1 / DS, fy=1 / DS, interpolation=cv2.INTER_NEAREST)
        g = g - cv2.GaussianBlur(g, (0, 0), 6)  # structure, not brightness
        k = cv2.erode(k, np.ones((15, 15), np.uint8)).astype(np.float32)  # drop ring/hole borders
        out.append((g * k, k))
    return out


def _ncc_map(A, B):
    """Masked NCC of B shifted over A for every shift (FFT); peak (r, c) means B content at +shift lies on A."""
    (a, ma), (b, mb) = A, B
    n = a.shape[0]
    N = 2 * n
    def F(x):
        z = np.zeros((N, N), np.float32)
        z[:n, :n] = x
        return np.fft.rfft2(z)
    corr = lambda x, y: np.fft.irfft2(F(x) * np.conj(F(y)), s=(N, N))
    num = corr(a, b)
    cnt = corr(ma, mb)
    ea = corr(a * a, mb)
    eb = corr(ma, b * b)
    return num / np.sqrt(np.maximum(ea * eb, 1e-6)) * (cnt > 0.15 * n * n)


def match_pair(Pa, Pb):
    """Best quarter turn k + shift of spot B's planes onto spot A's. Returns dict or None."""
    res = []
    for k in range(4):
        Bk = [(np.rot90(b, -k).copy(), np.rot90(m, -k).copy()) for b, m in Pb]  # = merge.ts rot applied k times
        sc = _ncc_map(Pa[0], Bk[0]) + _ncc_map(Pa[1], Bk[1])
        r, c = np.unravel_index(int(np.argmax(sc)), sc.shape)
        res.append((float(sc[r, c]), k, r, c, sc.shape[0]))
    res.sort(reverse=True)
    best, second = res[0], res[1]
    score, k, r, c, N = best
    sr = r - N if r > N // 2 else r
    sc_ = c - N if c > N // 2 else c
    return {"k": k, "shift_m": [sc_ * RES * DS, sr * RES * DS], "score": round(score, 3),
            "margin": round(score / max(second[0], 1e-6), 3)}


def pose_from(m, cam_a, cam_b):
    """merge.ts pose of B in A's frame: pA = R^k (pB - camB) + camA + shift."""
    R = np.linalg.matrix_power(np.array([[0, -1], [1, 0]], float), m['k'])
    ca = np.array([cam_a[0], cam_a[2]])
    cb = np.array([cam_b[0], cam_b[2]])
    d = ca + np.array(m['shift_m']) - R @ cb
    return round(float(d[0]), 3), round(float(d[1]), 3)


def align(rooms, panos, log=print):
    """rooms/panos in spot order; spot 0 is the reference. Greedy spanning tree on confident pairs."""
    P = [planes(p, r) for p, r in zip(panos, rooms)]
    n = len(rooms)
    pairs = {}
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            m = match_pair(P[i], P[j])  # j expressed in i's frame
            dx, dz = pose_from(m, rooms[i]['texture']['camera_position'], rooms[j]['texture']['camera_position'])
            ok = m['margin'] >= MIN_MARGIN and m['score'] >= MIN_SCORE
            pairs[(i, j)] = {"k": m['k'], "dx": dx, "dz": dz, "score": m['score'], "margin": m['margin'], "ok": ok}
            log(f"  pair {i}<-{j}: k {m['k']} shift {np.round(m['shift_m'], 2).tolist()} score {m['score']} margin {m['margin']} ok {ok}")
    placed = {0: (0, 0.0, 0.0)}
    while len(placed) < n:
        best = None
        for (i, j), p in pairs.items():
            if i in placed and j not in placed and p['ok'] and (best is None or p['score'] * p['margin'] > best[2]['score'] * best[2]['margin']):
                best = (i, j, p)
        if best is None:
            break
        i, j, p = best
        ki, dxi, dzi = placed[i]
        R = np.array([[0, -1], [1, 0]], float)
        Rki = np.linalg.matrix_power(R, ki)
        d = Rki @ np.array([p['dx'], p['dz']]) + np.array([dxi, dzi])
        placed[j] = ((ki + p['k']) % 4, float(d[0]), float(d[1]))
    poses = []
    for j in range(n):
        if j in placed:
            k, dx, dz = placed[j]
            poses.append({"k": k, "dx": round(dx, 3), "dz": round(dz, 3), "ok": True})
        else:
            poses.append({"k": 0, "dx": 0.0, "dz": 0.0, "ok": False})
    return poses, [{"a": i, "b": j, **p} for (i, j), p in pairs.items()]


def _fetch(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return cv2.imdecode(np.frombuffer(r.read(), np.uint8), cv2.IMREAD_COLOR)


def handle(sb, job):
    ids = (job.get('params') or {}).get('room_ids') or []
    if len(ids) < 2:
        raise ValueError('spot_align needs room_ids (2 or more)')
    rows = {r['id']: r for r in sb.table('rooms').select('id,room').in_('id', ids).execute().data}
    rooms = [rows[i]['room'] for i in ids]
    panos = []
    for r in rooms:
        path = r['texture']['panorama_path']
        key = path[len('outputs/'):]
        panos.append(cv2.imdecode(np.frombuffer(sb.storage.from_('outputs').download(key), np.uint8), cv2.IMREAD_COLOR))
    poses, pairs = align(rooms, panos)
    return {"version": 1, "poses": [{"room_id": i, **p} for i, p in zip(ids, poses)], "pairs": pairs}
