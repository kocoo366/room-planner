"""Q2 helper (12/21): re-measure 360 spot rooms with worker/pipelines/depth_check (MoGe-2) and compare.

Run on Colab (T4) - see scripts/depth_batch.ipynb. Reads rooms whose name starts with --prefix, takes each
one's original 360 photo (inputs/<id>/pano.jpg, 4096 px, kept during eval) via its job, corrects the walls,
prints old vs new size and writes <out>/depth_batch.json + top views. Does not change the database unless
--update (then floor_polygon is replaced and room.depth_check records the walls moved).
"""
import argparse
import json
import os
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'worker'))
from pipelines import depth_check as D  # noqa: E402


def size(poly):
    P = np.array(poly, float)
    return [round(float(v), 2) for v in P.max(0) - P.min(0)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--prefix', default='360 12-21')
    ap.add_argument('--out', default='depth_out')
    ap.add_argument('--update', action='store_true')
    a = ap.parse_args()
    from supabase import create_client
    sb = create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_KEY'])
    os.makedirs(a.out, exist_ok=True)
    rooms = sb.table('rooms').select('id,name,room').like('name', a.prefix + '%').order('created_at').execute().data
    jobs = sb.table('jobs').select('id,params,input_paths').eq('type', 'room_layout').execute().data
    by_name = {(j['params'] or {}).get('name'): j for j in jobs if not (j['params'] or {}).get('mode')}
    D.load()
    res = []
    for r in rooms:
        j = by_name.get(r['name'])
        if not j or not j['input_paths']:
            print('skip (no input photo):', r['name'])
            continue
        t0 = time.time()
        key = j['input_paths'][0][len('inputs/'):]
        pano = cv2.imdecode(np.frombuffer(sb.storage.from_('inputs').download(key), np.uint8), cv2.IMREAD_COLOR)
        print(f"{r['name']}: HorizonNet {size(r['room']['floor_polygon'])}", flush=True)
        pts = D.measure(pano, r['room'])
        new, rep = D.correct(r['room'], pts)
        tag = r['id'][:8]
        D.top_view(r['room'], pts, new, os.path.join(a.out, f'{tag}.png'))
        row = {'room_id': r['id'], 'name': r['name'], 'old': size(r['room']['floor_polygon']), 'new': size(new),
               'new_polygon': new, 'walls': rep, 'seconds': round(time.time() - t0, 1)}
        print(f"  -> depth {row['new']} ({row['seconds']} s)", flush=True)
        res.append(row)
        if a.update and any(w['shift_m'] for w in rep) and 'depth_check' not in r['room']:
            # keep the HorizonNet outline so the change can be undone
            room = dict(r['room'], floor_polygon=new, depth_check={'model': D.MODEL_ID, 'horizonnet_polygon': r['room']['floor_polygon'], 'walls': rep})
            sb.table('rooms').update({'room': room}).eq('id', r['id']).execute()
    json.dump(res, open(os.path.join(a.out, 'depth_batch.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('\n| room | HorizonNet (m) | + depth (m) |\n|---|---|---|')
    for row in res:
        print(f"| {row['name']} | {row['old'][0]} x {row['old'][1]} | {row['new'][0]} x {row['new'][1]} |")


if __name__ == '__main__':
    main()
