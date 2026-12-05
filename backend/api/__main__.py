import logging

import uvicorn

from ..core.config import load_settings
from .app import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
settings = load_settings()
uvicorn.run(create_app(settings), host=settings.api_host, port=settings.api_port)
