"""Method 1 vs method 3 (12/24): build the room mesh from 3DGS depth (Brush export-depth) with the same TSDF as
method 1, then measure both meshes against the checked room outline.

  python scripts/mesh_compare.py --tag ceo --depth-dir <work>/gs_depth --layout-room <room id> [--skip-build]

Writes <work>/mesh_gs.glb and <work>/mesh_compare.json. Both meshes are in the reference spot plan frame (floor
y ~ 0). Numbers per mesh:
  wall_cover   share of the outline's wall area (10 cm grid, 0.3 m above the floor .. 0.3 m below the ceiling)
               that has mesh within 10 cm: holes in the walls
  wall_dev     median / p90 distance of mesh points near a wall (< 0.4 m) to that wall line: wall sharpness
  outside      share of mesh points more than 0.3 m outside the outline: noise / see-through
  floor_sd     spread (std) of the floor height in metres: floor flatness
  ceiling_y    median ceiling height vs the room's ceiling
  between      nearest distance from method 3 points to method 1 (median / p90)
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'worker'))
from pipelines.recon import align, mesh as mesh_mod, sfm, split as split_mod  # noqa: E402

N = 300_000


def seg_dist(P, poly):
    """distance of plan points P (n, 2) to the closest outline edge, and inside flag"""
    best = np.full(len(P), np.inf)
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        d = b - a
        t = np.clip(((P - a) @ d) / max(d @ d, 1e-12), 0, 1)
        best = np.minimum(best, np.linalg.norm(P - a - t[:, None] * d, axis=1))
    x, z = P[:, 0], P[:, 1]
    inside = np.zeros(len(P), bool)
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, zi = poly[i]
        xj, zj = poly[j]
        inside ^= ((zi > z) != (zj > z)) & (x < (xj - xi) * (z - zi) / (zj - zi + 1e-12) + xi)
        j = i
    return best, inside


def measure(path, poly, ceil):
    import trimesh
    from scipy.spatial import cKDTree
    m = trimesh.load(path, force='mesh')
    P, _ = trimesh.sample.sample_surface(m, N, seed=0)
    dist, inside = seg_dist(P[:, [0, 2]], poly)
    mid = (P[:, 1] > 0.3) & (P[:, 1] < ceil - 0.3)
    near = mid & (dist < 0.4)
    floor = (P[:, 1] < 0.25) & inside & (dist > 0.3)
    top = (P[:, 1] > ceil - 0.4) & inside & (dist > 0.3)
    # wall grid
    tree = cKDTree(P)
    g = []
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        L = float(np.linalg.norm(b - a))
        for s_ in np.arange(0.05, L, 0.1):
            q = a + (b - a) * s_ / L
            for y in np.arange(0.35, ceil - 0.3, 0.1):
                g.append((q[0], y, q[1]))
    g = np.asarray(g)
    cover = float((tree.query(g, k=1)[0] < 0.10).mean()) if len(g) else None
    return P, {
        'triangles': int(len(m.faces)),
        'wall_cover': round(cover, 3) if cover is not None else None,
        'wall_dev_median': round(float(np.median(dist[near])), 3) if near.any() else None,
        'wall_dev_p90': round(float(np.percentile(dist[near], 90)), 3) if near.any() else None,
        'outside': round(float(((~inside) & (dist > 0.3)).mean()), 3),
        'floor_sd': round(float(np.std(P[floor, 1])), 3) if floor.sum() > 100 else None,
        'ceiling_y': round(float(np.median(P[top, 1])), 3) if top.sum() > 100 else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', required=True)
    ap.add_argument('--depth-dir', required=True)
    ap.add_argument('--layout-room', required=True)
    ap.add_argument('--skip-build', action='store_true', help='mesh_gs.glb exists: only measure')
    a = ap.parse_args()
    work = os.path.join(os.environ.get('RP_RECON_DIR', 'C:/dev/rp-data/recon'), a.tag)
    res = json.load(open(os.path.join(work, 'result_global.json'), encoding='utf-8'))
    txt = sfm.best_model(os.path.join(work, 'sparse_global')) if hasattr(sfm, 'best_model') else None
    if txt is None:
        sp = os.path.join(work, 'sparse_global')
        cands = [os.path.join(sp, d) for d in os.listdir(sp) if d.endswith('_txt')]
        txt = max(cands, key=lambda c: sum(1 for l in open(os.path.join(c, 'images.txt'), encoding='utf-8') if not l.startswith('#')))
    out = os.path.join(work, 'mesh_gs.glb')
    build = None
    if not a.skip_build:
        spots = [k for k, v in res.get('spots', {}).items() if v.get('pose_ok')]
        build = mesh_mod.build(work, txt, res['plan_from_sfm'], res['ceiling_m'], out, spots=spots, depth_dir=a.depth_dir)
        print('built', json.dumps(build, ensure_ascii=False))
    ref_id = res['spots'][res['reference_spot']]['room_id']
    rooms = align.fetch_rooms([a.layout_room, ref_id])
    poly = split_mod.layout_in_mesh_frame(rooms[a.layout_room], ref_id, rooms[ref_id])
    ceil = float(rooms[a.layout_room]['ceiling_height'])
    from scipy.spatial import cKDTree
    P1, m1 = measure(os.path.join(work, 'mesh.glb'), poly, ceil)
    P3, m3 = measure(out, poly, ceil)
    d31 = cKDTree(P1).query(P3, k=1)[0]
    out_json = {'room_ceiling': ceil, 'method1_moge': m1, 'method3_3dgs': m3,
                'between_m3_to_m1': {'median': round(float(np.median(d31)), 3), 'p90': round(float(np.percentile(d31, 90)), 3)},
                'build_method3': build}
    json.dump(out_json, open(os.path.join(work, 'mesh_compare.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps(out_json, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
