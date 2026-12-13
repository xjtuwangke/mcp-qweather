FROM ghcr.io/astral-sh/uv:python3.15-alpine

WORKDIR /app

COPY pyproject.toml uv.lock ./

RUN uv sync --frozen --no-install-project

COPY . .

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000

# Run the venv interpreter directly. `uv run` would re-sync and rebuild the
# project at every container start, which needs network access and delays boot.
ENV PATH="/app/.venv/bin:$PATH"

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/.well-known/health')" || exit 1

EXPOSE 8000

CMD ["python", "server.py"]
