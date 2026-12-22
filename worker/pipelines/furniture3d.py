"""furniture3d: 1 photo + dims -> GLB (<= 2 MB), bbox bottom-center at origin, per-axis scaled to dims.

Contract (CLAUDE.md section 3):
  params {"name","category","dims_m":{"w","d","h"},"dims_source"}
  result {"version":1,"glb_path","thumb_path","dims_m","tri_count","gen_seconds", + furniture_id, ...}
Axes: meters, Y-up; w = x, h = y, d = z, front = +z. Rotation only about y.

    from pipelines import furniture3d
    furniture3d.setup(pipe)                 # pipe from trellis_setup.prepare()
    loop.register('furniture3d', furniture3d.handle)
"""
import inspect
import io
import os
import tempfile
import time

import numpy as np
import torch
from PIL import Image

PIPELINE_TYPE = os.environ.get('FURNITURE_PIPELINE', '1024_cascade')  # T02: 512 loses thin parts; fallback on OOM
# 12/22: home laptop (RTX 2060 6 GB, WSL2) runs FURNITURE_PIPELINE=512 (1024_cascade peaks 7.3 GB)
FALLBACK_TYPE = '512'
SEED = 42
MAX_GLB_BYTES = 2 * 1024 * 1024
# (decimation_target faces, texture_size) tried in order until the GLB fits
GLB_STEPS = [(30000, 1024), (20000, 1024), (20000, 512), (10000, 512)]
# Rotation about +y applied to TRELLIS output so the photographed side faces +z.
# Verify with views.png on the first real object; change here (and log in CLAUDE.md) if needed.
FRONT_FIX_DEG = 0.0

_pipe = None


def setup(pipe):
    global _pipe
    _pipe = pipe
    # Current BiRefNet remote code loads in fp16 but TRELLIS feeds fp32 -> dtype mismatch.
    # Run it in fp32 (~1 GB VRAM, fine on T4; T4 fp16 gives no real speedup for one image).
    rembg = getattr(pipe, 'rembg_model', None)
    if rembg is not None and hasattr(rembg, 'model'):
        rembg.model.float()


def _rot_y(deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s, 0], [0, 1, 0, 0], [-s, 0, c, 0], [0, 0, 0, 1]])


def normalize(mesh, dims):
    """Rotate front to +z, then bbox bottom-center -> origin and per-axis scale to dims (w=x, h=y, d=z).
    Returns info dict. If the generated footprint is clearly swapped vs w/d (x<->z), turn 90 deg."""
    info = {}
    if FRONT_FIX_DEG:
        mesh.apply_transform(_rot_y(FRONT_FIX_DEG))
    ext = mesh.bounds[1] - mesh.bounds[0]
    info['raw_extents'] = [round(float(e), 4) for e in ext]
    want = dims['w'] / max(dims['d'], 1e-3)
    have = ext[0] / max(ext[2], 1e-6)
    if (want > 1.5 and have < 1 / 1.2) or (want < 1 / 1.5 and have > 1.2):
        mesh.apply_transform(_rot_y(90))
        info['turned_90'] = True
        ext = mesh.bounds[1] - mesh.bounds[0]
    lo, hi = mesh.bounds
    center = np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2])
    T = np.eye(4)
    T[:3, 3] = -center
    S = np.diag([dims['w'] / ext[0], dims['h'] / ext[1], dims['d'] / ext[2], 1.0])
    info['axis_scale'] = [round(float(x), 4) for x in np.diag(S)[:3]]
    mesh.apply_transform(S @ T)
    return info


def _tri_count(m):
    if hasattr(m, 'faces'):
        return int(len(m.faces))
    return int(sum(len(g.faces) for g in m.geometry.values()))  # trimesh.Scene


def _export_glb(mesh_out, dims):
    import o_voxel
    last = None
    for faces, tex in GLB_STEPS:
        glb = o_voxel.postprocess.to_glb(
            vertices=mesh_out.vertices, faces=mesh_out.faces, attr_volume=mesh_out.attrs, coords=mesh_out.coords,
            attr_layout=mesh_out.layout, voxel_size=mesh_out.voxel_size, aabb=[[-0.5] * 3, [0.5] * 3],
            decimation_target=faces, texture_size=tex, remesh=True, remesh_band=1, remesh_project=0, verbose=False)
        info = normalize(glb, dims)
        data = glb.export(file_type='glb', extension_webp=True)
        last = (data, _tri_count(glb), tex, info, glb)
        if len(data) <= MAX_GLB_BYTES:
            return last
    return last  # smallest attempt even if still > 2 MB (reported in result)


def save_views(mesh, path):
    """Debug: vertex projections from front (+z), right (+x), top (+y) to check FRONT_FIX_DEG."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    v = np.asarray(mesh.vertices) if hasattr(mesh, 'vertices') else np.vstack([g.vertices for g in mesh.dump()])
    fig, ax = plt.subplots(1, 3, figsize=(9, 3))
    for a, (i, j, t) in zip(ax, [(0, 1, 'front (+z): x,y'), (2, 1, 'right (+x): -z,y'), (0, 2, 'top (+y): x,z')]):
        x = -v[:, i] if t.startswith('right') else v[:, i]
        y = v[:, j] if not t.startswith('top') else v[:, j]
        a.scatter(x, y, s=0.1)
        a.set_aspect('equal')
        a.set_title(t)
        if t.startswith('top'):
            a.invert_yaxis()  # +z (front) at the bottom of the plot
    fig.tight_layout()
    fig.savefig(path, dpi=80)
    plt.close(fig)


def _run(img, ptype):
    kw = {'pipeline_type': ptype, 'seed': SEED}
    if 'preprocess_image' in inspect.signature(_pipe.run).parameters:
        kw['preprocess_image'] = False
    return _pipe.run(img, **kw)[0]


def handle(sb, job):
    if _pipe is None:
        raise RuntimeError('TRELLIS.2 pipeline not loaded (run the furniture setup cell)')
    p = job.get('params') or {}
    dims = {k: float(p['dims_m'][k]) for k in ('w', 'd', 'h')}
    if not all(0.05 <= v <= 5 for v in dims.values()):
        raise ValueError(f'dims_m out of range: {dims}')
    src = (job.get('input_paths') or [None])[0]
    if not src or not src.startswith('inputs/'):
        raise ValueError(f'input_paths[0] must be inputs/...: {src}')
    key = src[len('inputs/'):]
    img = Image.open(io.BytesIO(sb.storage.from_('inputs').download(key))).convert('RGB')

    measured = None
    fit_alpha = None  # item mask of the 360 crop -> model fit after generation (furniture_fit)
    if p.get('dims_source') == 'tripod_360' and p.get('pano_view'):
        # 12/22: crop of a tripod 360 photo -> (1) size again from the item's own outline (the user's box is
        # rough), (2) thin parts (power cable) removed from the outline that TRELLIS gets, so not in the 3D either.
        # The BiRefNet wrapper is kept on the CPU between jobs (low VRAM): move it like preprocess_image does.
        rm = getattr(_pipe, 'rembg_model', None)
        try:
            import numpy as np
            from pipelines import furniture_measure
            if hasattr(rm, 'to'):
                rm.to('cuda')
            rg = rm(img.copy()).convert('RGBA')
            alpha = np.array(rg)[..., 3]
            fit_alpha = alpha
            clean = furniture_measure.clean_mask(alpha)
            m, box = furniture_measure.refine(clean, {**p, 'pano_view': {**p['pano_view'], 'size': alpha.shape[1]}})
            measured = {'picker': dims, 'outline': m, 'box': box}
            print(f'  outline box {box} -> {m} (picker {dims})', flush=True)
            if m:
                dims = {k: m[k] for k in ('w', 'd', 'h')}
            if clean is not None:
                img = img.convert('RGBA')
                img.putalpha(Image.fromarray(clean))  # preprocess_image keeps a given alpha (no second bg removal)
        except Exception as e:  # keep the picker's numbers and the normal background removal
            measured = {'picker': dims, 'error': f'{type(e).__name__}: {e}'}
            print(f'  outline measure skipped: {e}', flush=True)
        finally:
            if hasattr(rm, 'cpu') and getattr(_pipe, 'low_vram', False):
                try:
                    rm.cpu()
                except Exception:
                    pass

    t0 = time.time()
    cut = _pipe.preprocess_image(img)  # BiRefNet bg removal + crop (RGBA)
    try:
        ptype = PIPELINE_TYPE
        mesh_out = _run(cut, ptype)
    except torch.cuda.OutOfMemoryError:
        torch.cuda.empty_cache()
        ptype = FALLBACK_TYPE
        mesh_out = _run(cut, ptype)
    gen_seconds = round(time.time() - t0, 1)
    mesh_out.simplify(16777216)
    data, tri_count, tex, info, glb = _export_glb(mesh_out, dims)
    del mesh_out
    torch.cuda.empty_cache()

    if fit_alpha is not None:
        # 12/23: place the model itself in the crop (camera at tripod height, standing on the floor) and take
        # the size that matches the item's outline: works for items standing at an angle (box measure does not).
        try:
            from pipelines import furniture_fit
            mv = glb if hasattr(glb, 'faces') else glb.to_geometry()
            raw = np.asarray(mv.vertices) / np.asarray(info['axis_scale'])  # undo the per-axis stretch
            t1 = time.time()
            fr = furniture_fit.fit(raw, mv.faces, fit_alpha, {**p['pano_view'], 'size': fit_alpha.shape[1]},
                                   float(p['tripod_height_m']), dims)
            measured = {**(measured or {}), 'fit': fr, 'fit_seconds': round(time.time() - t1, 1)}
            if fr and fr['iou'] >= furniture_fit.MIN_IOU and all(0.05 <= fr['dims'][k] <= 5 for k in 'wdh'):
                new = fr['dims']
                glb.apply_transform(np.diag([new['w'] / dims['w'], new['h'] / dims['h'], new['d'] / dims['d'], 1.0]))
                dims = {k: new[k] for k in ('w', 'd', 'h')}
                data = glb.export(file_type='glb', extension_webp=True)
                info['fit_applied'] = True
        except Exception as e:
            measured = {**(measured or {}), 'fit_error': f'{type(e).__name__}: {e}'}
            print(f'  model fit skipped: {e}', flush=True)

    jid = job['id']
    try:  # debug views: /content/out on Colab, temp dir elsewhere (WSL laptop)
        dbg = '/content/out' if os.path.isdir('/content') else os.path.join(tempfile.gettempdir(), 'furniture_out')
        os.makedirs(dbg, exist_ok=True)
        save_views(glb, f'{dbg}/{jid}_views.png')
    except Exception as e:  # debug only
        print('views.png failed:', e)
    out = sb.storage.from_('outputs')
    out.upload(f'{jid}/model.glb', data, {'content-type': 'model/gltf-binary', 'upsert': 'true'})
    th = cut.copy()
    th.thumbnail((256, 256))
    tb = io.BytesIO()
    th.save(tb, format='PNG')
    out.upload(f'{jid}/thumb.png', tb.getvalue(), {'content-type': 'image/png', 'upsert': 'true'})

    glb_path, thumb_path = f'outputs/{jid}/model.glb', f'outputs/{jid}/thumb.png'
    row = sb.table('furniture').insert({
        'job_id': jid, 'name': p.get('name'), 'category': p.get('category', 'other'),
        'dims_m': dims, 'glb_path': glb_path, 'thumb_path': thumb_path,
    }).execute().data[0]
    sb.storage.from_('inputs').remove([key])  # free-tier storage: processed photos are deleted
    print(f'  {ptype} gen {gen_seconds}s, {tri_count} tris, tex {tex}, {len(data) / 2**20:.2f} MB, {info}', flush=True)
    return {
        'version': 1, 'glb_path': glb_path, 'thumb_path': thumb_path, 'dims_m': dims, 'tri_count': tri_count,
        'gen_seconds': gen_seconds, 'furniture_id': row['id'], 'pipeline_type': ptype, 'texture_size': tex,
        'glb_bytes': len(data), 'normalize': info, 'measured': measured,
    }
