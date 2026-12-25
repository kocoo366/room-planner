"""Empty-room 360 photos: find everything that is not wall / floor / ceiling / window / door in a tripod pano
(semantic segmentation on perspective views) and paint it out with LaMa (12/24, after the user rejected the
video-frame textures; same idea as Matterport's defurnishing: remove furniture in the 2D panos, then texture
the room planes from them).

Models (weights downloaded at run time, never in the repo):
  - segmentation: openmmlab/upernet-convnext-small (ADE20K, MIT; large: the small one missed bins, the purifier and the fridge bottom)
  - inpainting: LaMa big-lama TorchScript as distributed by IOPaint (Apache-2.0)
"""
import hashlib
import math
import os
import urllib.request

import cv2
import numpy as np

SEG_MODEL = os.environ.get('DEFURNISH_SEG', 'openmmlab/upernet-convnext-large')
LAMA_URL = 'https://github.com/Sanster/models/releases/download/add_big_lama/big-lama.pt'
LAMA_MD5 = 'e3aa4aaa15225a33ec84f9f4bc47e500'
# ADE20K classes that belong to the room itself (kept); everything else is furniture / objects / people
KEEP = {'wall', 'floor', 'ceiling', 'windowpane', 'door', 'double door', 'screen door', 'column', 'curtain',
        'blind', 'light', 'sky', 'building', 'skyscraper', 'tree', 'road', 'house', 'grass', 'sidewalk',
        'railing', 'signboard', 'stairs', 'stairway', 'step', 'rug', 'glass', 'fence', 'mountain', 'field', 'earth', 'water'}
VIEW_PX = 768
WORK_W = 2048  # LaMa runs on the pano at this width; the result is blended into the full-resolution photo
VERSION = 3  # bump when the mask rules change: cached <work>/empty/ photos are made again
TRIPOD_LAT = -62.0  # tripod legs / shadow around the nadir are painted out too


def _device():
    import torch
    return 'cuda' if torch.cuda.is_available() else 'cpu'


def _views():
    """cam_from_rig rotations: 8 side views (45 deg apart), 8 views 45 deg down, up + down, 90 deg FOV (rig: x right, y down, z fwd)."""
    out = []
    for pitch in (0, 45):  # 45 deg down: big furniture right next to the tripod fits in one view (12/24, 021 desk)
        p_ = math.radians(pitch)
        for k in range(8):
            a = math.radians(45 * k + 22.5 * (pitch > 0))
            fwd = np.array([math.sin(a) * math.cos(p_), math.sin(p_), math.cos(a) * math.cos(p_)])
            right = np.array([math.cos(a), 0.0, -math.sin(a)])
            down = np.cross(fwd, right)
            out.append(np.stack([right, down, fwd]))
    for fwd, down in ((np.array([0.0, -1.0, 0.0]), np.array([0.0, 0.0, 1.0])),
                      (np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, -1.0]))):
        out.append(np.stack([np.cross(down, fwd), down, fwd]))
    return out


def _render(pano, R, size):
    H, W = pano.shape[:2]
    f = size / 2.0
    j, i = np.meshgrid(np.arange(size) + 0.5, np.arange(size) + 0.5)
    rig = np.stack([(j - f) / f, (i - f) / f, np.ones_like(j)], -1) @ R
    lon = np.arctan2(rig[..., 0], rig[..., 2])
    lat = np.arctan2(-rig[..., 1], np.hypot(rig[..., 0], rig[..., 2]))
    u = ((lon / (2 * math.pi) + 0.5) * W - 0.5).astype(np.float32)
    v = ((0.5 - lat / math.pi) * H - 0.5).astype(np.float32)
    return cv2.remap(pano, u, v, cv2.INTER_AREA, borderMode=cv2.BORDER_WRAP)


def _pano_dirs(W, H):
    u = (np.arange(W) + 0.5) / W
    v = (np.arange(H) + 0.5) / H
    lon = (u - 0.5) * 2 * math.pi
    lat = (0.5 - v) * math.pi
    lon, lat = np.meshgrid(lon, lat)
    return np.stack([np.cos(lat) * np.sin(lon), -np.sin(lat), np.cos(lat) * np.cos(lon)], -1), lat


class Segmenter:
    def __init__(self, device=None):
        from transformers import AutoImageProcessor, UperNetForSemanticSegmentation
        self.device = device or _device()
        self.proc = AutoImageProcessor.from_pretrained(SEG_MODEL)
        self.model = UperNetForSemanticSegmentation.from_pretrained(SEG_MODEL).to(self.device).eval()
        names = self.model.config.id2label
        self.keep = np.array([names[i].split(',')[0].strip() in KEEP for i in range(len(names))])
        self.names = names

    def labels(self, rgb):
        import torch
        x = self.proc(images=rgb, return_tensors='pt')['pixel_values'].to(self.device)
        with torch.inference_mode():
            logits = self.model(pixel_values=x).logits
        logits = torch.nn.functional.interpolate(logits, size=rgb.shape[:2], mode='bilinear', align_corners=False)
        return logits.argmax(1)[0].cpu().numpy()

    def object_mask(self, pano, W=WORK_W, log=print):
        """pano RGB -> bool mask at width W (True = paint out), plus counts per removed class."""
        H = W // 2
        small = cv2.resize(pano, (W, H), interpolation=cv2.INTER_AREA)
        D, lat = _pano_dirs(W, H)
        best = np.full((H, W), -1.0, np.float32)
        lab = np.zeros((H, W), np.int32)
        f = VIEW_PX / 2.0
        for R in _views():
            L = self.labels(_render(small, R, VIEW_PX))
            cam = D @ R.T
            z = cam[..., 2]
            ok = z > 1e-3
            x = np.where(ok, cam[..., 0] / np.maximum(z, 1e-3), 9)
            y = np.where(ok, cam[..., 1] / np.maximum(z, 1e-3), 9)
            ok &= (np.abs(x) < 1) & (np.abs(y) < 1)
            take = ok & (z > best)  # the view that sees this direction most head-on
            jj = np.clip((x * f + f).astype(int), 0, VIEW_PX - 1)
            ii = np.clip((y * f + f).astype(int), 0, VIEW_PX - 1)
            lab[take] = L[ii[take], jj[take]]
            best[take] = z[take]
        mask = ~self.keep[lab]
        mask |= np.degrees(lat) < TRIPOD_LAT
        # tiny specks are segmentation noise; grow the rest so edges and shadows go too
        n, cc, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
        small_cc = np.zeros(n, bool)
        small_cc[1:] = st[1:, cv2.CC_STAT_AREA] < (W * H) * 2e-5
        mask &= ~small_cc[cc]
        # whole objects: close gaps between pieces and fill holes (a half-masked object leaves a ghost that
        # the inpainter copies back)
        mask = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25)))
        # 12/25 meeting room: a TV on a floor stand came out as screen (removed) + base (partly removed) with the
        # thin black pole between them labelled 'wall' -> join object pieces stacked above each other (~16 deg)
        kh = int(W * 0.088) | 1
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((kh, 9), np.uint8))
        ff = np.pad(mask, 1)
        cv2.floodFill(ff, None, (0, 0), 2)
        mask = (mask | (ff[1:-1, 1:-1] == 0)).astype(np.uint8)
        # dark blobs glued to a removed object belong to it (TV stand base labelled 'floor'); thin dark lines
        # (wall/partition edges) are not blobs and stay
        dark = (cv2.cvtColor(small, cv2.COLOR_RGB2GRAY) < 90) & (np.degrees(lat) > TRIPOD_LAT)
        n, cc = cv2.connectedComponents(dark.astype(np.uint8), connectivity=8)
        touch = np.unique(cc[(mask > 0) & dark])
        add = np.isin(cc, touch[touch > 0]) & (mask == 0)
        blob = cv2.morphologyEx(add.astype(np.uint8), cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
        n2, cc2 = cv2.connectedComponents(add.astype(np.uint8), connectivity=8)
        keep_cc = np.unique(cc2[blob > 0])
        mask |= np.isin(cc2, keep_cc[keep_cc > 0]).astype(np.uint8)
        mask = cv2.dilate(mask, np.ones((15, 15), np.uint8)) > 0
        removed = {}
        for i in np.unique(lab[mask & ~(np.degrees(lat) < TRIPOD_LAT)]):
            if not self.keep[i]:
                removed[self.names[int(i)].split(',')[0]] = int((lab == i).sum())
        top = sorted(removed.items(), key=lambda kv: -kv[1])[:10]
        log(f'defurnish: {mask.mean() * 100:.0f} % of the pano painted out; largest: '
            + ', '.join(f'{k} {v / (W * H) * 100:.1f}%' for k, v in top))
        return mask


def _lama_path():
    d = os.path.join(os.path.expanduser('~'), '.cache', 'room-planner')
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, 'big-lama.pt')
    if not os.path.exists(p):
        tmp = p + '.part'
        urllib.request.urlretrieve(LAMA_URL, tmp)
        h = hashlib.md5(open(tmp, 'rb').read()).hexdigest()
        if h != LAMA_MD5:
            os.remove(tmp)
            raise RuntimeError(f'big-lama.pt checksum mismatch ({h})')
        os.replace(tmp, p)
    return p


class Inpainter:
    def __init__(self, device=None):
        import torch
        self.device = device or _device()
        import io
        with open(_lama_path(), 'rb') as fh:  # file object: torch's C++ loader fails on non-ASCII paths (Windows)
            self.model = torch.jit.load(io.BytesIO(fh.read()), map_location=self.device).eval()

    def __call__(self, rgb, mask):
        """rgb uint8 H x W x 3, mask bool H x W (True = fill). Equirect wraps left/right: pad with the other side."""
        import torch
        H, W = mask.shape
        pad = W // 8
        img = np.concatenate([rgb[:, -pad:], rgb, rgb[:, :pad]], 1)
        m = np.concatenate([mask[:, -pad:], mask, mask[:, :pad]], 1)
        h8, w8 = -(-img.shape[0] // 8) * 8, -(-img.shape[1] // 8) * 8
        img = cv2.copyMakeBorder(img, 0, h8 - img.shape[0], 0, w8 - img.shape[1], cv2.BORDER_REFLECT)
        m = cv2.copyMakeBorder(m.astype(np.uint8), 0, h8 - m.shape[0], 0, w8 - m.shape[1], cv2.BORDER_CONSTANT)
        t = torch.from_numpy(img).permute(2, 0, 1)[None].float().div(255).to(self.device)
        tm = torch.from_numpy(m)[None, None].float().to(self.device)
        with torch.inference_mode():
            out = self.model(t, tm)[0].permute(1, 2, 0).cpu().numpy()
        out = np.clip(out * 255, 0, 255).astype(np.uint8)[:H, pad:pad + W]
        return out


def defurnish(pano, seg, lama, log=print):
    """pano RGB (full resolution) -> (empty pano RGB full resolution, mask at WORK_W)."""
    H0, W0 = pano.shape[:2]
    mask = seg.object_mask(pano, WORK_W, log)
    small = cv2.resize(pano, (WORK_W, WORK_W // 2), interpolation=cv2.INTER_AREA)
    filled = lama(small, mask)
    # only the painted-out part changes; soft edge so the full-resolution photo and the fill meet smoothly
    soft = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 2)
    soft = cv2.resize(soft, (W0, H0), interpolation=cv2.INTER_LINEAR)[..., None]
    up = cv2.resize(filled, (W0, H0), interpolation=cv2.INTER_CUBIC)
    out = (pano.astype(np.float32) * (1 - soft) + up.astype(np.float32) * soft)
    return np.clip(out, 0, 255).astype(np.uint8), mask
