"""Worker heartbeat + health check (supabase/006_worker_status.sql), 12/24.

A background thread with its own Supabase client:
  - every 30 s: upsert the worker's row (last_seen, the job in progress, code version)
  - every 3 s: if the web asked for a check (check_requested_at newer than check_answered_at), run health() and
    store the answer. It runs beside the job loop, so a worker in the middle of a 2-minute job still answers.
A missing table (SQL not run yet) prints one warning and the worker runs as before.
"""
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime, timezone

HEARTBEAT_S = 30
CHECK_POLL_S = 3

_state = {'job_id': None, 'job_type': None, 'job_started': None, 'tick': time.time(), 'paused': None}
_lock = threading.Lock()


def _iso(t=None):
    return datetime.fromtimestamp(t or time.time(), timezone.utc).isoformat()


def job_started(job):
    with _lock:
        _state.update(job_id=job['id'], job_type=job['type'], job_started=time.time())


def job_finished():
    with _lock:
        _state.update(job_id=None, job_type=None, job_started=None)


def tick(paused=None):
    """Called by the job loop on every pass: shows that the loop itself is alive."""
    with _lock:
        _state['tick'] = time.time()
        _state['paused'] = paused


def _version():
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        return subprocess.run(['git', '-C', here, 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True,
                              timeout=5).stdout.strip() or None
    except Exception:
        return None


def _kind(handlers):
    if 'room_layout' in handlers:
        return 'room'
    if 'furniture3d' in handlers:
        return 'furniture'
    return 'other'


class Status:
    def __init__(self, sb, handlers, station, url=None, key=None):
        from supabase import create_client
        # own client: the job loop's client stays untouched by this thread
        # url/key from loop.connect; older/newer supabase-py versions name the client's attributes differently
        if not (url and key):
            url = str(getattr(sb, 'supabase_url', '') or '').rstrip('/')
            key = getattr(sb, 'supabase_key', None)
        self.sb = create_client(url, key)
        self.handlers = sorted(handlers)
        self.kind = _kind(self.handlers)
        self.station = station or os.environ.get('WORKER_STATION', 'colab' if 'google.colab' in sys.modules else 'pc')
        self.id = f'{self.station}-{self.kind}'
        self.version = _version()
        self.started = time.time()
        self.ok = True
        self.last_req = None

    def _row(self):
        with _lock:
            s = dict(_state)
        return {'id': self.id, 'station': self.station, 'kind': self.kind, 'handlers': self.handlers,
                'host': socket.gethostname(), 'version': self.version, 'started_at': _iso(self.started),
                'last_seen': _iso(), 'job_id': s['job_id'], 'job_type': s['job_type'],
                'job_started': _iso(s['job_started']) if s['job_started'] else None}

    def health(self):
        """What the web shows after a click. Each check is timed and never raises."""
        out = {'ok': True, 'at': _iso()}

        def timed(name, fn):
            t0 = time.time()
            try:
                v = fn()
                out[name] = {'ok': True, 'ms': round((time.time() - t0) * 1000), **(v or {})}
            except Exception as e:
                out[name] = {'ok': False, 'error': f'{type(e).__name__}: {e}'[:200]}
                out['ok'] = False

        timed('db', lambda: (self.sb.table('jobs').select('id').limit(1).execute(), None)[1])
        timed('storage', lambda: (self.sb.storage.from_('outputs').list('', {'limit': 1}), None)[1])
        if 'torch' in sys.modules:  # only report what the pipeline already loaded; never import torch here
            def gpu():
                import torch
                if not torch.cuda.is_available():
                    return {'gpu': None}
                free, total = torch.cuda.mem_get_info()
                return {'gpu': torch.cuda.get_device_name(0), 'free_gb': round(free / 1e9, 1), 'total_gb': round(total / 1e9, 1)}
            timed('gpu', gpu)
        timed('disk', lambda: {'free_gb': round(shutil.disk_usage(os.path.dirname(os.path.abspath(__file__))).free / 1e9, 1)})
        with _lock:
            s = dict(_state)
        loop_age = time.time() - s['tick']
        busy = s['job_started'] is not None
        out['loop'] = {'ok': busy or loop_age < 30, 'seconds_since_pass': round(loop_age),
                       'job': s['job_type'], 'job_seconds': round(time.time() - s['job_started']) if busy else None,
                       'paused': s['paused']}
        if not out['loop']['ok']:
            out['ok'] = False
        out['version'] = self.version
        out['uptime_min'] = round((time.time() - self.started) / 60)
        return out

    def _run(self):
        last_beat = 0.0
        warned = False
        while True:
            try:
                if time.time() - last_beat >= HEARTBEAT_S:
                    self.sb.table('worker_status').upsert(self._row()).execute()
                    last_beat = time.time()
                rows = self.sb.table('worker_status').select('check_requested_at,check_answered_at').eq(
                    'id', self.id).execute().data or []
                if rows:
                    # a new request = the value changed since we last answered (the web's clock may differ from ours)
                    req = rows[0].get('check_requested_at')
                    if req and req != self.last_req:
                        self.last_req = req
                        res = self.health()
                        self.sb.table('worker_status').update({**self._row(), 'check_answered_at': _iso(),
                                                               'check_result': res}).eq('id', self.id).execute()
                        print(f"[{time.strftime('%H:%M:%S')}] health check from the web: {'ok' if res['ok'] else 'PROBLEM'}",
                              flush=True)
                warned = False
            except Exception as e:
                if not warned:  # table missing (006 not run) / network: keep working, say it once
                    print(f'worker status unavailable ({type(e).__name__}: {str(e)[:120]}); retrying quietly', flush=True)
                    warned = True
                time.sleep(30)
            time.sleep(CHECK_POLL_S)

    def start(self):
        threading.Thread(target=self._run, name='worker-status', daemon=True).start()
        return self


def start(sb, handlers, station, url=None, key=None):
    """Never fails the worker: any error here only disables the status row."""
    try:
        st = Status(sb, handlers, station, url, key).start()
        print(f'status: reporting as {st.id!r} (web top bar)', flush=True)
        return st
    except Exception as e:
        print(f'status: not reporting ({type(e).__name__}: {str(e)[:160]}); the worker runs as before', flush=True)
        traceback.print_exc()
        return None
