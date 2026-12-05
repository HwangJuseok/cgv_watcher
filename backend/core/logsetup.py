"""로그 설정 (api / worker / bot 공통).

- LOG_DIR가 있으면(launchd 실행) LOG_DIR/<이름>.log 에 회전 로그(5MB × 5개)로 남긴다.
  launchd의 StandardErrorPath 파일에는 로그 설정 전에 난 크래시 출력만 쌓인다.
- LOG_DIR가 없으면(터미널에서 직접 실행) 표준 오류로 출력한다.
- httpx 로그는 요청 URL에 봇 토큰이 들어 있어 WARNING 이상만 남긴다.
"""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def setup_logging(name: str) -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in list(root.handlers):
        root.removeHandler(h)
    log_dir = os.environ.get("LOG_DIR", "").strip()
    if log_dir:
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = RotatingFileHandler(
            Path(log_dir) / f"{name}.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    else:
        handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(FORMAT))
    root.addHandler(handler)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
