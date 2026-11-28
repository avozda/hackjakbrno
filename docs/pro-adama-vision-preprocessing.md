# Adame: co přibylo v main a co s tím udělat

Stav `main` k 28. 11. 2026, commit `ea9959b` a novější. Tvůj backend (`app/api`, `Dockerfile`, `requirements*`, `.railway`) jsme neměnili. Jediný zásah do tvého kódu je háček v `app/tray/leftovers.py` (asi 20 řádků) a úprava vzhledu v `mobile/`.

## Co se změnilo

- **Předkrok pro odhad zbytků.** Naše lokální pipeline (`app/vision/`) umí před voláním tvého modelu změřit, kolik z každé položky zbylo, a přidat to do promptu jako vodítko. Výsledek je i ve výstupu pod klíčem `preprocess`.
- **Přepínač `LEFTOVER_PREPROCESS=vision`.** Bez něj se `estimate_leftovers` chová přesně jako dřív (stejný prompt, stejný výsledek). Hlídá to `tests/test_leftovers_preprocess.py`.
- **Mobil.** Vzhled podle Portrait Blackbar, přehled aktivních a dokončených podnosů, česky, volby Nic / Polovina / Vše nad tvojí opravou. `src/api.ts` a `src/config.ts` jsou beze změny.

## Co musíš udělat ty

1. **Nic, pokud to má běžet jako dosud.** Na Railway proměnná nastavená není, takže je předkrok vypnutý.
2. **`.railwayignore`:** přidej `data/`, `models/`, `training/`, `runs/`, `scripts/`. Jinak `railway up` nahrává o ~85 MB víc. Build to neovlivní.
3. **Když si lokálně zkopíruješ `.env.example`,** předkrok se zapne. Bez našich závislostí se přeskočí a ve `warnings` bude `local vision preprocessing unavailable`. Nechceš-li ho, řádek smaž.
4. **Mobil projdi na telefonu.** Ověřené je jen `npx tsc --noEmit`; na zařízení to nikdo nespustil. `eslint.config.js` v repu je, ale `eslint` není v `package.json`, takže lint neběžel.

## Jak předkrok zapnout tam, kde běží API

```
uv pip install --python .venv/bin/python -r requirements-vision.txt
.venv/bin/python training/fetch_models.py      # váhy do models/hf, asi 1,7 GB
echo LEFTOVER_PREPROCESS=vision >> .env        # a restart API
```

- První volání načítá modely (asi minuta), další páry trvají kolem 24 s na CPU. Odhad proto doběhne později než dnes.
- Do Railway image to zatím nejde: obraz kopíruje jen vybrané moduly a nemá torch ani váhy. Znamenalo by to přidat `app/vision/`, `models/`, závislosti z `requirements-vision.txt` a stažení vah, tedy několik GB a víc paměti. Jestli to má smysl, je na tobě.

## Co umí a co ne

- FLIC, 62 vývojových táců s váhou: chyba 7,8 % porce (předpoklad „vše snědeno“ 22,9 %), zachytí 27 z 33 případů „snědl ≤ 50 %“.
- Na skutečných tácech FNUSA proti váze to nikdo neměřil. Malé balené položky (máslo) pozná špatně.
- Jestli předkrok zlepší odhad tvého modelu, není změřené: s přidaným blokem jsme model nevolali. Dá se to zjistit přes `app/scripts/eval_leftovers.py` se zapnutým a vypnutým přepínačem.
- Fotky zůstávají na stroji, kde API běží; do hostovaného modelu jdou stejně jako dnes.

Podrobnosti: `docs/model.md`, `docs/napojeni-inference.md`.
