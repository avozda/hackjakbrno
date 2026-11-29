# hackjakbrno

Hackathon project built on InterSystems IRIS for Health (FHIR R4 server, SQL, vector search) with Python + LLM agents.

## Layout

- `app/` — our code. `app/config.py` loads the root `.env` and exposes connection settings + `iris_connection()`.
  - `app/llm.py` — Gemini: `chat_model()` (LangChain, pass to `create_agent`), `embed()` / `embed_query()` (1536-dim by default).
  - `app/api/` — FastAPI **api** service, the only backend the app talks to (Railway in production): `POST /v1/patients/resolve` (wristband code → FHIR `Patient`, conditional create), `POST /v1/patients/{id}/photos` (multipart → `Binary` + `DocumentReference` + a FHIR `Task` in IRIS; the tag is read in a background task), `GET /v1/photos/{document_reference_id}/tray` (poll: Task status + tray match), after-meal flow: `GET /v1/patients/{id}/open-tray`, `POST /v1/photos/{before}/after`, `GET|PUT /v1/photos/{after}/leftovers` (poll / nurse correction), `GET /v1/photos/{id}/image`, `GET /v1/patients/{id}/intake`. `fhir.py` (async FHIR access, Task helpers), `tray.py` (background job: image from IRIS → `identify_tray` → result into the Task; unfinished Tasks re-run on startup), `leftovers.py` (background job: before + after photo + tray match → `estimate_leftovers` → intake `Observation`; correction; open-tray pick; low-intake summary).
  - `app/tray/` — tray photo → paper tag → menu items → FHIR. `tag_crop.py` (OpenCV: find the tag, turn it upright), `tag_reader.py` (`ChatBackend`: any OpenAI-compatible vision endpoint, i.e. local Ollama `qwen3-vl:2b-instruct` or vLLM `Qwen/Qwen3-VL-2B-Instruct` on Modal, set by `TAG_MODEL_URL` / `TAG_MODEL` / `TAG_MODEL_API_KEY`; reads diet/meal/date; plate cross-check only when the tag is small or needed a 180° retry; tag/plate disagreement → `needs_confirmation`), `menu.py` (IRIS SQL `Kitchen.*` lookup), `fhir_store.py` (NutritionOrder per patient/day/meal), `identify.py` (`identify_tray(image, patient_id)`), `items.py` (item kind soup/countable/bread/loose + normal portion from the recipe name), `leftovers.py` (`estimate_leftovers(before, after, recipes)`: hosted vision LLM via `app.llm.vision_model`, `LEFTOVER_MODEL`, returns fraction left per item), `intake.py` (eaten = Σ (1 − left) × recipe).
  - `app/scripts/` — `bootstrap_iris.py` (idempotent: FHIR endpoint + `Kitchen.*` on a fresh IRIS; the api's Railway pre-deploy step), `setup_vector_store.py` (Gemini rebuild of the kit's `Diabetes.VectorStore`), `check_gemini.py` (key/model smoke test), `load_kitchen.py` (kitchen CSVs → `Kitchen.*`), `eval_tray_tags.py` (accuracy on the 14 photos; `--url`/`--model` pick the endpoint), leftover eval: `make_synthetic_afters.py` (Gemini image edits of the 14 photos → `data/leftovers/after/` + `labels.csv`), `review_afters.py` (`data/leftovers/review.html` to correct labels), `eval_leftovers.py` (metrics + baselines, cached per pair in `eval_results/leftovers/`), shared `leftover_pairs.py`.
- `deploy/` — `iris/` (Railway IRIS image: CallIn on, password from `IRIS_PASSWORD` build arg), `modal/tag_model.py` (vLLM on Modal). Root `Dockerfile` = api image. `.railway/railway.ts` = Railway IaC (services, volume, variables; `railway config plan/apply`). Runbook: `docs/deploy.md`.
- `hack-jak-brno-kolik-toho-pacient-snedl/` — FNUSA challenge data: tray photos (`fotky/`), menu nutrition CSVs, photo ↔ menu pairing (ground truth). Read `CTI-ME.txt` first.
- `mobile/` — Expo (React Native, TypeScript) app, UI built with **HeroUI Native** components (Tailwind v4 via Uniwind: `metro.config.js`, `global.css` holds the theme overrides, `className` on any RN component). Don't hand-roll styled components; use HeroUI (`Button`, `Card`, `Chip`, `Alert`, `ListGroup`, `Avatar`, `Typography`, …). Two views, chosen on first launch and kept in AsyncStorage: nurse (`src/nurse/`: Přehled · + · Jídla, intake, tray photo flow and leftovers review) and patient (`src/patient/`: pair wristband once, then photo before/after → "odesláno"). Texts are localized (cs/en/uk): the sheet is `mobile/locales/strings.csv` (key, context, cs, en, uk; importable into Google Sheets), `npm run i18n` generates `src/i18n/strings.ts` (`npm run i18n:pull` downloads the sheet from `I18N_SHEET_URL` first); `npm run i18n:check` (before committing) fails on empty translations, keys used nowhere in `src/` and generated files out of date; in code use `t('key', {params})` from `src/i18n`, never a hard-coded string. Dish names: `mobile/locales/dishes.csv` (key = the kitchen's recipe name as the server sends it, en/uk = clean name), used by `dishName()`; `npm run i18n -- --sync-dishes` appends dishes from the kitchen CSV that the sheet doesn't have yet (they show in Czech until translated). The language is picked on the first screen and can be changed in the profile (patient and nurse). The dev menu stays Czech. Read `mobile/AGENTS.md` before touching Expo APIs. `make mobile` starts the dev server (after config changes: `npx expo start -c`). Talks only to the api service (`mobile/src/api.ts`).
- `wristband/` — static page standing in for a patient wristband: QR with a random hex code, new one per refresh (`make wristband`, http://localhost:8090). The app scans it and get-or-creates a FHIR `Patient` with identifier `urn:stoptusinapp:wristband|<code>`; tray photos are linked via `DocumentReference.subject`.
- `submodules/FHIR-AI-Hackathon-Kit/` — upstream tutorials, Docker IRIS for Health image, sample data (`Tutorials/data/`), setup scripts. **Reference only — don't edit.**
- `submodules/iris-agentic-dev/` — upstream MCP server/CLI source and ObjectScript skills. **Reference only — don't edit.**
- `.claude/skills/` — symlinks to skills in both submodules (kit: FHIR, SQL, vector, agents, IntegratedML; iris-agentic-dev: ObjectScript/IRIS SQL). Run `make submodules` if they appear broken.
- `.mcp.json` — registers the `iris-agentic-dev` MCP server against the local container (needs the binary on PATH: `make tools`).

## Local environment

| What | Value |
|---|---|
| Container | `iris-fhir` (`make iris-up` / `make iris-down`) |
| Superserver (Python driver) | `localhost:1972` |
| Web / REST / Management Portal | `http://localhost:52773/csp/sys/UtilHome.csp` |
| FHIR base URL | `http://localhost:52773/fhir/r4/` (Swagger: `/fhir/swagger-ui/index.html`) |
| Credentials | `SuperUser` / `SYS` (local dev only) |
| Namespace | `FHIRSERVER` (FHIR repo + tutorial SQL tables `Sample.*`) |
| Python | `.venv` (3.12, uv). Run with `.venv/bin/python` |
| LLM | Google Gemini via `GOOGLE_API_KEY`; models set by `CHAT_MODEL` / `EMBEDDING_MODEL` / `EMBEDDING_DIM` in `.env`. Leftovers: `LEFTOVER_MODEL` (default `CHAT_MODEL`; `openai:`/`anthropic:` prefix for other providers), `LEFTOVER_SAMPLES` (+ `LEFTOVER_QUORUM` / `LEFTOVER_GRACE`: answer once a majority of samples is back plus a 2 s grace), `LEFTOVER_THINKING` (Gemini thinking level; `low` cuts latency, `minimal` unsupported on gemini-4-hydrogen), `LEFTOVER_IMAGE_MODEL` (synthetic eval photos). Free-tier Gemini is ~20 requests/day per model: not enough for the eval |
| Tray tag model | Local Ollama (`brew install ollama`, `make ollama-model`, default `TAG_MODEL_URL=http://localhost:11434/v1`) or our vLLM on Modal (deployed) |
| Deployed | Railway project `hackjakbrno` (`api` public, `iris` private + 5 GB volume, `europe-west4`); Modal app `tag-model`. See `docs/deploy.md` |

## Commands

- `make setup` — submodules, venv, `.env` (then put `GOOGLE_API_KEY` in `.env`; `make check-llm` verifies it)
- `make iris-up` — start IRIS + configure FHIR server and load sample bundles (first build takes minutes)
- `make data` — create `Sample.*` SQL tables and `Diabetes.VectorStore` (Gemini embeddings)
- `make kitchen` (kitchen menu → `Kitchen.*`), `make ollama-model`, `make eval-tags`, `make synthetic-afters` / `make review-afters` / `make eval-leftovers`, `make api` (api on :8000 against local IRIS + Ollama), `make test`
- `make modal-deploy` (tag model; `MIN_CONTAINERS=1` keeps a GPU warm), `make api-image` / `make iris-image` (build the Railway images locally); Railway deploys: `railway up --service api`, `railway up deploy/iris --path-as-root --service iris`
- `make jupyter`, `make iris-shell`, `make update` (bump submodules to upstream)

## Conventions

- Python first: `intersystems-irispython` (`import iris`) for SQL/native API, `requests`/`fhirpy`/`fhir.resources` for FHIR, LangChain/FastMCP for agents. Avoid ObjectScript unless something genuinely needs server-side code; if so, use the objectscript-* skills and compile via the MCP server.
- Read settings from `app.config`, never hard-code credentials or keys. Never commit `.env`.
- IRIS SQL: schema-qualified names (`Sample.Person`), `TOP n` not `LIMIT`, vectors via `TO_VECTOR` / `VECTOR_COSINE`.
- LLM calls go through `app/llm.py` (Gemini). The kit's notebooks/skills show OpenAI code (`OpenAI()`, `ChatOpenAI`, `text-embedding-3-small`): translate those to `chat_model()` / `embed()` / `embed_query()` rather than adding OpenAI calls.
- Everything that stores or searches vectors must use the same embedding model and `EMBEDDING_DIM`. If either changes, re-embed (`make data`).
- The kit's own notebooks are OpenAI-only; running them unchanged needs `OPENAI_API_KEY`.
