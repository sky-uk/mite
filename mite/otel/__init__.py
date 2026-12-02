from mite.otel.config import is_tracing_enabled
from mite.otel.instrumentation import (  # noqa: F401
    trace_journey,
    trace_transaction,
    traced_journey,
)

# Auto-initialize if enabled via environment variable
if is_tracing_enabled():
    from mite.otel.tracing import init_tracing
    init_tracing()
