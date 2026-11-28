# Napojení modelu na `app/inference`: návrh pro kolegy

Stav 27. 11. 2026. Adaptér je hotový v `app/vision/inference_adapter.py` (`VisionModel`) a splňuje `app.inference.model.Model`. Kontrakt ověřuje `tests/test_vision_inference_adapter.py`, pipeline je v něm zamockovaná. Níže je, co je potřeba na **vaší** straně. Nic z toho jsem neměnil.

## 1. Fáze fotky: před / po

- `POST /v1/patients/{id}/photos` potřebuje pole `phase` = `before` | `after` (form field).
- Fázi uložit do `DocumentReference`, například jako `category` nebo `description`.
- Fázi nést i v události `plate_photo.stored`.
- Bez fáze nejde poznat, která fotka je referenční.

## 2. Párování před/po

- Model počítá z **páru** fotek téhož podnosu. Události ale chodí po jedné.
- Navrhuju klíč páru = pacient + jídlo dne (datum, `Sn`/`Ob`/`Ve`). Ten dává `app.tray` ze štítku. Alternativně kód podnosu.
- Inference si drží poslední `before` pro klíč. Když přijde `after`, zavolá `predict`.
- Když chybí jedna z fotek, `predict` vrátí `status: "waiting_for_pair"`, nespadne (ani když událost ještě nenese receptury).

## 3. Co poslat do `predict(request)`

```python
model = VisionModel(fetch_image=lambda binary_id: <bajty Binary z IRIS>)
model.predict({
    "before_binary_id": "...", "after_binary_id": "...",   # nebo *_image_b64 / *_path
    "recipes": [r.dict() for r in app.tray.menu.lookup(date, tag_diet, tag_meal)],
})
```

- Bez IRIS jde místo `recipes` poslat `menu: {date, meal, diet}`. Použijí se kuchyňská CSV v repu.
- Výstup zachovává vaše klíče `model`, `components[{name, eaten_fraction}]` a `confidence` (0–1). Navíc přidává:
  - `remaining_fraction`, `energy_kj_eaten`, `protein_g_eaten`,
  - `confidence_label` (`ok` / `nizka` / `neurceno`), `method`,
  - souhrny v kJ a kcal, `warnings`.
- Neurčená složka má `eaten_fraction: null`, nikdy ne 0.
- Součty za tác zahrnují jen změřené složky:
  - `complete` (bool), `components_unmeasured`, `energy_kj_unknown`, `protein_g_unknown` říkají, kolik podané energie a bílkovin v součtu chybí.
  - Když se nezměří žádná složka, jsou `energy_kj_eaten`, `energy_kcal_eaten` a `protein_g_eaten` rovny `null`, ne 0.
  - Do upozornění na nízký příjem počítejte jen tácy s `complete: true` nebo po doplnění sestrou.
- Dieta 9 má na tácu dvě jídla (snídaně + přesnídávka, večeře + druhá večeře). `menu: {...}` je vrací obě; při `recipes` z IRIS to musí zajistit `app.tray.menu.lookup` (neověřeno).

## 4. Neblokovat smyčku

- Jeden pár trvá na CPU ~10–17 s.
- `predict` volat přes `await asyncio.to_thread(model.predict, request)`. Jinak se zablokuje event loop i heartbeat consumeru Kafky a skupina ho vyhodí.
- Při víc podnosech naráz držet frontu po jednom, CPU je plně vytížené.

## 5. Výběr modelu

- Env `INFERENCE_MODEL=placeholder|vision` (výchozí `placeholder`) v `app/inference/main.py`.
- Lazy import `app.vision`: torch se natáhne, jen když je zvolený.
- Uvnitř vision dál platí `VISION_ESTIMATOR=pipeline|food_r1` (viz `docs/model.md`).

## 6. Kde inference běží

- Vision potřebuje torch, transformers a ~1,7 GB vah v `models/hf`. Do odlehčeného Docker image nepatří.
- Pustit ji z `.venv` na hostu:

  ```
  .venv/Scripts/python.exe -m uvicorn app.inference.main:app --port 8001
  ```

  s `KAFKA_BOOTSTRAP_SERVERS=localhost:9094` (externí listener z compose). Kafka a api zůstanou v Dockeru.
- Závislosti: `uv pip install -r requirements-vision.txt`. Váhy: `python -m training.fetch_models` (jednorázově, pak offline).

### Předzpracování pro LLM odhad zbytků (`LEFTOVER_PREPROCESS=vision`)

- Kolegův `estimate_leftovers` (`app/tray/leftovers.py`) umí před dotazem na LLM pustit náš pipeline (`app/vision/hints.py`).
- Výchozí stav je vypnuto: bez proměnné (nebo s jinou hodnotou) se chová přesně jako dřív a `app.vision` vůbec neimportuje.
- Se zapnutím dostane LLM do promptu naše měření po položkách („about N % left“ / „could not be measured“ + jistota), výslovně jen jako vodítko. Výsledek má navíc klíč `preprocess`.
- Když pipeline selže (chybí torch, váhy, výjimka), běží odhad jako bez něj a ve `warnings` přibude „local vision preprocessing unavailable“.
- Stroj, kde běží api, potřebuje `requirements-vision.txt` a váhy v `models/hf`. Na CPU to přidá zhruba 20 s na pár fotek.
- V současném Railway image (`Dockerfile`) to běžet nemůže: chybí v něm torch i `app/vision`.
- Fotky naše část nikam neposílá; do Gemini je posílá kolegův odhad stejně jako bez přepínače.

## 7. Kam s výsledkem

- Návrh: FHIR `Observation` (nebo `NutritionIntake`, pokud ho IRIS umí) navázaná na `Patient` a obě `DocumentReference`.
  - Jedna komponenta na složku: snědený podíl, kJ, bílkoviny, jistota.
  - Celkový příjem jídla zvlášť.
- Vrácení po opravě sestrou (review) uložit jako novou verzi, ne přepisem.
- Upozornění na nízký příjem počítat až z potvrzených jídel za den. Podle ESPEN je to ≤ 50 % energetické potřeby 3 dny, ne jeden podnos.

## Soukromí

- Fotky zůstávají na stroji.
- Vision i volitelný Food-R1 běží lokálně a nic se neposílá do Gemini ani do cloudu.
