PY      := .venv/bin
RELEASE  = $(shell cat build/releases/LATEST 2>/dev/null)
ENDPOINT ?= http://localhost:3030/rcnum/sparql

.PHONY: help install test lint kg-lock kg-check kg-build kg-image kg-up kg-verify kg kg-down \
        mcp-image up mcp-test down audit-gt agent-dev web-install web-dev web-build images \
        prod-up prod-down prod-logs prod-config

help:  ## Show targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-11s %s\n", $$1, $$2}'

install:  ## Create .venv and install the package with dev tools
	uv venv --python 3.12
	uv pip install -e ".[dev]"

test:  ## Run unit and pipeline tests
	$(PY)/pytest -q

lint:  ## Lint and format check (Python)
	$(PY)/ruff check src tests
	$(PY)/ruff format --check src tests

kg-lock:  ## Accept the current landing zone (record checksums)
	$(PY)/rcnum-kg lock

kg-check:  ## Landing zone = manifest = lock?
	$(PY)/rcnum-kg check

kg-build:  ## Normalise + validate + write a release (fails on errors)
	$(PY)/rcnum-kg build

kg-image:  ## Bake the latest release into an immutable Fuseki image
	@test -n "$(RELEASE)" || (echo "No release yet: run 'make kg-build'" && exit 1)
	docker build -f kg/fuseki/Dockerfile --build-arg RELEASE=$(RELEASE) -t rcnum-kg:$(RELEASE) .
	@touch .env && grep -v '^KG_RELEASE=' .env > .env.tmp; echo "KG_RELEASE=$(RELEASE)" >> .env.tmp; mv .env.tmp .env

kg-up:  ## Start the SPARQL endpoint (waits until healthy)
	docker compose up -d --wait kg

kg-verify:  ## Check the running endpoint serves the latest release
	$(PY)/rcnum-kg verify --endpoint $(ENDPOINT) --wait 120

kg: kg-build kg-image kg-up kg-verify  ## Full pipeline: build -> image -> up -> verify

kg-down:  ## Stop the endpoint
	docker compose down

mcp-image:  ## Build the MCP server image
	docker compose build mcp

audit-gt:  ## Check the evaluation set has not leaked into the system: make audit-gt GT="a.jsonl b.txt"
	@test -n "$(GT)" || (echo 'Usage: make audit-gt GT="path/ground_truth.jsonl path/ground_truth.txt" (files outside the repo)' && exit 1)
	$(PY)/python scripts/audit_ground_truth.py $(GT) --endpoint $(ENDPOINT)

agent-dev:  ## Run the agent API locally on :8080 (in-process MCP; needs ANTHROPIC_API_KEY and the kg container)
	$(PY)/rcnum-agent --port 8080

web-install:  ## Install front-end dependencies
	cd frontend && npm ci --no-audit --no-fund

web-dev:  ## Front-end dev server on :5173 (proxies /api to :8080)
	cd frontend && npm run dev

web-build:  ## Lint, type-check and build the front end
	cd frontend && npm run lint && npm run build

images:  ## Build the MCP, agent and web images
	docker compose build mcp agent web

up:  ## Start everything: kg, mcp, agent, web on :8080 (waits until healthy)
	docker compose up -d --wait

mcp-test:  ## Integration tests through the running MCP container
	RCNUM_MCP_URL=http://localhost:8000/mcp $(PY)/pytest -q -m integration

PROD = docker compose -f docker-compose.yml -f docker-compose.prod.yml

prod-up:  ## Production: build and start behind Caddy (HTTPS on RCNUM_DOMAIN), waits until healthy
	$(PROD) up -d --build --wait

prod-down:  ## Production: stop everything
	$(PROD) down

prod-logs:  ## Production: follow the logs of the public path (caddy, web, agent)
	$(PROD) logs -f --tail=100 caddy web agent

prod-config:  ## Production: print the merged compose configuration (check before deploying)
	$(PROD) config

down:  ## Stop everything
	docker compose down
