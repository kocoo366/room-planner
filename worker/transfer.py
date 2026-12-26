"""Direct transfer (12/26, user: no Syncthing setup for users): the browser on 사무실 PC sends the camera files straight
to 집 PC over a WebRTC data channel, into the same folder Syncthing used (RP_VIDEO_DIR/<tag>/, manifest.json last),
so video_worker.py takes over unchanged. The files travel PC to PC, encrypted (DTLS); nothing goes to the cloud.

Signalling = the jobs table (no new SQL): the browser inserts a room_layout job with params
  {"mode": "transfer", "offer": {"type": "offer", "sdp": ...}, "tags": [...], "bytes": n}
and polls it; we claim it, answer, and write result {"stage": "answer", "answer": {...}} while it is 'running'.
STUN only (Google's free server): works when at least one side's NAT allows it; a blocked network falls back to the
Syncthing folder in the web (button). The offer/answer (they hold public IPs) are removed from the row afterwards.

Data channel protocol (browser -> here; JSON text unless noted):
  {"t":"list","files":[{"tag","name","size"}],"bytes":n} -> {"t":"have","files":[[tag,name],...]}  (complete copies)
  {"t":"file","tag","name","size"}, binary chunks..., {"t":"eof"} -> {"t":"ok","tag","name"}
  {"t":"done"} -> {"t":"bye"}                       any problem -> {"t":"err","msg":...}
Files are written as <name>.part and renamed when complete; names are checked (tag YYYYMMDD_HHMM, plain file names,
.jpg/.jpeg/.insv/.json only) so a sender cannot write outside the folder. aiortc / aioice: BSD-3-Clause.
"""
import asyncio
import json
import os
import re
import shutil
import time
from datetime import datetime, timezone

TAG_RE = re.compile(r'^\d{8}_\d{4}$')
NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_\-. ]{0,150}$')
EXTS = ('.jpg', '.jpeg', '.insv', '.json')
STUN = 'stun:stun.l.google.com:19302'
MAX_AGE_S = 90        # the browser waits ~30 s for our answer; older offers are dead
OPEN_TIMEOUT_S = 30   # answer written -> channel must open within this
IDLE_TIMEOUT_S = 90   # no message for this long -> give up
SPARE_BYTES = 2 * 2 ** 30


def video_dir() -> str:
    d = os.environ.get('RP_VIDEO_DIR', 'C:/dev/rp-video')
    os.makedirs(d, exist_ok=True)
    return d


def target(vdir: str, tag: str, name: str) -> str:
    if not TAG_RE.match(str(tag)) or not NAME_RE.match(str(name)) or '..' in name \
            or not name.lower().endswith(EXTS):
        raise ValueError(f'bad file name {tag!r}/{name!r}')
    return os.path.join(vdir, tag, name)


async def receive(offer: dict, vdir: str, post_answer, log=print) -> dict:
    """Answer `offer`, hand the answer to post_answer(dict), receive files until the sender says done."""
    from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription

    pc = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer(urls=STUN)]))
    opened = asyncio.Event()
    finished = asyncio.Event()
    st = {'last': time.time(), 'fh': None, 'cur': None, 'got': 0, 'files': 0, 'bytes': 0, 'error': None, 'ch': None}

    def reply(ch, **msg):
        ch.send(json.dumps(msg))

    def fail(ch, msg):
        st['error'] = msg
        try:
            reply(ch, t='err', msg=msg)
        except Exception:
            pass
        finished.set()

    def close_part():
        if st['fh']:
            st['fh'].close()
            st['fh'] = None

    @pc.on('datachannel')
    def on_channel(ch):
        st['ch'] = ch
        opened.set()

        @ch.on('close')
        def on_close():
            if not finished.is_set():
                st['error'] = st['error'] or 'channel closed by the sender'
                finished.set()

        @ch.on('message')
        def on_message(msg):
            st['last'] = time.time()
            try:
                if isinstance(msg, (bytes, bytearray)):
                    if not st['fh']:
                        return fail(ch, 'data without a file header')
                    st['fh'].write(msg)
                    st['got'] += len(msg)
                    if st['got'] > st['cur'][2]:
                        return fail(ch, f"{st['cur'][1]}: more data than announced")
                    return
                m = json.loads(msg)
                t = m.get('t')
                if t == 'list':
                    need = 0
                    have = []
                    for f in m.get('files') or []:
                        p = target(vdir, f['tag'], f['name'])
                        if os.path.exists(p) and os.path.getsize(p) == int(f['size']):
                            have.append([f['tag'], f['name']])
                        else:
                            need += int(f['size'])
                    free = shutil.disk_usage(vdir).free
                    if need + SPARE_BYTES > free:
                        return fail(ch, f'disk full on the receiving PC: need {need / 2**30:.1f} GB, free {free / 2**30:.1f} GB')
                    log(f"  list: {len(m.get('files') or [])} files, {need / 2**20:.0f} MB to receive, {len(have)} already here")
                    reply(ch, t='have', files=have)
                elif t == 'file':
                    close_part()
                    p = target(vdir, m['tag'], m['name'])
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    st['cur'] = (m['tag'], m['name'], int(m['size']), p)
                    st['got'] = 0
                    st['fh'] = open(p + '.part', 'wb')
                elif t == 'eof':
                    if not st['cur']:
                        return fail(ch, 'eof without a file')
                    close_part()
                    tag, name, size, p = st['cur']
                    if st['got'] != size:
                        return fail(ch, f'{name}: got {st["got"]} of {size} bytes')
                    os.replace(p + '.part', p)
                    st['files'] += 1
                    st['bytes'] += size
                    st['cur'] = None
                    log(f'  received {tag}/{name} ({size / 2**20:.1f} MB)')
                    reply(ch, t='ok', tag=tag, name=name)
                elif t == 'done':
                    reply(ch, t='bye')
                    finished.set()
                else:
                    fail(ch, f'unknown message {t!r}')
            except Exception as e:  # bad names, disk errors: tell the sender and stop
                fail(ch, f'{type(e).__name__}: {e}')

    t0 = time.time()
    try:
        await pc.setRemoteDescription(RTCSessionDescription(sdp=offer['sdp'], type=offer['type']))
        await pc.setLocalDescription(await pc.createAnswer())  # aiortc gathers every candidate here (no trickle)
        post_answer({'type': pc.localDescription.type, 'sdp': pc.localDescription.sdp})
        try:
            await asyncio.wait_for(opened.wait(), OPEN_TIMEOUT_S)
        except asyncio.TimeoutError:
            raise RuntimeError('no connection from the sender (network blocks a direct connection?)')
        while not finished.is_set():
            try:
                await asyncio.wait_for(finished.wait(), 5)
            except asyncio.TimeoutError:
                if time.time() - st['last'] > IDLE_TIMEOUT_S:
                    raise RuntimeError(f'sender silent for {IDLE_TIMEOUT_S} s')
        if st['error']:
            raise RuntimeError(st['error'])
        await asyncio.sleep(0.5)  # let 'bye' leave before closing
    finally:
        close_part()
        if st['cur']:  # half-received file: drop the .part (a resend starts it again)
            try:
                os.remove(st['cur'][3] + '.part')
            except OSError:
                pass
        await pc.close()
    dt = time.time() - t0
    return {'files': st['files'], 'bytes': st['bytes'], 'seconds': round(dt, 1),
            'mb_per_s': round(st['bytes'] / 2 ** 20 / max(dt, 0.1), 2)}


# ---- jobs table glue (service key) ----

def _age_s(job: dict) -> float:
    try:
        made = datetime.fromisoformat(job['created_at'].replace('Z', '+00:00'))
        return (datetime.now(timezone.utc) - made).total_seconds()
    except Exception:
        return 0.0


def handle(sb, job: dict) -> dict:
    """Run one claimed transfer job (status already 'running'); returns the final result, raises on failure."""
    params = job.get('params') or {}
    if _age_s(job) > MAX_AGE_S:  # e.g. requeued by a worker restart: drop the offer (public IPs) and stop
        sb.table('jobs').update({'params': {k: v for k, v in params.items() if k != 'offer'}}).eq('id', job['id']).execute()
        raise RuntimeError('transfer request expired (the browser stopped waiting)')
    offer = params.get('offer')
    if not offer or not offer.get('sdp'):
        raise ValueError('transfer job without an offer')
    vdir = video_dir()
    print(f"[{time.strftime('%H:%M:%S')}] transfer {job['id']}: {params.get('tags')} {(params.get('bytes') or 0) / 2**20:.0f} MB", flush=True)

    def post_answer(ans):
        sb.table('jobs').update({'result': {'stage': 'answer', 'answer': ans}}).eq('id', job['id']).execute()

    try:
        res = asyncio.run(receive(offer, vdir, post_answer, log=lambda s: print(s, flush=True)))
    finally:  # the SDPs carry public IP addresses: keep them out of the (anon-readable) row
        clean = {k: v for k, v in params.items() if k != 'offer'}
        try:
            sb.table('jobs').update({'params': clean, 'result': None}).eq('id', job['id']).execute()
        except Exception:
            pass
    print(f"  transfer done: {res['files']} files, {res['bytes'] / 2**20:.0f} MB in {res['seconds']} s ({res['mb_per_s']} MB/s)", flush=True)
    return {'version': 1, 'stage': 'done', **res}


def claim(sb):
    """Atomically take the oldest pending transfer job (pending -> running), or None. Expired ones are closed."""
    rows = sb.table('jobs').select('id,params,created_at').eq('type', 'room_layout').eq('status', 'pending') \
        .eq('params->>mode', 'transfer').order('created_at').limit(5).execute().data or []
    for job in rows:
        if _age_s(job) > MAX_AGE_S:
            sb.table('jobs').update({'status': 'error', 'error': 'expired', 'params': {'mode': 'transfer'}}) \
                .eq('id', job['id']).eq('status', 'pending').execute()
            continue
        got = sb.table('jobs').update({'status': 'running'}).eq('id', job['id']).eq('status', 'pending').execute().data
        if got:
            return {**job, **got[0]}
    return None


def serve_forever(sb, poll_s: float = 2.0) -> None:
    """Background loop for video_worker (not paused by the busy flag: receiving files needs no GPU)."""
    import traceback
    while True:
        try:
            job = claim(sb)
            if job:
                try:
                    res = handle(sb, job)
                    sb.table('jobs').update({'status': 'done', 'result': res, 'error': None}).eq('id', job['id']).execute()
                except Exception as e:
                    traceback.print_exc()
                    sb.table('jobs').update({'status': 'error', 'error': f'{type(e).__name__}: {e}'[:500]}) \
                        .eq('id', job['id']).execute()
                continue
        except Exception:
            traceback.print_exc()
        time.sleep(poll_s)
