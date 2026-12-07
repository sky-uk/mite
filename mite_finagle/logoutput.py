from mite.logoutput import GenericStatsOutput

from .message_types import FINAGLE_METRICS


class FinagleStatsOutput(GenericStatsOutput):
    """Benchmark statistics for Finagle calls. Add it with
    ``--message-processors=mite_finagle.logoutput:FinagleStatsOutput``."""

    message_types = {FINAGLE_METRICS}
    log_name = "Finagle"
