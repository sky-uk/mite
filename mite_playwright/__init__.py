"""
Mite Playwright - Simple async wrapper with automatic navigation metrics
"""

import inspect
import logging
from functools import wraps

from playwright.async_api import async_playwright
from playwright.async_api import expect as _playwright_expect

from .message_types import (
    PLAYWRIGHT_ERROR,
    PLAYWRIGHT_PAGE_LOAD_METRICS,
    PLAYWRIGHT_PAINT_METRICS,
)

logger = logging.getLogger(__name__)

# The longest a navigation waits for paint metrics. A page that never paints
# content, such as a blank or redirecting one, costs this much.
PAINT_METRICS_MAX_WAIT_MS = 500


class PlaywrightWrapper:
    """Simple wrapper for Playwright objects"""

    def __init__(self, wrapped_obj, context):
        self._wrapped = wrapped_obj
        self._context = context

    def __getattr__(self, name):
        """Intercept all attribute access"""
        attr = getattr(self._wrapped, name)

        if callable(attr):
            return self._wrap_method(attr)
        if inspect.isawaitable(attr):
            # expect_* event info exposes its result as an awaitable
            # property, so ``await info.value`` must yield a wrapped object
            return self._wrap_awaitable(attr)
        return self._wrap_result(attr)

    # Special methods are looked up on the type, so __getattr__ never sees
    # them and ``async with page.expect_download()`` needs explicit hooks.
    async def __aenter__(self):
        entered = await self._wrapped.__aenter__()
        return self._wrap_result(entered)

    async def __aexit__(self, exc_type, exc, tb):
        return await self._wrapped.__aexit__(exc_type, exc, tb)

    async def _wrap_awaitable(self, awaitable):
        return self._wrap_result(await awaitable)

    def _wrap_method(self, method):
        """Wrap a method with error handling and metrics.

        Playwright has coroutine methods such as ``page.goto`` and
        ``locator.click``. It also has plain methods that return a Locator or
        Page synchronously, such as ``page.locator``, ``get_by_role`` and
        ``.first``. The wrapper must stay synchronous for the plain methods.
        Otherwise ``page.locator(...).click()`` would try to await a Locator
        and method chains would fail.
        """

        def report_error(exc):
            self._context.send(
                PLAYWRIGHT_ERROR,
                method=getattr(method, "__name__", repr(method)),
                error=str(exc),
            )

        async def finish_async(awaitable):
            try:
                result = await awaitable
                # Metrics are collected only here. A response comes from an
                # awaited call and sync results are never responses, so each
                # response is counted once.
                if (
                    result
                    and hasattr(result, "request")
                    and hasattr(result, "status")
                ):
                    await collect_metrics(result, self._context)
            except Exception as e:
                report_error(e)
                raise
            return self._wrap_result(result)

        @wraps(method)
        def wrapper(*args, **kwargs):
            try:
                result = method(*args, **kwargs)
            except Exception as e:
                report_error(e)
                raise
            if inspect.isawaitable(result):
                return finish_async(result)
            return self._wrap_result(result)

        return wrapper

    def _wrap_result(self, result):
        """Keep returned Playwright objects inside the wrapper."""
        # Already-wrapped objects must not be wrapped twice
        if isinstance(result, PlaywrightWrapper):
            return result
        # Collections such as page.context.pages or locator.all() hold
        # Pages/Locators that would otherwise escape the wrapper
        if type(result) in (list, tuple):
            return type(result)(self._wrap_result(item) for item in result)
        if hasattr(result, "__dict__"):
            return PlaywrightWrapper(result, self._context)
        return result


def expect(actual, *args, **kwargs):
    """Playwright's ``expect`` for objects from a ``mite_playwright`` journey.

    Playwright's ``expect`` dispatches on the real Page, Locator or
    APIResponse type, so it rejects the wrapper; this unwraps first.
    """
    if isinstance(actual, PlaywrightWrapper):
        actual = actual._wrapped
    return _playwright_expect(actual, *args, **kwargs)


async def collect_metrics(response, context):
    """Collect all metrics in one function"""
    try:
        # Navigation metrics
        metrics = {"url": response.url, "status": response.status}

        # Timing metrics if available
        if response.request and response.request.timing:
            timing = response.request.timing

            # Extract timing data
            dns_start = timing.get("domainLookupStart", 0)
            dns_end = timing.get("domainLookupEnd", 0)
            connect_start = timing.get("connectStart", 0)
            connect_end = timing.get("connectEnd", 0)
            secure_start = timing.get("secureConnectionStart", 0)
            request_start = timing.get("requestStart", 0)
            response_start = timing.get("responseStart", 0)
            response_end = timing.get("responseEnd", 0)

            # Calculate TLS timing
            if secure_start > 0:
                tcp_time = (secure_start - connect_start) / 1000
                tls_time = (connect_end - secure_start) / 1000
            else:
                tcp_time = (connect_end - connect_start) / 1000
                tls_time = 0

            metrics.update(
                {
                    # Network timing - converted to seconds
                    "dns_lookup_time": (dns_end - dns_start) / 1000,
                    "tcp_time": tcp_time,
                    "tls_time": tls_time,
                    "time_to_first_byte": (response_start - request_start)
                    / 1000,
                    "time_to_last_byte": (response_end - request_start) / 1000,
                    "total_time": (response_end - request_start) / 1000,
                    # Request/Response timing - converted to seconds
                    "request_start_time": request_start / 1000,
                    "response_start_time": response_start / 1000,
                    "response_end_time": response_end / 1000,
                }
            )

        # Add response size
        content_length = response.headers.get("content-length", "0")
        metrics["response_size"] = (
            int(content_length) if content_length.isdigit() else 0
        )

        context.send(PLAYWRIGHT_PAGE_LOAD_METRICS, **metrics)

        # Paint metrics if page available
        if hasattr(response, "frame") and hasattr(response.frame, "page"):
            page = response.frame.page

            # Paint entries and loadEventEnd can land just after goto()
            # returns, so the script waits for them, up to a bound, instead
            # of sleeping a fixed time on every navigation
            paint_data = await page.evaluate(
                """
                async (maxWaitMs) => {
                    const deadline = performance.now() + maxWaitMs;
                    const ready = () => {
                        const nav = performance.getEntriesByType('navigation')[0];
                        return performance.getEntriesByName('first-contentful-paint').length > 0
                            && (!nav || nav.loadEventEnd > 0);
                    };
                    while (!ready() && performance.now() < deadline) {
                        await new Promise(resolve => setTimeout(resolve, 10));
                    }
                    const result = {};
                    const nav = performance.getEntriesByType('navigation')[0];
                    // Paint metrics
                    performance.getEntriesByType('paint').forEach(entry => {
                        if (entry.name === 'first-paint') {
                            result.first_paint = entry.startTime / 1000;
                        } else if (entry.name === 'first-contentful-paint') {
                            result.first_contentful_paint = entry.startTime / 1000;
                        }
                    });
                    // Advanced metrics from navigation timing
                    if (nav) {
                        result.js_onload_time = (nav.loadEventEnd - nav.startTime) / 1000;
                        result.render_time = (nav.loadEventEnd - nav.responseEnd) / 1000;
                        result.time_to_interactive = (nav.domInteractive - nav.startTime) / 1000;
                        // Page weight - sum of all resource transfer sizes
                        let totalSize = nav.transferSize || 0;
                        performance.getEntriesByType('resource').forEach(resource => {
                            totalSize += resource.transferSize || 0;
                        });
                        result.page_weight = totalSize;
                        }
                    return result;
                }
            """,
                PAINT_METRICS_MAX_WAIT_MS,
            )

            if paint_data:
                context.send(PLAYWRIGHT_PAINT_METRICS, **paint_data)

    except Exception as e:
        logger.warning(f"Metrics collection failed: {e}")


def mite_playwright(func):
    """Decorator for async Playwright functions with mite integration"""

    @wraps(func)
    async def wrapper(ctx, *args, **kwargs):
        playwright_instance = await async_playwright().start()
        try:
            wrapped_playwright = PlaywrightWrapper(playwright_instance, ctx)
            return await func(ctx, wrapped_playwright, *args, **kwargs)
        finally:
            await playwright_instance.stop()

    return wrapper
