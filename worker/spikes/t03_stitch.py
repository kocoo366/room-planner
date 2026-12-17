"""T03 spike CLI (core moved to worker/pipelines/stitch.py at T07).

Usage: python worker/spikes/t03_stitch.py captures/room1b [--out pano.jpg] [--width 2048]
"""
import argparse
import glob
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pipelines.stitch import PITCHES, stitch_rows  # noqa: E402


def load(folder, sub):
    return [cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR) for p in sorted(glob.glob(os.path.join(folder, sub, "*.jpg")))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--out", default=None)
    ap.add_argument("--width", type=int, default=2048)
    ap.add_argument("--pitches", type=float, nargs="+", default=PITCHES)
    a = ap.parse_args()
    pano, _ = stitch_rows(load(a.folder, "up"), load(a.folder, "down"), width=a.width, pitches=a.pitches)
    out = a.out or os.path.join(a.folder, "pano_stitched.jpg")
    cv2.imencode(".jpg", pano, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tofile(out)  # unicode-safe
    print(f"wrote {out}")


if __name__ == "__main__":
    sys.exit(main())
