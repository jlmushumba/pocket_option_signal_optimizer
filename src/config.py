"""Centralized, typed configuration loaded from environment variables.

All runtime knobs live here so the rest of the codebase never touches
`os.environ` directly. Copy `.env.example` to `.env` and fill it in.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root if present. Explicit path avoids surprises
# when the process is launched from a different working directory.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_PROJECT_ROOT / ".env")


def _get_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _get_float(name: str, default: float) -> float:
    val = os.getenv(name)
    return float(val) if val not in (None, "") else default


def _get_int(name: str, default: int) -> int:
    val = os.getenv(name)
    return int(val) if val not in (None, "") else default


@dataclass(frozen=True)
class TelegramConfig:
    api_id: int = field(default_factory=lambda: _get_int("TELEGRAM_API_ID", 0))
    api_hash: str = field(default_factory=lambda: os.getenv("TELEGRAM_API_HASH", ""))
    session_name: str = field(default_factory=lambda: os.getenv("TELEGRAM_SESSION_NAME", "signal_optimizer"))
    chat_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", ""))
    # Regex pattern used to parse raw signal text into (pair, direction, expiry).
    # See telegram_listener.py::SignalParser for the default pattern this maps to.
    signal_pattern: str = field(
        default_factory=lambda: os.getenv(
            "SIGNAL_REGEX",
            r"(?P<pair>[A-Z]{3,6}(?:/[A-Z]{3,6})?(?:-OTC|_OTC)?)\s*"
            r"(?:.*?)(?P<direction>BUY|SELL|CALL|PUT)\b"
            r"(?:.*?)(?:M(?P<expiry_min>\d+)|(?P<expiry_sec>\d+)\s*S(?:EC)?)",
        )
    )


@dataclass(frozen=True)
class PriceFeedConfig:
    use_mock: bool = field(default_factory=lambda: _get_bool("USE_MOCK_PRICE_FEED", True))
    ws_url: str = field(default_factory=lambda: os.getenv("PRICE_FEED_WS_URL", ""))
    ws_auth_token: str = field(default_factory=lambda: os.getenv("PRICE_FEED_WS_AUTH_TOKEN", ""))
    reconnect_delay_sec: float = field(default_factory=lambda: _get_float("FEED_RECONNECT_DELAY_SEC", 2.0))


@dataclass(frozen=True)
class OptimizerConfig:
    # Hard ceiling on how long we'll wait for a favorable micro-structure entry.
    # Must always be comfortably shorter than the signal's expiry.
    max_wait_seconds: float = field(default_factory=lambda: _get_float("MAX_WAIT_SECONDS", 5.0))
    # Minimum number of consecutive confirming ticks before we trust a reversal.
    min_confirmation_ticks: int = field(default_factory=lambda: _get_int("MIN_CONFIRMATION_TICKS", 2))
    # Ticks smaller than this (in pipettes) are treated as noise, not signal.
    noise_threshold_pipettes: float = field(default_factory=lambda: _get_float("NOISE_THRESHOLD_PIPETTES", 1.0))
    # Rolling window (in ticks) used to establish the local extreme.
    lookback_ticks: int = field(default_factory=lambda: _get_int("OPTIMIZER_LOOKBACK_TICKS", 20))
    # Minimum ticks required before the optimizer is allowed to make a decision.
    min_ticks_required: int = field(default_factory=lambda: _get_int("OPTIMIZER_MIN_TICKS", 5))
    # Safety margin subtracted from expiry so we never execute too close to candle close.
    min_seconds_before_expiry: float = field(default_factory=lambda: _get_float("MIN_SECONDS_BEFORE_EXPIRY", 3.0))


@dataclass(frozen=True)
class BrokerConfig:
    use_mock: bool = field(default_factory=lambda: _get_bool("USE_MOCK_EXECUTOR", True))
    email: str = field(default_factory=lambda: os.getenv("POCKET_OPTION_EMAIL", ""))
    password: str = field(default_factory=lambda: os.getenv("POCKET_OPTION_PASSWORD", ""))
    ssid: str = field(default_factory=lambda: os.getenv("POCKET_OPTION_SSID", ""))
    base_url: str = field(default_factory=lambda: os.getenv("POCKET_OPTION_BASE_URL", "https://pocketoption.com/en/cabinet"))
    trade_amount: float = field(default_factory=lambda: _get_float("TRADE_AMOUNT", 1.0))
    headless: bool = field(default_factory=lambda: _get_bool("BROWSER_HEADLESS", True))
    demo_account: bool = field(default_factory=lambda: _get_bool("USE_DEMO_ACCOUNT", True))


@dataclass(frozen=True)
class AppConfig:
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    log_dir: Path = field(default_factory=lambda: _PROJECT_ROOT / "logs")
    telegram: TelegramConfig = field(default_factory=TelegramConfig)
    price_feed: PriceFeedConfig = field(default_factory=PriceFeedConfig)
    optimizer: OptimizerConfig = field(default_factory=OptimizerConfig)
    broker: BrokerConfig = field(default_factory=BrokerConfig)


def load_config() -> AppConfig:
    """Single entry point for obtaining a validated config snapshot."""
    cfg = AppConfig()
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    return cfg
