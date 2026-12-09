"""Cache compiled TRELLIS.2 CUDA extensions on Google Drive (Colab).

Building nvdiffrast / nvdiffrec / CuMesh / FlexGEMM / o-voxel takes ~32 min per Colab
session. save() tars the installed files of those packages; restore() extracts them back,
but only if Python + torch versions match (otherwise the .so files would not load →
rebuild with the install cell).

    import colab_ext_cache as c
    c.save('/content/drive/MyDrive/room-planner/trellis_ext.tar.gz')
    ok = c.restore('/content/drive/MyDrive/room-planner/trellis_ext.tar.gz')
"""
import importlib.metadata as md
import json
import os
import sys
import tarfile

MODULES = ['nvdiffrast', 'nvdiffrec_render', 'cumesh', 'flex_gemm', 'o_voxel']
ROOT = os.path.abspath(os.sep)


def _env():
    import torch
    return {'python': sys.version.split()[0], 'torch': torch.__version__}


def _files(modules):
    pd = md.packages_distributions()
    names = sorted({d for m in modules for d in pd.get(m, [])})
    missing = [m for m in modules if m not in pd]
    if missing:
        raise RuntimeError(f'not installed: {missing}')
    files = []
    for n in names:
        for f in md.distribution(n).files or []:
            p = os.path.abspath(str(md.distribution(n).locate_file(f)))
            if os.path.isfile(p):
                files.append(p)
    return names, files


def save(path, modules=MODULES):
    names, files = _files(modules)
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with tarfile.open(path, 'w:gz') as t:
        for p in files:
            t.add(p, arcname=os.path.relpath(p, ROOT))
    meta = {**_env(), 'dists': names, 'n_files': len(files)}
    with open(path + '.json', 'w') as f:
        json.dump(meta, f)
    print(f'saved {len(files)} files of {names} → {path} ({os.path.getsize(path) / 2**20:.0f} MB)')
    return meta


def restore(path):
    if not (os.path.exists(path) and os.path.exists(path + '.json')):
        print('no cache at', path)
        return False
    meta = json.load(open(path + '.json'))
    env = _env()
    if (meta['python'], meta['torch']) != (env['python'], env['torch']):
        print(f"cache built for {meta['python']}/{meta['torch']}, runtime is {env['python']}/{env['torch']} → rebuild needed")
        return False
    with tarfile.open(path) as t:
        t.extractall(ROOT, filter='fully_trusted')   # our own archive
    importlib_invalidate()
    print(f"restored {meta['n_files']} files of {meta['dists']}")
    return True


def importlib_invalidate():
    import importlib
    importlib.invalidate_caches()
