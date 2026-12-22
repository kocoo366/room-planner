"""TRELLIS.2 setup on Colab T4 (from the T02 spike; decisions in CLAUDE.md section 9).

    from pipelines import trellis_setup
    pipe = trellis_setup.prepare(hf_token)   # ~3-5 min with Drive cache, ~35 min without

Steps: clone TRELLIS.2 -> restore compiled CUDA extensions from Drive (or build + save)
-> download TRELLIS.2-4B, patch config (BiRefNet MIT, fp16) -> T4 shims -> lazy pipeline.
"""
import glob
import json
import os
import subprocess
import sys
import time

TRELLIS_DIR = os.environ.get('TRELLIS_DIR', '/content/TRELLIS.2')
MODEL_DIR = os.environ.get('TRELLIS_MODEL_DIR', '/content/trellis2-4b')
CACHE = '/content/drive/MyDrive/room-planner/trellis_ext.tar.gz'
WORKER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY_DEPS = ('imageio imageio-ffmpeg tqdm easydict opencv-python-headless trimesh "transformers>=4.56" kornia timm zstandard plyfile '
           'git+https://github.com/EasternJournalist/utils3d.git@9a4eb15e4021b67b12c460c7057d642626897ec8')
DTYPE = 'float16'  # T4 has no bf16


def _sh(cmd):
    subprocess.run(cmd, shell=True, check=True)


def restore_or_build():
    from google.colab import drive
    drive.mount('/content/drive')
    if not os.path.isdir(TRELLIS_DIR):
        _sh(f'git clone -q --recursive https://github.com/microsoft/TRELLIS.2.git {TRELLIS_DIR}')
    sys.path.insert(0, WORKER_DIR)
    import colab_ext_cache
    t0 = time.time()
    if colab_ext_cache.restore(CACHE):
        _sh(f'pip install -q {PY_DEPS}')
        print(f'extensions restored from Drive ({time.time() - t0:.0f}s)')
    else:
        print('no matching cache (Python/torch changed?) -> building extensions, ~30 min...', flush=True)
        _sh(f'bash {WORKER_DIR}/trellis_install.sh')
        _sh('pip install -q plyfile')
        colab_ext_cache.save(CACHE)
        print(f'built + saved to Drive ({time.time() - t0:.0f}s)')


def download_model(hf_token):
    from huggingface_hub import HfApi, login, snapshot_download
    if hf_token:  # else: token cached by `hf auth login` (WSL laptop)
        login(token=hf_token, add_to_git_credential=False)
    HfApi().auth_check('facebook/dinov3-vitl16-pretrain-lvd1689m')  # gated: raises if not approved
    snapshot_download('microsoft/TRELLIS.2-4B', local_dir=MODEL_DIR)
    cfg_path = f'{MODEL_DIR}/pipeline.json'
    cfg = json.load(open(cfg_path))
    cfg['args']['rembg_model']['args']['model_name'] = 'ZhengPeng7/BiRefNet'  # MIT, not RMBG-2.0
    json.dump(cfg, open(cfg_path, 'w'), indent=2)
    for p in glob.glob(f'{MODEL_DIR}/ckpts/*.json'):
        c = json.load(open(p))
        if c.get('args', {}).get('dtype') in ('bfloat16', 'float16', 'float32'):
            c['args']['dtype'] = DTYPE
            json.dump(c, open(p, 'w'), indent=2)


def load_pipeline():
    os.environ['ATTN_BACKEND'] = 'sdpa'
    os.environ['SPARSE_ATTN_BACKEND'] = 'xformers'  # routed to attn_shim (torch SDPA)
    os.environ['PYTORCH_CUDA_ALLOC_CONF'] = 'expandable_segments:True'
    os.environ['OPENCV_IO_ENABLE_OPENEXR'] = '1'
    for p in (TRELLIS_DIR, WORKER_DIR):
        if p not in sys.path:
            sys.path.insert(0, p)
    from pipelines import attn_shim, trellis_compat
    attn_shim.install()
    trellis_compat.apply()
    pipe = trellis_compat.load_pipeline_lazy(MODEL_DIR)
    pipe.cuda()
    return pipe


def prepare(hf_token, local=False):
    """local=True: extensions already built by worker/setup_wsl.sh (no Colab Drive cache)."""
    t0 = time.time()
    if not local:
        restore_or_build()
    download_model(hf_token)
    pipe = load_pipeline()
    print(f'TRELLIS.2 ready in {time.time() - t0:.0f}s', flush=True)
    return pipe
