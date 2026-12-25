"""Room mesh (12/23 decision, P1b method 1): per-face metric depth + Open3D TSDF fusion on the SfM poses.

Inputs: the recon work dir (images/f<k>/<frame>.jpg cube faces, the COLMAP text model) and align's
plan_from_sfm (SfM world -> reference room plan, metres, y up from the floor). Only video frames are fused
(tripod photos may be from another day: furniture moved). Each face's depth is rescaled to the SfM points it
sees (median ratio), so the model's own metric error does not matter.
Output: GLB with vertex colours in the reference room's plan frame (Open3D MIT, trimesh MIT).
"""
import math
import os
import time

import cv2
import numpy as np

from . import depth as depth_mod
from . import cubemap
from . import people
from .cubemap import quat_to_rotmat

FOV = 90.0  # cube faces
MIN_WEIGHT = 3.0  # a surface must be seen by >= 3 faces (drops one-off depth noise)
BLOCKS = 60_000  # 8^3-voxel blocks (0.32 m at 4 cm): ~0.6 GB, enough for the lounge


def read_model(txt: str):
    """name -> (R, t, xy Nx2, point ids N) and point id -> xyz."""
    imgs = {}
    with open(os.path.join(txt, 'images.txt'), encoding='utf-8') as fh:
        lines = [l for l in fh if not l.startswith('#')]
    for i in range(0, len(lines) - 1, 2):
        p = lines[i].split()
        if len(p) < 10:
            continue
        R = quat_to_rotmat([float(v) for v in p[1:5]])
        t = np.array([float(v) for v in p[5:8]])
        q = np.array(lines[i + 1].split(), dtype=float).reshape(-1, 3) if lines[i + 1].strip() else np.zeros((0, 3))
        imgs[p[9]] = (R, t, q[:, :2], q[:, 2].astype(np.int64))
    pts = {}
    with open(os.path.join(txt, 'points3D.txt'), encoding='utf-8') as fh:
        for l in fh:
            if l.startswith('#'):
                continue
            p = l.split()
            if len(p) > 7 and float(p[7]) < 2.0:
                pts[int(p[0])] = (float(p[1]), float(p[2]), float(p[3]))
    return imgs, pts


def build(work: str, txt: str, plan_from_sfm, ceiling_m: float, out_glb: str, log=print, step: int = 1,
          voxel: float = 0.04, max_depth: float = 10.0, infer_px: int | None = None, max_faces: int = 400_000,
          spots=(), depth_dir: str | None = None, frames=None) -> dict:
    """spots: tripod photo names (s020 ...) to fuse too, only those whose pose passed align's checks.
    depth_dir (12/24, method 3): depth rendered from the trained 3DGS by Brush export-depth (manifest.json +
    depth/*.npy camera z + alpha/*.npy, images named f0_v0001.jpg) instead of the depth model; same rescale to
    the SfM points, same masks, same TSDF, so only the depth source differs."""
    import open3d as o3d
    import trimesh

    M = np.asarray(plan_from_sfm, dtype=float)
    s = float(np.cbrt(abs(np.linalg.det(M[:, :3]))))
    R = M[:, :3] / s
    if np.linalg.det(R) < 0:
        raise RuntimeError('plan_from_sfm is a reflection: the mesh would be mirrored')
    t = M[:, 3]
    imgs, pts = read_model(txt)
    if frames is None:  # frames: the stems to fuse (12/25: chosen by position); else every step-th registered one
        frames = sorted({n.split('/')[1][:-4] for n in imgs if n.split('/')[1].startswith('v')})[::step]
    keep = set(frames) | set(spots)
    size = None
    import open3d.core as o3c
    # tensor VoxelBlockGrid: the legacy ScalableTSDFVolume of Open3D 0.20 (Windows wheel) integrates nothing
    # (12/23: a flat 3 m test depth gave 0 voxels; the laptop run kept only a strip at camera height)
    dev = o3c.Device('CPU:0')
    vbg = o3d.t.geometry.VoxelBlockGrid(attr_names=('tsdf', 'weight', 'color'),
                                        attr_dtypes=(o3c.float32, o3c.float32, o3c.float32),
                                        attr_channels=((1), (1), (3)), voxel_size=voxel, block_resolution=8,
                                        block_count=BLOCKS, device=dev)
    ratios, used, t0 = [], 0, time.time()
    names = [n for n in sorted(imgs) if n.split('/')[1][:-4] in keep]
    log(f'mesh: {len(frames)} frames + {len(spots)} tripod photos, {len(names)} faces, depth on {depth_mod.device()}')
    masks = {}
    gs = None
    if depth_dir:
        import json
        man = json.load(open(os.path.join(depth_dir, 'manifest.json'), encoding='utf-8'))
        gs = {fr['source_image'].split('/')[-1]: fr for fr in man['frames']}
        log(f"mesh: depth from 3DGS ({len(gs)} views, {man.get('depth_type')})")
    for n_i, name in enumerate(names):
        Rc, tc, xy, ids = imgs[name]
        bgr = cv2.imread(os.path.join(work, 'images', name))
        if bgr is None:
            continue
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        size = rgb.shape[1]
        if gs is not None:
            fr = gs.get(name.replace('/', '_'))
            if fr is None:
                continue
            dz = np.load(os.path.join(depth_dir, fr['depth'])).astype(np.float32).squeeze()
            al = np.load(os.path.join(depth_dir, fr['alpha'])).astype(np.float32).squeeze()
            if dz.shape != rgb.shape[:2]:
                dz = cv2.resize(dz, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_NEAREST)
                al = cv2.resize(al, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_NEAREST)
            # expected z: if it is accumulated (sum w z), dividing by alpha gives the surface depth; where
            # alpha ~ 1 it changes nothing. Thin / half-seen pixels (alpha < 0.9) are dropped.
            ok = (al > 0.9) & np.isfinite(dz) & (dz > 0)
            d = np.where(ok, dz / np.maximum(al, 1e-6), 0).astype(np.float32)
        else:
            d, ok = depth_mod.depth(rgb, FOV, infer_px)
        # SfM points seen by this face: their depth in metres vs the model's depth at the same pixel
        sel = np.array([i in pts for i in ids], dtype=bool) if len(ids) else np.zeros(0, bool)
        r = None
        if sel.sum() >= 15:
            P = np.array([pts[i] for i in ids[sel]])
            z = ((P @ Rc.T) + tc)[:, 2] * s
            u = np.clip(xy[sel, 0].astype(int), 0, size - 1)
            v = np.clip(xy[sel, 1].astype(int), 0, size - 1)
            dm = d[v, u]
            g = (dm > 0.3) & (z > 0.3)
            if g.sum() >= 15:
                r = float(np.median(z[g] / dm[g]))
        if r is None or not (0.5 < r < 2.0):
            r = float(np.median(ratios)) if ratios else None
            if r is None:
                continue
        else:
            ratios.append(r)
        d = d * r
        d[(~ok) | (d < 0.5) | (d > max_depth)] = 0  # < 0.5 m: the person holding the camera
        # the photographer below the video camera / the tripod legs: drop the low part of each face
        fi = int(name.split('/')[0][1:])
        tripod = name.split('/')[1].startswith('s')
        mk = (fi, size, tripod)
        if mk not in masks:
            masks[mk] = cubemap.low_lat_mask(fi, size, cubemap.TRIPOD_MIN_LAT if tripod else cubemap.VIDEO_MIN_LAT)
        d[masks[mk]] = 0
        pm = people.load(work, name, d.shape)  # 12/25: people found in this frame (recon/people.py)
        if pm is not None:
            d[pm] = 0
        if (d > 0).sum() < 200:  # 12/25 meeting room: a face with no depth left (all masked / too near) makes Open3D abort
            continue
        f = size / 2.0
        K = o3c.Tensor([[f, 0, f], [0, f, f], [0, 0, 1]], o3c.float64)
        Rp = Rc @ R.T
        ext = np.eye(4)
        ext[:3, :3] = Rp
        ext[:3, 3] = -Rp @ t + s * tc
        E = o3c.Tensor(ext)
        dimg = o3d.t.geometry.Image(np.ascontiguousarray(d.astype(np.float32))).to(dev)
        cimg = o3d.t.geometry.Image(np.ascontiguousarray(rgb.astype(np.float32) / 255.0)).to(dev)
        blk = vbg.compute_unique_block_coordinates(dimg, K, E, 1.0, max_depth, trunc_voxel_multiplier=4.0)
        vbg.integrate(blk, dimg, cimg, K, E, 1.0, max_depth, trunc_voxel_multiplier=4.0)
        used += 1
        if n_i % 50 == 49:
            log(f'  {n_i + 1}/{len(names)} faces ({time.time() - t0:.0f} s)')
    if used == 0:
        raise RuntimeError('mesh: no face fused (depth missing, or no depth agreed with the SfM points within 0.5-2x)')
    m = vbg.extract_triangle_mesh(weight_threshold=MIN_WEIGHT).to_legacy()
    v = np.asarray(m.vertices)
    keep_v = (v[:, 1] > -0.3) & (v[:, 1] < ceiling_m + 0.3)
    m.remove_vertices_by_mask(~keep_v)
    m.remove_degenerate_triangles()
    m.remove_unreferenced_vertices()
    n_raw = len(m.triangles)
    if n_raw > max_faces:
        m = m.simplify_quadric_decimation(max_faces)
    tm = trimesh.Trimesh(np.asarray(m.vertices), np.asarray(m.triangles),
                         vertex_colors=(np.asarray(m.vertex_colors) * 255).astype(np.uint8), process=False)
    os.makedirs(os.path.dirname(out_glb), exist_ok=True)
    tm.export(out_glb)
    bb = np.asarray(m.vertices)
    if len(bb) == 0:
        raise RuntimeError(f'mesh: {used} faces fused but no surface was seen {MIN_WEIGHT:g}+ times')
    return {'faces_fused': used, 'frames': len(frames), 'scale_ratio_median': round(float(np.median(ratios)), 3) if ratios else None,
            'scale_ratio_spread': [round(float(np.percentile(ratios, 10)), 3), round(float(np.percentile(ratios, 90)), 3)] if ratios else None,
            'triangles_raw': n_raw, 'triangles': len(tm.faces), 'glb_mb': round(os.path.getsize(out_glb) / 1e6, 2),
            'bbox_min': bb.min(0).round(2).tolist(), 'bbox_max': bb.max(0).round(2).tolist(),
            'seconds': round(time.time() - t0)}
