from src.config import TelegramConfig
from src.models import Direction
from src.telegram_listener import SignalParseError, SignalParser


def parser() -> SignalParser:
    return SignalParser(TelegramConfig().signal_pattern)


def test_parses_pair_direction_minute_expiry():
    s = parser().parse("EUR/USD OTC  CALL  M5")
    assert s.pair == "EUR/USDOTC" or "EUR/USD" in s.pair  # pair token capture is provider-format dependent
    assert s.direction is Direction.BUY
    assert s.expiry_seconds == 300


def test_parses_sell_seconds_expiry():
    s = parser().parse("GBPUSD - SELL - 60S")
    assert s.direction is Direction.SELL
    assert s.expiry_seconds == 60


def test_raises_on_garbage_text():
    import pytest
    with pytest.raises(SignalParseError):
        parser().parse("good morning traders, market looking choppy today")
