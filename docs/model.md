# Model „Kolik toho pacient snědl“

Stav: 27. 11. 2026, větev `model`. Návrh je univerzální, nepočítá s konkrétním tácem FNUSA.

## Úloha

Pro každou složku `c` na tácu odhadujeme `r_c = hmotnost_po / hmotnost_před`.
- Snědený podíl je `1 − r_c`.
- Přijatá energie je `Σ (1 − r_c) · E_c`, bílkoviny analogicky. `E_c` je hodnota z receptury (`_vysledek` v upravené vrstvě FNUSA).

Jídelníček (kód tácu → den, jídlo, dieta) dává **uzavřenou množinu** 2–5 receptur. Model tedy nerozpoznává jídlo z celého světa, jen rozlišuje mezi známými složkami.
Univerzální je všechno ostatní: tác, talíře, úhel telefonu, kuchyně.

## Omezení, ze kterých návrh vychází

- **Inference i trénink na CPU** (prototyp: Ryzen 5 PRO 230, 6 jader, 31 GB RAM, bez CUDA). Proto se nedolaďují velké sítě, trénují se jen malé hlavy nad zmraženými modely.
- **Fotky nesmí opustit nemocnici.** Pouze lokální open-source modely, žádné cloudové API na fotky.
- **Malá data s váhou:**
  - FLIC: 401 párů, gramy po talířích.
  - FNUSA: 14 plných tácu bez vrácených.
  - Sobotní vážení na obědě je **testovací sada**, ne trénink.

## Pipeline

| # | Stupeň | Jak | Trénuje se |
|---|---|---|---|
| 0 | Kontrola kvality | rozmazání (Laplace), nádoby v záběru | ne |
| 1 | Nádoby a geometrie | Grounding DINO tiny („plate. bowl. box. cup.“) → maska SAM 2.1 tiny → elipsa okraje → rektifikace nádoby na kružnici | ne |
| 2 | Jídlo vs. nejídlo | zmražený DINOv2-small, lineární hlava po patchích (jídlo / povrch nádoby / šmouha / cizí předmět), hrany doladí SAM 2 | ano: masky FLIC + FNUSA |
| 3 | Přiřazení složek | „před“: instance SAM 2 + SigLIP proti názvům receptur + priorita nádoby (polévka v misce), sestra opraví ťuknutím. „po“: dědí podle překryvu v rektifikovaných souřadnicích | ne (zero-shot) |
| 4 | Kolik zbylo | LightGBM: poměr ploch, rozdíl rysů DINOv2 před/po, forma jídla (kusy / plátek / kaše / sypké / tekuté), typ nádoby. Polévka: poměr elipsy hladiny a okraje + kalibrační křivka misky | ano: FLIC (+ FNUSA, až budou data) |
| 5 | Živiny a alert | výpočet z receptur, alert při opakovaném ≤ 50 % | ne |

**Proč elipsa místo šablony tácu.** Talíř je před i po jídle stejný fyzický předmět. Převod jeho okraje na kružnici na obou fotkách sjednotí perspektivu i měřítko pro každou nádobu zvlášť. Plochy jdou porovnat bez znalosti rozměrů tácu a nezáleží na tom, jak sestra drží telefon. Hranaté krabičky se rektifikují přes 4 rohy.

## Baseline (na stejné evaluaci)

- **A, poměr ploch:** `r = plocha_po / plocha_před` z masek, bez trénování.
- **B, VLM:** Qwen2.5-VL 3B přes Ollamu, lokálně. Dostane dvě fotky a seznam složek a vrátí % zbytku po složkách.
- **C, odhad od oka:** stupnice po čtvrtinách. Je to referenční úroveň ze zadání (shoda záznamů sester s vážením ~60 %).

## Evaluace

- Metrika: **MAE v % porce** po složkách. Dále po formě jídla, po datasetu a chyba v kJ a bílkovinách.
- Split podle data a jídla. Stejné jídlo nesmí být v tréninku i v testu.
- **Testovat se začne až po schválení datasetu uživatelem.**

## Modely a licence

| Model | Velikost | Licence |
|---|---|---|
| facebook/dinov2-small | 84 MB | Apache 2.0 |
| google/siglip-base-patch16-224 | 775 MB | Apache 2.0 |
| IDEA-Research/grounding-dino-tiny | 657 MB | Apache 2.0 |
| facebook/sam2.1-hiera-tiny | 149 MB | Apache 2.0 |
| qwen2.5vl:3b (Ollama) | ~3,2 GB | Qwen licence, ověřit před produkcí |

## Data

- `data/flic/`: FLIC, CC BY 4.0, staženo skriptem `training/fetch_flic.py`.
  - Váží se po talířích, ne po složkách.
  - 111 párů má druhý chod a přílohu na jednom talíři.
  - Sada je posunutá k dojedeným porcím (~84 % snědeno).
- LeFood-Set vynechán: jeden talíř pod úhlem 45°, nerelevantní.
- `data/` a `models/` jsou v `.gitignore`.

## Rozložení kódu

- `app/vision/`: inference (stupně 0–5) a FastAPI `POST /analyze`.
- `training/`: stažení dat, extrakce rysů, trénink hlav, evaluace.
- Závislosti jsou v `requirements-vision.txt`:

  ```
  uv pip install --python .venv/Scripts/python.exe -r requirements-vision.txt
  ```

## Kontrakt `/analyze` vs. návrh v `docs/ux-mvp-nemocnicni-strava.md`

Kontrakt se zatím nemění, rozhodne tým. Rozdíly:

| Téma | Teď (`app/vision/api.py`) | Návrh UX (FastAPI tok) | Dopad / doporučení |
|---|---|---|---|
| Tok | jedno synchronní `POST /analyze` s oběma fotkami | `resolve` → `photos` (fáze before/after zvlášť) → `GET estimate` → `review` | Pipeline jde rozdělit na „před“ (detekce nádob a složek při nahrání předfota) a „po“ (homografie + odhad). Výsledek po druhé fotce pak přijde rychleji a focení neblokuje. `/analyze` zůstane jako vývojový endpoint. |
| Identifikace | `date`, `meal`, `diet` z formuláře | neprůhledné `capture_id`, server zná typ jídla a dietu | Pipeline potřebuje jen seznam složek z jídelníčku. `capture_id` → (datum, jídlo, dieta) vyřeší vrstva UX. |
| Energie | kJ (`energy_kj_eaten`, `energy_kj_served`) | kcal | Přidat kcal = kJ / 4,184 do výstupu, nebo převádět ve vrstvě UX. |
| Jistota | `method` + `warnings`, žádné číslo | „jistota“ v odhadu | Zatím chybí. Kandidáti: shoda pipeline a VLM, kvalita zarovnání (počet inlierů), velikost plochy. |
| Neznámé hodnoty | `remaining: null` + důvod v `method` | `null`, ne nula | Shoda. |
| Oprava sestrou | není | `POST /review` s auditem | Patří do vrstvy UX. Pipeline vrací plochy a overlay pro kontrolu. |
| Upozornění | v návrhu „opakovaně ≤ 50 % porce“ | ≤ 50 % **energetické potřeby** 3 dny (ESPEN), z potvrzených jídel | Platí návrh UX. Alert není věc modelu, ten dodá jen snědenou energii po jídle. |
| Úložiště fotek | jen v paměti, nic se neukládá | fotky v nemocniční infrastruktuře (IRIS) | Vrstva UX uloží, pipeline čte bajty. |

## Jak přepnout na Food-R1

Odhad zbytku je za jedním přepínačem. Nádoby, masky, jídelníček, kJ, bílkoviny i API zůstávají společné.

| Proměnná | Výchozí | Význam |
|---|---|---|
| `VISION_ESTIMATOR` | `pipeline` | `food_r1` = zbytek po složkách vrací VLM přes endpoint |
| `FOOD_R1_URL` | `http://127.0.0.1:8080/v1` | OpenAI-kompatibilní endpoint (vLLM, `swift deploy`, llama.cpp server) |
| `FOOD_R1_MODEL` | `food-r1` | jméno modelu na endpointu |

Adaptér je v `app/vision/food_r1.py`.
- Pošle obě fotky a seznam receptur, čeká JSON `{receptura: % zbylo}`.
- Když endpoint neodpoví, zůstane odhad pipeline a v odpovědi API se objeví varování.
- Prompt i formát odpovědi jsou stejné jako v tréninkových datech, takže dotrénovaný model odpovídá adaptéru bez úprav.

Postup na stroji s GPU. Příkazy pro ms-swift a vLLM nejsou ověřené, ověř je podle nainstalované verze.

1. Data se generují tady, cesty k fotkám se rovnou přepíšou pro Linux:

   ```
   python -m training.make_food_r1_jsonl --flic --test-days <dny> --path-prefix /data/hackjakbrno
   ```

   Výstup je v `data/food_r1/{train,test}.jsonl`. Na GPU stroj zkopíruj `data/` do `/data/hackjakbrno/data/`.
2. Model (16,7 GB, Apache 2.0):

   ```
   huggingface-cli download zy12123/Food-R1 --local-dir Food-R1
   ```

3. LoRA. Odhad: 8B v bf16 s gradient checkpointingem potřebuje ~24 GB VRAM a 100–300 párů trvá desítky minut.

   ```
   swift sft --model Food-R1 --train_type lora --lora_rank 8 --dataset data/food_r1/train.jsonl --val_dataset data/food_r1/test.jsonl --num_train_epochs 3 --learning_rate 1e-4 --output_dir out
   ```

4. Endpoint:

   ```
   swift deploy --model Food-R1 --adapters out/<checkpoint> --infer_backend vllm --port 8080 --served_model_name food-r1
   ```

5. Na serveru s API:

   ```
   VISION_ESTIMATOR=food_r1 FOOD_R1_URL=http://<gpu>:8080/v1
   ```

   pak restartovat uvicorn. Porovnání s pipeline na stejných párech udělá `python -m training.evaluate` (ESTIMATOR nastavený v prostředí).

Ověřeno: adaptér proti falešnému endpointu (`tests/test_food_r1_adapter.py`), formát JSONL z FLIC.
Neověřeno: skutečný Food-R1, jeho výstup s „think“, příkazy ms-swift, rychlost a přesnost.

## Rizika

- **Polévka shora:** miska se počítá jako komolý kužel: `zbylo = (r³ − b³) / (1 − b³)`, kde `r = √(plocha hladiny po / před)` a `b` je poměr poloměru dna k hladině.
  - Výchozí `b = 0,72` je neověřený předpoklad, stejný jako v generátoru syntetiky. Na syntetických polévkách proto model jen zrcadlí generátor a nic neověří.
  - `b` nafituje `training/fit_soup.py` z fotek misky při známé náplni.
- **Bílé jídlo na bílém talíři** (rýže, kaše, knedlík).
- **Rozmačkané nebo rozprostřené jídlo:** plocha zůstane, hmotnost klesne. Tohle má zachytit regresor.
- **Doménový posun** FLIC (pevná kamera, italská menza) → telefon ve FNUSA. Trénovaný regresor nemusí porazit baseline A, rozhodne evaluace.
