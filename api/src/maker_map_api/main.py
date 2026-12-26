from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import config, db
from .routes import drafts, entities, flags, queue
from .validation import load_validator


def create_app(db_path: Path | None = None, schema_path: Path | None = None) -> FastAPI:
    """App factory; run with `uvicorn --factory maker_map_api.main:create_app`."""
    resolved_db = db_path or config.db_path()
    db.migrate(resolved_db)

    app = FastAPI(title="maker-map API", version="0.1.0")
    app.state.db_path = resolved_db
    app.state.validator = load_validator(schema_path or config.schema_path())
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
    return app
