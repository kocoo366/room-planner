"""Furniture photo with the 360 camera, driven from the laptop (USB, Insta360 Camera SDK).

One run = front lens only -> take one photo -> download it -> both lenses again (so room 360 shots keep working).
The photo lands in captures/furniture/; pick it in the web app's 가구 등록 tab ("갤러리에서 선택").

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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'captures', 'furniture')
DEFAULT_BIN = r'C:\dev\_ext\insta360-sdk\camera\CameraSDK-2.2.4-20261104_100132-win64\bin'

# Demo menu (CameraSDKDemo 2.2.4): main 1 photo / 3 capture settings / 0 exit;
# capture settings 1 switch lens -> 1 front, 2 rear, 3 all; photo 10 take + download (asks a folder).
LENS_FRONT = ['3', '1', '1', '0']
LENS_ALL = ['3', '1', '3', '0']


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
        print(os.path.join(OUT, f))
    if any(not f.lower().endswith('.jpg') for f in new):
        print('note: not a .jpg -> the web app cannot read it (camera photo format setting)')


if __name__ == '__main__':
    main()
