# MCP server for the RCnum knowledge graph (stateless, Streamable HTTP on :8000/mcp).
#
#   docker build -f mcp/Dockerfile -t rcnum-mcp .

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN uv venv /opt/venv && VIRTUAL_ENV=/opt/venv uv pip install --no-cache ".[mcp,observability]"

FROM python:3.12-slim
# Security fixes released since the base image was built (scanned by Trivy in CI).
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
LABEL org.opencontainers.image.title="rcnum-mcp" \
      org.opencontainers.image.description="MCP server exposing the RCnum knowledge graph to agents"
RUN useradd --system --uid 10001 --no-create-home mcp
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    RCNUM_SPARQL_ENDPOINT=http://kg:3030/rcnum/sparql \
    RCNUM_MCP_HOST=0.0.0.0 \
    RCNUM_MCP_PORT=8000
USER mcp
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"
CMD ["rcnum-mcp", "--transport", "http"]
