KIT    := submodules/FHIR-AI-Hackathon-Kit
IAD    := submodules/iris-agentic-dev
PY     := .venv/bin/python

.PHONY: help setup submodules venv env tools check-llm iris-up iris-down iris-reset iris-shell jupyter data update mobile-install mobile wristband \
        kitchen fhir-sql iris-interop ollama-model eval-tags synthetic-afters review-afters eval-leftovers api api-image iris-image modal-deploy web-deploy test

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

kitchen:         ## Load the FNUSA kitchen menu & meal context CSVs into Kitchen.* SQL tables
	$(PY) -m app.scripts.load_kitchen

fhir-sql:        ## Create/refresh the IRIS FHIR SQL Builder projection (IntakeSQL.*)
	$(PY) -m app.scripts.setup_fhir_sql

iris-interop:    ## Compile & activate the IRIS Interoperability intake-alert Production on /fhir/r4
	$(PY) -m app.scripts.setup_iris_interop

TAG_MODEL ?= qwen3-vl:2b-instruct
ollama-model:    ## Pull the local vision model used to read tray tags (needs `brew install ollama`)
	ollama pull $(TAG_MODEL)

eval-tags:       ## Evaluate tray-tag reading on the 14 kitchen photos (TAG_MODEL / TAG_MODEL_URL from .env; results in eval_results/)
	$(PY) -m app.scripts.eval_tray_tags --persist

synthetic-afters: ## Make "after the meal" test photos from the 14 kitchen photos (Gemini image model; resumable)
	$(PY) -m app.scripts.make_synthetic_afters $(ARGS)

review-afters:   ## Write data/leftovers/review.html to check/correct the synthetic labels
	$(PY) -m app.scripts.review_afters

eval-leftovers:  ## Evaluate leftover estimation on data/leftovers/labels.csv (LEFTOVER_MODEL; ARGS=--samples 3 ...)
	$(PY) -m app.scripts.eval_leftovers $(ARGS)

api:             ## Run the api on 0.0.0.0:8000 with reload (needs IRIS: make iris-up kitchen; tag model: local Ollama by default)
	$(PY) -m uvicorn app.api.main:app --reload --host 0.0.0.0 --port 8000

api-image:       ## Build the api Docker image (what Railway builds)
	docker build -t stoptusin-api .

iris-image:      ## Build the Railway IRIS image (IRIS_PASSWORD=... required)
	docker build --build-arg IRIS_PASSWORD=$(IRIS_PASSWORD) -t stoptusin-iris deploy/iris

modal-deploy:    ## Deploy the tag model (vLLM, Qwen3-VL-2B) to Modal; MIN_CONTAINERS=1 keeps a GPU warm
	MIN_CONTAINERS=$(or $(MIN_CONTAINERS),0) .venv/bin/modal deploy deploy/modal/tag_model.py

web-deploy:      ## Deploy the web build of the app (react-native-web) to Railway's `web` service; Railway builds it
	PATH=$$HOME/.railway/bin:$$PATH railway up --service web --detach  # from the repo root: the service builds from mobile/

test:            ## Run the unit tests
	$(PY) -m pytest -q tests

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
