# hackjakbrno

Hackathon workspace for building AI apps on **InterSystems IRIS for Health**: FHIR, SQL, vector search, LLM agents and MCP servers.

## Contents

| Path | What |
|---|---|
| [`app/`](app/) | Our code (`app/config.py` = shared settings) |
| [`submodules/FHIR-AI-Hackathon-Kit`](https://github.com/intersystems-community/FHIR-AI-Hackathon-Kit) | Tutorials, Docker IRIS for Health + FHIR server, sample data |
| [`submodules/iris-agentic-dev`](https://github.com/intersystems-community/iris-agentic-dev) | MCP server/CLI that lets coding agents work with a live IRIS, plus ObjectScript skills |

## Prerequisites

Docker, [uv](https://docs.astral.sh/uv/), an OpenAI API key, and Homebrew if you want the MCP binary.

## Quick start

```sh
git clone --recurse-submodules https://github.com/avozda/hackjakbrno.git
cd hackjakbrno
make setup        # submodules + .venv (Python 3.12) + .env  -> then add OPENAI_API_KEY to .env
make iris-up      # IRIS for Health + FHIR server on localhost:52773 (SuperUser / SYS)
make data         # optional: SQL tables + vector store used by the AI tutorials
make tools        # optional: iris-agentic-dev binary for the MCP server in .mcp.json
make jupyter      # work through submodules/FHIR-AI-Hackathon-Kit/Tutorials
```

Run `make help` to see every target.

## Endpoints

- FHIR R4: http://localhost:52773/fhir/r4/ ([Swagger UI](http://localhost:52773/fhir/swagger-ui/index.html))
- Management Portal: http://localhost:52773/csp/sys/UtilHome.csp
- Python driver: `localhost:1972`, namespace `FHIRSERVER`

## AI coding agents

- `.mcp.json` registers `iris-agentic-dev` for Claude Code (run SQL, compile ObjectScript, inspect IRIS from the agent).
- `.claude/skills/` links the skills from both submodules, so agents know the kit's FHIR, vector and agent patterns and IRIS/ObjectScript conventions.
- `CLAUDE.md` describes the project layout and environment for agents.
