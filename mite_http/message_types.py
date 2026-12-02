"""Message types mite_http sends, and that its stats match."""

HTTP_METRICS = "http_metrics"

# Registered with mite's benchmark statistics through the
# mite_benchmark_requests entry point, so they count as requests
BENCHMARK_REQUESTS = (HTTP_METRICS,)
