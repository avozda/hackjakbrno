# Leftover estimate: variance over 10 runs

- 4 trays, each sent through the api 10 times (40 runs, 28 Nov 2026). All 40 completed.
- Local api + local IRIS, production model settings: `gemini-4-hydrogen`, 3 samples, thinking `low`.
- Variance = standard deviation of the 10 answers, in % of their mean. 0 % = same answer every time.
- Nothing was weighed. "Matches the photo" is a visual check.

## Summary

| Tray | Tag read | Energy eaten (kcal) | Variance | Result |
|---|---|---|---|---|
| `bambor-kapusta-vepr` | 10/10 | 331–376 of 695 | 3.6 % | matches the photo |
| `chleba-sunka` | 10/10 | 316–350 of 508 | 3.5 % | 2 of 4 items wrong (crop bug, fixed below) |
| `loupa-tvarohac` | 10/10 | 488–518 of 680 | 1.5 % | matches the photo |
| `rohliky-chleba` | 10/10 | 514–520 of 611 | 0.6 % | matches the photo |

- Tag read correctly in 40/40 runs. Ingredients come from the tag and the kitchen menu, not from the picture.
- Energy variance: 0.6–3.6 %.
- Largest swing of a single item: 10 % of its portion.
- Time per estimate: 2–11 s, median 8 s.

## Crop bug on `chleba-sunka` (fixed, see below)

The pipeline crops both photos before the model sees them (`align_pair.tight_crop_pair`, called in
`app/tray/leftovers.py`). For this tray the crop keeps only the lower half:

| Sent to the model, before | Sent to the model, after |
|---|---|
| ![before](results/chleba-sunka-model-input-before.jpg) | ![after](results/chleba-sunka-model-input-after.jpg) |

- Apple: outside the crop. Reported "not visible", counted as 100 % eaten, low confidence.
- Ham: pack cut in half. Reported "unopened", 0 % eaten, high confidence.
- Same answer in 10/10 runs.
- Cause: the tray is found by colour (slate blue). In this photo the tray is neutral grey, so only the lower rim
  passes the colour test and the crop box is drawn around that part (44 % of the photo kept).

Crop per tray:

| Tray | Cropped | Kept | Effect |
|---|---|---|---|
| `bambor-kapusta-vepr` | no | 100 % | none |
| `chleba-sunka` | yes | 44 % | apple and half of the ham pack lost |
| `loupa-tvarohac` | no | 100 % | none |
| `rohliky-chleba` | yes | 76 % | only the counter trimmed, all food kept |

## Fix

`app/tray/align_pair.py`: grey trays are now recognised, and a crop box that is not tray-shaped (about 1.4 : 1)
is rejected, so the photo goes to the model whole. Test: `tests/test_tight_crop.py`.

- `chleba-sunka` is no longer cropped. Apple and ham are now estimated in 10/10 runs.
- Checked on 18 before photos (these 4 + the 14 in `fotky/`): no crop cuts into a tray.
- The tables in the `chleba-sunka` section below are from before the fix.

`chleba-sunka`, 10 runs before and after:

| Row | Eaten before | Variance before | Eaten after | Variance after |
|---|---|---|---|---|
| Jablko | 99 g | 0.0 % | 35–45 g | 9.1 % |
| Máslo flora | 10–12 g | 6.4 % | 10–13 g | 6.3 % |
| Chléb | 78–90 g | 5.3 % | 66–72 g | 3.6 % |
| Šunka mini 50g | 0 g | 0.0 % | 18–30 g | 15.2 % |
| Energy (kcal) | 316–350 | 3.5 % | 264–291 | 3.1 % |
| Protein (g) | 7.8–8.9 | 5.1 % | 8.9–11.2 | 6.4 % |
| Carbohydrates (g) | 54.1–60.3 | 4.0 % | 39.5–44.0 | 3.6 % |
| Fat (g) | 7.5–8.2 | 2.8 % | 7.3–8.2 | 3.4 % |

In the photo: apple about half eaten, about half the ham gone.

## `bambor-kapusta-vepr`

Diet 3, lunch, 2026-11-23. Answers match the photo.

| Item | Portion | Eaten, range | Median | Variance | Confidence |
|---|---|---|---|---|---|
| Brambory vařené N | 200 g | 170–180 g | 170 g | 2.3 % | high 10× |
| Kapusta - N | 150 g | 8–15 g | 8 g | 32.2 % | high 10× |
| Polévka drůbeží s drobením N + D | 200 ml | 200 ml | 200 ml | 0.0 % | high 10× |
| Vepřová pečeně selská N | 90 g | 36–45 g | 40 g | 7.3 % | high 10× |

| Nutrient eaten | Served | Range | Median | Variance |
|---|---|---|---|---|
| Energy (kcal) | 695 | 331–376 | 350 | 3.6 % |
| Protein (g) | 38.6 | 19.2–22.2 | 20.6 | 4.5 % |
| Carbohydrates (g) | 50.1 | 34.8–36.9 | 35.3 | 1.7 % |
| Fat (g) | 37.4 | 12.2–15.0 | 13.6 | 6.0 % |
| Share of served energy (%) | 100 | 47.6–54.1 | 50.4 | 3.7 % |

## `chleba-sunka`

Diet 2, breakfast, 2026-11-24. Apple and ham are wrong in all 10 runs (crop bug above). In the photo the apple is half eaten and half the ham is gone.

| Item | Portion | Eaten, range | Median | Variance | Confidence |
|---|---|---|---|---|---|
| Jablko | 99 g | 99 g | 99 g | 0.0 % | low 10× |
| Máslo flora | 20 g | 10–12 g | 10 g | 6.4 % | high 10× |
| Chléb | 120 g | 78–90 g | 84 g | 5.3 % | medium 5×, high 5× |
| Šunka mini 50g | 50 g | 0 g | 0 g | 0.0 % | high 10× |

| Nutrient eaten | Served | Range | Median | Variance |
|---|---|---|---|---|
| Energy (kcal) | 508 | 316–350 | 331 | 3.5 % |
| Protein (g) | 18.9 | 7.8–8.9 | 8.3 | 5.1 % |
| Carbohydrates (g) | 77.1 | 54.1–60.3 | 57.2 | 4.0 % |
| Fat (g) | 13.8 | 7.5–8.2 | 7.8 | 2.8 % |
| Share of served energy (%) | 100 | 62.1–68.9 | 65.2 | 3.5 % |

## `loupa-tvarohac`

Diet 3, breakfast, 2026-11-25. Answers match the photo.

| Item | Portion | Eaten, range | Median | Variance | Confidence |
|---|---|---|---|---|---|
| Máslo (10 g) 1 ks | 10 g | 10 g | 10 g | 0.0 % | high 10× |
| Tvaroháček | 90 g | 86–90 g | 86 g | 1.6 % | high 10× |
| Loupáček 2ks | 126 g | 76–82 g | 82 g | 2.3 % | high 10× |

| Nutrient eaten | Served | Range | Median | Variance |
|---|---|---|---|---|
| Energy (kcal) | 680 | 488–518 | 510 | 1.5 % |
| Protein (g) | 13.6 | 10.4–11.0 | 10.7 | 1.4 % |
| Carbohydrates (g) | 77.0 | 50.5–54.4 | 53.7 | 1.9 % |
| Fat (g) | 35.2 | 27.1–28.5 | 28.0 | 1.1 % |
| Share of served energy (%) | 100 | 71.7–76.2 | 75.1 | 1.5 % |

## `rohliky-chleba`

Diet 9, breakfast, 2026-11-25. Answers match the photo.

| Item | Portion | Eaten, range | Median | Variance | Confidence |
|---|---|---|---|---|---|
| Jablko | 99 g | 99 g | 99 g | 0.0 % | high 10× |
| Chléb 0,12 | 120 g | 90 g | 90 g | 0.0 % | high 5×, medium 5× |
| Grahamová banketka | 20 g | 15 g | 15 g | 0.0 % | high 10× |
| Máslo (10 g) 1 ks | 10 g | 10 g | 10 g | 0.0 % | high 10× |
| Sýr žervé 50g | 50 g | 48–50 g | 49 g | 2.6 % | high 10× |

| Nutrient eaten | Served | Range | Median | Variance |
|---|---|---|---|---|
| Energy (kcal) | 611 | 514–520 | 517 | 0.6 % |
| Protein (g) | 16.0 | 13.0–13.2 | 13.1 | 0.8 % |
| Carbohydrates (g) | 87.6 | 69.7–69.9 | 69.8 | 0.1 % |
| Fat (g) | 20.1 | 19.3–19.8 | 19.5 | 1.3 % |
| Share of served energy (%) | 100 | 84.1–85.1 | 84.6 | 0.6 % |

## Notes

- Kapusta 32 %: the answers were 8 g or 15 g of 150 g. Small amounts give a large percentage.
- 0 % on the apple and ham of `chleba-sunka` means consistently wrong, not right.
- Portions are the kitchen's planned amounts, not weighed.

## Files

- `results/runs.csv`: every answer, one row per item per run (160 rows).
- `results/summary.json`: the statistics.
- `results/runs-after-fix.csv`, `results/summary-after-fix.json`: `chleba-sunka` after the fix.
- `results/run_pairs.py`, `results/analyse.py`: the scripts.
