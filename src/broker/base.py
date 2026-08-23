"""Abstract broker execution interface.

Keeping trade placement behind this interface means the optimizer and
orchestrator never know or care *how* a trade actually gets placed — swap
`MockExecutor` for `PlaywrightExecutor` (or your own implementation) with
a one-line config change.
"""
from __future__ import annotations

import abc

from src.models import ExecutionResult, TradeDecision


class BrokerExecutor(abc.ABC):
    async def __aenter__(self) -> "BrokerExecutor":
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    @abc.abstractmethod
    async def connect(self) -> None:
        """Establish/authenticate the session. Called once before trading."""
        raise NotImplementedError

    @abc.abstractmethod
    async def close(self) -> None:
        """Tear down the session cleanly."""
        raise NotImplementedError

    @abc.abstractmethod
    async def execute_trade(self, decision: TradeDecision, amount: float) -> ExecutionResult:
        """Place the trade described by `decision` and report the outcome."""
        raise NotImplementedError
