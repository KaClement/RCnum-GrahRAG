# Maintainer guide

How to run, deploy, watch, change and secure the RCnum assistant. The technical reference
(tools, agent design, data model) is [../README.md](../README.md); this guide is about operating it.

Commands run from `graphrag/` unless stated otherwise. `make help` lists every target.

---

## 1. The system at a glance

```
 internet ─► caddy :443 ─► web :8080 ─/api─► agent :8080 ─MCP─► mcp :8000 ─SPARQL─► kg :3030
             (prod only)   nginx + app       Claude loop        tools              Fuseki, read-only
                                                 │
                       prometheus :9090 ◄────────┴── /metrics (agent, mcp)      grafana :3000
                       mlflow :5000 ◄─────────────── traces (OTLP), opt-in in prod
```

| Service | Role | Port on the host | Holds |
|---|---|---|---|
| `caddy` | HTTPS, certificates, HSTS (production only) | 80, 443 (public) | certificates (`caddy-data` volume) |
| `web` | nginx: the React build, `/api` proxied to the agent, security headers, real visitor IP | 8080 on 127.0.0.1 in dev, none in prod | nothing |
| `agent` | Claude tool-use loop, NDJSON stream, quotas | internal only | `ANTHROPIC_API_KEY` |
| `mcp` | the ten GraphRAG tools | 8000 on 127.0.0.1 | `RCNUM_MCP_API_KEY` (bearer) |
| `kg` | Fuseki; the image **is** the data release | 3030 on 127.0.0.1 | the corpus |
| `prometheus` | metrics, 30 days | 9090 on 127.0.0.1 | counters only, no personal data |
| `grafana` | dashboard + alerts | 3000 on 127.0.0.1 | its admin password |
| `mlflow` | one trace per question | 5000 on 127.0.0.1 | **full questions and answers** |

Only Caddy is reachable from the internet. Everything else is either internal to the Docker
network or bound to `127.0.0.1` and reached through an SSH tunnel (section 4).

Files that matter:

| File | What |
|---|---|
| `.env` | every secret and setting. **Never committed**, copied to the server by hand |
| `.env.example` | the documented list of settings (committed, no values) |
| `docker-compose.yml` | the stack, dev defaults |
| `docker-compose.prod.yml` | production overlay: Caddy, no public ports, traces off, log rotation, Grafana locked |
| `deploy/Caddyfile` | domain, HTTPS, streaming |
| `frontend/nginx.conf`, `frontend/security-headers.conf` | proxying, real IP, CSP |
| `observability/` | Prometheus scrape config, Grafana data source, dashboard, alert rules |
| `src/rcnum_graphrag/agent/config.py` | every agent setting and its default |

---

## 2. Local development

### Full stack in containers

```bash
make install                 # .venv (Python 3.12, uv)
make kg                      # build → image → start → verify the knowledge graph (needs data/landing/)
cp .env.example .env         # ANTHROPIC_API_KEY, RCNUM_MCP_API_KEY (openssl rand -hex 32)
make up                      # kg, mcp, agent, web + observability; waits until healthy
```

App on http://localhost:8080, Grafana http://localhost:3000, MLflow http://localhost:5000,
Prometheus http://localhost:9090. After changing code: `docker compose up -d --build agent web`
(only the services you touched). `make down` stops everything.

### Fast loop without rebuilding images

```bash
docker compose up -d --wait kg   # the graph must run
make agent-dev                   # agent API on :8080, MCP server in-process, reloads nothing: restart it
make web-install web-dev         # Vite on :5173 with hot reload, proxies /api to :8080
```

### Connecting Claude Code (or any MCP client) to the tools

```bash
# through the container (the bearer token is RCNUM_MCP_API_KEY from .env)
claude mcp add --transport http rcnum http://localhost:8000/mcp --header "Authorization: Bearer $RCNUM_MCP_API_KEY"
# or without the MCP container, over stdio (the kg container must run)
claude mcp add rcnum -- "$PWD/.venv/bin/rcnum-mcp" --transport stdio
```

For the production server, open the tunnel first (section 4), then use the first command
unchanged: `localhost:8000` is the tunnel's end.

---

## 3. First deployment

Target: one Linux VPS with **4 GB of RAM** (the graph alone takes up to 2 GB), Docker and the
Compose plugin, a domain name.

1. **Server basics**
   ```bash
   # as root on a fresh server
   adduser rcnum && usermod -aG docker rcnum        # after installing Docker (docs.docker.com/engine/install)
   ufw allow OpenSSH && ufw allow 80,443/tcp && ufw allow 443/udp && ufw enable
   ```
   Log in with an SSH key, disable password login (`PasswordAuthentication no` in
   `/etc/ssh/sshd_config`), enable unattended security upgrades.
   Docker publishes ports past `ufw`: that's why every non-public port in the compose files is
   bound to `127.0.0.1`. Keep it that way.
2. **DNS.** An `A` (and `AAAA` if IPv6) record for your domain pointing at the server. Caddy needs
   it to obtain the certificate.
3. **Code.** `git clone <repo> && cd <repo>/graphrag`
4. **Secrets.** Copy `.env` from your machine (`scp .env rcnum@server:<repo>/graphrag/`), then on
   the server set at least:
   ```bash
   ANTHROPIC_API_KEY=...            # a key dedicated to this app (see section 7)
   RCNUM_MCP_API_KEY=...            # openssl rand -hex 32
   KG_RELEASE=7d1bc7f1fe12          # the release you ship (step 5)
   RCNUM_DOMAIN=rcnum.example.org
   ACME_EMAIL=you@example.org
   GRAFANA_ADMIN_PASSWORD=...       # openssl rand -base64 24
   ```
   `chmod 600 .env`.
5. **The knowledge graph image.** Either build it on the server (copy `data/landing/`, then
   `make install kg-build kg-image`), or ship the image you already built and verified:
   ```bash
   # on your machine
   docker save rcnum-kg:$KG_RELEASE | gzip | ssh rcnum@server 'gunzip | docker load'
   ```
6. **Start.** `make prod-config` (check the merged file: only `caddy` publishes ports), then
   `make prod-up`. Caddy gets the certificate within a minute.
7. **Check.**
   ```bash
   curl -sI https://rcnum.example.org | head -1          # HTTP/2 200
   curl -s https://rcnum.example.org/api/health          # {"status":"ok"}
   make prod-logs                                        # ask one question in the browser, watch it pass
   ```
8. **Alerts.** Open Grafana through the tunnel, add a contact point (section 5), send a test
   notification.

---

## 4. Connecting to the server

```bash
ssh rcnum@server
cd <repo>/graphrag
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps     # or: make prod-config / prod-logs
```

**Private services through an SSH tunnel** (nothing but Caddy is public):

```bash
ssh -N -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 -L 8000:127.0.0.1:8000 rcnum@server
# then on your machine: Grafana http://localhost:3000 (admin / GRAFANA_ADMIN_PASSWORD),
# Prometheus http://localhost:9090, MCP http://localhost:8000/mcp
# add -L 5000:127.0.0.1:5000 for MLflow and -L 3030:127.0.0.1:3030 for raw SPARQL when needed
```

Useful commands on the server (`P="docker compose -f docker-compose.yml -f docker-compose.prod.yml"`):

| I want to… | Command |
|---|---|
| see what runs and its health | `$P ps` |
| follow the public path | `make prod-logs` |
| the agent's errors only | `$P logs agent --since 1h \| grep -E "ERROR\|WARNING"` |
| restart one service | `$P restart agent` |
| apply a changed `.env` | `$P up -d` (recreates the services whose settings changed) |
| free disk space | `docker image prune -f` (keeps images in use; old `rcnum-kg` tags are your rollback, delete them knowingly) |

---

## 5. Observability

### What to look at

- **Grafana → RCnum agent dashboard**: questions per minute, success rate, answer time and time to
  first word against the objectives (30 s, 95 %, 2 s), tools, SPARQL queries per answer, tokens,
  rejections by reason (`rate_limit`, `daily_limit`, `daily_visitor_limit`, `busy`, `invalid`).
- **Grafana → Alerting**: two provisioned rules (`observability/grafana/provisioning/alerting/rcnum.yml`):
  - *Coût API estimé supérieur à 1 $ par heure*: about 750 normal questions in an hour, so almost
    certainly abuse or a bug (a loop, a prompt change that explodes the context).
  - *Quota journalier de questions atteint*: the assistant refuses everyone until midnight UTC.
- **Anthropic Console → Usage / Cost**: the real bill. The Grafana estimate uses Haiku 5.5 prices
  hard-coded in the alert rule: update them when you change model.
- **Logs**: the agent logs one line per answer (`answered in N steps, X ms, usage {...}`) and
  `context budget reached at step N` when a question hit the token guard.

### Getting notified

Rules alone notify nobody. In Grafana: *Alerting → Contact points → Add* (e-mail needs SMTP
settings in Grafana; Telegram, Discord, Slack or a webhook work without), then *Notification
policies*: set it as the default. Send a test.

### Traces (MLflow)

Each question is one trace: every model call with tokens and stop reason, every tool call with its
arguments and result, down to each SPARQL query. Ideal to understand a wrong or slow answer, but
it stores the **full text of every question and answer**. So:

- in development they're on (`make up`);
- in production they're **off by default**. To investigate an issue for a limited time:
  ```bash
  echo OTEL_SDK_DISABLED=false >> .env
  docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile traces up -d
  # … reproduce, read the traces through the tunnel (port 5000) …
  sed -i '/^OTEL_SDK_DISABLED=false$/d' .env
  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d && docker compose -f docker-compose.yml -f docker-compose.prod.yml rm -sf mlflow
  ```
  Delete traces you no longer need (MLflow UI, or `docker volume rm rcnum-graphrag_mlflow-data`
  to wipe them all).

---

## 6. Updating

### Code

```bash
# on your machine
git switch -c fix/something          # never work on main directly
make test lint web-build             # what CI runs
git push -u origin fix/something     # open a PR, wait for CI to pass, merge
# on the server
git pull && make prod-up             # rebuilds only what changed, waits until healthy
```

**Rollback**: `git checkout <previous tag or commit> && make prod-up`. Tag what you deploy
(`git tag deploy-2026-11-20 && git push --tags`) so there is always something to roll back to.

### Data (a new knowledge-graph release)

```bash
# on your machine: drop/replace files in data/landing/, declare them in data/manifest.yaml
make kg-lock kg                      # lock checksums, build, validate, image, verify
make test                            # integration tests check the few-shot facts still hold
make audit-gt GT="<path outside the repo>/ground_truth.txt"
docker save rcnum-kg:<new id> | gzip | ssh rcnum@server 'gunzip | docker load'
# on the server: set KG_RELEASE=<new id> in .env, then
make prod-up
```

**Data rollback**: set `KG_RELEASE` back to the previous id and `make prod-up`. Images are
immutable and tagged by a hash of the data, so the previous release is exactly what was served.

### Model or effort

`RCNUM_AGENT_MODEL` / `RCNUM_AGENT_EFFORT` in `.env`, then `$P up -d agent`. When you change model:
update the price factors in the cost alert rule, check the new model's prices (Haiku 5.5 bills
prompts above 100K tokens at 5×, which is what `RCNUM_AGENT_CONTEXT_BUDGET` guards against), and
ask a few questions from the UI examples to compare quality and latency.

### Dependencies (monthly)

```bash
uv lock --upgrade && make install test lint                    # Python
cd frontend && npm update && npm audit --omit=dev && npm run lint && npm run build
```

Base images are pinned (`python:3.12-slim`, `node:22-alpine`, `nginx-unprivileged:1.27-alpine`,
`caddy:2.10-alpine`, Grafana/Prometheus/MLflow versions in the compose file): bump the tags
deliberately, then `make prod-up` rebuilds with security fixes. Rebuild even without changes from
time to time to pick up patched base layers: `docker compose -f docker-compose.yml -f docker-compose.prod.yml build --pull`.

---

## 7. API cost

### What a question costs

Measured on the first real questions (Prometheus, `rcnum_agent_tokens_total`): about 18K cached
tokens read, 6K written to the cache and 630 output tokens per question, so **≈ $0.0013 per
question, ≈ $1.30 per 1,000** with Haiku 5.5. The prompt cache does most of the work: the system
prompt and the tool list are identical across questions (tools sorted by name, no timestamp in
the prompt — keep it that way, see section 9).

A worst-case question (10 steps, the 80K token guard reached) costs about $0.02.

### The knobs

| Setting (`.env`) | Default | Effect |
|---|---|---|
| `RCNUM_AGENT_DAILY_LIMIT` | 2000 | questions per UTC day, all visitors: **the hard ceiling** (≈ $3/day normal, $40 worst case) |
| `RCNUM_AGENT_DAILY_VISITOR_LIMIT` | 100 | questions per day per visitor IP |
| `RCNUM_AGENT_RATE_LIMIT` | 5 | questions per minute per visitor IP |
| `RCNUM_AGENT_CONCURRENCY` | 8 | answers computed at the same time (503 beyond) |
| `RCNUM_AGENT_CONTEXT_BUDGET` | 80000 | input tokens per model call before the agent must answer with what it has read |
| `RCNUM_AGENT_MAX_STEPS` | 10 | model calls per question |
| `RCNUM_AGENT_EFFORT` | low | thinking depth: `medium`/`high` cost more and are slower |
| `RCNUM_AGENT_MODEL` | claude-haiku-5-5 | Sonnet/Opus are 20–40× more expensive per token |

Quotas live in the agent's memory: a restart resets them, and with several agent replicas each has
its own counters.

### Outside the app (do it once)

In the Anthropic Console, create a **workspace dedicated to this app** with a **monthly spend
limit**, and generate the app's API key in it. Past the limit Anthropic refuses the requests and
the app shows *« Le service de langage est saturé »*: a bounded failure instead of an unbounded
bill. The daily quota is the first line, the Console limit the last.

---

## 8. Security

### What protects what

| Threat | Protection |
|---|---|
| Stolen API key | only the agent container has it, never the browser; `.env` is `chmod 600` and git-ignored |
| Bill explosion | per-minute rate limit, daily quotas, concurrency cap, token guard per question, cost alert, Console spend limit |
| One visitor blocking others | limits per visitor IP; the real IP crosses Caddy → nginx (`set_real_ip_from` private ranges) |
| Reaching internal services | only Caddy publishes ports; MCP needs a bearer token; Fuseki is read-only with a query timeout |
| Malicious SPARQL | `sparql_query` rejects updates, caps rows and literals, 30 s timeout |
| XSS, clickjacking | strict CSP (`default-src 'self'`), `frame-ancestors 'none'`, answers rendered as text |
| Oversized requests | 64 KB body limit (nginx), 2,000-character questions, history capped |
| Personal data | traces off in prod, logs rotated (10 MB × 3), privacy notice in the UI |

### Routine

- **Rotate secrets** when someone leaves, a laptop is lost, or a key appears anywhere public:
  - Anthropic key: create a new one in the Console, put it in `.env`, `$P up -d agent`, delete the old one;
  - MCP key: `openssl rand -hex 32` into `.env`, `$P up -d mcp agent`, update your MCP clients;
  - Grafana: change the password in the UI (the env var only applies on first start).
- **Before every push**: no secret in the diff (`git diff --cached | grep -iE "sk-ant|api_key|password"`),
  and `make audit-gt` when anything model-visible changed (prompt, tool descriptions, UI examples).
- The repository root's `.gitignore` excludes `[Code]/` (legacy code with real `.env` files and
  the evaluation set). Never remove that line, never `git add -f` anything from it.
- **Backups**: `.env` (password manager), the `caddy-data` volume (certificates, can be re-issued
  but rate-limited), the `grafana-data` volume (contact points, if configured in the UI). The code
  is in git, the graph is rebuilt from `data/landing/` + the manifest, metrics are disposable.
- **Behind Cloudflare** (optional, free bot filtering): list Cloudflare's ranges in `trusted_proxies`
  in `deploy/Caddyfile`, otherwise every visitor appears as a Cloudflare IP and they share one quota.

---

## 9. Making changes: where and how

### Where things are

| I want to change… | Where | Check with |
|---|---|---|
| how the agent writes, its method, its examples | `src/rcnum_graphrag/agent/prompts.py` | `make test` (integration tests check the facts quoted in the examples), a few real questions |
| the agent loop (steps, budget, sources) | `src/rcnum_graphrag/agent/loop.py` | `tests/test_agent.py` (scripted model, no API calls) |
| limits, quotas, HTTP API | `src/rcnum_graphrag/agent/api.py`, `config.py` | `tests/test_agent.py` |
| a tool, or add one | `src/rcnum_graphrag/mcp_server/server.py` | `make mcp-test`; the agent picks new tools up automatically |
| the person graph under answers | `agent/graph.py`, `frontend/src/features/graph/` | a question naming a person |
| the chat UI | `frontend/src/pages/Chat.tsx`, `features/chat/` | `make web-build`, `make web-dev` |
| the data pipeline | `src/rcnum_graphrag/kg/`, `data/manifest.yaml`, `kg/shapes/` | `make test`, `make kg` |
| alerts, dashboard | `observability/grafana/` | `docker compose restart grafana`, Alerting page |

### Rules of thumb

- **Tests don't call Claude.** `tests/test_agent.py` scripts the model; keep it that way so tests
  are free and deterministic. Try real questions by hand in the UI, sparingly.
- **Keep the prompt cache stable.** Anything that changes per request (dates, ids, the question)
  goes after the cached prefix, never into `SYSTEM_PROMPT` or the tool descriptions. If
  `cache_read` tokens drop to zero in Grafana after a change, something in the prefix varies.
- **Evaluation hygiene.** Nothing from the evaluation set in prompts, examples, UI examples or
  tests, not even a name. Run `make audit-gt` after changing anything the model sees.
- **The graph is the only knowledge.** Don't add tools that reach the web or let the model use
  general knowledge: `grounded` and the UI notice rely on it.
- **Small branches, green CI.** One change per branch; `make test lint web-build` before pushing.
  CI (`.github/workflows/graphrag-ci.yml`) runs the same on every push touching `graphrag/`.
- **Settings over code.** A new limit or switch goes in `config.py` with an env var, a default in
  `docker-compose.yml`, and a line in `.env.example`.
- **French for users, English for code.** User-facing messages (errors, UI) are in French; code,
  comments and docs in English.

---

## 10. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| *« Le service de langage n'est pas configuré »* | `ANTHROPIC_API_KEY` missing or revoked | set it in `.env`, `$P up -d agent` |
| *« Le service de langage est saturé »* | Anthropic rate limit or the Console spend limit | Console → Usage; raise the limit or wait |
| *« Le nombre de questions autorisé pour aujourd'hui est atteint »* | daily quota | expected under abuse; raise `RCNUM_AGENT_DAILY_LIMIT` if legitimate |
| *« L'assistant est très sollicité »* (503) | all `RCNUM_AGENT_CONCURRENCY` slots busy | raise it if the server has headroom |
| 502 from `/api` | agent down or restarting | `$P ps`, `$P logs agent` |
| `kg` never healthy / `KG_RELEASE not set` | image missing on this machine | `docker image ls rcnum-kg`, ship or build it (section 3, step 5) |
| Caddy: no certificate | DNS not pointing here, or ports 80/443 closed | `dig +short <domain>`, `ufw status`, `$P logs caddy` |
| the answer appears all at once instead of streaming | a proxy buffering | `flush_interval -1` in the Caddyfile, `proxy_buffering off` in nginx; check any CDN |
| everyone hits the rate limit together | the real IP is lost (new proxy or CDN in front) | check the visitor IPs in `$P logs web`; configure `trusted_proxies` |
| alerts in *Error* state | Prometheus down or the query broke | Alerting page shows the error; `$P ps prometheus` |
| answers suddenly slower or costlier | prompt cache broken, or a prompt change | Grafana tokens panel (`cache_read`), traces on for a moment (section 5) |
