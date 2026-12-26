# The Playwright image ships Chromium at /ms-playwright; the playwright pin in
# pyproject.toml must match this tag.
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv

WORKDIR /app/worker
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON=/usr/bin/python3 \
    UV_PYTHON_DOWNLOADS=never

# Dependencies first so code changes don't invalidate the cached layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra browser --no-install-project

COPY src ./src
# The venv stays root-owned and read-only to pwuser: nothing writes to it at runtime,
# and a chown -R would copy every installed file into another layer.
RUN uv sync --locked --no-dev --extra browser

# docker-compose.yml is expected to mount the repo's data/ folder here, read-only.
ENV MAKER_MAP_SCHEMA=/app/data/schema/entity.schema.json

USER pwuser
CMD ["uv", "run", "--no-sync", "python", "-m", "maker_map_worker"]
