# RCnum Assistant: ask the Geneva council registers of Calvin's time

[![deploy](https://github.com/KaClement/rcnum-graph-rag/actions/workflows/graphrag-deploy.yml/badge.svg)](https://github.com/KaClement/rcnum-graph-rag/actions/workflows/graphrag-deploy.yml)

**Live demo: [rcnum.clement-app.duckdns.org](https://rcnum.clement-app.duckdns.org)**

The RCnum Assistant answers questions about the **Registres du Conseil de Genève (1545–1550)**, the minutes of
the Geneva city council in the years of Calvin's Reformation: 1,448 sittings and 13,640 council items, in
Middle French. Answers are short, in French or English, and cite the register, folio and date of every fact
they use.

> Independent project built on the transcriptions of the [RCnum project](https://www.unige.ch/registresconseilge/)
> (University of Geneva). Not affiliated with or endorsed by it.

![RCnum Assistant: question box and example questions](docs/screenshot.png)

**Example:** *« Que décide le Conseil au sujet de la peste en 1546 ? »* returns a short answer citing entries
such as *RC 41, f. 13 · 12 février 1546*, with the list of entries read and, when people are named, a graph of
their family and social links.

## What it does

- **Answers from the registers only.** This is a graph retrieval-augmented generation (GraphRAG) application:
  a Claude agent queries a knowledge graph with tools and writes from what it read, not from its general
  knowledge. The interface says so when an answer was given without consulting the registers.
- **French or English.** A switch in the header changes the interface and the language of the answers. The
  agent always searches the registers in French, and quotes the original text with a translation.
- **Understands 16th-century spelling.** People and places are matched through their historical variants
  (*Corracterie* → Corraterie), and searches are accent-insensitive.
- **Shows people's networks.** When a question names people from the index, an interactive graph of their
  kinship, roles and mentions appears under the answer.
- **Streams its work.** The answer appears as it is written, with the steps taken and the entries cited.
- **Open to other agents.** The retrieval tools are a [Model Context Protocol (MCP)](https://modelcontextprotocol.io)
  server, so Claude Code or any MCP client can query the registers directly.
- **Fast and cheap on repeat questions.** Answers to opening questions are replayed from a cache, and the
  prompt is cached across questions.

## Architecture

```mermaid
flowchart TB
    user(["User browser"])

    subgraph names ["Domain name and certificates"]
        duck["DuckDNS<br/>rcnum.clement-app.duckdns.org"]
        le["Let's Encrypt<br/>certificate authority"]
    end

    subgraph gh ["GitHub"]
        repo["Repository"]
        ci["graphrag-ci.yml<br/>tests, lint, snapshot of what the model reads,<br/>container smoke test, Trivy scan"]
        deploy["graphrag-deploy.yml<br/>build, scan, push, roll out, real question"]
        sec["graphrag-security.yml<br/>dependency audits, gitleaks"]
        evals["graphrag-eval.yml<br/>retrieval and answer evaluations"]
    end

    subgraph aws ["Amazon Web Services account, eu-central-1 Frankfurt"]
        oidc["IAM role for GitHub<br/>OpenID Connect, no stored keys"]
        ecr["ECR<br/>kg, mcp, agent and web images"]
        s3["S3 bucket<br/>release bundles"]
        ssm["SSM Parameter Store<br/>settings and secrets"]
        runcmd["SSM Run Command"]
        bedrock["Amazon Bedrock<br/>Claude Haiku 4.5, EU inference profile"]
        ebs[("EBS data volume /data<br/>answer cache, certificates")]

        subgraph host ["EC2 spot instance, m7i-flex.large, shared with AR6 Explorer"]
            caddy["Caddy 2.11, shared edge<br/>HTTPS, HSTS, ports 80 and 443"]
            subgraph rcnum ["Compose project rcnum"]
                web["nginx<br/>React app, rate limit, CSP"]
                agent["FastAPI agent<br/>Claude tool-use loop, limits, answer cache"]
                mcp["MCP server<br/>10 read-only GraphRAG tools"]
                kg[("Apache Jena Fuseki<br/>read-only SPARQL, image = data release")]
            end
            other["AR6 Explorer<br/>(other app, own project)"]
        end
    end

    subgraph offline ["Offline ingestion, local machine"]
        rdf["RCnum RDF files"] --> check["manifest + checksums,<br/>normalisation, SHACL and cross-source checks"]
        check --> release["versioned release<br/>(id = hash of the data)"]
        release --> image["rcnum-kg:&lt;release&gt; image"]
    end

    user -->|"DNS lookup"| duck
    user -->|"HTTPS"| caddy
    caddy -->|"certificate"| le
    caddy --> web -->|"/api"| agent
    caddy --> other
    agent -->|"MCP, bearer token"| mcp -->|"SPARQL"| kg
    agent -->|"InvokeModel, instance role"| bedrock
    agent --- ebs

    repo --> ci
    repo --> deploy
    repo --> sec
    repo --> evals
    deploy -->|"assume role"| oidc
    deploy -->|"push images"| ecr
    deploy -->|"release bundle"| s3
    deploy --> runcmd -->|"deploy.sh: pull, start, health check, rollback"| rcnum
    rcnum -->|"pull"| ecr
    rcnum -->|"settings"| ssm
    image -->|"make kg-push-aws"| ecr
```

### What happens when you ask a question

```mermaid
sequenceDiagram
    participant B as Browser
    participant N as nginx
    participant A as Agent (FastAPI)
    participant C as Claude on Bedrock
    participant M as MCP server
    participant K as Knowledge graph

    B->>N: POST /api/ask
    N->>A: forwarded (6 questions per minute per client)
    A->>A: per-visitor limits
    A->>A: same opening question already answered?
    A-->>B: cached answer, if any (replayed at once, no model call)
    loop agent tool loop (at most 8 steps)
        A->>A: wait for a model-call slot (6 per minute)
        A->>C: question + tool results so far
        C-->>A: tool calls (search_entities, search_registers, get_objet, ...)
        A->>M: run the tools
        M->>K: SPARQL
        K-->>M: entries, persons, places
        M-->>A: results
    end
    C-->>A: answer with citations
    A->>M: person graph of the people named (no model call)
    A->>A: store the answer if it is grounded in the registers
    A-->>B: streamed answer, sources, person graph
```

The agent's tools: `search_entities` (persons, surnames and places with their historical variants),
`search_registers` (accent-insensitive keyword search), `get_sessions`, `get_objet` (one entry: the evidence to
cite), `find_mentions`, `describe_entity`, `find_persons_in_text`, `get_person_graph`, `get_graph_schema`, and
`sparql_query`, a validated read-only SPARQL tool for counts and exact lookups.

## The knowledge graph

The source RDF files of the RCnum project are checked against a manifest, normalised, validated, and released
as an immutable, versioned SPARQL endpoint: the same inputs always give the same release id.

| Class | Count | Content |
|---|---|---|
| `rc:Seance` | 1,448 | council sittings, 1545–1550, with their date and agenda |
| `rc:Objet` | 13,640 | council items (entries): heading, folio, text versions (raw, modernised, summary) |
| `rc:Personne` | 6,792 | person index with kinship and other personal links |
| `rc:Patronyme` | 2,464 | surnames with their historical spellings |
| `topo:Entite_Geographique` | 1,008 | places with historical toponyms |

People named in the 1545 texts are linked to the index through a named-entity annotation layer; for 1546–1550
the agent uses text search. One named graph per source keeps the provenance of every triple.

## Evaluation

### Hygiene

The evaluation set (questions and reference answers) is kept outside this repository and never reaches the
system: no few-shot example, example question or test fixture comes from it. An audit script
(`scripts/audit_ground_truth.py`) checks that no 6-word sequence of it, and none of the entries holding its
answers, appears in the code, the prompts, the tool descriptions or the interface. Continuous evaluation uses a
**development set generated from the graph itself**, deterministically, instead.

### Retrieval (the MCP tools alone, no model)

105 items generated from release `7d1bc7f1fe12`: a historical spelling of a surname or a place, a person's
name in modern order, or two rare words of an entry's heading. Metrics:

- **Recall@k:** is the expected entity or entry in the top k results?
- **Mean reciprocal rank (MRR):** the average of 1 / rank of the expected result.

| Item kind | n | Recall@1 | Recall@5 | Recall@10 | MRR |
|---|---|---|---|---|---|
| surname spelling variant | 25 | 0.96 | 1.00 | 1.00 | 0.973 |
| place spelling variant | 15 | 1.00 | 1.00 | 1.00 | 1.000 |
| person name | 25 | 0.84 | 1.00 | 1.00 | 0.913 |
| heading keywords | 40 | 0.775 | 0.975 | 1.00 | 0.874 |

### Answers (the real agent and model)

The agent answers generated questions about a given entry, counts of sittings, and out-of-scope questions
the registers cannot answer. Checks:

- **found / cited:** the entry asked about was read, and cited in the answer;
- **faithful:** a judge model says whether that entry's text supports the answer;
- **count:** the answer gives the number of sittings counted in the graph;
- **declined:** out-of-scope questions get no general-knowledge answer;
- **style:** French, plain text, no system vocabulary.

Baseline (release `7d1bc7f1fe12`, Claude Haiku 5.5 on the Claude API): found 1.0, cited 1.0, faithful 0.75,
count 1.0, declined 1.0, $0.0012 per question, 95th-percentile answer time 3.8 s. CI fails a change that drops
below the thresholds in [`graphrag/evals/thresholds.json`](graphrag/evals/thresholds.json). The deployed app
runs Claude Haiku 4.5 on Amazon Bedrock, which has not been through this evaluation yet.

## Safety and privacy

| Risk | Mitigation |
|---|---|
| Invented answers | the model has no tool but the graph; answers given without reading the registers are flagged in the interface and never cached |
| Abuse, runaway cost | nginx: 6 questions per minute per client; agent: 3 per minute and 20 per day per visitor, 100 per day in all, 2 at a time, at most 6 model calls per minute and 8 steps per question; 64 KB request limit |
| Graph access | every tool is read-only; SPARQL is validated (updates rejected, row and literal caps, 30 s timeout); a bearer token between the agent and the MCP server |
| Personal data | traces of questions are off in production; nginx logs, which hold visitor IP addresses, are rotated at 30 MB; the answer cache is keyed by a hash of the question |
| Leaks of the evaluation set | audit script, pre-push hook, development set generated from the graph |
| Web | HTTPS with HTTP Strict Transport Security (HSTS), a strict Content Security Policy (CSP), non-root containers without Linux capabilities, no published port except the shared Caddy |

## Tech stack

| Layer | Technology |
|---|---|
| Model | Claude Haiku 4.5 on Amazon Bedrock; one setting switches to the Claude API (Claude Haiku 5.5 by default) |
| Agent | Python 3.12, FastAPI, Anthropic software development kit (SDK), MCP client; SQLite answer cache |
| Tools | MCP server (Python MCP SDK), httpx to the SPARQL endpoint, RapidFuzz for spelling variants |
| Data | Apache Jena Fuseki (TDB2), SPARQL 1.1; ingestion with rdflib and pySHACL |
| Frontend | React, TypeScript, Vite, d3-force for the person graph, French and English interface, served by nginx |
| Infrastructure | Terraform; Amazon Web Services (AWS): EC2 spot instance shared with another app, Elastic Container Registry (ECR), Simple Storage Service (S3), Systems Manager (SSM) Parameter Store and Run Command, Identity and Access Management (IAM) with GitHub OpenID Connect (OIDC), Bedrock; Caddy with Let's Encrypt |
| Continuous integration and deployment (CI/CD) | GitHub Actions: tests, lint, model-visible snapshot, container smoke test, Trivy and dependency scans, gitleaks, evaluations, deploy with automatic rollback |
| Observability (local) | OpenTelemetry traces to MLflow, Prometheus metrics, Grafana dashboard |

## Run locally

Requirements: Docker, [uv](https://docs.astral.sh/uv/), GNU make, Node 22, an Anthropic API key or AWS
credentials with Bedrock access, and the source RDF files (not distributed here, see
[Data and credits](#data-and-credits)).

```bash
cd graphrag
make install                 # Python environment
# put the source RDF files in data/landing/ (see data/README.md)
make kg                      # build, validate and serve the knowledge graph
cp .env.example .env         # set ANTHROPIC_API_KEY (or the Bedrock settings) and RCNUM_MCP_API_KEY
make up                      # → http://localhost:8080
```

Tests: `make test lint web-build`; the containers on a synthetic graph: `make smoke`.

### Configuration

| Variable | Default | |
|---|---|---|
| `RCNUM_LLM_PROVIDER` | `anthropic` | `anthropic` (uses `ANTHROPIC_API_KEY`) or `bedrock` (uses AWS credentials and `AWS_REGION`) |
| `RCNUM_AGENT_MODEL` | `claude-haiku-5-5` | on Bedrock, an inference profile ID such as `eu.anthropic.claude-haiku-4-5-20251001-v1:0` |
| `RCNUM_AGENT_EFFORT` | `low` | reasoning effort, for models that support it |
| `RCNUM_AGENT_THINKING_BUDGET` | `0` | thinking tokens for Claude Haiku 4.5 and older models (0 = off) |
| `RCNUM_LLM_CALLS_PER_MINUTE` | `0` | model calls per minute for the whole app (0 = unlimited); extra calls wait |
| `RCNUM_AGENT_RATE_LIMIT` | `5` | questions per minute per visitor |
| `RCNUM_AGENT_DAILY_LIMIT` / `_DAILY_VISITOR_LIMIT` | `2000` / `100` | questions per UTC day, all visitors / per visitor |
| `RCNUM_ANSWER_CACHE` | empty | SQLite file of the answer cache; empty disables it |
| `RCNUM_MCP_API_KEY` | empty | bearer token between the agent and the MCP server |

All settings: [graphrag/README.md](graphrag/README.md).

## Deployment

A merge to `main` runs the tests and scans, builds the MCP, agent and web images, pushes them to ECR, and
deploys them over SSM to an EC2 spot instance that also hosts AR6 Explorer. Each app has its own Compose project,
images, secrets, bucket and deploy pipeline; a shared Caddy serves both hostnames. The deploy script checks
health over HTTPS and rolls back if the release is unhealthy, then the workflow asks one real question through
the public URL. The knowledge-graph image is pushed by hand (`make kg-push-aws`) since the source data is not
in the repository. Running costs come on top of the shared host: about $0.15 a month of image storage, and
about $0.0025 for a simple two-step question on Bedrock. Runbook and first setup:
[graphrag/docs/AWS.md](graphrag/docs/AWS.md).

## API

| Method | Path | |
|---|---|---|
| GET | `/api/health` | liveness, reveals no configuration |
| POST | `/api/ask` | streamed agent answer (newline-delimited JSON: steps, text, sources, person graph) (`{"question", "history", "language"}`, `language`: `fr` or `en`) |
| POST | `/mcp` | MCP server (Streamable HTTP, bearer token), local or internal only |

## Caching

| Layer | Key | Skips |
|---|---|---|
| 1. Answer | normalised opening question + answer language + model + system prompt + package version + data release | the whole agent run |
| 2. Prompt, across questions | tools + system prompt (about 5,400 tokens) | re-reading them at full price |
| 3. Prompt, within a question | the conversation so far | re-reading earlier steps at full price |

Only answers grounded in the registers are cached, for 7 days, and a new data release or prompt starts from an
empty cache. Follow-up questions depend on their history and are never served from it. Measured on Bedrock, a
two-step question read 11,100 tokens from the prompt cache and wrote 530.

## Repository layout

```
graphrag/
  src/rcnum_graphrag/  kg/ (ingestion pipeline), mcp_server/ (tools), agent/ (loop, API, cache), evals/
  frontend/            React + TypeScript web app, nginx configuration
  kg/                  Fuseki image, SHACL shapes
  data/                manifest and checksums of the source files (the files themselves are not stored)
  deploy/aws/          production compose file, Caddy site, deploy script
  infra/               Terraform for AWS
  observability/       Prometheus and Grafana configuration
  tests/               unit, pipeline, agent (scripted model) and integration tests
  docs/                AWS runbook, maintainer guide
.github/workflows/     CI, security, evaluations, deployment
```

## Data and credits

Source material: the RCnum project, *Registres du Conseil de Genève à l'époque de Calvin* (University of
Geneva), with the support of the Swiss National Science Foundation, the Fondation de l'Encyclopédie de Genève,
the Faculté de traduction et d'interprétation and the Centre Universitaire d'Informatique. The source RDF files
and the knowledge-graph images are not distributed with this repository: their licence is still to be
confirmed with the RCnum project. Checksums of the expected files are in `graphrag/data/manifest.lock.json`.

## License

The code is released under the [MIT License](LICENSE). The register transcriptions are not covered by it.
