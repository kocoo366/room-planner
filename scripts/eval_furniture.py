"""Q1 furniture 3D eval (CLAUDE.md section 6) on AI Hub 35 renders (C20 tables, C21 chairs).

Data: C:/dev/aihub-data/35_q1_subset/{C20,C21}/<obj>/{VP01..VP05.jpg, label.json}
      (made locally from TS/TL/VS zips; on Colab unzip 35_q1_subset.zip from Drive).

  python scripts/eval_furniture.py check  <subset>             # camera convention check (visual hull), no GPU
  python scripts/eval_furniture.py generate <subset> <outdir>  # Colab T4: VP01 -> TRELLIS.2 -> <outdir>/<obj>.glb (resumable)
  python scripts/eval_furniture.py generate <subset> <outdir> --local   # home laptop WSL2 (setup_wsl.sh), FURNITURE_PIPELINE=512
  python scripts/eval_furniture.py score  <subset> <outdir>    # align at VP01, IoU at VP02..05 -> <outdir>/q1.json, q1.md, sheets

Camera convention (verified by `check`, see section 9): label v_images[] has
  rotation_matrix (3x3 row-major) = camera-to-world, Blender camera (looks along local -Z, up = local +Y),
  translation_vector = camera centre in world, world = Z-up, object near the origin,
  intrinsic_matrix = pinhole K (fx = fy ~ 1247, c = 720) for 1440 x 1440 renders on white.
Views: VP01 front (camera at -y), VP02 back, VP03 right, VP04 left, VP05 top.
"""
import argparse
import glob
import json
import os
import sys
import time

import cv2
import numpy as np

VIEWS = ['VP01', 'VP02', 'VP03', 'VP04', 'VP05']
UNSEEN = VIEWS[1:]
WORK = 360  # silhouette resolution for alignment search (px)
FINAL = 720  # silhouette resolution for reported IoU (px)


# ---------------------------------------------------------------- data
def load_object(d):
    lab = json.load(open(os.path.join(d, 'label.json'), encoding='utf-8'))
    cams = {}
    for v in lab['v_images']:
        vp = v['path'].rsplit('_', 1)[-1].split('.')[0]
        if vp in VIEWS:
            cams[vp] = {
                'R': np.array(v['rotation_matrix'], float).reshape(3, 3),
                'C': np.array(v['translation_vector'], float),
                'K': np.array(v['intrinsic_matrix'], float),
            }
    imgs = {vp: os.path.join(d, vp + '.jpg') for vp in VIEWS
            if vp in cams and os.path.exists(os.path.join(d, vp + '.jpg'))}
    return {'name': os.path.basename(d.rstrip('/\\')), 'cat': lab['dataset']['category'], 'cams': cams, 'imgs': imgs}


def gt_mask(path, size):
    """Object silhouette on the white render background."""
    im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    m = (im.min(axis=2) < 245).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    return cv2.resize(m, (size, size), interpolation=cv2.INTER_NEAREST).astype(bool)


def project(cam, X, size, img_size=1440):
    """World points (N,3) -> pixels (N,2) at `size` px, plus depth in front of the camera."""
    Xc = (X - cam['C']) @ cam['R']  # = R^T (X - C) per row
    z = -Xc[:, 2]
    K = cam['K']
    u = K[0, 2] + K[0, 0] * Xc[:, 0] / np.maximum(z, 1e-6)
    v = K[1, 2] - K[1, 1] * Xc[:, 1] / np.maximum(z, 1e-6)
    s = size / img_size
    return np.stack([u * s, v * s], 1), z


def iou(a, b):
    u = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / u) if u else 0.0


# ---------------------------------------------------------------- check: camera convention via visual hull
def check(subset, n=6, res=128, flip=False):
    objs = sorted(glob.glob(os.path.join(subset, 'C2*', '*')))
    objs = [o for o in objs if len(load_object(o)['imgs']) == 5][::5][:n]
    rows = []
    for o in objs:
        ob = load_object(o)
        if flip:  # control: wrong convention (world-to-camera instead of camera-to-world) must fail
            for c in ob['cams'].values():
                c['R'] = c['R'].T
        r = max(np.linalg.norm(c['C']) for c in ob['cams'].values())
        g = np.linspace(-0.7 * r, 0.7 * r, res)
        X = np.stack(np.meshgrid(g, g, g, indexing='ij'), -1).reshape(-1, 3)
        keep = np.ones(len(X), bool)
        masks = {vp: gt_mask(ob['imgs'][vp], WORK) for vp in VIEWS}
        for vp in VIEWS:
            uv, z = project(ob['cams'][vp], X, WORK)
            ui, vi = np.round(uv[:, 0]).astype(int), np.round(uv[:, 1]).astype(int)
            inside = (z > 0) & (ui >= 0) & (ui < WORK) & (vi >= 0) & (vi < WORK)
            hit = np.zeros(len(X), bool)
            hit[inside] = masks[vp][vi[inside], ui[inside]]
            keep &= hit
        H = X[keep]
        step = g[1] - g[0]
        scores = {}
        for vp in VIEWS:
            uv, _ = project(ob['cams'][vp], H, WORK)
            m = np.zeros((WORK, WORK), np.uint8)
            rad = max(1, int(np.ceil(WORK / 1440 * ob['cams'][vp]['K'][0, 0] * step / r)))
            for p in np.round(uv).astype(int):
                cv2.circle(m, tuple(p), rad, 1, -1)
            scores[vp] = round(iou(m.astype(bool), masks[vp]), 3)
        lo, hi = (H.min(0), H.max(0)) if len(H) else (np.zeros(3), np.zeros(3))
        rows.append({'obj': ob['name'], 'voxels': int(keep.sum()), 'hull_iou': scores,
                     'bbox_center': np.round((lo + hi) / 2, 3).tolist(), 'bbox_size': np.round(hi - lo, 3).tolist(),
                     'cam_dist': round(float(r), 3)})
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    return rows


# ---------------------------------------------------------------- mesh + silhouettes
def load_mesh(path, max_faces=None):
    """GLB (glTF Y-up, front +z) -> world Z-up (x, -z, y), bbox centred at the origin, max extent 1."""
    import trimesh
    m = trimesh.load(path, force='mesh')
    if max_faces and len(m.faces) > max_faces:
        m = m.simplify_quadric_decimation(face_count=max_faces)
    V = np.asarray(m.vertices, float)
    V = np.stack([V[:, 0], -V[:, 2], V[:, 1]], 1)
    lo, hi = V.min(0), V.max(0)
    V = (V - (lo + hi) / 2) / max(hi - lo)
    return V, np.asarray(m.faces, np.int64)


def rot_z(deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def place(V, p):
    """p = (yaw_deg, scale, tx, tz): yaw about world up, uniform scale, shift in x and height."""
    yaw, sc, tx, tz = p
    W = V @ rot_z(yaw).T
    lo, hi = W.min(0), W.max(0)
    W = (W - (lo + hi) / 2) * sc  # AI Hub 35 objects are bbox-centred at the origin (check)
    return W + np.array([tx, 0.0, tz])


def render(V, F, cam, size):
    uv, z = project(cam, V, size)
    tri = np.round(uv[F]).astype(np.int32)
    ok = (z[F] > 0).all(1)
    m = np.zeros((size, size), np.uint8)
    for t in tri[ok]:
        cv2.fillConvexPoly(m, t, 1)
    return m.astype(bool)


def _bbox(m):
    ys, xs = np.nonzero(m)
    return (xs.min(), xs.max(), ys.min(), ys.max()) if len(xs) else None


def align(V, F, cam, gt, size=WORK, yaws=range(0, 360, 15)):
    """Search yaw + scale + (tx, tz) maximizing silhouette IoU at the input view only."""
    d = float(np.linalg.norm(cam['C']))
    px_per_m = cam['K'][0, 0] * size / 1440 / d
    gb = _bbox(gt)
    f = lambda p: iou(render(place(V, p), F, cam, size), gt) - 0.002 * min(p[0] % 360, 360 - p[0] % 360) / 180
    best = (-1, None)
    for yaw in yaws:
        p = [yaw, 1.0, 0.0, 0.0]
        b = _bbox(render(place(V, p), F, cam, size))
        if b is None or gb is None:
            continue
        p[1] = (gb[3] - gb[2] + 1) / (b[3] - b[2] + 1)
        b = _bbox(render(place(V, p), F, cam, size))
        p[2] = ((gb[0] + gb[1]) - (b[0] + b[1])) / 2 / px_per_m
        p[3] = -((gb[2] + gb[3]) - (b[2] + b[3])) / 2 / px_per_m
        sc = f(p)
        if sc > best[0]:
            best = (sc, p)
    sc, p = best
    if p is None:
        return None, 0.0
    steps = [7.5, 0.05, 0.02 * p[1], 0.02 * p[1]]  # yaw deg, relative scale, metres
    for _ in range(4):
        improved = True
        while improved:
            improved = False
            for k in range(4):
                for sgn in (1, -1):
                    q = list(p)
                    q[k] = q[k] * (1 + sgn * steps[k]) if k == 1 else q[k] + sgn * steps[k]
                    s2 = f(q)
                    if s2 > sc + 1e-4:
                        sc, p, improved = s2, q, True
        steps = [x / 2 for x in steps]
    return p, sc


# ---------------------------------------------------------------- generate (Colab, TRELLIS.2)
def generate(subset, outdir, hf_token=None, local=False):
    """VP01 render -> TRELLIS.2 (same settings as worker furniture3d) -> <outdir>/<obj>.glb, resumable."""
    import torch
    from PIL import Image
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'worker'))
    from pipelines import trellis_setup, furniture3d
    pipe = trellis_setup.prepare(hf_token or os.environ.get('HF_TOKEN'), local=local)
    print('pipeline:', furniture3d.PIPELINE_TYPE, flush=True)
    import o_voxel  # only importable after prepare() restores/builds the TRELLIS extensions
    furniture3d.setup(pipe)
    os.makedirs(outdir, exist_ok=True)
    log_path = os.path.join(outdir, 'gen.json')
    log = json.load(open(log_path)) if os.path.exists(log_path) else {}
    objs = sorted(o for o in glob.glob(os.path.join(subset, 'C2*', '*')) if os.path.exists(os.path.join(o, 'VP01.jpg')))
    for i, o in enumerate(objs):
        name = os.path.basename(o)
        glb_path = os.path.join(outdir, name + '.glb')
        if os.path.exists(glb_path) or log.get(name, {}).get('error'):
            continue
        t0 = time.time()
        try:
            img = Image.open(os.path.join(o, 'VP01.jpg')).convert('RGB')
            cut = pipe.preprocess_image(img)
            try:
                ptype, out = furniture3d.PIPELINE_TYPE, furniture3d._run(cut, furniture3d.PIPELINE_TYPE)
            except torch.cuda.OutOfMemoryError:
                torch.cuda.empty_cache()
                ptype, out = furniture3d.FALLBACK_TYPE, furniture3d._run(cut, furniture3d.FALLBACK_TYPE)
            gen = time.time() - t0
            out.simplify(16777216)
            glb = o_voxel.postprocess.to_glb(
                vertices=out.vertices, faces=out.faces, attr_volume=out.attrs, coords=out.coords,
                attr_layout=out.layout, voxel_size=out.voxel_size, aabb=[[-0.5] * 3, [0.5] * 3],
                decimation_target=30000, texture_size=512, remesh=True, remesh_band=1, remesh_project=0, verbose=False)
            glb.export(glb_path)
            log[name] = {'gen_seconds': round(gen, 1), 'total_seconds': round(time.time() - t0, 1), 'pipeline_type': ptype}
            del out
        except Exception as e:  # counted as a failure in the report
            log[name] = {'error': repr(e)[:300], 'total_seconds': round(time.time() - t0, 1)}
        torch.cuda.empty_cache()
        json.dump(log, open(log_path, 'w'), indent=1)
        print(f'[{i + 1}/{len(objs)}] {name} {log[name]}', flush=True)


# ---------------------------------------------------------------- score
CAT = {20: 'table (C20)', 21: 'chair (C21)'}


def overlay(gt, pr):
    im = np.full(gt.shape + (3,), 255, np.uint8)
    im[gt & pr] = (90, 160, 90)
    im[gt & ~pr] = (60, 60, 230)  # missed (red)
    im[~gt & pr] = (230, 150, 60)  # extra (blue)
    return im


def score(subset, outdir, sheets=6):
    gen = json.load(open(os.path.join(outdir, 'gen.json'))) if os.path.exists(os.path.join(outdir, 'gen.json')) else {}
    objs = sorted(o for o in glob.glob(os.path.join(subset, 'C2*', '*')) if os.path.exists(os.path.join(o, 'VP01.jpg')))
    rows = []
    os.makedirs(os.path.join(outdir, 'sheets'), exist_ok=True)
    skipped = []
    for o in objs:
        ob = load_object(o)
        if 'VP01' not in ob['imgs']:  # VP01 photo exists but its camera is missing in label.json (split data)
            skipped.append(ob['name'])
            print(f"skip {ob['name']}: no VP01 camera in label.json", flush=True)
            continue
        glb = os.path.join(outdir, ob['name'] + '.glb')
        row = {'obj': ob['name'], 'cat': ob['cat'], **{k: v for k, v in gen.get(ob['name'], {}).items()}}
        if not os.path.exists(glb):
            row['failed'] = True
            rows.append(row)
            continue
        t0 = time.time()
        Vs, Fs = load_mesh(glb, max_faces=5000)
        V, F = load_mesh(glb)
        cam1 = ob['cams']['VP01']
        p, _ = align(Vs, Fs, cam1, gt_mask(ob['imgs']['VP01'], WORK))
        row['align'] = [round(float(x), 4) for x in p]
        # Depth (distance from the VP01 camera) is not observable from VP01, and objects are not always
        # centred at the origin -> fit one depth shift on the unseen views, keeping the VP01 image fixed
        # (scale follows distance). Translation only: it cannot improve the shape. Strict = no shift.
        d = float(np.linalg.norm(cam1['C']))
        gts = {vp: gt_mask(ob['imgs'][vp], FINAL) for vp in UNSEEN if vp in ob['imgs']}
        def shifted(Vx, ty):
            W = place(Vx, p)
            W = W * (d + ty) / d + np.array([0.0, ty, 0.0])
            return W
        best_ty, best = 0.0, -1
        for ty in sorted(np.linspace(-0.15, 0.15, 31) * d, key=abs):
            sc = np.mean([iou(render(shifted(V, ty), F, ob['cams'][vp], FINAL), g) for vp, g in gts.items()]) if gts else 0
            if sc > best + 1e-6:  # ty = 0 wins ties
                best_ty, best = float(ty), sc
        row['depth_shift_m'] = round(best_ty, 4)
        row['iou'], row['iou_strict'], tiles = {}, {}, []
        for vp in VIEWS:
            if vp not in ob['imgs']:
                continue
            gt = gt_mask(ob['imgs'][vp], FINAL)
            row['iou_strict'][vp] = round(iou(gt, render(shifted(V, 0.0), F, ob['cams'][vp], FINAL)), 4)
            pr = render(shifted(V, best_ty), F, ob['cams'][vp], FINAL)
            row['iou'][vp] = round(iou(gt, pr), 4)
            tiles.append(cv2.putText(overlay(gt, pr), f"{vp} {row['iou'][vp]:.2f}", (10, 40),
                                     cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2))
        un = [row['iou'][v] for v in UNSEEN if v in row['iou']]
        row['unseen_mean'] = round(float(np.mean(un)), 4) if un else None
        un = [row['iou_strict'][v] for v in UNSEEN if v in row['iou_strict']]
        row['unseen_mean_strict'] = round(float(np.mean(un)), 4) if un else None
        row['score_seconds'] = round(time.time() - t0, 1)
        rows.append(row)
        if tiles:
            sheet = np.hstack([cv2.resize(t, (360, 360)) for t in tiles])
            cv2.imencode('.jpg', sheet)[1].tofile(os.path.join(outdir, 'sheets', ob['name'] + '.jpg'))
        print(json.dumps(row), flush=True)
    json.dump(rows, open(os.path.join(outdir, 'q1.json'), 'w'), indent=1)
    md = report(rows)
    types = sorted({g.get('pipeline_type') for g in gen.values() if g.get('pipeline_type')})
    if types:
        md = f"Pipeline: {', '.join(types)} (from gen.json)\n\n" + md
    if skipped:
        md += f"\nNot scored (VP01 camera missing in label.json): {len(skipped)} ({', '.join(skipped)}).\n"
    open(os.path.join(outdir, 'q1.md'), 'w', encoding='utf-8').write(md)
    print(md)


def report(rows):
    ok = [r for r in rows if not r.get('failed')]
    def mean(xs):
        xs = [x for x in xs if x is not None]
        return f'{np.mean(xs):.3f}' if xs else '-'
    L = ['| category | n ok / n | VP01 (input) | VP02 back | VP03 right | VP04 left | VP05 top | unseen mean | unseen mean (strict) | gen s (mean) |',
         '|---|---|---|---|---|---|---|---|---|---|']
    for c in sorted({r['cat'] for r in rows}) + ['all']:
        rs = [r for r in rows if c == 'all' or r['cat'] == c]
        oks = [r for r in rs if not r.get('failed')]
        L.append(f"| {CAT.get(c, c)} | {len(oks)} / {len(rs)} | "
                 + ' | '.join(mean([r['iou'].get(v) for r in oks]) for v in VIEWS)
                 + f" | {mean([r['unseen_mean'] for r in oks])} | {mean([r.get('unseen_mean_strict') for r in oks])}"
                 + f" | {mean([r.get('gen_seconds') for r in oks])} |")
    fails = [r['obj'] for r in rows if r.get('failed')]
    L += ['', f"Failures: {len(fails)} / {len(rows)} ({', '.join(fails) or 'none'}).",
          'Alignment: yaw + scale + shift searched at VP01 only; then one depth shift (VP01 image kept fixed) fitted '
          'on the unseen views because distance is not observable from one view; "strict" = without it. '
          'Targets (reference): VP01 >= 0.85, unseen mean >= 0.6. Per-object values in q1.json, overlays in sheets/ '
          '(green = overlap, red = missed, blue = extra).']
    return '\n'.join(L) + '\n'


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['check', 'generate', 'score'])
    ap.add_argument('subset')
    ap.add_argument('outdir', nargs='?')
    ap.add_argument('--local', action='store_true',
                    help='generate on the home laptop (WSL2, worker/setup_wsl.sh) instead of Colab; default pipeline 512')
    a = ap.parse_args()
    if a.local:  # same defaults as worker/furniture_worker.py; must be set before pipelines are imported
        home = os.path.expanduser('~')
        os.environ.setdefault('TRELLIS_DIR', f'{home}/TRELLIS.2')
        os.environ.setdefault('TRELLIS_MODEL_DIR', f'{home}/trellis2-4b')
        os.environ.setdefault('FURNITURE_PIPELINE', '512')
    if a.cmd == 'check':
        check(a.subset)
        print('control (transposed R):')
        check(a.subset, n=2, flip=True)
    elif a.cmd == 'generate':
        generate(a.subset, a.outdir, local=a.local)
    else:
        score(a.subset, a.outdir)
