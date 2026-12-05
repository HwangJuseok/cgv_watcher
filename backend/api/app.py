"""api 프로세스: REST API(/api/v1) + 웹 정적 파일 서빙.

실행: python -m backend.api
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from ..core.config import Settings, load_settings
from ..core.db import open_db
from .deps import AttemptLimiter
from .routes import admin, auth, catalog, channels, notifications, rules


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    open_db(settings.db_path).close()  # 스키마 마이그레이션

    app = FastAPI(title="CGV Watcher API", version="2.0.0")
    app.state.settings = settings
    app.state.attempts = AttemptLimiter()

    for r in (auth.router, auth.me_router, catalog.router, rules.router, channels.router, notifications.router, admin.router):
        app.include_router(r, prefix="/api/v1")

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    dist = Path(settings.web_dist_dir)
    if dist.is_dir():
        from fastapi.responses import FileResponse

        app.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            """웹 앱: 실제 파일이면 그대로, 아니면 index.html(클라이언트 라우팅). /api 는 위 라우터가 먼저 받는다."""
            if path.startswith("api/"):
                from fastapi import HTTPException

                raise HTTPException(404)
            f = (dist / path).resolve()
            if path and f.is_file() and dist.resolve() in f.parents:
                headers = {"Cache-Control": "no-cache"} if f.name in ("sw.js", "manifest.webmanifest") else None
                return FileResponse(f, headers=headers)
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
    else:
        logging.getLogger("cgv.api").info("웹 빌드(%s)가 없어 정적 파일 서빙은 생략", dist)
    return app
