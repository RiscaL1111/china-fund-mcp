"""服务配置和日志初始化。"""

import logging
import math
import os
import sys
from dataclasses import dataclass

DISCLAIMER = "以上内容仅供参考，不构成投资建议。"


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
        force=True,
    )


def _positive_number(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, str(default)))
    except ValueError:
        return default
    return value if math.isfinite(value) and value > 0 else default


@dataclass(frozen=True)
class Settings:
    cache_ttl: float
    http_timeout: float
    tavily_api_key: str | None
    bocha_api_key: str | None


def get_settings() -> Settings:
    return Settings(
        cache_ttl=_positive_number("CACHE_TTL_SECONDS", 600),
        http_timeout=_positive_number("HTTP_TIMEOUT_SECONDS", 15),
        tavily_api_key=os.getenv("TAVILY_API_KEY", "").strip() or None,
        bocha_api_key=os.getenv("BOCHA_API_KEY", "").strip() or None,
    )
