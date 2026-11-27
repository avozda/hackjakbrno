# Syntetické páry před/po (generátor `projects/syntetika_po.py --export`)

**Tato sada je syntetická.** Fotky `_po.jpg` nejsou skutečné fotky po jídle, jsou uměle vytvořené z fotek před jídlem, a hodnoty ve `vahy.csv` nejsou vážené, ale dopočítané generátorem. Popis v repu: `docs/trenovaci-sady.md`.

- `<id>_pred.jpg` = originální fotka FNUSA, `<id>_po.jpg` = synteticky „snědená“ varianta téhož tácu.
- `vahy.csv` ve formátu pipeline. **POZOR – JEDNOTKY: `gramy_pred` a `gramy_po` jsou v % PORCE, NE v gramech** (`gramy_pred = 100`, `gramy_po = zbylo %`). Reálné páry v `../fnusa/` mají gramy. Syntetika váhy nemá a `gramaz-pokrmu.csv` je po kategoriích (brambory, maso – plátek, …), ne po recepturách, takže převod na gramy by byl odhad, ne údaj. Pro regresor zbylého podílu stačí poměr `gramy_po / gramy_pred`, ten je v obou zdrojích stejný.
- `synteticke = 1`. `simulovano = 0` = položka se nesimuluje (obaly, pomazánky v krabičce) a zbylo vždy 100 %.
- Podíl je z **plochy** masky, ne z hmotnosti (kromě polévky a ohryzku, viz níže).
- **Ovoce:** nakousnuté = podíl ukousnuté plochy; ohryzek (snědeno ≥ 85 %) = zbylo 0 % (jádřinec se nejí).
- **Polévka (vztah hladina → zbylý podíl v generátoru):** snědený podíl `f` (objem) zmenší hladinu lineárně na `s = 1 − 0,28 · f^0,85` (0,72 = poměr dna k hladině misky), plocha hladiny se tedy zmenší na `s²`. Inverze: `f = ((1 − sqrt(A_po / A_pred)) / 0,28)^(1/0,85)`; při `f = 1` je miska prázdná (žádná hladina). Pro srovnání: při `f = 0,5` vychází `A_po/A_pred ≈ 0,71`, model s `(A_po/A_pred)^1,5` by z toho odhadl zbylo ≈ 60 % místo 50 %. **Ani jeden vztah není kalibrovaný** – kalibrace misky viz `../fnusa/POSTUP.md`, bod 7.
- Smí se použít: trénink/ladění regresoru zbytku, sanity check pipeline, augmentace.
- Nesmí se použít: jako důkaz přesnosti proti váze. Evaluace jen na reálných vážených párech v `../fnusa/`.
- Všechny páry pochází ze 14 fotek (23.–25. 11.); při dělení train/val dělit podle zdrojové fotky (`syn_<foto>_vNN`), ne náhodně po párech.
