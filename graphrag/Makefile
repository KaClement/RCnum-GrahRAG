PY      := .venv/bin
RELEASE  = $(shell cat build/releases/LATEST 2>/dev/null)
ENDPOINT ?= http://localhost:3030/rcnum/sparql
IMAGE_REGISTRY ?= $(shell sed -n 's/^IMAGE_REGISTRY=//p' .env 2>/dev/null)

.PHONY: help install test lint kg-lock kg-check kg-build kg-image kg-up kg-verify kg kg-down \
        mcp-image up mcp-test down audit-gt agent-dev web-install web-dev web-build images \
        prod-up prod-down prod-logs prod-config \
        snapshot eval-retrieval eval-answers smoke security hooks kg-push kg-push-aws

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

snapshot:  ## Accept a change to what the model reads (prompt, tool descriptions): review the diff after
	UPDATE_SNAPSHOTS=1 $(PY)/pytest -q tests/test_model_visible.py

eval-retrieval:  ## Retrieval evaluation on the generated dev set (needs the kg container, no API cost)
	$(PY)/python -m rcnum_graphrag.evals retrieval

eval-answers:  ## Answer evaluation with the real model (needs kg + ANTHROPIC_API_KEY, about $0.05)
	@set -a; [ -f .env ] && . ./.env; set +a; $(PY)/python -m rcnum_graphrag.evals answers

SMOKE = docker compose -p rcnum-smoke -f docker-compose.yml -f ci/docker-compose.smoke.yml

smoke:  ## Build and smoke-test the stack on a synthetic graph (port 18080, next to a running stack)
	ci/smoke-release.sh
	docker build -q -f kg/fuseki/Dockerfile --build-arg RELEASE=smoke -t rcnum-kg:smoke .
	KG_RELEASE=smoke $(SMOKE) up -d --build --wait kg mcp agent web
	deploy/smoke.sh http://127.0.0.1:18080 || (KG_RELEASE=smoke $(SMOKE) logs --tail=50; KG_RELEASE=smoke $(SMOKE) down -v; exit 1)
	KG_RELEASE=smoke $(SMOKE) down -v

security:  ## Dependency audits (Python, npm), secret scan and image scan, as in CI
	mkdir -p build && uv export --all-extras --no-hashes --no-emit-project --format requirements-txt -q > build/requirements-audit.txt
	uvx pip-audit -r build/requirements-audit.txt --progress-spinner off
	cd frontend && npm audit --omit=dev --audit-level=high
	docker run --rm -v "$$(git rev-parse --show-toplevel):/repo" ghcr.io/gitleaks/gitleaks:v8.24.3 git /repo --no-banner --redact
	for img in rcnum-mcp:dev rcnum-agent:dev rcnum-web:dev; do \
	  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:0.65.0 image --quiet \
	    --severity HIGH,CRITICAL --ignore-unfixed --scanners vuln --exit-code 1 $$img || exit 1; done

hooks:  ## Install the git pre-push hook (evaluation-set audit when model-visible files change)
	git config core.hooksPath graphrag/scripts/hooks
	@echo "pre-push hook installed; set RCNUM_GROUND_TRUTH to your evaluation files (outside the repo)"

kg-push:  ## Push the current kg image to the registry (IMAGE_REGISTRY=ghcr.io/<owner>/ in .env), for CI and servers
	@test -n "$(IMAGE_REGISTRY)" || (echo "Set IMAGE_REGISTRY=ghcr.io/<owner>/ in .env" && exit 1)
	docker tag rcnum-kg:$(RELEASE) $(IMAGE_REGISTRY)rcnum-kg:$(RELEASE)
	docker push $(IMAGE_REGISTRY)rcnum-kg:$(RELEASE)

AWS_REGION ?= eu-central-1

kg-push-aws:  ## Push the current kg image to ECR and make it the release the AWS host serves (next deploy)
	@test -n "$(RELEASE)" || (echo "No release yet: run 'make kg-build kg-image'" && exit 1)
	$(eval REGISTRY := $(shell aws sts get-caller-identity --query Account --output text).dkr.ecr.$(AWS_REGION).amazonaws.com)
	aws ecr get-login-password --region $(AWS_REGION) | docker login --username AWS --password-stdin $(REGISTRY)
	docker tag rcnum-kg:$(RELEASE) $(REGISTRY)/rcnum-kg:$(RELEASE)
	docker push $(REGISTRY)/rcnum-kg:$(RELEASE)
	aws ssm put-parameter --region $(AWS_REGION) --name /rcnum/kg_release --type String --overwrite --value $(RELEASE) >/dev/null
	@echo "kg release $(RELEASE) pushed; redeploy (graphrag deploy workflow) to serve it"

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
