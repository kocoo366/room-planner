"""furniture_fit: real size of a generated furniture model from the tripod 360 crop it was made from (12/23).

The picker's box measure (furniture_measure / web measure.ts) assumes the item faces the camera; a 3 m meeting
table standing at an angle came out 1.63 x 0.96 x 1.09 m (truth ~3.0 x 1.1 x 0.7). Here the generated model
itself is placed in the crop: camera at (0, H, 0) (tripod height), model standing on the floor (y = 0), search
yaw, floor position and per-axis scale so its silhouette matches the item's mask (IoU). The floor contact fixes
the scale (a bigger model farther away would float or sink), so the fitted extents are metres.

Model frame = glTF as normalize() leaves it: y up, bbox bottom-centre at the origin. Room frame and crop camera
= furniture_measure.crop_rays (web three.js crop: lookAt from the origin, up y, vertical fov).
"""
import math

import cv2
import numpy as np

R = 256              # render / mask resolution for the search
LAMBDA = 0.02        # pull per-axis scales toward one another (shape from TRELLIS is usually right)
MIN_IOU = 0.6        # below this the fit is not trusted (occluded item, bad mask)


def _camera(view):
    f = np.asarray(view['dir'], float)
    f /= np.linalg.norm(f)
    x = np.cross([0.0, 1.0, 0.0], -f)
    x /= np.linalg.norm(x)
    y = np.cross(-f, x)
    return f, x, y, math.tan(math.radians(view['fov_deg']) / 2)


def _mask(alpha):
    """Item mask at R x R: threshold, largest connected blob (no opening: thin legs carry the floor contact)."""
    a = np.asarray(alpha, np.float32)
    m = (a > (127 if a.max() > 1.5 else 0.5)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    if n < 2:
        return None
    m = (lab == 1 + int(np.argmax(st[1:, 4]))).astype(np.float32)
    return cv2.resize(m, (R, R), interpolation=cv2.INTER_AREA) > 0.5


def _decimate(V, F, target=1500):
    if len(F) <= target:
        return V, F
    try:
        import fast_simplification
        v, f = fast_simplification.simplify(V.astype(np.float32), F.astype(np.int32), 1 - target / len(F))
        if len(f) > 100:
            return np.asarray(v, float), np.asarray(f)
    except Exception:
        pass
    idx = np.random.default_rng(0).choice(len(F), target, replace=False)  # silhouette stays nearly whole
    return V, F[idx]


class _Fitter:
    def __init__(self, V, F, mask, view, H):
        self.V, self.F, self.mask, self.H = V, F, mask, H
        self.f, self.x, self.y, self.t = _camera(view)
        self.area = mask.sum()
        self.evals = 0

    def world(self, p):
        yaw, lsx, lsy, lsz, px, pz = p
        c, s = math.cos(yaw), math.sin(yaw)
        v = self.V * np.exp([lsx, lsy, lsz])
        return np.stack([c * v[:, 0] + s * v[:, 2] + px, v[:, 1], -s * v[:, 0] + c * v[:, 2] + pz], 1)

    def render(self, P):
        rel = P - [0.0, self.H, 0.0]
        zc = rel @ self.f
        if (zc < 0.05).any():
            return None
        u = (rel @ self.x / zc / self.t + 1) * R / 2
        v = (1 - rel @ self.y / zc / self.t) * R / 2
        img = np.zeros((R, R), np.uint8)
        pts = np.round(np.stack([u, v], 1) * 16).astype(np.int32)
        for tri in pts[self.F]:
            cv2.fillConvexPoly(img, tri, 1, cv2.LINE_8, 4)
        return img.astype(bool)

    def iou(self, p):
        self.evals += 1
        sil = self.render(self.world(p))
        if sil is None:
            return 0.0
        inter = np.logical_and(sil, self.mask).sum()
        return inter / (sil.sum() + self.area - inter + 1e-9)

    def cost(self, p):
        ls = np.asarray(p[1:4])
        return -self.iou(p) + LAMBDA * float(((ls - ls.mean()) ** 2).sum())


def _floor_point(f, x, y, t, H, u, v):
    d = f + ((2 * u / R - 1) * t) * x + ((1 - 2 * v / R) * t) * y
    d /= np.linalg.norm(d)
    if d[1] > -0.02:
        return None
    return np.array([d[0], d[2]]) * (H / -d[1])


def fit(V, F, alpha, view, H, guess_dims=None, log=print):
    """V, F: model in its frame (any scale). alpha: item mask of the crop (any size, square). view: pano_view.
    Returns {'dims': {w, d, h}, 'iou', 'yaw_deg', 'pos', 'evals'} or None."""
    from scipy.optimize import minimize
    V = np.asarray(V, float)
    lo, hi = V.min(0), V.max(0)
    V = V - [(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2]
    ext = hi - lo
    mask = _mask(alpha)
    if mask is None or mask.sum() < 50:
        return None
    V, F = _decimate(V, np.asarray(F))
    ft = _Fitter(V, F, mask, view, float(H))

    # start: front-bottom of the item = lowest mask row's middle, on the floor; centre half a depth behind it
    rows = np.nonzero(mask.any(1))[0]
    yb = rows.max()
    cols = np.nonzero(mask[max(0, yb - 3):yb + 1].any(0))[0]
    p0 = _floor_point(ft.f, ft.x, ft.y, ft.t, ft.H, (cols.min() + cols.max() + 1) / 2, yb + 1)
    if p0 is None:
        return None
    g = guess_dims or {}
    s0 = float(np.median([g[k] / e for k, e in zip('whd', ext) if g.get(k)])) if g else 1.0 / max(ext)
    dirh = p0 / max(np.linalg.norm(p0), 1e-6)
    c0 = p0 + dirh * (ext[2] * s0 / 2)

    # 1. every 15 deg: uniform scale + floor position;  2. best three: per-axis scales and yaw too
    tried = []
    for k in range(24):
        yaw = math.radians(15 * k)
        fun = lambda q, yaw=yaw: ft.cost([yaw, q[0], q[0], q[0], q[1], q[2]])
        q0 = [math.log(s0), c0[0], c0[1]]
        r = minimize(fun, q0, method='Nelder-Mead',
                     options={'maxfev': 90, 'initial_simplex': [q0, [q0[0] + 0.25, q0[1], q0[2]],
                                                               [q0[0], q0[1] + 0.3, q0[2]], [q0[0], q0[1], q0[2] + 0.3]]})
        tried.append((r.fun, yaw, r.x))
    tried.sort(key=lambda a: a[0])
    best = None
    for _, yaw, q in tried[:3]:
        p0_ = [yaw, q[0], q[0], q[0], q[1], q[2]]
        simplex = [p0_] + [list(np.add(p0_, np.eye(6)[i] * st)) for i, st in enumerate([0.15, 0.2, 0.2, 0.2, 0.2, 0.2])]
        r = minimize(ft.cost, p0_, method='Nelder-Mead', options={'maxfev': 400, 'initial_simplex': simplex})
        if best is None or r.fun < best.fun:
            best = r
    p = best.x
    iou = ft.iou(p)
    dims = {k: round(float(e * math.exp(l)), 3) for k, e, l in zip('whd', ext, p[1:4])}
    out = {'dims': dims, 'iou': round(float(iou), 3), 'yaw_deg': round(math.degrees(p[0]) % 360, 1),
           'pos': [round(float(p[4]), 2), round(float(p[5]), 2)], 'evals': ft.evals}
    log(f'  fit {out}')
    return out


def overlay(V, F, alpha, view, H, res, crop=None):
    """Debug image: mask (white), fitted silhouette outline (red)."""
    V = np.asarray(V, float)
    lo, hi = V.min(0), V.max(0)
    V = V - [(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2]
    ext = hi - lo
    ft = _Fitter(V, np.asarray(F), _mask(alpha), view, float(H))
    d = res['dims']
    p = [math.radians(res['yaw_deg']), *np.log([d['w'] / ext[0], d['h'] / ext[1], d['d'] / ext[2]]), *res['pos']]
    sil = ft.render(ft.world(p)).astype(np.uint8)
    base = cv2.resize(crop, (R, R)) if crop is not None else cv2.cvtColor(ft.mask.astype(np.uint8) * 255, cv2.COLOR_GRAY2BGR)
    cs, _ = cv2.findContours(sil, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(base, cs, -1, (0, 0, 255), 1)
    return base
