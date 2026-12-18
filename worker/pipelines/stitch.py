"""Stitch rotate-in-place photos (up row + down row) into an equirect panorama (T03 spike -> T07 pipeline).

Office rooms have white walls + repetitive ceiling tiles -> feature matching fails (T03: 3/28 registered).
So we use the capture protocol as prior: each row is one clockwise turn in place, fixed pitch per row.
With pitch fixed, a yaw change is a pure horizontal roll of the equirect image, so we:
  1. project every shot into equirect at yaw 0 (edge map, low res)
  2. per neighbouring pair, find the yaw step that best aligns edges (NCC, 1-D search)
  3. pick focal + pitch whose steps close the loop (sum = 360 deg)
  4. align the down row to the up row by one global yaw offset (intensity NCC)
then render the equirect with feather blending.
Pano convention (= HorizonNet): column u in [0,1) -> lon = (u - 0.5) * 2pi, lon 0 = first up shot,
lon increases to the right (= clockwise seen from above = capture order). Row v -> polar angle v * pi.
"""
import time

import cv2
import numpy as np

PITCHES = [15, 20, 25, 30, 35]           # up-row tilt candidates (deg); down row uses negatives
FOCALS_3264 = list(range(2600, 3700, 100))  # focal grid in px for a 3264-px-tall shot (T20 8MP portrait)


def resize_h(im, work_h):
    s = work_h / im.shape[0]
    return cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)


def rot(yaw, pitch, roll=0.0):
    """camera->world rotation, OpenCV camera frame (x right, y down, z fwd); world up = -y.
    pitch > 0 looks up; roll > 0 turns the camera's x axis toward y (clockwise as seen by the user)."""
    cy, sy, cp, sp = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch)
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    cr, sr = np.cos(roll), np.sin(roll)
    rz = np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]])
    return ry @ rx @ rz


def rays(width):
    h = width // 2
    lon = (np.arange(width) + 0.5) / width * 2 * np.pi - np.pi
    pol = (np.arange(h) + 0.5) / h * np.pi
    lon, pol = np.meshgrid(lon, pol)
    return np.stack([np.sin(pol) * np.sin(lon), -np.cos(pol), np.sin(pol) * np.cos(lon)], -1).astype(np.float32)


def project(im, f, R, d):
    """sample image into equirect directions d; returns (img, weight)."""
    ih, iw = im.shape[:2]
    K = np.array([[f, 0, iw / 2], [0, f, ih / 2], [0, 0, 1]], np.float32)
    p = d @ (K @ R.T).T.astype(np.float32)
    z = p[..., 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        mx = np.where(z > 1e-6, p[..., 0] / z, -1).astype(np.float32)
        my = np.where(z > 1e-6, p[..., 1] / z, -1).astype(np.float32)
    inside = (mx >= 0) & (mx < iw - 1) & (my >= 0) & (my < ih - 1)
    wgt = np.minimum.reduce([mx, iw - 1 - mx, my, ih - 1 - my]) / (0.5 * min(iw, ih))
    wgt = np.where(inside, np.clip(wgt, 0, 1), 0).astype(np.float32) ** 2
    out = cv2.remap(im, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    return out, wgt


def edges(im):
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.GaussianBlur(g, (0, 0), 1.5)
    m = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))
    return np.sqrt(m)  # compress strong edges (lights) so wall/ceiling lines count


def ncc(a, b, m):
    n = m.sum()
    if n < 500:
        return -1.0
    a, b = a[m], b[m]
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-6))


def best_shift(ea, ma, eb, mb, center, rng):
    """shift (px) of b relative to a maximising NCC in overlap."""
    best = (-2.0, center)
    for s in range(center - rng, center + rng + 1):
        e2, m2 = np.roll(eb, s, 1), np.roll(mb, s, 1)
        sc = ncc(ea, e2, ma & m2)
        if sc > best[0]:
            best = (sc, s)
    return best


def row_steps(imgs, f, pitch, W, rolls=None, centers=None, rng_deg=14):
    """pitch: one value (rad) for the row or one per image; rolls (rad) per image or None;
    centers: expected yaw step (px) per pair (guided capture) or None = W / n."""
    d = rays(W)
    n = len(imgs)
    pitches = np.broadcast_to(np.asarray(pitch, float), (n,))
    rolls = np.zeros(n) if rolls is None else np.asarray(rolls, float)
    E, M = [], []
    for im, p, r in zip(imgs, pitches, rolls):
        e, w = project(edges(im), f, rot(0, p, r), d)
        E.append(e)
        M.append(w > 0.05)
    nominal = int(round(W / n))
    steps, scores = [], []
    for i in range(n):
        j = (i + 1) % n
        c = nominal if centers is None else int(np.clip(round(centers[i]), nominal // 2, nominal * 2))
        sc, s = best_shift(E[i], M[i], E[j], M[j], c, int(W * rng_deg / 360))
        steps.append(s)
        scores.append(sc)
    return np.array(steps), np.array(scores), E, M


def solve_row(imgs, pitches, focals, W):
    best = None
    for p in pitches:
        for f in focals:
            steps, scores, _, _ = row_steps(imgs, f, np.radians(p), W)
            closure = steps.sum() - W  # px; 0 = loop closes exactly
            cost = abs(closure) / W * 360 - 2 * scores.mean()  # deg error minus alignment quality
            if best is None or cost < best[0]:
                best = (cost, p, f, steps, scores)
    _, p, f, steps, scores = best
    # distribute loop-closure residual over the weakest links
    steps = steps.astype(float)
    resid = steps.sum() - W
    w = 1.0 - np.clip(scores, 0, 1) + 1e-3
    steps -= resid * w / w.sum()
    yaws = np.concatenate([[0], np.cumsum(steps[:-1])]) / W * 2 * np.pi
    return p, f, yaws, scores


def _close_loop(steps, scores, W):
    # distribute loop-closure residual over the weakest links
    steps = steps.astype(float)
    resid = steps.sum() - W
    w = 1.0 - np.clip(scores, 0, 1) + 1e-3
    steps -= resid * w / w.sum()
    return np.concatenate([[0], np.cumsum(steps[:-1])]) / W * 2 * np.pi


def _cost(steps, scores, W):
    return abs(steps.sum() - W) / W * 360 - 2 * scores.mean()


def _cost_guided(steps, scores, W, centers):
    """Guided: tilt is measured, so pair alignment quality (NCC) is the main signal; loop closure only
    breaks ties (single aliased matches on repetitive tiles break it; weak matches count as expected)."""
    if centers is not None:  # aliased matches (repetitive tiles) jump far from the expected step
        bad = (scores < 0.35) | (np.abs(steps - centers) > 7 / 360 * W)
        steps = np.where(bad, centers, steps)
    return -scores.mean() + 0.003 * abs(steps.sum() - W) / W * 360


def solve_row_guided(imgs, meta, focals, W, roll_sign=None, offsets=(-4, -2, 0, 2, 4)):
    """Guided capture: per-shot pitch/roll measured by the accelerometer (deg). Search only a shared pitch
    offset (sensor/lens mounting bias), the roll sign convention (once) and the focal length."""
    pm = np.radians([m["pitch"] for m in meta])
    rm = np.radians([m["roll"] for m in meta])
    yaw = np.array([m.get("yaw") or 0.0 for m in meta], float)
    n = len(imgs)
    # expected steps from preview tracking (rough); last step closes the loop
    # preview tracking under-counts (T20 test: one turn read as ~315 deg) -> rescale the shape of the steps
    # so the n-1 tracked steps span (n-1)/n of a turn
    if n > 1 and yaw[-1] - yaw[0] > 0:
        d = np.diff(yaw) * (360 * (n - 1) / n) / (yaw[-1] - yaw[0])
        steps_deg = np.append(d, 360 - d.sum())
    else:
        steps_deg = np.full(n, 360 / n)
    # preview tracking is rough (drift, blank walls): blend with the even split and search a narrower window
    nominal = 360 / n
    centers = (0.5 * steps_deg + 0.5 * nominal) / 360 * W if np.all(steps_deg > 0) else None
    rs = 12
    f0 = focals[len(focals) // 2]
    signs = [roll_sign] if roll_sign else [1, -1]
    best_sign = signs[0]
    if len(signs) > 1:
        c = [_cost_guided(*row_steps(imgs, f0, pm, W, s * rm, centers, rs)[:2], W, centers) for s in signs]
        best_sign = signs[int(np.argmin(c))]
    best = None
    for off in offsets:
        for f in focals:
            steps, scores, _, _ = row_steps(imgs, f, pm + np.radians(off), W, best_sign * rm, centers, rs)
            cost = _cost_guided(steps, scores, W, centers)
            if best is None or cost < best[0]:
                best = (cost, off, f, steps, scores)
    _, off, f, steps, scores = best
    if centers is not None:  # drop aliased matches before closing the loop (they'd skew every yaw)
        bad = (scores < 0.35) | (np.abs(steps - centers) > 7 / 360 * W)
        steps = np.where(bad, np.round(centers), steps)
        scores = np.where(bad, 0.0, scores)
    return pm + np.radians(off), best_sign * rm, f, _close_loop(steps, scores, W), scores, off, best_sign


def _row_intensity(imgs, f, p, yaws, d, rolls=None):
    # intensity, not edges: the up/down overlap is a thin band near the horizon where
    # large shapes (table, TV, door) are more reliable than sparse edges (tested on room1)
    acc = np.zeros(d.shape[:2], np.float32)
    ws = np.zeros(d.shape[:2], np.float32)
    n = len(imgs)
    ps = np.broadcast_to(np.asarray(p, float), (n,))
    rs = np.zeros(n) if rolls is None else rolls
    for im, y, pi, ri in zip(imgs, yaws, ps, rs):
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
        e, w = project(g, f, rot(y, pi, ri).astype(np.float32), d)
        acc += e * w
        ws += w
    return acc / np.maximum(ws, 1e-6), ws > 0.05


def stitch_rows(up, down, width=2048, work_h=600, search_w=720, pitches=PITCHES, log=print, meta=None):
    """up/down: lists of BGR images in capture order. meta (guided capture): {"up": [{pitch, roll, yaw}],
    "down": [...]} in degrees, one per image. Returns (pano BGR width x width/2, info dict)."""
    t = time.time()
    up = [resize_h(im, work_h) for im in up]
    down = [resize_h(im, work_h) for im in down]
    # focal grid scales with the image aspect (preview frames are 9:16, photos 3:4; same horizontal view)
    aspect = up[0].shape[1] / up[0].shape[0] / 0.75
    guided = bool(meta) and all(m.get("pitch") is not None and m.get("roll") is not None
                                for k in ("up", "down") for m in (meta.get(k) or []))
    guided = guided and len(meta.get("up") or []) == len(up) and len(meta.get("down") or []) == len(down)
    log(f"stitch: up {len(up)}, down {len(down)}, guided {guided}")
    info = {"guided": guided}
    if guided:
        focals = [f * aspect * work_h / 3264 for f in range(2700, 3400, 100)]
        pu, ru, fu, yu, su, off_u, sign = solve_row_guided(up, meta["up"], focals, search_w)
        info.update({"up_pitch_offset": off_u, "roll_sign": sign, "up_pitch_mean": round(float(np.degrees(pu).mean()), 1)})
    else:
        focals = [f * aspect * work_h / 3264 for f in FOCALS_3264]
        p0, fu, yu, su = solve_row(up, pitches, focals, search_w)
        pu, ru = np.full(len(up), np.radians(p0)), np.zeros(len(up))
        info["up_pitch"] = p0
    rows = [(up, fu, pu, ru, yu)]
    info.update({"focal_3264": round(fu * 3264 / work_h / aspect), "up_ncc_min": round(float(su.min()), 3), "up_ncc_mean": round(float(su.mean()), 3)})
    if down:
        if guided:  # same lens -> same focal; roll sign found on the up row
            pd, rd, fd, yd, sd, off_d, _ = solve_row_guided(down, meta["down"], [fu], search_w, roll_sign=sign)
            info.update({"down_pitch_offset": off_d, "down_pitch_mean": round(float(np.degrees(pd).mean()), 1)})
        else:
            p0, fd, yd, sd = solve_row(down, [-p for p in pitches], [fu], search_w)
            pd, rd = np.full(len(down), np.radians(p0)), np.zeros(len(down))
            info["down_pitch"] = p0
        d = rays(search_w)
        eu, mu = _row_intensity(up, fu, pu, yu, d, ru)
        ed, md = _row_intensity(down, fd, pd, yd, d, rd)
        sc, off = best_shift(eu, mu, ed, md, 0, search_w // 2)
        if sc <= 0.2:  # rows don't overlap (tilted too far apart) or no match -> keep down row unrotated
            off = 0
        yd = yd + off / search_w * 2 * np.pi
        rows.append((down, fd, pd, rd, yd))
        info.update({"down_offset_deg": round(off / search_w * 360, 1), "down_offset_ncc": round(sc, 3), "down_aligned": bool(sc > 0.2),
                     "down_ncc_min": round(float(sd.min()), 3), "down_ncc_mean": round(float(sd.mean()), 3)})
    d = rays(width)
    acc = np.zeros(d.shape, np.float32)
    ws = np.zeros(d.shape[:2], np.float32)
    for imgs, f, ps, rs, yaws in rows:
        for im, y, p, r in zip(imgs, yaws, ps, rs):
            o, w = project(im, f, rot(y, p, r).astype(np.float32), d)
            acc += o.astype(np.float32) * w[..., None]
            ws += w
    pano = (acc / np.maximum(ws, 1e-6)[..., None]).clip(0, 255).astype(np.uint8)
    cov = ws > 0
    covered = np.where(cov.mean(1) > 0.5)[0]
    info.update({"coverage": round(float(cov.mean()), 3),
                 "polar_deg": [round(covered.min() / cov.shape[0] * 180), round(covered.max() / cov.shape[0] * 180)] if len(covered) else None,
                 "seconds": round(time.time() - t, 1)})
    log(f"stitch: {info}")
    return pano, info
