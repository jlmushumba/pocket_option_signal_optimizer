"""No-op broker: logs what it would have done. Default executor.

Use this for development, backtesting the optimizer's timing logic, and CI
— it never touches a real account or places a real trade.
"""
from __future__ import annotations

import uuid

from loguru import logger

from src.broker.base import BrokerExecutor
from src.models import ExecutionResult, TradeDecision


class MockExecutor(BrokerExecutor):
    def __init__(self) -> None:
        self._connected = False

    async def connect(self) -> None:
        self._connected = True
        logger.info("MockExecutor connected (no real broker session opened)")

    async def close(self) -> None:
        self._connected = False

    async def execute_trade(self, decision: TradeDecision, amount: float) -> ExecutionResult:
        if not self._connected:
            raise RuntimeError("MockExecutor.execute_trade called before connect()")
        order_id = f"mock-{uuid.uuid4().hex[:10]}"
        logger.info(
            "[MOCK TRADE] {} {} amount={} entry={:.5f} reason={} order_id={}",
            decision.signal.pair, decision.signal.direction.value, amount,
            decision.entry_price, decision.reason.value, order_id,
        )
        return ExecutionResult(decision=decision, success=True, broker_order_id=order_id)
