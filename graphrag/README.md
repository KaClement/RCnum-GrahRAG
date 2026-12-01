# RCnum GraphRAG

Hybrid retrieval-augmented generation over the **Registres du Conseil de Genève**
(1545–1550): the minutes of the Geneva city council in the mid-16th century, modelled as
a knowledge graph.

> **Status:** knowledge-graph ingestion pipeline, read-only SPARQL endpoint, MCP
> server with GraphRAG tools, a single Claude agent that uses them, the web app and a
> production setup (HTTPS, quotas, alerts). See [Roadmap](#roadmap).
>
> This is the technical reference. Running, deploying and changing the project day to day:
> [docs/MAINTAINER.md](docs/MAINTAINER.md).

```
 browser ──► web :8080 ──/api──► agent ──MCP (bearer)──► mcp :8000 ──SPARQL──► kg :3030
             nginx, static       Claude tool-use loop     GraphRAG tools        read-only Fuseki
             React app           NDJSON stream            stateless             image = data release
                                         ▲
             other agents / Claude Code ─┘ (MCP directly)
```

## Quick start

Requirements: [uv](https://docs.astral.sh/uv/), Docker, GNU make.

```bash
make install            # .venv with the pipeline and dev tools
# put the source RDF files in data/landing/ (see data/README.md)
make kg-check           # landing zone = manifest = lock file?
make kg                 # build -> image -> start -> verify
cp .env.example .env    # then set ANTHROPIC_API_KEY and RCNUM_MCP_API_KEY (keep KG_RELEASE)
make up                 # kg + mcp + agent + web
```

- Web app: `http://localhost:8080` (the assistant is the landing page; question links `/?q=…`)
- MCP server: `http://localhost:8000/mcp` (Streamable HTTP) · health: `/health`
- SPARQL endpoint: `http://localhost:3030/rcnum/sparql` (read-only, local debugging)

Development without containers for the agent and the web app (the `kg` container must run):
`make agent-dev` (API on :8080) and `make web-install web-dev` (Vite on :5173, proxies `/api`).

## MCP server

Tools designed around the GraphRAG loop: link entities, retrieve, read, expand, aggregate.
All are read-only (`readOnlyHint`).

| Tool | Purpose |
|---|---|
| `search_entities` | Fuzzy entity linking over persons, surnames + historical variants, places + historical toponyms (`Corracterie` → Corraterie) |
| `search_registers` | Accent-insensitive keyword search over item headings and texts, with a date range and version filter |
| `get_sessions` | Sittings in a date range with their agenda (item headings) |
| `get_objet` | One item: date, folio, every text version, attendees, NER mentions with confidence. This is the evidence to cite |
| `find_mentions` | Items annotated with an entity (a person also matches its surname) plus spelling variants to search 1546–1550 |
| `describe_entity` | One-hop neighbourhood (in/out links, labels, inlined texts, source graphs) |
| `find_persons_in_text` | Indexed persons named in free text (a question): exact full names, close spelling variants, names with particles ("Jean de Bard"); a lone surname is returned separately |
| `get_person_graph` | Nodes and edges around persons: kinship and other personal links (uncertain ones flagged), surname, groups, links among relatives, and the 1545 objets that name them |
| `get_graph_schema` | Schema guide + live counts, for text-to-SPARQL (also the `rcnum://schema` resource) |
| `sparql_query` | Validated read-only SPARQL (updates rejected, row and literal caps, 30 s timeout) |

Connect a client:

```bash
# Claude Code, through the container
claude mcp add --transport http rcnum http://localhost:8000/mcp --header "Authorization: Bearer $RCNUM_MCP_API_KEY"
# or locally over stdio (no container for the server, the kg container must be running)
claude mcp add rcnum -- /path/to/graphrag/.venv/bin/rcnum-mcp --transport stdio
```

Configuration (environment): `RCNUM_SPARQL_ENDPOINT`, `RCNUM_MCP_API_KEY` (bearer token; unset =
no auth, a warning is logged), `RCNUM_MCP_ALLOWED_HOSTS` (Host-header allow-list against DNS
rebinding: add your public domain), `RCNUM_QUERY_TIMEOUT`.

```sparql
PREFIX rc: <http://purl.org/rcnum/onto/rc#>
SELECT ?date ?texte WHERE {
  ?seance a rc:Seance ; rc:date ?date ; rc:objet ?objet .
  ?objet rc:texte [ rc:version "3b" ; rc:contenu ?texte ] .
  FILTER CONTAINS(?texte, "peste")
} ORDER BY ?date LIMIT 10
```

## Agent

One agent, no orchestration graph: Claude (`claude-haiku-5-5` on the Claude API by default; in production Claude
Haiku 4.5 on Amazon Bedrock, see [docs/AWS.md](docs/AWS.md); switch with `RCNUM_LLM_PROVIDER` and `RCNUM_AGENT_MODEL`) in a tool-use loop
over the MCP tools (`src/rcnum_graphrag/agent/`). The earlier multi-agent designs
(interpreter, RAG agent, SPARQL agent, judge, historian) collapse into this loop: the tools do
the retrieval, the model decides which to call, reads the evidence and writes the answer.

| Part | What it does |
|---|---|
| `prompts.py` | System prompt: the historian's writing rules from the original v1–v6 prompts (French, encyclopaedic, concise, sources cited inline, no system vocabulary), how the sources are organised, the retrieval method, and **three worked examples (few-shot)**. The examples are real trajectories over the graph, chosen outside the evaluation set; `tests/test_agent_integration.py` fails if a release changes the facts they quote. |
| `loop.py` | Streaming loop: adaptive thinking (summaries shown in the UI), parallel tool calls, tool input validated before it reaches MCP, errors returned to the model as `is_error` results, step limit with a forced final answer, refusal handling, server-side model fallback on refusals for the models that support it (Sonnet 5.5, Opus 5.5/5, Fable), prompt caching (static prompt + sorted tool list). Sources = the objets read with `get_objet`; those whose `cite_as` (e.g. `RC 40, f. 95`) appears in the answer are flagged as cited. |
| `tools.py` | MCP client: the tool definitions come from the server (`list_tools`), so a new MCP tool is available to the agent without code changes. |
| `api.py` | `POST /api/ask {question, history, language}` (`language`: `fr` or `en`, the language of the answer and of the messages; unset = the language of the question) streams NDJSON events (`thinking`, `text`, `tool_call`, `tool_result`, `graph`, `final`, `error`). Question length limit, per-visitor rate limit, daily question budgets (global and per visitor), concurrency cap, LLM errors reported in-band in French. `GET /api/health` returns only `{"status": "ok"}`. |
| `graph.py` | When the question names indexed persons, builds their graph (`find_persons_in_text` + `get_person_graph`, no LLM call), preferring the objets the answer cites. |

Conversation history: each earlier answer is sent back with the objets it was built from (a
`<sources_consultees>` note the model must not reproduce), and the prompt forbids re-assessing
earlier answers unless asked. Without this, the model saw unsourced text in the history and
started "confessing" that earlier answers had not been checked.

Configuration: `RCNUM_LLM_PROVIDER` (`anthropic` with `ANTHROPIC_API_KEY`, or `bedrock` with AWS
credentials and `AWS_REGION`), `RCNUM_AGENT_MODEL` (a Bedrock id with `bedrock`, e.g.
`eu.anthropic.claude-haiku-4-5-20251001-v1:0`), `RCNUM_AGENT_EFFORT` (`low` by
default; ignored by Haiku 4.5, which takes `RCNUM_AGENT_THINKING_BUDGET` instead, 0 = no thinking),
`RCNUM_LLM_CALLS_PER_MINUTE` (model calls per minute for the whole app, 0 = unlimited; extra calls wait up to
`RCNUM_LLM_WAIT_SECONDS`, 90), `RCNUM_ANSWER_CACHE` (SQLite path of the answer cache, unset = off;
`RCNUM_ANSWER_CACHE_TTL_HOURS`, 168), `RCNUM_AGENT_MAX_STEPS` (10), `RCNUM_AGENT_CONTEXT_BUDGET` (80000: input tokens per model call above which the agent answers with what it has read, under Haiku 5.5's 100K price step), `RCNUM_AGENT_RATE_LIMIT` (5 questions per minute per
visitor), `RCNUM_AGENT_DAILY_LIMIT` (2000 questions per UTC day, all visitors),
`RCNUM_AGENT_DAILY_VISITOR_LIMIT` (100 per visitor), `RCNUM_AGENT_CONCURRENCY` (8), `RCNUM_AGENT_FALLBACKS` (`auto` = on where supported, `off`),
`RCNUM_MCP_URL` (unset = MCP server in-process), `RCNUM_MCP_API_KEY`.

## Web app

`frontend/`: React + Vite + TypeScript, with the look of the original RCnum platform (colours,
Averia Serif titles, header/footer, chat layout and the "Analyse de l'IA" side panel). The
answer streams in, cited sources are listed under it. The "Analyse de l'IA" side panel (each
step: reasoning summary, tool calls, SPARQL queries with result tables, timings) is disabled
for now: its code is commented out in `pages/Chat.tsx` (blocks marked `[trace panel]`) and
`features/chat/TraceStep.tsx` is kept; the API still streams the step events. When the question names persons from the index, a Neo4j-style graph appears under the
sources (`frontend/src/features/graph/`, d3-force, loaded on demand): Neo4j Browser colours and
captions, relationship types on the arrows (dashed + "?" when the index marks them uncertain),
label pills, a property inspector on click, drag, zoom, full screen. Mentions annotated only at
surname level are attached to the surname node, not guessed onto a person. In production nginx serves the build and proxies `/api` to the agent with buffering
off (`frontend/nginx.conf`, security headers in `security-headers.conf`).

Rate limits and quotas key on `X-Real-IP`, which the bundled nginx sets to the visitor's address:
the TCP peer, or the `X-Forwarded-For` value when the request comes from a private (Docker)
address, i.e. from the Caddy reverse proxy of the production setup (`docker-compose.prod.yml`,
`deploy/Caddyfile`). Behind a CDN such as Cloudflare, also list its ranges in Caddy's
`trusted_proxies`, otherwise all visitors share one limit.

## Observability

`docker compose up -d` also starts three local-only services (every port bound to 127.0.0.1):

| Tool | URL | What it shows |
|---|---|---|
| MLflow | http://localhost:5000 | one trace per question (experiment *Default*): model calls with tokens and stop reason, tool calls with arguments, results and SPARQL counts, and the MCP server's own spans down to each SPARQL query |
| Grafana | http://localhost:3000 | the *RCnum agent* dashboard: questions/min, success rate, answer and first-text latency (p50/p95) against the objectives (30 s, 95 %, 2 s), SPARQL queries per answer, tools, tokens, errors. Anonymous read-only; admin login `admin` / `GRAFANA_ADMIN_PASSWORD` |
| Prometheus | http://localhost:9090 | the raw metrics, scraped every 15 s from `agent:8080/metrics` and `mcp:8000/metrics` |

- Instrumentation is OpenTelemetry (`src/rcnum_graphrag/telemetry.py`): spans follow the GenAI
  semantic conventions and go over OTLP/HTTP to MLflow's `/v1/traces`, so any OTLP backend can
  replace it (`OTEL_EXPORTER_OTLP_ENDPOINT`). Metrics are in `src/rcnum_graphrag/metrics.py`.
- `/metrics` is internal: the web container only proxies `/api/`.
- Off switches: `OTEL_SDK_DISABLED=true` stops the traces; without the `observability` extra
  (local runs, tests) traces and metrics are no-ops. To skip the three services:
  `docker compose up -d kg mcp agent web`.
- Config: `observability/prometheus/prometheus.yml`, `observability/grafana/` (provisioned data
  source, dashboard and alert rules, regenerated by editing the files).
- Alerts (`observability/grafana/provisioning/alerting/rcnum.yml`): estimated API cost above
  1 $/hour, and the global daily quota reached. They need a contact point to notify anyone.
- Production (`docker-compose.prod.yml`): traces are off by default because they hold every
  question (opt in with `--profile traces` and `OTEL_SDK_DISABLED=false`); Prometheus and Grafana
  stay on, with a mandatory admin password and no anonymous access, reachable through an SSH tunnel.

## Evaluation hygiene

The evaluation set (questions + reference answers) must never reach the system, and the agent
must only know what the graph returns.

- **No evaluation content in the repository.** The evaluation files stay outside it; nothing
  derived from them is stored here, not even hashes (the corpus is public, so hashed passages
  could be matched back). Few-shot examples, example questions in the UI and test fixtures are
  chosen outside the evaluation set.
- **Audit:** `make audit-gt GT="path/ground_truth.jsonl path/ground_truth.txt"` (or
  `RCNUM_GROUND_TRUTH=a.jsonl:b.txt pytest tests/test_ground_truth_audit.py`) fails on any
  6-word sequence of a question or answer outside the corpus (minutes boilerplate excluded), and
  on the identifiers of the register entries holding the answers (objet, folio, citation); it
  warns on evaluation names in model-visible text (prompt, tool descriptions, schema guide).
- **Graph-only knowledge.** The agent's only tools are the MCP tools, which only query the
  read-only SPARQL endpoint; the prompt forbids general knowledge, even flagged as such. Each
  answer carries `grounded` (true only if graph data was read during the turn); the UI says so
  when an answer was given without consulting the registers.

## How the knowledge graph is built

```
data/landing/*.ttl ──► check ──► normalise ──► quality gates ──► release ──► image ──► endpoint
 (dropped by hand)     manifest   per source     SHACL + cross-     kg.nq.gz     rcnum-kg:   verify
                       + lock                    source checks      report.md    <release>
```

| Stage | What it guarantees | Code |
|---|---|---|
| **Check** | Every landing file is declared in [`data/manifest.yaml`](data/manifest.yaml) as a source or an exclusion with a reason; checksums match [`manifest.lock.json`](data/manifest.lock.json); no file is ingested twice. | `kg/manifest.py` |
| **Normalise** | Invalid IRIs repaired · Unicode NFC, BOMs and whitespace cleaned · null markers (`N/A`) dropped · documented literal rewrites · dates typed `xsd:date` · flat text upgraded to versioned text nodes · blank nodes replaced by stable, readable IRIs | `kg/normalize.py` |
| **Gates** | [SHACL shapes](kg/shapes/rcnum.shacl.ttl) · every entity owned by exactly one source · annotations point at existing nodes · natural-key conflicts · undeclared vocabulary | `kg/checks.py` |
| **Release** | Sorted N-Quads; the release id is a hash of the data, so the same inputs give the same id. Provenance (source file, sha256, licence, triple count) in the `meta` graph. Written only if there are no errors. | `kg/release.py` |
| **Serve** | Data baked into a Fuseki image tagged with the release id (offline `tdb2.tdbloader`). Read-only, union default graph, query timeout. Rollback = previous tag. | `kg/fuseki/` |
| **Verify** | The live endpoint serves exactly the release: per-graph triple counts and release id. | `kg/verify.py` |

### Data model decisions

- **One named graph per source** (`http://purl.org/rcnum/graph/…`): `registre/1545` … `registre/1550`,
  `personnes`, `toponymes`, `annotation/ner/1545`, `ontology/*`, `meta`. Queries without `GRAPH`
  see the union.
- **Versioned text.** The ontology models `rc:texte`, `rc:lemme`, `rc:titre`, `rc:date_txt` and
  `rc:nom_participant` as links to a text node (`rc:contenu`, `rc:langue`, `rc:version`). 1545
  already followed this model (versions `1` = raw transcription, `3b` = modernised, `4` = modern
  French summary). 1546–1550 used plain strings; they are upgraded with version `unspecified`.
- **Stable IRIs instead of blank nodes**: `<parent>/<predicate>/<key>`, e.g.
  `doc:O-39-001-01/texte/3b` or `doc:P-39-1-1/position_participant/2-2`. Natural keys are declared
  per predicate in the manifest. Siblings sharing a key with different content are reported and
  never merged.
- **Annotation layers** attach to those IRIs: the 1545 NER output (`rc:contenu_tag`, TEI with
  `ref` to persons and places) lands on exactly the `…/texte/3b` node it annotates.

### Current release (`7d1bc7f1fe12`)

683,691 data triples in 13 graphs (+142 provenance triples). 0 errors, 5 warnings.
1,448 séances and 13,640 objets (the exact sums of the six yearly files), 6,792 persons, 1,008 places.

Open data issues, reported in `build/releases/<id>/report.md`:

| Issue | Count | Handling |
|---|---:|---|
| Start folio differs between transcription versions (e.g. `40_f212` vs `40_f212v°`) | 6 | both kept, warning; needs an upstream fix |
| Preamble séances without a date | 9 | warning |
| Classes/properties used by data but missing from the `owl/` ontologies (`rc:Objet`, `rc:séance`, all `topo:` terms, kinship relations such as `rc:père_de` …) | 225 | warning; the ontology needs to catch up with the data |
| Text version of 1546–1550 unknown | 6 sources | `text_version: unspecified` in the manifest |
| Source licences | all | `UNSPECIFIED`: confirm before public hosting |

## Repository layout

```
data/
  manifest.yaml        what is ingested, how, into which graph (edit by hand)
  manifest.lock.json   checksums of the landing zone (generated: rcnum-kg lock)
  landing/             source RDF files (not versioned)
kg/
  shapes/              SHACL quality rules
  fuseki/              Dockerfile + read-only server config
mcp/Dockerfile         MCP server image
agent/Dockerfile       agent API image
frontend/              web app (React/Vite) + nginx image
src/rcnum_graphrag/
  kg/                  ingestion pipeline (CLI: rcnum-kg)
  mcp_server/          MCP server (CLI: rcnum-mcp)
  agent/               Claude agent + HTTP API (CLI: rcnum-agent)
src/rcnum_graphrag/evals/  dev set generated from the graph, retrieval + answer evaluations
evals/thresholds.json  minimum metrics checked in CI
ci/, deploy/           smoke-test overlay and synthetic graph; Caddyfile, deploy and smoke scripts
tests/                 unit tests, pipeline tests on fixtures, agent tests (scripted model),
                       snapshot of everything the model reads (tests/snapshots/),
                       MCP and agent integration tests
                       (`-m integration`, skipped when no endpoint is reachable)
build/releases/<id>/   kg.nq.gz, release.json, report.md, report.json (generated)
```

## Common tasks

| I want to… | Do |
|---|---|
| add or update a source file | drop it in `data/landing/`, declare it in `manifest.yaml`, `make kg-lock`, `make kg` |
| stop ingesting a file | move its entry from `sources` to `excluded` with a reason |
| fix a recurring literal problem | add a `literal_rewrites` rule (regex + reason) to the manifest |
| add a quality rule | add a shape to `kg/shapes/rcnum.shacl.ttl` (`sh:Warning` to report without blocking) |
| roll back | `KG_RELEASE=<previous id> docker compose up -d kg` |
| add a few-shot example | add an `<exemple>` to `agent/prompts.py` (not from the evaluation set) and a check in `tests/test_agent_integration.py` |
| change model or effort | `RCNUM_AGENT_MODEL` / `RCNUM_AGENT_EFFORT` in `.env`, then `docker compose up -d agent` |
| see why an answer was slow or wrong | open its trace in MLflow (http://localhost:5000, experiment *Default*, Traces tab) |

## Roadmap

1. ✅ Knowledge graph: curated, validated, versioned, served.
2. ✅ MCP server: entity linking, retrieval and graph tools for agents.
3. ✅ Single Claude agent (tool use + few-shot) and streaming API.
4. ✅ Web app (assistant) in the original RCnum style.
5. Evaluation of the agent on the ground-truth set; dense retrieval (chunk embeddings from the
   same release) as an extra MCP tool if the evaluation shows recall gaps.
6. ✅ Production setup: Caddy (HTTPS), real visitor IPs, daily quotas, token budget per question,
   cost alerts in Grafana (`docker-compose.prod.yml`, see [docs/MAINTAINER.md](docs/MAINTAINER.md)).
7. More front-end features.
