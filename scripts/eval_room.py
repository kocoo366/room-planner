"""Q2 room dims eval (local or Colab): run M1+M2 uncorrected on a captured room and compare with tape.

Usage: python scripts/eval_room.py captures/room1b [--horizonnet C:/dev/_ext/HorizonNet] [--cam 1.2]
Folder: up/*.jpg, down/*.jpg (or pano.jpg with --pano) + tape.json {"walls":{"1":..},"ceiling_height",
"camera_height_m"}; wall 1 = first shot direction, clockwise (= room.json wall 0, 1, ...).
Writes <folder>/out/{room.json,layout.jpg,pano.jpg} and prints errors per scale cue.
"""
import argparse
import glob
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'worker'))
from pipelines import room_layout  # noqa: E402


def imread(p):
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)


def rel_errors(est, true):
    return [(e - t) / t for e, t in zip(est, true)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('folder')
    ap.add_argument('--horizonnet', default='C:/dev/_ext/HorizonNet')
    ap.add_argument('--cam', type=float, default=None, help='camera height (default: tape.json)')
    ap.add_argument('--pano', action='store_true', help='use folder/pano.jpg instead of stitching')
    ap.add_argument('--free', action='store_true', help='non-rectangular room (general layout)')
    a = ap.parse_args()
    tape = json.load(open(os.path.join(a.folder, 'tape.json'), encoding='utf-8'))
    cam = a.cam or tape['camera_height_m']
    room_layout.setup(a.horizonnet)
    if a.pano:
        pano, sinfo = room_layout.make_pano(None, pano=imread(os.path.join(a.folder, 'pano.jpg')))
    else:
        load = lambda sub: [imread(p) for p in sorted(glob.glob(os.path.join(a.folder, sub, '*.jpg')))]
        meta = None
        pj = os.path.join(a.folder, 'params.json')  # guided capture: per-shot pitch/roll/yaw (export_inputs)
        if os.path.exists(pj):
            prm = json.load(open(pj, encoding='utf-8'))
            meta = prm.get('shots') if prm.get('guided') else None
        pano, sinfo = room_layout.make_pano(load('up'), load('down'), meta=meta)
    room, cor_id, hinfo = room_layout.process(pano, cam, sinfo, 'free' if a.free else tape.get('shape', 'rect'))
    out = os.path.join(a.folder, 'out')
    os.makedirs(out, exist_ok=True)
    cv2.imencode('.jpg', room_layout.draw_layout(pano, cor_id))[1].tofile(os.path.join(out, 'layout.jpg'))
    cv2.imencode('.jpg', pano, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tofile(os.path.join(out, 'pano.jpg'))
    json.dump(room, open(os.path.join(out, 'room.json'), 'w', encoding='utf-8'), indent=1)

    true_w = [tape['walls'][k] for k in sorted(tape['walls'], key=int)]
    sc = room['scale']
    f_final = sc['final_factor']
    cam_only = [w / f_final for w in room['wall_lengths']]  # undo the final factor -> camera cue only
    print(json.dumps({'stitch': sinfo, 'horizon': hinfo, 'scale': sc}, ensure_ascii=False))
    print(f"polygon {room['floor_polygon']}")
    print(f"true walls {true_w}  ceiling {tape['ceiling_height']}  camera {cam}")
    rows = [('camera_height', cam_only, room['ceiling_height'] / f_final),
            ('final(+prior)', room['wall_lengths'], room['ceiling_height'])]
    if len(true_w) != len(room['wall_lengths']):
        print(f"corner count differs ({len(room['wall_lengths'])} vs {len(true_w)}): compare by hand")
    for name, walls, ceil in rows:
        e = [abs(x) for x in rel_errors(walls, true_w)] if len(true_w) == len(walls) else []
        ce = (ceil - tape['ceiling_height']) / tape['ceiling_height']
        txt = f"mean {np.mean(e) * 100:.1f}% max {np.max(e) * 100:.1f}%" if e else 'n/a'
        print(f"{name:14s} walls {[round(w, 2) for w in walls]}  wall err {txt}  ceiling {ceil:.2f} ({ce * 100:+.0f}%)")


if __name__ == '__main__':
    sys.exit(main())
