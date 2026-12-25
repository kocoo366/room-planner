"""Room mesh -> structure (rebuilt walls / floor / ceiling) + contents (existing furniture). 12/23 R3 decision.

Input: the TSDF mesh (plan frame of the reference room: metres, y up, floor near y=0, plan axes = the
HorizonNet wall axes) and the walked camera path. Steps:
  1. floor / ceiling heights = area-weighted peaks of up / down facing faces
  2. wall planes = x / z constant planes whose faces cover most of the room height (furniture is short)
  3. footprint = 10 cm plan cells with interior evidence (floor, furniture, camera path), holes filled,
     clipped by the outermost wall plane on each side (drops what was seen through windows)
  4. structure = floor, ceiling and walls rebuilt on a 10 cm grid along the footprint, each patch coloured
     from the nearest mesh vertices (holes under furniture / in glass get the surface's median colour)
  5. contents = mesh faces inside the footprint that are not near floor / ceiling / wall planes
Output: one GLB with two nodes, 'structure' and 'contents' (vertex colours), plus a small report.
"""
import numpy as np

CELL = 0.05
NEAR = 0.12  # m from a plane = part of it
SNAP_FILL = 0.5  # share of occupied cells for a wall-bounded rectangle to count as room
CLOSE = 10  # cells (0.5 m) of morphological closing on the footprint


def _peak(vals, w, lo, hi, step=0.02):
    m = (vals >= lo) & (vals <= hi)
    if not m.any():
        return None
    h, e = np.histogram(vals[m], bins=max(1, int((hi - lo) / step)), range=(lo, hi), weights=w[m])
    h = np.convolve(h, [1, 2, 3, 2, 1], 'same')
    i = int(np.argmax(h))
    return float((e[i] + e[i + 1]) / 2)


def _walls(c, n, a, axis, floor, ceil, log):
    """Candidate wall planes along one plan axis (0 = x, 2 = z): (coord, normal sign, area, height cover)."""
    k = (np.abs(n[:, axis]) > 0.85) & (c[:, 1] > floor + 0.05) & (c[:, 1] < ceil - 0.05)
    out = []
    for sgn in (1, -1):
        s = k & (np.sign(n[:, axis]) == sgn)
        if s.sum() < 50:
            continue
        lo, hi = c[s, axis].min(), c[s, axis].max()
        h, e = np.histogram(c[s, axis], bins=max(1, int((hi - lo) / 0.04)) + 1, range=(lo - 0.02, hi + 0.02), weights=a[s])
        for i in np.argsort(h)[::-1][:12]:
            if h[i] < 0.3:
                break
            x = (e[i] + e[i + 1]) / 2
            if any(abs(x - o[0]) < 0.25 and o[1] == sgn for o in out):
                continue
            on = s & (np.abs(c[:, axis] - x) < NEAR)
            ys = np.unique(((c[on, 1] - floor) / 0.1).astype(int))
            cover = len(ys) / max(1, int((ceil - floor) / 0.1))
            other = 2 - axis
            ext = np.ptp(c[on, other]) if on.any() else 0
            out.append((float(x), sgn, float(a[on].sum()), float(cover), float(ext)))
    return out


def layout_in_mesh_frame(layout: dict, ref_room_id: str, ref_room: dict):
    """Floor polygon of a (merged) 360 layout room, in the mesh frame (= the reference spot room's plan).
    A merged room lists its spots in merged_from (k quarter turns) with texture.panoramas[] in the same order;
    a spot room itself maps 1:1."""
    poly = np.asarray(layout['floor_polygon'], float)
    mf = layout.get('merged_from') or []
    cr = np.asarray(ref_room['texture']['camera_position'], float)[[0, 2]]
    if not mf:
        return poly
    i = next((j for j, m in enumerate(mf) if m['room_id'] == ref_room_id), None)
    pans = layout.get('texture', {}).get('panoramas') or []
    if i is None or i >= len(pans):
        raise RuntimeError('the layout room does not contain the reference spot')
    cm = np.asarray(pans[i]['camera_position'], float)[[0, 2]]
    k = (4 - int(mf[i]['k']) % 4) % 4
    q = poly - cm
    for _ in range(k):  # web merge.ts rot(): (x, z) -> (-z, x)
        q = np.stack([-q[:, 1], q[:, 0]], 1)
    return q + cr


def mesh_to_layout_frame(xz, layout: dict, ref_room_id: str, ref_room: dict):
    """Inverse of layout_in_mesh_frame: plan points (x, z) of the mesh frame -> the layout room's own plan."""
    xz = np.asarray(xz, float)
    mf = layout.get('merged_from') or []
    cr = np.asarray(ref_room['texture']['camera_position'], float)[[0, 2]]
    if not mf:
        return xz
    i = next((j for j, m in enumerate(mf) if m['room_id'] == ref_room_id), None)
    pans = layout.get('texture', {}).get('panoramas') or []
    if i is None or i >= len(pans):
        raise RuntimeError('the layout room does not contain the reference spot')
    cm = np.asarray(pans[i]['camera_position'], float)[[0, 2]]
    q = xz - cr
    for _ in range(int(mf[i]['k']) % 4):  # undo the (4 - k) turns of layout_in_mesh_frame
        q = np.stack([-q[:, 1], q[:, 0]], 1)
    return q + cm


def split(mesh_path: str, out_glb: str, path_xz, log=print, layout_poly=None, photos=None) -> dict:
    """photos = (work, model_txt, plan_from_sfm): with layout_poly, texture the structure from the video frames."""
    import trimesh
    from scipy import ndimage
    from scipy.spatial import cKDTree

    m = trimesh.load(mesh_path, force='mesh')
    V = np.asarray(m.vertices)
    F = np.asarray(m.faces)
    col = np.asarray(m.visual.vertex_colors)[:, :3].astype(np.float32)
    n, a, c = m.face_normals, m.area_faces, m.triangles_center
    floor = _peak(c[:, 1], a * (n[:, 1] > 0.9), -0.3, 0.5) or 0.0
    ceil = _peak(c[:, 1], a * (n[:, 1] < -0.9), 1.8, 4.0)
    if ceil is None:
        raise RuntimeError('no ceiling found in the mesh')
    H = ceil - floor
    path = np.asarray(path_xz, dtype=float).reshape(-1, 2)
    # wall planes: tall (cover >= 0.45 of the height), >= 0.8 m wide, interior side faces the camera path
    walls = []
    for axis in (0, 2):
        pi = 0 if axis == 0 else 1
        for x, sgn, area, cover, ext in _walls(c, n, a, axis, floor, ceil, log):
            if cover < 0.45 or ext < 0.8:
                continue
            side = np.sign(path[:, pi] - x)
            if len(path) and np.mean(side == sgn) < 0.5:  # most of the path must be on the interior side
                continue
            walls.append((axis, x, sgn, area, cover))
    # outermost wall per side bounds the room (the strongest among those beyond the walked path)
    box = {}
    for axis in (0, 2):
        pi = 0 if axis == 0 else 1
        for sgn in (1, -1):  # normal +1 = wall on the low side
            cand = [w for w in walls if w[0] == axis and w[2] == sgn and
                    (w[1] < path[:, pi].min() - 0.2 if sgn == 1 else w[1] > path[:, pi].max() + 0.2)]
            if cand:
                box[(axis, sgn)] = max(cand, key=lambda w: w[3])[1]
    x0 = box.get((0, 1), V[:, 0].min())
    x1 = box.get((0, -1), V[:, 0].max())
    z0 = box.get((2, 1), V[:, 2].min())
    z1 = box.get((2, -1), V[:, 2].max())
    log(f'split: floor {floor:.2f} ceiling {ceil:.2f}, box x {x0:.2f}..{x1:.2f} z {z0:.2f}..{z1:.2f}, '
        f'{len(walls)} wall planes, sides found {sorted(box)}')
    # footprint grid
    nx, nz = max(1, int(np.ceil((x1 - x0) / CELL))), max(1, int(np.ceil((z1 - z0) / CELL)))

    def cell(x, z):
        return (np.clip(((x - x0) / CELL).astype(int), 0, nx - 1), np.clip(((z - z0) / CELL).astype(int), 0, nz - 1))

    inside_box = (c[:, 0] > x0 - 0.05) & (c[:, 0] < x1 + 0.05) & (c[:, 2] > z0 - 0.05) & (c[:, 2] < z1 + 0.05)
    ev = inside_box & (c[:, 1] < floor + 1.2)  # floor and furniture faces
    occ = np.zeros((nx, nz), bool)
    i, j = cell(c[ev, 0], c[ev, 2])
    occ[i, j] = True
    if len(path):
        i, j = cell(path[:, 0], path[:, 1])
        occ[i, j] = True
    occ = ndimage.binary_closing(np.pad(occ, CLOSE), iterations=CLOSE)[CLOSE:-CLOSE, CLOSE:-CLOSE]  # bridges gaps up to ~1 m (window side)
    occ = ndimage.binary_fill_holes(occ)
    lab, nl = ndimage.label(occ)
    if nl > 1:  # keep the part the camera walked through
        pi_, pj_ = cell(path[:, 0], path[:, 1]) if len(path) else (np.array([nx // 2]), np.array([nz // 2]))
        keep = np.bincount(lab[pi_, pj_], minlength=nl + 1)
        keep[0] = 0
        occ = lab == int(np.argmax(keep))
    # snap the footprint to the wall planes: partition the plan by every wall coordinate and keep the
    # rectangles that are mostly occupied (12/23: walls followed the ragged evidence edge before)
    def cuts(axis, lo, hi, nmax):
        vs = sorted([lo, hi] + [w[1] for w in walls if w[0] == axis and lo + 0.15 < w[1] < hi - 0.15])
        out = [vs[0]]
        for v in vs[1:]:
            if v - out[-1] >= 0.15:
                out.append(v)
        out[-1] = hi
        return [min(nmax, max(0, int(round((v - lo) / CELL)))) for v in out]
    ci = cuts(0, x0, x1, nx)
    cj = cuts(2, z0, z1, nz)
    snapped = np.zeros_like(occ)
    for a0, a1 in zip(ci[:-1], ci[1:]):
        for b0, b1 in zip(cj[:-1], cj[1:]):
            if a1 > a0 and b1 > b0 and occ[a0:a1, b0:b1].mean() >= SNAP_FILL:
                snapped[a0:a1, b0:b1] = True
    if snapped.any():
        occ = snapped
    wall_check = []
    if layout_poly is not None:
        # the 360 layout (user checked) decides where the walls are; the mesh only colours and gives furniture
        import cv2
        L = np.asarray(layout_poly, float)
        x0, z0 = L[:, 0].min(), L[:, 1].min()
        x1, z1 = L[:, 0].max(), L[:, 1].max()
        nx, nz = max(1, int(np.ceil((x1 - x0) / CELL))), max(1, int(np.ceil((z1 - z0) / CELL)))
        img = np.zeros((nz, nx), np.uint8)
        cv2.fillPoly(img, [np.round((L - [x0, z0]) / CELL).astype(np.int32)], 1)
        occ = img.T.astype(bool)
        inside_box = (c[:, 0] > x0 - 0.05) & (c[:, 0] < x1 + 0.05) & (c[:, 2] > z0 - 0.05) & (c[:, 2] < z1 + 0.05)
        # how far each layout wall is from the nearest mesh wall plane facing the same way (report only)
        ccw = np.sum(L[:, 0] * np.roll(L[:, 1], -1) - np.roll(L[:, 0], -1) * L[:, 1]) > 0
        for a_, b_ in zip(L, np.roll(L, -1, 0)):
            d = b_ - a_
            if np.hypot(*d) < 0.3:
                continue
            axis = 0 if abs(d[0]) < abs(d[1]) else 2
            at = (a_[0] + b_[0]) / 2 if axis == 0 else (a_[1] + b_[1]) / 2
            nrm = np.array([-d[1], d[0]]) if ccw else np.array([d[1], -d[0]])  # interior side
            sgn = int(np.sign(nrm[0] if axis == 0 else nrm[1]))
            cand = [w[1] for w in walls if w[0] == axis and w[2] == sgn]
            off = min((x - at for x in cand), key=abs) if cand else None
            wall_check.append({'axis': 'x' if axis == 0 else 'z', 'at': round(float(at), 2), 'length': round(float(np.hypot(*d)), 2),
                               'mesh_offset_m': None if off is None or abs(off) > 1.5 else round(float(off), 2)})
        log('split: walls from the 360 layout; layout wall vs mesh plane offsets (m): '
            + ', '.join(f"{w['length']}m:{w['mesh_offset_m']}" for w in wall_check))

        def cell(x, z):
            return (np.clip(((x - x0) / CELL).astype(int), 0, nx - 1), np.clip(((z - z0) / CELL).astype(int), 0, nz - 1))
    # colours: nearest mesh vertices near each surface
    def sampler(mask_faces):
        idx = np.unique(F[mask_faces].ravel())
        if len(idx) == 0:
            return None, np.array([200, 200, 200], np.float32)
        return (cKDTree(V[idx]), idx), np.median(col[idx], 0)

    fl_s, fl_med = sampler((n[:, 1] > 0.8) & (np.abs(c[:, 1] - floor) < NEAR))
    ce_s, ce_med = sampler((n[:, 1] < -0.8) & (np.abs(c[:, 1] - ceil) < NEAR))
    wa_s, wa_med = sampler((np.abs(n[:, 1]) < 0.3) & inside_box)

    def colour(s, med, P, r):
        if s is None:
            return np.tile(med, (len(P), 1))
        tree, idx = s
        d, k = tree.query(P, k=4, distance_upper_bound=r)
        out = np.tile(med, (len(P), 1))
        ok = np.isfinite(d)
        cnt = ok.sum(1)
        kk = np.where(ok, k, 0)
        acc = (col[idx[kk]] * ok[..., None]).sum(1)
        has = cnt > 0
        out[has] = acc[has] / cnt[has, None]
        return out

    # contents: faces inside the footprint, off the planes
    fi, fj = cell(c[:, 0], c[:, 2])
    # strictly inside the grid: cell() clamps, which counted faces beyond the outer walls as inside
    in_grid = (c[:, 0] >= x0) & (c[:, 0] < x0 + nx * CELL) & (c[:, 2] >= z0) & (c[:, 2] < z0 + nz * CELL)
    inside = in_grid & occ[fi, fj]
    near_plane = (c[:, 1] < floor + 0.06) | (c[:, 1] > ceil - 0.08)
    for axis, x, sgn, area, cover in walls:
        if layout_poly is None:
            near_plane |= (np.abs(n[:, axis]) > 0.7) & (np.abs(c[:, axis] - x) < NEAR)
    # also faces hugging the footprint boundary (wall surface noise)
    dist_in = ndimage.distance_transform_edt(occ) * CELL
    near_plane |= dist_in[fi, fj] < 0.12
    near_plane |= (dist_in[fi, fj] < 0.25) & (np.abs(n[:, 1]) < 0.3)  # wall-parallel noise close to a wall
    near_plane |= c[:, 1] > min(floor + 2.1, ceil - 0.5)  # office furniture stays below ~2.1 m
    keepf = inside & ~near_plane
    # floor cells under existing furniture: the TSDF floor there is the furniture's underside / shadow
    under = np.zeros((nx, nz), bool)
    ui, uj = cell(c[keepf, 0], c[keepf, 2])
    under[ui, uj] = True
    under = ndimage.binary_dilation(under, iterations=2)
    verts, faces, cols = [], [], []

    def quads(corners, rgb):
        """corners N x 4 x 3 (CCW seen from the room) -> two triangles each, own vertices."""
        b = sum(len(v) for v in verts)
        N = len(corners)
        verts.append(corners.reshape(-1, 3))
        base = b + 4 * np.arange(N)[:, None]
        faces.append(np.concatenate([base + [0, 1, 2], base + [0, 2, 3]]))
        cols.append(np.repeat(rgb, 4, 0))

    ii, jj = np.nonzero(occ)
    cx, cz = x0 + ii * CELL, z0 + jj * CELL
    def flat(y, up):
        P = np.stack([np.stack([cx, np.full_like(cx, y), cz], 1),
                      np.stack([cx, np.full_like(cx, y), cz + CELL], 1),
                      np.stack([cx + CELL, np.full_like(cx, y), cz + CELL], 1),
                      np.stack([cx + CELL, np.full_like(cx, y), cz], 1)], 1)
        return P if up else P[:, ::-1]
    centres = np.stack([cx + CELL / 2, cz + CELL / 2], 1)
    fcol = colour(fl_s, fl_med, np.c_[centres[:, 0], np.full(len(cx), floor), centres[:, 1]], 0.15)
    fcol[under[ii, jj]] = fl_med
    quads(flat(floor, True), fcol)
    quads(flat(ceil, False), colour(ce_s, ce_med, np.c_[centres[:, 0], np.full(len(cx), ceil), centres[:, 1]], 0.15))
    # walls along footprint boundary edges, 10 cm rows
    pad = np.pad(occ, 1)
    rows = np.arange(floor, ceil, CELL)
    rh = np.minimum(rows + CELL, ceil) - rows
    edges = []  # (p0, p1) in plan, room on the left when walking p0 -> p1 seen from above (y up)
    for di, dj, e0, e1 in ((-1, 0, (0, 1), (0, 0)), (1, 0, (1, 0), (1, 1)), (0, -1, (0, 0), (1, 0)), (0, 1, (1, 1), (0, 1))):
        out = ~pad[1 + ii + di, 1 + jj + dj]
        for k in np.nonzero(out)[0]:
            edges.append(((cx[k] + e0[0] * CELL, cz[k] + e0[1] * CELL), (cx[k] + e1[0] * CELL, cz[k] + e1[1] * CELL)))
    if edges:
        E = np.array(edges)  # M x 2 x 2
        M = len(E)
        p0 = np.repeat(E[:, 0], len(rows), 0)
        p1 = np.repeat(E[:, 1], len(rows), 0)
        y0 = np.tile(rows, M)
        y1 = y0 + np.tile(rh, M)
        P = np.stack([np.c_[p0[:, 0], y0, p0[:, 1]], np.c_[p0[:, 0], y1, p0[:, 1]],
                      np.c_[p1[:, 0], y1, p1[:, 1]], np.c_[p1[:, 0], y0, p1[:, 1]]], 1)
        # face the room: flip where the normal points away from the cell centre
        nrm = np.cross(P[:, 1] - P[:, 0], P[:, 3] - P[:, 0])
        mid = P.mean(1)
        dirn = nrm[:, [0, 2]] / np.maximum(np.linalg.norm(nrm[:, [0, 2]], axis=1, keepdims=True), 1e-9)
        qi = np.floor((mid[:, 0] + dirn[:, 0] * CELL / 2 - x0) / CELL).astype(int)
        qj = np.floor((mid[:, 2] + dirn[:, 1] * CELL / 2 - z0) / CELL).astype(int)
        ok = (qi >= 0) & (qi < nx) & (qj >= 0) & (qj < nz)
        into = np.zeros(len(P), bool)
        into[ok] = occ[qi[ok], qj[ok]]
        P[~into] = P[~into][:, ::-1]
        quads(P, colour(wa_s, wa_med, P.mean(1), 0.6 if layout_poly is not None else 0.3))
    SV = np.concatenate(verts)
    SF = np.concatenate(faces)
    SC = np.concatenate(cols)
    structure = trimesh.Trimesh(SV, SF, vertex_colors=np.c_[SC, np.full(len(SC), 255)].astype(np.uint8), process=False)
    contents = m.submesh([np.nonzero(keepf)[0]], append=True) if keepf.any() else None
    if contents is not None:
        # drop small floating bits
        parts = contents.split(only_watertight=False)
        def sheet_like(p):
            a_, n_ = p.area_faces, p.face_normals
            up = a_[n_[:, 1] > 0.8].sum() / max(a_.sum(), 1e-9)
            tall = p.bounds[1, 1] >= min(floor + 2.1, ceil - 0.5) - 0.1 and p.bounds[0, 1] < floor + 0.3
            # floor-to-top sheets with few tops = window reflections / wall pieces (12/23 CEO office)
            return tall and up < 0.12 and p.area > 2.0

        def trim_sheet(p):
            """A tall sheet that still has real tops (fridge, desk, plants merged with a badly placed window behind
            them, 12/23 CEO office): keep what lies below its top surfaces, drop the sheet above. No tops -> drop."""
            a_, n_, c_ = p.area_faces, p.face_normals, p.triangles_center
            tops = n_[:, 1] > 0.8
            if a_[tops].sum() < 0.2:
                return []
            ys = c_[tops, 1]
            o = np.argsort(ys)
            cum = np.cumsum(a_[tops][o])
            top_y = ys[o][np.searchsorted(cum, 0.9 * cum[-1])]
            keep = c_[:, 1] < top_y + 0.1
            if not keep.any():
                return []
            sub = p.submesh([np.nonzero(keep)[0]], append=True).split(only_watertight=False)
            return [q for q in sub if q.area > 0.02 and not sheet_like(q)]

        big = sorted(parts, key=lambda p: -p.area)
        for p in big[:6]:
            log(f'  part {p.area:.1f} m2 x {p.bounds[0,0]:.2f}..{p.bounds[1,0]:.2f} y {p.bounds[0,1]:.2f}..{p.bounds[1,1]:.2f} z {p.bounds[0,2]:.2f}..{p.bounds[1,2]:.2f} sheet {sheet_like(p)}')
        kept, dropped, trimmed = [], [], []
        for p in parts:
            if p.area <= 0.02:
                continue
            if not sheet_like(p):
                kept.append(p)
                continue
            t_ = trim_sheet(p)
            (trimmed if t_ else dropped).append(round(float(p.area), 1))
            kept += t_
            import os as _os
            if _os.environ.get('SPLIT_DUMP'):
                p.export(_os.path.join(_os.environ['SPLIT_DUMP'], f'sheet_{len(dropped) + len(trimmed)}.ply'))
        if dropped:
            log(f'split: dropped tall sheet-like parts (m2): {dropped}')
        if trimmed:
            log(f'split: sheet-like parts with furniture tops, kept below the tops (m2): {trimmed}')
        parts = kept
        contents = trimesh.util.concatenate(parts) if parts else None
    scene = trimesh.Scene()
    textured = None
    if photos is not None and layout_poly is not None:
        from . import texture
        # wall_check lists the layout walls in outline order, skipping < 0.3 m edges: map back by position
        L_ = np.asarray(layout_poly, float)
        offs, k_ = {}, 0
        for i_, (a_, b_) in enumerate(zip(L_, np.roll(L_, -1, 0))):
            if np.hypot(*(b_ - a_)) < 0.3:
                continue
            if k_ < len(wall_check):
                offs[i_] = wall_check[k_]['mesh_offset_m']
            k_ += 1
        if len(photos) > 5 and photos[5]:  # defurnished tripod panos (12/24): empty-room textures from the photos
            textured = texture.build_panos(photos[1], photos[2], layout_poly, floor, ceil, photos[3], photos[5], log,
                                           video=(photos[0], mesh_path, contents))
        else:
            textured = texture.build(photos[0], photos[1], photos[2], mesh_path, layout_poly, floor, ceil, log, offs,
                                     photos[3] if len(photos) > 3 else (), photos[4] if len(photos) > 4 else None, contents)
    if textured:
        for name, tm in textured:
            scene.add_geometry(tm, node_name=name, geom_name=name)
    else:
        scene.add_geometry(structure, node_name='structure', geom_name='structure')
    if contents is not None:
        scene.add_geometry(contents, node_name='contents', geom_name='contents')
    scene.export(out_glb)
    import os
    return {'floor_y': round(floor, 3), 'ceiling_y': round(ceil, 3), 'height_m': round(H, 3),
            'box': [round(x0, 2), round(z0, 2), round(x1, 2), round(z1, 2)], 'sides_found': len(box),
            'footprint_m2': round(float(occ.sum()) * CELL * CELL, 1),
            'walls': [{'axis': 'x' if w[0] == 0 else 'z', 'at': round(w[1], 2), 'normal': w[2], 'cover': round(w[4], 2)} for w in walls],
            'structure_tris': len(structure.faces), 'contents_tris': 0 if contents is None else len(contents.faces),
            'walls_from': 'layout' if layout_poly is not None else 'mesh', 'wall_check': wall_check,
            'glb_mb': round(os.path.getsize(out_glb) / 1e6, 2), 'occ': occ, 'origin': (x0, z0)}
