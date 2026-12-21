"""HorizonNet (MIT, sunset1995/HorizonNet, pretrained mp3d) layout inference on an equirect pano.

We import only model.py + misc/post_proc.py from the repo (inference.py pulls scipy.ndimage.filters,
removed in new SciPy) and re-implement its small inference() here (no test-time augmentation).
    setup(repo_dir=None)  # Colab: clones repo at pinned commit + downloads ckpt from HF
    cor_id, z0, z1 = infer(pano_bgr)
cor_id: (2N, 2) normalized (u, v), pairs per wall-wall corner: [ceiling, floor]. Corners sorted by u.
z0 = camera-to-ceiling (fixed 50), z1 = camera-to-floor (negative), same arbitrary unit.
"""
import os
import subprocess
import sys
import types

import cv2
import numpy as np

REPO_URL = 'https://github.com/sunset1995/HorizonNet.git'
REPO_COMMIT = '43b7fdea131e306f781a57b5476dd37390040fa5'  # tested at T03
HF_REPO = 'sunset1995/HorizonNet'
CKPT = 'resnet50_rnn__mp3d.pth'
COLAB_DIR = '/content/HorizonNet'

_net = None
_device = None
_post_proc = None


def _distutils_shim():
    # model.py does `from distutils.version import LooseVersion` (distutils removed in Py 3.12)
    try:
        import distutils.version  # noqa: F401
    except ImportError:
        mod = types.ModuleType('distutils.version')

        class LooseVersion:  # only the two comparisons model.py uses
            def __init__(self, v):
                self.v = tuple(int(x) for x in str(v).split('+')[0].split('.')[:3] if x.isdigit())

            def __ge__(self, o):
                return self.v >= o.v

            def __lt__(self, o):
                return self.v < o.v

        mod.LooseVersion = LooseVersion
        pkg = types.ModuleType('distutils')
        pkg.version = mod
        sys.modules['distutils'] = pkg
        sys.modules['distutils.version'] = mod


def setup(repo_dir=None, ckpt_path=None):
    """Load the net once. repo_dir None -> clone to /content (Colab)."""
    global _net, _device, _post_proc
    if _net is not None:
        return
    import torch
    if repo_dir is None:
        repo_dir = COLAB_DIR
        if not os.path.isdir(repo_dir):
            subprocess.run(['git', 'clone', '-q', REPO_URL, repo_dir], check=True)
            subprocess.run(['git', '-C', repo_dir, 'checkout', '-q', REPO_COMMIT], check=True)
    if ckpt_path is None:
        ckpt_path = os.path.join(repo_dir, 'ckpt', CKPT)
        if not os.path.isfile(ckpt_path):
            from huggingface_hub import hf_hub_download
            ckpt_path = hf_hub_download(HF_REPO, CKPT, local_dir=os.path.join(repo_dir, 'ckpt'))
    _distutils_shim()
    if repo_dir not in sys.path:
        sys.path.insert(0, repo_dir)
    from model import HorizonNet
    from misc import post_proc
    _post_proc = post_proc
    sd = torch.load(ckpt_path, map_location='cpu', weights_only=True)
    net = HorizonNet(**sd['kwargs'])
    net.load_state_dict(sd['state_dict'])
    _device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    _net = net.to(_device).eval()
    print(f'HorizonNet ready on {_device}', flush=True)


def _find_n_peaks(signal, r, min_v, n):
    from scipy.ndimage import maximum_filter
    max_v = maximum_filter(signal, size=r, mode='wrap')
    pk = np.where(max_v == signal)[0]
    pk = pk[signal[pk] > min_v]
    if n is not None:
        pk = pk[np.argsort(-signal[pk])[:n]]
        pk = np.sort(pk)
    return pk


def _run(rgb1024):
    import torch
    x = torch.from_numpy(rgb1024.transpose(2, 0, 1).astype(np.float32) / 255)[None]
    with torch.no_grad():
        y_bon, y_cor = _net(x.to(_device))
    return y_bon.cpu().numpy()[0], torch.sigmoid(y_cor).cpu().numpy()[0, 0]


def manhattan_angle(y_bon_ceil_rad):
    """Dominant wall direction (rad, mod 90 deg) from the ceiling boundary (network output, rad per column).
    Boundary -> points on the ceiling plane (x = c sin u, y = -c cos u as post_proc), angles of short segments,
    circular mean of 4*angle weighted by segment length."""
    W = len(y_bon_ceil_rad)
    u = ((np.arange(W) + 0.5) / W - 0.5) * 2 * np.pi
    v = np.clip(-y_bon_ceil_rad, 0.05, None)  # elevation of the ceiling boundary (> 0)
    c = 1 / np.tan(v)
    x, y = c * np.sin(u), -c * np.cos(u)
    k = 6
    dx, dy = np.roll(x, -k) - x, np.roll(y, -k) - y
    a = np.arctan2(dy, dx)
    w = np.hypot(dx, dy)
    w = np.where(w < np.percentile(w, 90), w, 0)  # drop jumps across corners / occlusions
    return float(np.arctan2((w * np.sin(4 * a)).sum(), (w * np.cos(4 * a)).sum()) / 4)


def infer(pano_bgr, force_cuboid=True, return_boundary=False):
    """Returns (cor_id, z0, z1, kind, align). kind = 'cuboid' | 'general'.
    HorizonNet's post-processing assumes Manhattan-aligned panos (walls along x/y, cf. its preprocess.py);
    our panos start at the first shot -> rotate (roll) the pano so walls align, infer, and return corners in
    the ORIGINAL pano frame plus align = rotation (rad) that makes the plan axis-aligned (u += align)."""
    from shapely.geometry import Polygon
    pp = _post_proc
    H, W = 512, 1024
    rgb = cv2.cvtColor(cv2.resize(pano_bgr, (W, H), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
    y_bon, _ = _run(rgb)
    ceil_lat = -y_bon[0].copy()  # ceiling-wall boundary, rad above the horizon, per column of the original pano
    theta = manhattan_angle(y_bon[0])
    shift = int(round(-theta / (2 * np.pi) * W))  # np.roll by +k moves content to u + k*2pi/W
    y_bon, y_cor = _run(np.roll(rgb, shift, axis=1))
    y_bon = (y_bon / np.pi + 0.5) * H - 0.5
    y_bon[0] = np.clip(y_bon[0], 1, H / 2 - 1)
    y_bon[1] = np.clip(y_bon[1], H / 2 + 1, H - 2)
    z0 = 50
    _, z1 = pp.np_refine_by_fix_z(*y_bon, z0)
    r = int(round(W * 0.05 / 2))
    kind = 'cuboid' if force_cuboid else 'general'
    xs = _find_n_peaks(y_cor, r, 0 if force_cuboid else 0.05, 4 if force_cuboid else None)
    tol = abs(0.16 * z1 / 1.6)
    cor, xy_cor = pp.gen_ww(xs, y_bon[0], z0, tol=tol, force_cuboid=force_cuboid)
    if not force_cuboid:
        xy2d = np.zeros((len(xy_cor), 2), np.float32)
        for i in range(len(xy_cor)):
            xy2d[i, xy_cor[i]['type']] = xy_cor[i]['val']
            xy2d[i, xy_cor[i - 1]['type']] = xy_cor[i - 1]['val']
        if len(xy2d) < 3 or not Polygon(xy2d).is_valid:
            kind = 'cuboid'
            xs = _find_n_peaks(y_cor, r, 0, 4)
            cor, _ = pp.gen_ww(xs, y_bon[0], z0, tol=tol, force_cuboid=True)
    cor = np.hstack([cor, pp.infer_coory(cor[:, 1], z1 - z0, z0)[:, None]])
    cor_id = np.zeros((len(cor) * 2, 2), np.float32)
    for j in range(len(cor)):
        cor_id[j * 2] = cor[j, 0], cor[j, 1]
        cor_id[j * 2 + 1] = cor[j, 0], cor[j, 2]
    cor_id[:, 0] /= W
    cor_id[:, 1] /= H
    cor_id[:, 0] = (cor_id[:, 0] - shift / W) % 1.0  # back to the original pano frame
    out = (cor_id, float(z0), float(z1), kind, shift / W * 2 * np.pi)
    return out + (ceil_lat,) if return_boundary else out
