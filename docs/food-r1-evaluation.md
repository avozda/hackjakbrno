# Food-R1 vs. CalorieK na fotkách nemocničních podnosů

Test z 27.–28. 11. 2026. Cíl: zjistit, jestli veřejné modely pro odhad kalorií z fotky
([Food-R1](https://github.com/hustvl/Food-R1), [CalorieK](https://huggingface.co/Dralkh/CalorieK))
použitelně fungují na podnosech z kuchyně FNUSA.

## TL;DR

- Oba modely kalorie **systematicky podhodnocují**. Číslo kcal z fotky se nedá použít.
- **Food-R1** je lepší (MAE 248 kcal, 35 %) a hlavně **správně pozná složky podnosu** (6× přesně, 6× částečně ze 14).
- **CalorieK** vrací skoro konstantu 180–350 kcal (MAE 420 kcal, 61 %). Podnos s víc talíři je mimo jeho doménu.
- Food-R1 má **naučený strop ~600 kcal**: vybírá z několika kulatých hodnot, které zná z trénovacích labelů.
  Promptem ani násobením koeficientem se to opravit nedá.
- Doporučení: kalorie plného podnosu známe z jídelníčku. Model používat na **odhad snědeného podílu
  každé položky**, kalorie počítat z receptur.

## Setup

| | Food-R1 | CalorieK |
|---|---|---|
| Typ | VLM, Qwen3-VL-8B (SFT + GRPO) | SigLIP2-base + regresní hlava (5 čísel) |
| Checkpoint | komunitní GGUF [`AKMESSI/Food-R1-GGUF`](https://huggingface.co/AKMESSI/Food-R1-GGUF), Q6_K (6,7 GB) + `mmproj-Food-R1-F16` (1,2 GB), checksumy ověřeny | [`Dralkh/CalorieK`](https://huggingface.co/Dralkh/CalorieK) `caloriek.pt` (375 MB) |
| Runtime | llama.cpp (`brew install llama.cpp`), Metal | PyTorch na CPU |
| Rychlost (M4, 16 GB) | 30–55 s / fotka | 0,06 s / fotka |

Originální Food-R1 v bf16 má 17,5 GB, na 16 GB Macu se nevejde. Oficiální inference
(`eval/infer_caloriebench80k.py`) potřebuje CUDA.

Food-R1 dostal přesně prompt a system message z oficiálního `eval/infer_caloriebench80k.py`, temperature 0:

```bash
llama-server -m ~/models/food-r1/Food-R1-Q6_K.gguf \
  --mmproj ~/models/food-r1/mmproj-Food-R1-F16.gguf \
  --host 127.0.0.1 --port 8088 -c 8192 -ngl 99 --temp 0
# POST /v1/chat/completions, obrázek jako data:image/jpeg;base64
```

CalorieK podle ukázky z model card.

**Data:** 14 fotek plných podnosů z `hack-jak-brno-kolik-toho-pacient-snedl/fotky/` (snídaně 6, oběd 5, večeře 3).
Ground truth je `energie_kcal_vypocet` z `fotky-prehled.csv`. Vše běželo lokálně, žádná fotka neopustila počítač.

## Výsledky

| Model | MAE | Bias | MAPE | do ±100 kcal |
|---|---|---|---|---|
| Food-R1 (Q6_K) | 248 kcal | −248 | 35 % | 3/14 |
| CalorieK | 420 kcal | −420 | 61 % | 0/14 |

| Foto | Jídlo | Jídelníček | Skut. | Food-R1 | CalorieK | Food-R1 rozpoznal |
|---|---|---|---:|---:|---:|---|
| WA0013 | Sn | chléb, jablko, máslo, šunka | 431 | 400 | 232 | bread, apple, ham, butter ✅ |
| WA0012 | Sn | jablko, máslo, šunka, (chléb) | 508 | 400 | 254 | apple, bread, ham, butter ✅ |
| WA0014 | Sn | banketka, chléb, máslo, šunka, jablko | 527 | 450 | 288 | bread, apple, processed meat, butter ✅ |
| …9322 | Sn | máslo, tvaroháček, loupáček 2 ks | 680 | 300 | 208 | bagel + cream cheese ◐ |
| …4862 | Sn | máslo, tvaroháček, loupáček 2 ks | 680 | 300 | 203 | bagel + cream cheese ◐ |
| …5018 | Sn | banketka, chléb, máslo, žervé, jablko | 611 | 350 | 212 | bread, apple, dairy ◐ |
| …4522 | Ob | brambory, kapusta, polévka, vepřová pečeně | 695 | 600 | 325 | pork, potatoes, soup ✅ |
| …9078 | Ob | cuketová polévka, vepřový perkelt | 747 | 600 | 347 | „pasta with creamy sauce“ ❌ |
| …3714 | Ob | drůbeží játra, květáková polévka, rýže | 943 | 600 | 353 | rice, meat in sauce ◐ |
| …7262 | Ob | brambory, filé, rajská polévka, salát | 815 | 450 | 230 | fish, potatoes, salad, sauce ✅ |
| …3529 | Ob | drůbeží játra, květáková polévka, rýže | 943 | 600 | 342 | „chicken curry with rice“ ❌ |
| WA0016 | Ve | hruška, chléb, hermelínová pomazánka | 548 | 300 | 177 | bread, pear, yogurt ✅ |
| WA0017 | Ve | banán, zakarpatská pomazánka, (rohlík) | 670 | 300 | 235 | bread, banana, yogurt ◐ |
| WA0015 | Ve | hruška, chléb, pomazánka, banketka, eidam | 723 | 400 | 240 | bread, pear, dairy ◐ |

Hodnocení ✅ / ◐ / ❌ je ruční porovnání s jídelníčkem.

## Proč má Food-R1 strop ~600 kcal

**1. Trénovací labely.** Rozložení kcal v test splitu
[CalorieBench-80K](https://huggingface.co/datasets/zy12123/CalorieBench-80K) (5 000 jídel; labely generoval GPT-4):

| | |
|---|---|
| 600 kcal | **22 % labelů, nejčastější hodnota** |
| 700–799 kcal | 0,9 % |
| ≥ 700 kcal | 8,7 % (hlavně 800 a 1 200) |
| medián / průměr | 350 / 400 kcal |
| násobky 50 | 89 % |

Jde o fotky jednoho jídla (z MM-Food-100K), ne celých podnosů. Jídlo má v průměru 3,5 ingredience.

**2. Reward za přesnou shodu.** GRPO v `foodr1/rewards.py` používá `total_kcal_exact`: 1 jen když se
číslo rovná labelu, jinak 0. Odpověď 750 na label 800 dostane stejnou nulu jako 100. Model se tak naučí
sázet na nejčastější hodnoty a pro „velké jídlo“ vrátí 600.

**3. Pravděpodobnosti číslic** (llama-server, `logprobs`):

| Podnos (skut.) | 1. číslice | 2. číslice | Výstup |
|---|---|---|---|
| Oběd 943 | 6: 100 % | 0: 100 % | 600 |
| Oběd 695 | 6: 99 % | 0: 100 % | 600 |
| Oběd 815 | 4: 76 %, 6: 13 %, 5: 10 % | 5: 99,5 % | 450 |
| Snídaně 680 | 3: 99 % | 0: 81 %, 5: 19 % | 300 |

Číslice 7, 8 ani 9 na první pozici nemají ani 1 %. Druhá číslice je vždy jen 0 nebo 5.
S nápovědou v promptu („celý nemocniční podnos, sečti všechny položky včetně polévky“) model
polévku do seznamu přidá, ale přes 600 se nedostane.

## Pomůže vynásobit odhad koeficientem?

Poměr skutečnost / odhad Food-R1: průměr 1,64×, medián 1,66×, ale rozptyl **1,08× až 2,27×** (SD 0,42).

Koeficient je pro každou fotku spočítaný ze zbylých 13 (leave-one-out):

| Metoda | MAE | MAPE |
|---|---|---|
| Food-R1 bez úpravy | 248 kcal | 35 % |
| Food-R1 × globální koeficient | 181 kcal | 29 % |
| Food-R1 × koeficient podle typu jídla | 184 kcal | 29 % |
| **Bez modelu: průměr typu jídla z jídelníčku** | **105 kcal** | **16 %** |

Násobení nepomůže, protože model vrací jen pár hodnot (300 / 400 / 600) pro velmi různé podnosy.

## Srovnání modelů

**Food-R1**
- \+ Vrací název jídla, ingredience a gramáže, dá se napárovat na receptury.
- \+ Dá se mu dát kontext (co bylo vydáno) a ptát se na podíl snědeného.
- \+ Široký trénink (Food-101, VIREO-172, Recipe1M, Nutrition5k, MM-Food-100K).
- − Kcal je výběr z několika kulatých hodnot, strop ~600.
- − Plete si jídla v omáčce (játra → „curry“, perkelt → „pasta“).
- − Velký a pomalý, na 16 GB jen kvantizovaný.

**CalorieK**
- \+ Malý (375 MB) a rychlý, poběží i na serveru bez GPU. Vrací i makra a hmotnost.
- − Na podnosech skoro konstantní odhad, podle autora saturuje kolem 500 kcal.
- − Neříká, co na talíři je, nedá se napojit na jídelníček.
- − Trénovaný jen na Nutrition5k (~1 250 jídel z jedné US jídelny, jeden talíř focený z boku).
- Čísla z jeho model card (MAE 56 vs. 77 kcal pro Food-R1 na Nutrition5k) jsou od autora CalorieK, ne nezávislá.

## Alternativy a další kroky

Kalorie plného podnosu známe z jídelníčku. Úloha je odhadnout snědený podíl:
**snědené kcal = Σ (kcal položky × snědený podíl)**.

- **A) Food-R1 jako odhadce podílu.** Prompt se seznamem položek z jídelníčku, odpověď po položkách
  ve škále 0 / 25 / 50 / 75 / 100 % (Comstock). Nic se nestahuje. Je potřeba ověřit, jestli GRPO
  trénink neoslabil obecné schopnosti modelu.
- **B) Obecný VLM** (Qwen3-VL-8B-Instruct, Gemma 3, MiniCPM-V). Nemá strop ani kulatá čísla naučená
  z labelů, ale je to dalších 5–9 GB ke stažení. Cloud (Gemini) jen pro syntetická data, ostré fotky
  pacientů musí zůstat na místní síti.
- **C) Fotka před a po + segmentace** (MobileSAM nebo barevná segmentace na standardním tácu).
  Podíl = 1 − plocha po / plocha před. Deterministické a vysvětlitelné, ale plocha ≠ objem (polévka).
- **D) Hybrid (doporučeno).** Jídelníček → položky; VLM → přiřazení talířů a podíl; segmentace
  pro kontrolu a vizualizaci; kcal z `nutricni-hodnoty-receptury.csv`.

Validovat na syntetických snědených podnosech se známým procentem (`data/synthetic/eaten/labels.csv`,
viz `docs/synthetic-eaten-trays.md` ve větvi s generátorem).
