"""Live tick feed abstraction.

`PriceFeed` is the interface the optimizer depends on. Two implementations
are provided:

- `MockPriceFeed`: a synthetic random-walk generator with injected
  micro-spikes, used for local development and unit tests without any
  network dependency or account credentials.
- `WebSocketPriceFeed`: a generic client for a JSON-over-websocket tick
  stream. Pocket Option has no official public API or documentation, so
  this class is intentionally generic: point it at whatever compliant
  tick source you have authorization to use (Pocket Option's own
  authenticated session feed, a broker-neutral quote provider, etc.) and
  supply a `message_parser` callable that maps their message schema to a
  `Tick`. Do not point this at endpoints you are not authorized to access.
"""
from __future__ import annotations

import abc
import asyncio
import json
import random
import time
from typing import AsyncIterator, Callable, Optional

import websockets
from loguru import logger

from src.config import PriceFeedConfig
from src.models import Tick


class PriceFeed(abc.ABC):
    """Interface: an async stream of ticks for a single pair."""

    @abc.abstractmethod
    async def stream(self, pair: str) -> AsyncIterator[Tick]:
        """Yield ticks for `pair` until the consumer stops iterating."""
        raise NotImplementedError
        yield  # pragma: no cover - makes this an async generator for type checkers


class MockPriceFeed(PriceFeed):
    """Synthetic feed: random walk plus periodic spikes/pullbacks.

    Deterministic when constructed with a fixed `seed`, which makes the
    optimizer's behavior reproducible in tests.
    """

    def __init__(self, tick_interval_sec: float = 0.2, base_price: float = 1.10000,
                 volatility_pipettes: float = 1.5, spike_probability: float = 0.15,
                 seed: Optional[int] = None):
        self._interval = tick_interval_sec
        self._price = base_price
        self._volatility = volatility_pipettes / 100_000.0
        self._spike_probability = spike_probability
        self._rng = random.Random(seed)

    async def stream(self, pair: str) -> AsyncIterator[Tick]:
        price = self._price
        while True:
            move = self._rng.gauss(0, self._volatility)
            if self._rng.random() < self._spike_probability:
                move += self._rng.choice([-1, 1]) * self._volatility * self._rng.uniform(3, 6)
            price = max(0.0001, price + move)
            spread = self._volatility * 0.5
            yield Tick(pair=pair, bid=price - spread / 2, ask=price + spread / 2, timestamp=time.time())
            await asyncio.sleep(self._interval)


class WebSocketPriceFeed(PriceFeed):
    """Generic websocket tick feed.

    `message_parser(raw_json: dict) -> Tick | None` must be supplied by the
    caller because the wire format is provider-specific. Return `None` to
    skip non-tick messages (heartbeats, auth acks, etc.).
    """

    def __init__(self, cfg: PriceFeedConfig, message_parser: Callable[[dict], Optional[Tick]]):
        if not cfg.ws_url:
            raise ValueError("PRICE_FEED_WS_URL is not set (see .env.example)")
        self._cfg = cfg
        self._parse_message = message_parser

    async def stream(self, pair: str) -> AsyncIterator[Tick]:
        while True:
            try:
                async with websockets.connect(self._cfg.ws_url) as ws:
                    if self._cfg.ws_auth_token:
                        await ws.send(json.dumps({"type": "auth", "token": self._cfg.ws_auth_token}))
                    await ws.send(json.dumps({"type": "subscribe", "symbol": pair}))
                    logger.info("Subscribed to live feed for {}", pair)
                    async for raw in ws:
                        try:
                            payload = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        tick = self._parse_message(payload)
                        if tick is not None and tick.pair == pair:
                            yield tick
            except (websockets.ConnectionClosed, OSError) as exc:
                logger.warning("Price feed disconnected ({}); reconnecting in {}s", exc, self._cfg.reconnect_delay_sec)
                await asyncio.sleep(self._cfg.reconnect_delay_sec)
