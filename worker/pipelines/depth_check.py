"""depth_check: move HorizonNet walls to where a metric depth model sees the real wall (upgrade, 12/21).

HorizonNet assumes the room is a box seen from inside and reads built-ins (window benches, kitchen counters,
a dropped-ceiling edge) as walls; in the lounge it gave 6.5 m for a 9.6 m room. A per-pixel depth model sees
past them. Only points 1.6-2.4 m above the floor are used (above benches/counters/desks, below the ceiling),
so what remains at a wall's position is the wall itself.

Model: MoGe-2 ViT-L (microsoft/moge-2-vitl-normal). Weights CC BY-NC-SA 4.0 = NON-COMMERCIAL ONLY
(CLAUDE.md section 9, 12/21): downloaded at run time, never stored in the repo; replace this file's model before
any commercial use. Everything else only uses measure() / correct().

measure(pano_bgr, room) -> points (X, Z plan coords in the room frame, h height above floor)
correct(room, pts) -> (new floor_polygon, per-wall report)
"""
import math

import cv2
import numpy as np

MODEL_ID = 'microsoft/moge-2-vitl-normal'
N_VIEWS, VIEW_PX, FOV = 8, 640, 90.0
BAND = (1.6, 2.4)  # m above the floor
SEARCH = (-0.5, 6.0)  # m: evidence window; walls only move OUTWARD (built-ins stand in front of the real wall); 8 m reached the lounge through an arm's open end
NEAR = 0.3  # m: evidence within this of the HorizonNet wall = a real wall is already there
WIN = 1.5  # move only if the outer wall evidence beats the evidence at the current wall by this factor
MIN_MOVE = 0.6  # m: 12/21 Colab batch: in the meeting room 0.3-0.5 m moves (in and out) made it worse; lounge moves were 1-6 m
MIN_POINTS = 200

_model = None
_device = None


def load(device=None):
    global _model, _device
    if _model is None:
        import torch
        from moge.model.v2 import MoGeModel
        _device = device or ('cuda' if torch.cuda.is_available() else 'cpu')
        _model = MoGeModel.from_pretrained(MODEL_ID).to(_device).eval()
    return _model


def _views(pano_rgb):
    """Horizontal perspective views (yaw k*360/N) with their (right, up, forward) axes in the pano frame
    (Y up, lon 0 = +Z, lon = atan2(X, Z))."""
    H, W = pano_rgb.shape[:2]
    f = VIEW_PX / 2 / math.tan(math.radians(FOV / 2))
    u, v = np.meshgrid(np.arange(VIEW_PX) + 0.5 - VIEW_PX / 2, np.arange(VIEW_PX) + 0.5 - VIEW_PX / 2)
    x, y = u / f, -v / f
    for k in range(N_VIEWS):
        psi = k * 2 * math.pi / N_VIEWS
        F = np.array([math.sin(psi), 0, math.cos(psi)])
        R = np.array([math.cos(psi), 0, -math.sin(psi)])
        U = np.array([0, 1.0, 0])
        d = x[..., None] * R + y[..., None] * U + F
        lon = np.arctan2(d[..., 0], d[..., 2])
        lat = np.arctan2(d[..., 1], np.hypot(d[..., 0], d[..., 2]))
        mx = ((lon / (2 * np.pi) + 0.5) % 1 * W).astype(np.float32)
        my = ((0.5 - lat / np.pi) * H).astype(np.float32)
        yield cv2.remap(pano_rgb, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP), (R, U, F)


def floor_scale(ys, cam_h, log=print):
    """Scale that puts the floor at the known camera height. Horizontal layers show up as peaks of the height
    histogram (floor, table tops, seats); the floor is the peak closest to the camera height in the model's own
    metric units (MoGe-2 was within 3 % on the 360 photos). 12/21: the meeting-room table (0.7 m below the
    camera) was taken as the floor -> room 2x too big."""
    hist, edges = np.histogram(ys[(ys < -0.3) & (ys > -3 * cam_h)], bins=np.arange(-3 * cam_h, -0.3, 0.02))
    if hist.sum() == 0:
        return 1.0
    sm = np.convolve(hist, np.ones(3) / 3, mode='same')
    peaks = [i for i in range(1, len(sm) - 1) if sm[i] >= sm[i - 1] and sm[i] >= sm[i + 1] and sm[i] >= 0.1 * sm.max()]
    cands = [-(edges[i] + 0.01) for i in peaks]
    best = min(cands, key=lambda d: abs(np.log(d / cam_h)), default=None)
    if best is None or abs(np.log(best / cam_h)) > np.log(1.3):
        log(f'  depth: no floor layer near {cam_h} m (candidates {np.round(cands, 2).tolist()}) -> model scale kept')
        return 1.0
    log(f'  depth: floor layers {np.round(cands, 2).tolist()} m -> floor {best:.3f} m (tripod {cam_h}) -> scale x{cam_h / best:.3f}')
    return cam_h / best


def measure(pano_bgr, room, log=print):
    """Metric points of the pano in the room's plan frame. Scale fixed by the known camera height."""
    import torch
    model = load()
    t = room['texture']
    cam = t['camera_position']
    fwd = t.get('pano_forward') or [0, -1]
    yaw0 = math.atan2(fwd[0], -fwd[1])
    rgb = cv2.cvtColor(pano_bgr, cv2.COLOR_BGR2RGB)
    pts = []
    for view, (R, U, F) in _views(rgb):
        with torch.no_grad():
            o = model.infer(torch.tensor(view / 255.0, dtype=torch.float32, device=_device).permute(2, 0, 1),
                            fov_x=FOV, use_fp16=_device == 'cuda')
        p = o['points'].float().cpu().numpy()[o['mask'].cpu().numpy().astype(bool)]  # OpenCV camera axes
        pts.append(p[:, 0:1] * R + (-p[:, 1:2]) * U + p[:, 2:3] * F)
    P = np.concatenate(pts)
    s = floor_scale(P[:, 1], cam[1], log)
    P = P * s
    a = np.arctan2(P[:, 0], P[:, 2]) + yaw0  # pano lon -> plan angle
    r = np.hypot(P[:, 0], P[:, 2])
    X = cam[0] + r * np.sin(a)
    Z = cam[2] - r * np.cos(a)
    return np.stack([X, Z, P[:, 1] + cam[1]], 1).astype(np.float32)


def correct(room, pts, log=print):
    """Each (axis-aligned) wall moves to the densest wall evidence near it. Returns (polygon, report)."""
    poly = [tuple(map(float, p)) for p in room['floor_polygon']]
    n = len(poly)
    area = sum(poly[i][0] * poly[(i + 1) % n][1] - poly[(i + 1) % n][0] * poly[i][1] for i in range(n)) / 2
    sel = pts[(pts[:, 2] > BAND[0]) & (pts[:, 2] < BAND[1])]
    walls, report = [], []
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        dx, dz = b[0] - a[0], b[1] - a[1]
        vertical = abs(dx) < abs(dz)  # wall along z at x = c
        # interior = left of the edge for positive area -> outward = right
        nx, nz = (dz, -dx) if area > 0 else (-dz, dx)
        out = np.sign(nx) if vertical else np.sign(nz)
        c = (a[0] + b[0]) / 2 if vertical else (a[1] + b[1]) / 2
        lo, hi = sorted((a[1], b[1]) if vertical else (a[0], b[0]))
        m = 0.1 * (hi - lo)
        along = sel[:, 1] if vertical else sel[:, 0]
        across = sel[:, 0] if vertical else sel[:, 1]
        d = (across - c) * out
        keep = (along > lo + m) & (along < hi - m) & (d > SEARCH[0]) & (d < SEARCH[1])
        shift = 0.0
        cnt = int(keep.sum())
        if cnt >= MIN_POINTS:
            hb, e = np.histogram(d[keep], bins=np.arange(SEARCH[0], SEARCH[1] + 0.05, 0.05))
            mid = e[:-1] + 0.025
            near = hb[np.abs(mid) <= NEAR].max(initial=0)
            far_bins = np.where(mid >= MIN_MOVE)[0]
            if len(far_bins):
                j = far_bins[int(np.argmax(hb[far_bins]))]
                # glass walls: a real wall at the current place (meeting room) must not lose to the corridor
                # seen through the glass -> the outer evidence has to be clearly stronger
                if hb[j] >= MIN_POINTS // 4 and hb[j] > WIN * near:
                    shift = float(mid[j])
        walls.append((vertical, c + out * shift))
        report.append({'wall': i, 'axis': 'x' if vertical else 'z', 'from': round(c, 3), 'to': round(c + out * shift, 3),
                       'shift_m': round(shift, 3), 'points': cnt})
    # vertex i = corner between wall i-1 and wall i (one runs along x, the other along z)
    new = []
    for i in range(n):
        (v1, c1), (v2, c2) = walls[i - 1], walls[i]
        if v1 == v2:  # collinear pieces: keep the old corner, moved with wall i
            new.append([c2, poly[i][1]] if v2 else [poly[i][0], c2])
        else:
            x = c1 if v1 else c2
            z = c2 if v1 else c1
            new.append([x, z])
    for r in report:
        log(f"  depth: wall {r['wall']} ({r['axis']}) {r['from']} -> {r['to']} (shift {r['shift_m']:+.2f} m, {r['points']} pts)")
    return [[round(x, 3), round(z, 3)] for x, z in new], report


def top_view(room, pts, new_poly, path, res=0.05):
    """Debug image: wall-height points (white), HorizonNet outline (green), corrected (magenta), camera (red)."""
    P = np.array(room['floor_polygon'] + new_poly, float)
    x0, z0 = P.min(0) - 2
    x1, z1 = P.max(0) + 2
    W, H = int((x1 - x0) / res), int((z1 - z0) / res)
    img = np.zeros((H, W), np.float32)
    s = pts[(pts[:, 2] > BAND[0]) & (pts[:, 2] < BAND[1])]
    ix = ((s[:, 0] - x0) / res).astype(int)
    iz = ((s[:, 1] - z0) / res).astype(int)
    ok = (ix >= 0) & (ix < W) & (iz >= 0) & (iz < H)
    np.add.at(img, (iz[ok], ix[ok]), 1)
    vis = cv2.cvtColor(np.clip(img / max(np.percentile(img[img > 0], 95), 1) * 255, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    T = lambda q: ((np.array(q) - [x0, z0]) / res).astype(np.int32)
    cv2.polylines(vis, [T(room['floor_polygon'])], True, (0, 255, 0), 2)
    cv2.polylines(vis, [T(new_poly)], True, (255, 0, 255), 2)
    c = room['texture']['camera_position']
    cv2.circle(vis, tuple(T([c[0], c[2]])), 5, (0, 0, 255), -1)
    cv2.imwrite(path, vis)
