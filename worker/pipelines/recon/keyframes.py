"""Frame selection by how far the 360 camera moved (12/25 user: fewer duplicate frames where the walker slowed
down, stopped or went round twice, without breaking COLMAP).

1. before SfM (motion_keyframes): consecutive 360 frames are compared on a small equirect copy. ORB matches ->
   unit bearing vectors -> the best rotation between the two (Kabsch, outliers dropped) -> what is left is
   parallax, which only translation makes (a 360 camera turning on the spot sees the same scene: nothing new).
   A frame is kept when the parallax since the last kept frame reaches PARALLAX_DEG; to keep COLMAP linked, a
   frame is also kept before the overlap with the last kept one drops under MIN_MATCHES, and never more than
   MAX_GAP frames are skipped in a row.
2. after SfM (spread_by_position): the frames for the mesh / people search are taken by position: a frame is
   used unless an earlier used frame stands within MIN_DIST_M (a 360 frame sees every direction, so a frame next
   to a used one adds nothing; this catches a second lap, which step 1 cannot see). MIN_DIST_M is below the
   spacing step 1 leaves at normal walking speed, so walking frames pass both steps and only stops / laps go.
"""
import os

import cv2
import numpy as np

W_SMALL = 1024
PARALLAX_DEG = 1.5
MIN_MATCHES = 120  # ORB on a 1024 px equirect; COLMAP (SIFT on the cube faces) links far more
MAX_GAP = 4
MIN_DIST_M = 0.12


def _bearings(kp, W, H):
    u = np.array([k.pt[0] for k in kp]) + 0.5
    v = np.array([k.pt[1] for k in kp]) + 0.5
    lon = (u / W - 0.5) * 2 * np.pi
    lat = (0.5 - v / H) * np.pi
    return np.stack([np.cos(lat) * np.sin(lon), -np.sin(lat), np.cos(lat) * np.cos(lon)], 1)


def _features(path, orb):
    g = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
    g = cv2.resize(g, (W_SMALL, W_SMALL // 2), interpolation=cv2.INTER_AREA)
    H = g.shape[0]
    m = np.zeros_like(g)
    m[int(H * 0.08):int(H * 0.72)] = 255  # no poles: the photographer below, ceiling lamps above
    kp, des = orb.detectAndCompute(g, m)
    return (_bearings(kp, W_SMALL, H) if kp else np.zeros((0, 3))), des


def parallax(fa, fb, bf):
    """-> (median parallax deg after removing the best rotation, inlier matches)."""
    (ba, da), (bb, db) = fa, fb
    if da is None or db is None or len(da) < 20 or len(db) < 20:
        return 99.0, 0
    ms = bf.knnMatch(da, db, k=2)
    good = [m for m in ms if len(m) == 2 and m[0].distance < 0.75 * m[1].distance]
    if len(good) < 20:
        return 99.0, len(good)
    A = ba[[m[0].queryIdx for m in good]]
    B = bb[[m[0].trainIdx for m in good]]
    keep = np.ones(len(A), bool)
    for _ in range(4):
        U, _s, Vt = np.linalg.svd(B[keep].T @ A[keep])
        D = np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))])
        R = U @ D @ Vt  # B ~ R A
        ang = np.degrees(np.arccos(np.clip(np.sum((A @ R.T) * B, 1), -1, 1)))
        thr = max(3 * np.median(ang[keep]), 1.5)
        keep = ang < thr
        if keep.sum() < 20:
            break
    return float(np.median(ang[keep])), int(keep.sum())


def motion_keyframes(frames_dir, names, log=print):
    """names: sharp frame files in time order -> the kept ones (first and last always)."""
    if len(names) < 3:
        return list(names)
    orb = cv2.ORB_create(3000)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    feats = {}

    def F(n):
        if n not in feats:
            feats[n] = _features(os.path.join(frames_dir, n), orb)
        return feats[n]
    kept = [names[0]]
    last_i = 0
    i = 1
    while i < len(names):
        p, n_in = parallax(F(names[last_i]), F(names[i]), bf)
        if i - last_i > MAX_GAP or n_in < MIN_MATCHES:
            # overlap getting thin / too long a gap: keep the frame before this one (still linked), then go on
            j = i - 1 if i - 1 > last_i else i
            kept.append(names[j])
            last_i = j
            i = j + 1
            continue
        if p >= PARALLAX_DEG:
            kept.append(names[i])
            last_i = i
        i += 1
        for k in [k for k in feats if k not in (names[last_i],) and names.index(k) < last_i]:
            feats.pop(k)  # memory: only the last kept frame and the look-ahead are needed
    if kept[-1] != names[-1]:
        kept.append(names[-1])
    log(f'keyframes: {len(kept)} of {len(names)} frames kept by camera motion (parallax >= {PARALLAX_DEG} deg, '
        f'>= {MIN_MATCHES} shared features, <= {MAX_GAP} skipped)')
    return kept


def spread_by_position(order, centres, scale_m, min_dist=MIN_DIST_M):
    """order: frame stems in time order; centres: stem -> camera centre (SfM units); scale_m: metres per unit.
    -> the stems used (greedy in time order, none within min_dist of an earlier used one)."""
    used, pos = [], []
    for s in order:
        if s not in centres:
            continue
        c = np.asarray(centres[s], float) * scale_m
        if pos and np.min(np.linalg.norm(np.array(pos) - c, axis=1)) < min_dist:
            continue
        used.append(s)
        pos.append(c)
    return used
