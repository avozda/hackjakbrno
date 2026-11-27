# hackjakbrno

Hackathon workspace for building AI apps on **InterSystems IRIS for Health**: FHIR, SQL, vector search, LLM agents and MCP servers.

## What we're building: "Kolik toho pacient snědl" (How much did the patient eat?)

Challenge from Robert Prosecký, II. interní klinika, FNUSA (St. Anne's University Hospital Brno).

**Problem.** Outside hospitals the main nutrition problem is obesity. Inside them it is malnutrition: it affects a fifth to a half of patients, depending on how it's measured. Sick people need more energy and protein but eat less. How much a patient ate is estimated by eye today. In the nutritionDay survey (about 16,000 patients), more than half didn't finish their portion. Patients who ate only a quarter had twice the 30-day in-hospital mortality, and those who ate nothing had three times. Nurse records matched weighed intake only about 60% of the time and tended to overestimate it.

**Solution.** A mobile app (Android and iOS) that:

- photographs the plate **before and after** the meal;
- estimates how much of **each component** was eaten (meat, side dish, vegetables, soup), not just "half the plate";
- converts that through the kitchen's recipes into **energy and protein**, and totals it per day and per stay;
- **alerts the nurse and nutritional therapist** when a patient repeatedly eats half a portion or less.

Whoever is already holding the tray takes the photos, so the workflow shouldn't slow staff down.

**Why per component matters.** Example: a Monday lunch on diet 3 (roast pork, potatoes, kale, soup) has 695 kcal and 39 g of protein, and 28 g of that protein is in the meat. A patient who eats the potatoes and kale but leaves the meat has eaten "half the plate" by eye, but only about a quarter of the protein.

**Privacy architecture.**

- The app knows nothing about the patient: no name, diagnosis or birth number.
- It scans the code on the patient's ID wristband, photographs the plate, and sends both to the **hospital server**.
- The server evaluates the photo and links the code to the patient.
- Photos never leave the hospital, so the model must be an **open-source model running locally**.
- In the prototype, a **tray code** stands in for the wristband.

**Data provided.** Photos of trays as they leave the hospital kitchen, with energy, protein, carbohydrates and fat for each portion. On Saturday at noon, solutions are measured against a kitchen scale.

**Extensions.**

- *Sipping (oral nutritional supplements):* easier than plates. The composition is on the label, so scan the bottle code and estimate what's left. Patients drink about two thirds of what's prescribed on average.
- *Tube and parenteral nutrition:* no photo needed, because the pump knows the volume delivered. Ventilated ICU patients get about 59% of their prescribed energy.
- Adding plate, sipping and tube/IV intake against the daily target gives the doctor the **whole intake on one line**.
- *Kitchen feedback:* about a third of served hospital food comes back. Anonymous totals per meal, diet and ward show which dishes, and which components, patients leave, which feeds back into the recipes.

**Prior art.**

- Bern: depth camera with before/after photos, about 15% nutrient error, and better agreement with experts than ward records in geriatric patients.
- Padua: AI compared with weighing on 362 meals, error of about 40 g per tray.
- Japan: liquid diets. Korea: sodium intake estimated from photos, and Nuvilab sells a tray scanner, mainly to schools.
- All of these are pilots or validation studies. No one has described routine hospital use yet, and Czech hospital meals are missing from public datasets.

**Goal.** A tool that is **more accurate than an eyeball estimate and doesn't slow staff down**. Catching low intake in the first days of a stay lets nutritional support start earlier. In the Swiss EFFORT trial, such support cut 30-day mortality from 10% to 7%.

## Contents

| Path | What |
|---|---|
| [`app/`](app/) | Our code (`app/config.py` = shared settings) |
| [`mobile/`](mobile/) | Expo / React Native app (Android + iOS): `make mobile-install`, copy `mobile/.env.example` to `mobile/.env.local` (your PC's Wi-Fi IP), then `make mobile` and scan the QR code with Expo Go. Photos go to IRIS as FHIR `Binary` + `DocumentReference` |
| [`docs/ux-mvp-nemocnicni-strava.md`](docs/ux-mvp-nemocnicni-strava.md) | First Czech UX and FastAPI flow proposal for ward staff: scan, before/after photos, component review and clinical handoff |
| [`wristband/`](wristband/) | Fake patient wristband: `make wristband`, open http://localhost:8090, scan the QR in the app (new code on every refresh) |
| [`submodules/FHIR-AI-Hackathon-Kit`](https://github.com/intersystems-community/FHIR-AI-Hackathon-Kit) | Tutorials, Docker IRIS for Health + FHIR server, sample data |
| [`submodules/iris-agentic-dev`](https://github.com/intersystems-community/iris-agentic-dev) | MCP server/CLI that lets coding agents work with a live IRIS, plus ObjectScript skills |

## Prerequisites

Docker, [uv](https://docs.astral.sh/uv/), a [Google Gemini API key](https://aistudio.google.com/apikey). `make tools` downloads the MCP binary.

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
