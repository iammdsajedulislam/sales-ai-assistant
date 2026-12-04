from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import models  # noqa: F401  (register tables)
from .config import settings
from .database import Base, SessionLocal, engine
from .routers import admin, analytics, auth, chat, data
from .services.seed import ensure_admin, import_seed_file, is_seeded, seed_sample_data

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("sales_ai")


def init_db() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        first_run = not is_seeded(db)
        ensure_admin(db)
        seed_file = Path(settings.seed_sales_file) if settings.seed_sales_file else None
        if first_run and seed_file and seed_file.is_file():
            info = import_seed_file(db, seed_file)
            log.info("Imported %s: %s", seed_file.name, info)
        elif first_run and settings.seed_sample_data:
            info = seed_sample_data(db)
            log.info("Loaded sample data: %s", info)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if settings.jwt_secret == "change-me-in-production":
        log.warning("JWT_SECRET is not set. Set a long random value before deploying.")
    yield


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
for r in (auth.router, analytics.router, chat.router, data.router, admin.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"status": "ok"}


# Serve the built React app (frontend/dist) when present, so one container can run everything.
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            from fastapi import HTTPException
            raise HTTPException(404, "Not found")
        f = DIST / path
        if path and f.is_file() and DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
