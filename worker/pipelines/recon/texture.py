"""Photo textures for the rebuilt room structure (12/23: vertex colours at 4-5 cm were unreadable).

Each structure surface (walls along the layout outline, floor, ceiling) gets its own texture at RES px/m,
filled from the video's cube-face photos: per texel, the frames that see it from close and head-on, with
occlusion from the full TSDF mesh (raycast depth per frame), so furniture in front of a wall is not painted
onto it. Frames within 70 % of the best score are blended to hide seams.
"""
import math
import os

import cv2
import numpy as np

from . import cubemap
from . import people
from .cubemap import quat_to_rotmat

RES = 100          # texels per metre (1 cm)
MAX_SIDE = 2048
RAY_PX = 192       # raycast depth resolution per face
OCC_TOL = 0.25     # m: texel may sit this far behind the first mesh hit (layout vs mesh wall offsets)
MIN_COS = 0.25
BLEND = 0.7
TRIPOD_BOOST = 1.5
GAIN_ITERS = 2
DOWN_PX = 1536
FLOOR_MARGIN = 0.10  # m around furniture footprints where the floor photo is not trusted  # tripod down faces from the full-resolution photo
BEHIND = 0.6  # m: wall texels with furniture this close in front are treated as unseen (empty-room view)
DISPLACE = 0.8  # m: walls are textured at the real surface up to this far behind the layout (blinds, recesses)  # tripod photos are sharper than video frames


def _frames(work, txt, M, spots_ok=()):
    s = float(np.cbrt(abs(np.linalg.det(M[:, :3]))))
    R = M[:, :3] / s
    t = M[:, 3]
    out = []
    with open(os.path.join(txt, 'images.txt'), encoding='utf-8') as fh:
        lines = [l for l in fh if not l.startswith('#')]
    for i in range(0, len(lines) - 1, 2):
        p = lines[i].split()
        stem = p[9].split('/')[1][:-4]
        # video frames, plus the tripod 360 photos whose pose passed the checks (same day: lower viewpoint,
        # sharper; 12/23)
        if len(p) < 10 or not (stem.startswith('v') or stem in spots_ok):
            continue
        Rc = quat_to_rotmat([float(v) for v in p[1:5]])
        tc = np.array([float(v) for v in p[5:8]])
        Rp = Rc @ R.T
        tp = -Rp @ t + s * tc
        out.append((p[9], Rp, tp))
        if stem.startswith('s') and p[9].startswith('f0/'):
            # a straight-down face from the tripod photo: floor seen from above (rig = face 0 axes)
            Rd = cubemap.down_rotation()
            out.append((f'f5/{stem}.jpg', Rd @ Rp, Rd @ tp))
    return out


def _ray_depths(mesh, frames, size):
    import open3d as o3d
    import open3d.core as o3c
    sc = o3d.t.geometry.RaycastingScene()
    sc.add_triangles(o3d.t.geometry.TriangleMesh.from_legacy(mesh))
    g = (np.arange(RAY_PX) + 0.5) / RAY_PX * 2 - 1  # normalised image coords, f = size/2 -> x/z in [-1, 1]
    xx, yy = np.meshgrid(g, g)
    dirs_cam = np.stack([xx, yy, np.ones_like(xx)], -1).reshape(-1, 3)
    dirs_cam /= np.linalg.norm(dirs_cam, axis=1, keepdims=True)
    D = np.empty((len(frames), RAY_PX, RAY_PX), np.float32)
    for k, (_, Rp, tp) in enumerate(frames):
        C = -Rp.T @ tp
        d = dirs_cam @ Rp  # = Rp^T d per row
        rays = np.concatenate([np.tile(C, (len(d), 1)), d], 1).astype(np.float32)
        d_img = sc.cast_rays(o3c.Tensor(rays))['t_hit'].numpy().reshape(RAY_PX, RAY_PX)
        # close small holes of the TSDF mesh (furniture with gaps let walls / floor behind it through):
        # nearest hit in a 5 x 5 neighbourhood
        d_img = np.where(np.isfinite(d_img), d_img, 1e4).astype(np.float32)
        D[k] = cv2.erode(d_img, np.ones((5, 5), np.uint8))
    return D


def _occluders(mesh, layout_poly, floor, ceil, contents, log=print):
    """Mesh used for the "is this photo blocked" test: the kept furniture + mesh near or beyond the walls,
    floor and ceiling. Mesh pieces deep inside the room that the split did not keep (glass / blinds the depth
    model placed 0.7 m too close, 12/24 CEO office) no longer hide the walls behind them from every photo."""
    import open3d as o3d
    V = np.asarray(mesh.vertices)
    F = np.asarray(mesh.triangles)
    c = V[F].mean(1)
    L = np.asarray(layout_poly, float)
    cell = 0.05
    x0, z0 = L.min(0) - 1
    nx, nz = (np.ceil((L.max(0) + 1 - [x0, z0]) / cell)).astype(int)
    img = np.zeros((nz, nx), np.uint8)
    cv2.fillPoly(img, [np.round((L - [x0, z0]) / cell).astype(np.int32)], 1)
    dist = cv2.distanceTransform(img, cv2.DIST_L2, 5) * cell  # 0 outside the outline
    i = np.clip(((c[:, 2] - z0) / cell).astype(int), 0, nz - 1)
    j = np.clip(((c[:, 0] - x0) / cell).astype(int), 0, nx - 1)
    keep = (dist[i, j] < 0.3) | (c[:, 1] < floor + 0.1) | (c[:, 1] > ceil - 0.1)
    out = o3d.geometry.TriangleMesh(o3d.utility.Vector3dVector(V), o3d.utility.Vector3iVector(F[keep]))
    if contents is not None and len(contents.faces):
        out += o3d.geometry.TriangleMesh(o3d.utility.Vector3dVector(np.asarray(contents.vertices, float)),
                                         o3d.utility.Vector3iVector(np.asarray(contents.faces, np.int32)))
    log(f'texture: occluders = {keep.sum()} of {len(F)} mesh faces near the walls + kept furniture')
    return out


def _displace(P, N, scene):
    """Move wall texels back onto the real surface behind the layout wall (blinds behind the window frame):
    projecting photos from the wrong depth cut the blinds and glued the table onto the window (12/23)."""
    h, w = P.shape[:2]
    Q = P.reshape(-1, 3)
    org = Q + N * 0.05
    rays = np.concatenate([org, np.tile(-N, (len(Q), 1))], 1).astype(np.float32)
    import open3d.core as o3c
    t = scene.cast_rays(o3c.Tensor(rays))['t_hit'].numpy()
    d = np.where(np.isfinite(t) & (t < DISPLACE + 0.05), t - 0.05, 0.0)
    d = cv2.medianBlur(d.reshape(h, w).astype(np.float32), 5).reshape(-1)  # no speckle from mesh noise
    return (Q - N * d[:, None]).reshape(h, w, 3)


def _bilinear(img, x, y):
    H, W = img.shape[:2]
    x = np.clip(x, 0, W - 1.001)
    y = np.clip(y, 0, H - 1.001)
    x0 = x.astype(int)
    y0 = y.astype(int)
    fx = (x - x0)[:, None]
    fy = (y - y0)[:, None]
    I = img.astype(np.float32)
    return (I[y0, x0] * (1 - fx) * (1 - fy) + I[y0, x0 + 1] * fx * (1 - fy)
            + I[y0 + 1, x0] * (1 - fx) * fy + I[y0 + 1, x0 + 1] * fx * fy)


def _paint(P, N, frames, depths, images, size, tol=OCC_TOL, bad=None, pmask=None):
    """P: h x w x 3 texel centres, N: surface normal (toward the room). Returns h x w x 3 uint8, mask."""
    h, w = P.shape[:2]
    Q = P.reshape(-1, 3)
    f = size / 2.0
    best = np.zeros(len(Q), np.float32)
    per = []
    for k, (name, Rp, tp) in enumerate(frames):
        X = Q @ Rp.T + tp
        z = X[:, 2]
        ok = z > 0.15
        u = np.where(ok, X[:, 0] / np.maximum(z, 1e-6), 9)
        v = np.where(ok, X[:, 1] / np.maximum(z, 1e-6), 9)
        ok &= (np.abs(u) < 0.98) & (np.abs(v) < 0.98)
        if not ok.any():
            per.append(None)
            continue
        C = -Rp.T @ tp
        ray = Q - C
        dist = np.linalg.norm(ray, axis=1)
        cos = -(ray @ N) / np.maximum(dist, 1e-6)
        ok &= cos > MIN_COS
        # below the camera: the photographer (video) or the tripod legs (tripod photo)
        lat = np.degrees(np.arcsin(np.clip(-ray[:, 1] / np.maximum(dist, 1e-6), -1, 1)))
        is_tripod = name.split('/')[1].startswith('s')
        ok &= lat > (cubemap.TRIPOD_MIN_LAT if is_tripod else cubemap.VIDEO_MIN_LAT)
        if bad is not None:
            ok &= ~bad
        pm = pmask(name) if pmask is not None else None  # 12/25: a person in this frame (recon/people.py)
        if pm is not None:
            mi = np.clip(((v + 1) / 2 * pm.shape[0]).astype(int), 0, pm.shape[0] - 1)
            mj = np.clip(((u + 1) / 2 * pm.shape[1]).astype(int), 0, pm.shape[1] - 1)
            ok &= ~pm[mi, mj]
        ri = np.clip(((v + 1) / 2 * RAY_PX).astype(int), 0, RAY_PX - 1)
        rj = np.clip(((u + 1) / 2 * RAY_PX).astype(int), 0, RAY_PX - 1)
        hit = depths[k][ri, rj]
        ok &= ~(dist > hit + tol)
        boost = TRIPOD_BOOST if name.split('/')[1].startswith('s') else 1.0
        score = np.where(ok, boost * cos / np.maximum(dist, 0.3) ** 2, 0).astype(np.float32)
        best = np.maximum(best, score)
        idx = np.nonzero(score > 0)[0]
        per.append((idx, score[idx], (u[idx] + 1) * f, (v[idx] + 1) * f))
    # sample every contributing photo once
    samples = []
    for k, item in enumerate(per):
        if item is None or len(item[0]) == 0:
            continue
        idx, sc, px, py = item
        keep = sc >= BLEND * best[idx]
        if not keep.any():
            continue
        idx, sc, px, py = idx[keep], sc[keep], px[keep], py[keep]
        img_k = images(frames[k][0])
        sc_px = img_k.shape[1] / size  # down faces are rendered larger than the SfM faces
        samples.append([idx, sc ** 2, _bilinear(img_k, px * sc_px - 0.5, py * sc_px - 0.5), 1.0])
    # exposure compensation: each photo's gain = median ratio of the current blend to its own colours on the
    # texels it covers (the 360 video and the tripod photos differ in exposure: visible arcs, 12/23)
    for _ in range(GAIN_ITERS + 1):
        acc = np.zeros((len(Q), 3), np.float32)
        wsum = np.zeros(len(Q), np.float32)
        for idx, wgt, col, g in samples:
            acc[idx] += col * g * wgt[:, None]
            wsum[idx] += wgt
        blend = acc / np.maximum(wsum, 1e-9)[:, None]
        for smp in samples:
            idx, wgt, col, g = smp
            lc = col.mean(1)
            lb = blend[idx].mean(1)
            okg = lc > 10
            if okg.sum() > 50:
                smp[3] = float(np.clip(np.median(lb[okg] / lc[okg]), 0.6, 1.6))
    have = wsum > 0
    out = np.zeros((len(Q), 3), np.uint8)
    out[have] = np.clip(acc[have] / wsum[have, None], 0, 255).astype(np.uint8)
    return out.reshape(h, w, 3), have.reshape(h, w)


def _norm_blur(img, w, sigma):
    """Gaussian blur of img counting only weight w (unseen texels take their colour from what is around)."""
    a = cv2.GaussianBlur((img * w).astype(np.float32), (0, 0), sigma)
    b = cv2.GaussianBlur(w.astype(np.float32), (0, 0), sigma)
    return a / np.maximum(b, 1e-6), b


def _exemplar(img, mask, log=None, name=''):
    """A clean, repeatable piece of the surface: the seen window with the least edge energy whose brightness is
    typical (not a shadow, not furniture). If the surface repeats (ceiling tiles, floor tiles), the piece is cut
    to exactly one period in each direction so copies line up; otherwise it is mirrored when tiled."""
    lum = img.mean(2)
    lo, hi = np.percentile(lum[mask], [35, 90])
    grad = np.abs(cv2.Sobel(lum, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(lum, cv2.CV_32F, 0, 1))
    best = None
    for S in (160, 120, 80, 48):
        if S > min(img.shape[:2]):
            continue
        k = np.ones((S, S), np.float32) / (S * S)
        cover = cv2.filter2D(mask.astype(np.float32), -1, k, borderType=cv2.BORDER_CONSTANT)
        ml = cv2.filter2D(lum, -1, k)
        ge = cv2.filter2D(grad * grad, -1, k)  # squared: one dark spot counts more than even texture
        ok = (cover > 0.995) & (ml > lo) & (ml < hi)
        ok[:S // 2, :] = ok[-S // 2:, :] = False
        ok[:, :S // 2] = ok[:, -S // 2:] = False
        if ok.sum() == 0:
            continue
        cy, cx = np.unravel_index(np.argmin(np.where(ok, ge, np.inf)), ok.shape)
        best = img[cy - S // 2:cy - S // 2 + S, cx - S // 2:cx - S // 2 + S].astype(np.float32)
        break
    if best is None:
        return None, False
    # small marks inside the piece (a screw, a stain) would repeat on every copy: replace outliers by the
    # piece's smoothed colour
    med = cv2.medianBlur(np.clip(best, 0, 255).astype(np.uint8), 15).astype(np.float32)
    dev = np.abs(best.mean(2) - med.mean(2))
    best = np.where((dev > 10)[..., None], med, best)
    # period: strongest autocorrelation peak 30..S/2 px (30 cm .. ) in each axis, if clearly periodic
    g = best.mean(2) - best.mean()
    F = np.fft.fft2(g)
    ac = np.real(np.fft.ifft2(F * np.conj(F)))
    ac /= max(ac[0, 0], 1e-6)
    S = best.shape[0]
    per = []
    for prof in (ac[:, 0], ac[0, :]):
        rng = np.arange(30, S // 2 + 1)
        if len(rng) == 0:
            per.append(None)
            continue
        k_ = rng[np.argmax(prof[rng])]
        local_max = rng[0] < k_ < rng[-1] and prof[k_] >= prof[k_ - 1] and prof[k_] >= prof[k_ + 1]
        per.append(int(k_) if local_max and prof[k_] > 0.4 else None)
    if per[0] and per[1]:
        if log:
            log(f'  {name}: repeating pattern {per[1]} x {per[0]} cm')
        return best[:per[0], :per[1]], True
    return best, False


def _fill(img, mask, log=None, name='', whole=False):
    """Unseen texels: tile a clean piece of the same surface (walls are plain paint, floors and ceilings are
    tiles), shaded to the brightness of the seen surface around it (window side brighter), feathered in.
    Before 12/24 large gaps were one flat median colour, which looked like smears."""
    if mask.all():
        return img
    if not mask.any():
        img[:] = 180
        return img
    f = img.astype(np.float32)
    ex, periodic = _exemplar(f, mask, log, name)
    if ex is None:  # nothing clean to copy: old fallback, brighter-half median
        seen = f[mask]
        lum = seen.mean(1)
        img[~mask] = np.median(seen[lum >= np.percentile(lum, 50)], 0).astype(np.uint8)
        return img
    h, w = img.shape[:2]
    if whole:  # flat piece: its own light falloff would repeat as a grid of blotches across the whole floor
        lowf = cv2.GaussianBlur(ex, (0, 0), max(ex.shape[:2]) / 4)
        ex = ex / np.maximum(lowf, 1) * lowf.mean((0, 1))
    if not periodic:  # mirror so copies meet without seams
        ex = np.concatenate([ex, ex[:, ::-1]], 1)
        ex = np.concatenate([ex, ex[::-1]], 0)
    ty, tx = -(-h // ex.shape[0]), -(-w // ex.shape[1])
    tile = np.tile(ex, (ty, tx, 1))[:h, :w]
    # shading: low-frequency brightness of the seen surface, spread into the gaps
    lum = f.mean(2)
    sm = mask.astype(np.float32)
    # dark furniture edges / shadows must not darken the fill: only the brighter seen texels set the shading
    bright = sm * (lum >= np.percentile(lum[mask], 50))
    shade, wgt = _norm_blur(lum, bright, 60)
    shade_far, _ = _norm_blur(lum, bright, 200)
    shade = np.where(wgt > 0.05, shade, shade_far)
    tile = tile * (shade / max(ex.mean(), 1e-6))[..., None]
    if whole:  # 12/25: the whole surface from the clean piece (half-filled floors showed their seams)
        return np.clip(tile, 0, 255).astype(np.uint8)
    soft = cv2.GaussianBlur(sm, (0, 0), 5)
    soft = np.where(mask, np.maximum(soft, 0.0), 0.0)[..., None]  # seen texels stay mostly as photographed
    soft = np.where(mask[..., None], np.clip(soft * 2, 0, 1), 0)
    out = f * soft + tile * (1 - soft)
    return np.clip(out, 0, 255).astype(np.uint8)


def _ear_clip(poly):
    """Triangulate a simple polygon (CCW or CW), indices into poly."""
    pts = [tuple(p) for p in poly]
    idx = list(range(len(pts)))
    area = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))
    sgn = 1 if area > 0 else -1
    tris = []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    guard = 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        for k in range(len(idx)):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            a, b, c = pts[i0], pts[i1], pts[i2]
            if sgn * cross(a, b, c) <= 1e-12:
                continue
            if any(sgn * cross(a, b, pts[j]) > 0 and sgn * cross(b, c, pts[j]) > 0 and sgn * cross(c, a, pts[j]) > 0
                   for j in idx if j not in (i0, i1, i2)):
                continue
            tris.append((i0, i1, i2))
            idx.pop(k)
            break
        else:
            break
    if len(idx) == 3:
        tris.append(tuple(idx))
    return np.array(tris)


def build(work, txt, plan_from_sfm, full_mesh_path, layout_poly, floor, ceil, log=print, wall_offsets=None, spots_ok=(),
          pano_paths=None, contents=None):
    """-> list of (name, trimesh.Trimesh with texture) for floor, ceiling and every wall."""
    import open3d as o3d
    import trimesh
    from PIL import Image

    M = np.asarray(plan_from_sfm, float)
    frames = _frames(work, txt, M, set(spots_ok))
    if not pano_paths:
        frames = [f for f in frames if not f[0].startswith('f5/')]
    searched = people.searched(work)  # 12/25: people are searched on the mesh frames only: paint from those
    if searched is not None:
        frames = [f for f in frames if not f[0].split('/')[1].startswith('v') or f[0].split('/')[1][:-4] in searched]
    log(f'texture: {len(frames)} photos ({sum(1 for f in frames if f[0].split("/")[1].startswith("s"))} from tripod spots)')
    if not frames:
        raise RuntimeError('no video frames in the model')
    first = cv2.imread(os.path.join(work, 'images', frames[0][0]))
    size = first.shape[1]
    mesh = o3d.io.read_triangle_mesh(full_mesh_path)
    depths = _ray_depths(_occluders(mesh, layout_poly, floor, ceil, contents, log), frames, size)
    import open3d.core as o3c
    scene_rc = o3d.t.geometry.RaycastingScene()
    scene_rc.add_triangles(o3d.t.geometry.TriangleMesh.from_legacy(mesh))
    behind = None
    if contents is not None and len(contents.faces):
        behind = o3d.t.geometry.RaycastingScene()
        behind.add_triangles(o3c.Tensor(np.asarray(contents.vertices, np.float32)), o3c.Tensor(np.asarray(contents.faces, np.uint32)))
    cache = {}

    def images(name):
        if name not in cache:
            if len(cache) > 400:
                cache.clear()
            if name.startswith('f5/'):
                stem = name.split('/')[1][:-4]
                buf = np.fromfile((pano_paths or {})[stem], np.uint8)
                pano = cv2.cvtColor(cv2.imdecode(buf, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
                cache[name] = cubemap.face_from_pano(pano, cubemap.down_rotation(), DOWN_PX)
            else:
                cache[name] = cv2.cvtColor(cv2.imread(os.path.join(work, 'images', name)), cv2.COLOR_BGR2RGB)
        return cache[name]

    pcache = {}

    def pmask(name):
        if name not in pcache:
            pcache[name] = None if name.startswith('f5/') else people.load(work, name)
        return pcache[name]

    L = np.asarray(layout_poly, float)
    ccw = np.sum(L[:, 0] * np.roll(L[:, 1], -1) - np.roll(L[:, 0], -1) * L[:, 1]) > 0
    out = []
    H = ceil - floor

    def tex_mesh(name, V, F, UV, img):
        vis = trimesh.visual.TextureVisuals(uv=UV, image=Image.fromarray(img))
        m = trimesh.Trimesh(V, F, visual=vis, process=False)
        out.append((name, m))

    # walls
    for i, (a, b) in enumerate(zip(L, np.roll(L, -1, 0))):
        d = b - a
        Lw = float(np.hypot(*d))
        if Lw < 0.05:
            continue
        u = np.array([d[0], 0, d[1]]) / Lw
        nrm2 = np.array([-d[1], d[0]]) if ccw else np.array([d[1], -d[0]])
        N = np.array([nrm2[0], 0, nrm2[1]]) / Lw
        w = min(MAX_SIDE, max(2, int(round(Lw * RES))))
        h = min(MAX_SIDE, max(2, int(round(H * RES))))
        su = (np.arange(w) + 0.5) / w * Lw
        sv = (np.arange(h) + 0.5) / h * H
        O = np.array([a[0], floor, a[1]])
        P = O + su[None, :, None] * u + (ceil - floor - sv)[:, None, None] * np.array([0, 1.0, 0])  # row 0 = top
        off = (wall_offsets or {}).get(i)
        tol = 0.08 + (abs(off) if off is not None else 0.2)
        P = _displace(P, N, scene_rc)
        img, mask = _paint(P, N, frames, depths, images, size, 0.08, pmask=pmask)
        seen_pct = mask.mean() * 100
        if behind is not None:
            # wall right behind existing furniture: the photos there show the furniture, not the wall
            # (empty-room view showed desk-shaped smears on the lower walls) -> filled like an unseen wall
            Q = P.reshape(-1, 3)
            rays = np.concatenate([Q + N * 0.02, np.tile(N, (len(Q), 1))], 1).astype(np.float32)
            t = behind.cast_rays(o3c.Tensor(rays))['t_hit'].numpy()
            mask &= ~(t < BEHIND).reshape(mask.shape)
        img = _fill(img, mask, log, f'wall {i}')
        A = np.array([a[0], floor, a[1]])
        B = np.array([b[0], floor, b[1]])
        V = np.array([A, B, B + [0, H, 0], A + [0, H, 0]])
        UV = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)
        # front face toward the room: (B-A) x up points to -N for a CCW-from-room winding check
        F = np.array([[0, 1, 2], [0, 2, 3]])
        if np.dot(np.cross(V[1] - V[0], V[2] - V[0]), N) < 0:
            F = F[:, ::-1]
        tex_mesh(f'structure_wall{i}', V, F, UV, img)
        log(f'  wall {i}: {Lw:.2f} m, {seen_pct:.0f} % seen, {mask.mean() * 100:.0f} % kept (rest behind furniture / filled)')
    # floor + ceiling
    x0, z0 = L.min(0)
    x1, z1 = L.max(0)
    w = min(MAX_SIDE, max(2, int(round((x1 - x0) * RES))))
    h = min(MAX_SIDE, max(2, int(round((z1 - z0) * RES))))
    xs = x0 + (np.arange(w) + 0.5) / w * (x1 - x0)
    zs = z0 + (np.arange(h) + 0.5) / h * (z1 - z0)
    T = _ear_clip(L)
    for name, y, N in (('structure_floor', floor, np.array([0, 1.0, 0])), ('structure_ceiling', ceil, np.array([0, -1.0, 0]))):
        P = np.stack(np.broadcast_arrays(xs[None, :], np.full((h, w), y), zs[:, None]), -1)  # row r = z
        bad = None
        if contents is not None and name == 'structure_floor' and len(contents.vertices):
            from scipy.spatial import cKDTree
            low = contents.vertices[contents.vertices[:, 1] < floor + 0.8]
            if len(low):
                dd, _ = cKDTree(low[:, [0, 2]]).query(P.reshape(-1, 3)[:, [0, 2]], distance_upper_bound=FLOOR_MARGIN)
                bad = np.isfinite(dd)  # floor right next to furniture: contact shadows / edges (dark outlines)
        img, mask = _paint(P, N, frames, depths, images, size, 0.08, bad, pmask=pmask)
        seen_pct = mask.mean() * 100
        if mask.any():
            # dark leftovers on a light floor / ceiling (chair legs, cables, shadows the mesh did not catch)
            lum = img.mean(2)
            mask &= ~(lum < 0.8 * np.median(lum[mask]))
        img = _fill(img, mask, log, name[10:])
        V = np.c_[L[:, 0], np.full(len(L), y), L[:, 1]]
        UV = np.c_[(L[:, 0] - x0) / (x1 - x0), 1 - (L[:, 1] - z0) / (z1 - z0)]
        F = T.copy()
        if np.dot(np.cross(V[F[0, 1]] - V[F[0, 0]], V[F[0, 2]] - V[F[0, 0]]), N) < 0:
            F = F[:, ::-1]
        tex_mesh(name, V, F, UV, img[::-1] if False else img)
        log(f'  {name[10:]}: {seen_pct:.0f} % seen, {mask.mean() * 100:.0f} % kept')
    return out


# ---------------------------------------------------------------------------------------------------------------
# Empty-room textures from the defurnished tripod 360 photos (12/24): the video-frame textures were rejected by
# the user (blurry, patchwork, furniture smeared on the walls). Like Matterport's defurnishing: furniture is
# painted out of the 2D panos (defurnish.py), then each room plane takes its colours straight from them.

PANO_POW = 4.0  # per-texel weights score**PANO_POW: practically one photo per area, soft switch where two are equal


def _spot_rigs(txt, M, spots):
    """stem -> (R cam_from_plan, t) of the tripod rig (face 0 axes: x right, y down, z = pano centre column)."""
    out = {}
    for name, Rp, tp in _frames(None, txt, M, set(spots)):
        if name.startswith('f0/') and name.split('/')[1][:-4] in spots:
            out[name.split('/')[1][:-4]] = (Rp, tp)
    return out


def _blocked(C, P, L, skip=None):
    """True where the plan segment camera C -> texel P crosses a wall of outline L (the column hides what is
    behind it). Walls the texel itself lies on do not count."""
    a = L
    b = np.roll(L, -1, 0)
    p = P[:, [0, 2]]
    c = np.array([C[0], C[2]])
    r = p - c
    blk = np.zeros(len(P), bool)
    for i in range(len(L)):
        if skip is not None and i == skip:
            continue
        s = b[i] - a[i]
        den = r[:, 0] * s[1] - r[:, 1] * s[0]
        ok = np.abs(den) > 1e-9
        q = a[i] - c
        t = (q[0] * s[1] - q[1] * s[0]) / np.where(ok, den, 1)
        u = (q[0] * r[:, 1] - q[1] * r[:, 0]) / np.where(ok, den, 1)
        blk |= ok & (t > 1e-3) & (t < 1 - 1e-3) & (u > 1e-3) & (u < 1 - 1e-3)
    return blk


def _paint_panos(P, N, rigs, panos, L, skip=None):
    h, w = P.shape[:2]
    Q = P.reshape(-1, 3)
    per = []
    for stem, (Rp, tp) in rigs.items():
        X = Q @ Rp.T + tp
        C = -Rp.T @ tp
        ray = Q - C
        dist = np.linalg.norm(ray, axis=1)
        cos = -(ray @ N) / np.maximum(dist, 1e-6)
        ok = (cos > 0.05) & ~_blocked(C, Q, L, skip)
        lon = np.arctan2(X[:, 0], X[:, 2])
        lat = np.arctan2(-X[:, 1], np.hypot(X[:, 0], X[:, 2]))
        pano = panos[stem]
        H, W = pano.shape[:2]
        u = (lon / (2 * math.pi) + 0.5) * W - 0.5
        v = (0.5 - lat / math.pi) * H - 0.5
        score = np.where(ok, cos / np.maximum(dist, 0.5) ** 2, 0)
        per.append((score, u, v, pano))
    best = np.max([p[0] for p in per], 0)
    acc = np.zeros((len(Q), 3), np.float32)
    wsum = np.zeros(len(Q), np.float32)
    cols = []
    for score, u, v, pano in per:
        wgt = np.where(best > 0, (score / np.maximum(best, 1e-9)) ** PANO_POW, 0).astype(np.float32)
        idx = np.nonzero(wgt > 0.01)[0]
        col = _bilinear(pano, u[idx] % pano.shape[1], v[idx])
        cols.append([idx, wgt[idx], col, 1.0])
    # exposure: each photo scaled to agree with the blend where photos overlap
    for _ in range(GAIN_ITERS + 1):
        acc[:] = 0
        wsum[:] = 0
        for idx, wg, col, g in cols:
            acc[idx] += col * g * wg[:, None]
            wsum[idx] += wg
        blend = acc / np.maximum(wsum, 1e-9)[:, None]
        for c_ in cols:
            idx, wg, col, g = c_
            lc, lb = col.mean(1), blend[idx].mean(1)
            okg = (lc > 10) & (wg < 0.9)  # texels shared with another photo
            if okg.sum() > 200:
                c_[3] = float(np.clip(np.median(lb[okg] / lc[okg]), 0.7, 1.4))
    have = wsum > 0
    out = np.zeros((len(Q), 3), np.uint8)
    out[have] = np.clip(acc[have] / wsum[have, None], 0, 255).astype(np.uint8)
    return out.reshape(h, w, 3), have.reshape(h, w)


TRIPOD_FLOOR_LAT = -58.0  # deg: floor below this from a tripod camera = legs / shadow, painted out of every photo


def _video_floor(work, txt, M, mesh_path, layout_poly, floor, ceil, contents, P, N, log=print):
    """Floor texels P from the video frames only (the photographer is cut out: VIDEO_MIN_LAT + people masks;
    furniture hides what it covers: mesh + kept furniture as occluders). -> (img, mask)."""
    import open3d as o3d
    frames = _frames(work, txt, M)  # no spots_ok: video frames only
    if not frames:
        return None, None
    size = cv2.imread(os.path.join(work, 'images', frames[0][0])).shape[1]
    mesh = o3d.io.read_triangle_mesh(mesh_path)
    depths = _ray_depths(_occluders(mesh, layout_poly, floor, ceil, contents, log), frames, size)
    cache = {}

    def images(name):
        if name not in cache:
            if len(cache) > 400:
                cache.clear()
            cache[name] = cv2.cvtColor(cv2.imread(os.path.join(work, 'images', name)), cv2.COLOR_BGR2RGB)
        return cache[name]
    pcache = {}

    def pmask(name):
        if name not in pcache:
            pcache[name] = people.load(work, name)
        return pcache[name]
    bad = None
    if contents is not None and len(contents.vertices):
        from scipy.spatial import cKDTree
        low = contents.vertices[contents.vertices[:, 1] < floor + 0.8]
        if len(low):
            dd, _ = cKDTree(low[:, [0, 2]]).query(P.reshape(-1, 3)[:, [0, 2]], distance_upper_bound=FLOOR_MARGIN)
            bad = np.isfinite(dd)
    img, mask = _paint(P, N, frames, depths, images, size, 0.08, bad, pmask=pmask)
    seen = mask.copy()
    if mask.any():
        lum = img.mean(2)
        mask &= ~(lum < 0.8 * np.median(lum[mask]))  # chair legs, cables, shadows
    _video_floor.last = {'seen': seen, 'bad': None if bad is None else bad.reshape(mask.shape)}
    return img, mask


def _tripod_floor(img, have, P, rigs, floor, video, txt, M, layout_poly, ceil, log):
    """12/25: under every tripod spot the photo shows the tripod legs and shadow -> that floor was always a
    LaMa guess (the blue-grey smear in the meeting room). The walk-through video saw that floor (no tripod
    there while filming): paint it from the video frames, colour-matched to the photo floor around it."""
    work, mesh_path, contents = video
    r_lat = math.tan(math.radians(90 + TRIPOD_FLOOR_LAT))  # horizontal radius per metre of camera height
    Q = P.reshape(-1, 3)
    zone = np.zeros(len(Q), bool)
    for Rp, tp in rigs.values():
        C = -Rp.T @ tp
        zone |= np.hypot(Q[:, 0] - C[0], Q[:, 2] - C[2]) < (C[1] - floor) * r_lat
    zone = zone.reshape(have.shape)
    if not zone.any():
        return img, 0.0
    vimg, vmask = _video_floor(work, txt, M, mesh_path, layout_poly, floor, ceil, contents, P,
                               np.array([0, 1.0, 0]), log)
    if vimg is None:
        return img, 0.0
    use = zone & vmask
    dbg = _video_floor.last
    log(f'  tripod floor zones {zone.sum() / RES ** 2:.2f} m2: video sees {(zone & dbg["seen"]).mean() / max(zone.mean(), 1e-9) * 100:.0f} %'
        f', next to furniture {0 if dbg["bad"] is None else (zone & dbg["bad"]).mean() / max(zone.mean(), 1e-9) * 100:.0f} %'
        f', dark left out {(zone & dbg["seen"] & ~vmask).mean() / max(zone.mean(), 1e-9) * 100:.0f} %')
    ref = have & ~zone & vmask  # floor both the photo and the video saw: colour match
    if use.sum() < 100 or ref.sum() < 500:
        return img, 0.0
    a, b = img[ref].astype(np.float32), vimg[ref].astype(np.float32)
    gain = np.clip(np.median(a, 0) / np.maximum(np.median(b, 0), 1), 0.6, 1.6)
    vid = np.clip(vimg.astype(np.float32) * gain, 0, 255)
    alpha = cv2.GaussianBlur(use.astype(np.float32), (0, 0), 4)
    alpha = np.where(use, np.clip(alpha * 2, 0, 1), 0)[..., None]  # soft edge inside the zone
    out = np.clip(img * (1 - alpha) + vid * alpha, 0, 255).astype(np.uint8)
    return out, use.sum() / max(zone.sum(), 1)


def build_panos(txt, plan_from_sfm, layout_poly, floor, ceil, spots, empty_paths, log=print, video=None):
    """-> list of (name, textured trimesh) for floor, ceiling and every wall, from defurnished tripod panos.
    video = (work, full mesh path, contents mesh): the floor under the tripods is painted from the video."""
    import trimesh
    from PIL import Image
    M = np.asarray(plan_from_sfm, float)
    rigs = _spot_rigs(txt, M, [s for s in spots if s in empty_paths])
    if not rigs:
        raise RuntimeError('no posed tripod spot with an empty pano')
    panos = {}
    for stem in rigs:
        buf = np.fromfile(empty_paths[stem], np.uint8)
        panos[stem] = cv2.cvtColor(cv2.imdecode(buf, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    log(f'texture (empty panos): {", ".join(sorted(rigs))}, {next(iter(panos.values())).shape[1]} px wide')
    masks = {}  # <photo>_empty_mask.png from recon_360_video (where defurnish painted): 3-channel for _paint_panos
    for stem in rigs:
        mp = empty_paths[stem][:-4] + '_mask.png'
        if os.path.exists(mp):
            mk = cv2.imdecode(np.fromfile(mp, np.uint8), cv2.IMREAD_GRAYSCALE)
            masks[stem] = cv2.merge([mk, mk, mk])
    if len(masks) < len(rigs):
        masks = {}  # every photo needs its mask, or the projection would mix "no mask" with "clean"
    L = np.asarray(layout_poly, float)
    ccw = np.sum(L[:, 0] * np.roll(L[:, 1], -1) - np.roll(L[:, 0], -1) * L[:, 1]) > 0
    H = ceil - floor
    out = []
    for i, (a, b) in enumerate(zip(L, np.roll(L, -1, 0))):
        d = b - a
        Lw = float(np.hypot(*d))
        if Lw < 0.05:
            continue
        u = np.array([d[0], 0, d[1]]) / Lw
        nrm2 = np.array([-d[1], d[0]]) if ccw else np.array([d[1], -d[0]])
        N = np.array([nrm2[0], 0, nrm2[1]]) / Lw
        w = min(MAX_SIDE, max(2, int(round(Lw * RES))))
        h = min(MAX_SIDE, max(2, int(round(H * RES))))
        su = (np.arange(w) + 0.5) / w * Lw
        sv = (np.arange(h) + 0.5) / h * H
        P = np.array([a[0], floor, a[1]]) + su[None, :, None] * u + (H - sv)[:, None, None] * np.array([0, 1.0, 0])
        img, mask = _paint_panos(P, N, rigs, panos, L, skip=i)
        img = _fill(img, mask, log, f'wall {i}')
        A, B = np.array([a[0], floor, a[1]]), np.array([b[0], floor, b[1]])
        V = np.array([A, B, B + [0, H, 0], A + [0, H, 0]])
        F = np.array([[0, 1, 2], [0, 2, 3]])
        if np.dot(np.cross(V[1] - V[0], V[2] - V[0]), N) < 0:
            F = F[:, ::-1]
        UV = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)
        out.append((f'structure_wall{i}', trimesh.Trimesh(V, F, visual=trimesh.visual.TextureVisuals(uv=UV, image=Image.fromarray(img)), process=False)))
        log(f'  wall {i}: {Lw:.2f} m, {mask.mean() * 100:.0f} % from photos')
    x0, z0 = L.min(0)
    x1, z1 = L.max(0)
    w = min(MAX_SIDE, max(2, int(round((x1 - x0) * RES))))
    h = min(MAX_SIDE, max(2, int(round((z1 - z0) * RES))))
    xs = x0 + (np.arange(w) + 0.5) / w * (x1 - x0)
    zs = z0 + (np.arange(h) + 0.5) / h * (z1 - z0)
    T = _ear_clip(L)
    for name, y, N in (('structure_floor', floor, np.array([0, 1.0, 0])), ('structure_ceiling', ceil, np.array([0, -1.0, 0]))):
        P = np.stack(np.broadcast_arrays(xs[None, :], np.full((h, w), y), zs[:, None]), -1)
        img, mask = _paint_panos(P, N, rigs, panos, L)
        if name == 'structure_floor' and video is not None and os.environ.get('RECON_TRIPOD_FLOOR', '0') == '1':
            try:
                img, share = _tripod_floor(img, mask, P, rigs, floor, video, txt, M, layout_poly, ceil, log)
                log(f'  floor under the tripod: {share * 100:.0f} % painted from the video')
            except Exception as e:  # never lose the room for this
                log(f'  floor under the tripod: video paint skipped ({e})')
        keep = mask
        if name == 'structure_floor' and masks and os.environ.get('RECON_FLOOR_PATTERN', '1') != '0':
            # 12/25: floor where furniture was painted out of the photo is a LaMa guess (grey radial smears
            # under the meeting table, 68 % of that floor) -> filled with the clean floor pattern like unseen
            # walls; floors are one material
            g, gh = _paint_panos(P, N, rigs, masks, L)
            guessed = gh & (g.mean(2) > 127)
            if (mask & ~guessed).mean() > 0.10 * max(mask.mean(), 1e-9):  # enough clean floor to copy from
                keep = mask & ~guessed
                whole = guessed.sum() > 0.5 * max(mask.sum(), 1)  # mostly guessed: one even floor, no seams
                log(f'  floor: {guessed.mean() * 100:.0f} % under painted-out furniture / people -> clean floor pattern'
                    f' {"on the whole floor" if whole else "there"}')
                img = _fill(img, keep, log, name[10:], whole=whole)
                keep = None
        if keep is not None:
            img = _fill(img, keep, log, name[10:])
        V = np.c_[L[:, 0], np.full(len(L), y), L[:, 1]]
        UV = np.c_[(L[:, 0] - x0) / (x1 - x0), 1 - (L[:, 1] - z0) / (z1 - z0)]
        F = T.copy()
        if np.dot(np.cross(V[F[0, 1]] - V[F[0, 0]], V[F[0, 2]] - V[F[0, 0]]), N) < 0:
            F = F[:, ::-1]
        out.append((name, trimesh.Trimesh(V, F, visual=trimesh.visual.TextureVisuals(uv=UV, image=Image.fromarray(img)), process=False)))
        log(f'  {name[10:]}: {mask.mean() * 100:.0f} % from photos')
    return out
