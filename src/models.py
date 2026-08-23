"""Typed data structures shared across the pipeline.

Keeping these as plain dataclasses (no ORM, no framework coupling) makes
every stage of the pipeline independently unit-testable.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum


class Direction(str, Enum):
    BUY = "BUY"   # CALL
    SELL = "SELL"  # PUT

    @classmethod
    def from_raw(cls, raw: str) -> "Direction":
        raw = raw.strip().upper()
        if raw in ("BUY", "CALL", "UP", "GREEN"):
            return cls.BUY
        if raw in ("SELL", "PUT", "DOWN", "RED"):
            return cls.SELL
        raise ValueError(f"Unrecognized direction token: {raw!r}")


@dataclass(frozen=True)
class Signal:
    """A parsed trade signal, ready for execution planning."""
    pair: str
    direction: Direction
    expiry_seconds: int
    raw_text: str
    received_at: float = field(default_factory=time.time)

    def seconds_remaining(self, now: float | None = None) -> float:
        now = now if now is not None else time.time()
        elapsed = now - self.received_at
        return max(0.0, self.expiry_seconds - elapsed)


@dataclass(frozen=True)
class Tick:
    """A single price observation for a pair."""
    pair: str
    bid: float
    ask: float
    timestamp: float = field(default_factory=time.time)

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0


class DecisionReason(str, Enum):
    CONFIRMED_REVERSAL = "confirmed_reversal"      # micro-structure condition satisfied
    TIMEOUT_FALLBACK = "timeout_fallback"           # max wait reached, entered at market
    EXPIRY_SAFETY_FALLBACK = "expiry_safety_fallback"  # ran out of runway before expiry
    INSUFFICIENT_DATA = "insufficient_data"         # feed didn't produce enough ticks


@dataclass(frozen=True)
class TradeDecision:
    """Output of the entry optimizer: what to trade, at what price, and why."""
    signal: Signal
    entry_price: float
    entry_time: float
    wait_duration_seconds: float
    reason: DecisionReason
    ticks_observed: int


@dataclass(frozen=True)
class ExecutionResult:
    """Outcome of handing a TradeDecision to a broker executor."""
    decision: TradeDecision
    success: bool
    broker_order_id: str | None = None
    error: str | None = None
