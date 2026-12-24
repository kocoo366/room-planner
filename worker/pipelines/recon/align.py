"""SfM model -> room plan: up, scale (tripod height), and each spot's quarter turns + shift for the merge.

Plan angle convention (web merge.ts / worker): alpha(d) = atan2(d.x, -d.z); pano lon 0 = texture.pano_forward,
lon grows to the right. Rig (cubemap.py): lon = atan2(x, z), so "right" of forward z is z x up.
"""
import math
import os
import time

import numpy as np


def _unit(v):
    return v / (np.linalg.norm(v) + 1e-12)


def _wrap(a):
    return (a + 180.0) % 360.0 - 180.0


def _client(service=False):
    """service=True: the service key from worker/.env first (storage writes to outputs need it; anon may not)."""
    root = os.path.join(os.path.dirname(__file__), '..', '..', '..')
    env = {}
    # web/.env (dev PC) or worker/.env (laptop worker); values are only passed to the client, never printed
    for p in (os.path.join(root, 'web', '.env'), os.path.join(root, 'worker', '.env')):
        if os.path.exists(p):
            for line in open(p, encoding='utf-8'):
                if '=' in line and not line.startswith('#'):
                    k, v = line.strip().split('=', 1)
                    env.setdefault(k, v.strip('"\''))
    url = env.get('VITE_SUPABASE_URL') or env.get('SUPABASE_URL')
    key = (env.get('SUPABASE_SERVICE_KEY') or env.get('VITE_SUPABASE_ANON_KEY')) if service else \
        (env.get('VITE_SUPABASE_ANON_KEY') or env.get('SUPABASE_SERVICE_KEY'))
    if not (url and key):
        return None
    from supabase import create_client
    return create_client(url, key)


def fetch_rooms(ids: list[str]) -> dict:
    if not ids:
        return {}
    sb = _client()
    if sb is None:
        print('no Supabase settings (web/.env or worker/.env): --rooms comparison skipped')
        return {}
    rows = sb.table('rooms').select('id,name,room').in_('id', ids).execute().data
    return {r['id']: r['room'] for r in rows}


def layers(h: np.ndarray, below: float):
    """(floor, ceiling) heights from sparse points inside the room footprint (heights along up).
    Ceiling = the dominant layer above the cameras (tile/plain ceilings still give many points).
    Floor = the LOWEST local peak under the cameras with >= 0.3 % of the points: desk tops make a much
    bigger layer (12/22 CEO office: desks 1546 pts vs floor 182), so "biggest layer below" is wrong."""
    above = h[h > below]
    if len(above) < 50 or (h < below).sum() < 50:
        return None, None
    c_cnt, c_ed = np.histogram(above, 40)
    ceil = float(np.median(above[(above >= c_ed[c_cnt.argmax()]) & (above < c_ed[c_cnt.argmax() + 1])]))
    span = ceil - np.percentile(h, 0.2)
    bw = span / 80
    lo = np.percentile(h, 0.2)
    edges = np.arange(lo, below, bw)
    cnt, _ = np.histogram(h, edges)
    sm = np.convolve(cnt, [1, 1, 1], 'same')
    need = max(20, 0.003 * len(h))
    for i in range(1, len(sm) - 1):
        if sm[i] >= need and sm[i] >= sm[i - 1] and sm[i] >= sm[i + 1]:
            sel = h[(h >= edges[i - 1]) & (h < edges[i + 2])]
            return float(np.median(sel)), ceil
    return None, ceil


SCALE_TOL = 0.10  # own tripod-height scale vs the median
TURN_TOL = 3.0    # deg off the nearest quarter turn (HorizonNet plans are axis-aligned)
PATH_STEP = 0.3   # m between kept points of the walked path
PATH_MAX = 600


def solve(poses: dict, points: np.ndarray, video: list[str], spots: list[str], tripod: float, room_ids: list[str]) -> dict:
    vids = [v for v in video if v in poses]
    up = _unit(sum(poses[v][0].T @ np.array([0.0, -1.0, 0.0]) for v in vids))
    tilt = [math.degrees(math.acos(np.clip(poses[v][0].T @ np.array([0.0, -1.0, 0.0]) @ up, -1, 1))) for v in vids]
    out = {'up_spread_deg': {'median': round(float(np.median(tilt)), 2), 'max': round(float(np.max(tilt)), 2)}}

    reg = [s for s in spots if s in poses]
    if not reg:
        out['error'] = 'no spot registered'
        return out
    e1 = _unit(np.cross(up, np.array([1.0, 0.0, 0.0])) if abs(up[0]) < 0.9 else np.cross(up, np.array([0.0, 0.0, 1.0])))
    e2 = np.cross(e1, up)
    horiz = lambda c: np.array([c @ e1, c @ e2])  # noqa: E731
    # points inside the walked area (+1 unit): drops the view through the windows
    hc = np.array([horiz(poses[v][1]) for v in vids] + [horiz(poses[s][1]) for s in reg])
    hp = points[:, :3] @ np.stack([e1, e2], 1)
    inb = np.all((hp > hc.min(0) - 1) & (hp < hc.max(0) + 1), 1)
    h_pts = points[inb, :3] @ up
    cam_h = {s: float(poses[s][1] @ up) for s in reg}
    floor, ceil = layers(h_pts, min(cam_h.values()))
    if floor is None:
        out['error'] = 'floor not found'
        return out
    scales = {s: tripod / (cam_h[s] - floor) for s in reg}  # metres per SfM unit
    scale = float(np.median(list(scales.values())))
    out['scale_m_per_unit'] = round(scale, 4)
    out['scale_spread_pct'] = round(100 * (max(scales.values()) - min(scales.values())) / scale, 1)
    out['ceiling_m'] = round((ceil - floor) * scale, 3)
    out['video_camera_height_m'] = round(float(np.median([poses[v][1] @ up for v in vids]) - floor) * scale, 2)
    phi = lambda w: math.degrees(math.atan2(w @ e2, w @ e1))  # noqa: E731
    theta = {s: phi(poses[s][0].T @ np.array([0.0, 0.0, 1.0])) for s in reg}

    rooms = fetch_rooms(room_ids) if room_ids else {}
    by_spot = dict(zip(spots, room_ids))
    ref = next((s for s in reg if by_spot.get(s) in rooms), None)
    spot_out = {}
    for s in reg:
        d = (horiz(poses[s][1]) - horiz(poses[reg[0]][1])) * scale
        spot_out[s] = {'height_units': round(cam_h[s] - floor, 4), 'scale': round(scales[s], 4),
                       'heading_deg': round(theta[s], 2), 'offset_from_first_m': [round(float(v), 3) for v in d]}
    if ref:
        rr = rooms[by_spot[ref]]
        fr = rr['texture']['pano_forward']
        beta_r = math.degrees(math.atan2(fr[0], -fr[1]))
        cr = rr['texture']['camera_position']
        for s in reg:
            rm = rooms.get(by_spot.get(s))
            if rm is None:
                continue
            f = rm['texture']['pano_forward']
            beta = math.degrees(math.atan2(f[0], -f[1]))
            turn = _wrap(theta[s] - theta[ref] + beta_r - beta)
            k = int(round(turn / 90.0)) % 4
            # spot camera in the reference plan: world offset -> plan direction alpha_r = phi - theta_r + beta_r
            dw = (horiz(poses[s][1]) - horiz(poses[ref][1])) * scale
            a = math.radians(math.degrees(math.atan2(dw[1], dw[0])) - theta[ref] + beta_r)
            dist = float(np.hypot(*dw))
            target = (cr[0] + dist * math.sin(a), cr[2] - dist * math.cos(a))
            c = rm['texture']['camera_position']
            x, z = c[0], c[2]
            for _ in range(k):
                x, z = -z, x
            spot_out[s].update({'room_id': by_spot[s], 'k': k, 'turn_deg': round(turn, 2),
                                'turn_residual_deg': round(_wrap(turn - 90 * k), 2),
                                'dx': round(target[0] - x, 3), 'dz': round(target[1] - z, 3),
                                'camera_in_ref_plan': [round(target[0], 3), round(target[1], 3)]})
        out['reference_spot'] = ref
        # the walked video path in the reference plan (12/23): the merged room must cover it, which places
        # spots whose photos did not register (lounge main room) between the arms instead of anywhere
        def to_ref(w):
            dw = (horiz(w) - horiz(poses[ref][1])) * scale
            a = math.radians(math.degrees(math.atan2(dw[1], dw[0])) - theta[ref] + beta_r)
            dist = float(np.hypot(*dw))
            return (cr[0] + dist * math.sin(a), cr[2] - dist * math.cos(a))
        path = []
        for v in vids:
            q = to_ref(poses[v][1])
            if not path or math.hypot(q[0] - path[-1][0], q[1] - path[-1][1]) >= PATH_STEP:
                path.append(q)
        out['path_in_ref_plan'] = [[round(x, 2), round(z, 2)] for x, z in path[:PATH_MAX]]
        # SfM world -> reference room plan (metres, y up from the floor) as one 3x4 similarity, for the room
        # mesh: px = cr0 + s((w.e2 - h1)cos d + (w.e1 - h0)sin d), pz = cr2 - s((w.e1 - h0)cos d - (w.e2 - h1)sin d)
        d = math.radians(beta_r - theta[ref])
        h0, h1 = horiz(poses[ref][1])
        cd, sd = math.cos(d), math.sin(d)
        M = np.zeros((3, 4))
        M[0, :3] = scale * (cd * e2 + sd * e1)
        M[0, 3] = cr[0] - scale * (cd * h1 + sd * h0)
        M[1, :3] = scale * up
        M[1, 3] = -scale * floor
        M[2, :3] = -scale * (cd * e1 - sd * e2)
        M[2, 3] = cr[2] + scale * (cd * h0 - sd * h1)
        out['plan_from_sfm'] = M.round(6).tolist()
    # a spot registered in the wrong place (12/23 lounge main room: two photos from opposite corners came out
    # 1.9 m apart; one had 25 % off scale, the other a 5.3 deg turn residual) must not seed the merge
    for s, v in spot_out.items():
        why = []
        if abs(v['scale'] / scale - 1) > SCALE_TOL:
            why.append(f"scale {100 * (v['scale'] / scale - 1):+.0f} %")
        if 'turn_residual_deg' in v and abs(v['turn_residual_deg']) > TURN_TOL:
            why.append(f"turn {v['turn_residual_deg']:+.1f} deg")
        v['pose_ok'] = not why
        if why:
            v['rejected'] = ', '.join(why)
    ok = [scales[s] for s in reg if spot_out[s]['pose_ok']]
    if len(ok) >= 2:
        out['scale_spread_ok_pct'] = round(100 * (max(ok) - min(ok)) / scale, 1)
    out['spots'] = spot_out
    return out


def room_check(room: dict) -> dict:
    """What a recon_pose depends on (12/24): outline size and corner count, camera position and heading. The web
    merge (merge.ts reconKnown) compares it with the room as it is now (2 cm / 0.01) and falls back to the photo
    match / walls when the room was edited or re-read after the pose was published."""
    P = np.asarray(room['floor_polygon'], float)
    t = room.get('texture') or {}
    c = t.get('camera_position') or [0, 0, 0]
    return {'n': int(len(P)), 'size': [round(float(v), 3) for v in P.max(0) - P.min(0)],
            'cam': [round(float(c[0]), 3), round(float(c[2]), 3)],
            'fwd': [round(float(v), 4) for v in (t.get('pano_forward') or [0, -1])]}


def publish(res: dict, tag: str) -> list[str]:
    """Write each registered spot's pose into its room (room.recon_pose, contract addition 12/23) so the web merge
    starts from it. Relative to the reference spot's room, same convention as the merge (k quarter turns, dx/dz)."""
    ref_spot = res.get('reference_spot')
    if not ref_spot:
        return []
    sb = _client()
    if sb is None:
        raise RuntimeError('no Supabase settings (worker/.env or web/.env)')
    ref_id = res['spots'][ref_spot]['room_id']
    if not res['spots'][ref_spot].get('pose_ok', True):
        raise RuntimeError(f'reference spot {ref_spot} was rejected ({res["spots"][ref_spot].get("rejected")}): nothing published')
    done = []
    for s, v in res['spots'].items():
        if 'room_id' not in v:
            continue
        if not v.get('pose_ok', True):
            # drop a pose written by an earlier run, the merge then uses the photo match / walls for this spot
            row = sb.table('rooms').select('room').eq('id', v['room_id']).single().execute().data
            if 'recon_pose' in row['room']:
                room = {k: x for k, x in row['room'].items() if k != 'recon_pose'}
                sb.table('rooms').update({'room': room}).eq('id', v['room_id']).execute()
            print(f'  {s}: not published ({v["rejected"]})')
            continue
        pose = {'source': 'video_sfm', 'tag': tag, 'ref_room_id': ref_id,
                **({'path': res['path_in_ref_plan']} if s == ref_spot and 'path_in_ref_plan' in res else {}),
                'k': 0 if s == ref_spot else v['k'], 'dx': 0.0 if s == ref_spot else v['dx'],
                'dz': 0.0 if s == ref_spot else v['dz'], 'turn_residual_deg': v['turn_residual_deg'],
                'scale_m_per_unit': res['scale_m_per_unit']}
        row = sb.table('rooms').select('room').eq('id', v['room_id']).single().execute().data
        pose['room_check'] = room_check(row['room'])  # the merge ignores the pose once the room was edited
        pose['published_at'] = time.strftime('%Y-%m-%dT%H:%M:%S')
        room = {**row['room'], 'recon_pose': pose}
        sb.table('rooms').update({'room': room}).eq('id', v['room_id']).execute()
        done.append(v['room_id'])
    return done
