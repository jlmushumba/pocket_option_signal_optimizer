"""Browser-automation executor for Pocket Option's web platform.

Pocket Option does not publish an official public trading API, so this
executor drives the actual web UI with Playwright, the same way a human
trader would click "Buy"/"Sell". This means:

  - You are responsible for complying with Pocket Option's Terms of
    Service regarding automated trading before enabling this executor.
  - The CSS selectors below are placeholders (`SEL_*` constants). Web
    platforms change their DOM frequently; you must inspect the live page
    yourself (browser devtools -> right click element -> Inspect) and
    update the selectors to match what you see. Shipping fixed selectors
    for a third-party site would go stale immediately and silently place
    wrong trades, so they are deliberately left as TODOs rather than
    guessed values.
  - `demo_account=True` (the default, see .env.example) keeps every trade
    on Pocket Option's practice balance. Do not flip this to a live
    account until you've verified selector accuracy end-to-end on demo.

This class handles session/browser lifecycle, login, and the click
sequence for placing a timed trade; you fill in the selector constants and
any platform-specific login flow (email/password vs. saved session id).
"""
from __future__ import annotations

from loguru import logger
from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from src.broker.base import BrokerExecutor
from src.config import BrokerConfig
from src.models import ExecutionResult, TradeDecision

# --- TODO: update these to match Pocket Option's current DOM (see docstring) ---
SEL_EMAIL_INPUT = "input[name='email']"
SEL_PASSWORD_INPUT = "input[name='password']"
SEL_LOGIN_SUBMIT = "button[type='submit']"
SEL_PAIR_SELECTOR = "[data-test='asset-select']"
SEL_EXPIRY_SELECTOR = "[data-test='expiry-select']"
SEL_AMOUNT_INPUT = "[data-test='trade-amount-input']"
SEL_BUY_BUTTON = "[data-test='buy-button']"
SEL_SELL_BUTTON = "[data-test='sell-button']"
SEL_DEMO_TOGGLE = "[data-test='demo-toggle']"
# --------------------------------------------------------------------------------


class PlaywrightExecutor(BrokerExecutor):
    def __init__(self, cfg: BrokerConfig):
        self._cfg = cfg
        self._playwright = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None

    async def connect(self) -> None:
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=self._cfg.headless)
        self._context = await self._browser.new_context()
        self._page = await self._context.new_page()
        await self._page.goto(self._cfg.base_url)

        if self._cfg.ssid:
            # Session-token based login: set a cookie/localStorage entry as
            # required by Pocket Option's session mechanism. Inspect an
            # authenticated session in your own browser to determine the
            # exact key(s) Pocket Option expects, then set it here, e.g.:
            #   await self._context.add_cookies([{"name": "ssid", "value": self._cfg.ssid, ...}])
            logger.warning("SSID-based login is a stub — implement cookie/localStorage injection here")
        elif self._cfg.email and self._cfg.password:
            await self._page.fill(SEL_EMAIL_INPUT, self._cfg.email)
            await self._page.fill(SEL_PASSWORD_INPUT, self._cfg.password)
            await self._page.click(SEL_LOGIN_SUBMIT)
            await self._page.wait_for_load_state("networkidle")
        else:
            raise RuntimeError("No Pocket Option credentials configured (see .env.example)")

        if self._cfg.demo_account:
            await self._safe_click(SEL_DEMO_TOGGLE)

        logger.info("PlaywrightExecutor connected to Pocket Option ({})",
                     "DEMO" if self._cfg.demo_account else "LIVE")

    async def close(self) -> None:
        if self._context:
            await self._context.close()
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    async def execute_trade(self, decision: TradeDecision, amount: float) -> ExecutionResult:
        if self._page is None:
            raise RuntimeError("PlaywrightExecutor.execute_trade called before connect()")

        signal = decision.signal
        try:
            await self._select_pair(signal.pair)
            await self._select_expiry(signal.expiry_seconds)
            await self._set_amount(amount)

            button = SEL_BUY_BUTTON if signal.direction.value == "BUY" else SEL_SELL_BUTTON
            await self._page.click(button)

            logger.info(
                "[LIVE TRADE] {} {} amount={} intended_entry={:.5f} reason={}",
                signal.pair, signal.direction.value, amount, decision.entry_price, decision.reason.value,
            )
            return ExecutionResult(decision=decision, success=True)
        except Exception as exc:  # noqa: BLE001 - surface any UI-automation failure to caller
            logger.exception("Trade execution failed")
            return ExecutionResult(decision=decision, success=False, error=str(exc))

    async def _select_pair(self, pair: str) -> None:
        assert self._page is not None
        await self._page.click(SEL_PAIR_SELECTOR)
        # TODO: implement the actual search/select flow for `pair` within
        # the asset picker that opens after the click above.

    async def _select_expiry(self, expiry_seconds: int) -> None:
        assert self._page is not None
        await self._page.click(SEL_EXPIRY_SELECTOR)
        # TODO: implement selecting the expiry option matching `expiry_seconds`.

    async def _set_amount(self, amount: float) -> None:
        assert self._page is not None
        await self._page.fill(SEL_AMOUNT_INPUT, str(amount))

    async def _safe_click(self, selector: str) -> None:
        assert self._page is not None
        try:
            await self._page.click(selector, timeout=3000)
        except Exception:  # noqa: BLE001 - toggle may already be in desired state
            logger.debug("Optional click on {} skipped (not found/already set)", selector)
