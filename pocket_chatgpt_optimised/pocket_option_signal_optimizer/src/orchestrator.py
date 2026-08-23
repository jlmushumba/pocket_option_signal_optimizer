"""Wires the pipeline together: signal -> live feed -> optimizer -> executor.

This module contains no business logic of its own; it only sequences calls
to the other modules and handles per-signal error isolation so that one bad
signal (parse edge case, feed hiccup, broker error) never takes down the
listener loop.
"""
from __future__ import annotations

import asyncio

from loguru import logger

from src.broker.base import BrokerExecutor
from src.config import AppConfig
from src.entry_optimizer import EntryOptimizer
from src.models import ExecutionResult, Signal
from src.price_feed import PriceFeed


class TradingOrchestrator:
    def __init__(self, cfg: AppConfig, price_feed: PriceFeed, executor: BrokerExecutor):
        self._cfg = cfg
        self._price_feed = price_feed
        self._optimizer = EntryOptimizer(cfg.optimizer)
        self._executor = executor

    async def handle_signal(self, signal: Signal) -> ExecutionResult | None:
        """Runs the full optimize -> execute flow for a single signal.

        Returns None (and logs) if the signal's expiry is already too tight
        to safely optimize at all.
        """
        if signal.expiry_seconds <= self._cfg.optimizer.min_seconds_before_expiry:
            logger.warning(
                "Skipping signal {} {}: expiry {}s leaves no safety margin (min {}s)",
                signal.pair, signal.direction.value, signal.expiry_seconds,
                self._cfg.optimizer.min_seconds_before_expiry,
            )
            return None

        logger.info("Optimizing entry for {} {} (expiry {}s)...",
                     signal.pair, signal.direction.value, signal.expiry_seconds)

        tick_stream = self._price_feed.stream(signal.pair)
        decision = await self._optimizer.optimize(signal, tick_stream)

        logger.info(
            "Decision: entry={:.5f} waited={:.2f}s ticks={} reason={}",
            decision.entry_price, decision.wait_duration_seconds,
            decision.ticks_observed, decision.reason.value,
        )

        result = await self._executor.execute_trade(decision, amount=self._cfg.broker.trade_amount)
        if not result.success:
            logger.error("Trade execution failed for {}: {}", signal.pair, result.error)
        return result

    async def run(self, signals: "asyncio.AsyncIterator[Signal]") -> None:
        """Consumes signals one at a time.

        Signals are processed sequentially by design: entering multiple
        concurrent positions on overlapping pairs multiplies risk and
        complicates feed management for comparatively little benefit in a
        single-account bot. Fan out to concurrent tasks here if you need
        multi-pair parallelism and understand the added risk.
        """
        async for signal in signals:
            try:
                await self.handle_signal(signal)
            except Exception:  # noqa: BLE001 - never let one bad signal kill the loop
                logger.exception("Unhandled error while processing signal {}", signal)
