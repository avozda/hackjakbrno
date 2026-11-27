KIT    := submodules/FHIR-AI-Hackathon-Kit
IAD    := submodules/iris-agentic-dev
PY     := .venv/bin/python

.PHONY: help setup submodules venv env tools check-llm iris-up iris-down iris-reset iris-shell jupyter data update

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

tools:           ## Install the iris-agentic-dev binary (MCP server / CLI) via Homebrew
	brew tap intersystems-community/tap
	brew install iris-agentic-dev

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

jupyter:         ## Launch Jupyter Lab at the repo root
	$(PY) -m jupyter lab

update:          ## Pull latest upstream commits for both submodules
	git submodule update --remote --merge
