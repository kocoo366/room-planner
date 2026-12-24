"""Video frames + tripod spot photos -> cubemap rig images -> COLMAP (CLI) -> poses.

Spot photos join the reconstruction as extra rig frames (named s<tag>) from the start, matched against
every other video frame, so no separate registration step is needed.
All work stays in RP_RECON_DIR (outside the repo); nothing is uploaded.
"""
import json
import os
import subprocess
import time

import cv2
import numpy as np

from . import cubemap

SIDE_PAIRS_NEAR = [(a, b) for a in range(4) for b in range(4) if (a - b) % 4 in (0, 1, 3)] + [(4, 4)]
SIDE_PAIRS_ALL = [(a, b) for a in range(4) for b in range(4)] + [(4, 4)]


def run(cmd: list[str], log):
    t = time.time()
    if cmd[1] != 'model_converter':
        print(f'  {cmd[1]} ...', end='', flush=True)
    p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    log.write(' '.join(cmd) + '\n' + p.stdout[-4000:] + p.stderr[-8000:] + '\n')
    log.flush()
    if p.returncode != 0:
        print(' failed', flush=True)
        raise RuntimeError(f'{os.path.basename(cmd[0])} {cmd[1]} failed ({p.returncode}); see log')
    if cmd[1] != 'model_converter':
        print(f' {time.time() - t:.0f} s', flush=True)
    return time.time() - t


def extract_frames(ffmpeg: str, video: str, out: str, fps: float, width: int, log) -> list[str]:
    os.makedirs(out, exist_ok=True)
    if not any(n.endswith('.jpg') for n in os.listdir(out)):
        run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-i', video, '-vf', f'fps={fps},scale={width}:{width // 2}',
             '-q:v', '2', os.path.join(out, 'v%04d.jpg')], log)
    names = sorted(n for n in os.listdir(out) if n.endswith('.jpg'))
    # drop blurry frames: Laplacian variance well below the local median
    sharp = []
    for n in names:
        g = cv2.imread(os.path.join(out, n), cv2.IMREAD_GRAYSCALE)
        g = cv2.resize(g, (1024, 512))[64:448]
        sharp.append(cv2.Laplacian(g, cv2.CV_32F).var())
    keep = []
    for i, n in enumerate(names):
        med = float(np.median(sharp[max(0, i - 4): i + 5]))
        if sharp[i] >= 0.5 * med:
            keep.append(n)
    return keep


def extract_frames_insv(sdk_exe: str, ffprobe: str, insv: str, out: str, fps: float, width: int, log) -> list[str]:
    """12/25: frames straight from the camera file (.insv) with the Insta360 MediaSDK (outside the repo, see
    worker/README): no Insta360 Studio export. The SDK stitches only the frames we ask for (every rate/fps-th) and
    writes <index>.jpg; renamed to v%04d.jpg so the rest is the same as the MP4 path (extract_frames)."""
    os.makedirs(out, exist_ok=True)
    if not any(n.endswith('.jpg') for n in os.listdir(out)):
        r = subprocess.run([ffprobe, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                            'stream=r_frame_rate,nb_frames:format=duration', '-of', 'json', insv],
                           capture_output=True, text=True, check=True)
        info = json.loads(r.stdout)
        num, den = (info['streams'][0]['r_frame_rate'] + '/1').split('/')[:2]
        rate = float(num) / float(den)
        n = int(info['streams'][0].get('nb_frames') or 0) or int(float(info['format']['duration']) * rate)
        step = max(1, round(rate / fps))
        idx = list(range(0, n - 1, step))
        inputs = [insv]
        twin = insv.replace('_00_', '_10_')  # cameras that write one file per lens
        if twin != insv and os.path.exists(twin):
            inputs.append(twin)
        tmp = os.path.join(out, 'sdk')
        os.makedirs(tmp, exist_ok=True)
        base = [sdk_exe, '-inputs', *inputs, '-image_sequence_dir', tmp, '-image_type', 'jpg',
                '-export_frame_index', '-'.join(map(str, idx)), '-stitch_type', 'template', '-output_size', f'{width}x{width // 2}']
        log.write(f'$ {" ".join(base)[:300]}\n'); log.flush()
        t = time.time()
        p = subprocess.run(base, cwd=os.path.dirname(sdk_exe), stdout=log, stderr=subprocess.STDOUT)
        got = [f for f in os.listdir(tmp) if f.endswith('.jpg')]
        if p.returncode != 0 or len(got) < 0.9 * len(idx):  # no NVIDIA GPU or driver: CPU
            p = subprocess.run(base + ['-disable_cuda'], cwd=os.path.dirname(sdk_exe), stdout=log, stderr=subprocess.STDOUT)
            got = [f for f in os.listdir(tmp) if f.endswith('.jpg')]
        if len(got) < 0.9 * len(idx):
            raise RuntimeError(f'MediaSDK gave {len(got)} of {len(idx)} frames (see recon.log); use the MP4 path (--video)')
        for k, f in enumerate(sorted(got, key=lambda f: int(os.path.splitext(f)[0]))):
            os.replace(os.path.join(tmp, f), os.path.join(out, f'v{k + 1:04d}.jpg'))
        os.rmdir(tmp)
        print(f' MediaSDK {len(got)} frames, {time.time() - t:.0f} s', flush=True)
    return extract_frames('', '', out, fps, width, log)  # frames exist: only the blur check


def write_faces(frame_paths: dict[str, str], img_dir: str, size: int):
    for name, path in frame_paths.items():
        if os.path.exists(os.path.join(img_dir, 'f4', name + '.jpg')):
            continue
        pano = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        for k, f in enumerate(cubemap.faces(pano, size)):
            d = os.path.join(img_dir, f'f{k}')
            os.makedirs(d, exist_ok=True)
            cv2.imwrite(os.path.join(d, name + '.jpg'), f, [cv2.IMWRITE_JPEG_QUALITY, 92])


def rig_config(size: int) -> list:
    f = size / 2.0
    cams = []
    for k, R in enumerate(cubemap.face_rotations()):
        c = {'image_prefix': f'f{k}/', 'camera_model_name': 'PINHOLE', 'camera_params': [f, f, f, f]}
        if k == 0:
            c['ref_sensor'] = True
        else:
            c['cam_from_rig_rotation'] = cubemap.rotmat_to_quat(R)
            c['cam_from_rig_translation'] = [0.0, 0.0, 0.0]
        cams.append(c)
    return [{'cameras': cams}]


def pairs(video: list[str], spots: list[str], window: int, loop_step: int, spot_step: int) -> list[tuple[str, str]]:
    out = []

    def add(a, b, sides):
        for fa, fb in sides:
            out.append((f'f{fa}/{a}.jpg', f'f{fb}/{b}.jpg'))

    for i, a in enumerate(video):
        for b in video[i + 1: i + 1 + window]:
            add(a, b, SIDE_PAIRS_NEAR)
    lo = video[::loop_step]
    for i, a in enumerate(lo):
        for j in range(i + 1, len(lo)):
            if (j - i) * loop_step > window:
                add(a, lo[j], SIDE_PAIRS_ALL)
    for s in spots:
        for b in video[::spot_step]:
            add(s, b, SIDE_PAIRS_ALL)
    for i, a in enumerate(spots):
        for b in spots[i + 1:]:
            add(a, b, SIDE_PAIRS_ALL)
    return out


def has_cuda(colmap: str) -> bool:
    """COLMAP's help header says e.g. 'COLMAP 4.2.1 (... without GPU support ...)' for the nocuda build."""
    try:
        p = subprocess.run([colmap, 'help'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
        head = (p.stdout + p.stderr).strip().splitlines()[0]
        return head.startswith('COLMAP') and 'without' not in head
    except Exception:
        return False


def reconstruct(colmap: str, work: str, size: int, video: list[str], spots: list[str], log, threads: int = -1,
                gpu: bool = False, mapper: str = 'incremental') -> dict:
    """mapper: 'incremental' (COLMAP mapper, 12/22 default) or 'global' (global_mapper = GLOMAP in COLMAP 4.2;
    for long videos: OOOSplat's incremental SfM took 6 h on 1824 lounge frames). Features/matches are shared."""
    img = os.path.join(work, 'images')
    db = os.path.join(work, 'database.db')
    sparse = os.path.join(work, 'sparse' if mapper == 'incremental' else 'sparse_global')
    matched = os.path.join(work, 'matched')
    if os.path.exists(os.path.join(work, 'sparse', 'done')) and not os.path.exists(matched):
        open(matched, 'w').close()  # runs before 12/23: matching finished when the incremental model was done
    times = {'gpu': gpu, 'mapper_kind': mapper}
    if not os.path.exists(matched):
        if os.path.exists(db):
            os.remove(db)
        with open(os.path.join(work, 'rig.json'), 'w') as fh:
            json.dump(rig_config(size), fh, indent=1)
        f = size / 2.0
        times['features'] = run([colmap, 'feature_extractor', '--database_path', db, '--image_path', img,
                                 '--ImageReader.camera_model', 'PINHOLE', '--ImageReader.single_camera_per_folder', '1',
                                 '--ImageReader.camera_params', f'{f},{f},{f},{f}',
                                 '--SiftExtraction.max_num_features', '4096', '--FeatureExtraction.use_gpu', str(int(gpu)),
                                 '--FeatureExtraction.num_threads', str(threads)], log)
        times['rig'] = run([colmap, 'rig_configurator', '--database_path', db,
                            '--rig_config_path', os.path.join(work, 'rig.json')], log)
        # loop / spot pairs grow with the square of the frames: keep ~60 loop frames and ~100 per spot (12/23,
        # lounge 3 min = ~680 frames would otherwise be ~250k pairs)
        pr = pairs(video, spots, window=6, loop_step=max(4, len(video) // 60), spot_step=max(2, len(video) // 100))
        with open(os.path.join(work, 'pairs.txt'), 'w') as fh:
            fh.writelines(f'{a} {b}\n' for a, b in pr)
        times['pairs'] = len(pr)
        times['matching'] = run([colmap, 'matches_importer', '--database_path', db,
                                 '--match_list_path', os.path.join(work, 'pairs.txt'), '--match_type', 'pairs',
                                 '--FeatureMatching.use_gpu', str(int(gpu)), '--FeatureMatching.num_threads', str(threads)], log)
        open(matched, 'w').close()
    if not os.path.exists(os.path.join(sparse, 'done')):
        os.makedirs(sparse, exist_ok=True)
        if mapper == 'global':
            times['mapper'] = run([colmap, 'global_mapper', '--database_path', db, '--image_path', img, '--output_path', sparse,
                                   '--GlobalMapper.ba_refine_focal_length', '0', '--GlobalMapper.ba_refine_principal_point', '0',
                                   '--GlobalMapper.ba_refine_extra_params', '0', '--GlobalMapper.refine_sensor_from_rig', '0',
                                   '--GlobalMapper.gp_use_gpu', str(int(gpu)), '--GlobalMapper.ba_ceres_use_gpu', str(int(gpu)),
                                   '--GlobalMapper.num_threads', str(threads)], log)
        else:
            times['mapper'] = run([colmap, 'mapper', '--database_path', db, '--image_path', img, '--output_path', sparse,
                                   '--Mapper.ba_refine_focal_length', '0', '--Mapper.ba_refine_principal_point', '0',
                                   '--Mapper.ba_refine_extra_params', '0', '--Mapper.ba_refine_sensor_from_rig', '0',
                                   '--Mapper.num_threads', str(threads)], log)
        open(os.path.join(sparse, 'done'), 'w').close()
    models = sorted(d for d in os.listdir(sparse) if d.isdigit())
    best, best_n = None, -1
    for m in models:
        txt = os.path.join(sparse, m + '_txt')
        if not os.path.exists(os.path.join(txt, 'images.txt')):
            os.makedirs(txt, exist_ok=True)
            run([colmap, 'model_converter', '--input_path', os.path.join(sparse, m), '--output_path', txt,
                 '--output_type', 'TXT'], log)
        n = len(read_images(txt))
        if n > best_n:
            best, best_n = txt, n
    return {'model_txt': best, 'models': len(models), 'times': times}


def read_images(txt: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """name -> (R cam_from_world, t)."""
    out = {}
    with open(os.path.join(txt, 'images.txt'), encoding='utf-8') as fh:
        lines = [l for l in fh if not l.startswith('#')]
    for i in range(0, len(lines) - 1, 2):
        p = lines[i].split()
        if len(p) < 10:
            continue
        q = [float(v) for v in p[1:5]]
        t = np.array([float(v) for v in p[5:8]])
        out[p[9]] = (cubemap.quat_to_rotmat(q), t)
    return out


def read_points(txt: str) -> np.ndarray:
    pts = []
    with open(os.path.join(txt, 'points3D.txt'), encoding='utf-8') as fh:
        for l in fh:
            if l.startswith('#'):
                continue
            p = l.split()
            if len(p) > 8 and float(p[7]) < 2.0:  # reprojection error
                pts.append([float(p[1]), float(p[2]), float(p[3]), len(p[8:]) // 2])
    return np.array(pts)


def frame_poses(images: dict) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """frame name -> (rig_from_world R, camera centre) from face 0 (the reference sensor)."""
    out = {}
    for name, (R, t) in images.items():
        if name.startswith('f0/'):
            out[name[3:-4]] = (R, -R.T @ t)
    return out
