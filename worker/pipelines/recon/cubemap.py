"""Equirect -> 90-degree pinhole faces sharing one centre (a COLMAP rig).

Rig frame = COLMAP camera axes of face 0: x right, y down, z forward = the equirect's centre column.
Equirect convention (same as the stored room panos): lon = atan2(x, z) grows to the right (u), lat up = -y.
Faces: 0..3 = yaw 0/90/180/270 deg to the right, 4 = straight up. The down face is dropped (photographer,
tripod).
"""
import math

import cv2
import numpy as np

SIDES = 4
UP = 4


def face_rotations() -> list[np.ndarray]:
    """cam_from_rig rotation per face (rows = the face's right, down, forward in rig axes)."""
    out = []
    for k in range(SIDES):
        a = math.radians(90 * k)
        fwd = np.array([math.sin(a), 0.0, math.cos(a)])
        down = np.array([0.0, 1.0, 0.0])
        out.append(np.stack([np.cross(down, fwd), down, fwd]))
    fwd = np.array([0.0, -1.0, 0.0])
    down = np.array([0.0, 0.0, 1.0])  # image bottom toward the rig's forward
    out.append(np.stack([np.cross(down, fwd), down, fwd]))
    return out


def _maps(R: np.ndarray, size: int, W: int, H: int):
    f = size / 2.0
    j, i = np.meshgrid(np.arange(size) + 0.5, np.arange(size) + 0.5)
    cam = np.stack([(j - f) / f, (i - f) / f, np.ones_like(j)], -1)
    rig = cam @ R  # = R^T @ cam per pixel
    x, y, z = rig[..., 0], rig[..., 1], rig[..., 2]
    lon = np.arctan2(x, z)
    lat = np.arctan2(-y, np.hypot(x, z))
    u = (lon / (2 * math.pi) + 0.5) * W - 0.5
    v = (0.5 - lat / math.pi) * H - 0.5
    return u.astype(np.float32), v.astype(np.float32)


_cache: dict = {}


def faces(pano: np.ndarray, size: int) -> list[np.ndarray]:
    H, W = pano.shape[:2]
    key = (W, H, size)
    if key not in _cache:
        _cache[key] = [_maps(R, size, W, H) for R in face_rotations()]
    return [cv2.remap(pano, u, v, cv2.INTER_AREA if W / 4 > size * 1.5 else cv2.INTER_LINEAR,
                      borderMode=cv2.BORDER_WRAP) for u, v in _cache[key]]


def rotmat_to_quat(R: np.ndarray) -> list[float]:
    """[w, x, y, z] (COLMAP order)."""
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    x = math.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2
    y = math.sqrt(max(0.0, 1 - R[0, 0] + R[1, 1] - R[2, 2])) / 2
    z = math.sqrt(max(0.0, 1 - R[0, 0] - R[1, 1] + R[2, 2])) / 2
    x = math.copysign(x, R[2, 1] - R[1, 2])
    y = math.copysign(y, R[0, 2] - R[2, 0])
    z = math.copysign(z, R[1, 0] - R[0, 1])
    return [w, x, y, z]


def quat_to_rotmat(q) -> np.ndarray:
    w, x, y, z = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


VIDEO_MIN_LAT = -40.0   # deg: below this the photographer holding the 360 video camera fills the frame (12/23)
TRIPOD_MIN_LAT = -65.0  # deg: tripod legs around the nadir of a tripod photo


def low_lat_mask(face_index: int, size: int, min_lat_deg: float) -> np.ndarray:
    """True where a cube-face pixel looks further down than min_lat_deg (rig frame: y down)."""
    R = (face_rotations() + [down_rotation()])[face_index]
    f = size / 2.0
    j, i = np.meshgrid(np.arange(size) + 0.5, np.arange(size) + 0.5)
    cam = np.stack([(j - f) / f, (i - f) / f, np.ones_like(j)], -1)
    rig = cam @ R
    lat = np.degrees(np.arctan2(-rig[..., 1], np.hypot(rig[..., 0], rig[..., 2])))
    return lat < min_lat_deg


DOWN = 5


def down_rotation() -> np.ndarray:
    """cam_from_rig of a straight-down face (not used for SfM: only for floor textures from tripod photos)."""
    fwd = np.array([0.0, 1.0, 0.0])
    down = np.array([0.0, 0.0, -1.0])
    return np.stack([np.cross(down, fwd), down, fwd])


def face_from_pano(pano: np.ndarray, R: np.ndarray, size: int) -> np.ndarray:
    H, W = pano.shape[:2]
    u, v = _maps(R, size, W, H)
    return cv2.remap(pano, u, v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
