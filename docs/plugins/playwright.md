# Playwright

A transparent wrapper for Playwright that automatically collects comprehensive performance metrics during web automation testing.

```{note}
The integrations the team actively uses and supports are listed on the
{doc}`front page <../index>`: Kafka, HTTP and InfluxDB. Playwright is not
currently one of them, but it remains available, documented, and open to
contributions — if you rely on it or want to improve it, it's a good
candidate.
```

## Overview

`mite_playwright` provides seamless integration with Playwright, automatically capturing detailed performance metrics including DNS timing, TCP/TLS handshake times, paint events, and browser performance data with few changes to your existing Playwright code: wrap the function with `@mite_playwright` and import `expect` from `mite_playwright`.

## Features

- **Few Code Changes** - Playwright code, including `playwright codegen`
  output, runs as written; only `expect` is imported from `mite_playwright`
  (see below)
- **Comprehensive Metrics** - Network timing, paint events, page load metrics
- **Transparent Proxy** - Intercepts all Playwright operations automatically
- **Navigation Focused** - Captures metrics for page navigation operations
- **Performance Optimized** - Minimal overhead on test execution
- **Error Handling** - Automatic error tracking and reporting

## Quick start

### Installation

```bash
pip install playwright
playwright install
```

The default mite `test` environment skips `test/test_mite_playwright.py`.
Run it with `hatch run test-playwright:test`. The real-browser test also
needs `playwright install chromium` and `MITE_TEST_PLAYWRIGHT=1`.

### Basic Usage

```python
from mite_playwright import mite_playwright

@mite_playwright
async def simple_test(ctx, playwright):
    """Simple navigation test with automatic metrics"""
    browser = await playwright.chromium.launch()
    page = await browser.new_page()

    # Metrics automatically collected on navigation
    await page.goto("https://example.com")

    await browser.close()
```

Locator chains, popups and other Playwright calls work as they do without
the wrapper:

```python
from mite_playwright import expect, mite_playwright

@mite_playwright
async def checkout(ctx, playwright):
    browser = await playwright.chromium.launch()
    page = await browser.new_page()
    await page.goto("https://example.com")
    async with page.expect_popup() as popup_info:
        await page.get_by_role("link", name="More information").click()
    popup = await popup_info.value
    await expect(popup.locator("h1")).to_be_visible()
    await browser.close()
```

Import `expect` from `mite_playwright`, not `playwright.async_api`.
Playwright's own `expect` checks the real type of its argument and rejects
the wrapped objects. `mite_playwright.unwrap(obj)` returns the underlying
Playwright object if you need it. Callbacks passed to `page.on(...)` receive
the plain Playwright objects.

`mite_playwright.expect(actual, message=None)` only wraps the call itself:
it has no `set_options` or `configure`, so use `playwright.async_api.expect`
for those. `unwrap` and the argument unwrapping done on wrapped method calls
handle top-level arguments only, not objects nested in lists or dicts.

### Mock Context for Testing

```python
import asyncio

from mite_playwright import mite_playwright


@mite_playwright
async def simple_test(ctx, playwright):
    browser = await playwright.chromium.launch()
    page = await browser.new_page()
    await page.goto("https://example.com")
    await browser.close()


class MockContext:
    def __init__(self):
        self.config = {}

    def send(self, metric_name, **kwargs):
        print(f"METRIC: {metric_name}")
        for key, value in kwargs.items():
            if isinstance(value, float):
                print(f"   {key}: {value:.4f}")
            else:
                print(f"   {key}: {value}")

# Run your test
ctx = MockContext()
asyncio.run(simple_test(ctx))
```

### Configuration

| Config key | Default | What it does |
|---|---|---|
| `playwright_paint_timeout` | `0.5` | Seconds to wait, at most, for the browser to report paint entries after a navigation. The wrapper checks right away and stops waiting once the entries exist, so a page that has already painted adds no delay. `0` checks once and never waits. |

Set it like any mite config, for example
`MITE_CONF_playwright_paint_timeout=2`. If the timeout passes with no paint
entries, the other page metrics are still reported.

## Collected Metrics

### Network Timing Metrics

| Metric | Description | Unit |
|--------|-------------|------|
| `dns_lookup_time` | DNS resolution time | seconds |
| `tcp_time` | TCP connection establishment | seconds |
| `tls_time` | TLS handshake time (HTTPS only) | seconds |
| `time_to_first_byte` | Time until first response byte | seconds |
| `time_to_last_byte` | Time until response complete | seconds |
| `total_time` | Complete request duration | seconds |

### Response Metrics

| Metric | Description |
|--------|-------------|
| `url` | Requested URL |
| `status` | HTTP status code |
| `response_size` | Content-Length in bytes |
| `request_start_time` | Request start timestamp |
| `response_start_time` | Response start timestamp |
| `response_end_time` | Response end timestamp |

### Paint & Performance Metrics

| Metric | Description | Unit |
|--------|-------------|------|
| `first_paint` | First paint event | seconds |
| `first_contentful_paint` | First contentful paint | seconds |
| `js_onload_time` | JavaScript onload complete | seconds |
| `render_time` | Page render time | seconds |
| `time_to_interactive` | Time to interactive | seconds |
| `page_weight` | Total page size including resources | bytes |

### Error Tracking

The wrapper automatically captures and reports errors for:

- Navigation failures
- Timeout errors
- Element not found errors
- Any Playwright exceptions

These are sent as `playwright_error`, with the method name and error details.

## File Structure

```text
mite_playwright/
├── __init__.py                 # Main wrapper implementation
├── mite_playwright_example.py  # Usage examples
├── stats.py                    # Statistics utilities
└── README.md                   # Short pointer to this page
```

## Troubleshooting

### Common Issues

**No metrics collected:**
- Ensure you're using navigation methods (`goto`, `reload`, etc.)
- Check that responses have valid timing data
- Verify your context implements the `send()` method

**Import errors:**
- Install Playwright: `pip install playwright`
- Install browsers: `playwright install`
