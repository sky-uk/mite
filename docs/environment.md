# Environment variables

Settings that are read from the environment rather than given as options.
Most are for debugging, or are secrets that shouldn't be on a command line.

| Variable | Read by | What it does |
|---|---|---|
| `MITE_CONF_<name>` | every command with `--config` | Sets the config value `<name>`, with the default config loader. See {doc}`config`. |
| `MITE_EVAL_CONF_<name>` | every command with `--config` | Sets the config value `<name>` to the Python expression's value. See {doc}`config`. |
| `MITE_CONF_OTEL_*` | journeys | OpenTelemetry tracing settings. See {doc}`otel`. |
| `MITE_MEMORY_TRACING` | `mite scenario test`, `mite journey test/run` | Prints the code whose memory use grew most, every so many seconds. See [Memory tracing](#memory-tracing). |
| `MITE_PROFILE` | every command | `1` uses asyncio's own event loop rather than uvloop, so Python profilers can see into it. |
| `PYTHONBREAKPOINT`, `PYTHONPOSTMORTEM` | `--debugging` | Choose the debugger `--debugging` drops into. See {doc}`tutorial`. |
| `MITE_LOGGING_URL` | `mite controller` | The default for `--logging-webhook`. |
| `MITE_DEBUG_MESSAGES_TO_DUMP`, `MITE_DEBUG_MESSAGES_TO_DUMP_FILE` | `mite duplicator` | How many messages to print when the duplicator gets SIGUSR1. See `mite duplicator --help`. |
| `INFLUXDB_TOKEN`, `INFLUXDB_USERNAME`, `INFLUXDB_PASSWORD` | InfluxDB stats outputs | Credentials, unless the URL names other variables. See {doc}`plugins/influxdb`. |
| `MITE_HTTP_HISTOGRAM_BUCKETS`, `MITE_HTTP_SIZE_HISTOGRAM_BUCKETS` | `mite_http` stats | Histogram bucket bounds, in seconds and bytes. See {doc}`plugins/http`. |
| `MITE_FINAGLE_HISTOGRAM_BUCKETS` | `mite_finagle` stats | Histogram bucket bounds, in seconds. |

## Memory tracing

To look for memory that grows during a test (in your journeys, a plugin, or
mite itself), set `MITE_MEMORY_TRACING` to a number of seconds:

```sh
MITE_MEMORY_TRACING=60 mite scenario test my_tests.scenarios:soak
```

Every 60 seconds, mite prints the 10 lines of code whose memory use grew
most since the test started and, from the second print on, since the
previous one:

```text
Differences from initial:
/app/my_tests/journeys.py:42: size=12.5 MiB (+12.5 MiB), count=51200 (+51200), average=256 B
/app/mite/logoutput.py:68: size=343 KiB (+343 KiB), count=1 (+1), average=343 KiB
...
Differences from last:
/app/my_tests/journeys.py:42: size=12.5 MiB (+6.2 MiB), count=51200 (+25600), average=256 B
...
```

Each line is a line of code, the memory allocated there that's still in
use, and how much that's grown. A line that keeps growing in "Differences
from last" print after print is the one to look at.

- **What to expect:** some lines grow for the whole test and aren't leaks.
  The benchmark keeps every response time (`mite/logoutput.py`), and the
  controller keeps the work it hands out (`mite/controller.py`).
- **Cost:** tracing records every allocation, which slows the test and uses
  more memory. Use it to investigate, not in tests whose results you keep.
- **Where:** only the test commands run on this machine use it. To trace a
  runner, run the same scenario with `mite scenario test`.
- A value that isn't a positive number of seconds is an error.

It uses Python's [tracemalloc](https://docs.python.org/3/library/tracemalloc.html).
