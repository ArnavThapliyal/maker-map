from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import config, db, duty
from .routes import drafts, duty as duty_routes, entities, flags, queue, recent, search
from .validation import load_validator


_TOO_LARGE = [{"path": "$", "message": "upload is too large"}]


class UploadLimit:
    """Refuses an Instagram export over the size limit before FastAPI buffers it.

    The declared Content-Length is checked first; a chunked body has none, so the bytes
    are also counted as they arrive and reading stops at the limit.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != "/imports/instagram-saved":
            await self.app(scope, receive, send)
            return
        limit = queue.MAX_IG_REQUEST_BYTES
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > limit:
            await JSONResponse({"detail": _TOO_LARGE}, status_code=413)(
                scope, receive, send
            )
            return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    # FastAPI passes an HTTPException from the body read through as is.
                    raise HTTPException(status_code=413, detail=_TOO_LARGE)
            return message

        await self.app(scope, counted, send)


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
    # The last middleware added runs first: CORS goes outermost, so the refusals
    # UploadLimit sends still carry the headers the dashboard needs to read them.
    app.add_middleware(UploadLimit)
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
