"""furniture_measure: size of an item from its 360-photo crop (12/22).

The web picker (web/src/furniture/pano-pick.ts) cuts a square, level perspective view out of a tripod 360 photo
and sends its geometry: params.pano_view = {"dir": [x, y, z] (view centre, y up), "fov_deg": vertical fov,
"size": px}, params.tripod_height_m, params.depth_ratio. The user's box is rough (12/22 test: a cable beside an
air purifier made it 63 cm wide instead of 45), so here the item's own outline is used: background-removal mask
-> morphological opening (drops thin parts: cables, chair-leg shadows) -> largest blob -> its box -> the same
ray geometry as web/src/furniture/measure.ts (bottom corners on the floor -> width + distance; top edge at the
distance (+0.85 depth when seen from above); depth = width x depth_ratio).
Check 12/22 (air purifier 45 x 24 x 63 cm, tripod 1.4 m, tight box): 44 x 26 x 63.
"""
import math

import cv2
import numpy as np


def crop_rays(view):
    """Function (u, v) px -> unit direction in the room frame for the web crop camera (three.js lookAt from the
    origin, up = y, vertical fov)."""
    f = np.asarray(view['dir'], float)
    f /= np.linalg.norm(f)
    z = -f
    x = np.cross([0.0, 1.0, 0.0], z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    size = float(view.get('size', 1024))
    t = math.tan(math.radians(view['fov_deg']) / 2)

    def ray(u, v):
        nx, ny = (2 * u / size - 1) * t, (1 - 2 * v / size) * t
        d = -z + nx * x + ny * y
        return d / np.linalg.norm(d)
    return ray


def _floor(d, H):
    if d[1] > -0.02:
        return None
    t = H / -d[1]
    return np.array([d[0] * t, d[2] * t])


def measure_box(box, view, H, depth_ratio, bottom=None):
    """bottom = (xl, xr, yb): the item's extent along its lowest band (where it stands). Seen from above, the
    top is nearer than the floor contact and looks wider, so the whole box's width overstates (synthetic 45 cm
    box: 58 cm); the bottom band does not."""
    x0, y0, x1, y1 = box
    xl, xr, yb = bottom or (x0, x1, y1)
    ray = crop_rays(view)
    pl, pr, pc = _floor(ray(xl, yb), H), _floor(ray(xr, yb), H), _floor(ray((xl + xr) / 2, yb), H)
    if pl is None or pr is None or pc is None:
        return None
    w = float(np.linalg.norm(pl - pr))
    dist = float(np.linalg.norm(pc))
    d = w * depth_ratio
    tc = ray((x0 + x1) / 2, y0)
    elev = math.asin(max(-1.0, min(1.0, tc[1])))
    at = dist + 0.85 * d if elev < 0 else dist
    h = H + at * math.tan(elev)
    return {'w': round(w, 3), 'd': round(d, 3), 'h': round(h, 3), 'dist': round(dist, 2)}


def mask_box(alpha, open_frac=0.03):
    """Box of the item in a background-removal alpha (H x W, 0..255 or 0..1): thin parts removed."""
    a = np.asarray(alpha, np.float32)
    m = (a > (127 if a.max() > 1.5 else 0.5)).astype(np.uint8)
    if m.sum() < 50:
        return None
    k = max(3, int(open_frac * max(m.shape)))
    o = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(o)
    if n < 2:
        return None
    i = 1 + int(np.argmax(st[1:, 4]))
    x, y, w, h = st[i, :4]
    blob = (lab == i)
    band = blob[max(y, y + h - max(2, int(0.04 * h))):y + h]
    cols = np.nonzero(band.any(0))[0]
    bottom = (float(cols.min()), float(cols.max() + 1), float(y + h)) if len(cols) else None
    return (float(x), float(y), float(x + w), float(y + h)), bottom


def clean_mask(alpha, open_frac=0.03):
    """0/255 mask of the item: the parts of the original mask connected to the largest blob after the opening
    (separate stray bits gone; thin legs attached to the body stay). None if empty."""
    a = np.asarray(alpha, np.float32)
    m = (a > (127 if a.max() > 1.5 else 0.5)).astype(np.uint8)
    if m.sum() < 50:
        return None
    k = max(3, int(open_frac * max(m.shape)))
    o = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(o)
    if n < 2:
        return None
    blob = (lab == 1 + int(np.argmax(st[1:, 4]))).astype(np.uint8)
    # 12/23: keep every part of the original mask connected to the body. The old "within k px of the body" cut
    # off thin table/chair legs (TRELLIS then made legless models); only separate stray bits are dropped now.
    n2, lab2 = cv2.connectedComponents(m)
    keep = np.unique(lab2[blob > 0])
    keep = keep[keep > 0]
    return (np.isin(lab2, keep) * 255).astype(np.uint8)


def refine(alpha, params):
    """New dims from the outline, or None (keep the picker's). Sanity: within 0.5-2x of the picker's numbers."""
    view = params.get('pano_view')
    H = params.get('tripod_height_m')
    if not view or not H:
        return None, None
    mb = mask_box(alpha)
    if mb is None:
        return None, None
    box, bottom = mb
    m = measure_box(box, view, float(H), float(params.get('depth_ratio') or 0.6), bottom)
    old = params.get('dims_m') or {}
    if not m or not all(0.05 <= m[k] <= 5 for k in ('w', 'd', 'h')):
        return None, box
    if old and not all(0.5 <= m[k] / max(old.get(k, m[k]), 1e-3) <= 2 for k in ('w', 'h')):
        return None, box
    return m, box
