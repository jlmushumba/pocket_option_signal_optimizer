"""Micro-structure entry optimizer.

The optimizer is intentionally a small, testable heuristic. It does not
predict price direction. It tries to improve *timing* after a signal by:

1. Building a rolling tick window.
2. Detecting a local trough for BUY or peak for SELL.
3. Requiring a favorable move away from that extreme by a minimum threshold.
4. Requiring consecutive ticks that continue in the favorable direction.
5. Falling back safely when the wait/expiry budget is exhausted.

All thresholds are configuration-driven so they can be evaluated with
backtesting rather than tuned by guesswork.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import AsyncIterator, Deque, Optional

from loguru import logger

from src.config import OptimizerConfig
from src.models import DecisionReason, Direction, Signal, Tick, TradeDecision


@dataclass
class _RollingState:
    ticks: Deque[Tick]
    lookback: int

    def add(self, tick: Tick) -> None:
        self.ticks.append(tick)
        while len(self.ticks) > self.lookback:
            self.ticks.popleft()

    @property
    def count(self) -> int:
        return len(self.ticks)

    @property
    def latest(self) -> Tick:
        return self.ticks[-1]

    def extreme_price(self, direction: Direction) -> float:
        mids = (tick.mid for tick in self.ticks)
        return min(mids) if direction is Direction.BUY else max(mids)


class EntryOptimizer:
    """Consume a tick stream and produce exactly one entry decision."""

    def __init__(self, cfg: OptimizerConfig):
        self._validate_config(cfg)
        self._cfg = cfg

    @staticmethod
    def _validate_config(cfg: OptimizerConfig) -> None:
        if cfg.max_wait_seconds <= 0:
            raise ValueError("max_wait_seconds must be > 0")
        if cfg.min_confirmation_ticks < 1:
            raise ValueError("min_confirmation_ticks must be >= 1")
        if cfg.noise_threshold_pipettes < 0:
            raise ValueError("noise_threshold_pipettes must be >= 0")
        if cfg.lookback_ticks < 2:
            raise ValueError("lookback_ticks must be >= 2")
        if cfg.min_ticks_required < 1:
            raise ValueError("min_ticks_required must be >= 1")
        if cfg.min_ticks_required > cfg.lookback_ticks:
            raise ValueError("min_ticks_required cannot exceed lookback_ticks")
        if cfg.min_seconds_before_expiry < 0:
            raise ValueError("min_seconds_before_expiry must be >= 0")

    async def optimize(
        self,
        signal: Signal,
        tick_stream: AsyncIterator[Tick],
    ) -> TradeDecision:
        state = _RollingState(
            ticks=deque(),
            lookback=self._cfg.lookback_ticks,
        )
        noise_threshold = self._cfg.noise_threshold_pipettes / 100_000.0

        start_time = time.time()
        consecutive_confirmations = 0
        last_tick: Optional[Tick] = None
        previous_tick: Optional[Tick] = None
        extreme_price: Optional[float] = None
        extreme_tick: Optional[Tick] = None

        async for tick in tick_stream:
            now = time.time()
            elapsed = now - start_time
            remaining_to_expiry = signal.seconds_remaining(now)

            if tick.pair != signal.pair:
                logger.debug(
                    "Ignoring tick for {} while optimizing {}",
                    tick.pair,
                    signal.pair,
                )
                continue

            previous_tick = last_tick
            state.add(tick)
            last_tick = tick

            # Safety checks happen before strategy logic so we never use a
            # late tick to justify an entry after the safety margin.
            if remaining_to_expiry <= self._cfg.min_seconds_before_expiry:
                return self._finalize(
                    signal, tick, start_time, state.count,
                    DecisionReason.EXPIRY_SAFETY_FALLBACK,
                )

            if elapsed >= self._cfg.max_wait_seconds:
                return self._finalize(
                    signal, tick, start_time, state.count,
                    DecisionReason.TIMEOUT_FALLBACK,
                )

            if state.count < self._cfg.min_ticks_required:
                continue

            current_extreme = state.extreme_price(signal.direction)

            # Establish the current local extreme.
            if extreme_price is None:
                extreme_price = current_extreme
                extreme_tick = tick
                consecutive_confirmations = 0
                continue

            # A genuinely new extreme means the reversal attempt failed and
            # the market is still extending the move. Start confirmation over.
            new_extreme = (
                current_extreme < extreme_price
                if signal.direction is Direction.BUY
                else current_extreme > extreme_price
            )
            if new_extreme:
                extreme_price = current_extreme
                extreme_tick = tick
                consecutive_confirmations = 0
                continue

            distance = (
                tick.mid - extreme_price
                if signal.direction is Direction.BUY
                else extreme_price - tick.mid
            )
            moved_away = distance >= noise_threshold

            # Confirmation must be directional, not merely "still above the
            # extreme". This prevents oscillating prices from satisfying the
            # confirmation counter.
            if previous_tick is not None:
                delta = tick.mid - previous_tick.mid
                favorable_tick = (
                    delta > 0 if signal.direction is Direction.BUY else delta < 0
                )
            else:
                favorable_tick = False

            if moved_away and favorable_tick:
                consecutive_confirmations += 1
            elif not moved_away:
                consecutive_confirmations = 0
            else:
                # Price remains away from the extreme but failed to continue
                # in the desired direction. Do not accumulate stale evidence.
                consecutive_confirmations = 0

            if consecutive_confirmations >= self._cfg.min_confirmation_ticks:
                logger.info(
                    "Confirmed reversal for {} after {:.2f}s ({} ticks): "
                    "extreme={:.5f} entry={:.5f}",
                    signal.pair,
                    elapsed,
                    state.count,
                    extreme_price,
                    tick.mid,
                )
                return self._finalize(
                    signal, tick, start_time, state.count,
                    DecisionReason.CONFIRMED_REVERSAL,
                )

        if last_tick is None:
            raise RuntimeError("Tick stream produced no data before ending")

        return self._finalize(
            signal,
            last_tick,
            start_time,
            state.count,
            DecisionReason.INSUFFICIENT_DATA,
        )

    @staticmethod
    def _finalize(
        signal: Signal,
        tick: Tick,
        start_time: float,
        ticks_observed: int,
        reason: DecisionReason,
    ) -> TradeDecision:
        now = time.time()
        return TradeDecision(
            signal=signal,
            entry_price=tick.mid,
            entry_time=now,
            wait_duration_seconds=max(0.0, now - start_time),
            reason=reason,
            ticks_observed=ticks_observed,
        )
