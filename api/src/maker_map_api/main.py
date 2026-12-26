from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import config, db, duty
from .routes import drafts, duty as duty_routes, entities, flags, queue, recent, search
from .validation import load_validator


def create_app(
    db_path: Path | None = None,
    schema_path: Path | None = None,
    duty_dir: Path | None = None,
    llm_transport: httpx.BaseTransport | None = None,
) -> FastAPI:
    """App factory; run with `uvicorn --factory maker_map_api.main:create_app`."""
    resolved_db = db_path or config.db_path()
    db.migrate(resolved_db)

    app = FastAPI(title="maker-map API", version="0.1.0")
    app.state.db_path = resolved_db
    app.state.validator = load_validator(schema_path or config.schema_path())
    app.state.duty_data = duty.load_duty_data(duty_dir or config.duty_dir())
    app.state.llm_transport = llm_transport
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.CORS_ORIGINS),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(entities.router)
    app.include_router(flags.router)
    app.include_router(queue.router)
    app.include_router(drafts.router)
    app.include_router(duty_routes.router)
    app.include_router(recent.router)
    app.include_router(search.router)
    return app
