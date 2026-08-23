from src.broker.base import BrokerExecutor
from src.broker.mock_executor import MockExecutor

__all__ = ["BrokerExecutor", "MockExecutor", "PlaywrightExecutor"]


def __getattr__(name: str):
    # Lazily import PlaywrightExecutor so `import src.broker` (and thus
    # anything that just needs MockExecutor/tests) doesn't require the
    # `playwright` package — and its browser binaries — to be installed.
    if name == "PlaywrightExecutor":
        from src.broker.playwright_executor import PlaywrightExecutor
        return PlaywrightExecutor
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
