"""
Mite Playwright - Simple async wrapper with automatic navigation metrics
"""
import asyncio
import inspect
import logging
import math
import time
from functools import wraps

from playwright.async_api import async_playwright
from playwright.async_api import expect as _playwright_expect

from .message_types import (
    PLAYWRIGHT_ERROR,
    PLAYWRIGHT_PAGE_LOAD_METRICS,
    PLAYWRIGHT_PAINT_METRICS,
)

logger = logging.getLogger(__name__)

# Paint entries can appear shortly after the load event. collect_metrics polls
# for them for at most this long (seconds), and stops as soon as they exist.
# Override per test with the ``playwright_paint_timeout`` config key
# (MITE_CONF_playwright_paint_timeout); 0 checks once and never waits.
DEFAULT_PAINT_TIMEOUT = 0.5
PAINT_POLL_INTERVAL = 0.05


def unwrap(obj):
    """The real Playwright object behind a PlaywrightWrapper (or ``obj``)."""
    while isinstance(obj, PlaywrightWrapper):
        obj = obj._wrapped
    return obj


def expect(actual, message=None):
    """``playwright.async_api.expect`` that accepts wrapped objects.

    Playwright checks the real type of ``actual``, so wrapped locators and
    pages must be unwrapped first.
    """
    return _playwright_expect(unwrap(actual), message=message)


class PlaywrightWrapper:
    """Wrapper for Playwright objects.

    Methods are called as Playwright defines them: synchronous ones
    (``locator``, ``get_by_role``, ``on``, ...) return synchronously, and
    coroutines are returned for the caller to await. Metrics and errors are
    reported either way.
    """

    def __init__(self, wrapped_obj, context):
        self._wrapped = wrapped_obj
        self._context = context

    def __getattr__(self, name):
        """Intercept all attribute access"""
        if name in ("_wrapped", "_context"):
            raise AttributeError(name)
        attr = getattr(self._wrapped, name)

        if callable(attr):
            return self._wrap_method(attr)
        if inspect.isawaitable(attr):
            # e.g. ``await event_info.value``
            return self._finish(name, attr)
        return self._wrap_result(attr)

    def __repr__(self):
        return f"<PlaywrightWrapper {self._wrapped!r}>"

    def _report_error(self, name, error):
        self._context.send(PLAYWRIGHT_ERROR, method=name, error=str(error))

    def _wrap_result(self, result):
        """Wrap objects that have methods; return primitives as-is"""
        if isinstance(result, PlaywrightWrapper):
            return result
        if hasattr(result, "__aenter__") and hasattr(result, "__aexit__"):
            # ``async with page.expect_popup() as info``: dunder lookups skip
            # __getattr__, so these need their own class
            return _WrappedAsyncContextManager(result, self._context)
        if hasattr(result, "__dict__"):
            return PlaywrightWrapper(result, self._context)
        return result

    async def _finish(self, name, awaitable):
        try:
            result = await awaitable

            # Send metrics for any method that returns a response object
            if result and hasattr(result, "request") and hasattr(result, "status"):
                await collect_metrics(result, self._context)

            return self._wrap_result(result)
        except Exception as e:
            self._report_error(name, e)
            raise

    def _wrap_method(self, method):
        """Wrap a method with error handling and metrics"""
        name = getattr(method, "__name__", repr(method))

        # Call first, then look at what came back: that works for sync and
        # async methods alike without relying on how Playwright defines them
        @wraps(method)
        def wrapper(*args, **kwargs):
            args = tuple(unwrap(a) for a in args)
            kwargs = {k: unwrap(v) for k, v in kwargs.items()}
            try:
                result = method(*args, **kwargs)
            except Exception as e:
                self._report_error(name, e)
                raise
            if inspect.isawaitable(result):
                return self._finish(name, result)
            return self._wrap_result(result)

        return wrapper


class _WrappedAsyncContextManager(PlaywrightWrapper):
    async def __aenter__(self):
        try:
            entered = await self._wrapped.__aenter__()
        except Exception as e:
            self._report_error("__aenter__", e)
            raise
        return self._wrap_result(entered)

    async def __aexit__(self, exc_type, exc, tb):
        try:
            return await self._wrapped.__aexit__(exc_type, exc, tb)
        except Exception as e:
            self._report_error("__aexit__", e)
            raise


def _paint_timeout(context):
    config = getattr(context, "config", None)
    value = config.get("playwright_paint_timeout") if config else None
    if value is None:
        return DEFAULT_PAINT_TIMEOUT
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        timeout = math.nan
    if not math.isfinite(timeout):
        logger.warning(
            "Ignoring playwright_paint_timeout=%r: not a number of seconds",
            value,
        )
        return DEFAULT_PAINT_TIMEOUT
    return max(timeout, 0.0)


PAINT_SCRIPT = """
                () => {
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
                        result.js_onload_time = (nav.loadEventEnd - nav.navigationStart) / 1000;
                        result.render_time = (nav.loadEventEnd - nav.responseEnd) / 1000;
                        result.time_to_interactive = (nav.domInteractive - nav.navigationStart) / 1000;
                        // Page weight - sum of all resource transfer sizes
                        let totalSize = nav.transferSize || 0;
                        performance.getEntriesByType('resource').forEach(resource => {
                            totalSize += resource.transferSize || 0;
                        });
                        result.page_weight = totalSize;
                    }
                    return result;
                }
            """


async def _poll_paint_data(page, timeout):
    """Evaluate PAINT_SCRIPT until first contentful paint exists.

    Paint entries can appear a little after the load event, so a missing
    first-contentful-paint is retried until ``timeout`` passes. It returns as
    soon as the entry is there, so pages that have painted already add no
    delay. A first_paint seen on an earlier poll is kept if a later poll
    doesn't report it; on timeout it returns whatever was collected.
    """
    deadline = time.monotonic() + timeout
    collected = {}
    while True:
        paint_data = await page.evaluate(PAINT_SCRIPT)
        if paint_data:
            collected.update(paint_data)
        if "first_contentful_paint" in collected:
            return collected
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return collected
        await asyncio.sleep(min(PAINT_POLL_INTERVAL, remaining))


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
                    "time_to_first_byte": (response_start - request_start) / 1000,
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
        metrics["response_size"] = int(content_length) if content_length.isdigit() else 0

        context.send(PLAYWRIGHT_PAGE_LOAD_METRICS, **metrics)

        # Paint metrics if page available
        if hasattr(response, "frame") and hasattr(response.frame, "page"):
            page = response.frame.page

            paint_data = await _poll_paint_data(
                page, _paint_timeout(context)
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
