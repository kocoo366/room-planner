"""T10 (M6): AI Hub 048 (실내 공간 3D 종합) office labels -> small JSON priors.

Reads only the per-element label JSONs (bbox, label, room_name) of the unzipped TL6.S06 folder
(no OBJ/RVT, no point clouds) and writes:
  data/derived/furniture_dims.json  per category: median w/d/h (m) + p25/p75 + n   (web defaults, S2)
  data/derived/room_priors.json     ceiling height distribution per room, door height  (M2 scale cue)
Conventions (CLAUDE.md section 5): 048 is Z-up, meters. size = bboxMax - bboxMin; w = max(dx, dy), d = min(dx, dy), h = dz.
Ceiling height of a room = min z of its ceiling elements (O_103) - max z of its floor elements (O_101), same room_name.

Usage: python scripts/aihub_048_stats.py ["<...>/라벨링데이터/TL6.S06"]
"""
import glob
import json
import os
import sys
from collections import Counter, defaultdict

import numpy as np

DEFAULT_DIR = r"C:\dev\aihub-data\048.실내 공간 3D 종합 데이터\01.데이터\1.Training\라벨링데이터\TL6.S06"
OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "derived")
LABEL_MAP = {"Desk": "desk", "Table": "table", "Chair": "chair", "Storage closet": "storage", "Sofa": "sofa", "Partition": "partition"}
# plausible single-piece office furniture (drops merged desk clusters / scan noise); widths in m
LIMITS = {"desk": (0.6, 2.4), "table": (0.5, 3.6), "chair": (0.35, 1.0), "storage": (0.3, 2.5), "sofa": (0.6, 3.0), "partition": (0.4, 3.0)}
CEIL_RANGE = (2.0, 5.0)


def pct(a, q):
    return round(float(np.percentile(a, q)), 3)


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DIR
    spaces = sorted(d for d in glob.glob(os.path.join(root, "S_06_*")) if os.path.isdir(d))
    labels = Counter()
    descs = Counter()
    sizes = defaultdict(list)
    dropped = Counter()
    floors = defaultdict(list)  # (space, room) -> floor top z
    ceils = defaultdict(list)  # (space, room) -> ceiling bottom z
    doors = []
    n_files = 0
    for sp in spaces:
        sid = os.path.basename(sp)
        head = os.path.join(sp, sid + ".json")
        if os.path.isfile(head):
            with open(head, encoding="utf-8") as f:
                descs[json.load(f)["PCD_SP_Info"].get("description")] += 1
        for p in glob.glob(os.path.join(sp, "O_*", "*", "O_*", "*.json")):
            n_files += 1
            with open(p, encoding="utf-8") as f:
                o = json.load(f)["object"]
            lo, hi = np.array(o["bboxMin"], float), np.array(o["bboxMax"], float)
            dx, dy, dz = hi - lo
            cid, label, room = o.get("category_id"), o.get("label"), o.get("room_name")
            labels[f"{cid} {label}"] += 1
            key = (sid, room)
            if cid == "O_101":
                floors[key].append(hi[2])
            elif cid == "O_103":
                ceils[key].append(lo[2])
            elif cid == "O_201" and 1.6 < dz < 3.5:
                doors.append(dz)  # door w/d include swing -> height only
            cat = LABEL_MAP.get(label)
            if cat:
                w, d, h = max(dx, dy), min(dx, dy), dz
                lo_w, hi_w = LIMITS[cat]
                # axis-aligned bbox of a rotated thin panel inflates d -> keep only near-axis-aligned partitions
                thin_ok = cat != "partition" or d <= 0.15
                if lo_w <= w <= hi_w and 0.02 <= d and 0.2 <= h <= 2.6 and thin_ok:
                    sizes[cat].append((w, d, h))
                else:
                    dropped[cat] += 1

    furn = {}
    for cat in LABEL_MAP.values():
        a = np.array(sizes[cat])
        if not len(a):
            continue
        furn[cat] = {"w": pct(a[:, 0], 50), "d": pct(a[:, 1], 50), "h": pct(a[:, 2], 50), "n": int(len(a)), "dropped": int(dropped[cat]),
                     "p25": [pct(a[:, i], 25) for i in range(3)], "p75": [pct(a[:, i], 75) for i in range(3)]}
    ch = []
    for key in floors.keys() & ceils.keys():
        v = min(ceils[key]) - max(floors[key])
        if CEIL_RANGE[0] <= v <= CEIL_RANGE[1]:
            ch.append(v)
    ch = np.array(ch)
    src = {"dataset": "AI Hub 048 실내 공간 3D 종합 데이터", "subset": "TL6.S06 (Office)", "spaces": len(spaces), "label_files": n_files}
    priors = {
        "source": src,
        "ceiling_height": {"median": pct(ch, 50), "p10": pct(ch, 10), "p25": pct(ch, 25), "p75": pct(ch, 75), "p90": pct(ch, 90),
                           "std_log": round(float(np.std(np.log(ch))), 4), "n_rooms": int(len(ch))},
        "door_height": {"median": pct(doors, 50), "n": len(doors)} if doors else None,
    }
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "furniture_dims.json"), "w", encoding="utf-8") as f:
        json.dump({"source": src, "convention": "m; w = max(dx,dy), d = min(dx,dy), h = dz; median", "categories": furn}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT_DIR, "room_priors.json"), "w", encoding="utf-8") as f:
        json.dump(priors, f, ensure_ascii=False, indent=1)

    print(f"spaces {len(spaces)} ({dict(descs)}), label files {n_files}")
    print("labels:", ", ".join(f"{k}:{v}" for k, v in labels.most_common(30)))
    for cat, v in furn.items():
        print(f"  {cat:9s} n={v['n']:4d} (dropped {v['dropped']:3d})  w {v['w']:.2f}  d {v['d']:.2f}  h {v['h']:.2f}")
    print(f"ceiling: {priors['ceiling_height']}")
    print(f"door: {priors['door_height']}")


if __name__ == "__main__":
    sys.exit(main())
