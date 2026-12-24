"""3DGS option (12/24, P2/R3): crop a Brush PLY trained on our SfM (splat_prepare.py) to the room.

  python scripts/splat_crop.py --tag ceo --ply <export_15000.ply> --layout-room <room id> [--margin 0.5 --margin-up 0.4]

The splats stay in SfM units (no rewrite of rotations / SH); the script only drops splats outside the room
(floor polygon + margin, floor .. ceiling) and gives the 4x4 matrix SfM -> the layout room's plan (metres, floor
y 0, same frame as room.mesh). The web puts that matrix on the splat object. Chain = upload_mesh's:
plan_from_sfm (align) -> split.mesh_to_layout_frame (quarter turns + shift) -> y -= split floor.
Output: <work>/splat_crop.ply + splat_crop.json {matrix, kept, total, ...}.
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'worker'))
from pipelines.recon import align, split as split_mod  # noqa: E402


def layout_matrix(res, layout_id):
    """4x4: SfM world -> layout room plan (x, y up from the floor, z), metres."""
    ref_id = res['spots'][res['reference_spot']]['room_id']
    rooms = align.fetch_rooms([layout_id, ref_id])
    layout, ref = rooms[layout_id], rooms[ref_id]
    M = np.eye(4)
    M[:3, :4] = np.asarray(res['plan_from_sfm'], float)
    # mesh_to_layout_frame is affine in (x, z): find it from three points
    base = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
    out = split_mod.mesh_to_layout_frame(base, layout, ref_id, ref)
    A = np.eye(4)
    A[0, 0], A[0, 2], A[0, 3] = out[1, 0] - out[0, 0], out[2, 0] - out[0, 0], out[0, 0]
    A[2, 0], A[2, 2], A[2, 3] = out[1, 1] - out[0, 1], out[2, 1] - out[0, 1], out[0, 1]
    A[1, 3] = -float(res.get('split', {}).get('floor_y', 0.0))
    return A @ M, layout


def read_ply(path):
    with open(path, 'rb') as f:
        header = []
        while True:
            line = f.readline().decode('ascii', 'replace').strip()
            header.append(line)
            if line == 'end_header':
                break
        n, props, fmt = 0, [], 'binary_little_endian'
        for l in header:
            p = l.split()
            if p[:2] == ['element', 'vertex']:
                n = int(p[2])
            elif p[:1] == ['property'] and len(p) == 3:
                props.append((p[2], {'float': '<f4', 'float32': '<f4', 'double': '<f8', 'uchar': 'u1', 'uint8': 'u1',
                                     'int': '<i4', 'uint': '<u4', 'short': '<i2', 'ushort': '<u2'}[p[1]]))
            elif p[:1] == ['format']:
                fmt = p[1]
        if fmt != 'binary_little_endian':
            sys.exit(f'unsupported PLY format {fmt}')
        data = np.fromfile(f, dtype=np.dtype(props), count=n)
    return header, data


def write_ply(path, header, data):
    out = [l if not l.startswith('element vertex') else f'element vertex {len(data)}' for l in header]
    with open(path, 'wb') as f:
        f.write(('\n'.join(out) + '\n').encode('ascii'))
        data.tofile(f)


def inside(poly, x, z):
    poly = np.asarray(poly, float)
    c = np.zeros(len(x), bool)
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, zi = poly[i]
        xj, zj = poly[j]
        hit = ((zi > z) != (zj > z)) & (x < (xj - xi) * (z - zi) / (zj - zi + 1e-12) + xi)
        c ^= hit
        j = i
    return c


def near_edges(poly, x, z, margin):
    poly = np.asarray(poly, float)
    best = np.full(len(x), np.inf)
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        d = b - a
        t = np.clip(((x - a[0]) * d[0] + (z - a[1]) * d[1]) / max(d @ d, 1e-12), 0, 1)
        best = np.minimum(best, np.hypot(x - a[0] - t * d[0], z - a[1] - t * d[1]))
    return best <= margin


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', required=True)
    ap.add_argument('--ply', required=True)
    ap.add_argument('--layout-room', required=True)
    # 12/24 user: 0.15 m cut the window frames / outside view and the top of the ceiling (black holes) -> wider
    ap.add_argument('--margin', type=float, default=0.5, help='kept outside the walls (m)')
    ap.add_argument('--margin-up', type=float, default=0.4, help='kept above the ceiling (m)')
    ap.add_argument('--margin-down', type=float, default=0.2, help='kept below the floor (m)')
    ap.add_argument('--check-only', action='store_true', help='only map the SfM points and print the room fit')
    a = ap.parse_args()
    work = os.path.join(os.environ.get('RP_RECON_DIR', 'C:/dev/rp-data/recon'), a.tag)
    res = json.load(open(os.path.join(work, 'result_global.json'), encoding='utf-8'))
    T, layout = layout_matrix(res, a.layout_room)
    poly = layout['floor_polygon']
    ceil = float(layout['ceiling_height'])
    header, data = read_ply(a.ply)
    P = np.stack([data['x'], data['y'], data['z']], 1).astype(float)
    Q = P @ T[:3, :3].T + T[:3, 3]
    keep = (inside(poly, Q[:, 0], Q[:, 2]) | near_edges(poly, Q[:, 0], Q[:, 2], a.margin)) \
        & (Q[:, 1] > -a.margin_down) & (Q[:, 1] < ceil + a.margin_up)
    xs, zs = np.asarray(poly)[:, 0], np.asarray(poly)[:, 1]
    info = {'matrix': T.round(6).tolist(), 'kept': int(keep.sum()), 'total': len(P), 'margin': a.margin, 'margin_up': a.margin_up, 'margin_down': a.margin_down,
            'room_box': [[float(xs.min()), 0, float(zs.min())], [float(xs.max()), ceil, float(zs.max())]],
            'kept_box_p1_p99': [np.percentile(Q[keep], 1, 0).round(2).tolist(), np.percentile(Q[keep], 99, 0).round(2).tolist()] if keep.any() else None,
            'source': os.path.basename(a.ply), 'layout_room': a.layout_room}
    # floor check (12/25: furniture looked a bit afloat in the 3DGS view): where is the splat floor in the room
    # frame? densest height among splats inside the room, away from the walls, within -0.3 .. 0.3 m
    fl = inside(poly, Q[:, 0], Q[:, 2]) & ~near_edges(poly, Q[:, 0], Q[:, 2], 0.3) & (np.abs(Q[:, 1]) < 0.3)
    if fl.sum() > 1000:
        hist, edges = np.histogram(Q[fl, 1], bins=60, range=(-0.3, 0.3))
        info['floor_peak_m'] = round(float((edges[hist.argmax()] + edges[hist.argmax() + 1]) / 2), 3)
        info['floor_splats'] = int(fl.sum())
    print(json.dumps(info, ensure_ascii=False))
    if a.check_only:
        return
    write_ply(os.path.join(work, 'splat_crop.ply'), header, data[keep])
    json.dump(info, open(os.path.join(work, 'splat_crop.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f"kept {info['kept']:,} / {info['total']:,} splats -> {os.path.join(work, 'splat_crop.ply')}")


if __name__ == '__main__':
    main()
