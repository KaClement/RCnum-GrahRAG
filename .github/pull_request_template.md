## What and why

<!-- One change per pull request. -->

## Checklist

- [ ] `make test lint web-build` pass locally
- [ ] What the model reads changed (prompt, tool descriptions, `tests/snapshots/`)? → snapshot reviewed (`make snapshot`) **and** `make audit-gt` run locally (CI never sees the evaluation set)
- [ ] Agent behaviour changed? → the **graphrag eval** workflow ran on this PR; metrics compared with `main`
- [ ] New setting? → `config.py` + `docker-compose.yml` default + `.env.example` line + docs
- [ ] Deployment or config change (Dockerfiles, compose, nginx, Caddy)? → smoke job green; `make prod-config` checked
