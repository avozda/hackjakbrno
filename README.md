# hackjakbrno

Hackathon workspace for building AI apps on **InterSystems IRIS for Health**: FHIR, SQL, vector search, LLM agents and MCP servers.

## What we're building: porce.

**porce.** (lowercase, with the dot) is team Stoptusin's answer to the challenge "Kolik toho pacient snědl" (How much did the patient eat?) from Robert Prosecký, II. interní klinika, FNUSA (St. Anne's University Hospital Brno).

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

## Tray tag → menu items (implemented)

The api takes a tray photo, reads the kitchen's paper tag (diet, meal, date) in the background and returns the menu items with their nutrition. The vision model is self-hosted: Ollama on a laptop for development, vLLM on Modal when deployed.

1. **OpenCV** finds the white tag on the tray, cuts it out and turns it upright (`app/tray/tag_crop.py`).
2. **Qwen3-VL 2B** (`qwen3-vl:2b-instruct` on Ollama locally, `Qwen/Qwen3-VL-2B-Instruct` on vLLM/Modal in production) reads the upright tag. If the tag is small in the photo or needed a 180° retry, the model also checks which of the day's meals is on the plate. When tag and plate disagree, the tray is flagged for confirmation and nothing is stored.
3. **IRIS SQL** (`Kitchen.*`, loaded by `make kitchen`) maps the tag to the menu: tag diet 2 = menu diet 4; diet 9 trays carry breakfast + morning snack or dinner + second dinner.
4. **FHIR R4**: the photo is a `Binary` + `DocumentReference` of the wristband `Patient`; a `Task` tracks the reading (the app polls it) and the result is saved as a `NutritionOrder` (diet, meal, dishes, nutrient totals).

```sh
brew install ollama && brew services start ollama
make ollama-model kitchen
make api          # then: POST /v1/patients/resolve, POST /v1/patients/{id}/photos, GET /v1/photos/{doc}/tray
make eval-tags    # accuracy on the 14 kitchen photos (TAG_MODEL_URL/TAG_MODEL pick the endpoint)
```

Evaluation on the 14 photos × 3 versions (original, rotated 90°, downscaled to 1000 px): diet, meal and date are all correct on 14/14 original and 14/14 rotated photos, and 13/14 at 1000 px (measured with the plate check run on every image). FHIR round trip: 14/14. Typical time is about 5 s per tray on an M4. It is only 14 photos from one phone, so re-check on photos from the ward.

## Before/after photos → what was eaten (implemented, eval pending)

After the meal, the nurse scans the wristband again; the app finds the tray still waiting for its after photo, shows the before photo as a framing guide and uploads the after photo.

1. **Hosted vision LLM** (`LEFTOVER_MODEL`, Gemini by default; `openai:…` / `anthropic:…` also work) gets both photos and the tray's menu items, each with a kind (`soup`: fill level, `countable`/`bread`: count pieces, `loose`: area and height) and the normal portion from `gramaz-pokrmu.csv`. It returns **fraction left per item** plus confidence; it never sees nutrient values (`app/tray/leftovers.py`, `app/tray/items.py`).
2. **Python does the arithmetic**: eaten = Σ (1 − fraction left) × recipe energy/protein/carbs/fat (`app/tray/intake.py`). `LEFTOVER_SAMPLES=3` takes the per-item median.
3. Low confidence, samples disagreeing, or "different tray" → `needs_confirmation`. The app shows each item with quarter buttons (eaten 0 · ¼ · ½ · ¾ · all), low-confidence rows highlighted; **Confirm** stores the corrected values.
4. **FHIR R4**: an `Observation` (`urn:stoptusinapp:observation|meal-intake`) per tray, eaten nutrients and % of served as components, one component per item's fraction left, `basedOn` the `NutritionOrder`, `derivedFrom` both photos; `preliminary` from the model, `final` once confirmed. Low intake = 2 of the last 3 meals at ≤ 50 % of served energy.

API: `GET /v1/patients/{id}/open-tray`, `POST /v1/photos/{before_doc}/after`, `GET|PUT /v1/photos/{after_doc}/leftovers`, `GET /v1/photos/{doc}/image`, `GET /v1/patients/{id}/intake`.

**Evaluation** (no real leftover photos exist yet, so the after photos are made):

```sh
make synthetic-afters   # 14 photos × scenarios (none / all / half / protein_left / soup_only|bread_only / random), drawn by
                        # LEFTOVER_IMAGE_MODEL, + real pairs: same menu on another tray, different menus; resumable
make review-afters      # open data/leftovers/review.html: fix each label to what the AFTER image shows, download labels.csv
make eval-leftovers     # MAE of fraction left, right quarter, bias, kcal/protein error vs baselines (eyeball, 50 %, ate all)
make eval-leftovers ARGS="--model openai:gpt-5.2 --samples 3"   # compare providers / sampling (answers cached per pair)
```

Generated after photos are not real leftovers, and Gemini grading Gemini's edits flatters it: check with a second provider and treat the numbers as a pipeline check, not clinical accuracy.

## Contents

| Path | What |
|---|---|
| [`app/`](app/) | Our code (`app/config.py` = shared settings). Backend: `app/api` (FastAPI, :8000; `make api`), tray pipeline in `app/tray` |
| [`deploy/`](deploy/), [`.railway/`](.railway/railway.ts), [`docs/deploy.md`](docs/deploy.md) | Production: api + IRIS on Railway, tag model (vLLM) on Modal |
| [`mobile/`](mobile/) | Expo / React Native app (Android + iOS) built with [HeroUI Native](https://heroui.com/en/docs/native/getting-started) (Tailwind v4 via Uniwind). Two views chosen on first launch: **nurse** (scan a patient's wristband → Přehled · + · Jídla, tray photos, gram review of the leftover estimate) and **patient** (pair the wristband once, then photo before / after → sent for review). `make mobile-install`, then `cd mobile && npx expo start -c --tunnel` and scan the QR code with Expo Go. Uses the deployed api by default (`EXPO_PUBLIC_API_URL` in `mobile/.env.local` to override) |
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
- api service: http://localhost:8000 ([OpenAPI docs](http://localhost:8000/docs)) with `make api`; deployed on Railway (see [docs/deploy.md](docs/deploy.md))

## AI coding agents

- `.mcp.json` registers `iris-agentic-dev` for Claude Code (run SQL, compile ObjectScript, inspect IRIS from the agent).
- `.claude/skills/` links the skills from both submodules, so agents know the kit's FHIR, vector and agent patterns and IRIS/ObjectScript conventions.
- `CLAUDE.md` describes the project layout and environment for agents.
