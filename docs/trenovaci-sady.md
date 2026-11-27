# Trénovací sady, natrénované váhy a výsledky

Co je v repu, co zůstává jen lokálně a jak to získat znovu. Návrh modelu a evaluace: `docs/model.md`. Sběr reálných vážených párů: `docs/sber-dat.md`.

## Přehled

| Co | Kde | V repu | Jak získat |
|---|---|---|---|
| FLIC (páry před/po z jídelny, vážené) | `data/flic/` | ne (288 MB) | `python -m training.fetch_flic` |
| **Syntetické** páry FNUSA (140 párů) | `data/fnusa_syntetika/` | ano (84,5 MB) | generátor mimo repo, viz níže |
| Reálné vážené páry FNUSA | `data/fnusa/` | ne (fotky neopouštějí stroj) | nafotit a zvážit podle `docs/sber-dat.md` |
| Ruční obrysy porcí na fotkách FNUSA | `training/annotations/fnusa_porce_*.json` | ano | jen souřadnice a metadata jídla, bez obrazových dat |
| Natrénované hlavy | `models/amount_lgbm*.txt`, `models/food_head*.npz` | ano | `training.train_amount`, `training.train_food_head` |
| Stažené základní modely (SAM 2.1, Grounding DINO, DINOv2, SigLIP) | `models/hf/` | ne (1,7 GB) | `python -m training.fetch_models` |
| Výsledky end-to-end evaluace na FLIC | `runs/flic_e2e*.csv` | ano | `python -m training.eval_flic_e2e` |

`data/`, `models/` a `runs/` jsou v `.gitignore`; soubory označené „ano“ jsou přidané výslovně (`git add -f`).

## FLIC

- FLIC: A Real-World Dataset for Visual Estimation of Food Leftovers in Canteens. Piccoli a kol., Applied Sciences 2026; 16(11):5465, https://doi.org/10.3390/app16115465. Licence CC BY 4.0.
- Struktura: `FLIC_grams.csv` (gramy a počty pixelů po chodech před a po), `FLIC_menu.csv` (den + chod → jídlo), `full_images` a `full_masks` (před), `left_images` a `left_masks` (po).
- Váží se po talířích, ne po složkách. 111 párů má druhý chod a přílohu na jednom talíři.
- Sada je posunutá k dojedeným porcím (asi 84 % snědeno), proto se každé číslo uvádí proti konstantě „vše snědeno“.

## Syntetické páry FNUSA

Vznikly ze 14 fotek táců FNUSA (23.–25. 11.), 10 variant na fotku, celkem 140 párů a 520 složek. Původní fotky jsou v repu ve složce `hack-jak-brno-kolik-toho-pacient-snedl/fotky/`.

**Tato sada je syntetická.** Fotky `_po.jpg` nejsou skutečné fotky po jídle, jsou uměle vytvořené z fotek před jídlem, a hodnoty ve `vahy.csv` nejsou vážené, ale dopočítané generátorem.

- `<id>_pred.jpg` je originální fotka, `<id>_po.jpg` synteticky „snědená“ varianta téhož tácu.
- `vahy.csv` má formát pipeline, ale **`gramy_pred` a `gramy_po` jsou v % porce, ne v gramech** (`gramy_pred = 100`, `gramy_po` = zbylo %). Reálné páry v `data/fnusa/` mají gramy. Pro regresor stačí poměr `gramy_po / gramy_pred`, ten je v obou zdrojích stejný.
- `synteticke = 1`. `simulovano = 0` znamená položku, která se nesimuluje (obaly, pomazánky v krabičce); zbylo vždy 100 % a z tréninku se vyřazuje.
- Podíl je z plochy masky, ne z hmotnosti, kromě polévky a ohryzku.
- Ovoce: nakousnuté = podíl ukousnuté plochy; ohryzek (snědeno ≥ 85 %) = zbylo 0 %.
- Polévka: snědený podíl objemu `f` zmenší hladinu na `s = 1 − 0,28 · f^0,85` (0,72 je poměr dna k hladině misky), plocha hladiny se zmenší na `s²`. Inverze: `f = ((1 − sqrt(A_po / A_pred)) / 0,28)^(1/0,85)`. **Vztah není kalibrovaný** a pipeline sdílí stejný předpoklad o tvaru misky, takže syntetika ho jen zrcadlí.
- Smí se použít na trénink a ladění regresoru zbytku, kontrolu funkčnosti pipeline a augmentaci.
- Nesmí se použít jako důkaz přesnosti proti váze. Evaluace jen na reálných vážených párech.
- Při dělení train/val dělit podle zdrojové fotky (`syn_<foto>_vNN`), ne náhodně po párech.
- Kontrola formátu: `python training/check_sber.py --data data/fnusa_syntetika`. Sanity běh: `python -m training.evaluate --data data/fnusa_syntetika --allow-synthetic`.
- Generátor `syntetika_po.py --export` zatím není v tomto repu.

## Natrénované hlavy

| Soubor | Skript | Poznámka |
|---|---|---|
| `models/amount_lgbm.txt` | `training.train_amount` | regresor zbylého podílu (LightGBM) |
| `models/food_head.npz` | `training.train_food_head [--fnusa-weight 5]` | lineární hlava masky jídla (mean, std, w, b); trénovaná i na fotkách FNUSA, soubor obsahuje jen váhy, žádná obrazová data |
| `models/amount_lgbm_flic_cv.txt`, `models/food_head_flic_cv.npz` | `training.eval_flic_e2e` | varianty natrénované bez vynechaných táců FLIC, jen pro end-to-end evaluaci |

## Výsledky v `runs/`

- `flic_e2e_v1.csv`: 1. běh, 69 vynechaných táců.
- `flic_e2e_v2.csv`, `flic_e2e.csv`: 2. běh po opravě párování nádob. MAE na nalezených složkách 17,0 % porce proti 14,8 % u konstanty „vše snědeno“, 19 % složek nenalezeno (35 ze 182).
- Proti váze na tácech FNUSA zatím žádné číslo není.
