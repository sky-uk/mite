"""Message types mite_playwright sends, and that its stats match."""

PLAYWRIGHT_PAGE_LOAD_METRICS = "playwright_page_load_metrics"
PLAYWRIGHT_NETWORK_RESOURCE_METRICS = "playwright_network_resource_metrics"
PLAYWRIGHT_PAINT_METRICS = "playwright_paint_metrics"
PLAYWRIGHT_METRICS = "playwright_metrics"
PLAYWRIGHT_ERROR = "playwright_error"

# Registered with mite's benchmark statistics through the
# mite_benchmark_requests entry point, so they count as requests
BENCHMARK_REQUESTS = (PLAYWRIGHT_PAGE_LOAD_METRICS, PLAYWRIGHT_NETWORK_RESOURCE_METRICS)
