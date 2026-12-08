import asyncio
import os
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Check if playwright is available. mite_playwright itself raises
# ModuleNotFoundError at import time when playwright isn't installed, so
# that import is the availability check.
try:
    import mite_playwright as mp
    from mite_playwright import (
        PlaywrightWrapper,
        collect_metrics,
        expect,
        mite_playwright,
        unwrap,
    )
    PLAYWRIGHT_AVAILABLE = True
except ModuleNotFoundError:
    PLAYWRIGHT_AVAILABLE = False

pytestmark = pytest.mark.skipif(
    not PLAYWRIGHT_AVAILABLE,
    reason="Playwright not installed - run 'pip install playwright && playwright install'"
)


@pytest.mark.asyncio
async def test_mite_playwright_decorator():
    """Test decorator starts and stops playwright"""

    @mite_playwright
    async def dummy_journey(ctx, playwright):
        assert playwright is not None
        return "success"

    with patch("mite_playwright.async_playwright") as mock_pw:
        mock_playwright_instance = AsyncMock()
        mock_pw.return_value.start = AsyncMock(return_value=mock_playwright_instance)

        # Don't need MockContext - just pass None
        result = await dummy_journey(None)

        assert result == "success"
        mock_pw.return_value.start.assert_called_once()
        mock_playwright_instance.stop.assert_called_once()


# Fakes shaped like Playwright's async API: locator chains are synchronous,
# actions are coroutines, and ``expect_*`` returns an async context manager.


class FakeLocator:
    def __init__(self, name="root", fail=False):
        self.name = name
        self.fail = fail
        self.clicked = 0

    def get_by_role(self, role, name=None):
        return FakeLocator(f"{role}:{name}", self.fail)

    def locator(self, selector):
        return FakeLocator(selector, self.fail)

    async def click(self):
        if self.fail:
            raise RuntimeError("click failed")
        self.clicked += 1

    def filter(self, has=None):
        assert has is None or isinstance(has, FakeLocator)
        return self


class FakeEventInfo:
    def __init__(self, value):
        self._value = value

    @property
    def value(self):
        async def get():
            return self._value

        return get()


class FakeEventManager:
    def __init__(self, value):
        self.info = FakeEventInfo(value)
        self.exited = None

    async def __aenter__(self):
        return self.info

    async def __aexit__(self, exc_type, exc, tb):
        self.exited = exc_type


class FakePage:
    def __init__(self, fail=False):
        self.fail = fail
        self.handlers = {}
        self.popup = None

    def locator(self, selector):
        return FakeLocator(selector, self.fail)

    def get_by_role(self, role, name=None):
        return FakeLocator(f"{role}:{name}", self.fail)

    def frame_locator(self, selector):
        return FakeLocator(selector, self.fail)

    def on(self, event, handler):
        self.handlers[event] = handler

    def expect_popup(self):
        self.popup = FakePage()
        self.manager = FakeEventManager(self.popup)
        return self.manager

    async def goto(self, url):
        if self.fail:
            raise RuntimeError("goto failed")
        return FakeResponse(url)

    def sync_boom(self):
        raise ValueError("sync boom")


class FakeResponse:
    def __init__(self, url):
        self.url = url
        self.status = 200
        self.request = None
        self.headers = {}
        self.frame = None


@pytest.fixture
def ctx():
    context = MagicMock()
    context.config = {}  # a real dict, so the default paint timeout applies
    return context


def errors(ctx):
    return [c for c in ctx.send.call_args_list if c.args[0] == "playwright_error"]


async def test_sync_methods_stay_sync_and_chain(ctx):
    page = FakePage()
    wrapped = PlaywrightWrapper(page, ctx)

    locator = wrapped.get_by_role("link", name="x")  # no await
    assert isinstance(locator, PlaywrightWrapper)
    chained = locator.locator("a").filter(has=wrapped.locator("b"))
    await chained.click()
    assert unwrap(chained).clicked == 1
    assert wrapped.frame_locator("iframe").locator("p") is not None
    assert wrapped.on("request", print) is None
    assert page.handlers["request"] is print  # callback is not wrapped


async def test_async_method_collects_metrics_and_wraps_result(ctx):
    wrapped = PlaywrightWrapper(FakePage(), ctx)

    response = await wrapped.goto("http://x.test/")

    assert isinstance(response, PlaywrightWrapper)
    sent = list(ctx.send.call_args_list)
    assert sent[0].args[0] == "playwright_page_load_metrics"
    assert sent[0].kwargs["url"] == "http://x.test/"
    assert sent[0].kwargs["status"] == 200


async def test_popup_context_manager_passes_through(ctx):
    page = FakePage()
    wrapped = PlaywrightWrapper(page, ctx)

    async with wrapped.expect_popup() as info:
        pass
    popup = await info.value

    assert isinstance(popup, PlaywrightWrapper)
    assert unwrap(popup) is page.popup
    # the real context manager saw a clean exit
    assert page.manager.exited is None
    assert errors(ctx) == []


async def test_context_manager_body_error_reaches_aexit(ctx):
    page = FakePage()
    wrapped = PlaywrightWrapper(page, ctx)
    with pytest.raises(KeyError):
        async with wrapped.expect_popup():
            raise KeyError("x")
    assert page.manager.exited is KeyError


async def test_errors_are_reported_on_sync_and_async_paths(ctx):
    wrapped = PlaywrightWrapper(FakePage(fail=True), ctx)

    with pytest.raises(ValueError, match="sync boom"):
        wrapped.sync_boom()
    with pytest.raises(RuntimeError, match="goto failed"):
        await wrapped.goto("http://x.test/")
    with pytest.raises(RuntimeError, match="click failed"):
        await wrapped.locator("a").click()

    assert [(c.kwargs["method"], c.kwargs["error"]) for c in errors(ctx)] == [
        ("sync_boom", "sync boom"),
        ("goto", "goto failed"),
        ("click", "click failed"),
    ]


async def test_wrapped_methods_accept_wrapped_arguments(ctx):
    wrapped = PlaywrightWrapper(FakePage(), ctx)
    # FakeLocator.filter asserts it receives the real object
    wrapped.locator("a").filter(has=wrapped.locator("b"))


async def test_callable_instances_are_handled_either_way(ctx):
    """Why call-then-inspect: iscoroutinefunction misses callable objects."""
    import inspect

    class AsyncCallable:
        async def __call__(self):
            return 7

    holder = type("Holder", (), {})()
    holder.action = AsyncCallable()
    assert not inspect.iscoroutinefunction(holder.action)
    assert await PlaywrightWrapper(holder, ctx).action() == 7


async def test_expect_unwraps_before_delegating():
    with patch.object(mp, "_playwright_expect") as real:
        locator = FakeLocator()
        expect(PlaywrightWrapper(locator, MagicMock()), "msg")
        real.assert_called_once_with(locator, message="msg")


def _page_with_evaluate(*results):
    page = MagicMock()
    page.evaluate = AsyncMock(side_effect=list(results))
    page.wait_for_timeout = AsyncMock()
    return page


def _response_on(page):
    response = FakeResponse("http://x.test/")
    response.frame = MagicMock(page=page)
    return response


PAINTED = {"first_paint": 0.1, "first_contentful_paint": 0.2}


async def test_painted_page_adds_no_wait(ctx):
    page = _page_with_evaluate(PAINTED)
    start = time.monotonic()

    await collect_metrics(_response_on(page), ctx)

    assert time.monotonic() - start < 0.2
    page.wait_for_timeout.assert_not_called()
    assert page.evaluate.await_count == 1
    assert ctx.send.call_args.args[0] == "playwright_paint_metrics"
    assert ctx.send.call_args.kwargs == PAINTED


async def test_paint_entries_appearing_late_are_polled_for(ctx):
    page = _page_with_evaluate({}, {}, PAINTED)

    await collect_metrics(_response_on(page), ctx)

    assert page.evaluate.await_count == 3
    page.wait_for_timeout.assert_not_called()
    assert ctx.send.call_args.kwargs == PAINTED


async def test_paint_wait_is_bounded_by_configured_timeout(ctx):
    ctx.config = {"playwright_paint_timeout": "0.15"}
    page = MagicMock()
    page.evaluate = AsyncMock(return_value={"page_weight": 1})

    start = time.monotonic()
    await collect_metrics(_response_on(page), ctx)
    elapsed = time.monotonic() - start

    # bounded by the setting (0.15 s), so well under the 0.5 s default
    assert 0.14 <= elapsed < 0.4
    # data without paint entries is still reported after the timeout
    assert ctx.send.call_args.kwargs == {"page_weight": 1}


async def test_zero_paint_timeout_checks_once(ctx):
    ctx.config = {"playwright_paint_timeout": 0}
    page = _page_with_evaluate({})

    start = time.monotonic()
    await collect_metrics(_response_on(page), ctx)

    assert time.monotonic() - start < 0.2
    assert page.evaluate.await_count == 1


async def test_fp_then_fcp_keeps_polling_and_retains_fp(ctx):
    page = _page_with_evaluate(
        {"first_paint": 0.1, "page_weight": 1},
        {"first_paint": 0.1, "page_weight": 1},
        {"first_contentful_paint": 0.3, "page_weight": 2},
    )

    await collect_metrics(_response_on(page), ctx)

    assert page.evaluate.await_count == 3
    assert ctx.send.call_args.kwargs == {
        "first_paint": 0.1,
        "first_contentful_paint": 0.3,
        "page_weight": 2,
    }


async def test_fp_without_fcp_is_reported_after_timeout(ctx):
    ctx.config = {"playwright_paint_timeout": 0.1}
    page = MagicMock()
    page.evaluate = AsyncMock(return_value={"first_paint": 0.1})

    await collect_metrics(_response_on(page), ctx)

    assert ctx.send.call_args.kwargs == {"first_paint": 0.1}


@pytest.mark.parametrize("bad", ["inf", "nan", float("inf"), float("nan"), "-inf"])
async def test_non_finite_paint_timeout_falls_back_to_default(ctx, bad, caplog):
    ctx.config = {"playwright_paint_timeout": bad}
    assert mp._paint_timeout(ctx) == mp.DEFAULT_PAINT_TIMEOUT
    assert "playwright_paint_timeout" in caplog.text


async def test_invalid_paint_timeout_falls_back_to_default(ctx):
    ctx.config = {"playwright_paint_timeout": "soon"}
    assert mp._paint_timeout(ctx) == mp.DEFAULT_PAINT_TIMEOUT
    ctx.config = {}
    assert mp._paint_timeout(ctx) == mp.DEFAULT_PAINT_TIMEOUT
    ctx.config = {"playwright_paint_timeout": "2"}
    assert mp._paint_timeout(ctx) == 2.0


@pytest.mark.playwright
@pytest.mark.skipif(
    os.environ.get("MITE_TEST_PLAYWRIGHT") != "1",
    reason="opt-in: MITE_TEST_PLAYWRIGHT=1 (needs `playwright install chromium`)",
)
async def test_real_browser_codegen_style_journey(httpserver):
    """Runs codegen-shaped code unchanged; launch errors fail the test."""
    httpserver.expect_request("/").respond_with_data(
        "<html><body><a href='/two' target='_blank'>Two</a></body></html>",
        content_type="text/html",
    )
    httpserver.expect_request("/two").respond_with_data(
        "<html><body><h1>Second</h1></body></html>", content_type="text/html"
    )
    ctx = MagicMock()
    ctx.config = {"playwright_paint_timeout": 1}

    @mite_playwright
    async def journey(ctx, playwright):
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        await page.goto(httpserver.url_for("/"))
        async with page.expect_popup() as popup_info:
            await page.get_by_role("link", name="Two").click()
        popup = await popup_info.value
        await expect(popup.locator("h1")).to_have_text("Second")
        await browser.close()

    await journey(ctx)

    assert errors(ctx) == []
    assert any(
        c.args[0] == "playwright_page_load_metrics"
        for c in ctx.send.call_args_list
    )
