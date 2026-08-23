"""Micro-structure entry optimizer.

Strategy
--------
On a BUY signal we expect the market to trend up. Entering the instant the
signal arrives risks buying into a random upward micro-spike right before a
pullback. So we:

  1. Buffer live ticks for the pair.
  2. Track the running local minimum ("trough") over a rolling lookback
     window.
  3. Once price has pulled back to a new (or near) local low and then
     prints `min_confirmation_ticks` consecutive upward ticks that clear a
     noise threshold, we treat that as a confirmed micro-reversal and enter
     immediately — i.e. we buy right as the bounce begins, near the bottom
     of the pullback rather than the top of the preceding spike.

SELL signals use the mirror image: wait for a local maximum ("peak") and a
confirmed downward reversal off it.

Two safety valves prevent "waiting forever":
  - `max_wait_seconds`: hard ceiling on optimization time.
  - `min_seconds_before_expiry`: we never let optimization eat into the
    final seconds before the candle closes; if we're about to breach that
    margin, we enter immediately at the best price seen so far.

This is a heuristic noise filter, not a predictive model — it cannot turn a
losing signal into a winning one. It only reduces the chance of entering at
the statistically worst instant of a genuine move.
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

    def extreme_price(self, direction: Direction) -> float:
        """Local minimum (for BUY) or maximum (for SELL) of mid prices in the window."""
        mids = [t.mid for t in self.ticks]
        return min(mids) if direction is Direction.BUY else max(mids)


class EntryOptimizer:
    """Consumes a tick stream for the signaled pair and produces one TradeDecision."""

    def __init__(self, cfg: OptimizerConfig):
        self._cfg = cfg

    async def optimize(self, signal: Signal, tick_stream: AsyncIterator[Tick]) -> TradeDecision:
        state = _RollingState(ticks=deque(), lookback=self._cfg.lookback_ticks)
        noise_threshold = self._cfg.noise_threshold_pipettes / 100_000.0

        start_time = time.time()
        consecutive_confirmations = 0
        last_extreme = None  # type: Optional[float]
        last_tick: Optional[Tick] = None

        async for tick in tick_stream:
            now = time.time()
            elapsed = now - start_time
            remaining_to_expiry = signal.seconds_remaining(now)
            state.add(tick)
            last_tick = tick

            # --- Safety valve: don't eat into the trade's execution window ---
            if remaining_to_expiry <= self._cfg.min_seconds_before_expiry:
                return self._finalize(signal, tick, start_time, state.count, DecisionReason.EXPIRY_SAFETY_FALLBACK)

            # --- Safety valve: hard cap on optimization time ---
            if elapsed >= self._cfg.max_wait_seconds:
                return self._finalize(signal, tick, start_time, state.count, DecisionReason.TIMEOUT_FALLBACK)

            if state.count < self._cfg.min_ticks_required:
                continue

            current_extreme = state.extreme_price(signal.direction)

            if last_extreme is None:
                last_extreme = current_extreme

            # New extreme reached -> reset confirmation counter; we're still
            # inside the spike/dip, waiting for it to finish.
            if (signal.direction is Direction.BUY and current_extreme < last_extreme) or (
                signal.direction is Direction.SELL and current_extreme > last_extreme
            ):
                last_extreme = current_extreme
                consecutive_confirmations = 0
                continue

            # Price is off the current extreme — check whether this tick
            # confirms a reversal (moves away from the extreme by more than
            # noise) in our favorable direction.
            distance_from_extreme = tick.mid - current_extreme
            moved_favorably = (
                distance_from_extreme > noise_threshold if signal.direction is Direction.BUY
                else -distance_from_extreme > noise_threshold
            )

            if moved_favorably:
                consecutive_confirmations += 1
            else:
                consecutive_confirmations = 0

            if consecutive_confirmations >= self._cfg.min_confirmation_ticks:
                logger.info(
                    "Confirmed micro-reversal for {} after {:.2f}s ({} ticks): entry={:.5f}",
                    signal.pair, elapsed, state.count, tick.mid,
                )
                return self._finalize(signal, tick, start_time, state.count, DecisionReason.CONFIRMED_REVERSAL)

        # Stream ended without ever yielding a tick (feed died immediately).
        if last_tick is None:
            raise RuntimeError("Tick stream produced no data before ending")
        return self._finalize(signal, last_tick, start_time, state.count, DecisionReason.INSUFFICIENT_DATA)

    @staticmethod
    def _finalize(signal: Signal, tick: Tick, start_time: float, ticks_observed: int,
                   reason: DecisionReason) -> TradeDecision:
        now = time.time()
        return TradeDecision(
            signal=signal,
            entry_price=tick.mid,
            entry_time=now,
            wait_duration_seconds=now - start_time,
            reason=reason,
            ticks_observed=ticks_observed,
        )
