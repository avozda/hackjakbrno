"""Before -> after registration of the tray plane (SIFT + RANSAC homography).

The tray, plate rims, compartments and the paper label do not change between the two photos,
so a homography of the tray plane carries every container found in the before photo over to
the after photo. That replaces the second (slow) container detection. When the match is weak
(another tray, heavy motion blur, plates moved off their place) the caller falls back to
detecting containers in the after photo.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

WORK_SIDE = 1024
MIN_INLIERS = 40


@dataclass
class Registration:
    H: NDArray[np.float64]  # before pixel -> after pixel
    inliers: int
    ok: bool


def _gray(img: NDArray[np.uint8]) -> tuple[NDArray[np.uint8], float]:
    s = WORK_SIDE / max(img.shape[:2])
    s = min(1.0, s)
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    if s < 1:
        g = cv2.resize(g, (round(g.shape[1] * s), round(g.shape[0] * s)), interpolation=cv2.INTER_AREA)
    return g, s


def register(before: NDArray[np.uint8], after: NDArray[np.uint8]) -> Registration:
    gb, sb = _gray(before)
    ga, sa = _gray(after)
    sift = cv2.SIFT_create(nfeatures=4000)
    kb, db = sift.detectAndCompute(gb, None)
    ka, da = sift.detectAndCompute(ga, None)
    if db is None or da is None or len(kb) < 8 or len(ka) < 8:
        return Registration(np.eye(3), 0, False)
    matches = cv2.FlannBasedMatcher({"algorithm": 1, "trees": 5}, {"checks": 64}).knnMatch(db, da, k=2)
    good = [m for m, n in (p for p in matches if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < 8:
        return Registration(np.eye(3), len(good), False)
    src = np.float32([kb[m.queryIdx].pt for m in good]) / sb
    dst = np.float32([ka[m.trainIdx].pt for m in good]) / sa
    H, inl = cv2.findHomography(src, dst, cv2.USAC_MAGSAC, ransacReprojThreshold=6.0, maxIters=5000)
    if H is None:
        return Registration(np.eye(3), 0, False)
    n = int(inl.sum())
    # sanity: no mirroring, scale change within 0.5x-2x
    det = float(np.linalg.det(H[:2, :2]))
    return Registration(H, n, n >= MIN_INLIERS and 0.25 < det < 4.0)


def warp_mask(mask: NDArray[np.bool_], H: NDArray[np.float64], shape: tuple[int, int]) -> NDArray[np.bool_]:
    return cv2.warpPerspective(mask.astype(np.uint8), H, (shape[1], shape[0]), flags=cv2.INTER_NEAREST).astype(bool)
