"""Import program B "plug in and done" (upgrade plan section 7): 360 camera -> rooms.

Watches for a drive with a DCIM folder (Insta360 X4 Air in USB "file transfer" mode), finds new in-camera-stitched
equirect JPGs, groups them into rooms by capture time (gap > GROUP_GAP_MIN -> new room), copies originals to
captures/360/<YYYYMMDD_HHMM>/, uploads a 4096 px copy to Supabase inputs/ and creates one room_layout job per spot
(capture=pano, tripod_height_m). The local room worker processes them right away.
Already-imported files are remembered (captures/360/imported.json) and never uploaded twice.
.insp files (in-camera stitching OFF) are skipped with a hint.

  .venv\\Scripts\\python.exe scripts\\import_360.py                 # watch (Ctrl+C to stop)
  .venv\\Scripts\\python.exe scripts\\import_360.py --once --dcim E:\\DCIM --dry-run
Settings: worker/.env (SUPABASE_URL, SUPABASE_SERVICE_KEY, optional TRIPOD_HEIGHT_M, default 1.4).
"""
import argparse
import datetime as dt
import json
import os
import shutil
import string
import sys
import time
import uuid

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.path.join(ROOT, 'captures', '360')
STATE = os.path.join(STATE_DIR, 'imported.json')
GROUP_GAP_MIN = 10
UPLOAD_W = 4096
POLL_S = 3


def load_env():
    p = os.path.join(ROOT, 'worker', '.env')
    if os.path.exists(p):
        for line in open(p, encoding='utf-8'):
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def find_dcim():
    """Drives that have a DCIM folder (Windows drive letters; skips C:)."""
    out = []
    for d in string.ascii_uppercase[3:]:
        p = f'{d}:\\DCIM'
        try:
            if os.path.isdir(p):
                out.append(p)
        except OSError:  # "insert a disk" (camera connected but no mode chosen)
            pass
    return out


def scan(dcim):
    jpgs, insp = [], 0
    for root, _, files in os.walk(dcim):
        for f in files:
            low = f.lower()
            if low.endswith('.insp'):
                insp += 1
            elif low.endswith(('.jpg', '.jpeg')):
                jpgs.append(os.path.join(root, f))
    return jpgs, insp


def shot_time(path):
    """EXIF DateTimeOriginal if present, else file mtime."""
    try:
        from PIL import Image
        ex = Image.open(path).getexif()
        v = ex.get_ifd(0x8769).get(36867) or ex.get(306)
        if v:
            return dt.datetime.strptime(str(v).strip(), '%Y:%m:%d %H:%M:%S')
    except Exception:
        pass
    import re
    m = re.search(r'(20\d{6})_(\d{6})', os.path.basename(path))  # Insta360 names: IMG_YYYYMMDD_HHMMSS_...
    if m:
        return dt.datetime.strptime(m.group(1) + m.group(2), '%Y%m%d%H%M%S')
    return dt.datetime.fromtimestamp(os.path.getmtime(path))


def is_equirect(path):
    im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_REDUCED_GRAYSCALE_8)
    return im is not None and abs(im.shape[1] / im.shape[0] - 2) < 0.05


def group_rooms(items):
    """items: [(time, path)] -> list of rooms (lists in time order); new room after a gap."""
    items = sorted(items)
    rooms, last = [], None
    for t, p in items:
        if last is None or (t - last).total_seconds() > GROUP_GAP_MIN * 60:
            rooms.append([])
        rooms[-1].append((t, p))
        last = t
    return rooms


def import_once(dcim, sb, tripod, dry, state, shape='auto', per_rect=0):
    jpgs, insp = scan(dcim)
    new = [p for p in jpgs if os.path.basename(p) not in state]
    if insp and not jpgs:
        print(f'  {insp} .insp file(s) only: turn ON in-camera stitching (Settings > Image > In-camera stitching) and shoot again.')
    if not new:
        return 0
    items = []
    for p in new:
        if is_equirect(p):
            items.append((shot_time(p), p))
        else:
            print(f'  skip (not a 2:1 360 photo): {p}')
            state[os.path.basename(p)] = {'skipped': 'not equirect'}
    n = 0
    for room in group_rooms(items):
        tag = room[0][0].strftime('%Y%m%d_%H%M')
        dst_dir = os.path.join(STATE_DIR, tag)
        os.makedirs(dst_dir, exist_ok=True)
        for k, (t, p) in enumerate(room, 1):
            name = os.path.basename(p)
            shutil.copy2(p, os.path.join(dst_dir, name))
            label = f"360 {t.strftime('%m-%d %H:%M')} 지점{k}/{len(room)}"
            group = {'room': tag, 'spot': k, 'spots': len(room)}
            if per_rect:  # shot rectangle by rectangle, per_rect photos each (U room = 3 rectangles x 2)
                r = (k - 1) // per_rect + 1
                label += f" 사각형{r}"
                group.update(rect=r, per_rect=per_rect)
            rec = {**group, 'time': t.isoformat()}
            if dry:
                print(f'  [dry-run] {label}: {name}')
            else:
                im = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
                if im.shape[1] > UPLOAD_W:
                    im = cv2.resize(im, (UPLOAD_W, UPLOAD_W // 2), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, 90])
                key = f'{uuid.uuid4()}/pano.jpg'
                sb.storage.from_('inputs').upload(key, buf.tobytes(), {'content-type': 'image/jpeg'})
                params = {'capture': 'pano', 'camera_height_m': tripod, 'tripod_height_m': tripod,
                          'room_shape': shape, 'name': label, 'source': 'import_360',
                          'group': group}
                job = sb.table('jobs').insert({'type': 'room_layout', 'params': params,
                                               'input_paths': [f'inputs/{key}']}).execute().data[0]
                rec['job'] = job['id']
                print(f'  uploaded {label}: {name} -> job {job["id"][:8]}')
            if not dry:
                state[name] = rec
            n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dcim', help='DCIM folder (default: auto-detect a camera drive)')
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--per-rect', type=int, default=0, help='photos per rectangle, shot in order (e.g. 2 for a U room shot as 3 rectangles)')
    ap.add_argument('--shape', choices=['auto', 'rect', 'free'], default='auto',
                    help='auto (12/24) = box or free outline, whichever follows the ceiling line; free = L/U-shaped or open spaces')
    ap.add_argument('--tripod', type=float, default=None, help='tripod height m (default TRIPOD_HEIGHT_M or 1.4)')
    a = ap.parse_args()
    load_env()
    tripod = a.tripod or float(os.environ.get('TRIPOD_HEIGHT_M', 1.4))
    sb = None
    if not a.dry_run:
        from supabase import create_client
        sb = create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_KEY'])
    os.makedirs(STATE_DIR, exist_ok=True)
    state = json.load(open(STATE, encoding='utf-8')) if os.path.exists(STATE) else {}
    print(f'import_360: tripod {tripod} m; watching for a camera drive with DCIM (USB "file transfer"). Ctrl+C to stop.', flush=True)
    seen = set()
    while True:
        drives = [a.dcim] if a.dcim else find_dcim()
        for d in drives:
            if d not in seen:
                print(f'camera found: {d}', flush=True)
            n = import_once(d, sb, tripod, a.dry_run, state, a.shape, a.per_rect)
            if n and not a.dry_run:
                json.dump(state, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                print(f'  {n} photo(s) imported. Results appear in the app (방 편집) in about a minute.', flush=True)
        seen = set(drives)
        if a.once:
            break
        time.sleep(POLL_S)


if __name__ == '__main__':
    sys.exit(main())
