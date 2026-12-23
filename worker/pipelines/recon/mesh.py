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
from .cubemap import quat_to_rotmat

FOV = 90.0  # cube faces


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
          voxel: float = 0.04, max_depth: float = 10.0, infer_px: int | None = None, max_faces: int = 400_000) -> dict:
    import open3d as o3d
    import trimesh

    M = np.asarray(plan_from_sfm, dtype=float)
    s = float(np.cbrt(abs(np.linalg.det(M[:, :3]))))
    R = M[:, :3] / s
    if np.linalg.det(R) < 0:
        raise RuntimeError('plan_from_sfm is a reflection: the mesh would be mirrored')
    t = M[:, 3]
    imgs, pts = read_model(txt)
    frames = sorted({n.split('/')[1][:-4] for n in imgs if n.split('/')[1].startswith('v')})[::step]
    keep = set(frames)
    size = None
    vol = o3d.pipelines.integration.ScalableTSDFVolume(
        voxel_length=voxel, sdf_trunc=4 * voxel, color_type=o3d.pipelines.integration.TSDFVolumeColorType.RGB8)
    ratios, used, t0 = [], 0, time.time()
    names = [n for n in sorted(imgs) if n.split('/')[1][:-4] in keep]
    log(f'mesh: {len(frames)} frames, {len(names)} faces, depth on {depth_mod.device()}')
    for n_i, name in enumerate(names):
        Rc, tc, xy, ids = imgs[name]
        bgr = cv2.imread(os.path.join(work, 'images', name))
        if bgr is None:
            continue
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        size = rgb.shape[1]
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
        f = size / 2.0
        intr = o3d.camera.PinholeCameraIntrinsic(size, size, f, f, f, f)
        Rp = Rc @ R.T
        ext = np.eye(4)
        ext[:3, :3] = Rp
        ext[:3, 3] = -Rp @ t + s * tc
        rgbd = o3d.geometry.RGBDImage.create_from_color_and_depth(
            o3d.geometry.Image(np.ascontiguousarray(rgb)), o3d.geometry.Image(d.astype(np.float32)),
            depth_scale=1.0, depth_trunc=max_depth, convert_rgb_to_intensity=False)
        vol.integrate(rgbd, intr, ext)
        used += 1
        if n_i % 50 == 49:
            log(f'  {n_i + 1}/{len(names)} faces ({time.time() - t0:.0f} s)')
    m = vol.extract_triangle_mesh()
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
    return {'faces_fused': used, 'frames': len(frames), 'scale_ratio_median': round(float(np.median(ratios)), 3) if ratios else None,
            'scale_ratio_spread': [round(float(np.percentile(ratios, 10)), 3), round(float(np.percentile(ratios, 90)), 3)] if ratios else None,
            'triangles_raw': n_raw, 'triangles': len(tm.faces), 'glb_mb': round(os.path.getsize(out_glb) / 1e6, 2),
            'bbox_min': bb.min(0).round(2).tolist(), 'bbox_max': bb.max(0).round(2).tolist(),
            'seconds': round(time.time() - t0)}
