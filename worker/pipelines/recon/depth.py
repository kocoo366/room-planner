"""Per-image metric depth for the room mesh (12/23 decision: the depth model must stay swappable).

depth(rgb, fov_x_deg) -> (depth in metres float32 HxW, valid mask bool HxW). The model is chosen by the env
DEPTH_MODEL; nothing else in recon/ imports a depth model.

  moge2 (default): microsoft/moge-2-vitl-normal. Code MIT, weights CC BY-NC-SA 4.0 = NON-COMMERCIAL ONLY
                   (CLAUDE.md section 9, 12/21 + 12/23). Downloaded at run time, never committed.
  Swap candidates to check before any commercial use: Depth Anything V2 Small (Apache-2.0; larger ones are NC),
  Metric3D v2 (verify the license).
"""
import os

import cv2
import numpy as np

MODEL = os.environ.get('DEPTH_MODEL', 'moge2')
_m = None
_dev = None


def _moge():
    global _m, _dev
    if _m is None:
        import torch
        from moge.model.v2 import MoGeModel
        _dev = 'cuda' if torch.cuda.is_available() else 'cpu'
        _m = MoGeModel.from_pretrained('microsoft/moge-2-vitl-normal').to(_dev).eval()
    return _m


def device() -> str:
    if MODEL == 'moge2':
        _moge()
        return _dev
    raise ValueError(f'unknown DEPTH_MODEL {MODEL}')


def depth(rgb: np.ndarray, fov_x_deg: float, infer_px: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """rgb uint8 HxWx3 (RGB). infer_px: run the model on a smaller copy (CPU tests), result resized back."""
    H, W = rgb.shape[:2]
    img = rgb if not infer_px or max(H, W) <= infer_px else cv2.resize(rgb, (infer_px, round(H * infer_px / W)), interpolation=cv2.INTER_AREA)
    if MODEL != 'moge2':
        raise ValueError(f'unknown DEPTH_MODEL {MODEL}')
    import torch
    m = _moge()
    with torch.no_grad():
        o = m.infer(torch.tensor(img / 255.0, dtype=torch.float32, device=_dev).permute(2, 0, 1),
                    fov_x=fov_x_deg, use_fp16=_dev == 'cuda')
    d = o['depth'].float().cpu().numpy()
    k = o['mask'].cpu().numpy().astype(bool) & np.isfinite(d)
    d = np.where(k, d, 0).astype(np.float32)
    if d.shape != (H, W):
        d = cv2.resize(d, (W, H), interpolation=cv2.INTER_NEAREST)
        k = cv2.resize(k.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST).astype(bool)
    return d, k
