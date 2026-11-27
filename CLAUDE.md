# hackjakbrno

Hackathon project built on InterSystems IRIS for Health (FHIR R4 server, SQL, vector search) with Python + LLM agents.

## Layout

- `app/` — our code. `app/config.py` loads the root `.env` and exposes connection settings + `iris_connection()`.
  - `app/llm.py` — Gemini: `chat_model()` (LangChain, pass to `create_agent`), `embed()` / `embed_query()` (1536-dim by default).
  - `app/scripts/` — `setup_vector_store.py` (Gemini rebuild of the kit's `Diabetes.VectorStore`), `check_gemini.py` (key/model smoke test).
- `mobile/` — Expo (React Native, TypeScript) app for the plate-photo client. Read `mobile/AGENTS.md` before touching Expo APIs (versions change fast). `make mobile` starts the dev server. Photos are stored in IRIS as FHIR `Binary` + `DocumentReference` (`mobile/src/fhir.ts`); the FHIR URL/credentials come from `mobile/.env.local` (copy `mobile/.env.example`; use the PC's Wi-Fi IP, not localhost).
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

## Commands

- `make setup` — submodules, venv, `.env` (then put `GOOGLE_API_KEY` in `.env`; `make check-llm` verifies it)
- `make iris-up` — start IRIS + configure FHIR server and load sample bundles (first build takes minutes)
- `make data` — create `Sample.*` SQL tables and `Diabetes.VectorStore` (Gemini embeddings)
- `make jupyter`, `make iris-shell`, `make update` (bump submodules to upstream)

## Conventions

- Python first: `intersystems-irispython` (`import iris`) for SQL/native API, `requests`/`fhirpy`/`fhir.resources` for FHIR, LangChain/FastMCP for agents. Avoid ObjectScript unless something genuinely needs server-side code; if so, use the objectscript-* skills and compile via the MCP server.
- Read settings from `app.config`, never hard-code credentials or keys. Never commit `.env`.
- IRIS SQL: schema-qualified names (`Sample.Person`), `TOP n` not `LIMIT`, vectors via `TO_VECTOR` / `VECTOR_COSINE`.
- LLM calls go through `app/llm.py` (Gemini). The kit's notebooks/skills show OpenAI code (`OpenAI()`, `ChatOpenAI`, `text-embedding-3-small`): translate those to `chat_model()` / `embed()` / `embed_query()` rather than adding OpenAI calls.
- Everything that stores or searches vectors must use the same embedding model and `EMBEDDING_DIM`. If either changes, re-embed (`make data`).
- The kit's own notebooks are OpenAI-only; running them unchanged needs `OPENAI_API_KEY`.
