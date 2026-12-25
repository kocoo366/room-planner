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
sys.path.insert(0, os.path.join(ROOT, 'worker'))  # pipelines.hide_people
STATE_DIR = os.path.join(ROOT, 'captures', '360')
STATE = os.path.join(STATE_DIR, 'imported.json')
GROUP_GAP_MIN = 10
UPLOAD_W = 4096
POLL_S = 3
VIDEO_DIR = os.environ.get('RP_VIDEO_DIR', 'C:/dev/rp-video')  # Syncthing folder "360 영상" (12/25)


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
    """-> (360 photos, .insp count, walk-through videos). Videos: the camera's .insv (12/25), first lens file only
    (_00_; the _10_ twin of two-file cameras travels with it); LRV previews are ignored."""
    jpgs, insp, videos = [], 0, []
    for root, _, files in os.walk(dcim):
        for f in files:
            low = f.lower()
            if low.endswith('.insp'):
                insp += 1
            elif low.endswith(('.jpg', '.jpeg')):
                jpgs.append(os.path.join(root, f))
            elif low.endswith('.insv') and '_10_' not in f:
                videos.append(os.path.join(root, f))
    return jpgs, insp, videos


def send_video(tag, videos, spots, jobs, tripod):
    """Capture with a walk-through video -> RP_VIDEO_DIR/<tag>/ (Syncthing folder "360 영상" -> 집 PC, where
    worker/video_worker.py makes the room mesh). manifest.json is written last: the worker starts only when every
    listed file has arrived with this size."""
    vdir = os.path.join(VIDEO_DIR, tag)
    os.makedirs(vdir, exist_ok=True)
    files = []
    for v in videos:
        files.append(v)
        twin = v.replace('_00_', '_10_')
        if twin != v and os.path.exists(twin):
            files.append(twin)
    sizes = {}
    for p in files + spots:
        name = os.path.basename(p)
        print(f'  -> 집 PC 폴더: {name} ({os.path.getsize(p) / 2**20:.0f} MB)', flush=True)
        shutil.copy2(p, os.path.join(vdir, name))
        sizes[name] = os.path.getsize(p)
    man = {'version': 1, 'tag': tag, 'video': [os.path.basename(v) for v in videos],
           'spots': [os.path.basename(p) for p in spots], 'jobs': jobs, 'sizes': sizes,
           'tripod_height_m': tripod, 'made': dt.datetime.now().isoformat(timespec='seconds')}
    tmp = os.path.join(vdir, 'manifest.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(man, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(vdir, 'manifest.json'))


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


_TOLD = set()  # video-only captures already reported (the watch loop runs every 3 s)


def earlier_capture(state, tag):
    """Tripod photos + their job ids of an earlier import (captures/360/<tag>/), spot order."""
    recs = sorted(((v.get('spot') or 0, k, v.get('job')) for k, v in state.items()
                   if isinstance(v, dict) and v.get('room') == tag and not v.get('video')))
    if not recs or not all(j for _, _, j in recs):
        raise SystemExit(f'--video-with {tag}: no imported tripod photos with jobs under that capture (see captures/360/)')
    return [os.path.join(STATE_DIR, tag, k) for _, k, _ in recs], [j for _, _, j in recs]


def import_once(dcim, sb, tripod, dry, state, shape='auto', per_rect=0, video=True, video_with=None, hide_people=False):
    jpgs, insp, videos = scan(dcim)
    new = [p for p in jpgs if os.path.basename(p) not in state]
    new_v = [p for p in videos if os.path.basename(p) not in state] if video else []
    if insp and not jpgs:
        print(f'  {insp} .insp file(s) only: turn ON in-camera stitching (Settings > Image > In-camera stitching) and shoot again.')
    if not new and not new_v:
        return 0
    items = []
    for p in new:
        if is_equirect(p):
            items.append((shot_time(p), p))
        else:
            print(f'  skip (not a 2:1 360 photo): {p}')
            state[os.path.basename(p)] = {'skipped': 'not equirect'}
    items += [(shot_time(p), p) for p in new_v]
    n = 0
    for group_items in group_rooms(items):
        room = [(t, p) for t, p in group_items if not p.lower().endswith('.insv')]
        vids = [p for t, p in group_items if p.lower().endswith('.insv')]
        tag = group_items[0][0].strftime('%Y%m%d_%H%M')
        if vids and not room and video_with:  # 12/25: video shot later in a room captured before -> its tripod photos
            spots, jobs = earlier_capture(state, video_with)
            print(f'  video {os.path.basename(vids[0])} -> with the tripod photos of {video_with} ({len(spots)} spot(s))')
            if dry:
                print(f'  [dry-run] video -> {os.path.join(VIDEO_DIR, tag)}: {os.path.basename(vids[0])} + {[os.path.basename(p) for p in spots]}')
            else:
                send_video(tag, vids[:1], spots, jobs, tripod)
                for v in vids[:1]:
                    state[os.path.basename(v)] = {'room': video_with, 'video': True, 'jobs': jobs}
                print(f'  video handed to 집 PC (Syncthing folder {VIDEO_DIR}); the room mesh follows there', flush=True)
                n += 1
            continue
        if vids and not room:  # the scale comes from the tripod photos: a video alone cannot make a room
            if tag in _TOLD:
                continue
            _TOLD.add(tag)
            caps = sorted({v['room'] for v in state.values() if isinstance(v, dict) and v.get('room') and not v.get('video')})[-5:]
            print(f'  video only (no tripod photos within {GROUP_GAP_MIN} min). Shot in a room captured before? '
                  f'run again with --video-with <capture>, recent captures: {caps}')
            continue
        if not room:
            continue
        dst_dir = os.path.join(STATE_DIR, tag)
        os.makedirs(dst_dir, exist_ok=True)
        jobs, spot_paths = [], []
        for k, (t, p) in enumerate(room, 1):
            name = os.path.basename(p)
            shutil.copy2(p, os.path.join(dst_dir, name))
            used = p  # the photo that is uploaded / sent to 집 PC
            if hide_people and not dry:  # 12/25: people filled out of a copy; the camera original stays as it is
                from pipelines.hide_people import hide_people as _hide
                im0 = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
                im0, boxes = _hide(im0)
                if boxes:
                    used = os.path.join(dst_dir, os.path.splitext(name)[0] + '_nopeople.jpg')
                    cv2.imencode('.jpg', im0, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tofile(used)
                print(f'  people hidden in {name}: {len(boxes)} box(es)', flush=True)
            spot_paths.append(used)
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
                im = cv2.imdecode(np.fromfile(used, np.uint8), cv2.IMREAD_COLOR)
                if im.shape[1] > UPLOAD_W:
                    im = cv2.resize(im, (UPLOAD_W, UPLOAD_W // 2), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, 90])
                key = f'{uuid.uuid4()}/pano.jpg'
                sb.storage.from_('inputs').upload(key, buf.tobytes(), {'content-type': 'image/jpeg'})
                params = {'capture': 'pano', 'camera_height_m': tripod, 'tripod_height_m': tripod,
                          'room_shape': shape, 'name': label, 'source': 'import_360',
                          'group': group, **({'video': {'tag': tag}} if vids else {})}
                job = sb.table('jobs').insert({'type': 'room_layout', 'params': params,
                                               'input_paths': [f'inputs/{key}']}).execute().data[0]
                rec['job'] = job['id']
                jobs.append(job['id'])
                print(f'  uploaded {label}: {name} -> job {job["id"][:8]}')
            if not dry:
                state[name] = rec
            n += 1
        if vids:
            if len(vids) > 1:
                print(f'  {len(vids)} videos in one capture: the first ({os.path.basename(vids[0])}) is used for the room mesh, the others stay on the camera')
            if dry:
                print(f'  [dry-run] video -> {os.path.join(VIDEO_DIR, tag)}: {os.path.basename(vids[0])}')
            else:
                send_video(tag, vids[:1], spot_paths, jobs, tripod)
                for v in vids:
                    state[os.path.basename(v)] = {'room': tag, 'video': True, 'jobs': jobs}
                print(f'  video handed to 집 PC (Syncthing folder {VIDEO_DIR}); the room mesh follows there', flush=True)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dcim', help='DCIM folder (default: auto-detect a camera drive)')
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--per-rect', type=int, default=0, help='photos per rectangle, shot in order (e.g. 2 for a U room shot as 3 rectangles)')
    ap.add_argument('--shape', choices=['auto', 'rect', 'free'], default='auto',
                    help='auto (12/24) = box or free outline, whichever follows the ceiling line; free = L/U-shaped or open spaces')
    ap.add_argument('--video-with', default=None, help='capture tag (captures/360/<tag>) whose tripod photos go with a video shot later in the same room')
    ap.add_argument('--hide-people', action='store_true', help='fill people out of the photos before upload (worker/pipelines/hide_people.py, ~1 min per photo on CPU)')
    ap.add_argument('--no-video', action='store_true', help='leave the walk-through videos (.insv) on the camera')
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
            n = import_once(d, sb, tripod, a.dry_run, state, a.shape, a.per_rect, video=not a.no_video, video_with=a.video_with, hide_people=a.hide_people)
            if n and not a.dry_run:
                json.dump(state, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                print(f'  {n} photo(s) imported. Results appear in the app (방 편집) in about a minute.', flush=True)
        seen = set(drives)
        if a.once:
            break
        time.sleep(POLL_S)


if __name__ == '__main__':
    sys.exit(main())
