# Deployment: Railway (api + IRIS) and Modal (tag model)

```
phone ─► api (Railway, public) ── OpenAI-compatible HTTP ──► tag model (Modal, vLLM, GPU)
            │  background task: crop tag → ask model → menu SQL → NutritionOrder
            ▼  private network
          iris (Railway, no public domain): FHIR R4 + Kitchen.* SQL, 5 GB volume at /durable
```

- **api** (`Dockerfile`, `app/api`): FastAPI. Stores photos in IRIS (Binary + DocumentReference),
  creates a FHIR `Task` per photo and reads the tray tag in a background task. The app polls
  `GET /v1/photos/{document_reference_id}/tray` until the Task is `completed` or `failed`.
  Unfinished Tasks are re-run when the api restarts.
- **iris** (`deploy/iris/Dockerfile`): `intersystems/irishealth-community:2026.3` with
  CallIn enabled and the default `SYS` password replaced by `IRIS_PASSWORD` at build time.
  The api's pre-deploy step (`python -m app.scripts.bootstrap_iris`) creates the FHIR
  namespace + `/fhir/r4` endpoint and loads `Kitchen.*` on a fresh volume; afterwards it is a no-op.
- **tag model** (`deploy/modal/tag_model.py`): `Qwen/Qwen3-VL-2B-Instruct` on vLLM, bearer
  token from the Modal secret `tag-model`. Scales to zero after 10 idle minutes; the first
  photo after that waits for a cold start (about a minute), which the async flow absorbs.

**Current deployment:** api `https://api-production-7a0605e8.up.railway.app`
([OpenAPI docs](https://api-production-7a0605e8.up.railway.app/docs)), Railway project
`hackjakbrno` (`europe-west4`); tag model `https://avozda--tag-model-serve.us-east.modal.run/v1`
(Modal app `tag-model`).

Railway settings live in `.railway/railway.ts` (Railway IaC; `railway.json` is no longer
read after 2026-12-01). Secrets are Railway variables (`preserve()` in the file), never in git.

## First-time setup

Needs: Railway **Hobby** plan (the trial caps volumes at 500 MB; IRIS needs ~2 GB) and a
payment method on Modal (GPU functions; the $30/month Starter credit still applies).

```sh
# CLIs
brew install railway            # or: bash <(curl -fsSL https://railway.com/install.sh)
.venv/bin/pip install modal     # also in requirements.txt
npm install                     # Railway IaC SDK for .railway/railway.ts
railway login && .venv/bin/modal token new

# Modal: model endpoint
.venv/bin/modal secret create tag-model VLLM_API_KEY="$(openssl rand -base64 32)"
make modal-deploy               # prints https://<workspace>--tag-model-serve.<region>.modal.run

# Railway: project, services, variables, volume
railway init --name hackjakbrno
railway add --service iris --variables "IRIS_PASSWORD=$(openssl rand -hex 16)"
railway add --service api \
  --variables 'FHIR_BASE_URL=http://iris.railway.internal:52773/fhir/r4/' \
  --variables 'TAG_MODEL_URL=https://<workspace>--tag-model-serve.<region>.modal.run/v1' \
  --variables 'TAG_MODEL_API_KEY=<same value as VLLM_API_KEY>'
railway config plan && railway config apply   # build/deploy settings, references, volume

# Deploy (IRIS first: the api's pre-deploy step waits for it)
railway up deploy/iris --path-as-root --service iris
railway up --service api
railway domain --service api    # public https URL for the app (EXPO_PUBLIC_API_URL)
```

## Day to day

| Task | Command |
|---|---|
| Redeploy the api after code changes | `railway up --service api` |
| Live demo (Expo web build, https://web-production-43f31dba.up.railway.app) | pushes to main touching `mobile/` redeploy it; manual: `make web-deploy`. Railway builds `mobile/Dockerfile.web` (`expo export --platform web`, Caddy SPA) |
| Logs | `railway logs --service api` / `--service iris`, `modal app logs tag-model` |
| Keep a GPU warm for a demo (~$0.8/h on L4) | `MIN_CONTAINERS=1 make modal-deploy`, back to `make modal-deploy` afterwards |
| Change Railway settings | edit `.railway/railway.ts`, `railway config plan`, `railway config apply` |
| Smoke test | `curl https://<api>/health`; upload a photo (below) |
| IRIS shell | `railway ssh --service iris` then `iris session IRIS -U FHIRSERVER` |

```sh
API=https://<api>.up.railway.app
PID=$(curl -s -XPOST $API/v1/patients/resolve -H 'content-type: application/json' -d '{"code":"demo0001"}' | jq -r .patient_id)
DOC=$(curl -s -F file=@hack-jak-brno-kolik-toho-pacient-snedl/fotky/IMG-20261124-WA0013.jpg $API/v1/patients/$PID/photos | jq -r .document_reference_id)
curl -s $API/v1/photos/$DOC/tray | jq '.status, .result.tag.diet, .result.tag.meal, .result.recipes[].name'
```

## Notes

- **Data location:** Railway services and the volume are in `europe-west4`. Modal runs the GPU
  in `us-east` (region pinning needs a paid Modal plan); photos are sent there only for
  inference by our own model and are not stored.
- **The api has no authentication** yet: anyone with the URL can create patients and upload.
  Fine for the hackathon demo; put auth in front before real patient data.
- The IRIS password is a Docker build argument, so it is recorded in the (private) image
  metadata on Railway. IRIS has no public domain.
