"""One place to configure logging for the whole application."""
from __future__ import annotations

import sys

from loguru import logger

from src.config import AppConfig


def setup_logging(cfg: AppConfig) -> None:
    logger.remove()
    logger.add(sys.stderr, level=cfg.log_level, colorize=True,
                format="<green>{time:HH:mm:ss.SSS}</green> | <level>{level: <8}</level> | "
                       "<cyan>{name}:{function}:{line}</cyan> - <level>{message}</level>")
    logger.add(cfg.log_dir / "app.log", level="DEBUG", rotation="10 MB", retention="14 days",
                enqueue=True, backtrace=False, diagnose=False)
