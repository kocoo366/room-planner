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


def infer(pano_bgr, force_cuboid=True):
    """Returns (cor_id, z0, z1, kind). kind = 'cuboid' | 'general'."""
    import torch
    from shapely.geometry import Polygon
    pp = _post_proc
    rgb = cv2.cvtColor(cv2.resize(pano_bgr, (1024, 512), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
    x = torch.from_numpy(rgb.transpose(2, 0, 1).astype(np.float32) / 255)[None]
    H, W = 512, 1024
    with torch.no_grad():
        y_bon, y_cor = _net(x.to(_device))
    y_bon = y_bon.cpu().numpy()[0]
    y_cor = torch.sigmoid(y_cor).cpu().numpy()[0, 0]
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
    return cor_id, float(z0), float(z1), kind
