KIT    := submodules/FHIR-AI-Hackathon-Kit
IAD    := submodules/iris-agentic-dev
PY     := .venv/bin/python

.PHONY: help setup submodules venv env tools check-llm iris-up iris-down iris-reset iris-shell jupyter data update mobile-install mobile wristband \
        kitchen tray-patients ollama-model eval-tags tray-api services-up services-down services-logs

help:            ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

setup: submodules venv env  ## One-shot: submodules + .venv + .env

submodules:      ## Init/checkout submodules at the pinned commits
	git submodule update --init --recursive

venv:            ## Create .venv (Python 3.12 via uv) with all requirements + Jupyter kernel
	uv venv --python 3.12 .venv
	uv pip install --python $(PY) -r requirements.txt
	$(PY) -m ipykernel install --user --name hackjakbrno --display-name "hackjakbrno (.venv)"

env:             ## Create .env from template and link it into the kit (its notebooks read their own .env)
	@test -f .env || (cp .env.example .env && echo "Created .env - add your GOOGLE_API_KEY")
	@ln -sfn ../../.env $(KIT)/.env

tools:           ## Install the iris-agentic-dev binary to ~/.local/bin (latest release, SHA256-verified)
	@set -e; \
	case "$$(uname -s)-$$(uname -m)" in \
	  Darwin-arm64) asset=iris-agentic-dev-macos-arm64 ;; \
	  Darwin-x86_64) asset=iris-agentic-dev-macos-x86_64 ;; \
	  Linux-x86_64) asset=iris-agentic-dev-linux-x86_64 ;; \
	  Linux-aarch64) asset=iris-agentic-dev-linux-aarch64 ;; \
	  *) echo "Unsupported platform, see $(IAD)/README.md"; exit 1 ;; \
	esac; \
	base=https://github.com/intersystems-community/iris-agentic-dev/releases/latest/download; \
	tmp=$$(mktemp -d); cd $$tmp; \
	curl -fsSLO $$base/$$asset; curl -fsSLO $$base/SHA256SUMS; \
	grep " $$asset$$" SHA256SUMS | shasum -a 256 -c -; \
	mkdir -p ~/.local/bin; install -m 0755 $$asset ~/.local/bin/iris-agentic-dev; \
	~/.local/bin/iris-agentic-dev --version

check-llm:       ## Verify GOOGLE_API_KEY and the configured Gemini models
	$(PY) -m app.scripts.check_gemini

iris-up:         ## Build + start IRIS for Health and configure the FHIR server (FHIRSERVER, /fhir/r4)
	bash $(KIT)/docker-iris-fhir/start.sh

iris-down:       ## Stop IRIS (keeps data volume)
	docker compose -f $(KIT)/docker-iris-fhir/docker-compose.yml down

iris-reset:      ## Stop IRIS and delete its data volume
	bash $(KIT)/docker-iris-fhir/stop_and_remove.sh

iris-shell:      ## Open an ObjectScript terminal in the FHIRSERVER namespace
	docker exec -it iris-fhir iris session IRIS -U FHIRSERVER

data:            ## Create Sample.* SQL tables (kit script) + Diabetes.VectorStore embedded with Gemini
	$(PY) $(KIT)/Tutorials/setup-scripts/setup_csv_data.py
	$(PY) -m app.scripts.setup_vector_store
	$(MAKE) kitchen

kitchen:         ## Load the FNUSA kitchen menu CSVs into Kitchen.* SQL tables
	$(PY) -m app.scripts.load_kitchen

tray-patients:   ## Create synthetic FHIR test Patients with tray codes TRAY-001..005
	$(PY) -m app.scripts.seed_tray_patients

TAG_MODEL ?= qwen3-vl:2b-instruct
ollama-model:    ## Pull the local vision model used to read tray tags (needs `brew install ollama`)
	ollama pull $(TAG_MODEL)

eval-tags:       ## Evaluate tray-tag reading on the 14 kitchen photos (TAG_MODEL=..., results in eval_results/)
	$(PY) -m app.scripts.eval_tray_tags --model $(TAG_MODEL) --persist

tray-api:        ## Serve POST /tray/identify on localhost:8000
	$(PY) -m uvicorn app.tray.api:app --port 8000

jupyter:         ## Launch Jupyter Lab at the repo root
	$(PY) -m jupyter lab

mobile-install:  ## Install the Expo app's npm dependencies
	cd mobile && npm install

mobile:          ## Start the Expo dev server (scan the QR code with Expo Go; add ARGS=--tunnel from WSL)
	cd mobile && npx expo start $(ARGS)

update:          ## Pull latest upstream commits for both submodules
	git submodule update --remote --merge

wristband:       ## Serve the wristband QR page (random patient code per refresh) on http://localhost:8090
	python3 -m http.server 8090 --bind 0.0.0.0 -d wristband

services-up:     ## Build + start the backend (Kafka, api on :8000, inference on :8001). Needs IRIS (make iris-up)
	docker compose up -d --build

services-down:   ## Stop the backend containers
	docker compose down

services-logs:   ## Follow api + inference logs (Ctrl+C to stop)
	docker compose logs -f api inference
