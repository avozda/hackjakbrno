"""The tight crop must never cut food off the tray (regression: a tray that photographs as grey)."""
from pathlib import Path

import pytest

from app.tray import align_pair
from app.tray.leftovers import _prepare

PHOTOS = Path(__file__).resolve().parent.parent / "hack-jak-brno-kolik-toho-pacient-snedl" / "photos-ai-guess-range"


@pytest.mark.parametrize("name,top,bottom", [
    ("chleba-sunka.jpg", 0.10, 0.80),    # apple at the top edge, Flora cup near the bottom
    ("rohliky-chleba.jpg", 0.20, 0.82),  # cheese cup at the top, apple at the bottom
])
def test_crop_keeps_the_whole_tray(name, top, bottom):
    photo = PHOTOS / name
    if not photo.exists():
        pytest.skip("challenge photos not present")
    image = align_pair._decode(_prepare(photo.read_bytes(), 1280))
    box = align_pair._detect_tray_box(image)
    if box is None:  # no crop is always safe
        return
    height = image.shape[0]
    assert box[1] <= top * height and box[3] >= bottom * height
