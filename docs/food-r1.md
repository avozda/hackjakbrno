# Food-R1: přepnutí, dotrénování, nasazení

Stav: 28. 11. 2026. Odhad zbytku jídla je za jedním přepínačem (`app/vision/food_r1.py`); nádoby, masky, jídelníček, kJ a bílkoviny zůstávají společné. Skutečný Food-R1 tu zatím neběžel (plné bf16 váhy 17,5 GB se do 31 GB RAM jako float32 nevejdou; na CPU jde hotový komunitní GGUF, kap. 5); zkoušelo se se zástupným `qwen2.5vl:3b` v Ollamě.

Značky: **[B]** ověřeno během (kód proti skutečnému endpointu nebo skutečnými daty), **[D]** ověřeno jen z dokumentace (verze, zdroj), **[N]** neověřeno.

## 1. Přepnutí (jeden kontrolní příkaz)

```powershell
$env:VISION_ESTIMATOR = "food_r1"
$env:FOOD_R1_URL      = "http://<stroj>:8080/v1"   # OpenAI-kompatibilní endpoint (vLLM, llama-server)
$env:FOOD_R1_MODEL    = "food-r1-tray"             # jméno z GET /models (--served-model-name / --alias)
.venv\Scripts\python.exe -m training.check_food_r1
```

- `check_food_r1` ověří proměnné, endpoint a jméno modelu, pošle jeden pár stejnou cestou jako pipeline a vypíše `OK`, nebo seznam problémů; kód 0 jen když každá složka dostala čisté číslo. [B] (Ollama, zástupný model)
- Pak **restartovat uvicorn ze stejného prostředí**: `ESTIMATOR` se čte při importu `pipeline.py`. [B]
- Volitelné proměnné: `FOOD_R1_TIMEOUT` (s, 600), `FOOD_R1_MAX_TOKENS` (2048), `FOOD_R1_RETRIES` (další pokusy při výpadku spojení / HTTP 5xx, 1), `FOOD_R1_API_KEY` (Bearer token, pro `vllm --api-key`). [B]
- **Zpět na pipeline:** `VISION_ESTIMATOR=pipeline` (nebo proměnnou smazat) a restart. [B]
- **Při potížích** [B]: endpoint nedostupný, HTTP chyba, zkrácená odpověď nebo odpověď mimo formát → `pipeline.analyze` nechá vlastní odhad a přidá varování „Food-R1 nedostupný“; zkoušeno i na živém `analyze` s mrtvým portem. Složka, kterou odpověď jasně nepokrývá, je `None` a drží se u ní odhad pipeline. Pád endpointu uprostřed dávky evaluace: běh pokračuje, nezodpovězené tácy se označí `neurceno` a po obnovení se doplní jen chybějící z cache (`tests/test_food_r1_data.py`).

## 2. Co model vrací a jak se čte

Prompt a odpověď jsou v `food_r1.py` a stejné je zapisuje `make_food_r1_jsonl.py`: dvě fotky (před, po) + seznam složek → `{"<složka>": <celé číslo 0–100 zbylo>}`.

- Parsování nikdy nehádá [B]: bere poslední objekt JSON, který pojmenovává složku; odřízne `<think>…</think>` (i samotné `</think>`), čte z `<answer>…</answer>`; zkrácený `<think>` nebo `<answer>` = vše `None`; názvy se spárují bez ohledu na velikost písmen, diakritiku a interpunkci jen při jednoznačné shodě; `"50%"` a `"12,5"` projdou; mimo 0–100, nečíslo, `true`, `NaN` a 0,48 (zlomek, nebo 0,48 %?) jsou `None`. Každý případ má test.
- **Originální Food-R1** píše `<think>…</think><answer>…</answer>` a odpovídá větou o jídle a kcal, ne JSONem. [D] (kód autorů `rewards.py`, GitHub hustvl/Food-R1). Bez dotrénování tedy všechny složky dopadnou na `None` a pipeline pokračuje. Dotrénovaný model (cíle jsou čistý JSON bez think) je pro adaptér nejjednodušší případ.
- **Chat template je zdroj pravdy z `models/Food-R1/chat_template.jinja`** [B]: text, který endpoint vidí z `food_r1.ask`, je znak po znaku shodný s tím, co ms-swift při tréninku udělá z řádku JSONL (`<image><image>` → dvakrát `<|vision_start|><|image_pad|><|vision_end|>`); generační prompt je `<|im_start|>assistant\n`, `<think>` se v něm neotevírá. Kontrola: `python -m training.check_food_r1_template`. Platí i pro dotrénovaný model, protože LoRA šablonu nemění.
- Food-R1 byl trénovaný a hodnocený s jednou fotkou na dotaz. Dvě fotky v jedné zprávě šablona i architektura podporují [B, šablona], kvalita je [N].

## 3. Trénovací data

```powershell
.venv\Scripts\python.exe -m training.make_food_r1_jsonl --e2e-split --out data/food_r1/e2e
.venv\Scripts\python.exe -m training.check_food_r1_jsonl --dir data/food_r1/e2e
```

(na GPU stroji `scripts/food_r1/02_prepare_data.sh`, které to dělá včetně validace) [B]

- `--e2e-split` drží stranou stejné dny FLIC jako `training.eval_flic_e2e` a tedy jako `*_flic_cv` hlavy pipeline: `val.jsonl` = dev dny (62 táců), `test.jsonl` = testovací dny (69 táců), zbytek `train.jsonl` (151 táců FLIC). Jen tak jde R1 s pipeline srovnat. **Staré `data/food_r1/{train,test}.jsonl` toto nesplňují**: `train` obsahuje všech 8 vynechaných dnů a `test` je jiný den (19. 7.). K porovnání s pipeline je nepoužívat. [B]
- Syntetika (`--syntetika data/fnusa_syntetika`, `WITH_SYNTHETIC=1`): řádky `simulovano=0` se vynechají, dělí se podle zdrojové fotky (2 ze 14 zdrojů jdou do `val_syn.jsonl`, jen sanity), do testu nikdy; s ní train 271 / val_syn 20. **Je odvozená z fotek FNUSA, na cloud jen se souhlasem** (viz kap. 6). [B]
- Validátor kontroluje formát, shodu textu s adaptérem, existenci fotek, že žádný tác/den/zdrojová fotka není ve dvou souborech a že žádný vynechaný den není v `train`. [B]
- **FLIC je posunutý k dojedeným porcím**: na `test` průměr zbylo 16 %, medián 2 %, jen 14 % cílů má ≥ 50 % zbylo; konstanta „vše snědeno“ má MAE 15,5 %. Dotrénovaný model se snadno naučí tipovat nízká čísla a konstantu skoro vyrovná, aniž by se díval na fotky (zástupný 3B odpověděl všude 0 % a dostal přesně MAE konstanty). Proto hodnotit vždy proti konstantě a sledovat citlivost upozornění (≥ 50 % zbylo), ne jen MAE. [B]
- **Rozlišení trénink/provoz se liší** [B]: FLIC fotky jsou 640×480 (300 vizuálních tokenů na fotku), FNUSA fotky 2048×1536 se posílají v 1280×960 (1200 tokenů; při stropu `IMAGE_MAX_TOKEN_NUM=1024` ~1024). Model se tedy učí na malých fotkách a pracuje s velkými; jestli to vadí, ukáže až srovnání na reálných párech FNUSA [N]. Reálné vážené páry FNUSA zatím neexistují.

## 4. Cesta A: GPU stroj (vLLM + ms-swift)

Skripty v `scripts/food_r1/`, každý jeden krok, bash pro Linux; **žádný nebyl spuštěn na GPU** (kontrolovány syntaxí a kroky 02, 04-příprava a 05 skutečným během na tomto PC [B]; samotné `hf download`, `swift sft`, `swift export`, `vllm serve` [D]/[N]).

| Krok | Skript | Co dělá |
|---|---|---|
| 0 | `requirements-food-r1.txt` (+ `.lock.txt`) | Python 3.11, torch 2.9.0, vllm 0.13.0, transformers 4.57.6, peft 0.17.1, accelerate 1.12.0, deepspeed 0.17.6, qwen-vl-utils 0.0.14, ms-swift 4.6.1, datasets 4.8.4 |
| 1 | `01_download.sh` | `hf download zy12123/Food-R1 --revision c70e0d65…` (17,5 GB) + kontrola velikosti |
| 2 | `02_prepare_data.sh` | JSONL v dělení jako e2e + validace; syntetika/FNUSA jen s `WITH_SYNTHETIC=1` / `WITH_FNUSA=1` |
| 3 | `03_train_lora.sh` | `swift sft` LoRA r8, `--tuner_type` (v 3.x `--train_type`, skript pozná sám), `IMAGE_MAX_TOKEN_NUM=1024`, 3 epochy, uložení po epochě |
| 4 | `04_serve.sh` | sloučení (`swift export --merge_lora`), doplnění chybějících souborů z báze, strop pixelů, `vllm serve` |
| 5 | `05_check.sh` | kontrola šablony + živý pár (`check_food_r1`) |
| 6 | `06_eval.sh` | `eval_food_r1` na `val` (výběr checkpointu) nebo `SPLIT=test` (jednou, na konec) |

- **Verze**: sada v `requirements-food-r1.txt` se `uv pip compile` (Python 3.11, Linux) úspěšně přeložila bez konfliktu [B], skutečně nainstalována nebyla [N]. Piny jsou z `environment.yml` autorů Food-R1 (torch/vllm/transformers/peft/deepspeed/accelerate/qwen-vl-utils) [D] a z metadat ms-swift 4.6.1 na PyPI (`datasets>=4.0`, takže `datasets==3.6.0` autorů nejde; `--train_type` se v 4.x přejmenoval na `--tuner_type`, alias nenalezen) [D]. `flash-attn` je volitelný (sdist), jinak `ATTN_IMPL=sdpa`.
- **Příkaz LoRA** je složený z dokumentovaných přepínačů ms-swift pro Qwen3-VL (`--model_type qwen3_vl`, `--freeze_vit/--freeze_aligner true`, `--target_modules all-linear`, `--lora_rank 8 --lora_alpha 32`) [D]; formát datasetu `{"messages":[…], "images":[…]}` s `<image><image>` potvrzen v ms-swift „Custom Dataset“ [D].
- **Strop pixelů musí být při tréninku i provozu stejný**: `IMAGE_MAX_TOKEN_NUM=1024` = 1 Mpx (jako autoři). `04_serve.sh` ho zapíše do `preprocessor_config.json` servírované kopie (`size.longest_edge`, výchozí hodnota modelu povoluje 16 384 tokenů na fotku) [B pro zápis, N pro to, že ho vLLM 0.13.0 respektuje; alternativa `--mm-processor-kwargs '{"size": {"shortest_edge": 65536, "longest_edge": 1048576}}'` [D]].
- **Neověřené detaily**: kam `swift export` uloží sloučený model (skript hledá ve dvou místech), zda ms-swift 4.x přijme adresář Food-R1 s `args.json` z jejich clusteru (`train_type: full`, GRPO), zda `swift sft --help` obsahuje `--tuner_type` (podle něj skript volí) [N]. Adaptér ve vLLM přes `--enable-lora` na VLM je citlivější než sloučené váhy; použit je sloučený model; vLLM ≥ 0.11.1 kvůli pádu LoRA u Qwen3-VL na 0.11.0 [D].

### Kontrolní seznam nároků (GPU)

| Co | Hodnota | Zdroj |
|---|---|---|
| VRAM trénink | LoRA 8B bf16, 2 × ~1 Mpx, dávka 1 + gradient checkpointing: odhad 24–32 GB (24 GB hraniční, 40–48 GB pohodlné) | [N] odhad z blízkých případů (ms-swift: 4B LoRA 2 × 21 GiB; DataCamp: 8B 40–45 GB bez checkpointingu) |
| VRAM provoz | ≥ 20 GB (váhy 17,5 GB + KV ~0,15 MB/token × 2,6 k) | [D] / spočteno z `config.json` |
| Disk | 18 GB model + ~17 GB sloučený + checkpointy LoRA (~0,2 GB/ks) ≈ 40 GB | spočteno |
| Stažení | 17,5 GB; při 100 Mbit/s ≈ 25 min, při 1 Gbit/s ≈ 3 min | spočteno |
| Dotrénování | 151–271 vzorků × 3 epochy × ~2,4 k vizuálních tokenů: řádově desítky minut na A100 | [N] odhad |
| Síť | stahování: HTTPS na huggingface.co (+ CDN); provoz: z API stroje TCP port vLLM (8080) na GPU stroj, nic dalšího; fotky jdou jen tam. Port nevystavovat: `HOST=127.0.0.1` + SSH tunel, nebo `HOST=0.0.0.0` + `API_KEY` + firewall jen pro API stroj | [B] kód i `FOOD_R1_API_KEY` |

## 5. Cesta B: tento CPU stroj (hotový komunitní GGUF)

Vlastní převod není potřeba: `AKMESSI/Food-R1-GGUF` (komunitní, ne od autorů Food-R1) je hotový [D]. Kolega ho rozběhl v llama.cpp na Macu M4 s Metal (30–55 s na fotku; `docs/food-r1-evaluation.md`) [D]. Koordinátor stahuje do `models\Food-R1-GGUF\`:

| Soubor | Velikost | Poznámka |
|---|---|---|
| `output/Food-R1-Q4_K_M.gguf` | 5,03 GB | zvoleno pro rychlost na CPU; karta autora GGUF ho označuje za „experimentální, nedoporučené pro odhad výživy“ a doporučuje Q6_K (6,7 GB) [D]; vliv na **podíly** nikdo neměřil [N] |
| `output/mmproj-Food-R1-F16.gguf` | 1,16 GB | projektor drží F16 (BF16 bývá na CPU pomalý, Q8 má neznámý dopad) [D] |
| `checksums.sha256` | malý | ověřuje `cpu_gguf.ps1 -Step verify` |

Stažení se ještě dokončuje (`.incomplete`), proto je zbytek **připravený a nespuštěný**. Skript `scripts/food_r1/cpu_gguf.ps1` (parser PowerShellu OK [B]) má tři kroky:

```powershell
scripts\food_r1\cpu_gguf.ps1 -Step verify    # sha256 obou souborů proti checksums.sha256
scripts\food_r1\cpu_gguf.ps1 -Step ollama    # Modelfile se 2× FROM (GGUF + mmproj) v už nainstalované Ollamě 0.40.17, pak check_food_r1
scripts\food_r1\cpu_gguf.ps1 -Step llama     # jen když Ollama projektor nezvládne: llama-server b12818
```

- **Ollama** (0.40.17, žádné nové binárky): dokumentovaná cesta pro vlastní GGUF s mmproj u Qwen3-VL neexistuje (dvojité `FROM` je popsané jen u MiniCPM-V; Ollama prý samostatné mmproj nepodporuje) [D]. Je to pokus; selže-li `ollama create`, skript vypíše, co chybí.
- **llama.cpp `llama-server`** pro Windows: `llama-b12818-bin-win-cpu-x64.zip`, 25 MB, https://github.com/ggml-org/llama.cpp/releases/tag/b12818 (build s podporou Qwen3-VL; podpora přišla v b6887, od té doby opravy OCR a `min/max_pixels`) [D]. Příkaz: `llama-server -m <Q4_K_M> --mmproj <mmproj> -c 8192 -np 1 -t 6 -ub 2048 --temp 0 --jinja --port 8080` (`-c 8192 --temp 0` jako u kolegy; `-ub 2048` je opatření [N]). Dvě fotky v jedné zprávě: kód serveru načítá všechny `image_url` části [D], pro Qwen3-VL netestováno [N].
- Souhrn nároků: disk ~6,2 GB (modely) [D]; RAM ~9 GB (5,0 + 1,2 GB soubory, KV 8192 × 147 456 B = 1,2 GB, buffery) [spočteno z `config.json`]; síť žádná, API i endpoint na 127.0.0.1.
- **Rychlost: odhad 2–6 min na pár, neměřeno** [N]. Opora: kolega 30–55 s na **jednu** fotku na GPU (Metal); tento PC nemá GPU a pár má dvě fotky (~2 × 1200 tokenů + ViT na CPU); zástupný 3B Q4 měl v Ollamě 80–140 s na studený pár při zátěži, 4 s při opakované dvojici. Použitelné pro dávkové vyhodnocení / noční běh (`eval_food_r1 --every 4`), ne pro čekání u lůžka.

## 5a. Známá omezení nedotrénovaného Food-R1 (z `docs/food-r1-evaluation.md`)

- Kcal vrací jako výběr z pár kulatých hodnot se stropem ~600 (22 % trénovacích labelů je 600; GRPO odměna `total_kcal_exact` dává 1 jen za přesnou shodu): na 14 fotkách FNUSA MAE 248 kcal, systematicky pod. **Proto se na kcal neptáme**: ptáme se na podíl po položkách a kcal počítáme z receptur (`energy_kj` z jídelníčku), tak jak to dělá adaptér.
- Složky pozná (6× přesně, 6× částečně ze 14 fotek), plete jídla v omáčce (játra → „curry“, perkelt → „pasta“).
- **Otevřená otázka:** zda GRPO trénink na kcal neoslabil obecné schopnosti, takže nedotrénovaný model na náš prompt s podíly neodpoví smysluplně (např. všude 0 % nebo kulatá čísla bez vztahu k fotkám, jako zástupný 3B).
- **Škála a cíl dotrénování:** kolega navrhuje stupně 0/25/50/75/100 % (Comstock), náš cíl v JSONL je celé číslo 0–100 (formát se nemění). Jemný cíl využije celý rozsah, ale model má z GRPO sklon k kulatým hodnotám, takže i po dotrénování může odpovídat jen několika čísly; srovnání s 5stupňovou škálou je nutné měřit (MAE vůči vážení), ne předpokládat.
- Oficiální prompt a system message jsou v `eval/infer_caloriebench80k.py` repa hustvl/Food-R1 (kolega je použil beze změny pro dotaz na kcal) [D]. **Neporovnáno** s naším promptem, text souboru tu není a další rešerše se nedělaly [N]. Shoda je ověřená jen na úrovni `chat_template.jinja` (kap. 2); obsah promptu je u nás záměrně jiný (JSON podílů místo věty o kcal).

### Ověřit po rozběhnutí (v tomto pořadí)
1. `cpu_gguf.ps1 -Step verify`: součty sedí.
2. `-Step ollama` (nebo `-Step llama`) a `check_food_r1`: **odpovídá nedotrénovaný Food-R1 na náš prompt s podíly vůbec smysluplně**, nebo vrací všude 0 % / kulatá čísla / větu místo JSONu? Zapsat odpověď i s/pár do `status/food-r1.md`.
3. 2–3 páry přes `pipeline.analyze` s `VISION_ESTIMATOR=food_r1` (`method == "food_r1"`, varování při `None`).
4. Až potom `eval_food_r1 --every 4` na `val.jsonl` a srovnání s konstantou „vše snědeno“.

## 6. Co potřebuje souhlas uživatele

1. **Stažení komunitního GGUF (6,2 GB)** probíhá z pokynu koordinátora; plné váhy (17,5 GB) se nestahují. Jen kdyby Ollama nezvládla projektor: **llama-server b12818 pro Windows (zip 25 MB)**, https://github.com/ggml-org/llama.cpp/releases/tag/b12818 (kap. 5).
2. **Cloudová GPU na dotrénování**: pronájem a cena, a hlavně zda smí na cloud fotky z FNUSA. Zadání říká, že fotky nesmí opustit nemocnici. FLIC (veřejný, CC BY 4.0) je v pořádku; syntetika je odvozená z fotek FNUSA a reálné páry FNUSA jsou jeho fotky: bez výslovného ano jen FLIC (`02_prepare_data.sh` bez příznaků). Alternativa: GPU stroj uvnitř nemocnice.
3. **Reálné vážené páry FNUSA** (na doladění a na jediné poctivé srovnání proti pipeline).

## 7. Souhrn ověření

**[B]**: adaptér proti skutečnému endpointu (Ollama `/v1`, `qwen2.5vl:3b`): formát požadavku, pořadí obrázků, odpověď v ```json, `finish_reason`; `pipeline.analyze` s `VISION_ESTIMATOR=food_r1` (`method == "food_r1"`, 2 páry FLIC) a s mrtvým endpointem (varování + odhad pipeline); `check_food_r1`, `check_food_r1_template`, `eval_food_r1` (3 vzorky, srovnání se `runs/flic_e2e_v2.csv` na 9 sdílených složkách), skripty 02 a 05 přes Git Bash, příprava kroku 04 s atrapou `vllm`; generátor + validátor JSONL; testy 33 (adaptér, parsování, 5xx s opakováním, 4xx bez, zkrácená odpověď, ne-OpenAI odpověď, API klíč, pád a obnova endpointu mezi tácy, token aritmetika, shoda šablony).
**[D]**: příkazy ms-swift/vLLM/llama.cpp a jejich verze, velikosti GGUF, chování Food-R1 (think + answer), prostředí autorů.
**[N]**: samotný Food-R1 (nespuštěn; zda odpovídá na náš prompt s podíly smysluplně, kap. 5a), kvalita se dvěma fotkami, dopad rozdílu rozlišení FLIC/FNUSA, `swift sft/export` a `vllm serve` na skutečném GPU, VRAM a časy, rychlost a import GGUF + mmproj na tomto CPU (Ollama / llama-server), shoda oficiálního promptu s naším, to že vLLM 0.13.0 respektuje strop v `preprocessor_config.json`.
