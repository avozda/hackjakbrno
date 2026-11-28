"""Generate "after the meal" photos from the 14 kitchen photos, with known fraction left per item.

    .venv/bin/python -m app.scripts.make_synthetic_afters             # all photos and scenarios
    .venv/bin/python -m app.scripts.make_synthetic_afters --limit 2 --scenarios all,protein_left

Per photo: "none" (nothing eaten, just re-photographed), and edited images for all / half /
protein_left / soup_only or bread_only / random, drawn by an image-editing model
(LEFTOVER_IMAGE_MODEL, Gemini). Plus real pairs: same menu on another tray (nothing eaten) and
different menus (the model should notice). Every generated after photo also gets a small
"re-shoot" (angle, zoom, exposure), unless --no-reshoot.

Writes data/leftovers/after/*.jpg and data/leftovers/labels.csv. Existing images are kept, so a
run that hit a quota can simply be repeated. Then check the labels: make review-afters.
"""

from __future__ import annotations

import argparse
import random
import sys
import time
import zlib

from PIL import Image

from app import config
from app.scripts.leftover_pairs import (AFTER_DIR, LABELS, PHOTOS, SAME_MENU, WRONG_TRAY, edit_prompt,
                                        photo_items, read_labels, rel, reshoot, scenarios, write_labels)
from app.tray.tag_reader import load_image, resize_long

GENERATED = ("all", "half", "protein_left", "soup_only", "bread_only", "random")


def generate_edit(client, model: str, im: Image.Image, prompt: str) -> Image.Image:
    from google.genai import types

    for attempt in range(3):
        try:
            resp = client.models.generate_content(
                model=model, contents=[prompt, im],
                config=types.GenerateContentConfig(response_modalities=["IMAGE"]))
            for cand in resp.candidates or []:
                for part in (cand.content.parts if cand.content else []) or []:
                    if part.inline_data and part.inline_data.data:
                        return load_image(part.inline_data.data)
            raise RuntimeError(f"no image in the answer ({resp.text if hasattr(resp, 'text') else ''!r:.200})")
        except Exception as e:
            msg = str(e)
            if "RESOURCE_EXHAUSTED" in msg:  # quota: waiting here just hangs the run
                raise
            if attempt == 2 or not any(s in msg for s in ("503", "UNAVAILABLE", "500")):
                raise
            wait = 15 * (attempt + 1)
            print(f"    retry in {wait}s: {msg[:120]}", file=sys.stderr)
            time.sleep(wait)
    raise AssertionError


def rows_for(pair_id, scenario, before, after, generator, items, requested):
    return [{
        "pair_id": pair_id, "scenario": scenario, "before": rel(PHOTOS / before), "after": rel(after),
        "generator": generator, "item_index": it.index, "recipe": it.recipe, "visual": it.visual, "meal": it.meal,
        "kind": it.kind, "energy_kj": it.energy_kj, "protein_g": it.protein_g, "carbs_g": it.carbs_g,
        "fat_g": it.fat_g,
        "requested_fraction_left": "" if f is None else f,
        "label_fraction_left": "" if f is None else f,
        "usable": "", "comment": "",
    } for it, f in zip(items, requested)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", default=config.LEFTOVER_IMAGE_MODEL, help="image-editing model")
    ap.add_argument("--scenarios", default=",".join(("none",) + GENERATED + ("same_menu", "wrong_tray")))
    ap.add_argument("--limit", type=int, default=0, help="only the first N photos")
    ap.add_argument("--no-reshoot", action="store_true")
    ap.add_argument("--max-edge", type=int, default=1536, help="long edge of images sent to / saved from the model")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--timeout", type=int, default=120, help="seconds per image request")
    args = ap.parse_args()

    wanted = set(args.scenarios.split(","))
    items_by_photo = photo_items()
    photos = sorted(items_by_photo)[: args.limit or None]
    AFTER_DIR.mkdir(parents=True, exist_ok=True)

    # Keep labels a human already checked; only (re)write rows for pairs we touch now.
    existing = read_labels() if LABELS.exists() else {}
    out: dict[str, list[dict]] = dict(existing)
    client = None
    failures = 0

    def save(img: Image.Image, path):
        img.convert("RGB").save(path, "JPEG", quality=90)

    for photo in photos:
        items = items_by_photo[photo]
        stem = photo.rsplit(".", 1)[0]
        rng = random.Random(f"{args.seed}:{photo}")
        before = resize_long(load_image(PHOTOS / photo), args.max_edge)
        for k, (scenario, fractions) in enumerate(scenarios(items, rng).items()):
            if scenario not in wanted:
                continue
            pair_id = f"{stem}__{scenario}"
            path = AFTER_DIR / f"{pair_id}.jpg"
            if not path.exists():
                if scenario == "none":
                    save(reshoot(before, zlib.crc32(pair_id.encode())), path)
                else:
                    if client is None:
                        from google import genai
                        from google.genai import types
                        client = genai.Client(api_key=config.GOOGLE_API_KEY,
                                              http_options=types.HttpOptions(timeout=args.timeout * 1000))
                    print(f"  generating {pair_id} ...", flush=True)
                    try:
                        img = generate_edit(client, args.model, before, edit_prompt(items, fractions))
                    except Exception as e:
                        failures += 1
                        print(f"  ✗ {pair_id}: {str(e)[:300]}", file=sys.stderr)
                        if "RESOURCE_EXHAUSTED" in str(e):
                            print("  quota exhausted; re-run later to continue", file=sys.stderr)
                            break
                        continue
                    if not args.no_reshoot:
                        img = reshoot(img, k + 1)
                    save(img, path)
            if pair_id not in existing:
                out[pair_id] = rows_for(pair_id, scenario, photo, path,
                                        "reshoot" if scenario == "none" else args.model, items, fractions)
            print(f"  ✓ {pair_id}")
        else:
            continue
        break  # quota

    # Real pairs from the kitchen photos.
    real = []
    if "same_menu" in wanted:
        real += [(a, b, "same_menu", [1.0] * len(items_by_photo[a])) for x, y in SAME_MENU for a, b in ((x, y), (y, x))]
    if "wrong_tray" in wanted:
        real += [(a, b, "wrong_tray", [None] * len(items_by_photo[a])) for a, b in WRONG_TRAY]
    for a, b, scenario, fractions in real:
        pair_id = f"{a.rsplit('.', 1)[0]}__{scenario}__{b.rsplit('.', 1)[0][-6:]}"
        path = AFTER_DIR / f"{pair_id}.jpg"
        if not path.exists():
            save(reshoot(resize_long(load_image(PHOTOS / b), args.max_edge), zlib.crc32(pair_id.encode())), path)
        if pair_id not in existing:
            out[pair_id] = rows_for(pair_id, scenario, a, path, "real", items_by_photo[a], fractions)

    write_labels([r for pid in sorted(out) for r in out[pid]])
    print(f"\n{len(out)} pairs in {LABELS} ({failures} generation failures). Next: make review-afters")


if __name__ == "__main__":
    main()
