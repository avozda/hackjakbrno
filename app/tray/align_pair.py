"""Lightweight OpenCV BEFORE<-AFTER tray alignment, tight cropping, and dish close-ups (no torch/scipy).

1. align_after_to_before: warps the AFTER tray photo into BEFORE's viewpoint using SIFT + MAGSAC
   homography when the tray plane registers cleanly.
2. tight_crop_pair: crops an aligned BEFORE+AFTER pair tightly to the tray region (removing wasted
   floor/counter background) and rescales to max_edge so dishes get more effective pixels.
3. opencv_container_crops: detects circular plates and bowls (both white porcelain and dark navy
   soup bowls) using Hough circles verified by radial gradient alignment and interior contrast,
   returning paired BEFORE/AFTER close-up JPEGs from the same aligned coordinates.
"""

from __future__ import annotations

import cv2
import numpy as np

WORK_SIDE = 1024
MIN_INLIERS = 40
MIN_IN_FRAME = 0.85
CROP_MAX_EDGE = 512


def _decode(data: bytes) -> np.ndarray | None:
    arr = np.frombuffer(data, np.uint8)
    if arr.size == 0:
        return None
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def _encode(bgr: np.ndarray, quality: int = 90) -> bytes | None:
    ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes() if ok else None


def _resize_long(bgr: np.ndarray, max_edge: int) -> np.ndarray:
    h, w = bgr.shape[:2]
    m = max(h, w)
    if m <= max_edge:
        return bgr
    s = max_edge / m
    return cv2.resize(bgr, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)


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
    encoded = _encode(warped, quality=quality)
    if encoded is None:
        return after_jpg, False
    return encoded, True


def _detect_tray_box(bgr: np.ndarray) -> tuple[int, int, int, int] | None:
    """Locate the insulated hospital tray bounding box in pixel coords, or None if already tight/uncertain."""
    h, w = bgr.shape[:2]
    if min(h, w) < 128:
        return None
    scale = min(1.0, 640.0 / max(h, w))
    small = cv2.resize(bgr, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else bgr
    sh, sw = small.shape[:2]
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    # FNUSA insulated trays are cool slate-blue-grey (OpenCV Hue ~90..135) and soup bowls are dark navy.
    b_ch, r_ch = small[..., 0].astype(np.int16), small[..., 2].astype(np.int16)
    value_ok = (hsv[..., 2] >= 35) & (hsv[..., 2] <= 215)
    slate = ((b_ch - r_ch >= 6) & (hsv[..., 0] >= 90) & (hsv[..., 0] <= 135)
             & (hsv[..., 1] >= 18) & (hsv[..., 1] <= 185) & value_ok)
    # Some phones render the same tray as neutral grey (saturation under 18, hue meaningless). Counters,
    # floor tiles and food are warm (red over blue), so "grey and not warm" is still the tray.
    grey = (hsv[..., 1] < 40) & (b_ch - r_ch >= 0) & value_ok
    mask = (slate | grey).astype(np.uint8) * 255
    k = max(11, int(min(sh, sw) * 0.035) | 1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    areas = sorted([(cv2.contourArea(c), c) for c in contours], key=lambda t: t[0], reverse=True)
    largest_area = areas[0][0]
    if largest_area < 0.08 * sh * sw:
        return None
    pts = np.vstack([c for area, c in areas if area >= 0.15 * largest_area])
    x, y, bw, bh = cv2.boundingRect(pts)
    # Generous 6% padding on each side so rims, soup bowls, and tags near tray edges are never clipped.
    px, py = int(bw * 0.06), int(bh * 0.06)
    x1, y1 = max(0, x - px), max(0, y - py)
    x2, y2 = min(sw, x + bw + px), min(sh, y + bh + py)
    frac = ((x2 - x1) * (y2 - y1)) / float(sw * sh)
    # Only crop when the tray is genuinely smaller than the frame (worth cropping) and not a tiny fragment.
    if not (0.25 <= frac <= 0.84):
        return None
    # The tray is about 1.4 : 1. A box far from that shape found only a part of it: cropping to it
    # would cut food out of the picture (seen on a grey-looking tray), so leave the photo whole.
    aspect = max(x2 - x1, y2 - y1) / max(1, min(x2 - x1, y2 - y1))
    if not (1.1 <= aspect <= 1.9):
        return None
    return (
        max(0, int(round(x1 / scale))),
        max(0, int(round(y1 / scale))),
        min(w, int(round(x2 / scale))),
        min(h, int(round(y2 / scale))),
    )


def tight_crop_pair(before_jpg: bytes, after_jpg: bytes, *, max_edge: int = 1280,
                    quality: int = 88) -> tuple[bytes, bytes, bool]:
    """Crop an aligned BEFORE+AFTER pair to the tray region to remove wasted floor/counter pixels.

    Requires BEFORE and AFTER to share pixel geometry (same dimensions, already aligned).
    Falls back to returning (before_jpg, after_jpg, False) whenever tray bounds are uncertain or already tight.
    """
    b = _decode(before_jpg)
    a = _decode(after_jpg)
    if b is None or a is None or b.shape[:2] != a.shape[:2]:
        return before_jpg, after_jpg, False
    box = _detect_tray_box(b)
    if box is None:
        return before_jpg, after_jpg, False
    x1, y1, x2, y2 = box
    if x2 - x1 < 128 or y2 - y1 < 128:
        return before_jpg, after_jpg, False
    bc = _resize_long(b[y1:y2, x1:x2], max_edge)
    ac = _resize_long(a[y1:y2, x1:x2], max_edge)
    eb, ea = _encode(bc, quality=quality), _encode(ac, quality=quality)
    if eb is None or ea is None:
        return before_jpg, after_jpg, False
    return eb, ea, True


def _detect_dishes(bgr: np.ndarray, max_crops: int = 3) -> list[tuple[int, int, int, int]]:
    """Detect circular plates & soup bowls (both white porcelain and dark navy) via Hough + radial gradients."""
    h, w = bgr.shape[:2]
    if min(h, w) < 128:
        return []
    # Scale by short edge so plate/bowl pixel radii and blur kernel stay invariant to aspect ratio & tight-cropping.
    scale = min(1.0, 360.0 / min(h, w))
    small = cv2.resize(bgr, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else bgr
    sh, sw = small.shape[:2]
    min_dim = min(sh, sw)

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(gray)
    blur = cv2.GaussianBlur(clahe, (7, 7), 1.6)
    gx = cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.hypot(gx, gy) + 1e-6
    mag_thr = min(28.0, max(12.0, float(np.percentile(mag, 62))))
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)

    min_r = max(24, int(min_dim * 0.12))
    max_r = int(min_dim * 0.44)
    circles = cv2.HoughCircles(
        blur, cv2.HOUGH_GRADIENT, dp=1.2, minDist=int(min_r * 1.1),
        param1=85, param2=30, minRadius=min_r, maxRadius=max_r,
    )
    if circles is None:
        return []

    angles = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    ca, sa = np.cos(angles), np.sin(angles)
    cands: list[tuple[float, float, float, float]] = []
    for cx, cy, r in circles[0]:
        in_x = cx + r * ca
        in_y = cy + r * sa
        vis = (in_x >= 2) & (in_x < sw - 2) & (in_y >= 2) & (in_y < sh - 2)
        if float(vis.mean()) < 0.60:
            continue
        best_radial = np.zeros(int(vis.sum()), np.float32)
        ca_v, sa_v = ca[vis], sa[vis]
        for dr in (-2, -1, 0, 1, 2):
            xs = np.clip(np.round(cx + (r + dr) * ca_v).astype(int), 0, sw - 1)
            ys = np.clip(np.round(cy + (r + dr) * sa_v).astype(int), 0, sw - 1)
            m = mag[ys, xs]
            align = np.abs(gx[ys, xs] * ca_v + gy[ys, xs] * sa_v) / m
            strong = (m > mag_thr) & (align > 0.72)
            best_radial = np.maximum(best_radial, strong.astype(np.float32))
        radial_score = float(best_radial.mean())
        if radial_score < 0.56:
            continue
        ix1, iy1 = max(0, int(cx - r * 0.7)), max(0, int(cy - r * 0.7))
        ix2, iy2 = min(sw, int(cx + r * 0.7)), min(sh, int(cy + r * 0.7))
        patch = lab[iy1:iy2, ix1:ix2]
        if patch.size == 0:
            continue
        std_sum = float(patch[..., 0].std() + 1.5 * patch[..., 1].std() + 1.5 * patch[..., 2].std())
        if std_sum < 24.0:  # reject empty uniform slate-grey tray recesses
            continue
        score = radial_score * (0.7 + 0.3 * (r / min_dim)) * min(1.5, std_sum / 45.0)
        cands.append((score, float(cx / scale), float(cy / scale), float(r / scale)))

    cands.sort(key=lambda t: t[0], reverse=True)
    kept: list[tuple[float, float, float, float]] = []
    for c in cands:
        _, cx, cy, r = c
        if any(np.hypot(cx - k[1], cy - k[2]) < 0.82 * (r + k[3]) for k in kept):
            continue
        kept.append(c)
        if len(kept) >= max_crops:
            break

    # Sort kept dishes largest-first (main plate -> soup bowl -> side bowl) for stable labelling.
    kept.sort(key=lambda t: t[3], reverse=True)
    boxes: list[tuple[int, int, int, int]] = []
    for _, cx, cy, r in kept:
        pad = r * 1.15
        x1, y1 = max(0, int(round(cx - pad))), max(0, int(round(cy - pad)))
        x2, y2 = min(w, int(round(cx + pad))), min(h, int(round(cy + pad)))
        if x2 - x1 >= 64 and y2 - y1 >= 64:
            boxes.append((x1, y1, x2, y2))
    return boxes


def opencv_container_crops(before_jpg: bytes, after_jpg: bytes, *, max_crops: int = 3,
                           max_edge: int = CROP_MAX_EDGE, quality: int = 88) -> list[dict] | None:
    """Return aligned BEFORE/AFTER close-ups of the main circular plates and bowls (pure OpenCV)."""
    b = _decode(before_jpg)
    a = _decode(after_jpg)
    if b is None or a is None or b.shape[:2] != a.shape[:2]:
        return None
    boxes = _detect_dishes(b, max_crops=max_crops)
    if not boxes:
        return None
    out: list[dict] = []
    for i, (x1, y1, x2, y2) in enumerate(boxes, 1):
        eb = _encode(_resize_long(b[y1:y2, x1:x2], max_edge), quality=quality)
        ea = _encode(_resize_long(a[y1:y2, x1:x2], max_edge), quality=quality)
        if eb and ea:
            out.append({"label": f"dish {i}", "before": eb, "after": ea})
    return out or None
