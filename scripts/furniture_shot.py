"""Furniture photo with the 360 camera, driven from the laptop (USB, Insta360 Camera SDK).

One run = front lens only -> take one photo -> download it -> both lenses again (so room 360 shots keep working).
The photo lands in captures/furniture/ (original + <name>_flat.jpg, the fisheye flattened); pick the _flat.jpg in the web app's 가구 등록 tab ("갤러리에서 선택").

The SDK stays outside this public repo (CLAUDE.md section 9 D4). This script drives the SDK's own prebuilt
CameraSDKDemo.exe through its text menu (the demo reads its menu choices from stdin, pipe-friendly), so no
C++ build is needed. Path: env INSTA360_SDK_BIN or the default below.

Camera setup (once per connection): plug in by USB, choose "Android" on the camera's USB mode prompt
(not "file transfer"); Windows must allow libusb to open it (see worker/README.md, 360 camera control).

  .venv\\Scripts\\python.exe scripts\\furniture_shot.py            # shoot one furniture photo
  .venv\\Scripts\\python.exe scripts\\furniture_shot.py --probe    # only check that the camera opens
"""
import argparse
import os
import subprocess
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'captures', 'furniture')
DEFAULT_BIN = r'C:\dev\_ext\insta360-sdk\camera\CameraSDK-2.2.4-20261104_100132-win64\bin'

# Demo menu (CameraSDKDemo 2.2.4): main 1 photo / 3 capture settings / 0 exit;
# capture settings 1 switch lens -> 1 front, 2 rear, 3 all; photo 10 take + download (asks a folder).
LENS_FRONT = ['3', '1', '1', '0']
LENS_ALL = ['3', '1', '3', '0']

# Single-lens photos come back as a round fisheye (3840x3840 JPEG named .insp; the camera's LINEAR setting is
# not applied to SDK shots). Model: equidistant, image circle edge = 100 deg off axis (checked on a test shot:
# columns and blind edges straight). Output: centre crop as a normal perspective photo.
LENS_HALF_DEG = 100
OUT_HFOV_DEG = 90
OUT_PX = 2000


def flatten(src, dst):
    im = cv2.imdecode(np.fromfile(src, np.uint8), cv2.IMREAD_COLOR)
    if im is None or im.shape[0] != im.shape[1]:
        return False
    n = im.shape[0]
    c = (n - 1) / 2
    f = (n / 2) / np.radians(LENS_HALF_DEG)
    fo = (OUT_PX / 2) / np.tan(np.radians(OUT_HFOV_DEG / 2))
    u, v = np.meshgrid(np.arange(OUT_PX) - OUT_PX / 2 + .5, np.arange(OUT_PX) - OUT_PX / 2 + .5)
    r = np.hypot(u, v)
    k = np.where(r > 0, f * np.arctan2(r, fo) / np.maximum(r, 1e-9), 0)
    out = cv2.remap(im, (c + u * k).astype(np.float32), (c + v * k).astype(np.float32), cv2.INTER_LINEAR)
    ok, buf = cv2.imencode('.jpg', out, [cv2.IMWRITE_JPEG_QUALITY, 92])  # imencode: path may be non-ASCII
    if ok:
        open(dst, 'wb').write(buf.tobytes())
    return ok


def run_demo(bin_dir, lines, timeout=120):
    exe = os.path.join(bin_dir, 'CameraSDKDemo.exe')
    if not os.path.exists(exe):
        sys.exit(f'CameraSDKDemo.exe not found in {bin_dir} (set INSTA360_SDK_BIN)')
    p = subprocess.run([exe, '--en'], cwd=bin_dir, input='\n'.join(lines) + '\n', capture_output=True,
                       text=True, encoding='utf-8', errors='replace', timeout=timeout)
    return p.stdout + p.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--probe', action='store_true', help='only open the camera and exit')
    ap.add_argument('--rear', action='store_true', help='use the rear lens instead of the front one')
    a = ap.parse_args()
    bin_dir = os.environ.get('INSTA360_SDK_BIN', DEFAULT_BIN)

    if a.probe:
        out = run_demo(bin_dir, ['0'], timeout=40)
        print(out[-1500:])
        sys.exit(0 if 'Succeed to open camera' in out else 1)

    os.makedirs(OUT, exist_ok=True)
    before = set(os.listdir(OUT))
    lens = ['3', '1', '2', '0'] if a.rear else LENS_FRONT
    out = run_demo(bin_dir, lens + ['1', '10', OUT.replace('\\', '/'), '0'] + LENS_ALL + ['0'])
    log = os.path.join(OUT, 'last_run.log')
    open(log, 'w', encoding='utf-8').write(out)

    if 'no device found' in out or 'failed to open camera' in out:
        sys.exit('camera not opened: USB mode must be "Android" (not file transfer); details in ' + log)
    if 'select mode first' in out:
        sys.exit('camera is not in photo mode: switch it to photo on the camera once, then retry')
    new = sorted(set(os.listdir(OUT)) - before - {'last_run.log'})
    if not new:
        sys.exit('no photo downloaded; see ' + log)
    for f in new:
        src = os.path.join(OUT, f)
        dst = os.path.splitext(src)[0] + '_flat.jpg'
        if flatten(src, dst):
            print('furniture photo:', dst)
        else:
            print('downloaded (not a single-lens fisheye, left as is):', src)


if __name__ == '__main__':
    main()
