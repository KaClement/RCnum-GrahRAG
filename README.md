# RCnum Assistant: ask questions to 16th-century Geneva

An AI assistant that answers questions about the **Registres du Conseil de Genève (1545–1550)**,
the minutes of the Geneva city council in the years of Calvin's Reformation, and **cites the exact
register entries** it relied on.

> *« Que décide le Conseil au sujet de la peste en 1546 ? »*
> → a short, sourced answer in French, the list of entries cited (e.g. *RC 41, f. 13 · 12 février 1546*),
> and, when people are named, an interactive graph of their family and social links.

The registers are transcribed and annotated by the [RCnum project](https://www.unige.ch/registresconseilge/)
(University of Geneva). This repository turns that material into a knowledge graph and
puts a retrieval-augmented agent on top of it.

## What it does

- **Answers only from the sources.** The model has no access to anything but the knowledge
  graph: no web, no general knowledge. Every answer lists the entries it read, and the
  interface says so when an answer was given without consulting the registers.
- **Understands 16th-century spelling.** People and places are matched through their historical
  variants (*Corracterie* → Corraterie), and searches are accent-insensitive.
- **Shows its work.** Answers stream in as they are written; a person graph (kinship, roles,
  mentions) appears under the answer when the question names people from the index.
- **Is open to other agents.** The retrieval tools are exposed as an [MCP](https://modelcontextprotocol.io)
  server, so Claude Code or any MCP client can query the registers directly.

## How it works

```
 browser ──► web ──/api──► agent ──MCP──► tools server ──SPARQL──► knowledge graph
             React app     Claude tool-   search, read, expand,    13,640 council items,
             (nginx)       use loop       aggregate (read-only)    6,792 persons, 1,008 places
```

1. **Knowledge graph.** Source RDF files are checked against a manifest, normalised, validated
   (SHACL + cross-source checks) and released as an immutable, versioned SPARQL endpoint
   (Apache Jena Fuseki). Same inputs, same release id.
2. **Tools.** An MCP server offers ten read-only tools designed around the GraphRAG loop: link
   entities, search the registers, read an entry, expand a person's neighbourhood, aggregate with
   validated SPARQL.
3. **Agent.** A single Claude model (Haiku 5.5 by default) decides which tools to call, reads the
   evidence and writes the answer, following a historian's writing rules and worked examples.
4. **Web app.** A React front end in the style of the original RCnum platform.

Built with Python (FastAPI, rdflib, the MCP SDK, the Anthropic SDK), React + TypeScript + Vite,
d3-force, Docker Compose, and OpenTelemetry + MLflow + Prometheus + Grafana for observability.

## Try it locally

You need Docker, [uv](https://docs.astral.sh/uv/), GNU make, a Claude API key, and the source RDF
files (not distributed here, see [Data](#data-and-licences)).

```bash
cd graphrag
make install                 # Python environment
# put the source RDF files in data/landing/ (see data/README.md)
make kg                      # build, validate and serve the knowledge graph
cp .env.example .env         # set ANTHROPIC_API_KEY and RCNUM_MCP_API_KEY (openssl rand -hex 32)
make up                      # → http://localhost:8080
```

## Repository

| Path | What |
|---|---|
| [`graphrag/`](graphrag/) | The application: ingestion pipeline, MCP server, agent, web app, Docker setup |
| [`graphrag/README.md`](graphrag/README.md) | Technical reference: tools, agent design, data model, observability |
| [`graphrag/docs/MAINTAINER.md`](graphrag/docs/MAINTAINER.md) | Running, deploying and changing the project |
| [`.github/workflows/`](.github/workflows/) | CI (tests, smoke test of the containers), security scans, retrieval and answer evaluations, deployment |

## Evaluation hygiene

The evaluation set (questions and reference answers) is kept outside this repository and never
reaches the system: no few-shot example, UI example or test fixture comes from it, and an audit
script checks that no part of it has leaked into the code, the prompts or the tool descriptions.
Continuous evaluation uses a development set generated from the knowledge graph itself instead.

## Data and licences

The code is released under the [MIT licence](LICENSE). The source RDF files and the knowledge-graph images are **not distributed** with this repository:
their licence is still to be confirmed with the RCnum project. Checksums of the expected files are
versioned in `graphrag/data/manifest.lock.json`.

## Credits

Source material: the RCnum project, *Registres du Conseil de Genève à l'époque de Calvin*
(University of Geneva), with the support of the Swiss National Science Foundation, the Fondation
de l'Encyclopédie de Genève, the Faculté de traduction et d'interprétation and the Centre
Universitaire d'Informatique.
