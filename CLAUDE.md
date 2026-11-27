# hackjakbrno

Hackathon project built on InterSystems IRIS for Health (FHIR R4 server, SQL, vector search) with Python + LLM agents.

## Layout

- `app/` — our code. `app/config.py` loads the root `.env` and exposes connection settings + `iris_connection()`.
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

## Commands

- `make setup` — submodules, venv, `.env` (then put `OPENAI_API_KEY` in `.env`)
- `make iris-up` — start IRIS + configure FHIR server and load sample bundles (first build takes minutes)
- `make data` — create `Sample.*` SQL tables and the vector store used by the AI tutorials
- `make jupyter`, `make iris-shell`, `make update` (bump submodules to upstream)

## Conventions

- Python first: `intersystems-irispython` (`import iris`) for SQL/native API, `requests`/`fhirpy`/`fhir.resources` for FHIR, LangChain/FastMCP for agents. Avoid ObjectScript unless something genuinely needs server-side code; if so, use the objectscript-* skills and compile via the MCP server.
- Read settings from `app.config`, never hard-code credentials or keys. Never commit `.env`.
- IRIS SQL: schema-qualified names (`Sample.Person`), `TOP n` not `LIMIT`, vectors via `TO_VECTOR` / `VECTOR_COSINE`.
- Default to the latest Claude models when building LLM features.
