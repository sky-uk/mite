"""Message types mite_selenium sends, and that its stats match."""

SELENIUM_PAGE_LOAD_METRICS = "selenium_page_load_metrics"
SELENIUM_NETWORK_RESOURCE_METRICS = "selenium_network_resource_metrics"
SELENIUM_METRICS = "selenium_metrics"

# Registered with mite's benchmark statistics through the
# mite_benchmark_requests entry point, so they count as requests
BENCHMARK_REQUESTS = (SELENIUM_PAGE_LOAD_METRICS, SELENIUM_NETWORK_RESOURCE_METRICS)
