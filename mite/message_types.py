"""Names of the core message types sent on mite's message bus.

The code that sends a message, the stats that match it and the benchmark
statistics (``mite.logoutput``) all use these, so they can't drift apart.
Plugins define their own message types in their own packages.
"""

ERROR = "error"
EXCEPTION = "exception"
ERRORS = (ERROR, EXCEPTION)
