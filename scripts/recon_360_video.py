"""P1: one walk-through 360 video + the space's tripod photos -> COLMAP model -> spot poses (room plan).

  python scripts/recon_360_video.py --tag ceo --video C:/dev/insta360/대표이사실_01.mp4 \
      --spots C:/dev/insta360/IMG_..._020.jpg ... [--rooms <room_id per spot>]

Results stay in RP_RECON_DIR/<tag>/ (default C:/dev/rp-data/recon); each step resumes from what exists.
Behind RECON_ENABLED=1 (docs/room-planner-3dgs-sfm-guide.md); the demo path does not use it.
Tools: worker/setup_recon.ps1 puts COLMAP (CUDA build) + FFmpeg (LGPL) in C:/dev/_ext. GPU is used when the
COLMAP build has CUDA (RECON_GPU=0 forces CPU).
"""
import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'worker'))
from pipelines.recon import align, sfm  # noqa: E402
from pipelines.recon import mesh as mesh_mod  # noqa: E402
from pipelines.recon import people as people_mod  # noqa: E402
from pipelines.recon import split as split_mod  # noqa: E402

EXT = 'C:/dev/_ext'


MESH_MAX_MB = 15.0  # section 3 exception: room mesh GLB <= 15 MB in outputs


def _sig(p):
    return [os.path.basename(p), os.path.getsize(p), int(os.path.getmtime(p))]


def _select_sig():
    from pipelines.recon import keyframes as kf
    if os.environ.get('RECON_KEYFRAMES', '1') == '0':
        return 'all'
    return f'motion {kf.PARALLAX_DEG}/{kf.MIN_MATCHES}/{kf.MAX_GAP}/{kf.W_SMALL}'


def _check_inputs(work, a, log):
    """The work folder is named by the capture tag, and every step reuses what it finds there (frames, cube faces,
    people masks, COLMAP database/model). 12/25: a spot photo replaced under the same name reused the old results ->
    inputs.json records name/size/mtime of the inputs; when they differ, what was made from them is removed first.
    Video or fps changed -> everything; face size -> faces and everything after; only spot photos -> spot faces and
    the COLMAP part. Folders made before this check have no inputs.json: nothing is removed, the stamp is written."""
    import shutil
    vids = [a.insv or a.video]
    twin = vids[0].replace('_00_', '_10_')
    if twin != vids[0] and os.path.exists(twin):
        vids.append(twin)
    now = {'video': [_sig(p) for p in vids], 'fps': a.fps, 'face': a.face, 'spots': sorted(_sig(p) for p in a.spots),
           'select': _select_sig()}
    p = os.path.join(work, 'inputs.json')
    old = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else None

    def rm(*names):
        for n in names:
            q = os.path.join(work, n)
            if os.path.isdir(q):
                shutil.rmtree(q)
            elif os.path.exists(q):
                os.remove(q)
    if old is not None and old != now:
        colmap_part = ['database.db', 'matched', 'pairs.txt', 'rig.json', 'sparse', 'sparse_global', 'mesh.glb']
        if old.get('video') != now['video'] or old.get('fps') != now['fps']:
            why = 'video'
            rm('frames', 'images', 'people', 'empty', *colmap_part)
        elif old.get('face') != now['face'] or old.get('select') != now['select']:
            # COLMAP reads every face in images/: frames left there from another selection would join it
            why = 'face size' if old.get('face') != now['face'] else 'frame selection'
            rm('images', 'people', *colmap_part)
        else:
            why = 'spot photos'
            img = os.path.join(work, 'images')
            if os.path.isdir(img):  # spot faces are images/f<k>/s<nnn>.jpg; video frames are v<nnnn>.jpg
                for d in os.listdir(img):
                    for f in (os.listdir(os.path.join(img, d)) if os.path.isdir(os.path.join(img, d)) else []):
                        if f.startswith('s'):
                            os.remove(os.path.join(img, d, f))
            rm(*colmap_part)
        print(f'inputs changed ({why}): results made from the old ones removed', flush=True)
        log.write(f'inputs changed ({why}): {old} -> {now}\n')
    with open(p, 'w', encoding='utf-8') as fh:
        json.dump(now, fh, indent=1)


def upload_mesh(work, res, layout_id, tag):
    """room_split.glb (mesh frame = reference spot plan) -> the layout room's plan, floor at y 0 ->
    outputs/<layout room>/mesh.glb + room.mesh (contract addition 12/24). Nodes: structure_* (empty room,
    photo textures) and contents (existing furniture) so the web can hide the furniture."""
    import trimesh
    ref_id = res['spots'][res['reference_spot']]['room_id']
    rooms = align.fetch_rooms([layout_id, ref_id])
    layout = rooms[layout_id]
    scene = trimesh.load(os.path.join(work, 'room_split.glb'))
    floor = float(res.get('split', {}).get('floor_y', 0.0))
    for g in scene.geometry.values():
        V = np.asarray(g.vertices, float).copy()
        V[:, [0, 2]] = split_mod.mesh_to_layout_frame(V[:, [0, 2]], layout, ref_id, rooms[ref_id])
        V[:, 1] -= floor
        g.vertices = V
    out = os.path.join(work, 'mesh_upload.glb')
    scene.export(out)
    mb = os.path.getsize(out) / 1e6
    if mb > MESH_MAX_MB:
        raise RuntimeError(f'mesh {mb:.1f} MB > {MESH_MAX_MB} MB')
    key = f'{layout_id}/mesh.glb'
    sb = align._client(service=True)
    with open(out, 'rb') as fh:
        sb.storage.from_('outputs').upload(key, fh.read(), {'content-type': 'model/gltf-binary', 'upsert': 'true'})
    mesh = {'path': f'outputs/{key}', 'mb': round(mb, 2), 'frame': 'room', 'source': 'recon_split', 'tag': tag,
            'nodes': {'structure': 'structure*', 'contents': 'contents'}, 'made': time.strftime('%Y-%m-%d %H:%M')}
    row = sb.table('rooms').select('room').eq('id', layout_id).single().execute().data
    sb.table('rooms').update({'room': {**row['room'], 'mesh': mesh}}).eq('id', layout_id).execute()
    return mesh


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', required=True)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--video', help='stitched 2:1 ERP MP4 (Insta360 Studio export)')
    src.add_argument('--insv', help='camera file .insv: frames stitched by the Insta360 MediaSDK (12/25, no Studio export)')
    ap.add_argument('--spots', nargs='*', default=[])
    ap.add_argument('--rooms', nargs='*', default=[], help='room id per spot (same order), to compare/align')
    ap.add_argument('--mesh', action='store_true', help='room mesh: per-face depth + TSDF fusion -> <work>/mesh.glb (needs --rooms)')
    ap.add_argument('--mesh-step', type=int, default=1, help='use every n-th video frame for the mesh')
    ap.add_argument('--mesh-infer-px', type=int, default=0, help='run the depth model on a smaller copy (CPU tests)')
    ap.add_argument('--split', action='store_true', help='mesh.glb -> room_split.glb: rebuilt structure + existing furniture (R3)')
    ap.add_argument('--layout-room', default='', help='room id of the checked 360 layout (merged room): its outline decides the walls of --split')
    ap.add_argument('--empty-panos', default='', help='folder with <photo>_empty.jpg from scripts/defurnish_pano.py: --split textures the room from them')
    ap.add_argument('--layout-json', default='', help='test: JSON [[x, z], ...] outline in the mesh frame that replaces the --layout-room outline (nothing is saved to the room)')
    ap.add_argument('--upload-mesh', action='store_true', help='after --split: room_split.glb in the --layout-room plan -> outputs/<room>/mesh.glb + room.mesh (<= 15 MB)')
    ap.add_argument('--publish', action='store_true', help='write each spot pose into its room (room.recon_pose) for the merge screen; needs --rooms')
    ap.add_argument('--fps', type=float, default=3.0)
    ap.add_argument('--face', type=int, default=768)
    ap.add_argument('--tripod', type=float, default=float(os.environ.get('TRIPOD_HEIGHT_M', 1.4)))
    ap.add_argument('--mapper', choices=['incremental', 'global'], default=os.environ.get('RECON_MAPPER', 'incremental'),
                    help='global = GLOMAP (COLMAP 4.2 global_mapper), for long videos')
    a = ap.parse_args()
    if os.environ.get('RECON_ENABLED', '0') != '1':
        sys.exit('RECON_ENABLED is not 1: video reconstruction is switched off (PowerShell: $env:RECON_ENABLED="1")')

    ffmpeg = os.environ.get('FFMPEG_EXE', f'{EXT}/ffmpeg/bin/ffmpeg.exe')
    colmap = os.environ.get('COLMAP_EXE', f'{EXT}/colmap/bin/colmap.exe')
    work = os.path.join(os.environ.get('RP_RECON_DIR', 'C:/dev/rp-data/recon'), a.tag)
    os.makedirs(work, exist_ok=True)
    log = open(os.path.join(work, 'recon.log'), 'a', encoding='utf-8')
    t0 = time.time()
    _check_inputs(work, a, log)
    for exe in (ffmpeg, colmap):
        if not os.path.exists(exe):
            sys.exit(f'missing {exe}: run worker/setup_recon.ps1 (or set FFMPEG_EXE / COLMAP_EXE)')
    gpu = os.environ.get('RECON_GPU', 'auto')
    gpu = sfm.has_cuda(colmap) if gpu == 'auto' else gpu == '1'
    print(f'COLMAP GPU: {gpu}', flush=True)

    frames_dir = os.path.join(work, 'frames')
    if a.insv:
        sdk = os.environ.get('INSTA360_SDK_EXE', f'{EXT}/insta360-sdk/MediaSDK/bin/MediaSDKTest.exe')
        if not os.path.exists(sdk):
            sys.exit(f'missing {sdk}: unzip the MediaSDK there (worker/README) or set INSTA360_SDK_EXE, or use --video')
        video = sfm.extract_frames_insv(sdk, ffmpeg.replace('ffmpeg.exe', 'ffprobe.exe'), a.insv, frames_dir, a.fps, 3072, log)
    else:
        video = sfm.extract_frames(ffmpeg, a.video, frames_dir, a.fps, 3072, log)
    print(f'frames: {len(video)} sharp ({time.time() - t0:.0f} s)', flush=True)
    all_video = list(video)
    from pipelines.recon import keyframes as kf
    if os.environ.get('RECON_KEYFRAMES', '1') != '0':
        # 12/25: frames by how far the camera moved, not by time (slow / stopped parts made duplicates)
        video = kf.motion_keyframes(frames_dir, video, log=lambda m: print(m, flush=True))
    spot_names = [f's{os.path.splitext(os.path.basename(p))[0].split("_")[-1]}' for p in a.spots]
    for attempt in (1, 2):
        paths = {os.path.splitext(n)[0]: os.path.join(frames_dir, n) for n in video}
        paths.update(dict(zip(spot_names, a.spots)))
        sfm.write_faces(paths, os.path.join(work, 'images'), a.face)
        print(f'faces written ({time.time() - t0:.0f} s)', flush=True)
        vids = [os.path.splitext(n)[0] for n in video]
        print(f'COLMAP: features -> matching -> {a.mapper} mapper (no output until each step ends; see recon.log)', flush=True)
        rec = sfm.reconstruct(colmap, work, a.face, vids, spot_names, log, gpu=gpu, mapper=a.mapper)
        images = sfm.read_images(rec['model_txt'])
        poses = sfm.frame_poses(images)
        reg_v = sum(1 for v in vids if v in poses)
        reg_s = [s for s in spot_names if s in poses]
        print(f'models: {rec["models"]}, video frames registered {reg_v}/{len(vids)}, spots {len(reg_s)}/{len(spot_names)}'
              f', times {rec["times"]} ({time.time() - t0:.0f} s)', flush=True)
        if attempt == 2 or len(video) == len(all_video) or (reg_v >= 0.9 * len(vids) and len(reg_s) == len(spot_names)):
            break
        # fewer frames did not hold together: every sharp frame, as before 12/25 (the safety net for step 1)
        print('keyframes: the model did not hold together with fewer frames -> again with every sharp frame', flush=True)
        import shutil
        for n in ('images', 'database.db', 'matched', 'pairs.txt', 'rig.json', 'sparse', 'sparse_global'):
            q = os.path.join(work, n)
            shutil.rmtree(q) if os.path.isdir(q) else (os.remove(q) if os.path.exists(q) else None)
        video = all_video
        with open(os.path.join(work, 'inputs.json'), encoding='utf-8') as fh:
            st = json.load(fh)
        st['select'] = 'all (fallback)'
        with open(os.path.join(work, 'inputs.json'), 'w', encoding='utf-8') as fh:
            json.dump(st, fh, indent=1)

    res = align.solve(poses, sfm.read_points(rec['model_txt']), vids, spot_names, a.tripod, a.rooms)
    res.update({'video': os.path.basename(a.video or a.insv), 'source': 'insv' if a.insv else 'mp4', 'frames': len(vids), 'frames_registered': reg_v,
                'spots_registered': reg_s, 'models': rec['models'], 'times': rec['times'],
                'seconds': round(time.time() - t0)})
    with open(os.path.join(work, f'result_{a.mapper}.json' if a.mapper != 'incremental' else 'result.json'), 'w', encoding='utf-8') as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if a.mesh:
        if 'plan_from_sfm' not in res:
            sys.exit('mesh needs the reference room (--rooms) for the plan frame')
        # 12/25: mesh frames by position (a second lap / standing still adds frames next to used ones), and the
        # people search only on those frames (it ran on every frame before: ~400 s for 255 frames)
        order = [v for v in vids if v in poses]
        if os.environ.get('RECON_KEYFRAMES', '1') != '0' and res.get('scale_m_per_unit'):
            mesh_frames = kf.spread_by_position(order, {v: poses[v][1] for v in order}, res['scale_m_per_unit'])
        else:
            mesh_frames = order[::a.mesh_step]
        print(f'mesh frames: {len(mesh_frames)} of {len(order)} registered (none within {kf.MIN_DIST_M} m of another)', flush=True)
        people_mod.make(work, {v: os.path.join(frames_dir, v + '.jpg') for v in mesh_frames}, a.face,
                        log=lambda m: print(m, flush=True))
        mr = mesh_mod.build(work, rec['model_txt'], res['plan_from_sfm'], res['ceiling_m'], os.path.join(work, 'mesh.glb'),
                            frames=mesh_frames, infer_px=a.mesh_infer_px or None,
                            spots=[k for k, v in res.get('spots', {}).items() if v.get('pose_ok')])
        res['mesh'] = mr
        print('mesh', json.dumps(mr, ensure_ascii=False))
        with open(os.path.join(work, f'result_{a.mapper}.json' if a.mapper != 'incremental' else 'result.json'), 'w', encoding='utf-8') as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    if a.split:
        mp = os.path.join(work, 'mesh.glb')
        if not os.path.exists(mp):
            sys.exit('no mesh.glb yet: run with --mesh first')
        empty = {}
        if not a.empty_panos and a.spots and os.environ.get('RECON_DEFURNISH', '1') != '0':
            # 12/25: the CEO office walls were painted from tripod photos with the furniture painted out
            # (scripts/defurnish_pano.py by hand); the automatic flow skipped it and painted from video frames
            # (patchy walls, table/chair outlines on the wall) -> do it here for every run
            a.empty_panos = os.path.join(work, 'empty')
            from pipelines.recon import defurnish as df
            vf = os.path.join(a.empty_panos, 'version.txt')
            if os.path.isdir(a.empty_panos) and (not os.path.exists(vf) or open(vf).read().strip() != str(df.VERSION)):
                for fn in os.listdir(a.empty_panos):
                    os.remove(os.path.join(a.empty_panos, fn))
            def _stale(sp):  # missing, or the spot photo was replaced after it was made (same name, new fill)
                ep = os.path.join(a.empty_panos, os.path.splitext(os.path.basename(sp))[0] + '_empty.jpg')
                return (not os.path.exists(ep) or os.path.getmtime(sp) > os.path.getmtime(ep)
                        or not os.path.exists(ep[:-4] + '_mask.png'))  # mask added 12/25: older folders make it once
            todo = [sp for sp in a.spots if _stale(sp)]
            if todo:
                import cv2
                os.makedirs(a.empty_panos, exist_ok=True)
                seg, lama = df.Segmenter(), df.Inpainter()
                for sp in todo:
                    pano = cv2.cvtColor(cv2.imdecode(np.fromfile(sp, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
                    out, _mask = df.defurnish(pano, seg, lama)
                    pp = os.path.splitext(sp)[0] + '_people.png'  # people filled before (video_worker hide_people)
                    if os.path.exists(pp):
                        pm = cv2.imdecode(np.fromfile(pp, np.uint8), cv2.IMREAD_GRAYSCALE)
                        _mask = _mask | (cv2.resize(pm, (_mask.shape[1], _mask.shape[0]), interpolation=cv2.INTER_NEAREST) > 127)
                    ok, buf = cv2.imencode('.jpg', cv2.cvtColor(out, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 92])
                    ep = os.path.join(a.empty_panos, os.path.splitext(os.path.basename(sp))[0] + '_empty.jpg')
                    buf.tofile(ep)
                    # where the photo was painted out: the texture fills that floor with the clean floor pattern
                    cv2.imencode('.png', _mask.astype(np.uint8) * 255)[1].tofile(ep[:-4] + '_mask.png')
                    print(f'furniture painted out of {os.path.basename(sp)}', flush=True)
                del seg, lama
                with open(vf, 'w') as fh:
                    fh.write(str(df.VERSION))
        if a.empty_panos:
            for sn, sp in zip(spot_names, a.spots):
                ep = os.path.join(a.empty_panos, os.path.splitext(os.path.basename(sp))[0] + '_empty.jpg')
                if os.path.exists(ep):
                    empty[sn] = ep
            print(f'empty panos: {sorted(empty)}', flush=True)
        lay = None
        if a.layout_room:
            ref_id = res['spots'][res['reference_spot']]['room_id']
            rooms = align.fetch_rooms([a.layout_room, ref_id])
            lay = split_mod.layout_in_mesh_frame(rooms[a.layout_room], ref_id, rooms[ref_id])
        if a.layout_json:
            with open(a.layout_json, encoding='utf-8') as fh:
                lay = json.load(fh)
            print(f'layout replaced from {a.layout_json} ({len(lay)} corners)', flush=True)
        sr = split_mod.split(mp, os.path.join(work, 'room_split.glb'), res.get('path_in_ref_plan', []), layout_poly=lay,
                             photos=(work, rec['model_txt'], res['plan_from_sfm'],
                                     [k for k, v in res['spots'].items() if v.get('pose_ok')], paths, empty) if lay is not None else None)
        sr.pop('occ', None)
        sr['origin'] = [round(float(v), 3) for v in sr['origin']]
        sr['box'] = [round(float(v), 2) for v in sr['box']]
        if a.layout_room:
            sr['layout_room'] = a.layout_room
        res['split'] = sr
        print('split', json.dumps({k: v for k, v in sr.items() if k != 'walls'}, ensure_ascii=False))
        with open(os.path.join(work, f'result_{a.mapper}.json' if a.mapper != 'incremental' else 'result.json'), 'w', encoding='utf-8') as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    if a.upload_mesh:
        if not (a.split and a.layout_room) or a.layout_json:
            sys.exit('--upload-mesh needs --split and --layout-room (and no --layout-json test outline)')
        print('uploaded', json.dumps(upload_mesh(work, res, a.layout_room, a.tag), ensure_ascii=False))
    if a.publish:
        ids = align.publish(res, a.tag)
        print(f'published recon_pose to {len(ids)} room(s): {ids}' if ids else 'nothing published (no --rooms / no reference spot)')


if __name__ == '__main__':
    main()
