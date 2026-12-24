"""3DGS option (12/24): upload <work>/splat.sog (splat_crop.ply -> splat-transform) to outputs/<room>/splat.sog
and write room.splat {path, mb, splats, matrix, ...} (contract addition). The matrix (splat_crop.json) maps
the splats' SfM units to the room plan, the frame of room.mesh; the web puts it on the splat object.

  python scripts/splat_upload.py --tag ceo --layout-room <room id>
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'worker'))
from pipelines.recon import align  # noqa: E402

MAX_MB = 25  # outputs bucket file limit (supabase/005)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', required=True)
    ap.add_argument('--layout-room', required=True)
    a = ap.parse_args()
    work = os.path.join(os.environ.get('RP_RECON_DIR', 'C:/dev/rp-data/recon'), a.tag)
    sog = os.path.join(work, 'splat.sog')
    info = json.load(open(os.path.join(work, 'splat_crop.json'), encoding='utf-8'))
    if info['layout_room'] != a.layout_room:
        sys.exit(f"splat_crop.json was made for room {info['layout_room']}, not {a.layout_room}")
    mb = os.path.getsize(sog) / 1e6
    if mb > MAX_MB:
        sys.exit(f'splat.sog {mb:.1f} MB > {MAX_MB} MB (bucket limit): decimate first (splat-transform -d 70%)')
    key = f'{a.layout_room}/splat.sog'
    sb = align._client(service=True)
    with open(sog, 'rb') as fh:
        sb.storage.from_('outputs').upload(key, fh.read(), {'content-type': 'application/octet-stream', 'upsert': 'true'})
    splat = {'path': f'outputs/{key}', 'mb': round(mb, 2), 'splats': info['kept'], 'matrix': info['matrix'],
             'frame': 'room', 'source': f"brush:{info['source']}", 'tag': a.tag, 'made': time.strftime('%Y-%m-%d %H:%M')}
    row = sb.table('rooms').select('room').eq('id', a.layout_room).single().execute().data
    sb.table('rooms').update({'room': {**row['room'], 'splat': splat}}).eq('id', a.layout_room).execute()
    print('uploaded', json.dumps({k: v for k, v in splat.items() if k != 'matrix'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
