# Agent API: Claude + the MCP tools, NDJSON streaming for the web front end (:8080/api).
#
#   docker build -f agent/Dockerfile -t rcnum-agent .

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN uv venv /opt/venv && VIRTUAL_ENV=/opt/venv uv pip install --no-cache ".[agent,observability]"

FROM python:3.12-slim
# Security fixes released since the base image was built (scanned by Trivy in CI).
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
LABEL org.opencontainers.image.title="rcnum-agent" \
      org.opencontainers.image.description="GraphRAG agent (Claude + RCnum MCP tools) behind an HTTP API"
RUN useradd --system --uid 10002 --no-create-home agent
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    RCNUM_MCP_URL=http://mcp:8000/mcp \
    RCNUM_AGENT_HOST=0.0.0.0 \
    RCNUM_AGENT_PORT=8080
USER agent
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=4).status == 200 else 1)"
CMD ["rcnum-agent"]
