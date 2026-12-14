"""T03 spike: stitch rotate-in-place photos (up row + down row) into an equirect panorama.

Usage: python worker/spikes/t03_stitch.py captures/room1 [--out pano.jpg] [--width 2048]

Office rooms have white walls + repetitive ceiling tiles -> feature matching fails
(tested: 3/28 registered, many false pairs). So we use the capture protocol as prior:
each row is one turn in place (N shots, clockwise), fixed pitch (up ~+20, down ~-20 deg).
With pitch fixed, a yaw change is a pure horizontal roll of the equirect image, so we:
  1. project every shot into equirect at yaw 0 (edge map, low res)
  2. per neighbouring pair, find the yaw step that best aligns edges (NCC, 1-D search)
  3. pick focal + pitch whose steps close the loop (sum = 360 deg)
  4. align the down row to the up row by one global yaw offset
then render the full-res equirect with feather blending.
"""
import argparse
import glob
import os
import sys
import time

import cv2
import numpy as np


def load(folder, sub, work_h):
    paths = sorted(glob.glob(os.path.join(folder, sub, "*.jpg")))
    imgs = []
    for p in paths:
        im = cv2.imread(p)
        s = work_h / im.shape[0]
        imgs.append(cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA))
    return paths, imgs


def rot(yaw, pitch):
    """camera->world rotation, OpenCV camera frame (x right, y down, z fwd); world up = -y."""
    cy, sy, cp, sp = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch)
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    return ry @ rx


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


def row_steps(imgs, f, pitch, W):
    d = rays(W)
    R = rot(0, pitch)
    E, M = [], []
    for im in imgs:
        e, w = project(edges(im), f, R, d)
        E.append(e)
        M.append(w > 0.05)
    n = len(imgs)
    nominal = int(round(W / n))
    steps, scores = [], []
    for i in range(n):
        j = (i + 1) % n
        sc, s = best_shift(E[i], M[i], E[j], M[j], nominal, int(W * 14 / 360))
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
            print(f"  pitch {p:+.0f} f {f:.0f}: closure {closure / W * 360:+.1f} deg, mean ncc {scores.mean():.2f}")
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--out", default=None)
    ap.add_argument("--width", type=int, default=2048)
    ap.add_argument("--work_h", type=int, default=600)
    ap.add_argument("--search_w", type=int, default=720)
    ap.add_argument("--pitches", type=float, nargs="+", default=[15, 20, 25, 30, 35], help="up-row tilt candidates (deg); down row uses negatives")
    a = ap.parse_args()
    t = time.time()
    _, up = load(a.folder, "up", a.work_h)
    _, dn = load(a.folder, "down", a.work_h)
    print(f"loaded up {len(up)}, down {len(dn)}")
    fscale = a.work_h / 3264  # focal grid given in full-res (3264 px tall) pixels
    focals = [f * fscale for f in range(2600, 3700, 100)]

    print("up row:")
    pu, fu, yu, su = solve_row(up, a.pitches, focals, a.search_w)
    print("down row:")
    pd, fd, yd, sd = solve_row(dn, [-p for p in a.pitches], [fu], a.search_w)  # same lens -> same focal

    # global yaw offset of down row vs up row (overlap band near horizon)
    W = a.search_w
    d = rays(W)

    def row_edges(imgs, f, p, yaws):
        # intensity, not edges: the up/down overlap is a thin band near the horizon where
        # large shapes (table, TV, door) are more reliable than sparse edges (tested on room1)
        acc = np.zeros(d.shape[:2], np.float32)
        ws = np.zeros(d.shape[:2], np.float32)
        for im, y in zip(imgs, yaws):
            g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
            e, w = project(g, f, rot(y, np.radians(p)).astype(np.float32), d)
            acc += e * w
            ws += w
        return acc / np.maximum(ws, 1e-6), ws > 0.05

    eu, mu = row_edges(up, fu, pu, yu)
    ed, md = row_edges(dn, fd, pd, yd)
    sc, off = best_shift(eu, mu, ed, md, 0, W // 2)
    yd = yd + off / W * 2 * np.pi
    print(f"chosen: up pitch {pu:+} down pitch {pd:+} focal(full-res px) {fu / fscale:.0f}; down offset {off / W * 360:+.1f} deg (ncc {sc:.2f})")
    print(f"pair ncc up  min {su.min():.2f} mean {su.mean():.2f}; down min {sd.min():.2f} mean {sd.mean():.2f}")

    # final render at full width (feather blend)
    d = rays(a.width)
    acc = np.zeros(d.shape, np.float32)
    ws = np.zeros(d.shape[:2], np.float32)
    for imgs, f, p, yaws in ((up, fu, pu, yu), (dn, fd, pd, yd)):
        for im, y in zip(imgs, yaws):
            o, w = project(im, f, rot(y, np.radians(p)).astype(np.float32), d)
            acc += o.astype(np.float32) * w[..., None]
            ws += w
    pano = (acc / np.maximum(ws, 1e-6)[..., None]).clip(0, 255).astype(np.uint8)
    cov = ws > 0
    rows = np.where(cov.mean(1) > 0.5)[0]
    print(f"coverage {cov.mean() * 100:.1f}%, rows >50% covered: polar {rows.min() / cov.shape[0] * 180:.0f}..{rows.max() / cov.shape[0] * 180:.0f} deg")
    out = a.out or os.path.join(a.folder, "pano_stitched.jpg")
    cv2.imencode(".jpg", pano, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tofile(out)  # unicode-safe
    print(f"wrote {out} ({time.time() - t:.0f}s)")


if __name__ == "__main__":
    sys.exit(main())
