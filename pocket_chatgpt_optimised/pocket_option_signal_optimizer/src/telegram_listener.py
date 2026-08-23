"""Listens to a Telegram chat/channel for trade signals and parses them.

Uses Telethon as a *user* client (not a bot token) since most signal
channels are broadcast-only and a bot account often cannot read history
or, in some cases, cannot join at all without being added by an admin.
Swap in `telegram.ext` (python-telegram-bot) instead if your source is a
bot-friendly channel.
"""
from __future__ import annotations

import re
from typing import AsyncIterator, Callable, Optional
import asyncio

from loguru import logger
from telethon import TelegramClient, events

from src.config import TelegramConfig
from src.models import Direction, Signal


class SignalParseError(ValueError):
    """Raised when a Telegram message doesn't match the expected signal format."""


class SignalParser:
    """Turns raw signal text into a structured `Signal`.

    The default regex (see config.py) handles common formats like:
        "EUR/USD OTC  CALL  M5"
        "GBPUSD - SELL - 60S"
        "BUY AUDCAD-OTC expiry 5m"

    If your signal provider uses a different template, override
    `signal_pattern` in the environment (SIGNAL_REGEX) rather than editing
    this class.
    """

    def __init__(self, pattern: str):
        self._regex = re.compile(pattern, re.IGNORECASE)

    def parse(self, raw_text: str) -> Signal:
        match = self._regex.search(raw_text)
        if not match:
            raise SignalParseError(f"No signal pattern matched in message: {raw_text!r}")

        groups = match.groupdict()
        pair = groups.get("pair")
        direction_raw = groups.get("direction")
        if not pair or not direction_raw:
            raise SignalParseError(f"Missing pair/direction in message: {raw_text!r}")

        if groups.get("expiry_min"):
            expiry_seconds = int(groups["expiry_min"]) * 60
        elif groups.get("expiry_sec"):
            expiry_seconds = int(groups["expiry_sec"])
        else:
            raise SignalParseError(f"Missing expiry in message: {raw_text!r}")

        return Signal(
            pair=pair.upper().replace(" ", ""),
            direction=Direction.from_raw(direction_raw),
            expiry_seconds=expiry_seconds,
            raw_text=raw_text,
        )


class TelegramSignalListener:
    """Async context-manager wrapper around a Telethon client filtered to one chat."""

    def __init__(self, cfg: TelegramConfig, parser: Optional[SignalParser] = None):
        if not cfg.api_id or not cfg.api_hash:
            raise ValueError("TELEGRAM_API_ID and TELEGRAM_API_HASH must be set (see .env.example)")
        self._cfg = cfg
        self._parser = parser or SignalParser(cfg.signal_pattern)
        self._client = TelegramClient(cfg.session_name, cfg.api_id, cfg.api_hash)

    async def __aenter__(self) -> "TelegramSignalListener":
        await self._client.start()
        logger.info("Telegram client connected as {}", await self._client.get_me())
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self._client.disconnect()

    async def signals(self) -> AsyncIterator[Signal]:
        """Yields parsed `Signal` objects forever as messages arrive.

        Malformed messages are logged and skipped rather than raising, so a
        single off-format message in a busy channel never kills the bot.
        """
        if not self._cfg.chat_id:
            raise ValueError("TELEGRAM_CHAT_ID must be set (see .env.example)")

        queue: asyncio.Queue[Signal] = asyncio.Queue()

        @self._client.on(events.NewMessage(chats=self._cfg.chat_id))
        async def _handler(event) -> None:  # noqa: ANN001 - telethon event type
            text = event.raw_text or ""
            try:
                signal = self._parser.parse(text)
            except SignalParseError as exc:
                logger.debug("Ignoring non-signal message: {}", exc)
                return

            logger.info(
                "Parsed signal: {} {} expiry={}s",
                signal.pair,
                signal.direction.value,
                signal.expiry_seconds,
            )
            await queue.put(signal)

        while True:
            yield await queue.get()

    async def run_forever(self) -> None:
        """Blocks until disconnected. Useful when signals() is consumed elsewhere via callback."""
        await self._client.run_until_disconnected()


def build_parser_from_env(pattern: str) -> Callable[[str], Signal]:
    """Convenience factory for scripts/tests that just need a parse function."""
    parser = SignalParser(pattern)
    return parser.parse
