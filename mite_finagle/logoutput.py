from mite.logoutput import GenericStatsOutput

from .message_types import FINAGLE_METRICS


class FinagleStatsOutput(GenericStatsOutput):
    """Stats for Finagle calls, logged every 2 seconds. Add it to a test
    with ``--processor=mite_finagle.logoutput:FinagleStatsOutput``."""

    message_types = {FINAGLE_METRICS}
    log_name = "Finagle"
