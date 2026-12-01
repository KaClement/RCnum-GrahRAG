# Production on AWS (shared host)

RCnum runs on the EC2 host of **AR6 Explorer** (repository IPCC_RAG): same instance, everything else its own.

| | AR6 Explorer | RCnum |
|---|---|---|
| Hostname | `ipcc.clement-app.duckdns.org` | **`rcnum.clement-app.duckdns.org`** (DuckDNS resolves every subdomain to the host) |
| Repository, workflow | IPCC_RAG, `deploy.yml` | this one, `graphrag-deploy.yml` |
| Containers | Compose project `ipcc` | Compose project `rcnum` (`kg`, `mcp`, `agent`, `web`), own network |
| Images | ECR `ipcc-rag-*` | ECR `rcnum-*` |
| Settings, secrets | SSM `/ipcc-rag/*` | SSM `/rcnum/*` |
| Bundles | bucket `ipcc-rag-<account>` | bucket `rcnum-<account>` |
| Terraform | `IPCC_RAG/infra` | `graphrag/infra` (own state file `rcnum/terraform.tfstate`) |
| On the host | `/opt/ipcc`, `/data/pg` … | `/opt/rcnum`, `/data/rcnum/cache` |

Shared, because there is one machine and one account:

- **Ports 80/443: one Caddy** (Compose project `edge`, files in `/opt/edge`, installed by AR6 Explorer's deploy).
  Each app joins the Docker network `edge` under a unique alias (`ipcc-frontend`, `rcnum-web`) and writes
  its own site file, `/opt/edge/sites/<app>.caddy`, then reloads Caddy. Neither deploy restarts the other app.
- **The instance role** (`ipcc-rag-instance`): RCnum adds its own policy `rcnum-runtime` (its SSM path, its
  bucket, the Bedrock model). Any container on the host can use the role: keep both policies narrow.
- **Bedrock quota**: 10 model calls per minute for Claude Haiku 4.5 in the account, for both apps. RCnum
  takes at most 6 (`LLM_CALLS_PER_MINUTE`); extra calls wait for a slot instead of failing.
- **Memory**: the host is an m7i-flex.large, 7.6 GB + 2 GB swap (the largest Free Tier eligible type). AR6
  Explorer uses ~1.2 GB; RCnum is capped at ~2.3 GB by `mem_limit` (peak measured ~0.9 GB: Fuseki 610 MB
  under load). Prometheus, Grafana and MLflow do not run on this host.
- **The spot instance's life cycle**: when AWS replaces it, the boot script redeploys AR6 Explorer, then every
  app in its `hosted_apps` list (`rcnum`) from `s3://rcnum-<account>/deploy/current`.

```
merge to main ─► CI ─► build mcp/agent/web (amd64) ─► Trivy ─► ECR ─► SSM: /opt/rcnum/deploy.sh <tag>
                                                                     ─► real question via the public URL
                                                                        (rollback if anything fails)
knowledge graph: make kg-push-aws (by hand: the source data is not in the repository)
```

## Model, cache and limits

| What | Setting (SSM `/rcnum/<name>` overrides the default in `deploy/aws/compose.yml`) | Default |
|---|---|---|
| Model | `agent_model` | `eu.anthropic.claude-haiku-4-5-20251001-v1:0` (Bedrock EU profile, instance role, no key) |
| Thinking | `agent_thinking_budget` (tokens, ≥ 1024; 0 = off) | 0 |
| Model calls per minute, whole app | `llm_calls_per_minute` | 6 (of the account's 10) |
| Steps per question | `agent_max_steps` | 8 |
| Questions at once | `agent_concurrency` | 2 |
| Questions per minute per visitor | `agent_rate_limit` (and nginx: 6/min, burst 4) | 3 |
| Questions per UTC day | `agent_daily_limit`, `agent_daily_visitor_limit` | 100, 20 |

- **Prompt cache.** The tools and system prompt (~5,400 tokens) carry a cache breakpoint, shared by every
  question; the conversation carries a second one, reused across the steps of a question. Haiku 4.5 caches
  only prefixes of 4,096 tokens or more. Measured on Bedrock: a 2-step question read 11,100 tokens from the
  cache and cost about $0.0025.
- **Answer cache.** The first question of a conversation, once answered from the registers, is stored
  (SQLite, `/data/rcnum/cache/answers.sqlite`, 7 days) and replayed without any model call; replays do not
  count against the daily budgets. The key includes the model, the system prompt, the package version and
  the data release, so a new release or prompt starts from an empty cache. Bump `__version__` in
  `src/rcnum_graphrag/__init__.py` when tool descriptions change. Empty it by hand:
  `sudo rm /data/rcnum/cache/answers.sqlite*` then restart the agent.
- A setting change (e.g. `aws ssm put-parameter --name /rcnum/agent_daily_limit --type String --value 200
  --overwrite`) applies at the next deploy (re-run the workflow).

## First setup (once)

Needs Terraform ≥ 1.9 and the AWS CLI with an admin profile. With `aws login` profiles, export credentials
first: `eval "$(aws configure export-credentials --profile default --format env)"; export AWS_REGION=eu-central-1`.

1. **AR6 Explorer first**: its edge-stack release must be deployed (IPCC_RAG `deploy/edge`), and its Terraform
   applied with `hosted_apps = ["rcnum"]` (the default). Done on 2026-12-01 (IPCC_RAG commit 1c55f53).
2. **Infrastructure**
   ```bash
   terraform -chdir=graphrag/infra init -backend-config="bucket=ipcc-rag-tfstate-<account id>" -backend-config="region=eu-central-1"
   terraform -chdir=graphrag/infra apply
   ```
3. **Knowledge graph**: `cd graphrag && make kg-image kg-push-aws` (pushes `rcnum-kg:<release>`, sets `/rcnum/kg_release`).
4. **GitHub**: environment `production` restricted to `main`; repository variables from
   `terraform -chdir=graphrag/infra output github_variables`.
5. **First deploy**: run the `graphrag deploy` workflow (or merge to `main`). Then check
   `https://rcnum.clement-app.duckdns.org`, and that `https://ipcc.clement-app.duckdns.org` still answers.

## Operations

| Task | How |
|---|---|
| Shell on the host | `aws ssm start-session --target <instance id>` (no SSH) |
| Logs | `cd /opt/rcnum && sudo docker compose -f compose.yml --env-file .env logs -f agent` |
| Memory | `free -m; sudo docker stats --no-stream` |
| Roll back the code | `sudo bash /opt/rcnum/deploy.sh --rollback` |
| Roll back the data | set `/rcnum/kg_release` to the previous id, re-run the deploy workflow |
| Take the site offline | `sudo rm /opt/edge/sites/rcnum.caddy && sudo docker compose -p edge -f /opt/edge/compose.yml exec caddy caddy reload --config /etc/caddy/Caddyfile`, then `docker compose ... down` in `/opt/rcnum` |
