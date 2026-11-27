"""Cut out the annotated FNUSA portions with SAM 2 (cached) and write an overlay sheet for a
visual check: runs/fnusa_masks.jpg.

    .venv/Scripts/python.exe -m training.check_fnusa_masks
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from training.datasets import REPO, fnusa_portion_masks, fnusa_portions

COLORS = [(230, 25, 75), (60, 180, 75), (255, 225, 25), (0, 130, 200), (245, 130, 48), (145, 30, 180), (70, 240, 240)]


def main() -> None:
    tiles = []
    for photo in sorted(fnusa_portions()):
        img, pm = fnusa_portion_masks(photo)
        over = img.copy()
        for i, (p, m) in enumerate(pm):
            c = np.array(COLORS[i % len(COLORS)], np.uint8)
            over[m] = (0.45 * over[m] + 0.55 * c).astype(np.uint8)
            ys, xs = np.nonzero(m)
            if len(ys):
                cv2.putText(over, p.name[:14], (int(xs.mean()) - 60, int(ys.mean())), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 6)
                cv2.putText(over, p.name[:14], (int(xs.mean()) - 60, int(ys.mean())), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (255, 255, 255), 2)
        h = 420
        tiles.append(cv2.resize(over, (round(over.shape[1] * h / over.shape[0]), h)))
        print(f"{photo}: {len(pm)} portions, px = {[int(m.sum()) for _, m in pm]}")
    rows, row, width = [], [], 0
    for t in tiles:
        if width + t.shape[1] > 2400 and row:
            rows.append(row)
            row, width = [], 0
        row.append(t)
        width += t.shape[1]
    rows.append(row)
    W = max(sum(t.shape[1] for t in r) for r in rows)
    sheet = np.vstack([np.hstack(r + [np.zeros((420, W - sum(t.shape[1] for t in r), 3), np.uint8)]) for r in rows])
    out = REPO / "runs" / "fnusa_masks.jpg"
    out.parent.mkdir(exist_ok=True)
    cv2.imwrite(str(out), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"wrote {Path(out)}")


if __name__ == "__main__":
    main()
