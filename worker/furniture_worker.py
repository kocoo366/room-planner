"""Furniture 3D worker on the home laptop (RTX 2060 6 GB) inside WSL2 Ubuntu. Decision: CLAUDE.md section 9, 12/22.
Claims only furniture3d jobs; rooms stay on the Windows local_worker. Do NOT run Colab furniture at the same time.

Setup once: bash worker/setup_wsl.sh   (CUDA toolkit, venv, TRELLIS.2 extensions, model; ~1 h)
Run:        ~/rp-venv/bin/python ~/room-planner/worker/furniture_worker.py      (stop: Ctrl+C)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
HOME = os.path.expanduser('~')
os.environ.setdefault('TRELLIS_DIR', f'{HOME}/TRELLIS.2')
os.environ.setdefault('TRELLIS_MODEL_DIR', f'{HOME}/trellis2-4b')
os.environ.setdefault('FURNITURE_PIPELINE', '512')


def load_env(path):
    if not os.path.exists(path):
        sys.exit(f'missing {path}: copy the Windows worker/.env here (setup_wsl.sh does it)')
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main():
    load_env(os.path.join(HERE, '.env'))
    import loop
    from pipelines import furniture3d, trellis_setup
    url, key = os.environ.get('SUPABASE_URL'), os.environ.get('SUPABASE_SERVICE_KEY')
    if not url or not key or 'PASTE' in key:
        sys.exit('worker/.env: SUPABASE_URL and SUPABASE_SERVICE_KEY must be set')
    furniture3d.setup(trellis_setup.prepare(None, local=True))
    print('pipeline:', furniture3d.PIPELINE_TYPE, flush=True)
    loop.register('furniture3d', furniture3d.handle)
    # laptop busy flag (supabase/004): no new jobs while a long job runs; STATION_ID=none turns it off
    station = os.environ.get('STATION_ID', 'laptop')
    loop.run_forever(loop.connect(url, key), station=None if station == 'none' else station)


if __name__ == '__main__':
    main()
