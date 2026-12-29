FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv

WORKDIR /app/api
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# Dependencies first so code changes don't invalidate the cached layer.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
RUN uv sync --locked --no-dev

# Not root, so the SQLite files it creates in the bind-mounted var/ stay writable by
# a host user with the same UID (1000 is the usual first user on Linux).
RUN useradd --create-home --uid 1000 app && mkdir -p /app/var && chown app /app/var
USER app

# docker-compose.yml mounts the repo's var/ and data/ folders at these paths.
ENV MAKER_MAP_DB=/app/var/maker-map.db \
    MAKER_MAP_SCHEMA=/app/data/schema/entity.schema.json \
    MAKER_MAP_DUTY_DIR=/app/data/duty

EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "--factory", "maker_map_api.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
