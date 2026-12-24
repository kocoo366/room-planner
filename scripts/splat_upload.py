"""3DGS option (12/24): upload <work>/splat_sog/ (splat_crop.ply -> splat-transform ... splat_sog/meta.json: the
unbundled SOG = meta.json + webp images, both allowed in the outputs bucket; a bundled .sog is a zip and is
refused there) to outputs/<room>/splat/ and write room.splat {path (meta.json), mb, splats, matrix, ...}
(contract addition). The matrix (splat_crop.json) maps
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

MAX_MB = 50  # outputs bucket file limit (supabase/007; 25 before)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', required=True)
    ap.add_argument('--layout-room', required=True)
    ap.add_argument('--spz', action='store_true', help='upload <work>/splat.spz (needs supabase/007) instead of the SOG folder')
    a = ap.parse_args()
    work = os.path.join(os.environ.get('RP_RECON_DIR', 'C:/dev/rp-data/recon'), a.tag)
    sog_dir = os.path.join(work, 'splat_sog')
    info = json.load(open(os.path.join(work, 'splat_crop.json'), encoding='utf-8'))
    if info['layout_room'] != a.layout_room:
        sys.exit(f"splat_crop.json was made for room {info['layout_room']}, not {a.layout_room}")
    if a.spz:  # 12/24: Spark shows SOG blurred/warped, SPZ is its own format
        sog_dir, files = work, ['splat.spz']
    else:
        files = sorted(f for f in os.listdir(sog_dir) if f.endswith(('.json', '.webp')))
    if not a.spz and 'meta.json' not in files:
        sys.exit(f'no meta.json in {sog_dir}: run splat-transform ... {sog_dir}\\meta.json first')
    sizes = {f: os.path.getsize(os.path.join(sog_dir, f)) / 1e6 for f in files}
    big = [f for f, v in sizes.items() if v > MAX_MB]
    if big:
        sys.exit(f'{big} > {MAX_MB} MB (bucket limit): decimate first (splat-transform -d 70%)')
    mb = sum(sizes.values())
    sb = align._client(service=True)
    for f in files:
        mime = 'application/json' if f.endswith('.json') else 'image/webp' if f.endswith('.webp') else 'application/octet-stream'
        with open(os.path.join(sog_dir, f), 'rb') as fh:
            sb.storage.from_('outputs').upload(f'{a.layout_room}/splat/{f}', fh.read(), {'content-type': mime, 'upsert': 'true'})
        print(f'  {f} {sizes[f]:.2f} MB')
    key = f'{a.layout_room}/splat/' + ('splat.spz' if a.spz else 'meta.json')
    res = json.load(open(os.path.join(work, 'result_global.json'), encoding='utf-8'))
    # 3DGS is sharp only near the video path: the web walks at this height while splats show (12/24)
    view_h = res.get('video_camera_height_m')
    splat = {'path': f'outputs/{key}', 'format': 'spz' if a.spz else 'sog-unbundled', 'view_height_m': view_h, 'mb': round(mb, 2), 'splats': info['kept'], 'matrix': info['matrix'],
             'frame': 'room', 'source': f"brush:{info['source']}", 'tag': a.tag, 'made': time.strftime('%Y-%m-%d %H:%M')}
    row = sb.table('rooms').select('room').eq('id', a.layout_room).single().execute().data
    sb.table('rooms').update({'room': {**row['room'], 'splat': splat}}).eq('id', a.layout_room).execute()
    print('uploaded', json.dumps({k: v for k, v in splat.items() if k != 'matrix'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
