"""Tests for mite_playwright.

The runtime tests drive a real Chromium against a local HTTP server and
carry the ``playwright`` marker, so the default suite can exclude them.
To run them locally::

    pip install -e '.[playwright]' pytest pytest-asyncio pytest-cov
    playwright install chromium
    pytest -m playwright test/test_mite_playwright.py

Exclude them with ``pytest -m "not playwright"``.
"""

import http.server
import threading
from unittest.mock import AsyncMock, patch

import pytest

# Check if playwright is available. mite_playwright itself raises
# ModuleNotFoundError at import time when playwright isn't installed, so
# that import is the availability check.
try:
    from mite_playwright import mite_playwright

    PLAYWRIGHT_AVAILABLE = True
except ModuleNotFoundError:
    PLAYWRIGHT_AVAILABLE = False

pytestmark = [
    pytest.mark.playwright,
    pytest.mark.skipif(
        not PLAYWRIGHT_AVAILABLE,
        reason="Playwright not installed - run 'pip install playwright && playwright install'",
    ),
]


@pytest.mark.asyncio
async def test_mite_playwright_decorator():
    """Test decorator starts and stops playwright"""

    @mite_playwright
    async def dummy_journey(ctx, playwright):
        assert playwright is not None
        return "success"

    with patch("mite_playwright.async_playwright") as mock_pw:
        mock_playwright_instance = AsyncMock()
        mock_pw.return_value.start = AsyncMock(
            return_value=mock_playwright_instance
        )

        # Don't need MockContext - just pass None
        result = await dummy_journey(None)

        assert result == "success"
        mock_pw.return_value.start.assert_called_once()
        mock_playwright_instance.stop.assert_called_once()


# --- Runtime tests against a real browser -------------------------------


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = (
            b"<html><body><button id=b>Go</button>"
            b"<a href='/x'>link</a></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _Ctx:
    def __init__(self):
        self.msgs = []

    def send(self, msg_type, **kwargs):
        self.msgs.append((msg_type, kwargs))

    def types(self):
        return [t for t, _ in self.msgs]


@pytest.fixture(scope="module")
def url():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/"
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def ctx():
    return _Ctx()


def _run_journey(ctx, body):
    """Run body(page) in a wrapped real Chromium page."""

    @mite_playwright
    async def journey(ctx, pw):
        browser = await pw.chromium.launch()
        try:
            page = await browser.new_page()
            return await body(page)
        finally:
            await browser.close()

    return journey(ctx)


def test_metric_names_are_unchanged():
    from mite_playwright import message_types as mt

    assert mt.PLAYWRIGHT_PAGE_LOAD_METRICS == "playwright_page_load_metrics"
    assert mt.PLAYWRIGHT_PAINT_METRICS == "playwright_paint_metrics"
    assert mt.PLAYWRIGHT_ERROR == "playwright_error"


@pytest.mark.asyncio
async def test_sync_locator_methods_return_wrapped_objects(url, ctx):
    from mite_playwright import PlaywrightWrapper

    async def body(page):
        await page.goto(url)
        return [
            page.locator("#b"),
            page.get_by_role("button", name="Go"),
            page.locator("#b").first,
        ]

    results = await _run_journey(ctx, body)

    assert all(isinstance(r, PlaywrightWrapper) for r in results)


@pytest.mark.asyncio
async def test_chained_get_by_role_click_works_and_emits_metrics(url, ctx):
    from mite_playwright.message_types import PLAYWRIGHT_PAGE_LOAD_METRICS

    async def body(page):
        await page.goto(url)
        await page.get_by_role("button", name="Go").click()
        await page.locator("#b").click()
        # Only the chain can navigate: get_by_role must stay sync and
        # return a wrapper whose click() is awaitable.
        async with page.expect_navigation():
            await page.get_by_role("link", name="link").click()
        return page.url

    final_url = await _run_journey(ctx, body)

    # click() returns None, so the wrapper emits no metrics for clicks by
    # design; assert the navigation effect and that nothing extra fired.
    assert final_url == url + "x"
    assert ctx.types().count(PLAYWRIGHT_PAGE_LOAD_METRICS) == 1
    assert "playwright_error" not in ctx.types()


@pytest.mark.asyncio
async def test_goto_emits_exactly_one_page_load_message(url, ctx):
    from mite_playwright.message_types import PLAYWRIGHT_PAGE_LOAD_METRICS

    async def body(page):
        await page.goto(url)
        page.locator("#b")
        await page.locator("#b").click()

    await _run_journey(ctx, body)

    assert ctx.types().count(PLAYWRIGHT_PAGE_LOAD_METRICS) == 1
    ((_, metrics),) = [
        m for m in ctx.msgs if m[0] == PLAYWRIGHT_PAGE_LOAD_METRICS
    ]
    assert metrics["status"] == 200
    assert metrics["url"] == url


@pytest.mark.asyncio
async def test_async_method_error_emits_playwright_error(url, ctx):
    async def body(page):
        await page.goto(url)
        with pytest.raises(Exception):
            await page.locator("#missing").click(timeout=200)

    await _run_journey(ctx, body)

    errors = [kw for t, kw in ctx.msgs if t == "playwright_error"]
    assert len(errors) == 1
    assert errors[0]["method"] == "click"
    assert errors[0]["error"]


@pytest.mark.asyncio
async def test_sync_method_error_emits_playwright_error(url, ctx):
    async def body(page):
        with pytest.raises(TypeError):
            page.locator()  # missing required selector

    await _run_journey(ctx, body)

    errors = [kw for t, kw in ctx.msgs if t == "playwright_error"]
    assert len(errors) == 1
    assert errors[0]["method"] == "locator"


@pytest.mark.asyncio
async def test_sync_locator_then_click_regression_from_phase0_spike(url, ctx):
    async def body(page):
        await page.goto(url)
        locator = page.locator("#b")
        await locator.click()
        return await page.get_by_role("button", name="Go").is_visible()

    assert await _run_journey(ctx, body) is True


@pytest.mark.asyncio
async def test_page_from_context_pages_is_wrapped_and_emits_once(url, ctx):
    from mite_playwright import PlaywrightWrapper
    from mite_playwright.message_types import (
        PLAYWRIGHT_PAGE_LOAD_METRICS,
        PLAYWRIGHT_PAINT_METRICS,
    )

    async def body(page):
        first = page.context.pages[0]
        assert isinstance(first, PlaywrightWrapper)
        await first.goto(url)
        return first

    await _run_journey(ctx, body)

    assert ctx.types().count(PLAYWRIGHT_PAGE_LOAD_METRICS) == 1
    assert ctx.types().count(PLAYWRIGHT_PAINT_METRICS) == 1


@pytest.mark.asyncio
async def test_locator_all_returns_wrapped_items(url, ctx):
    from mite_playwright import PlaywrightWrapper

    async def body(page):
        await page.goto(url)
        items = await page.locator("body > *").all()
        assert await items[0].is_visible() is True
        return items

    items = await _run_journey(ctx, body)

    assert len(items) == 2
    assert all(isinstance(i, PlaywrightWrapper) for i in items)


@pytest.mark.asyncio
async def test_expect_response_context_manager_wraps_value(url, ctx):
    from mite_playwright import PlaywrightWrapper
    from mite_playwright.message_types import PLAYWRIGHT_PAGE_LOAD_METRICS

    async def body(page):
        await page.goto(url)
        async with page.expect_response("**/x") as info:
            await page.get_by_role("link", name="link").click()
        response = await info.value
        assert isinstance(response, PlaywrightWrapper)
        assert response.url == url + "x"
        assert response.status == 200
        return response

    await _run_journey(ctx, body)

    # Only the goto() reports; entering/awaiting the event adds nothing
    assert ctx.types().count(PLAYWRIGHT_PAGE_LOAD_METRICS) == 1
    assert "playwright_error" not in ctx.types()


@pytest.mark.asyncio
async def test_expect_navigation_context_manager_works(url, ctx):
    from mite_playwright import PlaywrightWrapper

    async def body(page):
        await page.goto(url)
        async with page.expect_navigation() as info:
            await page.get_by_role("link", name="link").click()
        response = await info.value
        assert isinstance(response, PlaywrightWrapper)
        return page.url

    assert await _run_journey(ctx, body) == url + "x"
    assert "playwright_error" not in ctx.types()


@pytest.mark.asyncio
async def test_expect_accepts_wrapped_page_and_locator(url, ctx):
    from mite_playwright import expect

    async def body(page):
        await page.goto(url)
        await expect(page.get_by_role("button", name="Go")).to_be_visible()
        await expect(page.locator("#b")).to_have_count(1)
        await expect(page).to_have_url(url)

    await _run_journey(ctx, body)

    assert "playwright_error" not in ctx.types()


@pytest.mark.asyncio
async def test_goto_waits_for_paint_metrics_without_a_fixed_sleep(url, ctx):
    import time

    from mite_playwright.message_types import PLAYWRIGHT_PAINT_METRICS

    async def body(page):
        await page.goto(url)  # starts the browser process; not timed
        start = time.monotonic()
        await page.goto(url)
        return time.monotonic() - start

    elapsed = await _run_journey(ctx, body)

    # A local page paints within milliseconds; the old code always slept
    # 500 ms after each navigation
    assert elapsed < 0.4
    paint = [kw for t, kw in ctx.msgs if t == PLAYWRIGHT_PAINT_METRICS]
    assert len(paint) == 2
    for metrics in paint:
        assert metrics["first_contentful_paint"] > 0
        # NaN would fail both comparisons
        assert metrics["js_onload_time"] >= 0
        assert metrics["time_to_interactive"] >= 0
