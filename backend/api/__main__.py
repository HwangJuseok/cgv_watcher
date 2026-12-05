import uvicorn

from ..core.config import load_settings
from ..core.logsetup import setup_logging
from .app import create_app

setup_logging("api")
settings = load_settings()
# log_config=None: uvicorn이 자체 로그 설정을 덮어쓰지 않고 위 설정(회전 파일)을 따르게 한다
uvicorn.run(create_app(settings), host=settings.api_host, port=settings.api_port, log_config=None)
