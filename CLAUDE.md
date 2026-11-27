# hackjakbrno

Hackathon project built on InterSystems IRIS for Health (FHIR R4 server, SQL, vector search) with Python + LLM agents.

## Layout

- `app/` — our code. `app/config.py` loads the root `.env` and exposes connection settings + `iris_connection()`.
  - `app/llm.py` — Gemini: `chat_model()` (LangChain, pass to `create_agent`), `embed()` / `embed_query()` (1536-dim by default).
  - `app/api/` — FastAPI **api** service (:8000), the only backend the app talks to: `POST /v1/patients/resolve` (wristband code → FHIR `Patient`, conditional create), `POST /v1/patients/{id}/photos` (multipart → `Binary` + `DocumentReference` in IRIS → event on Kafka). FHIR access in `app/api/fhir.py`.
  - `app/inference/` — FastAPI **inference** service (:8001): consumes the `plate-photos` topic, runs the model (`model.py`, currently `PlaceholderModel` with a fixed answer), logs the result; `POST /v1/estimate` calls the model directly.
  - `app/events.py` — Kafka producer/consumer helpers (aiokafka). Events carry ids only; images stay in IRIS.
  - `app/tray/` — tray photo → paper tag → menu items → FHIR. `tag_crop.py` (OpenCV: find the tag, turn it upright), `tag_reader.py` (local `qwen3-vl:2b-instruct` via Ollama reads diet/meal/date; plate cross-check only when the tag is small or needed a 180° retry; tag/plate disagreement → `needs_confirmation`), `menu.py` (IRIS SQL `Kitchen.*` lookup), `fhir_store.py` (Patient by tray code, NutritionOrder, Media), `identify.py` + `api.py` (`POST /tray/identify`).
  - `app/scripts/` — `setup_vector_store.py` (Gemini rebuild of the kit's `Diabetes.VectorStore`), `check_gemini.py` (key/model smoke test), `load_kitchen.py` (kitchen CSVs → `Kitchen.*`), `seed_tray_patients.py` (test Patients `TRAY-001..005`), `eval_tray_tags.py` (accuracy on the 14 photos).
- `hack-jak-brno-kolik-toho-pacient-snedl/` — FNUSA challenge data: tray photos (`fotky/`), menu nutrition CSVs, photo ↔ menu pairing (ground truth). Read `CTI-ME.txt` first.
- `mobile/` — Expo (React Native, TypeScript) app: scan wristband QR → patient → tray photo. Read `mobile/AGENTS.md` before touching Expo APIs (versions change fast). `make mobile` starts the dev server. Talks only to the api service (`mobile/src/api.ts`); `EXPO_PUBLIC_API_URL` in `mobile/.env.local` (copy `mobile/.env.example`; the PC's Wi-Fi IP, not localhost). No IRIS credentials in the app.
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
| LLM | Google Gemini via `GOOGLE_API_KEY`; models set by `CHAT_MODEL` / `EMBEDDING_MODEL` / `EMBEDDING_DIM` in `.env` |
| Tray photos | Local only: Ollama (`brew install ollama`, `brew services start ollama`) with `TAG_MODEL=qwen3-vl:2b-instruct`. Never send tray photos to Gemini |

## Commands

- `make setup` — submodules, venv, `.env` (then put `GOOGLE_API_KEY` in `.env`; `make check-llm` verifies it)
- `make iris-up` — start IRIS + configure FHIR server and load sample bundles (first build takes minutes)
- `make data` — create `Sample.*` SQL tables and `Diabetes.VectorStore` (Gemini embeddings)
- `make kitchen` (kitchen menu → `Kitchen.*`), `make tray-patients`, `make ollama-model`, `make eval-tags`, `make tray-api`
- `make services-up` / `services-logs` / `services-down` — Kafka + api + inference via root `docker-compose.yml` (needs IRIS running; containers reach it at `host.docker.internal:52773`)
- `make jupyter`, `make iris-shell`, `make update` (bump submodules to upstream)

## Conventions

- Python first: `intersystems-irispython` (`import iris`) for SQL/native API, `requests`/`fhirpy`/`fhir.resources` for FHIR, LangChain/FastMCP for agents. Avoid ObjectScript unless something genuinely needs server-side code; if so, use the objectscript-* skills and compile via the MCP server.
- Read settings from `app.config`, never hard-code credentials or keys. Never commit `.env`.
- IRIS SQL: schema-qualified names (`Sample.Person`), `TOP n` not `LIMIT`, vectors via `TO_VECTOR` / `VECTOR_COSINE`.
- LLM calls go through `app/llm.py` (Gemini). The kit's notebooks/skills show OpenAI code (`OpenAI()`, `ChatOpenAI`, `text-embedding-3-small`): translate those to `chat_model()` / `embed()` / `embed_query()` rather than adding OpenAI calls.
- Everything that stores or searches vectors must use the same embedding model and `EMBEDDING_DIM`. If either changes, re-embed (`make data`).
- The kit's own notebooks are OpenAI-only; running them unchanged needs `OPENAI_API_KEY`.
