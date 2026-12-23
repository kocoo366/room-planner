"""Laptop busy flag from the command line (supabase/004_station.sql, worker/README "one GPU for everything").

While the flag is on, the laptop room + furniture workers take no new jobs (they wait in the queue);
the web top bar shows "노트북 작업 중". The flag runs out by itself at `until`.

  python scripts/laptop_busy.py status
  python scripts/laptop_busy.py busy --minutes 60 --reason "3DGS 학습"
  python scripts/laptop_busy.py clear
  python scripts/laptop_busy.py run --reason "영상 SfM" -- <command ...>
      sets the flag, waits for running jobs to finish (max 10 min), runs the command, clears the flag
      afterwards (also on error / Ctrl+C). While it runs, the flag is renewed every 5 min (until = now + 15 min),
      so a killed window frees the workers within 15 min.

Keys: worker/.env (SUPABASE_URL, SUPABASE_SERVICE_KEY), same as the workers.
"""
import argparse
import os
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'worker'))

import station  # noqa: E402  (worker/station.py)

LAPTOP_TYPES = ['room_layout', 'furniture3d']


def connect():
    env = os.path.join(ROOT, 'worker', '.env')
    if os.path.exists(env):
        for line in open(env, encoding='utf-8'):
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    url, key = os.environ.get('SUPABASE_URL'), os.environ.get('SUPABASE_SERVICE_KEY')
    if not url or not key:
        sys.exit('worker/.env: SUPABASE_URL and SUPABASE_SERVICE_KEY must be set')
    from supabase import create_client
    return create_client(url, key)


def show(sb, sid):
    row = station.read(sb, sid)
    if row is None:
        print(f'no station row {sid!r} (run supabase/004_station.sql)')
    elif station.effective(row):
        print(f"BUSY: {row.get('reason') or '-'} (by {row.get('set_by') or '-'}, until {row.get('until')})", flush=True)
    else:
        print('free (workers take jobs)')


def wait_running(sb, max_minutes=10):
    """Jobs already running finish first, so the long job does not share the GPU with them.
    (A Colab furniture job also counts; at worst we wait for it.)"""
    t0 = time.time()
    while True:
        rows = sb.table('jobs').select('id,type').eq('status', 'running').in_('type', LAPTOP_TYPES).execute().data or []
        if not rows:
            return
        if time.time() - t0 > max_minutes * 60:
            print(f'still {len(rows)} running job(s) after {max_minutes} min; starting anyway')
            return
        print(f"waiting for {len(rows)} running job(s): {', '.join(r['type'] for r in rows)} ...", flush=True)
        time.sleep(10)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--station', default=station.DEFAULT_ID)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('status')
    b = sub.add_parser('busy')
    b.add_argument('--minutes', type=float, default=60)
    b.add_argument('--reason', default='긴 작업')
    b.add_argument('--no-wait', action='store_true')
    sub.add_parser('clear')
    r = sub.add_parser('run')
    r.add_argument('--reason', default='긴 작업')
    r.add_argument('--no-wait', action='store_true')
    r.add_argument('command', nargs=argparse.REMAINDER)
    a = ap.parse_args()
    sb = connect()
    sid = a.station

    if a.cmd == 'status':
        show(sb, sid)
    elif a.cmd == 'clear':
        station.clear(sb, sid)
        show(sb, sid)
    elif a.cmd == 'busy':
        station.set_paused(sb, a.minutes, a.reason, 'script', sid)
        show(sb, sid)
        if not a.no_wait:
            wait_running(sb)
            print('ready: no laptop job running')
    elif a.cmd == 'run':
        cmd = a.command[1:] if a.command[:1] == ['--'] else a.command
        if not cmd:
            sys.exit('run: give the command after --')
        station.set_paused(sb, 15, a.reason, 'script', sid)
        stop = threading.Event()

        def renew():
            while not stop.wait(300):
                try:
                    station.set_paused(sb, 15, a.reason, 'script', sid)
                except Exception as e:  # network blip: try again next round
                    print(f'(busy flag renew failed: {e})', flush=True)

        threading.Thread(target=renew, daemon=True).start()
        code = 1
        try:
            show(sb, sid)
            if not a.no_wait:
                wait_running(sb)
            code = subprocess.call(cmd)
        finally:
            stop.set()
            try:
                station.clear(sb, sid)
                print('busy flag cleared')
            except Exception as e:
                print(f'could not clear the busy flag ({e}); it runs out within 15 min or: laptop_busy.py clear')
        sys.exit(code)


if __name__ == '__main__':
    main()
