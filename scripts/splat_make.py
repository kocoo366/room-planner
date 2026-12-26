"""3DGS option in one run (12/26, user: a [3DGS 만들기] button instead of hand commands): the four steps of
worker/README "3DGS by hand" for a room whose mesh came from the video flow (room.mesh.tag = the recon work dir).

  python scripts/splat_make.py --tag v_20261224_1125 --layout-room <room id>

1. splat_prepare.py: our SfM -> <work>/splat (classic COLMAP dataset, same frame as the room mesh)
2. Brush (OOOSplat brush_app.exe, BRUSH_EXE): 15k steps, 768 px, max 1.5 M splats (~30 MB SPZ, under the 50 MB
   bucket limit), units per metre from the SfM scale -> <work>/splat_exports/export_15000.ply
3. splat_crop.py with margins of 100 m = the matrix SfM -> room plan only (12/24: cropping darkens and blurs 3DGS)
4. splat-transform -> <work>/splat.spz (Spark shows SOG blurred), splat_upload.py --spz -> room.splat
Each step prints a line starting with 'splat step' (video_worker shows it on the web). Run it under laptop_busy.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BRUSH = os.environ.get('BRUSH_EXE', r'C:\Program Files\OOOSplat\engines\brush\brush_app.exe')
ITERS = 15000


def run(cmd, **kw):
    print('  $', ' '.join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], **kw)
    if r.returncode != 0:
        sys.exit(f'step failed (exit {r.returncode}): {os.path.basename(str(cmd[0]))}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', required=True)
    ap.add_argument('--layout-room', required=True)
    a = ap.parse_args()
    work = os.path.join(os.environ.get('RP_RECON_DIR', 'C:/dev/rp-data/recon'), a.tag)
    res_path = os.path.join(work, 'result_global.json')
    if not os.path.exists(res_path):
        sys.exit(f'missing {res_path}: this room has no video processing on this PC')
    if not os.path.exists(BRUSH):
        sys.exit(f'missing Brush: {BRUSH} (OOOSplat install, or set BRUSH_EXE)')
    st = shutil.which('splat-transform')
    tf = [st] if st else [shutil.which('npx') or 'npx', '-y', '@playcanvas/splat-transform']
    py = sys.executable
    t0 = time.time()

    print('splat step 1/4: prepare', flush=True)
    run([py, os.path.join(HERE, 'splat_prepare.py'), '--tag', a.tag])

    print('splat step 2/4: train', flush=True)
    scale = json.load(open(res_path, encoding='utf-8'))['scale_m_per_unit']
    exports = os.path.join(work, 'splat_exports')
    ply = os.path.join(exports, f'export_{ITERS}.ply')
    if os.path.exists(ply):
        os.remove(ply)
    # export path is relative to the dataset's parent (= work)
    run([BRUSH, os.path.join(work, 'splat'), '--total-train-iters', ITERS, '--max-resolution', 768,
         '--max-splats', 1500000, '--units-per-meter', round(1 / scale, 4), '--export-every', ITERS,
         '--export-path', 'splat_exports'], cwd=work)
    if not os.path.exists(ply):
        sys.exit(f'Brush finished without {ply}')

    print('splat step 3/4: place', flush=True)
    run([py, os.path.join(HERE, 'splat_crop.py'), '--tag', a.tag, '--ply', ply, '--layout-room', a.layout_room,
         '--margin', 100, '--margin-up', 100, '--margin-down', 100])

    print('splat step 4/4: upload', flush=True)
    spz = os.path.join(work, 'splat.spz')
    if os.path.exists(spz):
        os.remove(spz)
    run([*tf, '-w', os.path.join(work, 'splat_crop.ply'), spz])
    run([py, os.path.join(HERE, 'splat_upload.py'), '--tag', a.tag, '--layout-room', a.layout_room, '--spz'])
    print(f'splat done in {time.time() - t0:.0f} s', flush=True)


if __name__ == '__main__':
    main()
