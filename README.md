# hackjakbrno

Hackathon workspace for building AI apps on **InterSystems IRIS for Health**: FHIR, SQL, vector search, LLM agents and MCP servers.

## Contents

| Path | What |
|---|---|
| [`app/`](app/) | Our code (`app/config.py` = shared settings) |
| [`submodules/FHIR-AI-Hackathon-Kit`](https://github.com/intersystems-community/FHIR-AI-Hackathon-Kit) | Tutorials, Docker IRIS for Health + FHIR server, sample data |
| [`submodules/iris-agentic-dev`](https://github.com/intersystems-community/iris-agentic-dev) | MCP server/CLI that lets coding agents work with a live IRIS, plus ObjectScript skills |

## Prerequisites

Docker, [uv](https://docs.astral.sh/uv/), a [Google Gemini API key](https://aistudio.google.com/apikey), and Homebrew if you want the MCP binary.

## Quick start

```sh
git clone --recurse-submodules https://github.com/avozda/hackjakbrno.git
cd hackjakbrno
make setup        # submodules + .venv (Python 3.12) + .env  -> then add GOOGLE_API_KEY to .env
make check-llm    # verify the key and the Gemini models
make iris-up      # IRIS for Health + FHIR server on localhost:52773 (SuperUser / SYS)
make data         # optional: SQL tables + Gemini-embedded vector store used by the AI tutorials
make tools        # optional: iris-agentic-dev binary for the MCP server in .mcp.json
make jupyter      # browse submodules/FHIR-AI-Hackathon-Kit/Tutorials
```

## LLM: Google Gemini

All our LLM code goes through [`app/llm.py`](app/llm.py):

```python
from langchain.agents import create_agent
from app.llm import chat_model, embed, embed_query

agent = create_agent(model=chat_model(), tools=[...])
vec = embed_query("what lowers blood glucose?")   # 1536 dims, matches the kit's VECTOR columns
```

You can change the models in `.env` (`CHAT_MODEL`, `EMBEDDING_MODEL`, `EMBEDDING_DIM`). The kit's own notebooks still use OpenAI. Treat them as a reference, or set `OPENAI_API_KEY` if you want to run them as they are.

Run `make help` to see every target.

## Endpoints

- FHIR R4: http://localhost:52773/fhir/r4/ ([Swagger UI](http://localhost:52773/fhir/swagger-ui/index.html))
- Management Portal: http://localhost:52773/csp/sys/UtilHome.csp
- Python driver: `localhost:1972`, namespace `FHIRSERVER`

## AI coding agents

- `.mcp.json` registers `iris-agentic-dev` for Claude Code (run SQL, compile ObjectScript, inspect IRIS from the agent).
- `.claude/skills/` links the skills from both submodules, so agents know the kit's FHIR, vector and agent patterns and IRIS/ObjectScript conventions.
- `CLAUDE.md` describes the project layout and environment for agents.
