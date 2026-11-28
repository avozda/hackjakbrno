"""Lightweight OpenCV BEFORE<-AFTER tray alignment for vision LLMs (no torch/scipy needed).

Warps the AFTER tray photo into BEFORE's viewpoint using SIFT + MAGSAC homography when the tray
plane registers cleanly. Keeps AFTER untouched whenever registration is weak or would clip too
much of the tray (e.g. close-ups, different trays, heavy motion blur).
"""

from __future__ import annotations

import cv2
import numpy as np

WORK_SIDE = 1024
MIN_INLIERS = 40
MIN_IN_FRAME = 0.85


def _decode(data: bytes) -> np.ndarray | None:
    arr = np.frombuffer(data, np.uint8)
    if arr.size == 0:
        return None
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def _gray_scaled(bgr: np.ndarray) -> tuple[np.ndarray, float]:
    h, w = bgr.shape[:2]
    s = min(1.0, WORK_SIDE / max(h, w))
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if s < 1.0:
        g = cv2.resize(g, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    return g, s


def align_after_to_before(before_jpg: bytes, after_jpg: bytes, quality: int = 90) -> tuple[bytes, bool]:
    """Return (aligned_after_jpg, aligned). Falls back to (after_jpg, False) on weak geometry."""
    b = _decode(before_jpg)
    a = _decode(after_jpg)
    if b is None or a is None:
        return after_jpg, False
    bh, bw = b.shape[:2]
    ah, aw = a.shape[:2]
    if min(bh, bw, ah, aw) < 64:
        return after_jpg, False

    gb, sb = _gray_scaled(b)
    ga, sa = _gray_scaled(a)
    sift = cv2.SIFT_create(nfeatures=3000)
    kb, db = sift.detectAndCompute(gb, None)
    ka, da = sift.detectAndCompute(ga, None)
    if db is None or da is None or len(kb) < 12 or len(ka) < 12:
        return after_jpg, False

    matches = cv2.FlannBasedMatcher({"algorithm": 1, "trees": 5}, {"checks": 48}).knnMatch(da, db, k=2)
    good = [m for pair in matches if len(pair) == 2 for m, n in (pair,) if m.distance < 0.75 * n.distance]
    if len(good) < MIN_INLIERS:
        return after_jpg, False

    src = np.float32([ka[m.queryIdx].pt for m in good]) / sa
    dst = np.float32([kb[m.trainIdx].pt for m in good]) / sb
    H, inl = cv2.findHomography(src, dst, cv2.USAC_MAGSAC, ransacReprojThreshold=6.0, maxIters=3000)
    if H is None or inl is None:
        return after_jpg, False
    if int(inl.sum()) < MIN_INLIERS:
        return after_jpg, False

    det = float(np.linalg.det(H[:2, :2]))
    if not (0.25 < det < 4.0):
        return after_jpg, False

    # Verify the warped image covers most of BEFORE's canvas (avoids clipping off dishes).
    mask = cv2.warpPerspective(np.ones((ah, aw), np.uint8), H, (bw, bh), flags=cv2.INTER_NEAREST)
    if float(mask.mean()) < MIN_IN_FRAME:
        return after_jpg, False

    warped = cv2.warpPerspective(a, H, (bw, bh), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(128, 128, 128))
    ok, buf = cv2.imencode(".jpg", warped, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        return after_jpg, False
    return buf.tobytes(), True
