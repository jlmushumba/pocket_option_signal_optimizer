"""Application entry point.

    python main.py

Wires up config -> logging -> price feed -> broker executor -> Telegram
listener -> orchestrator, and runs until interrupted (Ctrl+C).

Everything is toggled via .env (see .env.example):
  - USE_MOCK_PRICE_FEED / USE_MOCK_EXECUTOR default to True, so a fresh
    checkout runs safely end-to-end against synthetic data with zero
    external accounts required.
"""
from __future__ import annotations

import asyncio

from loguru import logger

from src.broker.base import BrokerExecutor
from src.broker.mock_executor import MockExecutor
from src.broker.playwright_executor import PlaywrightExecutor
from src.config import load_config
from src.logger_setup import setup_logging
from src.orchestrator import TradingOrchestrator
from src.price_feed import MockPriceFeed, PriceFeed
from src.telegram_listener import TelegramSignalListener


def build_price_feed(cfg) -> PriceFeed:  # noqa: ANN001
    if cfg.price_feed.use_mock:
        logger.info("Using MockPriceFeed (synthetic data). Set USE_MOCK_PRICE_FEED=false for a real feed.")
        return MockPriceFeed(seed=None)
    # Real feed requires a message_parser mapping your provider's schema to
    # a Tick — see price_feed.py::WebSocketPriceFeed docstring.
    raise NotImplementedError(
        "Real price feed requires a message_parser for your provider's WS schema. "
        "Implement one and construct WebSocketPriceFeed(cfg.price_feed, message_parser) here."
    )


def build_executor(cfg) -> BrokerExecutor:  # noqa: ANN001
    if cfg.broker.use_mock:
        logger.info("Using MockExecutor (no real trades placed). Set USE_MOCK_EXECUTOR=false to trade for real.")
        return MockExecutor()
    logger.warning("Using PlaywrightExecutor — verify selectors on a DEMO account before going live.")
    return PlaywrightExecutor(cfg.broker)


async def async_main() -> None:
    cfg = load_config()
    setup_logging(cfg)
    logger.info("Starting Pocket Option Signal Entry Optimizer")

    price_feed = build_price_feed(cfg)
    executor = build_executor(cfg)

    async with executor:
        orchestrator = TradingOrchestrator(cfg, price_feed, executor)
        async with TelegramSignalListener(cfg.telegram) as listener:
            await orchestrator.run(listener.signals())


def main() -> None:
    try:
        asyncio.run(async_main())
    except KeyboardInterrupt:
        logger.info("Shutting down (interrupted)")


if __name__ == "__main__":
    main()
