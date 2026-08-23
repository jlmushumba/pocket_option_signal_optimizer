"""Unit tests for EntryOptimizer using scripted (non-random) tick sequences.

These tests avoid the MockPriceFeed's randomness entirely so behavior is
deterministic: we hand-construct a tick sequence representing "spike then
pullback then reversal" and assert the optimizer picks the expected entry.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from src.config import OptimizerConfig
from src.entry_optimizer import EntryOptimizer
from src.models import DecisionReason, Direction, Signal, Tick


def make_signal(direction: Direction, expiry_seconds: int = 60) -> Signal:
    return Signal(pair="EURUSD", direction=direction, expiry_seconds=expiry_seconds, raw_text="test")


async def scripted_stream(prices):
    for p in prices:
        yield Tick(pair="EURUSD", bid=p - 0.00001, ask=p + 0.00001, timestamp=time.time())


@pytest.mark.asyncio
async def test_buy_waits_for_pullback_then_confirms_reversal():
    cfg = OptimizerConfig(
        max_wait_seconds=30, min_confirmation_ticks=2, noise_threshold_pipettes=0.5,
        lookback_ticks=10, min_ticks_required=3, min_seconds_before_expiry=1,
    )
    optimizer = EntryOptimizer(cfg)
    signal = make_signal(Direction.BUY)

    # Spike up, then a pullback (new local low), then two confirming upticks.
    prices = [1.10000, 1.10010, 1.10020,  # initial spike up
              1.10015, 1.10005, 1.09995,  # pullback / new low forming
              1.10000, 1.10010]           # reversal confirmation (2 upticks)

    decision = await optimizer.optimize(signal, scripted_stream(prices))

    assert decision.reason.value == "confirmed_reversal"
    # Entry should be near the bottom of the pullback / start of reversal,
    # not at the top of the initial spike (1.10020).
    assert decision.entry_price < 1.10020


@pytest.mark.asyncio
async def test_sell_waits_for_spike_then_confirms_reversal():
    cfg = OptimizerConfig(
        max_wait_seconds=30, min_confirmation_ticks=2, noise_threshold_pipettes=0.5,
        lookback_ticks=10, min_ticks_required=3, min_seconds_before_expiry=1,
    )
    optimizer = EntryOptimizer(cfg)
    signal = make_signal(Direction.SELL)

    # Dip down, then a bounce (new local high), then two confirming downticks.
    prices = [1.10000, 1.09990, 1.09980,  # initial dip down
              1.09985, 1.09995, 1.10005,  # bounce / new high forming
              1.10000, 1.09990]           # reversal confirmation (2 downticks)

    decision = await optimizer.optimize(signal, scripted_stream(prices))

    assert decision.reason.value == "confirmed_reversal"
    assert decision.entry_price > 1.09980


@pytest.mark.asyncio
async def test_timeout_fallback_when_no_reversal_confirms():
    cfg = OptimizerConfig(
        max_wait_seconds=0.05, min_confirmation_ticks=10,  # unreachable confirmation count
        noise_threshold_pipettes=0.5, lookback_ticks=10, min_ticks_required=2,
        min_seconds_before_expiry=0.001,
    )
    optimizer = EntryOptimizer(cfg)
    signal = make_signal(Direction.BUY)

    async def slow_stream():
        import asyncio
        prices = [1.10000, 1.10001, 1.10002, 1.10003, 1.10004, 1.10005]
        for p in prices:
            yield Tick(pair="EURUSD", bid=p, ask=p, timestamp=time.time())
            await asyncio.sleep(0.02)

    decision = await optimizer.optimize(signal, slow_stream())
    assert decision.reason.value in ("timeout_fallback", "expiry_safety_fallback")


@pytest.mark.asyncio
async def test_expiry_safety_fallback_respects_min_margin():
    cfg = OptimizerConfig(
        max_wait_seconds=30, min_confirmation_ticks=10,
        noise_threshold_pipettes=0.5, lookback_ticks=10, min_ticks_required=2,
        min_seconds_before_expiry=1000,  # unreachable: always triggers safety fallback
    )
    optimizer = EntryOptimizer(cfg)
    signal = make_signal(Direction.BUY, expiry_seconds=60)

    prices = [1.10000, 1.10001, 1.10002]
    decision = await optimizer.optimize(signal, scripted_stream(prices))
    assert decision.reason.value == "expiry_safety_fallback"


@pytest.mark.asyncio
async def test_does_not_confirm_on_oscillation_without_directional_ticks():
    cfg = OptimizerConfig(
        max_wait_seconds=30, min_confirmation_ticks=3, noise_threshold_pipettes=0.5,
        lookback_ticks=10, min_ticks_required=3, min_seconds_before_expiry=1,
    )
    optimizer = EntryOptimizer(cfg)
    signal = make_signal(Direction.BUY)

    # Price gets away from the trough but oscillates instead of continuing
    # upward. A distance-from-extreme-only counter would incorrectly confirm.
    prices = [
        1.10000, 1.09990, 1.09980,
        1.09990, 1.09985, 1.09992, 1.09988,
    ]

    async def stream():
        for p in prices:
            yield Tick(pair="EURUSD", bid=p, ask=p, timestamp=time.time())
            await asyncio.sleep(0)

    decision = await optimizer.optimize(signal, stream())
    assert decision.reason is DecisionReason.INSUFFICIENT_DATA
