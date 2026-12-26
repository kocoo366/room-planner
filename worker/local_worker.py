"""Local room worker (PC/laptop, CPU is enough): claims only room_layout jobs (+ ping).
Furniture 3D and Q1 stay on Colab (T4). Decision: CLAUDE.md section 9, 12/21.

Setup once:
  1. copy worker/.env.example -> worker/.env and fill SUPABASE_URL, SUPABASE_SERVICE_KEY (never commit; .env is gitignored)
  2. HorizonNet repo at C:/dev/_ext/HorizonNet (ckpt downloaded on first run) or set HORIZONNET_DIR
Run:   .venv\\Scripts\\python.exe worker\\local_worker.py      (stop: Ctrl+C; restart any time, jobs stay pending)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def load_env(path):
    if not os.path.exists(path):
        sys.exit(f'missing {path}: copy worker/.env.example to worker/.env and fill in the keys')
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main():
    load_env(os.path.join(HERE, '.env'))
    import loop
    from pipelines import room_layout
    url, key = os.environ.get('SUPABASE_URL'), os.environ.get('SUPABASE_SERVICE_KEY')
    if not url or not key or 'PASTE' in key:
        sys.exit('worker/.env: SUPABASE_URL and SUPABASE_SERVICE_KEY must be set')
    room_layout.setup(os.environ.get('HORIZONNET_DIR', 'C:/dev/_ext/HorizonNet'))
    import transfer  # 12/26 direct browser -> 집 PC file transfer (also served by video_worker's thread)

    def room_or_transfer(sb, job):
        if (job.get('params') or {}).get('mode') == 'transfer':
            return transfer.handle(sb, job)
        return room_layout.handle(sb, job)
    loop.register('room_layout', room_or_transfer)
    # laptop busy flag (supabase/004): no new jobs while a long job runs; STATION_ID=none turns it off
    station = os.environ.get('STATION_ID', 'laptop')
    loop.run_forever(loop.connect(url, key), station=None if station == 'none' else station)


if __name__ == '__main__':
    main()
