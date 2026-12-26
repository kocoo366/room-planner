"""Video worker (집 PC, 12/25): walk-through 360 videos that arrive by Syncthing -> room mesh, no hand steps.

사무실 PC: scripts/import_360.py copies each capture's camera file (.insv) + its tripod photos into the shared folder
RP_VIDEO_DIR/<tag>/ (default C:/dev/rp-video, Syncthing folder "360 영상") and writes manifest.json last:
  {"version":1, "tag":"20261225_1030", "video":["VID_..._00_031.insv"], "spots":["IMG_..._032.jpg", ...],
   "jobs":["<room_layout job id per spot>", ...], "sizes":{"<file>": bytes}, "tripod_height_m":1.4}
12/26: the web import sends the same files straight from the browser (worker/transfer.py, WebRTC, PC to PC; a thread
here answers those requests), Syncthing stays as the fallback.
This worker (집 PC, GPU) watches that folder:
  1. waits until every file is complete (sizes match, no Syncthing temp file) and every spot job is done (-> room ids)
  2. scripts/recon_360_video.py --insv (MediaSDK frames -> COLMAP global -> spot poses -> depth + TSDF mesh),
     under scripts/laptop_busy.py (room/furniture workers pause meanwhile: one GPU)
  3. one spot: split + upload right away (outputs/<room>/mesh.glb, room.mesh)
     several spots: poses published (the merge screen places the spots from them); after the user saves the merge,
     the merged room gets the mesh (split + upload with --layout-room)
  4. done: the video files leave the shared folder (also on 사무실 PC; the camera SD card keeps the originals)
  hide_people (import_360 --hide-people, 12/25): first the people + their shadows are filled out of the spot photos
  here on the GPU (<work>/spots/), and photos listed under "upload" are uploaded from here with their room_layout
  jobs; a capture without a video ends there
Progress for the web: room.video {tag, status sent|processing|merge|done|error, stage, updated, error?} in every spot
room (and the merged room). State per capture: RP_RECON_DIR/v_<tag>/video_state.json (errors are retried once
when the worker starts). MP4 fallback: run recon_360_video.py --video by hand (worker/README).

  .venv\\Scripts\\python.exe worker\\video_worker.py          (Ctrl+C to stop; scripts/start_workers.ps1 starts it)
Needs: RECON_ENABLED=1 is set here, COLMAP/FFmpeg (worker/setup_recon.ps1), MediaSDK in C:/dev/_ext/insta360-sdk.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

POLL_S = 20
STAGES = [  # recon_360_video.py output line prefix -> what the web shows
    ('COLMAP GPU', '영상에서 장면 뽑는 중'),
    ('frames:', '사진 조각으로 나누는 중'),
    ('COLMAP:', '카메라 위치 찾는 중 (가장 오래 걸려요)'),
    ('models:', '지점 위치 맞추는 중'),
    ('mesh ', '방 3D 메시 만드는 중'),
    ('published', '지점 위치 저장'),
    ('furniture painted', '사진에서 가구 지우는 중'),
    ('empty panos', '빈 방 만드는 중'),
    ('split', '메시 올리는 중'),
    ('uploaded', '마무리 중'),
]


def load_env(path):
    if os.path.exists(path):
        for line in open(path, encoding='utf-8'):
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


class Capture:
    def __init__(self, folder):
        self.folder = folder
        with open(manifest_path(folder), encoding='utf-8') as fh:
            self.m = json.load(fh)
        self.tag = self.m['tag']
        self.recon_tag = f'v_{self.tag}'
        self.work = os.path.join(os.environ.get('RP_RECON_DIR', 'C:/dev/rp-data/recon'), self.recon_tag)
        self.state_path = os.path.join(self.work, 'video_state.json')

    def state(self):
        if os.path.exists(self.state_path):
            with open(self.state_path, encoding='utf-8') as fh:
                return json.load(fh)
        return {}

    def save(self, **kw):
        os.makedirs(self.work, exist_ok=True)
        st = {**self.state(), **kw, 'updated': now()}
        with open(self.state_path, 'w', encoding='utf-8') as fh:
            json.dump(st, fh, ensure_ascii=False, indent=1)
        return st

    def files_ready(self):
        names = os.listdir(self.folder)
        if any('.syncthing.' in n or n.endswith('.tmp') or n.endswith('.part') for n in names):
            return False
        for f in self.m['video'] + self.m['spots']:
            p = os.path.join(self.folder, f)
            want = (self.m.get('sizes') or {}).get(f)
            if not os.path.exists(p) or (want is not None and os.path.getsize(p) != want):
                return False
        return True


def room_ids(sb, cap):
    """Spot job ids -> room ids. None = still waiting; raises if a spot failed."""
    rows = sb.table('jobs').select('id,status,result,error').in_('id', cap.m['jobs']).execute().data or []
    by = {r['id']: r for r in rows}
    out = []
    for j in cap.m['jobs']:
        r = by.get(j)
        if r is None:
            raise RuntimeError(f'spot job {j[:8]} not found')
        if r['status'] == 'error':
            raise RuntimeError(f'spot job {j[:8]} failed: {(r.get("error") or "")[:200]}')
        if r['status'] != 'done':
            return None
        out.append((r.get('result') or {})['room_id'])
    return out


def set_video(sb, ids, **kw):
    """room.video on each room (contract addition 12/25). Never fails the worker."""
    for rid in ids:
        try:
            row = sb.table('rooms').select('room').eq('id', rid).single().execute().data
            room = row['room']
            v = {**(room.get('video') or {}), **kw, 'updated': now()}
            if v.get('status') != 'error':
                v.pop('error', None)
            sb.table('rooms').update({'room': {**room, 'video': v}}).eq('id', rid).execute()
        except Exception as e:
            print(f'  room.video {rid[:8]}: {type(e).__name__}: {str(e)[:160]}', flush=True)


def ref_room(cap, ids):
    """Room of the recon reference spot (the merged room must contain it: the mesh is placed through its pose)."""
    p = os.path.join(cap.work, 'result_global.json')
    try:
        with open(p, encoding='utf-8') as fh:
            res = json.load(fh)
        return res['spots'][res['reference_spot']]['room_id']
    except Exception:
        return ids[0]


def merged_room(sb, ref_id):
    """Newest saved merge that contains the reference spot's room; deleted rooms skipped."""
    rows = sb.table('rooms').select('id,room,created_at').order('created_at', desc=True).limit(200).execute().data or []
    for r in rows:
        room = r['room'] or {}
        if room.get('deleted'):
            continue
        mf = room.get('merged_from')
        if isinstance(mf, list) and ref_id in {x.get('room_id') for x in mf}:
            return r['id']
    return None


def spot_paths(cap):
    """Spot photos for recon: the people-filled copies made here (hide_people) or the sent files."""
    if cap.m.get('hide_people'):
        return [os.path.join(cap.work, 'spots', f) for f in cap.m['spots']]
    return [os.path.join(cap.folder, f) for f in cap.m['spots']]


def prepare_spots(sb, cap):
    """12/25 (user: on 집 PC's GPU, not 1-2 min per photo on the office CPU): people + their shadows filled out of
    every spot photo -> <work>/spots/<same name> (the shared folder copy is the original and leaves with it), then
    photos not uploaded yet (manifest 'upload') go to inputs/ with their room_layout jobs. Done once per manifest;
    -> the job ids (manifest 'jobs' when nothing was to upload)."""
    st = cap.state()
    if st.get('prepared') == cap.m.get('made'):
        return st.get('jobs') or cap.m['jobs']
    import cv2
    import numpy as np
    from pipelines.hide_people import hide_people
    out = os.path.join(cap.work, 'spots')
    os.makedirs(out, exist_ok=True)
    for f in cap.m['spots']:
        t = time.time()
        src = os.path.join(cap.folder, f)
        img = cv2.imdecode(np.fromfile(src, np.uint8), cv2.IMREAD_COLOR)
        img, boxes, pm = hide_people(img, return_mask=True)
        cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tofile(os.path.join(out, f))
        # where people were filled: recon treats it like painted-out furniture (the floor there gets the clean
        # floor pattern; 12/25 the filled photographer area stayed a grey smear on the meeting-room floor)
        pm = cv2.resize(pm, (2048, 1024), interpolation=cv2.INTER_NEAREST)
        cv2.imencode('.png', pm)[1].tofile(os.path.join(out, os.path.splitext(f)[0] + '_people.png'))
        print(f'  {f}: {len(boxes)} person box(es) filled out ({time.time() - t:.0f} s)', flush=True)
    jobs = cap.m['jobs']
    if cap.m.get('upload'):
        sys.path.insert(0, os.path.join(ROOT, 'scripts'))
        from import_360 import upload_spot
        jobs = []
        for u in cap.m['upload']:
            jid = upload_spot(sb, os.path.join(out, u['name']), u['params'])
            jobs.append(jid)
            print(f'  uploaded {u["params"].get("name", u["name"])} -> job {jid[:8]}', flush=True)
    cap.save(prepared=cap.m.get('made'), jobs=jobs)
    try:  # recon runs next in its own process on the same 6 GB GPU: give the detector's memory back
        from pipelines import openings
        openings._model = None
        import gc
        import torch
        gc.collect()
        torch.cuda.empty_cache()
    except Exception:
        pass
    return jobs


def run_recon(sb, cap, ids, extra, reason):
    py = sys.executable
    video = os.path.join(cap.folder, cap.m['video'][0])
    src = '--video' if video.lower().endswith('.mp4') else '--insv'  # Studio MP4 export (12/27) or camera .insv
    spots = spot_paths(cap)
    cmd = [py, os.path.join(ROOT, 'scripts', 'laptop_busy.py'), 'run', '--reason', reason, '--',
           py, '-u', os.path.join(ROOT, 'scripts', 'recon_360_video.py'), '--tag', cap.recon_tag, src, video,
           '--spots', *spots, '--rooms', *ids, '--mapper', 'global',
           '--tripod', str(cap.m.get('tripod_height_m') or os.environ.get('TRIPOD_HEIGHT_M', 1.4)), *extra]
    os.makedirs(cap.work, exist_ok=True)
    env = {**os.environ, 'RECON_ENABLED': '1', 'PYTHONIOENCODING': 'utf-8'}
    last = ''
    tail = []
    with open(os.path.join(cap.work, 'video_worker.log'), 'a', encoding='utf-8') as log:
        log.write(f'\n[{now()}] {" ".join(cmd)}\n')
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=ROOT,
                             text=True, encoding='utf-8', errors='replace')
        for line in p.stdout:
            log.write(line)
            log.flush()
            tail = (tail + [line.rstrip()])[-40:]
            for pre, text in STAGES:
                if line.startswith(pre) and text != last:
                    last = text
                    print(f'  [{time.strftime("%H:%M:%S")}] {text}', flush=True)
                    set_video(sb, ids, status='processing', stage=text)
        p.wait()
    if p.returncode != 0:
        # the real cause: the last error-looking line (laptop_busy prints 'busy flag cleared' after it)
        lines = [t for t in tail if t.strip() and 'busy flag' not in t]
        msg = next((t for t in reversed(lines) if 'Error' in t or 'error' in t or t.startswith(('missing', 'mesh needs'))),
                   lines[-1] if lines else f'exit {p.returncode}')
        raise RuntimeError(msg[:300])


def finish(cap):
    """Video files leave the shared folder (Syncthing removes them on 사무실 PC too; originals stay on the SD card)."""
    try:
        shutil.rmtree(cap.folder)
        print(f'  shared folder {cap.tag} removed', flush=True)
    except OSError as e:
        print(f'  could not remove {cap.folder}: {e}', flush=True)


def step(sb, cap):
    st = cap.state()
    if st.get('status') in ('done', 'error') and st.get('manifest_made') == cap.m.get('made'):
        return
    if st.get('status') in ('done', 'error'):  # the same capture sent again (new manifest): process it again
        print(f'{cap.tag}: sent again -> processing again', flush=True)
        st = cap.save(status='again', manifest_made=cap.m.get('made'))
    if not cap.files_ready():
        if st.get('status') != 'syncing':
            cap.save(status='syncing')
            print(f'{cap.tag}: waiting for the files (Syncthing)', flush=True)
        return
    if cap.m.get('hide_people'):
        cap.m['jobs'] = prepare_spots(sb, cap)
        if not cap.m.get('video'):  # photos only: the room worker makes the rooms from the uploaded copies
            cap.save(status='done', manifest_made=cap.m.get('made'))
            print(f'{cap.tag}: {len(cap.m["jobs"])} photo(s) uploaded without people', flush=True)
            finish(cap)
            return
    ids = room_ids(sb, cap)
    if ids is None:
        if st.get('status') != 'rooms':
            cap.save(status='rooms')
            print(f'{cap.tag}: waiting for the spot rooms (room worker)', flush=True)
        return
    if st.get('status') not in ('merge',):
        print(f'{cap.tag}: {len(ids)} spot(s), video {cap.m["video"][0]} -> recon', flush=True)
        cap.save(status='processing', rooms=ids, manifest_made=cap.m.get('made'))
        set_video(sb, ids, tag=cap.tag, status='processing', stage='시작')
        t0 = time.time()
        if len(ids) == 1:
            run_recon(sb, cap, ids, ['--mesh', '--publish', '--split', '--layout-room', ids[0], '--upload-mesh'],
                      f'영상 처리 {cap.tag}')
            cap.save(status='done', layout_room=ids[0], seconds=round(time.time() - t0))
            set_video(sb, ids, status='done', stage='메시 완성')
            print(f'{cap.tag}: done in {time.time() - t0:.0f} s', flush=True)
            finish(cap)
            return
        run_recon(sb, cap, ids, ['--mesh', '--publish'], f'영상 처리 {cap.tag}')
        cap.save(status='merge', seconds=round(time.time() - t0))
        set_video(sb, ids, status='merge', stage='지점 합치기를 저장하면 메시를 붙여요')
        print(f'{cap.tag}: poses published; waiting for the user to save the merge', flush=True)
    mid = merged_room(sb, ref_room(cap, ids))
    if not mid:
        return
    print(f'{cap.tag}: merged room {mid[:8]} -> mesh', flush=True)
    set_video(sb, ids + [mid], tag=cap.tag, status='processing', stage='합친 방에 메시 붙이는 중')
    run_recon(sb, cap, ids, ['--split', '--layout-room', mid, '--upload-mesh'], f'영상 메시 {cap.tag}')
    cap.save(status='done', layout_room=mid)
    set_video(sb, ids + [mid], tag=cap.tag, status='done', stage='메시 완성')
    print(f'{cap.tag}: done (merged room {mid[:8]})', flush=True)
    finish(cap)


SPLAT_STAGES = [('splat step 1/4', '준비 중'), ('splat step 2/4', '3DGS 학습 중 (약 10분)'),
                ('splat step 3/4', '방에 맞추는 중'), ('splat step 4/4', '올리는 중')]


def set_splat_request(sb, room_id, **kw):
    """room.splat_request {status requested|processing|done|error, stage, at, updated, error?} (contract addition)."""
    row = sb.table('rooms').select('room').eq('id', room_id).single().execute().data
    room = row['room'] or {}
    req = {**(room.get('splat_request') or {}), **kw, 'updated': now()}
    if kw.get('status') != 'error':
        req.pop('error', None)
    sb.table('rooms').update({'room': {**room, 'splat_request': req}}).eq('id', room_id).execute()


def splat_step(sb):
    """12/26 (user): [3DGS 만들기] on the web sets room.splat_request.status = requested; here the four hand steps
    run as scripts/splat_make.py under laptop_busy, on the recon work dir of the room's mesh (room.mesh.tag)."""
    rows = sb.table('rooms').select('id,name,room').eq('room->splat_request->>status', 'requested').limit(5).execute().data or []
    for r in rows:
        rid, room = r['id'], r['room'] or {}
        tag = (room.get('mesh') or {}).get('tag')
        work = os.path.join(os.environ.get('RP_RECON_DIR', 'C:/dev/rp-data/recon'), tag or '-')
        if not tag or not os.path.exists(os.path.join(work, 'result_global.json')):
            set_splat_request(sb, rid, status='error', stage='만들 수 없어요',
                              error='이 방의 영상 처리 기록이 집 PC에 없어요 (영상으로 메시를 만든 방만 돼요)')
            continue
        print(f'3DGS {r.get("name") or rid[:8]}: tag {tag}', flush=True)
        set_splat_request(sb, rid, status='processing', stage='시작')
        py = sys.executable
        cmd = [py, os.path.join(ROOT, 'scripts', 'laptop_busy.py'), 'run', '--reason', f'3DGS {tag}', '--',
               py, '-u', os.path.join(ROOT, 'scripts', 'splat_make.py'), '--tag', tag, '--layout-room', rid]
        tail = []
        t0 = time.time()
        with open(os.path.join(work, 'splat_worker.log'), 'a', encoding='utf-8') as log:
            log.write(f'\n[{now()}] {" ".join(cmd)}\n')
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT,
                                 env={**os.environ, 'RECON_ENABLED': '1', 'PYTHONIOENCODING': 'utf-8'},
                                 text=True, encoding='utf-8', errors='replace')
            for line in p.stdout:
                log.write(line)
                log.flush()
                tail = (tail + [line.rstrip()])[-40:]
                for pre, text in SPLAT_STAGES:
                    if line.startswith(pre):
                        print(f'  [{time.strftime("%H:%M:%S")}] 3DGS {text}', flush=True)
                        set_splat_request(sb, rid, status='processing', stage=text)
            p.wait()
        if p.returncode != 0:
            lines = [t for t in tail if t.strip() and 'busy flag' not in t]
            msg = next((t for t in reversed(lines) if 'rror' in t or t.startswith(('missing', 'step failed'))), lines[-1] if lines else f'exit {p.returncode}')
            set_splat_request(sb, rid, status='error', stage='3DGS 만들기 실패', error=msg[:300])
            print(f'3DGS {tag}: error: {msg[:300]}', flush=True)
            continue
        set_splat_request(sb, rid, status='done', stage='3DGS 완성', seconds=round(time.time() - t0))
        print(f'3DGS {tag}: done in {time.time() - t0:.0f} s', flush=True)


def manifest_path(folder):
    """manifest.json, or manifest_v2.json (12/27): a capture whose video is a Studio MP4 export. Workers older than
    the MP4 support look only for manifest.json, so they leave such a folder alone instead of failing it."""
    for n in ('manifest.json', 'manifest_v2.json'):
        if os.path.exists(os.path.join(folder, n)):
            return os.path.join(folder, n)
    return None


def captures(vdir):
    out = []
    for n in sorted(os.listdir(vdir)):
        f = os.path.join(vdir, n)
        if os.path.isdir(f) and manifest_path(f):
            try:
                out.append(Capture(f))
            except Exception as e:  # half-synced manifest
                print(f'{n}: manifest not readable yet ({type(e).__name__})', flush=True)
    return out


def main():
    load_env(os.path.join(HERE, '.env'))
    from supabase import create_client
    url, key = os.environ.get('SUPABASE_URL'), os.environ.get('SUPABASE_SERVICE_KEY')
    if not url or not key:
        sys.exit('worker/.env: SUPABASE_URL and SUPABASE_SERVICE_KEY must be set')
    vdir = os.environ.get('RP_VIDEO_DIR', 'C:/dev/rp-video')
    os.makedirs(vdir, exist_ok=True)  # 12/26: files also arrive straight from the browser (transfer.py), Syncthing optional
    sb = create_client(url, key)
    import threading
    import transfer
    threading.Thread(target=transfer.serve_forever, args=(create_client(url, key),), daemon=True,
                     name='transfer').start()
    retried = 0
    for cap in captures(vdir):  # a restart usually follows a fix: failed captures get one more try
        if cap.state().get('status') == 'error':
            cap.save(status='retry')
            retried += 1
    print(f'video worker: watching {vdir} every {POLL_S} s; retried {retried} failed capture(s). Ctrl+C to stop.', flush=True)
    while True:
        try:
            for cap in captures(vdir):
                try:
                    step(sb, cap)
                except Exception as e:
                    traceback.print_exc()
                    msg = f'{type(e).__name__}: {e}'[:300]
                    cap.save(status='error', error=msg)
                    set_video(sb, cap.state().get('rooms') or [], status='error', stage='영상 처리 실패', error=msg)
                    print(f'{cap.tag}: error: {msg}', flush=True)
        except Exception:  # network hiccup etc.
            traceback.print_exc()
        try:
            splat_step(sb)
        except Exception:
            traceback.print_exc()
        time.sleep(POLL_S)


if __name__ == '__main__':
    main()
