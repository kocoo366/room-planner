"""3DGS option (12/24, P2): our video SfM (recon_360_video.py work dir) -> a plain COLMAP dataset for Brush.

  python scripts/splat_prepare.py --tag ceo            -> C:/dev/rp-data/recon/ceo/splat/{images, sparse/0}

Training on OUR model keeps the splats in the same frame as the room mesh and room plan (plan_from_sfm in
result_global.json), so cropping to the room and comparing depth (method 3) need no alignment. Written as the
classic three binary files (cameras.bin / images.bin / points3D.bin, no COLMAP 4 rig files) with flat image names
(f0/v0001.jpg -> f0_v0001.jpg): the safest input for readers that predate rigs and sub-folders.
Tripod photos are included (sharp, many features); the down face was never written.
"""
import argparse
import os
import shutil
import struct
import sys


MODEL_IDS = {'SIMPLE_PINHOLE': 0, 'PINHOLE': 1}


def read_txt(model_txt):
    cams, imgs, pts = {}, [], []
    for line in open(os.path.join(model_txt, 'cameras.txt'), encoding='utf-8'):
        if line.startswith('#') or not line.strip():
            continue
        p = line.split()
        cams[int(p[0])] = (p[1], int(p[2]), int(p[3]), [float(v) for v in p[4:]])
    lines = [l for l in open(os.path.join(model_txt, 'images.txt'), encoding='utf-8') if not l.startswith('#')]
    for i in range(0, len(lines) - 1, 2):
        p = lines[i].split()
        if len(p) < 10:
            continue
        imgs.append((int(p[0]), [float(v) for v in p[1:8]], int(p[8]), p[9]))
    for line in open(os.path.join(model_txt, 'points3D.txt'), encoding='utf-8'):
        if line.startswith('#') or not line.strip():
            continue
        p = line.split()
        pts.append((int(p[0]), [float(v) for v in p[1:4]], [int(v) for v in p[4:7]], float(p[7])))
    return cams, imgs, pts


def write_bin(out, cams, imgs, pts):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'cameras.bin'), 'wb') as f:
        f.write(struct.pack('<Q', len(cams)))
        for cid, (model, w, h, params) in sorted(cams.items()):
            f.write(struct.pack('<iiQQ', cid, MODEL_IDS[model], w, h))
            f.write(struct.pack(f'<{len(params)}d', *params))
    with open(os.path.join(out, 'images.bin'), 'wb') as f:
        f.write(struct.pack('<Q', len(imgs)))
        for iid, qt, cid, name in imgs:
            f.write(struct.pack('<i7di', iid, *qt, cid))
            f.write(name.encode('utf-8') + b'\x00')
            f.write(struct.pack('<Q', 0))  # no 2D points: Brush needs poses + the initial points only
    with open(os.path.join(out, 'points3D.bin'), 'wb') as f:
        f.write(struct.pack('<Q', len(pts)))
        for pid, xyz, rgb, err in pts:
            f.write(struct.pack('<Q3d3BdQ', pid, *xyz, *rgb, err, 0))  # empty track


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', required=True)
    ap.add_argument('--mapper', default='global', choices=['global', 'incremental'])
    a = ap.parse_args()
    work = os.path.join(os.environ.get('RP_RECON_DIR', 'C:/dev/rp-data/recon'), a.tag)
    sparse = os.path.join(work, 'sparse_global' if a.mapper == 'global' else 'sparse')
    best, best_n = None, -1
    for m in sorted(d for d in os.listdir(sparse) if d.endswith('_txt')):
        n = sum(1 for l in open(os.path.join(sparse, m, 'images.txt'), encoding='utf-8') if not l.startswith('#')) // 2
        if n > best_n:
            best, best_n = os.path.join(sparse, m), n
    if best is None:
        sys.exit(f'no text model in {sparse}: run recon_360_video.py first')
    cams, imgs, pts = read_txt(best)
    out = os.path.join(work, 'splat')
    img_out = os.path.join(out, 'images')
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(img_out)
    flat = []
    for iid, qt, cid, name in imgs:
        src = os.path.join(work, 'images', name if name.lower().endswith('.jpg') else name + '.jpg')
        if not os.path.exists(src):
            continue
        new = name.replace('/', '_')
        new = new if new.lower().endswith('.jpg') else new + '.jpg'
        shutil.copy2(src, os.path.join(img_out, new))
        flat.append((iid, qt, cid, new))
    write_bin(os.path.join(out, 'sparse', '0'), cams, flat, pts)
    print(f'splat dataset: {out}  images {len(flat)}/{len(imgs)}, cameras {len(cams)}, points {len(pts)} (model {best})')


if __name__ == '__main__':
    main()
